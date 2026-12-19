"""M35 · Password-protected, immutable daily market review calendar, tactical playbook, and policy quote archive."""

from datetime import date
import hashlib
import hmac
from html import escape
import importlib
import os
import time

import streamlit as st

from utils import budget_auth
from utils.auth_gate import auth_gate_card
from utils import market_review as review
from utils import market_review_sync as cloud
from utils.ui_theme import render_home_link

if getattr(budget_auth, "BUDGET_AUTH_VERSION", 0) < 2:
    budget_auth = importlib.reload(budget_auth)


PAGE_CSS = """
<style>
.m35-seal-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px 14px;
  padding: 9px 14px;
  border-radius: 10px;
  border: 1px solid #cfe5d8;
  background: #e4f2ea;
  margin-bottom: 10px;
  font-size: 12.5px;
  color: #1f6b47;
}
.m35-seal-bar.is-invalid {
  border-color: #fcebef;
  background: #fcebef;
  color: #a62639;
}
.m35-seal-meta {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 11.5px;
  color: var(--colors-ink-muted-80);
}
.m35-header-card {
  padding: 13px 16px;
  border-radius: 12px;
  border: 1px solid var(--colors-hairline);
  background: var(--colors-surface-paper);
  margin-bottom: 10px;
}
.m35-header-top {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-bottom: 5px;
}
.m35-date-chip {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
  font-weight: 600;
  color: #3d4c53;
  background: #edf1f2;
  padding: 2px 8px;
  border-radius: 6px;
}
.m35-title {
  margin: 2px 0 4px 0;
  font-size: 19px;
  font-weight: 650;
  color: var(--colors-ink);
  line-height: 1.3;
}
.m35-subtitle {
  margin: 0;
  font-size: 12.5px;
  color: var(--colors-ink-muted-80);
  line-height: 1.5;
}
.m35-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  margin-top: 8px;
}
.m35-tag {
  font-size: 11px;
  color: var(--colors-ink-muted-80);
  background: var(--colors-surface-pearl);
  border: 1px solid var(--colors-hairline);
  padding: 1px 7px;
  border-radius: 999px;
}
.m35-pill {
  display: inline-block;
  font-size: 11px;
  font-weight: 600;
  padding: 2px 8px;
  border-radius: 999px;
  white-space: nowrap;
}
.m35-pill-bullish, .m35-pill-true { background: #e4f2ea; color: #1f6b47; }
.m35-pill-bearish, .m35-pill-false { background: #fcebef; color: #a62639; }
.m35-pill-cautious, .m35-pill-warn { background: var(--colors-warning-soft, #faecd8); color: var(--colors-warning, #9a5514); }
.m35-pill-neutral { background: #edf1f2; color: #3d4c53; }
.m35-playbook-box {
  padding: 12px 14px;
  border-radius: 12px;
  border: 1px solid var(--colors-hairline-strong);
  border-left: 4px solid #3d4c53;
  background: #edf1f2;
  margin-bottom: 12px;
}
.m35-playbook-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 6px 10px;
  margin-bottom: 6px;
}
.m35-playbook-title {
  font-size: 14.5px;
  font-weight: 700;
  color: var(--colors-ink);
}
.m35-playbook-summary {
  margin: 0 0 9px 0;
  font-size: 12.5px;
  color: #3d4c53;
  line-height: 1.5;
}
.m35-metric-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(195px, 1fr));
  gap: 8px;
  margin-bottom: 10px;
}
.m35-metric-card {
  padding: 8px 10px;
  border-radius: 8px;
  border: 1px solid var(--colors-hairline);
  background: var(--colors-surface-paper);
  font-size: 12px;
}
.m35-metric-top {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 6px;
  margin-bottom: 4px;
}
.m35-metric-name { font-weight: 700; color: var(--colors-ink); font-size: 12.5px; }
.m35-metric-time { font-size: 10.5px; color: var(--colors-ink-muted-48); }
.m35-sig-bull { color: #1f6b47; font-size: 11.5px; line-height: 1.45; }
.m35-sig-bear { color: #a62639; font-size: 11.5px; line-height: 1.45; }
.m35-scen-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
}
@media (max-width: 960px) {
  .m35-scen-grid { grid-template-columns: 1fr; }
}
.m35-scen-card {
  padding: 9px 11px;
  border-radius: 9px;
  border: 1px solid var(--colors-hairline);
  background: var(--colors-surface-paper);
  font-size: 12px;
  line-height: 1.5;
}
.m35-scen-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 4px 6px;
  margin-bottom: 5px;
}
.m35-scen-title { font-weight: 700; color: var(--colors-ink); font-size: 12.5px; }
.m35-grid-2 {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
  margin: 8px 0 12px 0;
}
@media (max-width: 820px) {
  .m35-grid-2 { grid-template-columns: 1fr; }
}
.m35-mini-card {
  padding: 11px 13px;
  border-radius: 10px;
  border: 1px solid var(--colors-hairline);
  background: var(--colors-surface-paper);
}
.m35-mini-card-head {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-bottom: 5px;
}
.m35-mini-card h4 {
  margin: 0;
  font-size: 13.5px;
  font-weight: 650;
  color: var(--colors-ink);
  line-height: 1.35;
}
.m35-mini-card p {
  margin: 0;
  font-size: 12.5px;
  color: var(--colors-ink-muted-80);
  line-height: 1.55;
}
.m35-row-card {
  padding: 10px 13px;
  border-radius: 10px;
  border: 1px solid var(--colors-hairline);
  background: var(--colors-surface-paper);
  margin-bottom: 8px;
}
.m35-row-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 6px 10px;
  margin-bottom: 4px;
}
.m35-row-title { font-size: 13.5px; font-weight: 650; color: var(--colors-ink); }
.m35-row-body { font-size: 12.5px; color: var(--colors-ink-muted-80); line-height: 1.55; margin: 2px 0 0 0; }
.m35-policy-card {
  display: grid;
  grid-template-columns: 122px minmax(0, 1fr);
  gap: 14px;
  padding: 13px 15px;
  border: 1px solid var(--colors-hairline);
  border-radius: 10px;
  background: var(--colors-surface-paper);
  margin-bottom: 10px;
}
@media (max-width: 680px) {
  .m35-policy-card { grid-template-columns: 1fr; gap: 8px; }
}
.m35-policy-stamp {
  padding-right: 10px;
  border-right: 1px solid var(--colors-hairline);
  font-variant-numeric: tabular-nums;
}
@media (max-width: 680px) {
  .m35-policy-stamp { border-right: 0; border-bottom: 1px solid var(--colors-hairline); padding: 0 0 6px 0; }
}
.m35-policy-num { font-size: 11.5px; font-weight: 700; color: #3d4c53; display: block; }
.m35-policy-time { font-size: 14px; font-weight: 700; color: var(--colors-ink); display: block; margin: 2px 0; }
.m35-policy-note { font-size: 11px; color: #3d4c53; display: block; }
.m35-policy-source { font-size: 11.5px; color: #3d4c53; margin: 0 0 2px 0; }
.m35-policy-title { font-size: 14.5px; font-weight: 700; color: var(--colors-ink); margin: 0 0 4px 0; line-height: 1.4; }
.m35-policy-ctx { font-size: 12px; color: #3d4c53; margin: 0 0 8px 0; }
.m35-policy-quote {
  margin: 0 0 8px 0;
  padding: 8px 11px;
  border-left: 3px solid #3d4c53;
  background: #edf1f2;
  border-radius: 0 6px 6px 0;
  color: #3d4c53;
  font-size: 13.5px;
  font-weight: 500;
  line-height: 1.55;
}
.m35-policy-links {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 12px;
  margin-top: 8px;
  font-size: 12px;
}
.m35-policy-links a { color: #3d4c53; text-decoration: none; }
.m35-policy-links a:hover { text-decoration: underline; }
.m35-policy-links a.primary-link {
  display: inline-block;
  padding: 3px 9px;
  border-radius: 5px;
  background: #3d4c53;
  color: var(--colors-surface-paper);
  font-weight: 600;
}
.m35-table-wrap {
  width: 100%;
  overflow-x: auto;
  border: 1px solid var(--colors-hairline);
  border-radius: 10px;
  background: var(--colors-surface-paper);
  margin: 6px 0 10px 0;
}
.m35-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
  font-variant-numeric: tabular-nums;
}
.m35-table th {
  text-align: left;
  background: var(--colors-surface-pearl);
  color: var(--colors-ink-muted-80);
  font-weight: 600;
  padding: 7px 9px;
  border-bottom: 1px solid var(--colors-hairline);
  white-space: nowrap;
}
.m35-table td {
  padding: 7px 9px;
  border-bottom: 1px solid var(--colors-hairline);
  color: var(--colors-ink);
  vertical-align: top;
}
.m35-table tr:last-child td { border-bottom: none; }
.m35-note {
  padding: 8px 11px;
  border-left: 3px solid #3d4c53;
  background: #edf1f2;
  border-radius: 0 8px 8px 0;
  font-size: 12px;
  color: var(--colors-ink-muted-80);
  line-height: 1.55;
  margin-bottom: 12px;
}
.m35-cal-head {
  text-align: center;
  font-size: 11px;
  font-weight: 600;
  color: var(--colors-ink-muted-48);
  padding: 2px 0 4px 0;
}
.m35-cal-empty {
  text-align: center;
  font-size: 12px;
  color: var(--colors-ink-muted-48);
  padding: 6px 0;
  border-radius: 6px;
  background: var(--colors-surface-pearl);
  border: 1px solid var(--colors-hairline);
}
.m35-cal-outside {
  text-align: center;
  font-size: 11px;
  color: var(--colors-hairline-strong);
  padding: 6px 0;
}
.m35-source-row {
  padding: 8px 11px;
  border: 1px solid var(--colors-hairline);
  border-radius: 8px;
  background: var(--colors-surface-paper);
  margin-bottom: 6px;
  font-size: 12.5px;
}
.m35-source-row a { color: #3d4c53; text-decoration: none; }
.m35-source-row a:hover { text-decoration: underline; }
.m35-kpi-strip {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 8px;
  margin: 6px 0 12px 0;
}
@media (max-width: 720px) {
  .m35-kpi-strip { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
.m35-kpi {
  padding: 9px 11px;
  border-radius: 9px;
  border: 1px solid var(--colors-hairline);
  background: var(--colors-surface-paper);
}
.m35-kpi-label { font-size: 11px; color: var(--colors-ink-muted-48); }
.m35-kpi-val {
  font-size: 18px;
  font-weight: 700;
  color: var(--colors-ink);
  font-variant-numeric: tabular-nums;
}
</style>
"""


