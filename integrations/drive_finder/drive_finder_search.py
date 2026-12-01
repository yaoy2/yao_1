"""Local full-text and Chinese semantic search for a Drive Finder index."""

from __future__ import annotations

import contextlib
import functools
import hashlib
import itertools
import os
from pathlib import Path, PurePosixPath
import re
import sqlite3
import unicodedata
import uuid


from .paths import RUNTIME, file_lock

import numpy as np
from tokenizers import Tokenizer
import onnxruntime as ort
from usearch.index import Index


WORDS = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]+|[^\W_]+", re.UNICODE)
CJK = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]")
FILLER = re.compile(
    r"有没有|我记不清|我记得|好像是|似乎是|帮我找找|帮我找|帮我搜|帮忙找|"
    r"想找|找一找|找一下|找找|我想查|给我搜|哪一份|那一份|那一篇|那份|那篇|一份|一篇|"
    r"提到过|写到过|讲的是|说的是|里面说|里面写|内容是|大概是|关于|有关|之前有|以前有"
)
STOP = set(("一个 这个 那个 还有 好像 似乎 里面 相关 文档 文件 材料 什么 怎么 如何 是在 提到 说过 "
            "an and are as at be by did do does for from had has have how in into is it me of on or "
            "should that the their this to was were what which who with would").split())
SYNONYMS = (
    ("报销", "发票", "票据", "报账"),
    ("超支", "花超", "预算执行", "经费使用"),
    ("出勤", "到岗", "签到", "考勤", "缺勤"),
    ("开会", "会议", "例会", "纪要"),
    ("花了多少钱", "花销", "开支", "支出", "费用"),
    ("毕业设计", "毕业论文", "毕设"),
    ("信息泄露", "信息泄漏", "数据泄露", "隐私"),
    ("钱从哪来", "筹资", "融资", "资金来源"),
    ("收不回来", "回款", "应收账款", "坏账"),
    ("念错", "读错", "读音", "发音", "拼音", "注音", "易错", "错字"),
    ("榜单", "排名", "排行榜", "百强", "ranking", "leaderboard"),
    ("机器学习", "machine learning"), ("人工智能", "artificial intelligence", "ai"),
)
INDEX_VERSION = "fts-bigram-full-bge-zh-v1.5-r1"


def _terms(text):
    normal = unicodedata.normalize("NFKC", text).casefold()
    for match in WORDS.finditer(normal):
        word = match.group()
        if CJK.match(word):
            if len(word) == 1:
                yield word
            else:
                yield from (word[i:i+2] for i in range(len(word)-1))
        else:
            # Separate an ASCII prefix from adjacent Chinese characters.
            # Python's Unicode word-class also accepts CJK.
            parts = re.split(r"([\u3400-\u9fff\uf900-\ufaff]+)", word)
            for part in filter(None, parts):
                if CJK.match(part):
                    if len(part) == 1:
                        yield part
                    else:
                        yield from (part[i:i+2] for i in range(len(part)-1))
                else:
                    yield part[:100]


def _query_terms(query):
    main = [t for t in _terms(FILLER.sub(" ", query)) if t not in STOP and (len(t)>1 or t.isdigit())]
    extra = []
    normal = query.casefold()
    for group in SYNONYMS:
        if any(word in normal for word in group):
            extra.extend(itertools.chain.from_iterable(_terms(word) for word in group))
    return list(dict.fromkeys(main or _terms(query)))[:64], list(dict.fromkeys(extra))[:32]


def _read_db(path):
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=45)


def _paths(db):
    db = Path(db).resolve()
    return db, db.with_name(db.stem + ".search.db")


