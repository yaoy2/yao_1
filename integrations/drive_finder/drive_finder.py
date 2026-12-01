"""Inventory and search a local Drive directory. All writes are to the index."""

import argparse
import collections
import csv
import concurrent.futures as futures
from contextlib import closing, contextmanager, nullcontext
import datetime
import functools
import gzip
import hashlib
import json
import itertools
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
import zipfile

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    __package__ = "integrations.drive_finder"

from .paths import DATA_DIR, DB, file_lock
from .drive_finder_extract import EXTENSIONS as MODERN

ARCHIVES = {".zip", ".rar", ".7z", ".tgz", ".tar", ".gz"}
IMAGES = set(".jpg .jpeg .png .tif .tiff .bmp .webp .gif .heic .jfif".split())
OLD = set(".xls .doc .ppt .wps .et .dps .rtf .mobi .azw .azw3".split())
NATIVE = {".gdoc", ".gsheet", ".gslides"}
SEVEN = shutil.which("7z") or str(Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "7-Zip/7z.exe")
SCHEMA = """
CREATE TABLE IF NOT EXISTS files(
 id INTEGER PRIMARY KEY AUTOINCREMENT, path TEXT UNIQUE NOT NULL,
 ext TEXT NOT NULL, size INTEGER NOT NULL, mtime_ns INTEGER NOT NULL,
 source TEXT NOT NULL, member TEXT NOT NULL DEFAULT '', status TEXT NOT NULL,
 detail TEXT NOT NULL DEFAULT '', revision INTEGER NOT NULL DEFAULT 1,
 digest TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS chunks(id INTEGER PRIMARY KEY AUTOINCREMENT,
 file_id INTEGER NOT NULL REFERENCES files ON DELETE CASCADE, loc TEXT NOT NULL, body TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS chunks_file_id ON chunks(file_id);
CREATE INDEX IF NOT EXISTS files_digest ON files(digest,ext);
CREATE TABLE IF NOT EXISTS scan_errors(path TEXT,reason TEXT);
CREATE TABLE IF NOT EXISTS info(key TEXT PRIMARY KEY,value TEXT);
"""


def connect(db=DB):
    con = sqlite3.connect(db, timeout=120)
    con.execute("pragma foreign_keys=on")
    return con


def initial_status(ext):
    if ext in ARCHIVES:
        return "container"
    if ext in NATIVE:
        return "cloud_pointer"
    if ext in IMAGES:
        return "ocr_pending"
    if ext in MODERN or ext in OLD:
        return "pending"
    return "name_only"


def zip_name(info):
    name = info.filename
    if not info.flag_bits & 0x800:
        for codec in ("utf-8", "gbk"):
            try:
                return name.encode("cp437").decode(codec)
            except UnicodeError:
                continue
    return name


def seven(*args, **kwargs):
    return subprocess.run([SEVEN, *args], check=True, stdin=subprocess.DEVNULL,
                          stderr=subprocess.PIPE, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                          **kwargs)


def members(path):
    if path.suffix.lower()==".gz":
        if path.name.lower().endswith(".tar.gz"):
            with tarfile.open(path,"r|gz") as archive:
                for item in archive:
                    if item.isfile():
                        yield item.name,"tar:"+item.name,item.size
        else:
            with gzip.open(path,"rb") as data:
                size=sum(len(part) for part in iter(lambda:data.read(1024*1024),b""))
            yield path.stem,"gzip:",size
        return
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as archive:
            for i, item in enumerate(archive.infolist()):
                if not item.is_dir():
                    yield zip_name(item), "zip:" + str(i), item.file_size
        return
    listing = seven("l", "-ba", "-slt", "-sccUTF-8", "--", str(path),
                    stdout=subprocess.PIPE, timeout=120).stdout.decode("utf-8-sig")
    for block in listing.replace("\r\n", "\n").strip().split("\n\n"):
        fields = dict(line.split(" = ", 1) for line in block.splitlines() if " = " in line)
        if "Path" in fields and fields.get("Folder") != "+" and not fields.get("Attributes", "").startswith("D"):
            yield fields["Path"], "7z:" + fields["Path"], int(fields.get("Size") or 0)


