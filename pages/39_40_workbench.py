"""M40 工作台：一张表看清材料名、收件时间、通知出处和收缴情况，另附催办文字和 M14 待办。目前只读。"""

from datetime import date, datetime, timedelta
from hashlib import sha256
from html import escape
import hmac
import importlib
import os
from time import monotonic

import streamlit as st

from utils import budget_auth, todo_chat, ui_theme
from utils import collection_ledger as ledger
from utils import collection_ledger_sync as cloud
from utils.auth_gate import auth_gate_card

# Cloud can rerun an updated page while its worker still holds the previous modules.
if getattr(ui_theme, "UI_THEME_VERSION", 0) < 9:
    ui_theme = importlib.reload(ui_theme)
render_home_link = ui_theme.render_home_link
if getattr(ledger, "LEDGER_VERSION", 0) < 4:
    ledger = importlib.reload(ledger)
if getattr(cloud, "SYNC_MODULE_VERSION", 0) < 1:
    cloud = importlib.reload(cloud)

TABS = ("收件", "催办", "待办")
COLUMNS = ("材料名", "收件时间", "通知出处", "收缴情况")
NAMES_SHOWN = 8
CACHE_SECONDS = 60
CSS = """
<style>
.wb-card {border: 1px solid var(--colors-hairline); border-radius: var(--rounded-lg, .6rem);
    background: var(--colors-surface-paper); padding: .65rem .9rem; margin-bottom: .55rem;}
.wb-head {display: flex; flex-wrap: wrap; gap: .2rem .55rem; align-items: baseline;}
.wb-title {font-weight: 650; overflow-wrap: anywhere;}
.wb-count {margin-left: auto; font-variant-numeric: lining-nums tabular-nums; font-size: .85rem; white-space: nowrap;}
.wb-badge {display: inline-block; font-size: .7rem; white-space: nowrap; padding: 0 .4rem; border-radius: .35rem;
    background: var(--colors-surface-pearl); color: var(--colors-ink-muted-80);}
.wb-badge.late {background: var(--colors-danger-soft); color: var(--colors-danger);}
.wb-badge.soon {background: var(--colors-warning-soft); color: var(--colors-warning);}
.wb-badge.ok {background: var(--colors-success-soft); color: var(--colors-success);}
.wb-bar {height: 5px; border-radius: 3px; background: var(--colors-hairline); margin: .45rem 0 .35rem; overflow: hidden;}
.wb-bar span {display: block; height: 100%; background: var(--colors-success);}
.wb-line {font-size: .85rem; line-height: 1.55; overflow-wrap: anywhere;}
.wb-line b {font-weight: 600; margin-right: .4rem;}
.wb-table {width: 100%; border-collapse: collapse; font-size: .88rem; line-height: 1.5; table-layout: fixed;}
.wb-table th {text-align: left; font-size: .78rem; font-weight: 600; color: var(--colors-ink-muted-80);
    padding: .35rem .6rem; border-bottom: 1px solid var(--colors-ink-muted-48);}
.wb-table th:nth-child(1) {width: 25%;} .wb-table th:nth-child(2) {width: 18%;} .wb-table th:nth-child(3) {width: 21%;}
.wb-table td {padding: .38rem .6rem; vertical-align: top; border-bottom: 1px solid var(--colors-hairline); overflow-wrap: anywhere;}
.wb-table .wb-group td {background: var(--colors-surface-pearl); color: var(--colors-ink-muted-80); font-size: .78rem; padding: .3rem .6rem;}
.wb-got {display: flex; align-items: center; gap: .5rem;}
.wb-got .wb-bar {flex: 1; max-width: 10rem; margin: 0;}
.wb-num {font-weight: 650; font-variant-numeric: lining-nums tabular-nums;}
.wb-table summary {cursor: pointer; color: var(--colors-ink-muted-48); font-size: .78rem;}
.wb-people {max-height: 20rem; overflow-y: auto; margin-top: .3rem; font-size: .8rem;}
@media (max-width: 700px) {
    .wb-table thead {display: none;}
    .wb-table, .wb-table tbody, .wb-table tr, .wb-table td {display: block; width: auto;}
    .wb-table tr {border-bottom: 1px solid var(--colors-ink-muted-48); padding: .4rem 0;}
    .wb-table td {border: 0; padding: .1rem .3rem .1rem 4.6rem; position: relative;}
    .wb-table .wb-group td {padding-left: .3rem;}
    .wb-table td[data-label]::before {content: attr(data-label); position: absolute; left: .3rem; color: var(--colors-ink-muted-48); font-size: .75rem;}
}
.wb-muted {color: var(--colors-ink-muted-48); font-size: .78rem;}
.wb-warn {color: var(--colors-danger); font-size: .8rem;}
</style>
"""