@functools.lru_cache(maxsize=1)
def _encoder():
    folder = RUNTIME / "bge-small-zh-v1.5"
    tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
    tokenizer.enable_truncation(max_length=160)
    tokenizer.enable_padding()
    options = ort.SessionOptions()
    options.intra_op_num_threads = min(4, os.cpu_count() or 1)
    options.inter_op_num_threads = 1
    session = ort.InferenceSession(str(folder / "model_quantized.onnx"), sess_options=options,
                                   providers=["CPUExecutionProvider"])
    return tokenizer, session


def _encode(texts):
    tokenizer, session = _encoder()
    encoded = tokenizer.encode_batch(texts)
    arrays = {name: np.asarray([getattr(row, attr) for row in encoded], dtype=np.int64)
              for name, attr in (("input_ids","ids"),("attention_mask","attention_mask"),("token_type_ids","type_ids"))}
    states = session.run(["last_hidden_state"], arrays)[0][:, 0, :].copy()
    states /= np.maximum(1e-12, np.linalg.norm(states, axis=1, keepdims=True))
    return states


def _schema(connection):
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA synchronous=NORMAL")
    connection.execute("PRAGMA cache_size=-65536")
    connection.executescript("""
        CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS seen(id INTEGER PRIMARY KEY, revision INTEGER NOT NULL, path TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS hits(id INTEGER PRIMARY KEY AUTOINCREMENT, file_id INTEGER NOT NULL,
                                        chunk_id INTEGER);
        CREATE INDEX IF NOT EXISTS hits_file ON hits(file_id);
        CREATE VIRTUAL TABLE IF NOT EXISTS terms USING fts5(tokens, content='', contentless_delete=1);
        CREATE TABLE IF NOT EXISTS vectors(hit_id INTEGER PRIMARY KEY, value BLOB NOT NULL);
        CREATE TABLE IF NOT EXISTS waiting(hit_id INTEGER PRIMARY KEY, passage TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS embedding_cache(fingerprint BLOB PRIMARY KEY, hit_id INTEGER NOT NULL);
    """)
    connection.execute("INSERT OR IGNORE INTO settings VALUES ('version',?)", (INDEX_VERSION,))
    if connection.execute("SELECT v FROM settings WHERE k='version'").fetchone()[0] != INDEX_VERSION:
        raise ValueError("搜索索引版本与程序不一致，请为新版本构建独立索引。")
    connection.commit()


def _drop_file(dest, file_id):
    for table, key in (("terms","rowid"),("waiting","hit_id"),("vectors","hit_id")):
        dest.execute(f"DELETE FROM {table} WHERE {key} IN (SELECT id FROM hits WHERE file_id=?)", (file_id,))
    dest.execute("DELETE FROM hits WHERE file_id=?", (file_id,))
    dest.execute("DELETE FROM seen WHERE id=?", (file_id,))


def _name_text(path):
    posix = PurePosixPath(path.replace("\\", "/"))
    return f"{posix.stem} {posix.suffix.lstrip('.')} {' '.join(posix.parts[-3:-1])}"


def _passage_start(body, ordinal):
    start = (ordinal % 3) * max(0, len(body)-240) // 3
    if start:
        boundary = re.search(r"[。！？\n]", body[start:start+35])
        if boundary:
            start += boundary.end()
    return start


def _add_hit(dest, file_id, chunk_id, text, passage=None):
    key = dest.execute("INSERT INTO hits(file_id,chunk_id) VALUES (?,?)", (file_id,chunk_id)).lastrowid
    dest.execute("INSERT INTO terms(rowid,tokens) VALUES (?,?)", (key, " ".join(_terms(text))))
    if passage:
        dest.execute("INSERT INTO waiting VALUES (?,?)", (key,passage))


def _write_file(source, dest, row):
    file_id, revision, path = row
    name = _name_text(path)
    _add_hit(dest, file_id, None, name, name[:400])
    sql = "SELECT id,body FROM chunks WHERE file_id=? ORDER BY id"
    for i,(chunk_id,body) in enumerate(source.execute(sql,(file_id,))):
        if not body or not body.strip():
            continue
        start = _passage_start(body,i)
        passage = body[start:start+500].strip() or body.strip()[:500]
        _add_hit(dest,file_id,chunk_id,body,passage)
    dest.execute("INSERT INTO seen VALUES (?,?,?)", (file_id,revision,path))


