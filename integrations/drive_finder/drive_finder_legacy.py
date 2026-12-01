"""Read older office documents, MOBI books and image text using local software."""
import atexit
import hashlib
import io
import mimetypes
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile
import threading
import uuid
import zipfile

from .paths import CODE_DIR, RUNTIME
RASTER = {".bmp", ".gif", ".heic", ".heif", ".jfif", ".jpeg", ".jpg",
          ".png", ".tif", ".tiff", ".webp"}
OLD_OFFICE = {".doc", ".dot", ".xls", ".xlt", ".ppt", ".pps", ".pot", ".wps", ".et", ".dps"}
EXTENSIONS = OLD_OFFICE | RASTER | {".mobi", ".azw", ".azw3"}
_worker = threading.local()
_compile_lock = threading.Lock()
_workers = set()
_binary = None


def _office(path):
    import pythoncom
    import pywintypes
    from win32com.ifilter import ifilter

    pythoncom.CoInitialize()
    source = None
    try:
        source = ifilter.LoadIFilter(str(path.resolve()))
        source.Init(0)
        group = []
        length = 0
        group_number = 1
        while True:
            try:
                chunk = source.GetChunk()
            except pywintypes.com_error as exc:
                if exc.hresult == ifilter.FILTER_E_END_OF_CHUNKS:
                    break
                raise
            if not chunk[2] & ifilter.CHUNK_TEXT or chunk[4][1] != 19:
                continue
            while True:
                try:
                    text = source.GetText()
                except pywintypes.com_error as exc:
                    if exc.hresult in (ifilter.FILTER_E_NO_MORE_TEXT, ifilter.FILTER_E_NO_TEXT):
                        break
                    raise
                if not text:
                    break
                text = text.strip("\0 \t\r\n")
                if text:
                    group.append(text)
                    length += len(text)
                if length >= 1400:
                    yield f"正文片段 {group_number}", "\n".join(group)
                    group_number += 1
                    group = []
                    length = 0
        if group:
            yield f"正文片段 {group_number}", "\n".join(group)
    finally:
        source = None
        pythoncom.CoUninitialize()


def _mobi(path):
    exe = shutil.which("ebook-convert") or Path(os.environ.get("ProgramFiles", "")) / "Calibre2/ebook-convert.exe"
    if not Path(exe).is_file():
        raise RuntimeError("找不到 Calibre ebook-convert")
    RUNTIME.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=RUNTIME) as scratch:
        dest = Path(scratch) / "book.txt"
        options = dict(os.environ, CALIBRE_TEMP_DIR=scratch, CALIBRE_CONFIG_DIRECTORY=scratch,
                       CALIBRE_CACHE_DIRECTORY=scratch)
        result = subprocess.run([str(exe), str(path.resolve()), str(dest),
                                 "--txt-output-encoding", "utf-8"],
                                env=options, stdout=subprocess.DEVNULL,
                                stderr=subprocess.PIPE, timeout=300)
        if result.returncode or not dest.exists():
            raise RuntimeError("Calibre 转换失败 " + result.stderr.decode(errors="replace")[-200:])
        with dest.open(encoding="utf-8-sig") as stream:
            group, length, number = [], 0, 1
            for line in stream:
                group.append(line)
                length += len(line)
                if length >= 1600:
                    yield f"电子书片段 {number}", "".join(group)
                    group, length, number = [], 0, number + 1
            if group:
                yield f"电子书片段 {number}", "".join(group)


