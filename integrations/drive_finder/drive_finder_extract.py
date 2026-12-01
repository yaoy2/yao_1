"""Local read-only document extraction for the Drive index.

Each yielded pair names the source location. A PartialExtraction raised after
yielding means those passages are usable, with the indicated coverage gap.
"""

from __future__ import annotations

import codecs
import email
from email import policy
import io
from pathlib import Path
import posixpath
import re
import tempfile
from urllib.parse import unquote
from zipfile import ZipFile

from lxml import etree, html


WORD = {".docx", ".docm", ".dotx", ".dotm"}
SHEET = {".xlsx", ".xlsm", ".xltx", ".xltm"}
SLIDES = {".pptx", ".pptm", ".ppsx", ".ppsm", ".potx"}
TEXT = set(".md .markdown .rst .txt .text .csv .tsv .tab .json .jsonl .ndjson .yaml .yml .toml .log .tex .srt .vtt .bib .ics".split())
HTML = {".html", ".htm", ".xhtml"}
ODF = {".odt", ".odp", ".ods"}
EXTENSIONS = WORD | SHEET | SLIDES | TEXT | HTML | ODF | {
    ".pdf", ".epub", ".eml", ".xml", ".opf", ".parquet", ".feather", ".orc"
}

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


class PartialExtraction(ValueError):
    """One or more known parts could not be read."""


def _xml(archive, member):
    parser = etree.XMLParser(resolve_entities=False, no_network=True)
    with archive.open(member) as stream:
        return etree.parse(stream, parser).getroot()


def _target(member, value):
    value = unquote(value.split("#", 1)[0])
    if value.startswith("/"):
        return value.lstrip("/")
    return posixpath.normpath(posixpath.join(posixpath.dirname(member), value))


def _relationships(archive, member):
    directory, name = posixpath.split(member)
    rel = posixpath.join(directory, "_rels", name + ".rels")
    if rel not in archive.NameToInfo:
        return {}
    return {node.get("Id"): (node.get("Type", "").rsplit("/", 1)[-1], _target(member, node.get("Target", "")))
            for node in _xml(archive, rel) if node.get("TargetMode") != "External"}


def _groups(items, prefix):
    """Pack neighboring lines/rows, retaining their actual range in the source."""
    batch = []
    size = 0
    start = end = 0
    for number, value in items:
        value = value.strip()
        if not value:
            continue
        if batch and size + len(value) > 1200:
            yield f"{prefix} {start}–{end}", "\n".join(batch)
            batch, size = [], 0
        if not batch:
            start = number
        end = number
        batch.append(value)
        size += len(value) + 1
    if batch:
        yield f"{prefix} {start}–{end}", "\n".join(batch)


def _embedded_picture(archive, member, crop):
    """OCR the image pixels displayed in this picture, honoring the OOXML crop."""
    from PIL import Image
    from .drive_finder_legacy import ocr_image

    with Image.open(io.BytesIO(archive.read(member))) as image:
        if crop is None:
            return ocr_image(image)
        width, height = image.size
        left, top, right, bottom = (float(crop.get(name, "0")) / 100000 for name in ("l", "t", "r", "b"))
        box = (max(0, round(left * width)), max(0, round(top * height)),
               min(width, round((1 - right) * width)), min(height, round((1 - bottom) * height)))
        if box[2] <= box[0] or box[3] <= box[1]:
            raise ValueError("图片裁切范围无效")
        with image.crop(box) as cropped:
            return ocr_image(cropped)


def _pictures(node, relationships):
    # Most files use DrawingML. Older Word compatibility pictures use VML.
    for reference in node.xpath(".//*[local-name()='blip' or local-name()='imagedata']"):
        key = reference.get(R + "embed") or reference.get(R + "id")
        if not key or key not in relationships:
            continue
        kind, member = relationships[key]
        if kind == "image":
            crop = reference.getparent().find(A + "srcRect")
            yield member, crop


def _picture_text(archive, pictures, label, issues, ocr):
    seen = set()
    for index, (member, crop) in enumerate(pictures, 1):
        crop_key = tuple(sorted(crop.attrib.items())) if crop is not None else ()
        if (member, crop_key) in seen:
            continue
        seen.add((member, crop_key))
        location = f"{label} 图 {index}"
        if not ocr:
            continue
        try:
            value = _embedded_picture(archive, member, crop)
        except Exception as exc:
            issues.append(f"{location}（{type(exc).__name__}）")
            continue
        if value:
            yield location + " OCR", value
        else:
            issues.append(location + "（无识别文字）")
    if seen and not ocr:
        issues.append(label)


