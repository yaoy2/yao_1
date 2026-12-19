"""CLI for publishing immutable M35 daily market reviews, policy quotes, and verification checks.

Usage:
  python scripts/publish_market_review.py publish <entry_payload.json> [--date YYYY-MM-DD]
  python scripts/publish_market_review.py publish-policies <policies.json>
  python scripts/publish_market_review.py verify-append <YYYY-MM-DD> <checks.json>
  python scripts/publish_market_review.py export-policy-html [-o out.html] [--date YYYY-MM-DD] [--query ...]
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


def cmd_publish_policies(args):
    source = Path(args.policies_file)
    raw = json.loads(source.read_text(encoding="utf-8"))
    if isinstance(raw, dict):
        items = raw.get("items", [])
        scope_note = args.scope_note or raw.get("scope_note", "")
    else:
        items = raw
        scope_note = args.scope_note or ""
    result = cloud.publish_policies(items, scope_note=scope_note)
    print(f"已写入政策原文库 {cloud.PRIVATE_REPO}/{review.POLICY_INDEX_PATH}")
    print(f"  added_ids:     {', '.join(result['added_ids']) or '(none, metadata merged)'}")
    print(f"  markdown_md:   {', '.join(result['written_md'])}")
    print(f"  total_items:   {len(result['policy_index']['items'])}")
    return 0


def cmd_export_policy_html(args):
    res = cloud.load_policy_index()
    if not res.get("ok"):
        raise RuntimeError(res.get("message", "无法读取政策原文库。"))
    pidx = res["policy_index"]
    start_d = args.date or args.start_date or ""
    end_d = args.date or args.end_date or ""
    matched = review.search_policies(
        pidx,
        query=args.query or "",
        institution=args.institution or "",
        theme=args.theme or "",
        keyword=args.keyword or "",
        start_date=start_d,
        end_date=end_d,
    )
    if not matched:
        raise RuntimeError("没有匹配到符合条件的政策原文。")
    scope = pidx.get("scope_notes", {}).get(args.date, "") if args.date else ""
    html = review.render_policy_timeline_html(
        matched,
        title=args.title or "金融风险与稳市表态原文",
        scope_note=scope or "通稿条目按官网发布时间排列。仅标日期的报告按发布日期列在当日末尾。",
    )
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    print(f"已生成独立时间线 HTML：{out}（{len(matched)} 条原文）")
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
    print(
        f"审计通过：共 {report['count']} 篇封存复盘、{report.get('policy_count', 0)} 条政策原文，"
        "全部 SHA-256 与哈希链完整一致。"
    )
    print("  dates:", ", ".join(report["dates"]))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="M35 市场复盘日志与政策原文库发布/审计工具")
    sub = parser.add_subparsers(dest="command", required=True)

    p_pub = sub.add_parser("publish", help="封存并上传单日复盘（只写一次，已存在则拒绝覆盖）")
    p_pub.add_argument("json_file", help="复盘 JSON 文件路径")
    p_pub.add_argument("--date", help="指定复盘日期 YYYY-MM-DD")
    p_pub.add_argument("--sealed-at", help="指定封存时间戳（默认当前北京时间）")
    p_pub.set_defaults(func=cmd_publish)

    p_pol = sub.add_parser("publish-policies", help="写入官方政策与表态原文（归档为 .md + 倒排索引）")
    p_pol.add_argument("policies_file", help="政策原文 JSON 文件路径")
    p_pol.add_argument("--scope-note", help="当日口径说明")
    p_pol.set_defaults(func=cmd_publish_policies)

    p_exp = sub.add_parser("export-policy-html", help="将指定日期或检索条件下的政策原文渲染为独立 HTML")
    p_exp.add_argument("-o", "--output", required=True, help="输出 HTML 文件路径")
    p_exp.add_argument("--date", help="指定发布日期 YYYY-MM-DD")
    p_exp.add_argument("--start-date", help="起始日期 YYYY-MM-DD")
    p_exp.add_argument("--end-date", help="结束日期 YYYY-MM-DD")
    p_exp.add_argument("--institution", help="发布机构")
    p_exp.add_argument("--theme", help="政策主题")
    p_exp.add_argument("--keyword", help="关键词")
    p_exp.add_argument("--query", help="全文检索词")
    p_exp.add_argument("--title", help="导出页面主标题")
    p_exp.set_defaults(func=cmd_export_policy_html)

    p_ver = sub.add_parser("verify-append", help="追加事后回验记录（不修改原封存档案）")
    p_ver.add_argument("date", help="原复盘日期 YYYY-MM-DD")
    p_ver.add_argument("checks_file", help="回验记录 JSON 文件路径")
    p_ver.set_defaults(func=cmd_verify_append)

    p_aud = sub.add_parser("audit", help="全库 SHA-256、哈希链与政策原文完整性审计")
    p_aud.set_defaults(func=cmd_audit)

    parsed = parser.parse_args(argv)
    if parsed.command in {"publish", "publish-policies", "verify-append"}:
        if not json.loads((ROOT / "config/m35_watch_schedule.json").read_text(encoding="utf-8"))["enabled"]:
            parser.error("M35 已停用，历史归档只读。")
    try:
        return parsed.func(parsed)
    except Exception as exc:
        print(f"操作已停止：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