def _compile_ocr():
    global _binary
    with _compile_lock:
        if _binary is not None:
            return _binary
        source = CODE_DIR / "drive_finder_ocr.cs"
        fingerprint = hashlib.sha256(source.read_bytes()).hexdigest()[:16]
        RUNTIME.mkdir(parents=True, exist_ok=True)
        exe = RUNTIME / f"WindowsOCR-{fingerprint}.exe"
        if not exe.is_file():
            framework_dir = Path(os.environ["WINDIR"]) / "Microsoft.NET"
            framework = framework_dir / "Framework64/v4.0.30319"
            gac = framework_dir / "assembly/GAC_MSIL"
            kit = Path(os.environ["ProgramFiles(x86)"]) / "Windows Kits/10/UnionMetadata"
            contracts = sorted(kit.glob("10.*/Windows.winmd"), reverse=True)
            if not contracts:
                raise RuntimeError("Windows SDK 的 Windows.winmd 不可用")
            refs = [framework / "System.Runtime.WindowsRuntime.dll", contracts[0]]
            for name in ("System.Runtime", "System.Runtime.InteropServices.WindowsRuntime"):
                refs.append(next((gac / name).glob(f"*/{name}.dll")))
            candidate = RUNTIME / f"compile-{uuid.uuid4().hex}.exe"
            try:
                command = [str(framework / "csc.exe"), "/nologo", "/target:exe",
                           f"/out:{candidate}", *(f"/r:{ref}" for ref in refs), str(source)]
                subprocess.run(command, capture_output=True, check=True, timeout=30)
                try:
                    candidate.rename(exe)
                except FileExistsError:
                    pass
            finally:
                candidate.unlink(missing_ok=True)
        _binary = exe
        return exe


def _read_frame(process):
    header = process.stdout.read(4)
    if len(header) != 4:
        raise RuntimeError("Windows OCR 进程退出")
    size = struct.unpack("<i", header)[0]
    count = size if size >= 0 else -size - 1
    if count > 16777216:
        raise RuntimeError("Windows OCR 返回数据长度异常")
    data = process.stdout.read(count)
    if len(data) != count:
        raise RuntimeError("Windows OCR 返回数据不完整")
    text = data.decode("utf-8")
    if size < 0:
        raise ValueError("Windows OCR 错误 " + text)
    return text


def _ocr_bytes(payload):
    process = getattr(_worker, "process", None)
    if process is None or process.poll() is not None:
        process = subprocess.Popen([str(_compile_ocr())], stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                   creationflags=subprocess.CREATE_NO_WINDOW)
        _workers.add(process)
        _read_frame(process)
        _worker.process = process
    process.stdin.write(struct.pack("<i", len(payload)))
    process.stdin.write(payload)
    process.stdin.flush()
    text = _read_frame(process)
    # The Chinese recognizer separates Han characters with artificial spaces.
    return re.sub(r"(?<=[\u3400-\u9fff]) +(?=[\u3400-\u9fff])", "", text).strip()


@atexit.register
def _shutdown():
    for process in list(_workers):
        try:
            process.stdin.close()
        except (OSError, ValueError):
            pass


def ocr_image(image):
    """Recognize a Pillow image, including tall screenshots, in the local zh-CN engine."""
    from PIL import Image, ImageOps
    image = ImageOps.exif_transpose(image)
    if image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info):
        layer = image.convert("RGBA")
        white = Image.new("RGBA", layer.size, "white")
        white.alpha_composite(layer)
        image = white
    image = image.convert("L")
    width, height = image.size
    if min(width, height) < 2:
        return ""
    # Preserve small text in long screenshots instead of fitting the whole image to one page.
    scale = min(1, 2050 / min(width, height))
    if max(width, height) / min(width, height) < 2.1:
        scale = min(scale, 2600 / max(width, height))
    if scale < 1:
        image = image.resize((max(1, round(width*scale)), max(1, round(height*scale))),
                             Image.Resampling.LANCZOS)
    width, height = image.size
    text = []
    for y in range(0, height, 2800):
        for x in range(0, width, 2800):
            tile = image.crop((max(0, x-24), max(0, y-24), min(width, x+2800), min(height, y+2800)))
            stream = io.BytesIO()
            tile.save(stream, format="BMP")
            result = _ocr_bytes(stream.getvalue())
            if result:
                text.append(result)
    return "\n".join(text)


