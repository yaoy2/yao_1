"""M40 收件台账命令行，供本机 Codex 查收任务读写进度。不发送消息，不读写材料文件。

  python scripts/collection_ledger.py show              开出到期的新一期，输出还没收齐的收件项
  python scripts/collection_ledger.py show --all        同时输出已收齐和已结束的
  python scripts/collection_ledger.py apply 结果.json    写入一次查收结果，文件名用 - 时从标准输入读取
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
    today = datetime.now(ledger.BEIJING).date()
    result = cloud.change(lambda document: ledger.roll(document, today), secrets=local_secrets())
    if not result["ok"]:
        return result, 1
    items = result["document"]["items"] if everything else ledger.open_items(result["document"])
    return {"ok": True, "updated_at": result["document"]["updated_at"], "items": items}, 0


def apply(source):
    results = json.loads(sys.stdin.read() if source == "-" else Path(source).read_text(encoding="utf-8"))
    results = results if isinstance(results, list) else [results]

    def operation(document):
        base = document["revision"]
        for result in results:
            document = ledger.apply_check(document, result)
        # 一次写入多项也只算一次修改。
        document["revision"] = base + 1 if results else base
        return document

    saved = cloud.change(operation, secrets=local_secrets())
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
    return {"ok": True, "items": summary}, 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="M40 收件台账")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("show").add_argument("--all", action="store_true")
    commands.add_parser("apply").add_argument("source")
    args = parser.parse_args(argv)
    try:
        output, code = show(args.all) if args.command == "show" else apply(args.source)
    except (OSError, ValueError, KeyError, TypeError) as error:
        output, code = {"ok": False, "message": str(error)}, 1
    print(json.dumps(output, ensure_ascii=False, indent=1))
    return code


if __name__ == "__main__":
    sys.exit(main())