def clear_private_session(keep_auth=False):
    for key in list(st.session_state):
        if key.startswith("m35_") and not (keep_auth and key == "m35_authenticated"):
            del st.session_state[key]


def require_auth():
    password = budget_auth.get_budget_password(st.secrets, os.environ)
    if not password:
        clear_private_session()
        with auth_gate_card(code="M35", title="市场复盘日志"):
            st.info("市场复盘日志尚未配置访问密码，请沿用工具箱的统一访问密码配置。")
            st.stop()
    fingerprint = hashlib.sha256(password.encode("utf-8")).hexdigest()
    current = st.session_state.get("m35_authenticated")
    if isinstance(current, str) and hmac.compare_digest(current, fingerprint):
        return
    clear_private_session()
    with auth_gate_card(
        code="M35", title="市场复盘日志",
        note="使用工具箱统一访问密码。本模块从私有数据仓库读取已封存复盘与政策原文，历史原档只读不可篡改。",
    ):
        with st.form("m35_login", border=False):
            entered = st.text_input("访问密码", type="password")
            submitted = st.form_submit_button("进入市场复盘日志", type="primary")
        if submitted:
            now = time.monotonic()
            failures = [at for at in st.session_state.get("_m35_auth_failures", []) if now - at < 60]
            if len(failures) >= 5:
                st.error("本次会话尝试次数较多，请一分钟后再试。")
            elif budget_auth.is_budget_password_valid(entered, password):
                st.session_state["m35_authenticated"] = fingerprint
                st.session_state.pop("_m35_auth_failures", None)
                st.rerun()
            else:
                st.session_state["_m35_auth_failures"] = [*failures, now]
                st.error("密码不正确，请重新输入。")
    st.stop()


def _pill(text, tone="neutral"):
    safe_tone = tone if tone in {"bullish", "bearish", "cautious", "neutral", "true", "warn", "false"} else "neutral"
    return f'<span class="m35-pill m35-pill-{safe_tone}">{escape(str(text))}</span>'


def _status_tone(status):
    return {
        "已命中": "true",
        "部分命中": "warn",
        "已证伪": "false",
        "观察中": "neutral",
    }.get(status, "neutral")


def _select_date(target_date, *, switch_to_calendar=False):
    st.session_state["m35_pending_date"] = target_date
    if switch_to_calendar:
        st.session_state["m35_pending_view"] = "日历复盘"
    st.rerun()


def _select_policy_keyword(keyword):
    st.session_state["m35_pending_policy_kw"] = keyword
    st.rerun()