def current_time():
    return datetime.now(ledger.BEIJING)


def page_password(secrets=None, environ=None):
    environ = os.environ if environ is None else environ
    own = (budget_auth._read_mapping_value(secrets, "workbench_password")
           or budget_auth._read_mapping_value(environ, "WORKBENCH_PASSWORD"))
    return (own, True) if own else (budget_auth.get_budget_password(secrets, environ), False)


def clear_session():
    for key in list(st.session_state):
        if key.startswith("m40_"):
            del st.session_state[key]


def require_password():
    password, own = page_password(st.secrets)
    proof = sha256(f"M40:{password}".encode("utf-8")).hexdigest() if password else ""
    known = st.session_state.get("m40_auth", "")
    if proof and hmac.compare_digest(known, proof):
        return own
    clear_session()
    with auth_gate_card(code="M40", title="工作台", note="收件进度、催办和待办。"):
        if not proof:
            st.error("请先配置工作台密码。")
            st.stop()
        with st.form("m40_login", clear_on_submit=True, border=False):
            supplied = st.text_input("访问密码", type="password")
            if st.form_submit_button("进入工作台", type="primary"):
                if budget_auth.is_budget_password_valid(supplied, password):
                    st.session_state["m40_auth"] = proof
                    st.rerun()
                st.error("密码不正确，请重新输入。")
    st.stop()


def load(force=False):
    state = st.session_state
    if not force and "m40_loaded" in state and monotonic() - state["m40_loaded"] < CACHE_SECONDS:
        return
    result = cloud.load_document(secrets=st.secrets)
    state["m40_ledger_error"] = "" if result["ok"] else result["message"]
    if result["ok"]:
        state["m40_ledger"] = result["document"] or ledger.empty_document()
    try:
        state["m40_todos"] = todo_chat.TodoChatService(secrets=st.secrets).list(limit=100)["items"]
        state["m40_todo_error"] = ""
    except Exception:
        state["m40_todo_error"] = "待办暂时没读到，请稍后刷新。"
    state["m40_loaded"] = monotonic()


def day_badge(day, today):
    tone = "late" if day < today else "soon" if day <= today + timedelta(days=1) else ""
    return f'<span class="wb-badge {tone}">{day.month}月{day.day}日 · {ledger.days_text(day, today)}</span>'


def muted(text):
    return f' <span class="wb-muted">{escape(text)}</span>' if text else ""


def time_html(item, today):
    """倒计时只跟在还没收齐的最早一个日期后面。"""
    current = None if item["state"] != "open" or ledger.tracking_only(item) else ledger.next_deadline(item)
    lines = []
    for day, when, who in ledger.schedule(item):
        tone = "late" if day < today else "soon" if day <= today + timedelta(days=1) else ""
        badge = f' <span class="wb-badge {tone}">{ledger.days_text(day, today)}</span>' if day == current else ""
        lines.append(f"<div>{escape(when)}{muted(who)}{badge}</div>")
    return "".join(lines)


def names_line(label, targets):
    if not targets:
        return ""
    names = ledger.people_names(targets)
    more = f" 等 {len(names)} 人" if len(names) > NAMES_SHOWN else ""
    return f'<div><b>{label} {len(targets)}</b>　{escape("、".join(names[:NAMES_SHOWN]))}{more}</div>'


def person_line(target):
    facts = (target["unit"], target["part"], target["status"], target["at"][5:16].replace("T", " "), target["source"], target["note"])
    return f'<div><b>{escape(target["name"])}</b>　{escape(" · ".join(filter(None, facts)))}</div>'