EQ_RUBY = re.compile(r"\\up\s+\d+\s*\(([^()]*)\)\s*[,，]\s*([^()]+)\)", re.I)


def _word_paragraph(paragraph):
    if not any(True for _ in paragraph.iter(W + "instrText")):
        return "".join(paragraph.itertext(tag=W + "t"))
    text, phonetics, fields = [], [], []
    for node in paragraph.iter(W + "fldChar", W + "instrText", W + "t"):
        current = fields[-1] if fields else None
        if node.tag == W + "fldChar":
            marker = node.get(W + "fldCharType")
            if marker == "begin":
                fields.append(([], []))
            elif marker == "end" and current:
                instruction, cached = fields.pop()
                value = "".join(cached)
                formula = "".join(instruction).strip()
                match = EQ_RUBY.search(formula) if formula.upper().startswith("EQ ") else None
                if match:
                    phonetics.append(match[1].strip())
                    if not value.strip():
                        value = match[2].strip()
                (fields[-1][1] if fields else text).append(value)
        elif node.tag == W + "instrText" and current:
            current[0].append(node.text or "")
        elif node.tag == W + "t":
            (current[1] if current else text).append(node.text or "")
    for _, cached in fields:
        text.extend(cached)
    if phonetics:
        text.extend(("\n拼音　", " ".join(phonetics)))
    return "".join(text)


def _word(archive, ocr):
    parts = [("word/document.xml", "正文")]
    names = {"header": "页眉", "footer": "页脚", "footnotes": "脚注", "endnotes": "尾注", "comments": "批注"}
    for member in sorted(archive.namelist()):
        match = re.fullmatch(r"word/(header|footer|footnotes|endnotes|comments)(\d*)\.xml", member)
        if match:
            parts.append((member, names[match[1]] + match[2]))
    issues = []
    for member, label in parts:
        doc = _xml(archive, member)
        paragraphs = [_word_paragraph(p) for p in doc.iter(W + "p")]
        yield from _groups(enumerate(paragraphs, 1), label + " 段")
        if member == "word/document.xml" and sum(c.isalnum() for s in paragraphs for c in s) < 30:
            rels = _relationships(archive, member)
            for number, paragraph in enumerate(doc.iter(W + "p"), 1):
                yield from _picture_text(archive, _pictures(paragraph, rels), f"{label} 段 {number}", issues, ocr)
    if issues:
        raise PartialExtraction(("图片识别缺口 " if ocr else "待识别 Word 图片 ") + "，".join(issues))


def _shared_string(node):
    return "".join(t.text or "" for t in node.iter(S + "t") if t.getparent().tag != S + "rPh")


def _excel_rows(archive, member, strings, date_styles, epoch):
    from openpyxl.utils.datetime import from_excel

    with archive.open(member) as stream:
        rows = etree.iterparse(stream, events=("end",), tag=S + "row", resolve_entities=False, no_network=True)
        for sequence, (_, row) in enumerate(rows, 1):
            values = []
            for cell in row.iterchildren(tag=S + "c"):
                kind = cell.get("t", "")
                value = cell.findtext(S + "v", "")
                if kind == "s" and value:
                    value = strings[int(value)]
                elif kind == "inlineStr":
                    value = _shared_string(cell)
                elif value and kind in {"", "n"} and cell.get("s", "0") in date_styles:
                    try:
                        value = from_excel(float(value), epoch).isoformat()
                    except (ValueError, TypeError, OverflowError):
                        pass
                formula = cell.findtext(S + "f", "")
                if formula and not value:
                    value = "=" + formula
                if value.strip():
                    values.append(value.strip())
            yield int(row.get("r") or sequence), " | ".join(values)
            row.clear()
            while row.getprevious() is not None:
                del row.getparent()[0]


def _excel(archive):
    from openpyxl.styles.numbers import BUILTIN_FORMATS, is_date_format
    from openpyxl.utils.datetime import MAC_EPOCH, WINDOWS_EPOCH

    member = "xl/workbook.xml"
    book = _xml(archive, member)
    rels = _relationships(archive, member)
    props = book.find(S + "workbookPr")
    epoch = MAC_EPOCH if props is not None and props.get("date1904") in {"1", "true"} else WINDOWS_EPOCH
    strings, date_styles = [], set()
    for kind, part in rels.values():
        if kind == "sharedStrings":
            strings = [_shared_string(node) for node in _xml(archive, part).iter(S + "si")]
        elif kind == "styles":
            styles = _xml(archive, part)
            formats = {**BUILTIN_FORMATS, **{int(n.get("numFmtId")): n.get("formatCode", "")
                        for n in styles.iter(S + "numFmt")}}
            for i, style in enumerate(styles.findall(S + "cellXfs/" + S + "xf")):
                if is_date_format(formats.get(int(style.get("numFmtId", "0")))):
                    date_styles.add(str(i))
    for sheet in book.iter(S + "sheet"):
        kind, part = rels[sheet.get(R + "id")]
        if kind == "worksheet":
            label = sheet.get("name", "工作表")
            yield from _groups(_excel_rows(archive, part, strings, date_styles, epoch), f"{label} 行")