def _apply_pending_navigation():
    if "m35_pending_view" in st.session_state:
        st.session_state["m35_view"] = st.session_state.pop("m35_pending_view")
    if "m35_pending_date" in st.session_state:
        target = st.session_state.pop("m35_pending_date")
        st.session_state["m35_selected_date"] = target
        st.session_state["m35_quick_jump"] = target
        dt = date.fromisoformat(target)
        st.session_state["m35_month_select"] = (dt.year, dt.month)
    if "m35_pending_policy_kw" in st.session_state:
        st.session_state["m35_policy_kw_active"] = st.session_state.pop("m35_pending_policy_kw")


def _on_quick_jump_change():
    picked = st.session_state.get("m35_quick_jump")
    if picked:
        st.session_state["m35_selected_date"] = picked
        dt = date.fromisoformat(picked)
        st.session_state["m35_month_select"] = (dt.year, dt.month)


def _ensure_index():
    if "m35_index" not in st.session_state:
        with st.spinner("正在读取云端复盘索引…"):
            res = cloud.load_index(secrets=st.secrets)
        if not res.get("ok"):
            st.error(res.get("message", "无法读取复盘索引。"))
            if st.button("重试读取"):
                st.rerun()
            st.stop()
        st.session_state["m35_index"] = res["index"]
    return st.session_state["m35_index"]


def _ensure_policy_index():
    if "m35_policy_index" not in st.session_state:
        res = cloud.load_policy_index(secrets=st.secrets)
        if not res.get("ok"):
            st.session_state["m35_policy_index"] = review.empty_policy_index()
            st.session_state["m35_policy_error"] = res.get("message", "")
        else:
            st.session_state["m35_policy_index"] = res["policy_index"]
            st.session_state.pop("m35_policy_error", None)
    return st.session_state["m35_policy_index"]


def _ensure_entry(date_str, index_record):
    cache = st.session_state.setdefault("m35_entries_cache", {})
    if date_str not in cache:
        with st.spinner(f"正在读取并校验 {date_str} 封存档案…"):
            res = cloud.load_entry(date_str, index_record=index_record, secrets=st.secrets)
        cache[date_str] = res
    return cache[date_str]


def _ensure_all_archive():
    if "m35_full_archive" not in st.session_state:
        with st.spinner("正在加载全部封存档案与回验记录…"):
            res = cloud.load_all_archive(secrets=st.secrets)
        if not res.get("ok"):
            st.error(res.get("message", "无法加载全库复盘档案。"))
            return None
        st.session_state["m35_full_archive"] = res
    return st.session_state["m35_full_archive"]


def _linked_policies_for_entry(entry, policy_index):
    ref_ids = set(entry["payload"].get("policy_refs", []))
    entry_date = entry["date"]
    items = policy_index.get("items", [])
    matched = [
        it for it in items
        if it["id"] in ref_ids or entry_date in it.get("review_dates", []) or it["published_date"] == entry_date
    ]
    return review.sort_policy_items(matched, chronological=True)


def _render_policy_card_html(item, *, show_date=True):
    clock = item.get("published_time") or item["published_date"]
    stamp_main = f"{item['published_date']} {item['published_time']}".strip() if show_date else clock
    links_html = []
    for lk in item.get("links", []):
        cls = ' class="primary-link"' if lk.get("primary") else ""
        links_html.append(
            f'<a{cls} href="{escape(lk["url"], quote=True)}" target="_blank" rel="noopener noreferrer">'
            f'{escape(lk["label"])}</a>'
        )
    ev_html = ""
    if item.get("evidence"):
        ev = item["evidence"]
        ev_link = (
            f' · <a href="{escape(ev["link_url"], quote=True)}" target="_blank" rel="noopener noreferrer">'
            f'{escape(ev.get("link_label") or "出处")}</a>'
            if ev.get("link_url")
            else ""
        )
        ev_html = f'<div style="font-size:11.5px;color:#3d4c53;margin-top:5px;">{escape(ev["text"])}{ev_link}</div>'

    kws_html = "".join(f'<span class="m35-tag">#{escape(k)}</span>' for k in item.get("keywords", []))
    sha_short = item.get("quote_sha256", "")[:10]
    return (
        '<div class="m35-policy-card">'
        '<div class="m35-policy-stamp">'
        f'<span class="m35-policy-num">{escape(item["number"])} · {escape(item["theme"])}</span>'
        f'<span class="m35-policy-time">{escape(stamp_main)}</span>'
        f'<span class="m35-policy-note">{escape(item.get("time_note", ""))}</span>'
        f'<span class="m35-policy-note" style="margin-top:4px;font-family:monospace;">🔒 {escape(sha_short)}</span>'
        '</div>'
        '<div>'
        f'<p class="m35-policy-source">{escape(item["source_label"])}</p>'
        f'<div class="m35-policy-title">{escape(item["title"])}</div>'
        f'<p class="m35-policy-ctx">{escape(item.get("context", ""))}</p>'
        f'<div class="m35-policy-quote">{escape(item["quote"])}</div>'
        f'<div class="m35-tags">{kws_html}</div>'
        f'<div class="m35-policy-links">{"".join(links_html)}</div>'
        f'{ev_html}'
        '</div></div>'
    )


def _render_calendar_panel(index_doc, selected_date):
    entries = index_doc.get("entries", [])
    by_date = {item["date"]: item for item in entries}
    months = review.available_months(index_doc)
    today = date.today()
    if not months:
        months = [(today.year, today.month)]

    sel_dt = date.fromisoformat(selected_date) if selected_date in by_date else date(months[0][0], months[0][1], 1)
    default_ym = (sel_dt.year, sel_dt.month)
    if default_ym not in months:
        months = sorted({*months, default_ym}, reverse=True)

    month_choice = st.selectbox(
        "选择月份",
        months,
        index=months.index(default_ym),
        format_func=lambda ym: f"{ym[0]} 年 {ym[1]:02d} 月",
        key="m35_month_select",
    )
    year, month = month_choice

    if entries:
        options = [item["date"] for item in entries]
        cur_idx = options.index(selected_date) if selected_date in options else 0
        st.selectbox(
            "快速定位封存日期",
            options,
            index=cur_idx,
            format_func=lambda d: f"{d} · {by_date[d]['title'][:18]}",
            key="m35_quick_jump",
            on_change=_on_quick_jump_change,
        )

    head_cols = st.columns(7, gap="small")
    for col, label in zip(head_cols, ("一", "二", "三", "四", "五", "六", "日")):
        col.markdown(f'<div class="m35-cal-head">{label}</div>', unsafe_allow_html=True)

    for week in review.month_calendar_weeks(year, month):
        cols = st.columns(7, gap="small")
        for col, day_obj in zip(cols, week):
            iso = day_obj.isoformat()
            if day_obj.month != month:
                col.markdown(f'<div class="m35-cal-outside">{day_obj.day}</div>', unsafe_allow_html=True)
            elif iso in by_date:
                meta = by_date[iso]
                v_sum = meta.get("verification_summary", {})
                has_v = (v_sum.get("hit", 0) + v_sum.get("partial", 0) + v_sum.get("miss", 0)) > 0
                mark = "✓" if has_v else "●"
                is_sel = iso == selected_date
                if col.button(
                    f"{day_obj.day}{mark}",
                    key=f"m35_cal_{iso}",
                    type="primary" if is_sel else "secondary",
                    use_container_width=True,
                    help=f"{iso} · {meta['title']}",
                ):
                    _select_date(iso)
            else:
                col.markdown(f'<div class="m35-cal-empty">{day_obj.day}</div>', unsafe_allow_html=True)

    st.caption("图例：`●` 已封存复盘日 · `✓` 含事后回验 · 浅灰暂无记录。")

    month_prefix = f"{year}-{month:02d}-"
    month_items = [item for item in entries if item["date"].startswith(month_prefix)]
    if month_items:
        st.markdown(f"**本月封存（{len(month_items)} 篇）**")
        for item in month_items:
            stance = item.get("market_stance", {})
            active_tag = "👉 " if item["date"] == selected_date else ""
            if st.button(
                f"{active_tag}{item['date'][5:]} · {item['title'][:20]}",
                key=f"m35_month_list_{item['date']}",
                use_container_width=True,
            ):
                _select_date(item["date"])
            st.caption(f"{stance.get('label', '')} · {item.get('prediction_count', 0)} 指标 · {item.get('source_count', 0)} 信源")