def effective_ext(path):
    ext = path.suffix.lower()
    if not ext and path.name.upper() in {"README","LICENSE","LICENCE","NOTICE","COPYING","AUTHORS","CHANGELOG","CHANGES","HISTORY","CREDITS","INSTALL","TODO"}:
        return ".txt"
    if not ext and not path.name.startswith(".") and any(ord(char)>127 for char in path.name):
        try:
            with path.open("rb") as stream:
                head=stream.read(2048)
            if head.lstrip().startswith((b"{",b"[")):
                return ".json"
            if head and b"\x00" not in head and head.decode("utf-8",errors="ignore").strip() and (
                sum(c>=32 or c in (9,10,13) for c in head)/len(head)>.98):
                return ".txt"
        except OSError:
            pass
    if ext in ARCHIVES or ext in {".docx",".xlsx",".pptx",".tmp"}:
        try:
            with path.open("rb") as stream:
                head=stream.read(8)
            if head.startswith(b"%PDF-"):
                return ".pdf"
            old_formats={".docx":".doc",".xlsx":".xls",".pptx":".ppt"}
            if ext in old_formats and head==bytes.fromhex("d0cf11e0a1b11ae1"):
                return old_formats[ext]
            if ext==".tmp" and head.startswith(b"PK"):
                with zipfile.ZipFile(path) as archive:
                    for name,kind in (("word/document.xml",".docx"),("xl/workbook.xml",".xlsx"),("ppt/presentation.xml",".pptx")):
                        if name in archive.NameToInfo:
                            return kind
        except (OSError,zipfile.BadZipFile):
            pass
    return ext