def _slide_text(root):
    return "\n".join(value for p in root.iter(A + "p")
                     if (value := "".join(t.text or "" for t in p.iter(A + "t")).strip()))


def _slides(archive, ocr):
    member = "ppt/presentation.xml"
    rels = _relationships(archive, member)
    missing = []
    for number, slide in enumerate(_xml(archive, member).iter(P + "sldId"), 1):
        _, part = rels[slide.get(R + "id")]
        tree = _xml(archive, part)
        value = _slide_text(tree)
        if value:
            yield f"幻灯片 {number}", value
        slide_rels = _relationships(archive, part)
        if not value or not any(c.isalpha() for c in value):
            yield from _picture_text(archive, _pictures(tree, slide_rels), f"幻灯片 {number}", missing, ocr)
        for kind, attachment in slide_rels.values():
            if kind == "notesSlide":
                note = _slide_text(_xml(archive, attachment))
                if note and not note.isdigit():
                    yield f"幻灯片 {number} 备注", note
            elif kind in {"chart", "diagramData"}:
                node = _xml(archive, attachment)
                labels = node.xpath("//*[local-name()='v' or local-name()='t']/text()")
                if labels:
                    yield f"幻灯片 {number} 图表", " ".join(labels)
    if missing:
        raise PartialExtraction(("图片识别缺口 " if ocr else "待识别幻灯片图片 ") + "，".join(missing))


def _ranges(numbers):
    result = []
    first = last = numbers[0]
    for n in numbers[1:]:
        if n != last + 1:
            result.append(str(first) if first == last else f"{first}–{last}")
            first = n
        last = n
    result.append(str(first) if first == last else f"{first}–{last}")
    return ", ".join(result)


def _needs_ocr(page, value):
    # Some scans include a digital page number or a line of watermark text.
    letters = sum(ch.isalnum() for ch in value)
    if letters >= 32 and value.count("\ufffd") < letters // 2:
        return False
    if value.count("\ufffd") > letters or not letters:
        return bool(value or page.get_bboxlog())
    rect = page.rect
    for image_info in page.get_image_info():
        x0, y0, x1, y1 = image_info["bbox"]
        if (x1 - x0) * (y1 - y0) >= rect.width * rect.height * 0.55:
            return True
    return False


def _ocr_pages(doc, numbers):
    from .drive_finder_legacy import ocr_page
    missing = []
    errors = []
    for number in numbers:
        try:
            result = ocr_page(doc[number - 1]).strip()
        except Exception as exc:
            if str(exc) not in errors:
                errors.append(str(exc))
            result = ""
        if result:
            yield f"第 {number} 页 OCR", result
        else:
            missing.append(number)
    if missing:
        reason = "，".join(errors[:3]) or "无识别文字"
        raise PartialExtraction(f"OCR 未取到文字的页 {_ranges(missing)}（{reason}）")


def extract_pdf_ocr(path, pages):
    """Read just the given one-based page numbers for a delayed OCR pass."""
    import pymupdf

    with pymupdf.open(path) as doc:
        yield from _ocr_pages(doc, pages)


def _pdf(path, ocr):
    import pymupdf

    with pymupdf.open(path) as doc:
        if doc.needs_pass and not doc.authenticate(""):
            raise ValueError("PDF 需要打开密码")
        missing = []
        for number, page in enumerate(doc, 1):
            value = page.get_text("text").strip()
            if value and not all(c in "\ufffd\n\r\t " for c in value):
                yield f"第 {number} 页", value
            if _needs_ocr(page, value):
                missing.append(number)
        if missing:
            if ocr:
                yield from _ocr_pages(doc, missing)
            else:
                issue = PartialExtraction("待识别图像页 " + _ranges(missing))
                issue.pages = missing
                raise issue