def _sync_files(source, dest):
    previous = {row[0]: row[1:] for row in dest.execute("SELECT id,revision,path FROM seen")}
    current = list(source.execute("SELECT id,revision,path FROM files ORDER BY id"))
    removed = previous.keys() - {r[0] for r in current}
    changes = [r for r in current if previous.get(r[0]) != r[1:]]
    if not removed and not changes:
        return 0
    with dest:
        dest.execute("INSERT OR REPLACE INTO settings VALUES ('dirty','1')")
        for file_id in removed:
            _drop_file(dest,file_id)
    for start in range(0,len(changes),80):
        with dest:
            source.execute("BEGIN")
            try:
                for file_id, _, _ in changes[start:start+80]:
                    row = source.execute("SELECT id,revision,path FROM files WHERE id=?",(file_id,)).fetchone()
                    if file_id in previous:
                        _drop_file(dest,file_id)
                    if row:
                        _write_file(source,dest,row)
            finally:
                source.rollback()
        if start and start%2000 == 0:
            print(f"已更新全文索引 {start}/{len(changes)}", flush=True)
    return len(removed) + len(changes)


def _key(text):
    return hashlib.sha256(text.encode("utf-8")).digest()


def _complete_passage_queue(db, dest):
    # Resume the earlier representative-passage index without re-encoding
    # its existing vectors. Every nonempty source chunk now has a neural hit.
    if dest.execute("SELECT 1 FROM settings WHERE k='all_chunks'").fetchone():
        return
    dest.execute("ATTACH DATABASE ? AS source_index", (db.as_uri()+"?mode=ro",))
    last, previous_file, ordinal = 0, None, 0
    while True:
        rows = dest.execute("""
            SELECT h.id,h.file_id,h.chunk_id,s.path,c.body,v.hit_id,w.hit_id
            FROM hits h JOIN seen s ON s.id=h.file_id
            JOIN source_index.files f ON f.id=s.id AND f.revision=s.revision
            LEFT JOIN source_index.chunks c ON c.id=h.chunk_id AND c.file_id=h.file_id
            LEFT JOIN vectors v ON v.hit_id=h.id LEFT JOIN waiting w ON w.hit_id=h.id
            WHERE h.id>? ORDER BY h.id LIMIT 1024""", (last,)).fetchall()
        if not rows:
            break
        cached, missing = [], []
        for hit,file_id,chunk,path,body,vector,waiting in rows:
            if file_id != previous_file:
                ordinal, previous_file = 0, file_id
            if chunk is None:
                passage = _name_text(path)[:400]
            elif body:
                start = _passage_start(body,ordinal)
                passage = body[start:start+500].strip() or body.strip()[:500]
                ordinal += 1
            else:
                continue
            if vector is not None:
                cached.append((_key(passage),hit))
            elif waiting is None:
                missing.append((hit,passage))
        with dest:
            dest.executemany("INSERT OR IGNORE INTO embedding_cache VALUES (?,?)",cached)
            dest.executemany("INSERT OR IGNORE INTO waiting VALUES (?,?)",missing)
            if missing:
                dest.execute("INSERT OR REPLACE INTO settings VALUES ('dirty','1')")
        last = rows[-1][0]
    dest.execute("DETACH DATABASE source_index")
    with dest:
        dest.execute("INSERT INTO settings VALUES ('all_chunks','1')")


