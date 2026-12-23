"""收件催办台：对照应交名单，列出谁交了、谁没交，并起草催办文字。只读取，不发送消息。"""

from __future__ import annotations

import argparse
from datetime import date, datetime
from html import escape
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unicodedata

DATA_DIR = Path(os.environ.get(
    "SUBMISSION_TRACKER_DIR", Path.home() / "Library/Application Support/YaoYao/收件催办台"))
DONE, CHECK, MISSING, EXEMPT = "已交", "待核", "未交", "免交"
STATUSES = (DONE, CHECK, MISSING, EXEMPT)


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
    return [(person["name"], person["unit"]) for person in roster if person["name"] not in skipped]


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
        return units & set(names), CHECK
    return {entry["sender"]} & set(names), CHECK


def evaluate(item, roster, entries, problems=()):
    targets = expected_targets(item, roster)
    rows = {name: {"name": name, "unit": unit, "status": MISSING, "note": "", "files": []} for name, unit in targets}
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
        if name in rows:
            rows[name].update(status=mark["status"], note=mark.get("note", ""))
    return {"item": item, "rows": list(rows.values()), "unmatched": unmatched, "problems": list(problems)}


def refresh_item(item, roster, search=search_dingtalk):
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
    return evaluate(item, roster, entries, problems)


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


# ---- 页面 ----

STYLE = """
:root{--bg:#faf7f0;--card:#fffdf8;--ink:#2d2923;--sub:#756d62;--line:#e4dccd;--red:#a8432f;--green:#48704b;--amber:#8a6414}
@media(prefers-color-scheme:dark){:root{--bg:#1d1b18;--card:#272420;--ink:#ece6da;--sub:#a79f92;--line:#3d3831;--red:#e58d78;--green:#94c197;--amber:#dcb667}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.6 -apple-system,"PingFang SC",sans-serif}
main{max-width:1060px;margin:0 auto;padding:24px 20px 48px}h1{font-size:22px;margin:0}h2{font-size:17px;margin:0}
.sub{color:var(--sub);font-size:13px}.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 18px;margin-top:14px}
.head{display:flex;flex-wrap:wrap;gap:4px 14px;align-items:baseline}.count{margin-left:auto;font-variant-numeric:tabular-nums}
.warn{color:var(--red)}.done{color:var(--green)}.check{color:var(--amber)}
dl{display:grid;grid-template-columns:max-content 1fr;gap:4px 14px;margin:10px 0}dt{color:var(--sub)}dd{margin:0;overflow-wrap:anywhere}
details{margin-top:6px}summary{cursor:pointer;color:var(--sub);font-size:13px}pre{white-space:pre-wrap;font:inherit;border-left:3px solid var(--line);margin:8px 0;padding-left:12px}
button{font:inherit;font-size:13px;color:inherit;background:transparent;border:1px solid var(--line);border-radius:6px;padding:3px 12px;cursor:pointer}
@media(max-width:560px){dl{grid-template-columns:1fr}dd{margin-bottom:6px}}
"""
SCRIPT = """
document.querySelectorAll('button[data-copy]').forEach(b=>b.onclick=async()=>{
const p=document.getElementById(b.dataset.copy);try{await navigator.clipboard.writeText(p.textContent);b.textContent='已复制'}
catch(e){const r=document.createRange();r.selectNodeContents(p);const s=getSelection();s.removeAllRanges();s.addRange(r);b.textContent='已选中，按 Command+C'}});
"""


def days_text(deadline, today):
    days = (date.fromisoformat(deadline) - today).days
    return f"还有 {days} 天" if days > 0 else "今天截止" if days == 0 else f"已过期 {-days} 天"


def describe_file(entry):
    detail = " ".join(part for part in (entry["source"], entry["sender"], entry["at"]) if part)
    return f"{escape(entry['name'])} <span class=sub>{escape(detail)}</span>"