def scan(con, root):
    if not root.is_dir():
        raise FileNotFoundError(root)
    bound = con.execute("select value from info where key='root'").fetchone()
    if bound and Path(bound[0]) != root:
        raise ValueError("此索引已绑定其他目录")
    now = set()
    failures = []
    protected = set()
    old = {r[0]:r[1:] for r in con.execute("select path,size,mtime_ns,status,source from files")}
    old_members = collections.defaultdict(list)
    members_by_key = {}
    for rel, src, member in con.execute("select path,source,member from files where member!=''"):
        old_members[src].append(rel)
        members_by_key[src,member] = rel
    version = "5"
    rebuild_archives = con.execute("select value from info where key='archive_version'").fetchone() != (version,)
    cache = con.execute("pragma database_list").fetchone()[2]
    cache = Path(cache).parent / "archive-cache"

    def archive_members(physical, prefix, key_prefix, src, mtime):
        for name, key, size in members(physical):
            member_path = name.replace(chr(92), "/")
            entry = prefix + "!/" + member_path
            if entry in now:
                entry += " [member " + key + "]"
            member_ext = Path(member_path).suffix.lower()
            full_key = key_prefix + key
            if member_ext in {".jsn",".geojson"}:
                member_ext=".json"
            if member_ext==".ai":
                with materialize(root,src,full_key,member_ext,size,cache) as artwork:
                    with artwork.open("rb") as data:
                        if data.read(5)==b"%PDF-":
                            member_ext=".pdf"
            previous = members_by_key.get((src, full_key))
            if previous and previous != entry and entry not in old:
                con.execute("update files set path=?,revision=revision+1 where path=?", (entry,previous))
                old[entry] = old.pop(previous)
            save(entry, member_ext, size, mtime, src, full_key)
            if entry in old and old[entry][2]=="name_only" and member_ext in MODERN:
                con.execute("update files set ext=?,status='pending',revision=revision+1 where path=?",(member_ext,entry))
            if "__MACOSX" in member_path.split("/") or Path(member_path).name.startswith("._"):
                con.execute("delete from chunks where file_id=(select id from files where path=? and status!='system_metadata')",(entry,))
                con.execute("update files set status='system_metadata',detail='',revision=revision+1 where path=? and status!='system_metadata'",(entry,))
            elif member_ext in ARCHIVES:
                try:
                    cache.mkdir(exist_ok=True)
                    with materialize(root,src,full_key,member_ext,size,cache) as temporary:
                        if effective_ext(temporary)==".pdf":
                            con.execute("update files set ext='.pdf',status='pending',revision=revision+1 where path=? and ext!='.pdf'",(entry,))
                            continue
                        digest = fingerprint(temporary)
                        copy = cache / (digest + member_ext)
                        if not copy.is_file():
                            shutil.copyfile(temporary,copy)
                    archive_members(copy,entry,"nested:"+copy.name+"|",src,mtime)
                    con.execute("update files set status='container',detail='' where path=?",(entry,))
                except Exception as exc:
                    failures.append((entry, str(exc)))
                    con.execute("update files set status='archive_error',detail=? where path=?",(str(exc),entry))

    def save(rel, ext, size, mtime, src, key="", detail=""):
        # Unchanged entries retain their original passages and revision.
        now.add(rel)
        if rel in old and old[rel][:2] == (size, mtime) and old[rel][2] != "unreachable":
            return False
        status = "system_metadata" if Path(rel).name.startswith("~$") else initial_status(ext)
        con.execute("""insert into files(path,ext,size,mtime_ns,source,member,status,detail) values(?,?,?,?,?,?,?,?)
                    on conflict(path) do update set size=excluded.size,mtime_ns=excluded.mtime_ns,ext=excluded.ext,member=excluded.member,
                    status=excluded.status,detail=excluded.detail,digest='',revision=files.revision+1""",
                    (rel, ext, size, mtime, src, key, status, detail))
        con.execute("delete from chunks where file_id=(select id from files where path=?)", (rel,))
        return True

    def inaccessible(e):
        rel = Path(e.filename).relative_to(root).as_posix()
        if rel == ".":
            raise OSError(f"无法列出原件根目录：{root}") from e
        failures.append((rel, str(e)))
        protected.add(rel)

    for directory, folders, leaves in os.walk(root, onerror=inaccessible):
        # If the user indexes a parent of the application, exclude the
        # generated database, cache and model directory from its own corpus.
        data_folder = cache.parent
        if Path(directory) == data_folder.parent:
            folders[:] = [name for name in folders if Path(directory) / name != data_folder]
        for filename in leaves:
            path = Path(directory) / filename
            rel = path.relative_to(root).as_posix()
            try:
                st = path.stat()
            except OSError as exc:
                inaccessible(exc)
                continue
            ext = effective_ext(path)
            changed = save(rel, ext, st.st_size, st.st_mtime_ns, rel)
            if not changed and ext!=path.suffix.lower():
                con.execute("update files set ext=?,status='pending',detail='',revision=revision+1 where path=? and ext!=?",(ext,rel,ext))
            if ext not in ARCHIVES:
                continue
            if not changed and not rebuild_archives and old[rel][2] == "container":
                now.update(old_members[rel])
                continue
            try:
                archive_members(path,rel,"",rel,st.st_mtime_ns)
                con.execute("update files set status='container',detail='' where path=?", (rel,))
            except Exception as exc:
                failures.append((rel, str(exc)))
                protected.add(rel + "!")
                con.execute("update files set status='archive_error',detail=? where path=?", (str(exc),rel))
    for path in old.keys() - now:
        if any(path == prefix or path.startswith(prefix + "/") for prefix in protected):
            con.execute("update files set status='unreachable',revision=revision+1 where path=? and status!='unreachable'", (path,))
        else:
            con.execute("delete from files where path=?", (path,))
    con.execute("delete from scan_errors")
    # Permissions can change without altering a file's size or timestamp.
    for ident,src,ext in con.execute("""select id,source,ext from files where member='' and status='error'
            and (detail like '%Permission denied%' or detail like '%拒绝访问%')""").fetchall():
        try:
            with (root/src).open("rb") as stream:
                stream.read(1)
        except OSError:
            continue
        con.execute("update files set status=?,detail='',revision=revision+1 where id=?",(initial_status(ext),ident))
    for ident,rel in con.execute("select id,path from files where status!='system_metadata' and path like '%~$%'").fetchall():
        if Path(rel).name.startswith("~$"):
            con.execute("delete from chunks where file_id=?",(ident,))
            con.execute("update files set status='system_metadata',detail='Office 临时锁文件',revision=revision+1 where id=?",(ident,))
    con.executemany("insert into scan_errors values(?,?)", failures)
    con.executemany("insert or replace into info values(?,?)", [
        ("root",str(root)), ("archive_version",version),
        ("scanned",datetime.datetime.now().astimezone().isoformat(timespec="seconds"))])
    con.commit()
    print(f"盘点 {len(now)} 条路径（含压缩包成员），访问或解包异常 {len(failures)} 条。", flush=True)


@functools.lru_cache(maxsize=3)
def open_zip(path):
    return zipfile.ZipFile(path)