def _build_vectors(dest):
    while True:
        queue = dest.execute("SELECT hit_id,passage FROM waiting ORDER BY hit_id LIMIT 1024").fetchall()
        if not queue:
            break
        keys = {p:_key(p) for _,p in queue}
        placeholders = ",".join("?" for _ in keys)
        encoded = dict(dest.execute(
            f"SELECT e.fingerprint,v.value FROM embedding_cache e JOIN vectors v ON v.hit_id=e.hit_id "
            f"WHERE e.fingerprint IN ({placeholders})",list(keys.values())))
        pending = sorted((p for p in keys if keys[p] not in encoded),key=len)
        for i in range(0,len(pending),32):
            passages = pending[i:i+32]
            for p,vec in zip(passages,_encode(passages).astype(np.float16)):
                encoded[keys[p]] = vec.tobytes()
        with dest:
            dest.executemany("INSERT INTO vectors VALUES (?,?)", ((key,encoded[keys[p]]) for key,p in queue))
            dest.executemany("INSERT OR REPLACE INTO embedding_cache VALUES (?,?)",((keys[p],key) for key,p in queue))
            dest.executemany("DELETE FROM waiting WHERE hit_id=?", ((key,) for key,_ in queue))


def _publish_graph(dest, sidecar):
    if not dest.execute("SELECT 1 FROM settings WHERE k='dirty'").fetchone():
        return
    graph = Index(ndim=512,metric="cos",dtype="f16",connectivity=12,expansion_add=72,expansion_search=80)
    cursor = dest.execute("SELECT hit_id,value FROM vectors ORDER BY hit_id")
    while rows := cursor.fetchmany(2048):
        keys = np.array([key for key,_ in rows],dtype=np.uint64)
        arr = np.frombuffer(b"".join(blob for _,blob in rows),dtype=np.float16).reshape(-1,512).astype(np.float32)
        graph.add(keys,arr,threads=min(6, os.cpu_count() or 1))
    name = f"{sidecar.stem}.{uuid.uuid4().hex}.usearch"
    graph.save(str(sidecar.with_name(name)))
    with dest:
        dest.execute("INSERT OR REPLACE INTO settings VALUES ('graph',?)",(name,))
        dest.execute("DELETE FROM settings WHERE k='dirty'")
    for old in sidecar.parent.glob(sidecar.stem + ".*.usearch"):
        if old.name != name and re.fullmatch(re.escape(sidecar.stem)+r"\.[0-9a-f]{32}\.usearch", old.name):
            with contextlib.suppress(PermissionError):
                old.unlink()


def build(db_path):
    """Bring the derived index up to the source's currently committed revisions."""
    db, sidecar = _paths(db_path)
    with file_lock(sidecar.with_suffix(".lock")), contextlib.closing(_read_db(db)) as source:
        with contextlib.closing(sqlite3.connect(sidecar,timeout=45,uri=True)) as dest:
            _schema(dest)
            changed = _sync_files(source,dest)
            _complete_passage_queue(db,dest)
            _build_vectors(dest)
            _publish_graph(dest,sidecar)
            return {"changed":changed,
                    "files":dest.execute("SELECT count(*) FROM seen").fetchone()[0],
                    "passages":dest.execute("SELECT count(*) FROM hits WHERE chunk_id IS NOT NULL").fetchone()[0],
                    "vectors":dest.execute("SELECT count(*) FROM vectors").fetchone()[0]}


def _snippet(body, main, extra, width=184, default_start=0):
    line = " ".join(body.split())
    if len(line) <= width:
        return line
    terms = set(main+extra)
    positions = []
    lower = line.casefold()
    for term in terms:
        p = lower.find(term)
        if p >= 0:
            positions.append(p)
    preferred = len(" ".join(body[:default_start].split())) if default_start else 0
    starts = [preferred,0] + [max(0,i-36) for i in positions]
    start = max(starts, key=lambda s:sum(t in lower[s:s+width] for t in terms))
    return ("…" if start else "") + line[start:start+width] + ("…" if start+width<len(line) else "")


def _expression(terms):
    return " OR ".join('"'+t.replace('"','""')+'"' for t in terms if t)


