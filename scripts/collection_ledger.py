"""M40 收件台账命令行，供本机 Codex 查收任务读写进度。不发送消息，不读写材料文件。

  python scripts/collection_ledger.py show              只输出仍在收的项目，收齐或结束的当期不再复查
  python scripts/collection_ledger.py show --all        同时输出已收齐和已结束的
  python scripts/collection_ledger.py apply 结果.json    写入查收结果或用 close_reason 记录明确的结束依据，- 表示标准输入
  python scripts/collection_ledger.py edit 修改.json     修改材料名、收件时间、通知出处等说明，不改交件状态
"""

import argparse
from datetime import datetime
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from utils import collection_ledger as ledger
from utils import collection_ledger_sync as cloud
from utils.todo_chat import local_secrets


def show(everything=False):
    moment = datetime.now(ledger.BEIJING)
    result = cloud.change(lambda document: ledger.roll(document, moment.date()), secrets=local_secrets())
    if not result["ok"]:
        return result, 1
    items = result["document"]["items"] if everything else ledger.open_items(result["document"], moment)
    return {"ok": True, "updated_at": result["document"]["updated_at"], "items": items}, 0


def read_entries(source):
    entries = json.loads(sys.stdin.read() if source == "-" else Path(source).read_text(encoding="utf-8"))
    return entries if isinstance(entries, list) else [entries]


def save_all(entries, step):
    def operation(document):
        base = document["revision"]
        for entry in entries:
            document = step(document, entry)
        # 一次写入多项也只算一次修改。
        document["revision"] = base + 1 if entries else base
        return document

    return cloud.change(operation, secrets=local_secrets())


def edit(source):
    changes = read_entries(source)
    saved = save_all(changes, ledger.edit_entry)
    if not saved["ok"]:
        return saved, 1
    return {"ok": True, "edited": [change.get("item") or change.get("template") for change in changes]}, 0


def apply(source):
    results = read_entries(source)
    skipped = set()

    def step(document, result):
        # 查收途中用户可能刚点了「收完」，跳过这一项，其余照常写入。
        if any(item["id"] == result.get("item") and item["state"] == "closed" for item in document["items"]):
            skipped.add(result["item"])
            return document
        return ledger.apply_check(document, result)

    saved = save_all(results, step)
    if not saved["ok"]:
        return saved, 1
    touched = {result["item"] for result in results}
    summary = []
    for item in saved["document"]["items"]:
        if item["id"] in touched:
            done, total = ledger.progress(item)
            summary.append({"item": item["id"], "title": ledger.full_title(item), "done": done, "total": total,
                            "state": item["state"],
                            "missing": ledger.group_by_unit(ledger.by_status(item, ledger.MISSING)),
                            "check": ledger.group_by_unit(ledger.by_status(item, ledger.CHECK))})
    return {"ok": True, "items": summary, **({"skipped_closed": sorted(skipped)} if skipped else {})}, 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="M40 收件台账")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("show").add_argument("--all", action="store_true")
    commands.add_parser("apply").add_argument("source")
    commands.add_parser("edit").add_argument("source")
    args = parser.parse_args(argv)
    try:
        output, code = (show(args.all) if args.command == "show"
                        else {"apply": apply, "edit": edit}[args.command](args.source))
    except (OSError, ValueError, KeyError, TypeError) as error:
        output, code = {"ok": False, "message": str(error)}, 1
    print(json.dumps(output, ensure_ascii=False, indent=1))
    return code


if __name__ == "__main__":
    sys.exit(main())