def _render_seal_and_header(entry, integrity):
    p = entry["payload"]
    dt = date.fromisoformat(entry["date"])
    weekday = review.WEEKDAY_LABELS[dt.weekday()]
    sha_short = entry["content_sha256"][:16]
    prev_short = entry.get("prev_entry_sha256", "")[:12] or "创世首篇"

    if integrity["ok"]:
        seal_html = (
            '<div class="m35-seal-bar">'
            '<div><strong>🔒 原档已封存 · 不可篡改 · SHA-256 校验通过</strong></div>'
            f'<div class="m35-seal-meta">封存于 {escape(entry["sealed_at"])} ｜ SHA256:{escape(sha_short)}… ｜ 链前序:{escape(prev_short)}</div>'
            '</div>'
        )
    else:
        issues_txt = "；".join(integrity.get("issues", []))
        seal_html = (
            '<div class="m35-seal-bar is-invalid">'
            f'<div><strong>⚠ 完整性校验异常：{escape(issues_txt)}</strong></div>'
            f'<div class="m35-seal-meta">记录哈希:{escape(sha_short)}…</div>'
            '</div>'
        )
    st.markdown(seal_html, unsafe_allow_html=True)

    stance = p["market_stance"]
    tags_html = "".join(f'<span class="m35-tag">#{escape(t)}</span>' for t in p.get("tags", []))
    horizon_txt = f' <span class="m35-tag">窗口：{escape(stance["horizon"])}</span>' if stance.get("horizon") else ""
    wf_html = ""
    wf = p.get("workflow_review")
    if wf and wf.get("participants"):
        wf_chips = "".join(
            f'<span class="m35-tag" style="background:#edf1f2;color:#3d4c53;">'
            f'{escape(part["stage"])}：{escape(part["model"])}（{escape(part["status"])}）</span>'
            for part in wf["participants"]
        )
        wf_html = f'<div class="m35-tags" style="margin-top:6px;">{wf_chips}</div>'
    header_html = (
        '<div class="m35-header-card">'
        f'<div class="m35-header-top"><span class="m35-date-chip">{escape(entry["date"])} · {weekday}</span>'
        f'{_pill(stance["label"], stance.get("tone", "neutral"))}{horizon_txt}</div>'
        f'<div class="m35-title">{escape(p["title"])}</div>'
        f'<p class="m35-subtitle">{escape(p.get("subtitle", ""))}</p>'
        f'<div class="m35-tags">{tags_html}</div>'
        f'{wf_html}'
        '</div>'
    )
    st.markdown(header_html, unsafe_allow_html=True)


def _render_tactical_playbook(payload):
    """Prominent top-of-page next-day / short-term live watch metrics and A/B/C scenarios."""
    playbook = payload.get("tactical_playbook")
    if not playbook:
        return

    metrics_html = []
    for wm in playbook.get("watch_metrics", []):
        time_tag = f'<span class="m35-metric-time">{escape(wm["timing"])}</span>' if wm.get("timing") else ""
        metrics_html.append(
            '<div class="m35-metric-card">'
            f'<div class="m35-metric-top"><span class="m35-metric-name">{escape(wm["name"])}</span>{time_tag}</div>'
            f'<div class="m35-sig-bull">▲ {escape(wm["bull_signal"])}</div>'
            f'<div class="m35-sig-bear">▼ {escape(wm["bear_signal"])}</div>'
            '</div>'
        )

    scenarios_html = []
    for sc in playbook.get("scenarios", []):
        prob_pill = _pill(sc["probability"], sc.get("tone", "neutral")) if sc.get("probability") else _pill(sc["code"], sc.get("tone", "neutral"))
        scenarios_html.append(
            '<div class="m35-scen-card">'
            f'<div class="m35-scen-head"><span class="m35-scen-title">{escape(sc["code"])} · {escape(sc["name"])}</span>{prob_pill}</div>'
            f'<div><strong>触发：</strong>{escape(sc["trigger"])}</div>'
            f'<div style="color:#3d4c53;"><strong>定性：</strong>{escape(sc["verdict"])}</div>'
            f'<div style="color:var(--colors-ink);"><strong>应对：</strong>{escape(sc["action"])}</div>'
            '</div>'
        )

    summary_html = f'<p class="m35-playbook-summary">{escape(playbook["focus_summary"])}</p>' if playbook.get("focus_summary") else ""
    box_html = (
        '<div class="m35-playbook-box">'
        '<div class="m35-playbook-head">'
        '<span class="m35-playbook-title">🎯 次日 / 短期盯盘重点与应对预案</span>'
        f'{_pill(playbook["target_window"], "neutral")}'
        '</div>'
        f'{summary_html}'
        f'<div class="m35-metric-grid">{"".join(metrics_html)}</div>'
        f'<div class="m35-scen-grid">{"".join(scenarios_html)}</div>'
        '</div>'
    )
    st.markdown(box_html, unsafe_allow_html=True)