def _lexical(dest, terms, count):
    if not terms:
        return []
    return [(r[0],float(-r[1])) for r in dest.execute(
        "SELECT rowid,rank FROM terms WHERE terms MATCH ? ORDER BY rank LIMIT ?", (_expression(terms),count))]


def _semantic(dest, sidecar, query, count):
    pointer = dest.execute("SELECT v FROM settings WHERE k='graph'").fetchone()
    if not pointer:
        return []
    try:
        graph = Index.restore(str(sidecar.with_name(pointer[0])),view=True)
    except (OSError,RuntimeError):
        # A reader may observe the previous SQLite snapshot just as a builder
        # publishes a new graph. Open the current generation on that race only.
        with contextlib.closing(_read_db(sidecar)) as current:
            latest = current.execute("SELECT v FROM settings WHERE k='graph'").fetchone()
        if not latest or pointer == latest:
            raise
        graph = Index.restore(str(sidecar.with_name(latest[0])),view=True)
    if graph is None or not len(graph):
        return []
    vec = _encode(["为这个句子生成表示以用于检索相关文章：" + FILLER.sub(" ",query).strip()])[0]
    # The mapped vector file fits in local memory. Exact cosine scoring avoids
    # disconnected approximate-neighbor clusters in large sets of duplicate
    # forms, repeated boilerplate and very long book chapters.
    result = graph.search(vec,min(len(graph),count),threads=min(4,os.cpu_count() or 1),exact=True)
    return [(int(k),1-float(d)) for k,d in zip(result.keys,result.distances)]


def _wants_image(query):
    return re.search(r"照片|图片|截图|合影|拍的|拍照|扫描图|考勤表|image|photo|screenshot",query,re.I)


def _source_weight(query, path, status):
    simple = path.casefold().replace("\\","/")
    name = PurePosixPath(simple).name
    weight = 1.0
    if not _wants_image(query) and re.search(r"\.(jpe?g|tiff?|png|bmp|webp|heic|gif)$",name):
        weight *= .76
    wants_code = re.search(r"脚本|代码|源码|编程|函数|命令行|依赖|插件|环境配置|技能|接口|算法|"
                           r"\b(python|javascript|api|skill|npm|script|code|repository|library|function)\b",query,re.I)
    if not wants_code and (any(part in simple for part in (
            "/node_modules/","/site-packages/","/__pycache__/","/.git/","/.venv/","/.codex/","/skills/"))
            or name in {"skill.md","agents.md","pyproject.toml","package-lock.json","package.json"}):
        weight *= .52
    if status == "system_metadata":
        weight *= .20
    if status == "name_only" and re.fullmatch(r"[\da-f_.-]{18,}\.[^/]+", name):
        weight *= .4
    return weight


@functools.lru_cache(maxsize=1)
def _reranker():
    folder = RUNTIME / "mmarco-mMiniLMv2"
    tokenizer = Tokenizer.from_file(str(folder/"tokenizer.json"))
    tokenizer.enable_truncation(max_length=208)
    tokenizer.enable_padding()
    options = ort.SessionOptions()
    options.intra_op_num_threads = min(4,os.cpu_count() or 1)
    options.inter_op_num_threads = 1
    model = ort.InferenceSession(str(folder/"model_quint8_avx2.onnx"),sess_options=options,
                                 providers=["CPUExecutionProvider"])
    return tokenizer,model