def breakdown_html(item):
    """多份材料按份数拆开，同一材料分批收时按交件日拆开。"""
    rows = item["targets"]
    parts = {row["part"] for row in rows}
    groups = {}
    if len(parts) > 1:
        for row in rows:
            groups.setdefault(row["part"] or "其他", []).append(row)
    elif len(ledger.schedule(item)) > 1:
        for row in sorted(rows, key=lambda r: ledger.deadline_of(item, r)):
            day = ledger.deadline_of(item, row)
            groups.setdefault(ledger.day_text(day), []).append(row)
    counts = []
    for label, targets in groups.items():
        done, due = ledger.progress({"targets": targets})
        spare = len(targets) - due
        counts.append(f"{label} {done}/{due}" + (f"（免交 {spare}）" if spare else ""))
    confirmed = [row for row in rows if row["status"] == ledger.DONE and row["source"] == ledger.CONFIRMED]
    if confirmed:
        counts.append(f"含用户确认 {len(confirmed)}")
    return f'<div class="wb-muted">{escape(" · ".join(counts))}</div>' if counts else ""


def progress_html(item, moment):
    """收缴情况：先看收了几份、差谁、谁待核，逐人记录收在明细里。"""
    done, total = ledger.progress(item)
    exempt = len(ledger.by_status(item, ledger.EXEMPT))
    share = round(done * 100 / total) if total else 100
    text = (f'<div class="wb-got"><span class="wb-num">已交 {done} / {total}</span>{muted(f"免交 {exempt}" if exempt else "")}'
            f'<div class="wb-bar"><span style="width:{share}%"></span></div></div>')
    text += breakdown_html(item)
    text += names_line("暂未查到", ledger.by_status(item, ledger.MISSING)) + names_line("待核", ledger.by_status(item, ledger.CHECK))
    checked = "还没有查收过"
    if item["checked_at"]:
        checked = f'查收到 {datetime.fromisoformat(item["checked_at"]).astimezone(ledger.BEIJING):%m-%d %H:%M}'
    if item["state"] == "open" and not item["checked_at"]:
        text += '<div class="wb-warn">还没有查收过，名单不能当作没交。</div>'
    elif item["state"] == "open" and ledger.is_stale(item, moment):
        text += '<div class="wb-warn">已超过一天没有更新，名单可能不准。</div>'
    note = f'<div class="wb-warn">查收说明：{escape(item["check_note"])}</div>' if item["check_note"] else ""
    people = "".join(person_line(target) for target in ledger.by_status(item, ledger.CHECK, ledger.MISSING)
                     + ledger.by_status(item, ledger.DONE, ledger.EXEMPT))
    return (f'{text}<details><summary>明细 · {checked}{" · 有查收说明" if note else ""}</summary>'
            f'<div class="wb-people">{note}{people}</div></details>')


def row_html(item, today, moment):
    period = f'<div class="wb-muted">{escape(item["period"])}</div>' if item["period"] else ""
    notice = item.get("notice", "")
    cells = (f'<div class="wb-title">{escape(item["title"])}</div>{period}', time_html(item, today),
             escape(notice) if notice else '<span class="wb-warn">还没写出处</span>', progress_html(item, moment))
    return "<tr>" + "".join(f'<td data-label="{label}">{cell}</td>' for label, cell in zip(COLUMNS, cells)) + "</tr>"


def table_html(groups, today, moment):
    body = ""
    for label, items in groups:
        if items and label:
            body += f'<tr class="wb-group"><td colspan="{len(COLUMNS)}">{escape(label)}</td></tr>'
        body += "".join(row_html(item, today, moment) for item in items)
    head = "".join(f"<th>{label}</th>" for label in COLUMNS)
    return f'<table class="wb-table"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'


def todo_html(todo, today):
    due = date.fromisoformat(todo["due_date"]) if todo["due_date"] else None
    when = day_badge(due, today) if due else '<span class="wb-badge">无截止日</span>'
    clock = f'<span class="wb-muted">{escape(todo["due_time"])}</span>' if todo["due_time"] else ""
    return (f'<div class="wb-card"><div class="wb-head"><span class="wb-line">{escape(todo["content"])}</span>'
            f'<span class="wb-count">{when} {clock}</span></div></div>')