def _render_overview_tab(payload):
    cards = []
    for item in payload.get("key_takeaways", []):
        cards.append(
            '<div class="m35-mini-card">'
            f'<div class="m35-mini-card-head">{_pill(item["label"], item.get("tone", "neutral"))}'
            f'<h4>{escape(item["headline"])}</h4></div>'
            f'<p>{escape(item.get("detail", ""))}</p>'
            '</div>'
        )
    if cards:
        st.markdown(f'<div class="m35-grid-2">{"".join(cards)}</div>', unsafe_allow_html=True)

    outlook = payload.get("market_outlook", {})
    if outlook.get("summary"):
        st.markdown(f'<div class="m35-note"><strong>后市总判断：</strong>{escape(outlook["summary"])}</div>', unsafe_allow_html=True)

    horizons = outlook.get("horizons", [])
    if horizons:
        st.markdown("**分时间窗推演**")
        for h in horizons:
            drivers = "；".join(h.get("drivers", []))
            risks = "；".join(h.get("risks", []))
            st.markdown(
                '<div class="m35-row-card">'
                f'<div class="m35-row-head"><span class="m35-row-title">{escape(h["window"])}</span>'
                f'{_pill(h["label"], h.get("tone", "neutral"))}</div>'
                f'<p class="m35-row-body">{escape(h["thesis"])}</p>'
                f'<p class="m35-row-body" style="color:#1f6b47;"><strong>支撑：</strong>{escape(drivers)}</p>'
                f'<p class="m35-row-body" style="color:#a62639;"><strong>压制：</strong>{escape(risks)}</p>'
                '</div>',
                unsafe_allow_html=True,
            )

    sectors = outlook.get("sector_matrix", [])
    if sectors:
        st.markdown("**重点赛道与个股分化矩阵**")
        for s in sectors:
            meta_line = f'估值位置：{escape(s["valuation_context"])}' if s.get("valuation_context") else ""
            bound_line = f'<p class="m35-row-body" style="color:var(--colors-ink-muted-80);"><strong>操作边界：</strong>{escape(s["boundary"])}</p>' if s.get("boundary") else ""
            st.markdown(
                '<div class="m35-row-card">'
                f'<div class="m35-row-head"><span class="m35-row-title">{escape(s["sector"])} · {escape(s["representative"])}</span>'
                f'{_pill(s["stance"], s.get("tone", "neutral"))}</div>'
                f'<p class="m35-row-body" style="color:var(--colors-ink-muted-48);font-size:11.5px;">{meta_line}</p>'
                f'<p class="m35-row-body">{escape(s["logic"])}</p>'
                f'{bound_line}'
                '</div>',
                unsafe_allow_html=True,
            )

    flow = payload.get("discussion_flow", [])
    if flow:
        st.markdown("**当日对话脉络**")
        for step in flow:
            with st.expander(f"{step['stage']} · {step['topic']}", expanded=False):
                if step.get("user_focus"):
                    st.caption(f"讨论焦点：{step['user_focus']}")
                st.write(step["summary"])
                for detail in step.get("details", []):
                    st.markdown(f"- {detail}")


def _render_data_and_checks_tab(payload):
    checks = payload.get("fact_checks", [])
    if checks:
        st.markdown("**原发言逐链事实核实与逻辑校验**")
        for chk in checks:
            st.markdown(
                '<div class="m35-row-card">'
                f'<div class="m35-row-head"><span class="m35-row-title">{escape(chk["chain"])}</span>'
                f'{_pill(chk["verdict"], chk.get("verdict_tone", "warn"))}</div>'
                f'<p class="m35-row-body" style="color:var(--colors-ink-muted-48);"><strong>原论点：</strong>{escape(chk["claim"])}</p>'
                f'<p class="m35-row-body"><strong>核查结论：</strong>{escape(chk["finding"])}</p>'
                '</div>',
                unsafe_allow_html=True,
            )
            if chk.get("evidence"):
                with st.expander(f"展开依据 · {chk['chain']}", expanded=False):
                    st.write(chk["evidence"])

    tables = payload.get("data_tables", [])
    if tables:
        st.markdown("**一手核实数据台账**")
        for tbl in tables:
            st.markdown(f"**{tbl['title']}**")
            if tbl.get("subtitle"):
                st.caption(tbl["subtitle"])
            if isinstance(tbl.get("chart"), dict) and tbl["chart"].get("type") == "diverging_bar":
                st.markdown(review.render_diverging_bar_svg(tbl["chart"]), unsafe_allow_html=True)
            ths = "".join(f"<th>{escape(c)}</th>" for c in tbl["columns"])
            trs = "".join(
                "<tr>" + "".join(f"<td>{escape(cell)}</td>" for cell in row) + "</tr>"
                for row in tbl["rows"]
            )
            st.markdown(
                f'<div class="m35-table-wrap"><table class="m35-table"><thead><tr>{ths}</tr></thead>'
                f'<tbody>{trs}</tbody></table></div>',
                unsafe_allow_html=True,
            )
            if tbl.get("note"):
                st.markdown(f'<div class="m35-note">{escape(tbl["note"])}</div>', unsafe_allow_html=True)


def _render_entry_policies_tab(entry, policy_items, policy_index):
    if not policy_items:
        st.info("当日复盘未关联政策原文记录。可通过「政策原文库」检索全库历史政策，或本地执行 `publish-policies` 入库。")
        return

    pub_dates = sorted({it["published_date"] for it in policy_items})
    scope = policy_index.get("scope_notes", {}).get(pub_dates[0], "") if len(pub_dates) == 1 else ""
    date_label = pub_dates[0] if len(pub_dates) == 1 else f"{pub_dates[0]} 至 {pub_dates[-1]}"

    c1, c2, c3 = st.columns([5, 2.5, 2.5])
    with c1:
        st.caption(f"本篇复盘关联 {len(policy_items)} 条官方原文（发布日：{date_label}），以 `.md` + 索引双轨保存，随时可导出原版样式时间线 HTML。")
    with c2:
        st.download_button(
            "导出时间线 HTML",
            data=lambda: review.render_policy_timeline_html(
                policy_items,
                title="金融风险与稳市表态原文",
                scope_note=scope or "通稿条目按官网发布时间排列。央行报告按发布日期列在当日末尾。",
            ).encode("utf-8"),
            file_name=f"policy_timeline_{date_label}.html",
            mime="text/html; charset=utf-8",
            key=f"m35_dl_pol_html_{entry['date']}",
            on_click="ignore",
            use_container_width=True,
        )
    with c3:
        st.download_button(
            "导出原文 Markdown",
            data=lambda: review.render_policy_day_markdown(date_label, policy_items, scope_note=scope).encode("utf-8"),
            file_name=f"policy_quotes_{date_label}.md",
            mime="text/markdown; charset=utf-8",
            key=f"m35_dl_pol_md_{entry['date']}",
            on_click="ignore",
            use_container_width=True,
        )

    for item in policy_items:
        st.markdown(_render_policy_card_html(item, show_date=len(pub_dates) > 1), unsafe_allow_html=True)
    if scope:
        st.caption(scope)