@contextmanager
def materialize(root, source, member, ext, size, cache=None):
    path = root / source
    if not member:
        if path.suffix.lower()==ext:
            yield path
            return
        with tempfile.TemporaryDirectory(prefix="drive-finder-") as folder:
            dest = Path(folder)/("document"+ext)
            shutil.copyfile(path,dest)
            yield dest
            return
    if member.startswith("nested:"):
        name,member=member[7:].split("|",1)
        path=(cache or DATA_DIR/"archive-cache") / name
    with tempfile.TemporaryDirectory(prefix="drive-finder-") as folder:
        dest = Path(folder) / ("member" + ext)
        with dest.open("wb") as out:
            if member.startswith("zip:"):
                archive = open_zip(path)
                with archive.open(archive.infolist()[int(member[4:])]) as data:
                    shutil.copyfileobj(data, out)
            elif member.startswith("tar:"):
                with tarfile.open(path,"r|gz") as tar:
                    for item in tar:
                        if item.isfile() and item.name==member[4:]:
                            with tar.extractfile(item) as data:
                                shutil.copyfileobj(data,out)
                            break
                    else:
                        raise FileNotFoundError(member[4:])
            elif member=="gzip:":
                with gzip.open(path,"rb") as data:
                    shutil.copyfileobj(data,out)
            else:
                seven("x", "-so", "-spd", "-y", "--", str(path), member[3:], stdout=out, timeout=180)
        if dest.stat().st_size != size:
            raise ValueError("解包长度核验失败")
        yield dest