def _rerank(query, items):
    if len(items) < 2:
        return items
    tokenizer, model = _reranker()
    pairs = [(FILLER.sub(" ",query), " ".join(PurePosixPath(r["path"]).parts[-2:])+" "+r["snippet"]) for r in items]
    values = []
    for i in range(0,len(pairs),12):
        encoded = tokenizer.encode_batch(pairs[i:i+12])
        args = {key: np.asarray([getattr(row,attr) for row in encoded],dtype=np.int64)
                for key,attr in (("input_ids","ids"),("attention_mask","attention_mask"))}
        values.extend(model.run(["logits"],args)[0][:,0].tolist())
    maximum, minimum = max(values), min(values)
    best_hybrid = max(r["score"] for r in items)
    asks_for_measure = re.search(r"多少钱|差多少|人均|生均|省了多少|节约多少|降幅|增幅|增长率|占比|百分点|人月",query)
    work_material = re.search(r"学校|医院|学院|教务|报销|预算|合同|会议|岗位|申请|申报|学分|企业|采购|成本|考勤",query)
    narrative = re.search(r"小说|章节|故事|主人公|主角|情节|剧情|书中|书里|文学|网文",query)
    for row,value in zip(items,values):
        # Blend the question/passage judgment with corpus-wide lexical and
        # vector evidence. With nearly tied logits the first stage dominates.
        normalized = (value-minimum)/max(3.0,maximum-minimum)
        prior = max(0.0,row["score"])/best_hybrid
        strength = .48*prior + .52*normalized
        if asks_for_measure:
            measures = re.findall(r"\d[\d,.，]*\s*(?:万元|元|%|％|人月|人次|小时|倍)",row["snippet"])
            comparison = re.search(r"人均|生均|平均|增加|增长|减少|降低|降幅|节约|压降|占比",row["snippet"])
            if measures:
                strength += .075 if len(measures)>1 and comparison else .025
        name = PurePosixPath(row["path"]).name
        # Keep novels available on a work-material query, but reduce incidental
        # dialogue matches from clearly labeled long serials. A book/story
        # request preserves their normal ranking.
        if work_material and not narrative and re.search(r"小说|完结版|全本|\d+\s*[-–—~至]\s*\d+章",name):
            strength *= .70
        if "OCR" in row["loc"] and not _wants_image(query):
            image = re.search(r"\.(jpe?g|tiff?|png|bmp|webp|heic|gif)$",name,re.I)
            chars = re.findall(r"[\u3400-\u9fffA-Za-z0-9]",row["snippet"])
            if image and len(chars)<40:
                strength *= .50
        row["score"] = round(min(1.0,strength),5)
    return sorted(items,key=lambda r:r["score"],reverse=True)


def _language(text):
    letters = sum(ch.isascii() and ch.isalpha() for ch in text)
    chinese = len(CJK.findall(text))
    if chinese >= 10 and chinese * 3 >= letters:
        return "zh"
    return "en" if letters >= 35 and letters > chinese*5 else ""


