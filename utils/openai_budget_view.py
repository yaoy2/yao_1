"""Compact, escaped HTML for the M13 report. No JavaScript or remote assets."""

from datetime import timedelta, timezone
from decimal import Decimal
from html import escape

from utils.openai_budget import Project, Report


BEIJING = timezone(timedelta(hours=8))
WEEK = timedelta(days=7)

STYLE = """
<style>
.m13 {color:var(--colors-ink); font-size:.9rem; font-variant-numeric:tabular-nums}
.m13 .line {display:grid; grid-template-columns:minmax(145px,2fr) repeat(3,minmax(95px,1fr)) minmax(125px,1.3fr);
  gap:12px; align-items:center; text-align:right; padding:10px 14px}
.m13 .line > :first-child {text-align:left}
.m13 .head,.m13 small {font-size:.78rem; color:var(--colors-ink-muted-48)}
.m13 small {display:block; overflow-wrap:anywhere}
.m13 details {background:var(--colors-surface-paper); border:1px solid var(--colors-hairline);
  border-radius:10px; margin-bottom:6px}
.m13 summary {cursor:pointer; list-style:none; border-radius:10px}
.m13 summary::-webkit-details-marker {display:none}
.m13 summary:hover,.m13 details[open] summary {background:var(--colors-surface-pearl)}
.m13 summary b {overflow-wrap:anywhere}
.m13 summary b:before {content:'▸ '; color:var(--colors-primary)}
.m13 details[open] summary b:before {content:'▾ '}
.m13 .urgent {color:var(--colors-danger); font-weight:600}
.m13 .note {padding:6px 14px; font-size:.82rem; overflow-wrap:anywhere}
.m13 .keyrow {display:grid; grid-template-columns:minmax(120px,2fr) 1fr 1.5fr; align-items:center;
  gap:8px; padding:7px 14px; border-top:1px solid var(--colors-hairline); overflow-wrap:anywhere}
.m13 .keyrow > :last-child {text-align:right}
.m13 .mobile {display:none}
@media(max-width:720px) {
  .m13 .head {display:none}
  .m13 .line {grid-template-columns:repeat(3,minmax(0,1fr)); padding:9px; gap:6px; font-size:.84rem; overflow-wrap:anywhere}
  .m13 .line > :first-child {grid-column:1/3}
  .m13 .line > :last-child {grid-column:3; grid-row:1}
  .m13 .mobile {display:block}
  .m13 .keyrow {grid-template-columns:1fr 1fr; padding:7px 9px; font-size:.8rem}
  .m13 .keyrow > :first-child {grid-column:1/3}
}
</style>
"""


def money(amount):
    if amount is None:
        return "—"
    if 0 < abs(amount) < Decimal("0.01"):
        return "<$0.01" if amount > 0 else "−<$0.01"
    return f"${amount:,.2f}"


def _expiry(key, now):
    if key.expires_at is None:
        return "未设到期日" if key.expiry_known else "到期时间未知"
    delta = key.expires_at - now
    date = key.expires_at.astimezone(BEIJING).strftime("%Y-%m-%d %H:%M:%S")
    if delta.total_seconds() <= 0:
        return f"{date}<small>已过期</small>"
    if key.status == "有效" and delta <= WEEK:
        left = f"剩 {delta.days} 天" if delta.days else "不足 24 小时"
        return f'<span class="urgent">{date}</span><small>{left}</small>'
    return date


def _key_summary(project, now):
    if project.keys_error:
        return "读取失败"
    keys = project.keys
    if not keys:
        return "无 Key"
    active = [k for k in keys if k.status == "有效" and (not k.expires_at or k.expires_at > now)]
    dates = [k.expires_at for k in active if k.expires_at]
    if dates:
        first = min(dates)
        label = first.astimezone(BEIJING).strftime("%Y-%m-%d")
        if first - now <= WEEK:
            label = f'<span class="urgent">{label}</span>'
    elif any(not k.expiry_known or k.status == "状态未知" for k in keys):
        label = "待核对"
    else:
        label = "未设到期日" if active else "无有效 Key"
    return f"{label}<small>{len(active)} 有效 / 共 {len(keys)} 把</small>"


def _project_html(project: Project, now, expanded):
    remaining = project.remaining
    budget = money(project.limit)
    if project.limit_error:
        budget = "未查到" if project.limit_error == "未设置或无法读取" else "读取失败"
    balance = escape(money(remaining))
    if remaining is not None and remaining < 5:
        label = "超出 " + escape(money(-remaining)) if remaining < 0 else balance
        balance = f'<span class="urgent">{label}</span>'
    if project.limit and project.spent is not None:
        balance += f"<small>已用 {project.spent / project.limit:.1%}</small>"
    name = escape(project.name) + (" · 已归档" if project.archived else "")
    parts = [
        '<details open>' if expanded else '<details>',
        f'<summary class="line"><div><b>{name}</b><small>{escape(project.id)}</small></div>',
        f'<div><small class="mobile">月硬上限</small>{escape(budget)}</div>',
        f'<div><small class="mobile">本月已用</small>{escape(money(project.spent))}</div>',
        f'<div><small class="mobile">预计剩余</small>{balance}</div>',
        f'<div><small class="mobile">最近到期</small>{_key_summary(project, now)}</div></summary>',
    ]
    if project.limit_error:
        parts.append(f'<div class="note">月硬上限 · {escape(project.limit_error)}</div>')
    if project.keys_error:
        parts.append(f'<div class="note">Key 列表 · {escape(project.keys_error)}</div>')
    elif not project.keys:
        parts.append('<div class="note">项目中没有可列出的 Key。</div>')
    for key in project.keys:
        status = key.status
        if key.expires_at and key.expires_at <= now and status != "已撤销":
            status = "已过期"
        parts.append(
            f'<div class="keyrow"><div>{escape(key.name)}<small>{escape(key.id)}</small></div>'
            f'<div>{escape(status)}</div><div>{_expiry(key, now)}</div></div>'
        )
    return "".join(parts) + "</details>"


def render_projects(report: Report, query="", expand=False):
    needle = query.strip().casefold()
    rows = []
    for project in report.projects:
        matches_key = needle and any(needle in f"{k.name} {k.id}".casefold() for k in project.keys)
        if needle and not matches_key and needle not in f"{project.name} {project.id}".casefold():
            continue
        rows.append(_project_html(project, report.as_of, expand or matches_key))
    if not rows:
        return ""
    return (
        STYLE + '<div class="m13"><div class="line head"><span>项目 / ID</span>'
        '<span>月硬上限</span><span>本月已用</span><span>预计剩余</span>'
        '<span>最近到期 · 北京时间</span></div>' + "".join(rows) + "</div>"
    )
