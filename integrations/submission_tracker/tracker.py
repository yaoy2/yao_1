"""收件催办台：对照应交名单，列出谁交了、谁没交，并起草催办文字。不发送消息。"""

from __future__ import annotations

import argparse
from datetime import date, datetime
import hmac
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import threading
import unicodedata
import urllib.request

DATA_DIR = Path(os.environ.get(
    "SUBMISSION_TRACKER_DIR", Path.home() / "Library/Application Support/YaoYao/收件催办台"))
DONE, CHECK, MISSING, EXEMPT = "已交", "待核", "未交", "免交"
STATUSES = (DONE, CHECK, MISSING, EXEMPT)
PORT = 8097


class SearchIncomplete(Exception):
    """钉钉没有查全。此时不能断定某人未交。"""


def normalize(text):
    return "".join(unicodedata.normalize("NFKC", str(text or "")).casefold().split())


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_text(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    os.chmod(temporary, 0o600)
    os.replace(temporary, path)


def write_json(path, value):
    write_text(path, json.dumps(value, ensure_ascii=False, indent=2) + "\n")


# ---- 材料来源 ----

def parse_search(payload):
    """只接受明确查全的结果，返回其中的文件。"""
    if not isinstance(payload, dict) or not isinstance(payload.get("messages"), list):
        raise SearchIncomplete("钉钉返回的内容无法识别")
    if payload.get("complete") is not True or payload.get("hasMore") is not False or payload.get("failures"):
        raise SearchIncomplete("钉钉没有查全")
    files = []
    for message in payload["messages"]:
        for resource in message.get("resourceRefs") or []:
            if resource.get("contentType") == "file" and resource.get("name"):
                files.append({"name": resource["name"], "sender": str(message.get("sender") or "").strip(),
                              "at": str(message.get("createTime") or "")[:16], "source": "钉钉"})
    return files


def search_dingtalk(keyword, since, run=subprocess.run):
    executable = shutil.which("dws") or str(Path.home() / ".local/bin/dws")
    command = [executable, "chat", "+search-msg", "--query", keyword,
               "--start", f"{since}T00:00:00+08:00", "--page-all", "--no-reactions"]
    try:
        result = run(command, capture_output=True, timeout=120)
        if result.returncode:
            raise SearchIncomplete("钉钉查询失败")
        return parse_search(json.loads(result.stdout.decode("utf-8")))
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise SearchIncomplete("钉钉查询失败") from exc


def list_folder(folder):
    path = Path(folder).expanduser()
    return [{"name": item.name, "sender": "", "at": "", "source": "已归档"}
            for item in sorted(path.iterdir()) if item.is_file() and not item.name.startswith((".", "~$"))]


# ---- 核对 ----

def wanted(name, item):
    text = normalize(name)
    return (any(normalize(word) in text for word in item["keywords"])
            and not any(normalize(word) in text for word in item.get("exclude", [])))


def expected_targets(item, roster):
    """返回 [(应交对象, 所属单位)]。"""
    if item["by"] == "unit":
        return [(unit, unit) for unit in item["units"]]
    skipped = set(item.get("not_expected", []))
    people = {person["name"]: person["unit"] for person in [*roster, *item.get("extra", [])]}
    return [(name, unit) for name, unit in people.items() if name not in skipped]


def match_target(entry, item, targets, roster):
    """文件名写明对象算已交；只能从发送人推断时列为待核。"""
    text = normalize(entry["name"])
    names = [target for target, _unit in targets]
    if item["by"] == "unit":
        aliases = item.get("aliases", {})
        hits = {name for name in names if any(normalize(word) in text for word in [name, *aliases.get(name, [])])}
    else:
        hits = {name for name in names if normalize(name) in text}
        # 名字互相包含时取较长的一个。
        hits = {name for name in hits if not any(name != other and name in other for other in hits)}
    if hits:
        return hits, DONE if len(hits) == 1 else CHECK
    if item["by"] == "unit":
        units = {person["unit"] for person in roster if person["name"] == entry["sender"]}
        return {name for name in names if units & {name, *item.get("aliases", {}).get(name, [])}}, CHECK
    return {entry["sender"]} & set(names), CHECK


def evaluate(item, roster, entries, problems=()):
    targets = expected_targets(item, roster)
    rows = {name: {"name": name, "unit": unit, "status": MISSING, "note": "", "files": [], "marked": False} for name, unit in targets}
    unmatched, seen = [], set()
    for entry in entries:
        key = (entry["name"], entry["source"], entry["sender"], entry["at"])
        if key in seen or not wanted(entry["name"], item):
            continue
        seen.add(key)
        hits, status = match_target(entry, item, targets, roster)
        if not hits:
            unmatched.append(entry)
        for name in hits:
            rows[name]["files"].append(entry)
            if rows[name]["status"] != DONE:
                rows[name]["status"] = status
    for name, mark in item.get("marks", {}).items():
        if name not in rows:
            continue
        # 标过未交以后又来了新文件，就按新文件重新判断。
        if mark["status"] == MISSING and {entry["name"] for entry in rows[name]["files"]} - set(mark.get("seen", [])):
            continue
        rows[name].update(status=mark["status"], note=mark.get("note", ""), marked=True)
    return {"item": item, "rows": list(rows.values()), "unmatched": unmatched, "problems": list(problems)}


def collect(item, search=search_dingtalk):
    """重新查找材料，返回可保存的结果。"""
    entries, problems = [], []
    for keyword in item["keywords"]:
        try:
            entries += search(keyword, item["since"])
        except SearchIncomplete as exc:
            problems.append(f"{exc}（{keyword}）")
    for folder in item.get("folders", []):
        try:
            entries += list_folder(folder)
        except OSError:
            problems.append(f"文件夹读不到：{folder}")
    return {"entries": [entry for entry in entries if wanted(entry["name"], item)], "problems": problems}


def by_status(result, status):
    return [row for row in result["rows"] if row["status"] == status]


def grouped(rows):
    groups = {}
    for row in rows:
        groups.setdefault(row["unit"], []).append(row["name"])
    return groups


def reminder(result):
    """催办草稿。只点名未交的，待核的先由本人核对。"""
    missing = by_status(result, MISSING)
    if not missing:
        return ""
    item = result["item"]
    deadline = date.fromisoformat(item["deadline"])
    lines = [f"各位老师好，{item['title']}请于{deadline.month}月{deadline.day}日前{item.get('how', '发给我')}。目前还没收到："]
    if item["by"] == "unit":
        lines.append("、".join(row["name"] for row in missing))
    else:
        lines += [f"{unit}：{'、'.join(names)}" for unit, names in grouped(missing).items()]
    lines.append("如已提交，请告诉我一声，我再核对。谢谢！")
    return "\n".join(lines)


# ---- 台账 ----

class Desk:
    """名单、收件设置和上次查找结果。所有修改都经过这里保存。"""

    def __init__(self, folder=None, search=search_dingtalk):
        self.folder = Path(folder or DATA_DIR)
        self.search = search
        self.lock = threading.RLock()

    def _read(self, name, default):
        path = self.folder / name
        return read_json(path) if path.exists() else default

    @property
    def roster(self):
        return self._read("名单.json", [])

    @property
    def items(self):
        return self._read("收件.json", [])

    def results(self):
        cache, roster = self._read("上次查找.json", {}), self.roster
        output = []
        for item in self.items:
            if item.get("closed"):
                continue
            found = cache.get(item["id"], {"entries": [], "problems": ["还没有查找过"]})
            output.append(evaluate(item, roster, found["entries"], found["problems"]))
        return sorted(output, key=lambda result: result["item"]["deadline"])

    def checked_at(self):
        return self._read("上次查找.json", {}).get("_at", "尚未查找")

    def refresh(self):
        items = [item for item in self.items if not item.get("closed")]
        found = {item["id"]: collect(item, self.search) for item in items}
        found["_at"] = f"{datetime.now():%Y-%m-%d %H:%M}"
        with self.lock:
            write_json(self.folder / "上次查找.json", found)

    def _change(self, item_id, change):
        with self.lock:
            items = self.items
            item = next((item for item in items if item["id"] == item_id and not item.get("closed")), None)
            if item is None:
                raise ValueError("没有这项收件")
            change(item)
            write_json(self.folder / "收件.json", items)

    def mark(self, item_id, who, status, note=""):
        if status not in (*STATUSES, "清除"):
            raise ValueError("状态无效")
        row = next((row for result in self.results() if result["item"]["id"] == item_id
                    for row in result["rows"] if row["name"] == who), None)
        if row is None:
            raise ValueError("应交名单里没有：" + who)

        def change(item):
            marks = item.setdefault("marks", {})
            if status == "清除":
                marks.pop(who, None)
            else:
                marks[who] = {"status": status, "note": note or f"手动标记 {datetime.now():%m-%d %H:%M}",
                              "seen": [entry["name"] for entry in row["files"]]}

        self._change(item_id, change)

    def add_target(self, item_id, name, unit=""):
        name, unit = name.strip()[:40], unit.strip()[:40]
        if not name:
            raise ValueError("请填写名称")
        roster = self.roster

        def change(item):
            if name in {target for target, _unit in expected_targets(item, roster)}:
                raise ValueError("名单里已经有：" + name)
            if item["by"] == "unit":
                item["units"].append(name)
            else:
                item["not_expected"] = [other for other in item.get("not_expected", []) if other != name]
                if name not in {person["name"] for person in roster}:
                    item.setdefault("extra", []).append({"name": name, "unit": unit or "其他", "post": ""})

        self._change(item_id, change)

    def remove_target(self, item_id, name):
        def change(item):
            if item["by"] == "unit":
                item["units"] = [unit for unit in item["units"] if unit != name]
            else:
                item["extra"] = [person for person in item.get("extra", []) if person["name"] != name]
                item["not_expected"] = sorted({*item.get("not_expected", []), name})
            item.get("marks", {}).pop(name, None)

        self._change(item_id, change)

    def add_item(self, title, deadline, by, keywords, units="", since=""):
        title = title.strip()[:80]
        words = [word for word in re.split(r"[,，、\s]+", keywords) if word]
        names = [word for word in re.split(r"[,，、\s]+", units) if word]
        if not title or not words:
            raise ValueError("请填写标题和文件名关键词")
        if by not in ("person", "unit") or (by == "unit" and not names):
            raise ValueError("按系部收时，请填写有哪些系部")
        since = date.fromisoformat(since or date.today().isoformat()).isoformat()
        item = {"id": secrets.token_hex(4), "title": title, "by": by, "since": since,
                "deadline": date.fromisoformat(deadline).isoformat(), "keywords": words, "marks": {}}
        with self.lock:
            items = self.items
            item["folders"] = next((other["folders"] for other in items if other.get("folders")), [])
            if by == "unit":
                item["units"] = list(dict.fromkeys(names))
                item["aliases"] = {name: words for other in items for name, words in other.get("aliases", {}).items()}
            write_json(self.folder / "收件.json", [*items, item])
        found = collect(item, self.search)
        with self.lock:
            cache = self._read("上次查找.json", {})
            cache[item["id"]] = found
            write_json(self.folder / "上次查找.json", cache)

    def close_item(self, item_id):
        self._change(item_id, lambda item: item.update(closed=True))


# ---- 页面 ----

STYLE = """
:root{--bg:#faf7f0;--card:#fffdf8;--ink:#2d2923;--sub:#756d62;--line:#e4dccd;--red:#a8432f;--green:#48704b;--amber:#8a6414;--hover:#f1eadc}
@media(prefers-color-scheme:dark){:root{--bg:#1d1b18;--card:#272420;--ink:#ece6da;--sub:#a79f92;--line:#3d3831;--red:#e58d78;--green:#94c197;--amber:#dcb667;--hover:#38332c}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.6 -apple-system,"PingFang SC",sans-serif}
main{max-width:1060px;margin:0 auto;padding:24px 20px 80px}h1{font-size:22px;margin:0}h2{font-size:17px;margin:0}
.sub{color:var(--sub);font-size:13px}.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 18px;margin-top:14px}
.head{display:flex;flex-wrap:wrap;gap:4px 14px;align-items:baseline}.count{margin-left:auto;font-variant-numeric:tabular-nums}
.warn{color:var(--red)}.done{color:var(--green)}.check{color:var(--amber)}
.unit{display:grid;grid-template-columns:148px 1fr;gap:2px 12px;margin-top:8px}.names{display:flex;flex-wrap:wrap;gap:6px}
button{font:inherit;font-size:14px;color:inherit;background:transparent;border:1px solid var(--line);border-radius:6px;padding:2px 10px;cursor:pointer}
button:hover{background:var(--hover)}button:focus-visible,input:focus-visible,select:focus-visible,summary:focus-visible{outline:2px solid var(--amber);outline-offset:1px}
button.small{font-size:12px;padding:1px 8px}button:disabled{opacity:.5;cursor:default}
.modes{display:inline-flex;gap:4px;align-items:center;margin-top:10px}.modes button[aria-pressed=true]{background:var(--ink);color:var(--card);border-color:var(--ink)}
details{margin-top:8px}summary{cursor:pointer;color:var(--sub);font-size:13px}pre{white-space:pre-wrap;font:inherit;border-left:3px solid var(--line);margin:8px 0;padding-left:12px}
.row{display:flex;flex-wrap:wrap;gap:4px 10px;align-items:center;padding:4px 0;border-top:1px solid var(--line);overflow-wrap:anywhere}.row span.file{flex:1;min-width:200px}
form{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-top:8px}input,select{font:inherit;font-size:14px;color:inherit;background:var(--bg);border:1px solid var(--line);border-radius:6px;padding:3px 8px}
#toast{position:fixed;left:50%;bottom:22px;transform:translateX(-50%);background:var(--ink);color:var(--card);border-radius:8px;padding:8px 16px;display:flex;gap:12px;align-items:center}#toast[hidden]{display:none}
@media(max-width:560px){.unit{grid-template-columns:1fr}}
"""
SCRIPT = """
const main=document.querySelector('main'),toast=document.getElementById('toast'),modes={};let timer;
function say(text,undo){toast.replaceChildren(document.createTextNode(text));if(undo){const b=document.createElement('button');b.textContent='撤销';b.onclick=()=>send(undo,'已撤销');toast.append(b)}
toast.hidden=false;clearTimeout(timer);timer=setTimeout(()=>toast.hidden=true,undo?8000:4000)}
function paint(){document.querySelectorAll('[data-mode]').forEach(b=>b.setAttribute('aria-pressed',(modes[b.dataset.item]||'已交')===b.dataset.mode))}
async function send(body,text,undo){const open=new Set([...main.querySelectorAll('details[open]')].map(d=>d.dataset.key)),shut=new Set([...main.querySelectorAll('details:not([open])')].map(d=>d.dataset.key));
main.querySelectorAll('button').forEach(b=>b.disabled=true);
try{const r=await fetch('/api',{method:'POST',headers:{'Content-Type':'application/json','X-Tracker':document.body.dataset.token},body:JSON.stringify(body)});
const d=await r.json();if(!r.ok)throw Error(d.error);main.innerHTML=d.html;main.querySelectorAll('details').forEach(x=>{if(open.has(x.dataset.key))x.open=true;else if(shut.has(x.dataset.key))x.open=false});say(text,undo)}
catch(e){main.querySelectorAll('button').forEach(b=>b.disabled=false);say(e instanceof TypeError?'连不上催办台，请重新双击「打开收件催办台」':e.message)}paint()}
main.addEventListener('click',async e=>{const b=e.target.closest('button');if(!b||b.type==='submit')return;const d=b.dataset;
if(d.mode){modes[d.item]=d.mode;paint()}
else if(d.who){const status=d.status||modes[d.item]||'已交';send({action:'mark',item:d.item,who:d.who,status},status==='清除'?d.who+'：已恢复自动判断':d.who+'：'+status,status==='清除'?null:{action:'mark',item:d.item,who:d.who,status:'清除'})}
else if(d.add)send({action:'add_target',item:d.item,name:d.add,unit:''},d.add+'：已加入名单')
else if(d.remove){if(confirm('把「'+d.remove+'」移出这项的应交名单？'))send({action:'remove_target',item:d.item,name:d.remove},d.remove+'：已移出名单')}
else if(d.close){if(confirm('结束「'+d.close+'」？结束后不再显示。'))send({action:'close_item',item:d.item},'已结束')}
else if(d.refresh)
{b.textContent='正在查钉钉…';send({action:'refresh'},'已重新核对')}
else if(d.copy){const p=document.getElementById(d.copy);try{await navigator.clipboard.writeText(p.textContent);say('催办文字已复制')}catch(_){getSelection().selectAllChildren(p);say('已选中，按 Command+C')}}});
main.addEventListener('submit',e=>{e.preventDefault();const f=e.target,v=Object.fromEntries(new FormData(f));send({action:f.dataset.action,item:f.dataset.item,...v},f.dataset.action==='add_item'?'已新建并核对':v.name+'：已加入名单')});
paint();
"""


def days_text(deadline, today):
    days = (date.fromisoformat(deadline) - today).days
    return f"还有 {days} 天" if days > 0 else "今天截止" if days == 0 else f"已过期 {-days} 天"


def button(label, css="small", **data):
    attributes = "".join(f' data-{key}="{escape(str(value))}"' for key, value in data.items())
    return f'<button type=button class="{css}"{attributes}>{escape(label)}</button>'


def describe_files(row):
    # 同一文件在钉钉和归档里各有一份时只显示一次。
    names = {}
    for entry in row["files"]:
        names.setdefault(entry["name"], []).append(" ".join(filter(None, (entry["source"], entry["sender"], entry["at"]))))
    return "；".join(f"{escape(name)} <span class=sub>{escape('，'.join(dict.fromkeys(sources)))}</span>"
                    for name, sources in names.items())


def render_row(row, item_id, actions):
    note = f"<span class=sub>{escape(row['note'])}</span> " if row["note"] else ""
    return (f"<div class=row><b>{escape(row['name'])}</b><span class=file>{note}{describe_files(row)}</span>"
            + "".join(button(label, item=item_id, who=row["name"], status=status) for label, status in actions) + "</div>")


def fold(key, title, body, is_open=False):
    return f'<details data-key="{escape(key)}"{" open" if is_open else ""}><summary>{escape(title)}</summary>{body}</details>'


def render_card(result, today):
    item, rows = result["item"], result["rows"]
    key = item["id"]
    done, check, missing, exempt = (by_status(result, status) for status in STATUSES)
    parts = [f"<section class=card><div class=head><h2>{escape(item['title'])}</h2>",
             f"<span class=sub>{escape(item['deadline'])} 截止，{days_text(item['deadline'], today)}</span>",
             f"<span class=count><b class=done>已交 {len(done)}</b> / {len(rows) - len(exempt)}　<b class=check>待核 {len(check)}</b>　<b class=warn>未交 {len(missing)}</b></span></div>"]
    parts += [f"<div class=warn>{escape(note)}，未交名单可能不准。</div>" for note in result["problems"]]
    if item.get("caution"):
        parts.append(f"<div class=sub>{escape(item['caution'])}</div>")
    if missing:
        parts.append("<div class=modes><span class=sub>点名字，标为</span>"
                     + "".join(button(mode, item=key, mode=mode) for mode in (DONE, EXEMPT)) + "</div>")
        groups = {"未交": [row["name"] for row in missing]} if item["by"] == "unit" else grouped(missing)
        for unit, names in groups.items():
            parts.append(f"<div class=unit><span class=sub>{escape(unit)} {len(names)}</span><div class=names>"
                         + "".join(button(name, "", item=key, who=name) for name in names) + "</div></div>")
        parts.append(fold(key + "-draft", "催办草稿", f"<pre id=draft-{key}>{escape(reminder(result))}</pre>"
                          + button("复制", copy="draft-" + key)))
    if check or result["unmatched"]:
        body = "".join(render_row(row, key, ((DONE, DONE), (MISSING, MISSING), (EXEMPT, EXEMPT))) for row in check)
        strangers = {}
        for entry in result["unmatched"]:
            strangers.setdefault(entry["name"], entry)
        known = {row["name"] for row in rows}
        senders = {entry["name"]: entry["sender"] for entry in result["unmatched"] if entry["sender"]}
        for name, entry in strangers.items():
            sender = senders.get(name, "")
            body += (f"<div class=row><span class=file>不在应交名单　{describe_files({'files': [entry]})}</span>"
                     + (button(f"把{sender}加进名单", item=key, add=sender)
                        if item["by"] == "person" and sender and sender not in known else "") + "</div>")
        parts.append(fold(key + "-check", f"需要您看一眼 {len(check) + len(strangers)}", body, True))
    for title, group, status in (("已交", done, DONE), ("免交", exempt, EXEMPT)):
        if group:
            body = "".join(render_row(row, key, ((("撤销标记", "清除"),) if row["marked"] else (("改为未交", MISSING),)))
                           for row in group)
            parts.append(fold(f"{key}-{status}", f"{title} {len(group)}", body))
    unit_field = "" if item["by"] == "unit" else "<input name=unit placeholder=所属单位 aria-label=所属单位 size=12>"
    example = "如 学工" if item["by"] == "unit" else "姓名"
    members = "".join(button(row["name"] + " ×", item=key, remove=row["name"]) for row in rows) if item["by"] == "unit" else ""
    parts.append(fold(key + "-set", "增减应交名单",
                      f'<div class=names style="margin-top:8px">{members}</div><form data-action=add_target data-item="{escape(key)}">'
                      f'<input name=name placeholder="{example}" aria-label=应交对象 required size=12>{unit_field}<button>加进应交名单</button></form>'
                      + f'<div style="margin-top:8px">{button("结束这项收件", item=key, close=item["title"])}</div>'))
    return "".join(parts) + "</section>"


NEW_ITEM = """<form data-action=add_item><input name=title placeholder="收什么，如 年度考核表" aria-label=标题 required size=22>
<label class=sub>截止 <input name=deadline type=date required></label><label class=sub>从哪天开始查 <input name=since type=date></label>
<input name=keywords placeholder="文件名关键词" aria-label=文件名关键词 required size=16>
<select name=by aria-label=按什么收><option value=unit>按系部收</option><option value=person>按人收</option></select>
<input name=units placeholder="系部，用顿号隔开（按人收不用填）" aria-label=系部 size=32 value="{units}"><button>新建</button></form>"""


def render_main(desk, today=None):
    results = desk.results()
    units = next((result["item"]["units"] for result in results if result["item"]["by"] == "unit"), [])
    return (f"<div class=head><h1>收件催办台</h1><span class=sub>上次核对 {escape(desk.checked_at())}。催办文字只是草稿，不会自动发送。</span>"
            f"<span class=count>{button('重新核对', '', refresh=1)}</span></div>"
            + "".join(render_card(result, today or date.today()) for result in results)
            + f"<section class=card>{fold('new', '新建一项收件', NEW_ITEM.format(units=escape('、'.join(units))))}</section>")


def render_page(desk, token):
    return ("<!doctype html><html lang=zh-CN><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
            f"<title>收件催办台</title><style>{STYLE}</style><body data-token='{token}'><main>{render_main(desk)}</main>"
            f"<div id=toast role=status hidden></div><script>{SCRIPT}</script></body></html>")


# ---- 本机服务 ----

def perform(desk, request):
    text = {key: str(value) for key, value in request.items()}
    action = text.get("action")
    if action == "mark":
        desk.mark(text["item"], text["who"], text["status"])
    elif action == "add_target":
        desk.add_target(text["item"], text["name"], text.get("unit", ""))
    elif action == "remove_target":
        desk.remove_target(text["item"], text["name"])
    elif action == "add_item":
        desk.add_item(text["title"], text["deadline"], text["by"], text["keywords"], text.get("units", ""), text.get("since", ""))
    elif action == "close_item":
        desk.close_item(text["item"])
    elif action == "refresh":
        desk.refresh()
    else:
        raise ValueError("无法识别的操作")


def build_server(desk, port=PORT):
    token = secrets.token_urlsafe(24)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            return

        def _local(self):
            # 只认本机地址，避免别的网页借域名指向本机来读取名单。
            return self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"

        def _send(self, status, body, kind):
            data = body.encode("utf-8")
            self.send_response(status)
            for name, value in (("Content-Type", kind + "; charset=utf-8"), ("Content-Length", str(len(data))),
                                ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
                                ("X-Frame-Options", "DENY"), ("Referrer-Policy", "no-referrer")):
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):  # noqa: N802
            if not self._local():
                self._send(403, "只能在本机打开", "text/plain")
            elif self.path == "/":
                self._send(200, render_page(desk, token), "text/html")
            elif self.path == "/health":
                self._send(200, "submission-tracker", "text/plain")
            else:
                self._send(404, "没有这个页面", "text/plain")

        def do_POST(self):  # noqa: N802
            supplied = self.headers.get("X-Tracker", "").encode("utf-8", "replace")
            if self.path != "/api" or not self._local() or not hmac.compare_digest(supplied, token.encode()):
                self._send(403, json.dumps({"error": "页面已过期，请刷新后再试"}, ensure_ascii=False), "application/json")
                return
            try:
                length = min(int(self.headers.get("Content-Length") or 0), 65536)
                perform(desk, json.loads(self.rfile.read(length)))
                status, body = 200, {"html": render_main(desk)}
            except (KeyError, TypeError, AttributeError):
                status, body = 400, {"error": "内容不完整"}
            except ValueError as exc:
                status, body = 400, {"error": str(exc)}
            except OSError:
                status, body = 500, {"error": "没有保存成功，请再试一次"}
            self._send(status, json.dumps(body, ensure_ascii=False), "application/json")

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