def summary_text(document, todos, today, moment=None):
    active = ledger.open_items(document, moment)
    items = [item for item in active if not ledger.tracking_only(item)]
    late = sum(ledger.next_deadline(item) < today for item in items)
    soon = len(ledger.due_items(document, today + timedelta(days=1), moment)) - late
    unsure = sum(len(ledger.by_status(item, ledger.CHECK)) for item in active)
    due = sum(bool(todo["due_date"]) and date.fromisoformat(todo["due_date"]) <= today + timedelta(days=1) for todo in todos)
    rechecks = ledger.weekly_rechecks(document, moment)
    extra = f" · 周材料复核 {len(rechecks)} 项" if rechecks else ""
    return (f"在收 {len(active)} 项{extra} · 已过期 {late} 项 · 今明截止 {soon} 项 · "
            f"待你核对 {unsure} 条 · 催办 {len(ledger.urge_list(document, moment))} 人 · 明天前到期的待办 {due} 条")


def render_items(document, todos, today, moment):
    st.caption(summary_text(document, todos, today, moment))
    items = ledger.open_items(document, moment)
    rechecks = ledger.weekly_rechecks(document, moment)
    if items or rechecks:
        st.html(table_html((("", [item for item in items if not ledger.tracking_only(item)]),
                            ("最近一期周材料已收齐，复核补交和修订", rechecks),
                            ("仅跟踪，不催办。日期只作核对参考", [item for item in items if ledger.tracking_only(item)])),
                           today, moment))
    else:
        st.info("没有正在收的材料。")
    finished = sorted((item for item in document["items"] if item["state"] != "open" and item not in rechecks),
                      key=lambda item: item["deadline"], reverse=True)
    if finished:
        with st.expander(f"已收齐或已结束 {len(finished)}"):
            st.html(table_html((("", finished),), today, moment))


def render_urge(document, today, moment):
    people = ledger.urge_list(document, moment)
    if not people:
        st.success("没有要催的人。")
        return
    if any(ledger.is_stale(item, moment) or item["check_note"] for item in ledger.open_items(document, moment)
           if not ledger.tracking_only(item)):
        st.warning("有收件项没有查全或超过一天没更新，催之前请先核对。")
    st.caption(f"{len(people)} 人，同一个人缺的几样合在一起。点右上角可复制文字，目前不会自动发送。")
    for person in people:
        first = person["missing"][0]["deadline"]
        with st.expander(f"{person['name']} · {person['unit']} · 缺 {len(person['missing'])} 项 · {ledger.days_text(first, today)}"):
            st.code(ledger.urge_text(person, today), language=None, wrap_lines=True)


def render_todos(todos, today):
    left, right = st.columns([4, 1], vertical_alignment="center")
    left.caption(f"来自 M14，共 {len(todos)} 条未完成。修改和完成请到待办清单。")
    if right.button("打开待办清单", width="stretch"):
        st.switch_page("pages/14_todos.py")
    st.html("".join(todo_html(todo, today) for todo in todos) or '<div class="wb-muted">没有未完成的待办。</div>')


def main():
    st.set_page_config(page_title="工作台", page_icon="🗂️", layout="wide")
    render_home_link()
    own_password = require_password()
    st.html(CSS)
    title, refresh = st.columns([5, 1], vertical_alignment="center")
    title.markdown("## 工作台")
    load(force=refresh.button("刷新", width="stretch"))
    state = st.session_state
    for error in (state.get("m40_ledger_error"), state.get("m40_todo_error")):
        if error:
            st.warning(error)
    if not own_password:
        st.caption("目前沿用工具箱统一密码。启用代发催办前，需要给这一页单独设密码。")
    moment = current_time()
    today = moment.date()
    document, todos = state.get("m40_ledger"), state.get("m40_todos") or []
    tabs = st.tabs(TABS)
    if document is not None:
        with tabs[0]:
            render_items(document, todos, today, moment)
        with tabs[1]:
            render_urge(document, today, moment)
    with tabs[2]:
        render_todos(todos, today)


main()