def render_card(result, index, today):
    item, rows = result["item"], result["rows"]
    done, check, missing = (by_status(result, status) for status in (DONE, CHECK, MISSING))
    due = len(rows) - len(by_status(result, EXEMPT))
    parts = [f"<section class=card><div class=head><h2>{escape(item['title'])}</h2>",
             f"<span class=sub>{escape(item['deadline'])} 截止，{days_text(item['deadline'], today)}</span>",
             f"<span class=count><b class=done>已交 {len(done)}</b> / {due}　<b class=check>待核 {len(check)}</b>　<b class=warn>未交 {len(missing)}</b></span></div>"]
    for note in result["problems"]:
        parts.append(f"<div class=warn>{escape(note)}，未交名单可能不准。</div>")
    if item.get("caution"):
        parts.append(f"<div class=check>{escape(item['caution'])}</div>")
    if missing:
        parts.append("<dl>")
        if item["by"] == "unit":
            parts.append(f"<dt>未交</dt><dd>{escape('、'.join(row['name'] for row in missing))}</dd>")
        else:
            parts += [f"<dt>{escape(unit)} {len(names)}</dt><dd>{escape('、'.join(names))}</dd>"
                      for unit, names in grouped(missing).items()]
        parts.append(f"</dl><details><summary>催办草稿</summary><pre id=draft{index}>{escape(reminder(result))}</pre>"
                     f"<button data-copy=draft{index}>复制</button></details>")
    if check or result["unmatched"]:
        lines = [f"<li>{escape(row['name'])}　{escape(row['note'])}{'；'.join(map(describe_file, row['files']))}</li>" for row in check]
        lines += [f"<li>不在应交名单　{describe_file(entry)}</li>" for entry in result["unmatched"]]
        parts.append(f"<details open><summary>需要您看一眼 {len(lines)}</summary><ul>{''.join(lines)}</ul></details>")
    if done:
        lines = [f"<li>{escape(row['name'])}　{escape(row['note'])}{'；'.join(map(describe_file, row['files']))}</li>" for row in done]
        parts.append(f"<details><summary>已交明细 {len(done)}</summary><ul>{''.join(lines)}</ul></details>")
    return "".join(parts) + "</section>"


def render(results, now):
    ordered = sorted(results, key=lambda result: result["item"]["deadline"])
    cards = "".join(render_card(result, index, now.date()) for index, result in enumerate(ordered))
    return ("<!doctype html><html lang=zh-CN><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
            f"<title>收件催办台</title><style>{STYLE}</style><main><h1>收件催办台</h1>"
            f"<div class=sub>更新于 {now:%Y-%m-%d %H:%M}。催办文字只是草稿，不会自动发送。</div>{cards}</main><script>{SCRIPT}</script></html>")


# ---- 命令 ----

def import_roster(path, unit_column, name_column, post_column, first_row):
    from openpyxl import load_workbook

    sheet = load_workbook(path, read_only=False, data_only=True).worksheets[0]
    people, seen = [], set()
    for row in range(first_row, sheet.max_row + 1):
        unit, name, post = (str(sheet[f"{column}{row}"].value or "").strip()
                            for column in (unit_column, name_column, post_column))
        if name and unit and name not in seen:
            seen.add(name)
            people.append({"name": name, "unit": unit, "post": post})
    return people


def command_refresh(args):
    roster, items = read_json(DATA_DIR / "名单.json"), read_json(DATA_DIR / "收件.json")
    results = [refresh_item(item, roster) for item in items if not item.get("closed")]
    page = DATA_DIR / "进度.html"
    write_text(page, render(results, datetime.now()))
    for result in results:
        counts = "，".join(f"{status} {len(by_status(result, status))}" for status in STATUSES)
        print(f"{result['item']['title']}：{counts}")
        for problem in result["problems"]:
            print("  注意：" + problem)
    print(page)
    if args.open:
        subprocess.run(["open", str(page)], check=False)
    return 1 if any(result["problems"] for result in results) else 0


def command_mark(args):
    path = DATA_DIR / "收件.json"
    items, roster = read_json(path), read_json(DATA_DIR / "名单.json")
    item = next((item for item in items if item["id"] == args.item), None)
    if item is None:
        raise SystemExit("没有这项收件：" + args.item)
    if args.who not in {name for name, _unit in expected_targets(item, roster)}:
        raise SystemExit("应交名单里没有：" + args.who)
    marks = item.setdefault("marks", {})
    if args.status == "清除":
        marks.pop(args.who, None)
    else:
        marks[args.who] = {"status": args.status, "note": args.note}
    write_json(path, items)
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
    refresh = commands.add_parser("refresh", help="重新核对并生成进度页")
    refresh.add_argument("--open", action="store_true")
    refresh.set_defaults(run=command_refresh)
    mark = commands.add_parser("mark", help="人工标记一个应交对象")
    mark.add_argument("item")
    mark.add_argument("who")
    mark.add_argument("status", choices=(*STATUSES, "清除"))
    mark.add_argument("--note", default="")
    mark.set_defaults(run=command_mark)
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