def ocr_page(page):
    """Recognize a single PyMuPDF page; preserve scale for regular paper and posters."""
    import pymupdf
    from PIL import Image
    w, h = page.rect.width, page.rect.height
    scale = min(2.6, 3400 / max(w, h, 1))
    pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), colorspace=pymupdf.csGRAY, alpha=False)
    return ocr_image(Image.frombytes("L", (pix.width, pix.height), pix.samples))


def _recover_mpo_frame(path, image, number):
    """Find a misplaced, independently decodable JPEG near this MP index entry."""
    from PIL import Image
    expected = image.mpinfo[0xB002][number]["DataOffset"]
    data = path.read_bytes()
    radius = max(65536, round(expected * 0.05))
    candidates = [m.start() for m in re.finditer(b"\xff\xd8\xff", data)
                  if m.start() > 0 and abs(m.start() - expected) <= radius]
    for start in sorted(candidates, key=lambda offset: abs(offset - expected)):
        try:
            with Image.open(io.BytesIO(data[start:])) as candidate:
                if candidate.format != "JPEG":
                    continue
                candidate.load()
                return ocr_image(candidate)
        except (OSError, ValueError):
            continue
    raise ValueError(f"MPO 声明的第 {number+1} 幅图像损坏")


def legacy_extract(path):
    """Yield text with source-relative locations. Errors intentionally propagate to coverage reports."""
    path = Path(path)
    ext = path.suffix.lower()
    if ext in OLD_OFFICE:
        with path.open("rb") as source:
            zipped = source.read(2) == b"PK"
        if zipped and zipfile.is_zipfile(path):
            from .drive_finder_extract import extract
            # A few files carry a legacy suffix but physically contain OOXML.
            with zipfile.ZipFile(path) as archive:
                names = set(archive.namelist())
            suffix = next((suffix for name, suffix in (("word/document.xml", ".docx"),
                          ("xl/workbook.xml", ".xlsx"), ("ppt/presentation.xml", ".pptx"))
                          if name in names), None)
            if not suffix:
                raise ValueError("无法识别伪装为旧 Office 的 ZIP 内容")
            RUNTIME.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=RUNTIME) as scratch:
                renamed = Path(scratch) / ("document" + suffix)
                shutil.copyfile(path, renamed)
                yield from extract(renamed)
            return
        yield from _office(path)
    elif ext in RASTER:
        from PIL import Image, UnidentifiedImageError
        try:
            image = Image.open(path)
        except Image.DecompressionBombError:
            with path.open("rb") as source:
                if source.read(8) != b"\x89PNG\r\n\x1a\n" or path.stat().st_size > 134217728:
                    raise
            text = _ocr_bytes(path.read_bytes())
            if text:
                yield "高清图像缩略 OCR", text
            return
        except UnidentifiedImageError:
            with path.open("rb") as source:
                header = source.read(64)
            is_heif = header[4:8] == b"ftyp" and any(
                brand in header[8:] for brand in (b"heic", b"heix", b"mif1", b"hevc"))
            if ext not in {".heic", ".heif"} and not is_heif:
                raise
            converter = shutil.which("heif-convert")
            if converter:
                RUNTIME.mkdir(parents=True, exist_ok=True)
                with tempfile.TemporaryDirectory(dir=RUNTIME) as scratch:
                    dest = Path(scratch) / "image.jpg"
                    subprocess.run([converter, str(path.resolve()), str(dest)],
                                   capture_output=True, check=True, timeout=60)
                    images = sorted(Path(scratch).glob("*.jpg"))
                    if not images:
                        raise ValueError("HEIC 解码后无图片")
                    for number, item in enumerate(images, 1):
                        with Image.open(item) as decoded:
                            yield f"图像 {number} OCR", ocr_image(decoded)
            else:
                yield "图像 OCR", _ocr_bytes(path.read_bytes())
            return
        with image:
            if image.format == "JPEG":
                image.draft("L", (2200, 2200))
            seen = set()
            for index in range(getattr(image, "n_frames", 1)):
                try:
                    image.seek(index)
                    text = ocr_image(image)
                except (OSError, ValueError, SyntaxError):
                    if image.format != "MPO" or index == 0:
                        raise
                    text = _recover_mpo_frame(path, image, index)
                if text and text not in seen:
                    yield f"图像 {index+1} OCR", text
                    seen.add(text)
    elif ext in {".mobi", ".azw", ".azw3"}:
        yield from _mobi(path)
    else:
        raise ValueError("不支持的旧格式 " + ext)


