"""Personal collection rule: find saved reading material and file it under 个人收藏.

A unit is what the user thinks of as one saved item: a single file, several formats of the
same article (with the local images its HTML/Markdown uses), a folder holding exactly one
such article, or the whole Calibre library. Preview only reads materials; a per-machine
fingerprint cache lives outside Ding2026. Judgements the user makes ("不是收藏", category)
are kept by content fingerprint in 98_系统 so later previews do not ask again.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
import hashlib
import html
import json
import os
from pathlib import Path
import re
import stat
from typing import Callable, Iterable
from urllib.parse import unquote, urlsplit

from .models import PlanItem
from .readers import normalized, read_document_text

COLLECTION_RULE = "collection"
COLLECTION_DIRECTORY = "个人收藏"
CATEGORIES = ("文章与参考", "设备资料", "藏书")
SCAN_FOLDERS = ("workbuddy (1)", "90_中转")
LIBRARY_FOLDER = "转Epub"
JUDGEMENT_FILE = "98_系统/文件分发记录/个人收藏判定.json"
CACHE_FILE = "collection_fingerprints.json"

EBOOKS = {".epub", ".mobi", ".azw3", ".azw"}
READABLE = {".pdf", ".html", ".htm", ".md", ".txt"}
OFFICE = {".docx", ".doc", ".xlsx", ".xls", ".pptx", ".ppt"}
IMAGES = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
ELIGIBLE = EBOOKS | READABLE | OFFICE | IMAGES
PAGES = {".html", ".htm", ".md"}
_SKIP_DIRS = {"__pycache__", "node_modules", ".venv", "venv", ".git"}
_PRIMARY_ORDER = (".html", ".htm", ".md", ".pdf", ".txt")
BOOK_TEXT_BYTES = 1024 * 1024
PAGE_PARSE_BYTES = 8 * 1024 * 1024

_WORK_NAME = re.compile(
    r"学院|学校|我院|系部|医学.{0,4}系|健服|教研|教学|课程|人才培养|学生|学员|班级|教师|老师|职称|评优|评审|评聘|"
    r"考勤|纪要|会议|例会|通知|公示|通报|名单|汇总|统计|报名|申报|申请|审批|预算|报销|发票|合同|协议|证明|证书|"
    r"实习|毕业|答辩|新闻稿|喜报|党|团委|工会|竞赛|大赛|月报|周报|年报|总结|计划|方案|模板|登记|校企|产教|实验室|"
    r"招生|就业|绩效|考核|述职|竞聘|代表团|期末|期中|开题|作业|成绩|排课|课表|台账|交接|简历|决定|试卷|押题|职规赛|"
    r"附件\d|收据|票据|结算|报告单|告知单|保险|[〔\[【]20\d{2}[〕\]】]"
)
_WORK_TEXT = re.compile(r"成都东软学院|东软学院|健康医疗科技学院|健康学院|成东软|健康院发|各系部|各部门|教务处|人事处")
_DEVICE = re.compile(r"手册|说明书|使用说明|用户指南|快速入门|quick\s*start|user\s*(?:manual|guide)|manual|配置表|装机|datasheet|规格书", re.I)
_ARCHIVE_FIELD = re.compile(r"^(?:source_url|url|source|author|account)\s*:", re.M)
_ARCHIVED_AT = re.compile(r"^archived_at\s*:", re.M)
_HTML_IMAGE = re.compile(r"""<img\b[^>]*?\bsrc\s*=\s*["']([^"']+)["']""", re.I)
_MD_IMAGE = re.compile(r"!\[[^\]]*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
_DATE_TAIL = re.compile(r"[-_ ]*(?:20\d{2}[-_.]?\d{1,2}[-_.]?\d{1,2}|20\d{2}[-_.]\d{1,2})$")
_COPY_TAIL = re.compile(r"\s*[(（]\d+[)）]$")
_PUNCT = re.compile(r"[\s_\-·—:：|｜,，.。'\"“”‘’《》()（）\[\]【】!！?？]+")
_BAD_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _is_link(path: Path) -> bool:
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & 0x400)


def _hidden(name: str) -> bool:
    return name.startswith((".", "~$")) or name in _SKIP_DIRS


def _relative(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


def _excluded_top(name: str) -> bool:
    return name == COLLECTION_DIRECTORY or bool(re.match(r"\d{2}_", name))


# ---------------------------------------------------------------- fingerprints


class Fingerprints:
    """SHA-256 by (path, size, mtime); the cache is per machine and outside Ding2026."""

    def __init__(self, cache_dir: Path | None = None):
        if cache_dir is None:
            local = os.environ.get("LOCALAPPDATA")
            configured = os.environ.get("M20_CACHE_DIR")
            cache_dir = Path(configured) if configured else Path(local) / "M20文件分发" if local else None
        self.path = cache_dir / CACHE_FILE if cache_dir else None
        self.entries: dict[str, list] = {}
        self.dirty = False
        if self.path and self.path.is_file():
            try:
                loaded = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    self.entries = loaded
            except (OSError, ValueError):
                self.entries = {}

    def sha256(self, path: Path, info: os.stat_result | None = None) -> str:
        info = info or path.stat()
        key = os.path.normcase(str(path))
        cached = self.entries.get(key)
        if isinstance(cached, list) and cached[:2] == [info.st_size, info.st_mtime_ns]:
            return cached[2]
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        after = path.stat()
        if (after.st_size, after.st_mtime_ns) != (info.st_size, info.st_mtime_ns):
            raise ValueError("读取时文件发生变化，请重新预览")
        value = digest.hexdigest()
        self.entries[key] = [info.st_size, info.st_mtime_ns, value]
        self.dirty = True
        return value

    def save(self) -> None:
        if not (self.path and self.dirty):
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix(".tmp")
            temporary.write_text(json.dumps(self.entries, ensure_ascii=False), encoding="utf-8")
            os.replace(temporary, self.path)
            self.dirty = False
        except OSError:
            pass  # A cache that cannot be written only makes the next preview slower.


def layout_digest(entries: Iterable[tuple[str, int | None, str | None]]) -> str:
    data = json.dumps(sorted(entries, key=lambda entry: entry[0]), ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha256(data.encode("ascii")).hexdigest()


# ---------------------------------------------------------------- judgements


def judgement_path(root: Path) -> Path:
    return root / JUDGEMENT_FILE


def load_judgements(root: Path) -> dict:
    path = judgement_path(root)
    if not path.is_file():
        return {"version": 1, "entries": {}}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("entries"), dict):
        raise ValueError(f"个人收藏判定记录格式异常：{path}")
    return data


def save_judgements(root: Path, data: dict) -> None:
    path = judgement_path(root)
    for parent in [path.parent, *path.parent.parents]:
        if parent == root:
            break
        if parent.exists() and _is_link(parent):
            raise ValueError("判定记录目录含链接，请核对本地同步目录")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def record_judgements(root: str | Path, records: Iterable[dict]) -> int:
    """Each record: key, decision (collection/not_collection), optional category, name, source."""
    root = Path(root)
    data = load_judgements(root)
    count = 0
    for record in records:
        decision = record["decision"]
        if decision not in {"collection", "not_collection"}:
            raise ValueError("判定只能是 collection 或 not_collection")
        category = record.get("category", "")
        if decision == "collection" and category not in CATEGORIES:
            raise ValueError("收藏类别无效")
        entry = {"decision": decision, "name": record.get("name", ""), "source": record.get("source", "user"),
                 "updated_at": _now()}
        if decision == "collection":
            entry["category"] = category
        for extra in ("seed_item", "title"):
            if record.get(extra):
                entry[extra] = record[extra]
        data["entries"][record["key"]] = entry
        count += 1
    data["updated_at"] = _now()
    save_judgements(root, data)
    return count


def forget_judgement(root: str | Path, key: str) -> bool:
    root = Path(root)
    data = load_judgements(root)
    if data["entries"].pop(key, None) is None:
        return False
    data["updated_at"] = _now()
    save_judgements(root, data)
    return True


# ---------------------------------------------------------------- discovery


@dataclass
class Unit:
    form: str  # file | group | folder | library
    anchor: Path  # shown as the source: a file or a folder
    base: Path  # members are moved relative to this directory
    members: list[Path] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def primary(self) -> Path:
        documents = [path for path in self.members if path.suffix.lower() not in IMAGES] or self.members
        for suffix in _PRIMARY_ORDER:
            for path in documents:
                if path.suffix.lower() == suffix:
                    return path
        return documents[0] if documents else self.anchor

    @property
    def leaf(self) -> str:
        if self.form in {"file", "folder", "library"}:
            return self.anchor.name
        return self.primary.stem


def group_key(stem: str) -> str:
    value = normalized(stem).casefold().strip()
    value = re.sub(r"^workbuddy[-_ ]+", "", value)
    previous = None
    while previous != value:
        previous = value
        value = _COPY_TAIL.sub("", value)
        value = _DATE_TAIL.sub("", value).strip()
    return _PUNCT.sub("", value)


def _image_refs(page: Path) -> list[str]:
    try:
        if page.stat().st_size > PAGE_PARSE_BYTES:
            return []
        raw = page.read_bytes()
    except OSError:
        return []
    text = raw.decode("utf-8", errors="replace")
    pattern = _HTML_IMAGE if page.suffix.lower() in {".html", ".htm"} else _MD_IMAGE
    refs = []
    for value in pattern.findall(text):
        value = html.unescape(value.strip())
        parts = urlsplit(value)
        if parts.scheme or parts.netloc or value.startswith(("#", "//")):
            continue
        refs.append(unquote(parts.path))
    return refs


class _Scanner:
    def __init__(self, root: Path):
        self.root = root
        self.owners: dict[Path, set[Path]] = {}
        self.page_assets: dict[Path, list[Path]] = {}
        self.page_problems: dict[Path, list[str]] = {}
        self.page_missing: dict[Path, int] = {}

    def _note_page(self, page: Path) -> None:
        assets, problems, missing = [], [], 0
        for ref in _image_refs(page):
            candidate = Path(os.path.normpath(page.parent / ref))
            if not candidate.is_relative_to(page.parent):
                problems.append(f"引用了文章目录之外的配图：{ref}")
                continue
            if not candidate.is_file():
                missing += 1
                continue
            if _is_link(candidate):
                problems.append(f"配图是链接文件：{ref}")
                continue
            relative = candidate.relative_to(self.root)
            if len(relative.parts) > 1 and page.parent == self.root and _excluded_top(relative.parts[0]):
                problems.append(f"配图位于其他业务目录：{ref}")
                continue
            if candidate not in assets:
                assets.append(candidate)
                self.owners.setdefault(candidate, set()).add(page)
        self.page_assets[page] = assets
        self.page_problems[page] = problems
        self.page_missing[page] = missing

    def files(self, folder: Path) -> tuple[list[Path], list[Path]]:
        files, folders = [], []
        for path in sorted(folder.iterdir(), key=lambda item: item.name.casefold()):
            if _hidden(path.name):
                continue
            try:
                link = _is_link(path)
            except OSError:
                continue
            if link:
                continue
            if path.is_dir():
                folders.append(path)
            elif path.is_file():
                files.append(path)
        return files, folders

    def prepare(self, tops: list[Path], root_files: list[Path]) -> None:
        pages = [path for path in root_files if path.suffix.lower() in PAGES]
        for top in tops:
            for current, folders, names in os.walk(top):
                folders[:] = [name for name in folders if not _hidden(name)
                              and not _is_link(Path(current) / name)]
                pages += [Path(current) / name for name in names
                          if not _hidden(name) and Path(name).suffix.lower() in PAGES]
        for page in pages:
            self._note_page(page)

    def groups(self, folder: Path, files: list[Path]) -> list[Unit]:
        documents = [path for path in files if path.suffix.lower() in ELIGIBLE and path not in self.owners]
        keyed: dict[str, list[Path]] = {}
        for path in documents:
            keyed.setdefault(group_key(path.stem) or path.name.casefold(), []).append(path)
        units = []
        for paths in keyed.values():
            suffixes = [path.suffix.lower() for path in paths]
            batches = [paths] if len(set(suffixes)) == len(suffixes) else [[path] for path in paths]
            for batch in batches:
                units.append(self._group(folder, batch))
        return sorted(units, key=lambda unit: unit.anchor.name.casefold())

    def _group(self, folder: Path, documents: list[Path]) -> Unit:
        members = list(documents)
        problems, missing = [], 0
        for page in documents:
            for asset in self.page_assets.get(page, []):
                outside = self.owners.get(asset, set()) - set(documents)
                if outside:
                    problems.append(f"配图 {asset.name} 也被其他文章使用：{sorted(outside)[0].name}")
                if asset not in members:
                    members.append(asset)
            problems += self.page_problems.get(page, [])
            missing += self.page_missing.get(page, 0)
        unit = Unit("group" if len(members) > 1 else "file", documents[0], folder, members, problems)
        unit.anchor = unit.primary
        if missing:
            unit.notes.append(f"网页引用的 {missing} 张本地配图原本就缺失")
        return unit

    def folder_unit(self, folder: Path) -> Unit | None:
        everything = []
        for current, folders, names in os.walk(folder):
            for name in folders:
                if _is_link(Path(current) / name):
                    return None
            for name in names:
                path = Path(current) / name
                if _is_link(path) or not path.is_file():
                    return None
                everything.append(path)
        direct, _ = self.files(folder)
        units = self.groups(folder, direct)
        documents = [unit for unit in units if unit.members]
        if len(documents) != 1:
            return None
        unit = documents[0]
        if len(everything) < 2 or set(everything) != set(unit.members):
            return None
        return Unit("folder", folder, folder, list(unit.members), unit.problems, unit.notes)

    def walk(self, folder: Path) -> list[Unit]:
        files, folders = self.files(folder)
        units = self.groups(folder, files)
        for child in folders:
            whole = self.folder_unit(child)
            units += [whole] if whole else self.walk(child)
        return units


def discover(root: Path) -> list[Unit]:
    root_files, _ = _Scanner(root).files(root)
    tops = [root / name for name in SCAN_FOLDERS if (root / name).is_dir() and not _is_link(root / name)]
    scanner = _Scanner(root)
    scanner.prepare(tops, root_files)
    units = scanner.groups(root, root_files)
    for top in tops:
        units += scanner.walk(top)
    library = root / LIBRARY_FOLDER
    if library.is_dir() and not _is_link(library):
        members = []
        for current, folders, names in os.walk(library):
            members += [Path(current) / name for name in names]
        units.append(Unit("library", library, library, members))
    return [unit for unit in units if unit.members]


# ---------------------------------------------------------------- classification


def _head_text(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in {".md", ".txt", ".html", ".htm"}:
        try:
            with path.open("rb") as stream:
                raw = stream.read(6000)
        except OSError:
            return ""
        text = raw.decode("utf-8", errors="ignore")
        if suffix in {".html", ".htm"}:
            text = re.sub(r"<script.*?</script>|<style.*?</style>", " ", text, flags=re.S | re.I)
            text = html.unescape(re.sub(r"<[^>]+>", " ", text))
        return normalized(text)
    if suffix == ".pdf":
        return normalized(read_document_text(path)[0][:3000])
    return ""


def suggest(unit: Unit, size: int) -> tuple[str, str, str]:
    """Return (status, category, reason) without consulting saved judgements."""
    primary = unit.primary
    suffix = primary.suffix.lower()
    name = normalized(unit.anchor.name if unit.form == "folder" else primary.name)
    if unit.form == "library":
        return "ready", "藏书", "Calibre 书库，整体归入藏书"
    if suffix in EBOOKS:
        return "ready", "藏书", "电子书文件"
    work = _WORK_NAME.search(name)
    if work:
        return "work", "", f"文件名含「{work.group()}」，像工作或事务材料"
    if _DEVICE.search(name):
        return "ready", "设备资料", "文件名像设备手册或配置资料"
    if suffix in {".txt", ".md"} and size >= BOOK_TEXT_BYTES:
        return "ready", "藏书", f"长篇文本（{size / 1024 / 1024:.1f} MB），像小说或整本书"
    head = _head_text(primary) if suffix in READABLE else ""
    if suffix in PAGES and _ARCHIVE_FIELD.search(head[:3000]) and _ARCHIVED_AT.search(head[:3000]):
        return "ready", "文章与参考", "带作者、出处和归档日期的归档文章"
    if name.casefold().startswith("workbuddy-"):
        return "ready", "文章与参考", "WorkBuddy 生成或归档的资料"
    marker = _WORK_TEXT.search(head[:1500])
    if marker:
        return "work", "", f"正文开头出现「{marker.group()}」，像学校工作材料"
    if suffix in READABLE:
        return "ready", "文章与参考", "未见学校工作迹象，请确认是否收藏"
    if suffix in IMAGES:
        return "work", "", "图片默认按工作或生活照片处理；需要收藏可右键改判"
    return "work", "", "Word、Excel、演示文稿默认按工作材料处理；需要收藏可右键改判"


# ---------------------------------------------------------------- targets


def target_for(root: Path, category: str, leaf: str) -> Path:
    if category not in CATEGORIES:
        raise ValueError("收藏类别无效")
    if not leaf or Path(leaf).name != leaf or _BAD_NAME.search(leaf) or leaf in {".", ".."}:
        raise ValueError("归档名称无效")
    return root / COLLECTION_DIRECTORY / category / leaf


class _Existing:
    """Content fingerprints already under 个人收藏, read once per preview."""

    def __init__(self, root: Path, prints: Fingerprints):
        self.files: dict[str, Path] = {}
        self.containers: dict[Path, set[str]] = {}
        base = root / COLLECTION_DIRECTORY
        if base.is_dir():
            for current, folders, names in os.walk(base):
                folders[:] = [name for name in folders if not _is_link(Path(current) / name)]
                for name in names:
                    path = Path(current) / name
                    try:
                        if not _is_link(path) and path.is_file():
                            digest = prints.sha256(path)
                            self.files.setdefault(digest, path)
                            rel_parts = path.relative_to(base).parts
                            if len(rel_parts) >= 3 and rel_parts[0] in CATEGORIES:
                                container = base / rel_parts[0] / rel_parts[1]
                                self.containers.setdefault(container, set()).add(digest)
                            elif len(rel_parts) >= 2 and rel_parts[0] not in CATEGORIES:
                                container = base / rel_parts[0]
                                self.containers.setdefault(container, set()).add(digest)
                    except (OSError, ValueError):
                        continue


def destination_state(root: Path, item: PlanItem, existing: _Existing | None = None) -> tuple[str, str]:
    target = Path(item.destination)
    if target.exists() or target.is_symlink():
        return "collision", "个人收藏里已有同名文件或文件夹；不覆盖，原件保留原处"
    for parent in target.parents:
        if parent == root:
            break
        if parent.exists() and not parent.is_dir():
            return "collision", "归档路径被同名文件占用；原件保留原处"
    if existing is not None:
        if item.collection_form == "file":
            primary = item.members[0] if item.members else ""
            found = existing.files.get(item.member_hashes.get(primary, ""))
            if found:
                return "duplicate", f"个人收藏里已有相同内容：{_relative(root, found)}；原件保留原处"
        elif item.collection_form == "group":
            digests = [item.member_hashes.get(member, "") for member in item.members]
            if digests and all(digests):
                needed = set(digests)
                found_container = next(
                    (folder for folder, hashes in existing.containers.items() if needed <= hashes),
                    None,
                )
                if found_container is not None:
                    return "duplicate", f"个人收藏里已有相同内容：{_relative(root, found_container)}；原件保留原处"
    return "", ""


def apply_category(root: str | Path, item: PlanItem, category: str, existing: _Existing | None = None) -> PlanItem:
    root = Path(root)
    target = target_for(root, category, item.target_leaf)
    updated = replace(item, kind=category, destination=str(target), status="ready", manual_selection=True,
                      reason=item.reason)
    status, reason = destination_state(root, updated, existing)
    if status:
        updated.status, updated.reason = status, reason
    return updated


# ---------------------------------------------------------------- preview


def _creation_ns(info: os.stat_result) -> int:
    from .file_dates import creation_time_ns

    return creation_time_ns(info)


def scan_items(root: Path, *, bounds: tuple[int, int] | None = None, skip_sources: set[str] | None = None,
               on_progress: Callable[[str, int, int, str], None] | None = None,
               prints: Fingerprints | None = None) -> tuple[list[PlanItem], int, int]:
    """Return (items, units scanned, units outside the date range)."""
    prints = prints or Fingerprints()
    judgements = load_judgements(root)["entries"]
    skip = {os.path.normcase(path) for path in (skip_sources or set())}
    units = discover(root)
    existing = _Existing(root, prints)
    items, excluded_by_date = [], 0
    for index, unit in enumerate(units, 1):
        relative = _relative(root, unit.anchor)
        if on_progress:
            on_progress("scan", index - 1, len(units), f"正在核对个人收藏：{relative}")
        if unit.form == "file" and os.path.normcase(str(unit.anchor)) in skip:
            continue
        item = PlanItem(relative, str(unit.anchor), rule="collection", collection_form=unit.form,
                        is_directory=unit.form != "file", target_leaf=unit.leaf)
        try:
            infos = {path: path.stat() for path in unit.members}
            if bounds:
                created = max(_creation_ns(info) for info in infos.values())
                item.creation_time_ns = created
                if not bounds[0] <= created <= bounds[1]:
                    excluded_by_date += 1
                    continue
            ordered = [unit.primary] + sorted((path for path in unit.members if path != unit.primary),
                                              key=lambda path: str(path).casefold())
            item.members = [_relative(root, path) for path in ordered]
            item.member_hashes = {_relative(root, path): prints.sha256(path, infos[path]) for path in ordered}
            item.size = sum(info.st_size for info in infos.values())
            item.mtime_ns = max(info.st_mtime_ns for info in infos.values())
            if unit.form == "file":
                item.sha256 = item.member_hashes[item.members[0]]
            else:
                item.sha256 = layout_digest(
                    (path.relative_to(unit.base).as_posix(), infos[path].st_size, item.member_hashes[_relative(root, path)])
                    for path in unit.members)
            item.collection_key = f"library:{relative}" if unit.form == "library" else item.sha256
            item.status, item.kind, item.reason = _judge(unit, item, judgements, infos)
            notes = [*unit.notes]
            if unit.form == "group":
                images = sum(path.suffix.lower() in IMAGES for path in unit.members)
                pictures = f"（含 {images} 张网页配图）" if images else ""
                notes.insert(0, f"同一篇的 {len(unit.members)} 个文件{pictures}一起移入同名文件夹")
            elif unit.form == "folder":
                notes.insert(0, f"整个文件夹只有这一篇（{len(unit.members)} 个文件），整包移动")
            if notes:
                item.reason += "；" + "；".join(notes)
            if unit.problems and item.status == "ready":
                item.status = "review"
                item.reason = "；".join(dict.fromkeys(unit.problems)) + "；原件保留原处"
            if item.status == "ready":
                item.manual_selection = True
                item.destination = str(target_for(root, item.kind, item.target_leaf))
                status, reason = destination_state(root, item, existing)
                if status:
                    item.status, item.reason = status, reason
        except Exception as exc:
            item.status, item.reason = "review", f"无法安全预览：{exc}"
        items.append(item)
        if on_progress:
            on_progress("scan", index, len(units), f"已核对：{relative}")
    seen: dict[str, str] = {}
    for item in items:
        if item.status != "ready":
            continue
        if item.collection_key in seen:
            item.status = "duplicate"
            item.reason = f"与本批 {seen[item.collection_key]} 内容相同；先处理该项，当前原件保留原处"
        else:
            seen[item.collection_key] = item.name
    prints.save()
    return items, len(units), excluded_by_date


def _judge(unit: Unit, item: PlanItem, judgements: dict, infos: dict) -> tuple[str, str, str]:
    own = judgements.get(item.collection_key)
    if own and own.get("decision") == "not_collection":
        return "excluded", "", "已标记为不是收藏"
    if own and own.get("decision") == "collection" and own.get("category") in CATEGORIES:
        label = "第一批已确认的个人收藏" if own.get("source") == "seed" else "此前已确认为个人收藏"
        return "ready", own["category"], label
    if unit.form != "library":
        for digest in item.member_hashes.values():
            entry = judgements.get(digest)
            if entry and entry.get("decision") == "collection" and entry.get("category") in CATEGORIES:
                label = "第一批已确认的个人收藏" if entry.get("source") == "seed" else "此前已确认为个人收藏"
                return "ready", entry["category"], label
    return suggest(unit, infos[unit.primary].st_size)


# ---------------------------------------------------------------- execution


def _verify_members(root: Path, item: PlanItem, normal_path) -> dict[Path, str]:
    expected = {}
    for relative in item.members:
        path = normal_path(root / relative, root=root)
        if path.is_relative_to(root / COLLECTION_DIRECTORY):
            raise ValueError("原件已在个人收藏内")
        if not path.is_file():
            raise FileNotFoundError(relative)
        expected[path] = item.member_hashes[relative]
    return expected


def execute_item(root: Path, item: PlanItem, log) -> None:
    """Move one confirmed unit; re-verify content and destination before and after."""
    from . import engine

    if item.kind not in CATEGORIES or item.collection_form not in {"file", "group", "folder", "library"}:
        item.status, item.reason = "changed", "收藏类别或形式无效，请重新预览"
        return
    source = engine._normal_path(Path(item.source), root=root)
    target = engine._normal_path(target_for(root, item.kind, item.target_leaf), root=root)
    if target != Path(item.destination):
        item.status, item.reason = "changed", "目标与预览不一致，请重新预览"
        return
    try:
        expected = _verify_members(root, item, engine._normal_path)
    except FileNotFoundError as missing:
        item.status, item.reason = "changed", f"原件已不在原处：{missing}；请重新预览"
        return
    actual = {path: engine._hash_file(path) for path in expected}  # always rehash at execution
    if actual != expected:
        item.status, item.reason = "changed", "预览后内容已变化，请重新预览；本次未移动"
        return
    if item.collection_form in {"folder", "library"}:
        everything = {Path(current) / name for current, _, names in os.walk(source) for name in names}
        if everything != set(expected):
            item.status, item.reason = "changed", "文件夹内文件已增减，请重新预览；本次未移动"
            return
    status, reason = destination_state(root, item)
    if status:
        item.status, item.reason = status, reason
        return
    engine._write_record(log, "planned", file=_record(item))
    target.parent.mkdir(parents=True, exist_ok=True)
    engine._normal_path(target, root=root)
    if item.collection_form in {"folder", "library"}:
        engine._move_directory_no_replace(source, target)
        moved = {target / path.relative_to(source): digest for path, digest in expected.items()}
    elif item.collection_form == "file":
        with engine._read_locked(source, for_move=True) as stream:
            if engine._hash_stream(stream) != item.sha256:
                raise ValueError("执行前原件已替换，请重新预览")
            engine._move_no_replace(source, target, stream)
        moved = {target: item.sha256}
    else:
        base = source.parent
        target.mkdir()
        moved = {}
        for path, digest in expected.items():
            destination = engine._normal_path(target / path.relative_to(base), root=root)
            destination.parent.mkdir(parents=True, exist_ok=True)
            try:
                with engine._read_locked(path, for_move=True) as stream:
                    if engine._hash_stream(stream) != digest:
                        raise ValueError(f"{path.name} 执行前已变化")
                    engine._move_no_replace(path, destination, stream)
            except Exception as exc:
                engine._write_record(log, "collection_partial", file=_record(item),
                                     moved=[_relative(root, done) for done in moved])
                item.status = "error"
                item.reason = (f"已移动 {len(moved)}/{len(expected)} 个文件后中断：{exc}；"
                               "已移动的文件在目标文件夹，其余留在原处，请按记录核对")
                return
            moved[destination] = digest
    try:
        bad = [path for path, digest in moved.items() if engine._hash_file(path) != digest]
    except OSError as exc:
        item.status, item.reason = "error", f"已移至个人收藏，但校验时无法读取：{exc}；请按记录核对"
        return
    if bad:
        item.status, item.reason = "error", f"已移至个人收藏，但 {len(bad)} 个文件校验未通过，请按记录核对"
        return
    item.status = "moved"
    count = len(moved)
    item.reason = (f"已归入 {COLLECTION_DIRECTORY}/{item.kind}，{count} 个文件内容校验一致"
                   if count > 1 else f"已归入 {COLLECTION_DIRECTORY}/{item.kind}，内容校验一致")


def _record(item: PlanItem) -> dict:
    return asdict(item)
