"""M40 工作台：一张表看清材料名、收件时间、通知出处和收缴情况，另附催办文字和 M14 待办。可以把材料标为收完，不发送消息。"""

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
if getattr(ledger, "LEDGER_VERSION", 0) < 9:
    ledger = importlib.reload(ledger)
if getattr(cloud, "SYNC_MODULE_VERSION", 0) < 2:
    cloud = importlib.reload(cloud)
# 读写模块可能还拿着更新前的台账模块，统一用页面这一份。
cloud.ledger = ledger

TABS = ("收件", "催办", "待办")
COLUMNS = ("材料名", "收件时间", "通知出处", "收缴情况", "学校要求")
NAMES_SHOWN = 20
WIDTHS = (20, 15, 18, 25, 20, 8)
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
.wb-line {font-size: .85rem; line-height: 1.55; overflow-wrap: anywhere;}
.wb-line b {font-weight: 600; margin-right: .4rem;}
.wb-cell {font-size: .88rem; line-height: 1.5; overflow-wrap: anywhere;}
.wb-th {font-size: .78rem; font-weight: 600; color: var(--colors-ink-muted-80);}
.wb-group {background: var(--colors-surface-pearl); color: var(--colors-ink-muted-80); font-size: .78rem; padding: .3rem .6rem;}
.wb-cell summary {cursor: pointer; color: var(--colors-ink-muted-48); font-size: .78rem;}
[data-testid="stExpander"] .wb-cell details {background: none !important; box-shadow: none !important; border: 0 !important;}
[data-testid="stExpander"] .wb-cell summary {background: none !important; box-shadow: none !important; padding: 0 !important; min-height: 0 !important; font-weight: 400 !important;}
.wb-phone {display: none;}
.wb-cell summary.wb-names {color: inherit; font-size: inherit;}
.wb-people {max-height: 20rem; overflow-y: auto; margin-top: .3rem; font-size: .8rem;}
[class*="st-key-wb_row_"] {padding: .4rem .6rem; border-bottom: 1px solid var(--colors-hairline);}
[class*="st-key-wb_head_"] {padding: .35rem .6rem; border-bottom: 1px solid var(--colors-ink-muted-48);}
[class*="st-key-wb_row_"] button {min-height: 0; padding: .15rem .5rem; white-space: nowrap;}
@media (max-width: 700px) {
    [class*="st-key-wb_head_"] {display: none;}
    .wb-phone {display: inline;}
    [class*="st-key-wb_row_"] [data-testid="stHorizontalBlock"] {gap: .2rem;}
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
        # 看不见的版本号。给台账加新字段前，用它确认线上页面已经更新。
        st.html(f'<span data-m40-ledger="{ledger.LEDGER_VERSION}"></span>')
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


def names_html(label, targets):
    """直接列出名字。人太多或写有原因时可以点开，看逐人说明。"""
    if not targets:
        return ""
    names = ledger.people_names(targets)
    more = f" 等 {len(names)} 人" if len(names) > NAMES_SHOWN else ""
    line = f'<b>{label} {len(names)}</b>　{escape("、".join(names[:NAMES_SHOWN]))}{more}'
    if not more and not any(target["note"] for target in targets):
        return f"<div>{line}</div>"
    people = "".join(person_line(target) for target in targets)
    return f'<details><summary class="wb-names">{line}</summary><div class="wb-people">{people}</div></details>'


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
    """收缴情况：外面只列谁没交、谁要核对，已交的收起来，点开才看。"""
    done, total = ledger.progress(item)
    checked = item["checked_at"]
    text, rest = "", []
    if item["state"] == "closed":
        # 已经说收完的不再提醒，没交的人只留在明细里。
        rest = ledger.by_status(item, ledger.CHECK, ledger.MISSING)
    else:
        text = names_html("没交" if checked else "还没查收", ledger.by_status(item, ledger.MISSING))
        text += names_html("要你核对", ledger.by_status(item, ledger.CHECK))
    if item["state"] == "open" and checked and ledger.is_stale(item, moment):
        text += '<div class="wb-warn">已超过一天没有更新，名单可能不准。</div>'
    inside = breakdown_html(item)
    if checked:
        inside += f'<div class="wb-muted">查收到 {datetime.fromisoformat(checked).astimezone(ledger.BEIJING):%m-%d %H:%M}</div>'
    if item["state"] == "closed":
        text += '<div class="wb-muted">已结束</div>'
    if item["check_note"]:
        label = "结束依据" if item["state"] == "closed" else "查收说明"
        inside += f'<div class="wb-warn">{label}：{escape(item["check_note"])}</div>'
    inside += "".join(person_line(target) for target in rest + ledger.by_status(item, ledger.DONE, ledger.EXEMPT))
    hint = " · 有查收说明" if item["check_note"] and item["state"] != "closed" else ""
    return (f'{text}<details><summary>已交 {done} / {total}{hint}</summary>'
            f'<div class="wb-people">{inside}</div></details>')


def row_cells(item, today, moment):
    period = f'<div class="wb-muted">{escape(item["period"])}</div>' if item["period"] else ""
    notice = item.get("notice", "")
    return (f'<div class="wb-title">{escape(item["title"])}</div>{period}', time_html(item, today),
            escape(notice) if notice else '<span class="wb-warn">还没写出处</span>', progress_html(item, moment), official_html(item))


def official_html(item):
    """学校通知要求的报送时间、要交的材料、命名格式和收件人。学院内部收的没有，留空。"""
    due, needs = item.get("official_due", ""), item.get("official_needs", "")
    receivers = "".join(f'<div class="wb-muted">{escape(receiver)}</div>' for receiver in item.get("official_to", []))
    label = '<span class="wb-phone wb-muted">学校要求 </span>'
    naming = item.get("official_naming", "")
    lines = ((f"<div>{label}{escape(due)}</div>" if due else "") + (f"<div>{escape(needs)}</div>" if needs else "")
             + (f'<div class="wb-muted">命名：{escape(naming)}</div>' if naming else "") + receivers)
    return lines or '<span class="wb-muted">—</span>'


def set_finished(item_id, title, finished):
    """点「收完」或「恢复」后立即写回台账。没写成时照实提示，页面保持原样。"""
    operation = ledger.finish_item if finished else ledger.reopen_item
    try:
        result = cloud.change(lambda document: operation(document, item_id), secrets=st.secrets)
    except ValueError as error:
        result = {"ok": False, "message": str(error)}
    state = st.session_state
    if result["ok"]:
        state["m40_ledger"] = result["document"]
        state["m40_notice"] = (f"「{title}」已收完，不再查收和催办。点错了可在页面底部恢复。" if finished
                               else f"「{title}」已恢复，下次查收照常进行。")
    else:
        state["m40_action_error"] = f"「{title}」没有改成。{result['message']}"


def render_table(name, groups, today, moment):
    with st.container(gap=None):
        with st.container(key=f"wb_head_{name}"):
            for column, label in zip(st.columns(WIDTHS), COLUMNS):
                column.html(f'<div class="wb-th">{label}</div>')
        for label, items in groups:
            if items and label:
                st.html(f'<div class="wb-group">{escape(label)}</div>')
            for item in items:
                with st.container(key=f"wb_row_{item['id']}"):
                    columns = st.columns(WIDTHS)
                    for column, cell in zip(columns, row_cells(item, today, moment)):
                        column.html(f'<div class="wb-cell">{cell}</div>')
                    if item["state"] != "done":
                        finished = item["state"] == "open"
                        columns[-1].button("收完" if finished else "恢复", key=f"wb_finish_{item['id']}", width="stretch",
                                           on_click=set_finished, args=(item["id"], item["title"], finished))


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
    return (f"在收 {len(active)} 项 · 已过期 {late} 项 · 今明截止 {soon} 项 · "
            f"待你核对 {unsure} 条 · 催办 {len(ledger.urge_list(document, moment))} 人 · 明天前到期的待办 {due} 条")


def render_items(document, todos, today, moment):
    st.caption(summary_text(document, todos, today, moment))
    items = ledger.open_items(document, moment)
    if items:
        render_table("open", (("", [item for item in items if not ledger.tracking_only(item)]),
                              ("仅跟踪，不催办。日期只作核对参考", [item for item in items if ledger.tracking_only(item)])),
                     today, moment)
    else:
        st.info("没有正在收的材料。")
    # 近的在上，越早的越靠下。
    finished = sorted((item for item in document["items"] if item["state"] != "open"),
                      key=lambda item: (item["deadline"], item["id"]), reverse=True)
    if finished:
        with st.expander(f"已收完 {len(finished)}"):
            render_table("finished", (("", finished),), today, moment)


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
    force = refresh.button("刷新", width="stretch")
    # 占位始终存在，读完后下面的标签页不会换位置。
    with st.empty(), st.spinner("正在读台账…"):
        load(force=force)
    state = st.session_state
    if "m40_notice" in state:
        st.toast(state.pop("m40_notice"))
    for error in (state.get("m40_ledger_error"), state.get("m40_todo_error"), state.pop("m40_action_error", "")):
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