def mail_attachments(message, ocr):
    """Follow MIME structure, including inline images and file archives, without exporting originals."""
    from .drive_finder import ARCHIVES, effective_ext, members, seven
    from .drive_finder_extract import EXTENSIONS as MODERN, PartialExtraction, extract

    issues = []

    def parts(parent):
        for child in parent.iter_parts():
            if child.get_content_type() == "message/rfc822":
                yield child
            elif child.is_multipart():
                yield from parts(child)
            elif (child.get_filename() or child.get_content_disposition() == "attachment"
                  or child.get_content_maintype() == "image"):
                yield child

    def suffix_for(name):
        suffix = Path(name).suffix.lower()
        return suffix if re.fullmatch(r"\.[a-z0-9]{1,12}", suffix) else ""

    def read_document(target, label):
        try:
            if target.stat().st_size == 0:
                raise ValueError("空附件（0 字节）")
            ext = effective_ext(target)
            if ext != target.suffix.lower():
                target = target.rename(target.with_suffix(ext))
            if ext in ARCHIVES:
                with tempfile.TemporaryDirectory(dir=target.parent) as inner_dir:
                    entries = list(members(target))
                    for index, (name, key, size) in enumerate(entries):
                        safe_name = name.replace(chr(92), "/")
                        if "__MACOSX" in safe_name.split("/") or Path(safe_name).name.startswith(("._", "~$")):
                            continue
                        member_label = f"{label} !/ {safe_name}"
                        yield f"{member_label} · 文件名", safe_name
                        item = Path(inner_dir) / (str(index) + suffix_for(safe_name))
                        try:
                            with item.open("wb") as output:
                                if key.startswith("zip:"):
                                    with zipfile.ZipFile(target) as archive:
                                        with archive.open(archive.infolist()[int(key[4:])]) as src:
                                            shutil.copyfileobj(src, output)
                                else:
                                    seven("x", "-so", "-spd", "-y", "--", str(target), key[3:],
                                          stdout=output, timeout=180)
                            if item.stat().st_size != size:
                                raise ValueError("附件解包长度不符")
                            yield from read_document(item, member_label)
                        except Exception as exc:
                            issues.append(f"{member_label} · {exc}")
                return
            if ext in RASTER and not ocr:
                raise ValueError("待识别内嵌图像")
            if ext in EXTENSIONS:
                passages = legacy_extract(target)
            elif ext in MODERN:
                passages = extract(target, ocr=ocr)
            else:
                raise ValueError("仅登记文件名")
            for location, value in passages:
                if value.strip():
                    yield f"{label} · {location}", value
        except Exception as exc:
            issues.append(f"{label} · {exc}")

    with tempfile.TemporaryDirectory(prefix="drive-mail-") as folder:
        for number, part in enumerate(parts(message), start=1):
            kind = part.get_content_type()
            suffix = ".eml" if kind == "message/rfc822" else (mimetypes.guess_extension(kind) or "")
            name = part.get_filename() or f"内嵌附件 {number}{suffix}"
            suffix = suffix_for(name) or suffix
            label = f"附件 {name}"
            yield f"{label} · 文件名", name
            target = Path(folder) / (str(number) + suffix)
            content = part.get_payload(decode=True)
            if kind == "message/rfc822" and content is None and part.get_payload():
                content = part.get_payload(0).as_bytes()
            target.write_bytes(content or b"")
            yield from read_document(target, label)
    if issues:
        raise PartialExtraction("，".join(issues))