def split_passage(text, width=1400, overlap=100):
    text = text.replace("\x00", "").strip()
    start = 0
    while start < len(text):
        end = min(len(text), start+width)
        if end < len(text):
            cut = max(text.rfind(mark, start+width//2, end) for mark in ("\n", "。", " "))
            if cut >= 0:
                end = cut+1
        yield text[start:end]
        if end == len(text):
            break
        start = end-overlap


def worker(task):
    root, source, member, ext, size, mtime, ocr, cache = task
    passages = []
    try:
        with materialize(root, source, member, ext, size,cache) as path:
            if ext in OLD or ext in IMAGES:
                from .drive_finder_legacy import legacy_extract
                pairs = legacy_extract(path)
            else:
                from .drive_finder_extract import extract
                pairs = extract(path, ocr=True) if ocr else extract(path)
            for loc, body in pairs:
                for part in split_passage(body):
                    passages.append((str(loc),part))
        if (root/source).stat().st_mtime_ns != mtime:
            return "changed", "提取期间原件有更新，须刷新", []
        return ("indexed" if passages else "no_text"), "", passages
    except Exception as exc:
        return ("partial" if passages or type(exc).__name__=="PartialExtraction" else "error"), str(exc)[:4000], passages


def fingerprint(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def fingerprint_duplicates(con,root,jobs):
    cache=Path(con.execute("pragma database_list").fetchone()[2]).parent/"archive-cache"
    rows=con.execute("""with candidates as
        (select ext,size from files where status in ('indexed','partial','no_text')
        group by ext,size having count(*)>1)
        select id,source,member,f.ext,f.size,mtime_ns from files f join candidates c
        on f.ext=c.ext and f.size=c.size where digest='' and status in ('indexed','partial','no_text')
        order by source,member""").fetchall()

    def digest_row(row):
        ident,source,member,ext,size,mtime=row
        try:
            with materialize(root,source,member,ext,size,cache) as path:
                value=fingerprint(path)
            if (root/source).stat().st_mtime_ns == mtime:
                return value,ident
        except (OSError,ValueError,RuntimeError,subprocess.SubprocessError,zipfile.BadZipFile):
            pass
        return "",ident

    with futures.ThreadPoolExecutor(max_workers=jobs) as pool:
        pending = iter(rows)
        while batch := list(itertools.islice(pending, max(32, 2*jobs))):
            for result in pool.map(digest_row, batch):
                if result[0]:
                    con.execute("update files set digest=? where id=?",result)
    con.commit()
    print(f"候选副本校验 {len(rows)} 条",flush=True)


def extract_all(con, root, phase, jobs, only, selected_status=None):
    cond = {"text":"status in ('pending','changed')", "ocr":"(status='ocr_pending' or (status in ('partial','no_text') and ext in ('.pdf','.pptx','.docx','.docm') and detail not like 'OCR:%'))",
            "retry":"status in ('error','partial','ocr_pending','pending','changed','no_text')",
            "reindex":"status in ('indexed','error','partial','ocr_pending','pending','changed','no_text')"}[phase]
    if phase=="reindex" and not only:
        raise ValueError("重读正文须用 --ext 指定格式")
    params = []
    if only:
        cond += " and ext in (" + ",".join("?" for _ in only) + ")"
        params.extend(only)
    if selected_status:
        cond += " and status in (" + ",".join("?" for _ in selected_status) + ")"
        params.extend(selected_status)
    rows = con.execute("select id,source,member,ext,size,mtime_ns,digest from files where "+cond+
                       " order by member!='', (ext in ('.pptx','.pdf')), size",params).fetchall()
    groups = collections.defaultdict(list)
    duplicate_sizes = collections.Counter((r[3],r[4]) for r in rows if not r[2])
    for row in rows:
        ident, source, member, ext, size, mtime, digest = row
        if not member and not digest and duplicate_sizes[(ext,size)]>1:
            try:
                digest = fingerprint(root/source)
                con.execute("update files set digest=? where id=?", (digest,ident))
            except OSError:
                pass
        groups[(ext,digest or ident)].append(row)
    con.commit()
    if not rows:
        return
    tasks = iter(groups.values())
    cache = Path(con.execute("pragma database_list").fetchone()[2]).parent/"archive-cache"
    done = 0
    print(f"{phase} 待处理 {len(rows)} 条，独立内容 {len(groups)} 组",flush=True)
    def queue_one(pool, active):
        batch = next(tasks,None)
        if batch is not None:
            _, src, member, ext, size, mt, _ = batch[0]
            active[pool.submit(worker,(root,src,member,ext,size,mt,phase!='text',cache))] = batch
    with futures.ProcessPoolExecutor(max_workers=jobs) as pool:
        active = {}
        for _ in range(jobs*2):
            queue_one(pool, active)
        last = time.monotonic()
        while active:
            ready, _ = futures.wait(active, return_when=futures.FIRST_COMPLETED)
            for future in ready:
                batch = active.pop(future)
                status, reason, chunks = future.result()
                if phase!="text" and status in ("partial","no_text"):
                    reason = "OCR: " + reason
                for ident, src, member, ext, size, mt, digest in batch:
                    try:
                        intact=(root/src).stat().st_mtime_ns==mt
                    except OSError:
                        intact=False
                    if not intact:
                        con.execute("update files set status='changed',detail='建立索引时原件发生变化',revision=revision+1 where id=?",(ident,))
                        continue
                    if phase!="text" and not chunks and status in ("error","partial") and con.execute(
                        "select 1 from chunks where file_id=? limit 1",(ident,)).fetchone():
                        con.execute("update files set status='partial',detail=?,revision=revision+1 where id=?",("OCR: "+reason.removeprefix("OCR: "),ident))
                        continue
                    con.execute("delete from chunks where file_id=?", (ident,))
                    con.executemany("insert into chunks(file_id,loc,body) values(?,?,?)",
                                    ((ident,loc,body) for loc,body in chunks))
                    con.execute("update files set status=?,detail=?,revision=revision+1 where id=?", (status,reason,ident))
                done += len(batch)
                queue_one(pool, active)
            if time.monotonic()-last >= 3 or not active:
                con.commit()
                print(f"{phase} {done}/{len(rows)}",flush=True)
                last = time.monotonic()


def status(con):
    print("最近盘点",dict(con.execute("select * from info")).get("scanned"))
    for scope, cond in (("磁盘文件","member=''"),("压缩包成员","member!=''")):
        print(scope,dict(con.execute(f"select status,count(*) from files where {cond} group by status")))
    print("正文片段",con.execute("select count(*) from chunks").fetchone()[0])
    print("盘点异常",con.execute("select count(*) from scan_errors").fetchone()[0])


STATUS = {"indexed":"已有正文","partial":"部分可读","error":"读取失败","no_text":"未提取到文字",
          "cloud_pointer":"云端快捷方式","unreachable":"无法访问","changed":"需更新","archive_error":"解包失败",
          "ocr_pending":"待识别","pending":"待提取"}


def coverage(con,folder):
    rows = con.execute("""select path,status,detail from files where status in
        ('partial','error','no_text','cloud_pointer','unreachable','archive_error','changed','pending','ocr_pending')
        order by status,path""")
    target=folder/"覆盖明细.csv"
    temporary=target.with_suffix(".tmp")
    with temporary.open("w",encoding="utf-8-sig",newline="") as f:
        writer=csv.writer(f)
        writer.writerow(("相对路径","状态","说明"))
        for path,reason in con.execute("select path,reason from scan_errors"):
            writer.writerow((path,"目录或压缩包无法列出",reason))
        for path,state,detail in rows:
            if state=="cloud_pointer" and not detail:
                detail="本地仅存云端文件指针"
            writer.writerow((path,STATUS[state],detail))
    temporary.replace(target)
    print("覆盖明细",target)


def bound_root(database):
    if not database.is_file():
        return None
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='info'").fetchone():
            return None
        row = conn.execute("SELECT value FROM info WHERE key='root'").fetchone()
        return Path(row[0]) if row else None


def main(argv=None):
    parser = argparse.ArgumentParser(description="本地文档自然语言检索")
    parser.add_argument("action", choices=["scan", "extract", "build", "refresh", "search",
                                           "status", "issues", "fingerprint", "report"])
    parser.add_argument("query", nargs="?")
    parser.add_argument("--root", type=Path, help="原件目录。首次建立索引时指定，随后沿用已有绑定")
    parser.add_argument("--db", type=Path, default=DB, help="本地索引数据库")
    parser.add_argument("--phase", choices=["text", "ocr", "retry", "reindex"], default="text")
    parser.add_argument("--ext", nargs="+")
    parser.add_argument("--status", nargs="+")
    parser.add_argument("--jobs", type=int, default=6)
    parser.add_argument("--limit", type=int, default=6)
    args = parser.parse_args(argv)
    database = args.db.expanduser().resolve()
    if args.jobs < 1:
        parser.error("--jobs 至少为 1")
    if args.action not in {"refresh", "scan"} and not database.is_file():
        parser.error("找不到索引，请先运行 refresh --root 指定原件目录")
    if args.action == "search":
        from .drive_finder_search import search
        if not args.query:
            parser.error("请填写查找描述")
        print(json.dumps(search(database, args.query, args.limit), ensure_ascii=False, indent=2))
        return
    if args.action == "build":
        from .drive_finder_search import build
        print(build(database))
        return

    root = None
    if args.action in {"scan", "extract", "refresh", "fingerprint"}:
        bound = bound_root(database)
        selected = args.root or os.environ.get("DRIVE_FINDER_ROOT") or bound
        if not selected:
            parser.error("首次建库请使用 --root 指定原件目录，或设置 DRIVE_FINDER_ROOT")
        root = Path(selected).expanduser().resolve()
        if bound and root != bound:
            parser.error("这个数据库已绑定另一个原件目录，请为新目录指定不同的 --db")
        if not root.is_dir():
            parser.error(f"原件目录当前无法访问：{root}")
        if root == database.parent:
            parser.error("请选择独立的索引数据目录，原件目录和数据库所在目录不能是同一目录")

    readonly = args.action in {"status", "issues"}
    if not readonly:
        database.parent.mkdir(parents=True, exist_ok=True)
    lock = nullcontext() if readonly else file_lock(database.with_name("refresh.lock"))
    with lock:
        connection = (sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) if readonly else connect(database))
        with closing(connection) as con, con:
            if args.action in {"scan", "refresh"}:
                con.execute("pragma journal_mode=wal")
                con.executescript(SCHEMA)
                scan(con, root)
            if args.action in {"extract", "refresh"}:
                phases = ("text", "ocr") if args.action == "refresh" else (args.phase,)
                for phase in phases:
                    extract_all(con, root, phase, args.jobs, args.ext, args.status)
            if args.action in {"refresh", "fingerprint"}:
                fingerprint_duplicates(con, root, args.jobs)
            if args.action in {"report", "refresh"}:
                coverage(con, database.parent)
            if args.action == "issues":
                for row in con.execute("select path,reason from scan_errors union all select path,status||' '||detail "
                                       "from files where status in ('error','partial','archive_error','unreachable',"
                                       "'cloud_pointer','changed','nested_archive')"):
                    print(*row, sep="\t")
            else:
                status(con)
        if args.action == "refresh":
            from .drive_finder_search import build
            print(build(database))


if __name__ == "__main__":
    main()
