"""CLI for publishing immutable M35 daily market reviews and post-hoc verification checks.

Usage:
  python scripts/publish_market_review.py publish <entry_payload.json> [--date YYYY-MM-DD]
  python scripts/publish_market_review.py verify-append <YYYY-MM-DD> <checks.json>
  python scripts/publish_market_review.py audit
"""

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from utils import market_review as review
from utils import market_review_sync as cloud


def cmd_publish(args):
    source = Path(args.json_file)
    raw = json.loads(source.read_text(encoding="utf-8"))
    if isinstance(raw, dict) and "payload" in raw and "date" in raw:
        entry_date = args.date or raw["date"]
        payload = raw["payload"]
        sealed_at = args.sealed_at or raw.get("sealed_at")
    else:
        entry_date = args.date
        if not entry_date:
            raise ValueError("JSON 中缺少 date 字段时，必须传入 --date YYYY-MM-DD。")
        payload = raw
        sealed_at = args.sealed_at

    result = cloud.publish_entry(entry_date, payload, sealed_at=sealed_at)
    entry = result["entry"]
    print(f"已封存并上传至 {cloud.PRIVATE_REPO}/{review.entry_repo_path(entry['date'])}")
    print(f"  date:          {entry['date']}")
    print(f"  sealed_at:     {entry['sealed_at']}")
    print(f"  content_sha:   {entry['content_sha256']}")
    print(f"  prev_sha:      {entry['prev_entry_sha256'] or '(genesis)'}")
    print(f"  predictions:   {len(entry['payload']['predictions'])}")
    print(f"  sources:       {len(entry['payload']['sources'])}")
    return 0


def cmd_verify_append(args):
    source = Path(args.checks_file)
    raw = json.loads(source.read_text(encoding="utf-8"))
    checks = raw["checks"] if isinstance(raw, dict) and "checks" in raw else raw
    result = cloud.append_verification(args.date, checks)
    print(f"已追加回验记录至 {cloud.PRIVATE_REPO}/{review.verification_repo_path(args.date)}")
    print(f"  total_checks:  {len(result['verification']['checks'])}")
    return 0


def cmd_audit(_args):
    report = cloud.audit_archive()
    if not report.get("ok"):
        print("审计发现异常：", json.dumps(report, ensure_ascii=False, indent=2))
        return 1
    print(f"审计通过：共 {report['count']} 篇封存复盘，全部 SHA-256 与哈希链完整一致。")
    print("  dates:", ", ".join(report["dates"]))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="M35 市场复盘日志发布与审计工具")
    sub = parser.add_subparsers(dest="command", required=True)

    p_pub = sub.add_parser("publish", help="封存并上传单日复盘（只写一次，已存在则拒绝覆盖）")
    p_pub.add_argument("json_file", help="复盘 JSON 文件路径")
    p_pub.add_argument("--date", help="指定复盘日期 YYYY-MM-DD")
    p_pub.add_argument("--sealed-at", help="指定封存时间戳（默认当前北京时间）")
    p_pub.set_defaults(func=cmd_publish)

    p_ver = sub.add_parser("verify-append", help="追加事后回验记录（不修改原封存档案）")
    p_ver.add_argument("date", help="原复盘日期 YYYY-MM-DD")
    p_ver.add_argument("checks_file", help="回验记录 JSON 文件路径")
    p_ver.set_defaults(func=cmd_verify_append)

    p_aud = sub.add_parser("audit", help="全库 SHA-256 与哈希链完整性审计")
    p_aud.set_defaults(func=cmd_audit)

    parsed = parser.parse_args(argv)
    try:
        return parsed.func(parsed)
    except Exception as exc:
        print(f"操作已停止：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