def _render_predictions_tab(entry, verification_doc):
    preds = entry["payload"].get("predictions", [])
    latest = review.latest_checks_by_prediction(verification_doc)
    counts = review.summarize_verifications([p["id"] for p in preds], verification_doc)

    st.markdown(
        '<div class="m35-kpi-strip">'
        f'<div class="m35-kpi"><div class="m35-kpi-label">封存预测指标</div><div class="m35-kpi-val">{len(preds)}</div></div>'
        f'<div class="m35-kpi"><div class="m35-kpi-label">已命中 / 部分命中</div><div class="m35-kpi-val" style="color:#1f6b47;">{counts["hit"]} / {counts["partial"]}</div></div>'
        f'<div class="m35-kpi"><div class="m35-kpi-label">已证伪</div><div class="m35-kpi-val" style="color:#a62639;">{counts["miss"]}</div></div>'
        f'<div class="m35-kpi"><div class="m35-kpi-label">待验证 / 观察中</div><div class="m35-kpi-val" style="color:#3d4c53;">{counts["pending"]}</div></div>'
        '</div>',
        unsafe_allow_html=True,
    )
    st.caption("不可篡改机制：以下预测条文封存于原档中永久锁定；未来回验只追加到独立回验文件，绝不修改原始判断。")

    all_checks_by_pred = {}
    if verification_doc:
        for chk in verification_doc.get("checks", []):
            all_checks_by_pred.setdefault(chk["prediction_id"], []).append(chk)

    for pred in preds:
        chk = latest.get(pred["id"])
        status = chk["status"] if chk else "观察中"
        st.markdown(
            '<div class="m35-row-card">'
            f'<div class="m35-row-head"><span class="m35-row-title">[{escape(pred["id"])}] {escape(pred["category"])} · {escape(pred["horizon"])}</span>'
            f'{_pill(status, _status_tone(status))}</div>'
            f'<p class="m35-row-body"><strong>原始判断：</strong>{escape(pred["statement"])}</p>'
            f'<p class="m35-row-body" style="color:var(--colors-ink-muted-80);"><strong>观测指标：</strong>{escape(pred["metric"])}</p>'
            f'<p class="m35-row-body" style="color:#1f6b47;"><strong>命中标准：</strong>{escape(pred["pass_criteria"])}</p>'
            f'<p class="m35-row-body" style="color:#a62639;"><strong>证伪标准：</strong>{escape(pred["fail_criteria"])}</p>'
            '</div>',
            unsafe_allow_html=True,
        )
        history = all_checks_by_pred.get(pred["id"], [])
        if history:
            with st.expander(f"事后回验记录（{len(history)} 条）· {pred['id']}", expanded=True):
                for item in history:
                    st.markdown(f"- **{item['checked_on']} · {item['status']}**：{item['actual_data']}")
                    if item.get("lesson"):
                        st.caption(f"复盘反思：{item['lesson']}")
                    if item.get("sources"):
                        st.caption("回验来源：" + " ｜ ".join(item["sources"]))


def _render_special_tab(payload):
    sections = payload.get("special_sections", [])
    if not sections:
        st.info("当日复盘未附带额外专题模块。")
        return
    for sec in sections:
        score_pill = _pill(sec["score"], "neutral") if sec.get("score") else ""
        badge_pill = _pill(sec["badge"], "warn") if sec.get("badge") else ""
        st.markdown(
            '<div class="m35-row-card">'
            f'<div class="m35-row-head"><span class="m35-row-title">{escape(sec["title"])}</span>'
            f'<div>{badge_pill} {score_pill}</div></div>'
            f'<p class="m35-row-body">{escape(sec["summary"])}</p>'
            '</div>',
            unsafe_allow_html=True,
        )
        if sec.get("strengths"):
            st.markdown("**亮点与可取之处**")
            for item in sec["strengths"]:
                st.markdown(f"- {item}")
        if sec.get("gaps"):
            st.markdown(f"**核心短板与盲区（{len(sec['gaps'])} 项）**")
            for gap in sec["gaps"]:
                ref_txt = f" · {gap['ref']}" if gap.get("ref") else ""
                with st.expander(f"{gap['title']}{ref_txt}", expanded=False):
                    st.write(gap["detail"])


def _render_sources_tab(entry, verification_doc, policy_items):
    wf = entry["payload"].get("workflow_review")
    if wf:
        st.markdown(f"**多模型协作留痕**：{wf['protocol']}")
        for part in wf.get("participants", []):
            desc = f" — {part['summary']}" if part.get("summary") else ""
            st.markdown(f"- **{part['stage']}**（`{part['model']}` · {part['status']}）{desc}")

    sources = entry["payload"].get("sources", [])
    st.caption(f"共核验 {len(sources)} 条信源 · 全部信息均保留发布机构、核验日期与核验状态。")
    categories = []
    for src in sources:
        if src["category"] not in categories:
            categories.append(src["category"])

    for cat in categories:
        cat_items = [s for s in sources if s["category"] == cat]
        st.markdown(f"**{cat}（{len(cat_items)}）**")
        for src in cat_items:
            link_html = (
                f' · <a href="{escape(src["url"], quote=True)}" target="_blank" rel="noopener noreferrer">打开原始链接 ↗</a>'
                if src.get("url")
                else ""
            )
            st.markdown(
                '<div class="m35-source-row">'
                f'<div><strong>[{escape(src["id"])}] {escape(src["title"])}</strong> '
                f'{_pill(src["status"], "true")} '
                f'<span style="color:var(--colors-ink-muted-48);font-size:11.5px;">{escape(src["publisher"])} · 核验于 {escape(src["verified_on"])}{link_html}</span></div>'
                f'<div style="color:var(--colors-ink-muted-80);margin-top:3px;">{escape(src["key_fact"])}</div>'
                '</div>',
                unsafe_allow_html=True,
            )

    st.download_button(
        f"下载 {entry['date']} 封存复盘（Markdown）",
        data=lambda: review.export_entry_markdown(entry, verification_doc, policy_items=policy_items).encode("utf-8"),
        file_name=f"market_review_{entry['date']}.md",
        mime="text/markdown; charset=utf-8",
        key=f"m35_dl_{entry['date']}",
        on_click="ignore",
    )