def _decode(data):
    if data.startswith((codecs.BOM_UTF32_BE, codecs.BOM_UTF32_LE)):
        return data.decode("utf-32")
    if data.startswith((codecs.BOM_UTF16_BE, codecs.BOM_UTF16_LE)):
        return data.decode("utf-16")
    if b"\x00" in data[:1024]:
        raise ValueError("内容含二进制数据或缺少字符编码标志")
    for encoding in ("utf-8-sig", "gb18030", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    from charset_normalizer import from_bytes
    detected = from_bytes(data).best()
    if detected is None:
        raise ValueError("无法确定文本编码")
    return str(detected)


def _html(value):
    if not value.strip():
        return ""
    value = re.sub(r"^\s*<\?xml[^?]*\?>", "", value, count=1, flags=re.I)
    parser = html.HTMLParser(no_network=True, recover=True)
    root = html.document_fromstring(value, parser=parser)
    for node in root.xpath("//script|//style|//noscript"):
        node.drop_tree()
    for node in root.xpath("//p|//div|//tr|//li|//h1|//h2|//h3|//br|//section"):
        node.tail = "\n" + (node.tail or "")
    return root.text_content()


def _mail(path, ocr):
    from .drive_finder_legacy import mail_attachments

    msg = email.message_from_bytes(path.read_bytes(), policy=policy.default)
    subject = [f"{name} {msg[name]}" for name in ("Subject", "From", "To", "Date") if msg[name]]
    if subject:
        yield "邮件头", "\n".join(subject)
    part = msg.get_body(preferencelist=("plain", "html"))
    if part:
        value = part.get_content()
        if part.get_content_type() == "text/html":
            value = _html(value)
        yield from _groups(enumerate(value.splitlines(), 1), "邮件正文 行")
    yield from mail_attachments(msg, ocr)


def _epub(path):
    with ZipFile(path) as archive:
        intro = _xml(archive, "META-INF/container.xml")
        opf = intro.xpath("//*[local-name()='rootfile']/@full-path")[0]
        package = _xml(archive, opf)
        items = {n.get("id"): n for n in package.xpath("//*[local-name()='manifest']/*")}
        for number, ref in enumerate(package.xpath("//*[local-name()='spine']/*"), 1):
            item = items[ref.get("idref")]
            member = _target(opf, item.get("href"))
            with archive.open(member) as stream:
                yield f"阅读顺序 {number} · {posixpath.basename(member)}", _html(_decode(stream.read()))


def _arrow(path):
    import pyarrow.feather as feather
    import pyarrow.orc as orc
    import pyarrow.parquet as parquet
    if path.suffix.lower() == ".parquet":
        batches = parquet.ParquetFile(path).iter_batches(batch_size=512)
    elif path.suffix.lower() == ".feather":
        batches = feather.read_table(path).to_batches(max_chunksize=512)
    else:
        source = orc.ORCFile(path)
        batches = (source.read_stripe(i) for i in range(source.nstripes))
    first = 1
    for batch in batches:
        yield from _groups(((i, " | ".join(f"{key} {value}" for key, value in row.items()
                            if value is not None and not isinstance(value, bytes)))
                            for i, row in enumerate(batch.to_pylist(), first)), "行")
        first += batch.num_rows


def extract(path: Path, *, ocr=False):
    """Yield all available passages. Handle exceptions after keeping prior yields."""
    suffix = path.suffix.lower()
    if suffix in WORD | SHEET | SLIDES:
        with ZipFile(path) as archive:
            if suffix in WORD:
                yield from _word(archive, ocr)
            elif suffix in SHEET:
                yield from _excel(archive)
            else:
                yield from _slides(archive, ocr)
    elif suffix == ".pdf":
        yield from _pdf(path, ocr)
    elif suffix in TEXT | HTML:
        value = _decode(path.read_bytes())
        if suffix in HTML:
            value = _html(value)
        yield from _groups(enumerate(value.splitlines(), 1), "可见文本行" if suffix in HTML else "行")
    elif suffix == ".eml":
        yield from _mail(path, ocr)
    elif suffix == ".epub":
        yield from _epub(path)
    elif suffix in ODF:
        with ZipFile(path) as archive:
            root = _xml(archive, "content.xml")
            parts = ("".join(n.itertext()) for n in root.xpath("//*[local-name()='p' or local-name()='h']"))
            yield from _groups(enumerate(parts, 1), "段")
    elif suffix in {".xml", ".opf"}:
        # XML configuration and metadata frequently store the payload in attributes.
        # Keep their original lines even for XML-like templates with non-XML syntax.
        yield from _groups(enumerate(_decode(path.read_bytes()).splitlines(), 1), "行")
    elif suffix in {".parquet", ".feather", ".orc"}:
        yield from _arrow(path)
    else:
        raise ValueError(f"尚未支持提取 {suffix} 正文")
