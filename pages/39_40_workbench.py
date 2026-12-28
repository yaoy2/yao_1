"""M40 工作台：收件进度、催办和 M14 待办放在一页看。目前只读。"""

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
if getattr(ledger, "LEDGER_VERSION", 0) < 2:
    ledger = importlib.reload(ledger)
if getattr(cloud, "SYNC_MODULE_VERSION", 0) < 1:
    cloud = importlib.reload(cloud)

TABS = ("今天", "收件", "催办", "待办")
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


def names_html(targets):
    return "".join(f'<div class="wb-line"><b>{escape(unit)}</b>{escape("、".join(names))}</div>'
                   for unit, names in ledger.group_by_unit(targets).items())


def checked_text(item, moment):
    if not item["checked_at"]:
        return '<div class="wb-warn">还没有查收过，下面的名单不能当作没交。</div>'
    at = datetime.fromisoformat(item["checked_at"]).astimezone(ledger.BEIJING)
    text = f"查收到 {at:%m-%d %H:%M} · {'、'.join(item['channels'])}"
    if ledger.is_stale(item, moment):
        return f'<div class="wb-warn">{text}。已超过一天没有更新，名单可能不准。</div>'
    if item["check_note"]:
        return f'<div class="wb-warn">{text}。{escape(item["check_note"])}</div>'
    return f'<div class="wb-muted">{text}</div>'


def item_html(item, today, moment):
    done, total = ledger.progress(item)
    day = ledger.next_deadline(item)
    when = (f'<span class="wb-badge">{day.month}月{day.day}日 · 核对进度，不催办</span>'
            if ledger.tracking_only(item) else day_badge(day, today))
    missing, unsure = ledger.by_status(item, ledger.MISSING), ledger.by_status(item, ledger.CHECK)
    share = round(done * 100 / total) if total else 100
    body = f'<div class="wb-muted">暂未查到 {len(missing)}</div>{names_html(missing)}' if missing else ""
    if unsure:
        body += f'<div class="wb-muted">待核 {len(unsure)}</div>{names_html(unsure)}'
    return (f'<div class="wb-card"><div class="wb-head"><span class="wb-title">{escape(ledger.full_title(item))}</span>'
            f'<span class="wb-badge">{ledger.CYCLES[item["cycle"]]}</span>{when}'
            f'<span class="wb-count">{done} / {total}</span></div>'
            f'<div class="wb-bar"><span style="width:{share}%"></span></div>{body}{checked_text(item, moment)}</div>')


def todo_html(todo, today):
    due = date.fromisoformat(todo["due_date"]) if todo["due_date"] else None
    when = day_badge(due, today) if due else '<span class="wb-badge">无截止日</span>'
    clock = f'<span class="wb-muted">{escape(todo["due_time"])}</span>' if todo["due_time"] else ""
    return (f'<div class="wb-card"><div class="wb-head"><span class="wb-line">{escape(todo["content"])}</span>'
            f'<span class="wb-count">{when} {clock}</span></div></div>')


def due_soon(todos, today):
    rows = [todo for todo in todos if todo["due_date"] and date.fromisoformat(todo["due_date"]) <= today + timedelta(days=1)]
    return sorted(rows, key=lambda todo: (todo["due_date"], todo["due_time"] or "99"))


def render_today(document, todos, today, moment):
    items = ledger.open_items(document)
    urgent = ledger.due_items(document, today + timedelta(days=1))
    people = ledger.urge_list(document)
    unsure = [(item, target) for item in items for target in ledger.by_status(item, ledger.CHECK)]
    soon = due_soon(todos, today)
    for column, (label, value) in zip(st.columns(4), (
            ("今明截止的收件", len(urgent)), ("还差的人", len(people)), ("待你判断", len(unsure)), ("今明到期的待办", len(soon)))):
        column.metric(label, value)
    if urgent:
        st.markdown("##### 收件")
        st.html("".join(item_html(item, today, moment) for item in urgent))
    if unsure:
        st.markdown("##### 待你判断")
        st.html("".join(
            f'<div class="wb-card"><div class="wb-line"><b>{escape(target["name"])}</b>{escape(ledger.full_title(item))}'
            f'{escape(" · " + target["part"] if target["part"] else "")}</div>'
            f'<div class="wb-muted">{escape(target["note"])}</div></div>' for item, target in unsure))
    if soon:
        st.markdown("##### 待办")
        st.html("".join(todo_html(todo, today) for todo in soon))
    if not (urgent or unsure or soon):
        st.info("今明两天没有要处理的事。")


def render_items(document, today, moment):
    items = ledger.open_items(document)
    if not items:
        st.info("没有正在收的材料。")
    for item in items:
        st.html(item_html(item, today, moment))
        received = ledger.by_status(item, ledger.DONE, ledger.EXEMPT)
        if received:
            with st.expander(f"已交和免交 {len(received)}"):
                st.dataframe([{"姓名": row["name"], "单位": row["unit"], "材料": row["part"], "状态": row["status"],
                               "时间": row["at"][:16].replace("T", " "), "来源": row["source"], "说明": row["note"]}
                              for row in received], hide_index=True, width="stretch")
    finished = [item for item in document["items"] if item["state"] != "open"]
    if finished:
        with st.expander(f"已收齐或已结束 {len(finished)}"):
            st.html("".join(
                f'<div class="wb-line"><b>{escape(ledger.full_title(item))}</b>'
                f'{ledger.progress(item)[0]} / {ledger.progress(item)[1]}</div>'
                for item in sorted(finished, key=lambda item: item["deadline"], reverse=True)))


def render_urge(document, today, moment):
    people = ledger.urge_list(document)
    if not people:
        st.success("没有要催的人。")
        return
    if any(ledger.is_stale(item, moment) or item["check_note"] for item in ledger.open_items(document)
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
            render_today(document, todos, today, moment)
        with tabs[1]:
            render_items(document, today, moment)
        with tabs[2]:
            render_urge(document, today, moment)
    with tabs[3]:
        render_todos(todos, today)


main()