def _render_policy_library_view(policy_index, index_doc):
    items = policy_index.get("items", [])
    if st.session_state.get("m35_policy_error"):
        st.warning(st.session_state["m35_policy_error"])
    if not items:
        st.info("政策原文库尚无记录。可通过本地 `python scripts/publish_market_review.py publish-policies` 入库官方原文。")
        return

    institutions = sorted({it["institution"] for it in items})
    themes = sorted({it["theme"] for it in items})
    dates = sorted({it["published_date"] for it in items})

    # 5D filter bar
    f1, f2, f3, f4, f5 = st.columns([3.4, 1.8, 1.8, 1.5, 1.5])
    with f1:
        query = st.text_input(
            "全文/提法关键词检索",
            placeholder="例如：输入性风险、爆雷、平准基金、跨境",
            key="m35_pol_query",
        )
    with f2:
        inst = st.selectbox("发布机构", ["全部机构", *institutions], key="m35_pol_inst")
    with f3:
        theme = st.selectbox("政策主题", ["全部主题", *themes], key="m35_pol_theme")
    with f4:
        start_val = st.date_input("起始日期（可选）", value=None, key="m35_pol_start")
    with f5:
        end_val = st.date_input("结束日期（可选）", value=None, key="m35_pol_end")

    # Hot-phrase / keyword quick index for historical wording comparison
    kw_counts = review.policy_keyword_counts(policy_index)
    active_kw = st.session_state.get("m35_policy_kw_active", "")
    if kw_counts:
        st.caption("高频官方提法快速溯源（点击查看历史上所有出现该提法的原文对照）：")
        top_kws = kw_counts[:10]
        chip_cols = st.columns(min(len(top_kws) + (1 if active_kw else 0), 6))
        idx_c = 0
        if active_kw:
            if chip_cols[0].button("✕ 清除提法筛选", key="m35_pol_kw_clear", use_container_width=True):
                _select_policy_keyword("")
            idx_c = 1
        for kw, cnt in top_kws:
            col = chip_cols[idx_c % len(chip_cols)]
            if col.button(
                f"{kw} ({cnt})",
                key=f"m35_pol_kw_{kw}",
                type="primary" if kw == active_kw else "secondary",
                use_container_width=True,
            ):
                _select_policy_keyword("" if kw == active_kw else kw)
            idx_c += 1

    matched = review.search_policies(
        policy_index,
        query=query,
        institution="" if inst == "全部机构" else inst,
        theme="" if theme == "全部主题" else theme,
        keyword=active_kw,
        start_date=start_val.isoformat() if start_val else "",
        end_date=end_val.isoformat() if end_val else "",
    )

    head_c, dl_html_c, dl_md_c = st.columns([5.2, 2.4, 2.4])
    with head_c:
        st.caption(
            f"共收录 {len(items)} 条官方原文（覆盖 {dates[0]} 至 {dates[-1]}）｜"
            f"当前匹配 **{len(matched)}** 条" + (f" · 提法：`{active_kw}`" if active_kw else "")
        )
    if matched:
        export_title = f"官方政策与表态原文检索（{active_kw or query or '全库'}）"
        with dl_html_c:
            st.download_button(
                "导出筛选时间线 HTML",
                data=lambda: review.render_policy_timeline_html(matched, title=export_title).encode("utf-8"),
                file_name="policy_timeline_export.html",
                mime="text/html; charset=utf-8",
                key="m35_pol_lib_dl_html",
                on_click="ignore",
                use_container_width=True,
            )
        with dl_md_c:
            st.download_button(
                "导出筛选原文 Markdown",
                data=lambda: review.render_policy_day_markdown("检索汇总", matched).encode("utf-8"),
                file_name="policy_quotes_export.md",
                mime="text/markdown; charset=utf-8",
                key="m35_pol_lib_dl_md",
                on_click="ignore",
                use_container_width=True,
            )

    if not matched:
        st.info("当前条件下没有匹配的政策原文，可清空日期范围或换个提法关键词重试。")
        return

    valid_review_dates = {item["date"] for item in index_doc.get("entries", [])}
    for item in matched:
        left, right = st.columns([8.5, 1.5])
        with left:
            st.markdown(_render_policy_card_html(item, show_date=True), unsafe_allow_html=True)
        with right:
            linked = [d for d in item.get("review_dates", []) if d in valid_review_dates]
            for rd in linked:
                if st.button(f"复盘 {rd[5:]}", key=f"m35_pol_jump_{item['id']}_{rd}", use_container_width=True):
                    _select_date(rd, switch_to_calendar=True)


def _render_prediction_scorecard(index_doc):
    archive = _ensure_all_archive()
    if not archive:
        return
    rows = review.aggregate_predictions(archive["index"], archive["entries"], archive["verifications"])
    hit = sum(1 for r in rows if r["status"] == "已命中")
    partial = sum(1 for r in rows if r["status"] == "部分命中")
    miss = sum(1 for r in rows if r["status"] == "已证伪")
    pending = sum(1 for r in rows if r["status"] == "观察中")

    st.markdown(
        '<div class="m35-kpi-strip">'
        f'<div class="m35-kpi"><div class="m35-kpi-label">累计可证伪预测</div><div class="m35-kpi-val">{len(rows)}</div></div>'
        f'<div class="m35-kpi"><div class="m35-kpi-label">已命中 / 部分命中</div><div class="m35-kpi-val" style="color:#1f6b47;">{hit} / {partial}</div></div>'
        f'<div class="m35-kpi"><div class="m35-kpi-label">已证伪</div><div class="m35-kpi-val" style="color:#a62639;">{miss}</div></div>'
        f'<div class="m35-kpi"><div class="m35-kpi-label">观察中</div><div class="m35-kpi-val" style="color:#3d4c53;">{pending}</div></div>'
        '</div>',
        unsafe_allow_html=True,
    )

    status_filter = st.selectbox("按回验状态筛选", ["全部", *review.VERIFICATION_STATUSES], key="m35_pred_filter")
    filtered = [r for r in rows if status_filter == "全部" or r["status"] == status_filter]
    if not filtered:
        st.info("当前筛选条件下暂无预测记录。")
        return
    for item in filtered:
        pred = item["prediction"]
        left, right = st.columns([8, 2])
        with left:
            st.markdown(
                '<div class="m35-row-card">'
                f'<div class="m35-row-head"><span class="m35-row-title">{escape(item["date"])} · {escape(pred["category"])}（{escape(pred["horizon"])}）</span>'
                f'{_pill(item["status"], _status_tone(item["status"]))}</div>'
                f'<p class="m35-row-body">{escape(pred["statement"])}</p>'
                f'<p class="m35-row-body" style="color:var(--colors-ink-muted-48);font-size:11.5px;">命中：{escape(pred["pass_criteria"])} ｜ 证伪：{escape(pred["fail_criteria"])}</p>'
                '</div>',
                unsafe_allow_html=True,
            )
        with right:
            if st.button("查看原档", key=f"m35_jump_pred_{item['date']}_{pred['id']}", use_container_width=True):
                _select_date(item["date"], switch_to_calendar=True)