def _version_candidates(source, query, ranked):
    wants_original = re.search(r"原版|原文|外文|英文版|英文原",query)
    wants_translation = re.search(r"翻译|译本|译文|中文版",query)
    if not (wants_original or wants_translation):
        return
    for row in ranked[:3]:
        path = PurePosixPath(row["path"])
        is_translation = re.search(r"译本|译文|翻译|中译|中文版|译版",path.stem)
        if not (wants_original and is_translation or wants_translation and not is_translation):
            continue
        if path.suffix.casefold() not in {".pdf",".docx",".epub",".md",".txt"}:
            continue
        sql = ("SELECT loc,substr(body,1,600) FROM chunks WHERE file_id="
               "(SELECT id FROM files WHERE path=?) AND length(trim(body))>30 ORDER BY id LIMIT 1")
        first = source.execute(sql,(row["path"],)).fetchone()
        if not first:
            continue
        language = _language(first[1])
        if not language:
            continue
        anchors = set(re.findall(r"[a-z][a-z\d]{2,}",path.stem.lower()))
        anchors -= STOP | {"translation","english","chinese","edition","final","version"}
        candidates = {}
        directories = {str(PurePosixPath(p).parent)+"/" for p in [row["path"],*row.get("aliases",[])]}
        for prefix in sorted(directories)[:5]:
            neighbors = source.execute("SELECT path FROM files WHERE path>=? AND path<? ORDER BY path LIMIT 81",
                                       (prefix,prefix+chr(0x10ffff))).fetchall()
            if len(neighbors)>80:
                continue
            for (candidate,) in neighbors:
                other = PurePosixPath(candidate)
                if (other == path or str(other.parent)+"/"!=prefix or other.suffix.casefold()!=path.suffix.casefold()
                        or candidate in candidates or candidate in row.get("aliases",[])):
                    continue
                common = anchors.intersection(re.findall(r"[a-z][a-z\d]{2,}",other.stem.lower()))
                if len(neighbors)>12 and not common:
                    continue
                passage = source.execute(sql,(candidate,)).fetchone()
                if passage and _language(passage[1]) in ({"zh","en"}-{language}):
                    candidates[candidate] = (passage,bool(common))
        if not candidates:
            continue
        subset = list(candidates.items())[:24]
        vec = _encode([first[1],*[v[0][1] for _,v in subset]])
        matches = []
        for index,(name,((loc,body),shared)) in enumerate(subset,1):
            similarity = float(vec[0] @ vec[index])
            if similarity >= (.58 if shared else .68):
                matches.append(dict(path=name,loc=loc,snippet=_snippet(body,[],[],145),
                                    basis="同目录、正文语言互补、首段语义相近"+("、标题含相同标识" if shared else ""),
                                    semantic_similarity=round(similarity,3)))
        if matches:
            row["related_versions"] = sorted(matches,key=lambda r:r["semantic_similarity"],reverse=True)[:2]