# ---- 命令 ----

def import_roster(path, unit_column, name_column, post_column, first_row):
    from openpyxl import load_workbook

    sheet = load_workbook(path, data_only=True).worksheets[0]
    people, seen = [], set()
    for row in range(first_row, sheet.max_row + 1):
        unit, name, post = (str(sheet[f"{column}{row}"].value or "").strip()
                            for column in (unit_column, name_column, post_column))
        if name and unit and name not in seen:
            seen.add(name)
            people.append({"name": name, "unit": unit, "post": post})
    return people


def command_refresh(_args):
    desk = Desk()
    desk.refresh()
    failed = False
    for result in desk.results():
        print(result["item"]["title"] + "：" + "，".join(f"{status} {len(by_status(result, status))}" for status in STATUSES))
        for problem in result["problems"]:
            failed = True
            print("  注意：" + problem)
    return int(failed)


def is_running(port):
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f"http://127.0.0.1:{port}/health", timeout=2) as response:
            return response.read() == b"submission-tracker"
    except OSError:
        return False


def command_serve(args):
    if is_running(args.port):
        return 0
    build_server(Desk(), args.port).serve_forever()
    return 0


def command_roster(args):
    people = import_roster(args.workbook, args.unit, args.name, args.post, args.first_row)
    if not people:
        raise SystemExit("没有读到人员，请核对列号。")
    write_json(DATA_DIR / "名单.json", people)
    print(f"已导入 {len(people)} 人")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("refresh", help="重新核对并在终端显示数量").set_defaults(run=command_refresh)
    serve = commands.add_parser("serve", help="启动本机页面")
    serve.add_argument("--port", type=int, default=PORT)
    serve.set_defaults(run=command_serve)
    roster = commands.add_parser("import-roster", help="从 Excel 通讯录导入名单")
    roster.add_argument("workbook")
    roster.add_argument("--unit", default="B")
    roster.add_argument("--name", default="C")
    roster.add_argument("--post", default="F")
    roster.add_argument("--first-row", type=int, default=3)
    roster.set_defaults(run=command_roster)
    args = parser.parse_args(argv)
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