def _render_search_view(index_doc):
    all_tags = sorted({tag for item in index_doc.get("entries", []) for tag in item.get("tags", [])})
    c1, c2, c3 = st.columns([5, 3, 2])
    with c1:
        query = st.text_input("关键词检索（支持跨日期搜标的、政策、数据或信源）", key="m35_search_q")
    with c2:
        tag = st.selectbox("按标签筛选", ["全部标签", *all_tags], key="m35_search_tag")
    with c3:
        deep = st.checkbox("穿透正文深搜", value=False, key="m35_search_deep")

    active_tag = "" if tag == "全部标签" else tag
    if deep and query.strip():
        archive = _ensure_all_archive()
        matches = review.search_full_entries(archive["entries"], archive["index"], query=query, tag=active_tag) if archive else []
    else:
        matches = review.search_index(index_doc, query=query, tag=active_tag)

    st.caption(f"匹配到 {len(matches)} 篇封存复盘。")
    if not matches:
        st.info("未找到匹配的复盘记录；可尝试勾选“穿透正文深搜”或更换关键词。")
        return
    for item in matches:
        left, right = st.columns([8, 2])
        with left:
            stance = item.get("market_stance", {})
            st.markdown(
                '<div class="m35-row-card">'
                f'<div class="m35-row-head"><span class="m35-row-title">{escape(item["date"])} · {escape(item["title"])}</span>'
                f'{_pill(stance.get("label", ""), stance.get("tone", "neutral"))}</div>'
                f'<p class="m35-row-body">{escape(item.get("subtitle", ""))}</p>'
                '</div>',
                unsafe_allow_html=True,
            )
        with right:
            if st.button("打开该日", key=f"m35_jump_search_{item['date']}", use_container_width=True):
                _select_date(item["date"], switch_to_calendar=True)


def main():
    st.set_page_config(page_title="M35 · 市场复盘日志", page_icon="📅", layout="wide")
    render_home_link()
    require_auth()
    st.markdown(PAGE_CSS, unsafe_allow_html=True)
    st.title("M35 · 市场复盘日志")
    _apply_pending_navigation()

    index_doc = _ensure_index()
    policy_index = _ensure_policy_index()
    entries = index_doc.get("entries", [])
    total_preds = sum(item.get("prediction_count", 0) for item in entries)
    total_policies = len(policy_index.get("items", []))
    total_sources = sum(item.get("source_count", 0) for item in entries)

    head, refresh_col, logout_col = st.columns([7, 1.5, 1.5])
    with head:
        st.caption(
            f"已封存 {len(entries)} 天复盘 · {total_policies} 条官方政策原文 · {total_preds} 条可证伪指标 · "
            f"{total_sources} 条核验信源 · 历史原档 SHA-256 锁定只读，事后回验独立追加。"
        )
    with refresh_col:
        if st.button("刷新云端", key="m35_refresh", use_container_width=True):
            clear_private_session(keep_auth=True)
            st.rerun()
    with logout_col:
        if st.button("退出访问", key="m35_logout", use_container_width=True):
            clear_private_session(keep_auth=False)
            st.rerun()

    view = st.radio(
        "视图模式",
        ["日历复盘", "政策原文库", "预测回验台账", "全库检索"],
        horizontal=True,
        label_visibility="collapsed",
        key="m35_view",
    )

    with st.expander(
        "⚙️ 默认多模型复盘流程：Codex GPT 6.2-Sol Max 采数复核 → Neon Extra 深度分析 → Claude Cross-Check",
        expanded=False,
    ):
        cols = st.columns(len(review.DEFAULT_REVIEW_WORKFLOW))
        for col, step in zip(cols, review.DEFAULT_REVIEW_WORKFLOW):
            step_badge = f"STEP {step['step']}"
            col.markdown(
                '<div class="m35-mini-card">'
                f'<div class="m35-mini-card-head">{_pill(step_badge, "neutral")}'
                f'<h4>{escape(step["stage"])}</h4></div>'
                f'<p style="font-weight:600;color:#3d4c53;margin-bottom:3px;">{escape(step["model"])}</p>'
                f'<p>{escape(step["duty"])}</p>'
                '</div>',
                unsafe_allow_html=True,
            )

    if view == "政策原文库":
        _render_policy_library_view(policy_index, index_doc)
        return

    if not entries:
        st.info("私有数据仓库中尚未封存任何市场复盘记录。可在本地通过 `scripts/publish_market_review.py publish` 上传首篇复盘。")
        return

    if view == "预测回验台账":
        _render_prediction_scorecard(index_doc)
        return

    if view == "全库检索":
        _render_search_view(index_doc)
        return

    by_date = {item["date"]: item for item in entries}
    selected = st.session_state.get("m35_selected_date")
    if selected not in by_date:
        selected = entries[0]["date"]
        st.session_state["m35_selected_date"] = selected

    cal_col, detail_col = st.columns([3.0, 7.0], gap="large")
    with cal_col:
        _render_calendar_panel(index_doc, selected)

    with detail_col:
        loaded = _ensure_entry(selected, by_date[selected])
        if not loaded.get("ok"):
            st.error(loaded.get("message", "无法读取当日复盘记录。"))
            return
        entry = loaded["entry"]
        integrity = loaded["integrity"]
        verification_doc = loaded.get("verification")
        linked_policies = _linked_policies_for_entry(entry, policy_index)

        _render_seal_and_header(entry, integrity)
        _render_tactical_playbook(entry["payload"])

        t_overview, t_data, t_policy, t_pred, t_special, t_sources = st.tabs([
            "核心结论与后市推断",
            "逻辑校验与数据核实",
            f"政策原文 ({len(linked_policies)})",
            f"预测与回验 ({len(entry['payload'].get('predictions', []))})",
            f"专题深析 ({len(entry['payload'].get('special_sections', []))})",
            f"信息来源 ({len(entry['payload'].get('sources', []))})",
        ], key="m35_detail_tab", on_change="rerun")
        if t_overview.open:
            with t_overview:
                _render_overview_tab(entry["payload"])
        if t_data.open:
            with t_data:
                _render_data_and_checks_tab(entry["payload"])
        if t_policy.open:
            with t_policy:
                _render_entry_policies_tab(entry, linked_policies, policy_index)
        if t_pred.open:
            with t_pred:
                _render_predictions_tab(entry, verification_doc)
        if t_special.open:
            with t_special:
                _render_special_tab(entry["payload"])
        if t_sources.open:
            with t_sources:
                _render_sources_tab(entry, verification_doc, linked_policies)


main()