def search(db_path, query, limit=8):
    """Return ranked files with an original snippet or a filename-only match."""
    if not query.strip() or limit < 1:
        return []
    db, sidecar = _paths(db_path)
    main, extra = _query_terms(query)
    take = max(120, min(limit*20,600))
    with contextlib.closing(_read_db(sidecar)) as dest, contextlib.closing(_read_db(db)) as source:
        dest.execute("BEGIN")
        source.execute("BEGIN")
        lexical = _lexical(dest,main,take)
        expanded = _lexical(dest,[w for w in extra if w not in main],take//2)
        semantic = _semantic(dest,sidecar,query,take)
        sources = [(lexical,1.0,"全文"),(expanded,.51,"近义词"),(semantic,1.2,"语义")]
        keys = list({key for rows,_,_ in sources for key,_ in rows})
        if not keys:
            return []
        placeholders = ",".join("?" for _ in keys)
        data = {key:(file_id,chunk,revision) for key,file_id,chunk,revision in dest.execute(
            f"SELECT h.id,h.file_id,h.chunk_id,s.revision FROM hits h JOIN seen s ON s.id=h.file_id "
            f"WHERE h.id IN ({placeholders})",keys)}
        if expanded and expanded[0][0] in data:
            leader = data[expanded[0][0]][0]
            runner_up = next((raw for key,raw in expanded if key in data and data[key][0] != leader),0)
            if expanded[0][1] >= 1.35*runner_up:
                sources[1] = (expanded,.94,"近义词")
        scores, evidence, channels, similarities = {}, {}, {}, {}
        for rows,weight,channel in sources:
            found = set()
            for key,raw in rows:
                if key not in data:
                    continue
                file_id,chunk,_ = data[key]
                if channel == "语义" and raw < .35:
                    continue
                if channel == "语义":
                    similarities[file_id] = max(raw,similarities.get(file_id,-1.0))
                channels.setdefault(file_id,set()).add(channel)
                if file_id not in found:
                    value = weight / (18 + len(found))
                    found.add(file_id)
                    scores[file_id] = scores.get(file_id,0) + value
                else:
                    value = weight / (25 + len(found))
                # A matching body passage provides direct evidence.
                strength = value * (1.55 if chunk is not None else 1.0)
                per_file = evidence.setdefault(file_id,{})
                per_file[key] = per_file.get(key,0) + strength
        file_ids = sorted(scores)
        if not file_ids:
            return []
        columns = {r[1] for r in source.execute("PRAGMA table_info(files)")}
        fingerprint = "digest" if "digest" in columns else "''"
        slots = ",".join("?" for _ in file_ids)
        files = {r[0]:r[1:] for r in source.execute(
            f"SELECT id,path,status,revision,{fingerprint} FROM files WHERE id IN ({slots})",file_ids)}
        for file_id,(path,status,_,_) in files.items():
            scores[file_id] *= _source_weight(query,path,status)
        # A very strong keyword or synonym result can be absent from the
        # neural list (particularly across languages). Let the second model
        # directly compare representatives of every retrieval channel.
        reserve = set()
        for rows,_,_ in sources:
            fingerprints = set()
            for key,_ in rows:
                if key not in data or data[key][0] not in files:
                    continue
                file_id = data[key][0]
                identity = files[file_id][3] or file_id
                if identity not in fingerprints:
                    reserve.add(file_id)
                    fingerprints.add(identity)
                if len(fingerprints) >= 4:
                    break
        output = []
        pool_size = max(16,min(40,limit*2),limit)
        groups = {}
        neural_keys = dict(semantic)
        order = sorted(scores,key=lambda f: (-scores[f], "!/" in files.get(f,("",))[0], f))
        for file_id in order:
            key = max(evidence[file_id],key=evidence[file_id].get)
            if data[key][1] is None:
                body_hits = [other for other,weight in evidence[file_id].items()
                             if data[other][1] is not None and weight >= .38*evidence[file_id][key]]
                if body_hits:
                    key = max(body_hits,key=evidence[file_id].get)
            _,chunk_id,revision = data[key]
            row = files.get(file_id)
            if row is None or row[2] != revision:
                continue
            path,status,_,digest = row
            if digest and digest in groups:
                continue
            if len(output) >= pool_size and file_id not in reserve:
                continue
            chunk = source.execute("SELECT loc,body FROM chunks WHERE id=? AND file_id=?",
                                   (chunk_id,file_id)).fetchone() if chunk_id is not None else None
            if chunk_id is not None and chunk is None:
                continue
            reference = 0
            if chunk and key in neural_keys:
                ordinal = source.execute("SELECT count(*) FROM chunks WHERE file_id=? AND id<?",
                                         (file_id,chunk_id)).fetchone()[0]
                reference = _passage_start(chunk[1],ordinal)
            loc, snippet = (chunk[0], _snippet(chunk[1],main,extra,default_start=reference)) if chunk else ("文件名或目录",path)
            output.append(dict(path=path,status=status,loc=loc,snippet=snippet,
                               score=round(scores[file_id],5),match="、".join(sorted(channels[file_id]))))
            if file_id in similarities:
                output[-1]["semantic_similarity"] = round(similarities[file_id],3)
            if digest:
                groups[digest] = output[-1]
        # Only a complete matching SHA-256 establishes a binary-identical copy.
        # Prefer an ordinary local file even when the search hit was inside a ZIP.
        if groups:
            slots = ",".join("?" for _ in groups)
            copies = {}
            for digest,path,status in source.execute(
                    f"SELECT digest,path,status FROM files WHERE digest IN ({slots})",list(groups)):
                copies.setdefault(digest, []).append((path,status))
            for digest,item in groups.items():
                original = item["path"]
                choices = sorted(copies[digest],key=lambda x: ("!/" in x[0],x[0]!=original,len(x[0]),x[0]))
                item["path"],item["status"] = choices[0]
                if item["loc"] == "文件名或目录":
                    item["snippet"] = item["path"]
                if len(choices)>1:
                    item["aliases"] = [p for p,_ in choices[1:]]
        ranked = _rerank(query,output)[:limit]
        _version_candidates(source,query,ranked)
        return ranked
