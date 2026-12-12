"""Password-gated Streamlit board for M38."""

from datetime import datetime
from html import escape
import importlib
import os
import shutil
import subprocess
import sys
from uuid import uuid4

import streamlit as st

from scripts import dingtalk_radar_sync as collector
from utils import budget_auth, dingtalk_radar as radar, dingtalk_radar_sync as cloud
from utils import dingtalk_radar_session as radar_session, m14_dingtalk_bridge as m14_bridge, ui_theme
from utils.auth_gate import auth_gate_card
from utils.dingtalk_radar_session import get_radar_password

if getattr(ui_theme, "UI_THEME_VERSION", 0) < 8:
    ui_theme = importlib.reload(ui_theme)
registered_page_paths = ui_theme.registered_page_paths
render_home_link = ui_theme.render_home_link

VIEWS = ("待跟踪", "待我办", "等对方反馈", "疑似可了结", "已了结归档")
DIRECTIONS = {"incoming": "待我办", "outgoing": "等回复", "mutual": "双向"}
CSS = """
<style>
.st-key-radar_list [data-testid="stHorizontalBlock"],
.st-key-radar_recent [data-testid="stHorizontalBlock"] {flex-wrap: nowrap !important; gap: .5rem;}
.st-key-radar_list [data-testid="stColumn"],
.st-key-radar_recent [data-testid="stColumn"] {min-width: 0 !important;}
.st-key-radar_list [data-testid="stColumn"]:first-child,
.st-key-radar_recent [data-testid="stColumn"]:first-child {
    flex: 0 0 38px !important; min-width: 38px !important; max-width: 38px !important;
}
.st-key-radar_list button[kind="tertiary"],
.st-key-radar_list button[data-testid="stBaseButton-tertiary"],
.st-key-radar_recent button[kind="tertiary"],
.st-key-radar_recent button[data-testid="stBaseButton-tertiary"] {
    width: 28px !important; height: 28px !important; min-height: 28px !important; min-width: 28px !important;
    padding: 0 !important; border-radius: 50% !important;
    border: 2px solid #6f665b !important; background: #ffffff !important;
    color: transparent !important; transition: all .15s ease;
    display: inline-flex !important; align-items: center !important; justify-content: center !important;
}
.st-key-radar_list button[kind="tertiary"]:hover,
.st-key-radar_list button[data-testid="stBaseButton-tertiary"]:hover,
.st-key-radar_recent button[kind="tertiary"]:hover,
.st-key-radar_recent button[data-testid="stBaseButton-tertiary"]:hover {
    border-color: #215a42 !important; background: #e4efe9 !important; color: #215a42 !important;
}
.st-key-radar_list button[kind="secondary"],
.st-key-radar_list button[data-testid="stBaseButton-secondary"],
.st-key-radar_recent button[kind="secondary"],
.st-key-radar_recent button[data-testid="stBaseButton-secondary"] {
    width: 28px !important; height: 28px !important; min-height: 28px !important; min-width: 28px !important;
    padding: 0 !important; border-radius: 50% !important;
    border: 2px solid #215a42 !important; background: #215a42 !important;
    color: #ffffff !important; transition: all .15s ease;
    display: inline-flex !important; align-items: center !important; justify-content: center !important;
}
.st-key-radar_list button[kind="secondary"]:hover,
.st-key-radar_list button[data-testid="stBaseButton-secondary"]:hover,
.st-key-radar_recent button[kind="secondary"]:hover,
.st-key-radar_recent button[data-testid="stBaseButton-secondary"]:hover {
    border-color: #1a4734 !important; background: #1a4734 !important; color: #ffffff !important;
}
.st-key-radar_list button[kind="tertiary"] p,
.st-key-radar_list button[data-testid="stBaseButton-tertiary"] p,
.st-key-radar_list button[kind="secondary"] p,
.st-key-radar_list button[data-testid="stBaseButton-secondary"] p,
.st-key-radar_recent button[kind="tertiary"] p,
.st-key-radar_recent button[data-testid="stBaseButton-tertiary"] p,
.st-key-radar_recent button[kind="secondary"] p,
.st-key-radar_recent button[data-testid="stBaseButton-secondary"] p {
    margin: 0 !important; font-size: 15px !important; font-weight: 700 !important;
    line-height: 1 !important; color: inherit !important;
}
.st-key-radar_list [data-testid="stColumn"]:nth-child(5) {
    flex: 0 0 4.2rem !important; min-width: 4.2rem !important; max-width: 4.2rem !important;
}
.st-key-radar_list [class*="st-key-m38_to14_"] button[kind] {
    width: auto !important; min-width: 0 !important; height: 26px !important; min-height: 26px !important;
    padding: 0 .45rem !important; border-radius: .4rem !important;
    border: 1px solid var(--colors-success, #215a42) !important;
    background: var(--colors-success-soft, #e4efe9) !important; color: var(--colors-success, #215a42) !important;
}
.st-key-radar_list [class*="st-key-m38_to14_"] button[kind]:hover {
    border-color: var(--colors-success, #215a42) !important;
    background: var(--colors-success, #215a42) !important; color: #ffffff !important;
}
.st-key-radar_list [class*="st-key-m38_to14_"] button[kind] p {
    margin: 0 !important; font-size: .75rem !important; font-weight: 600 !important;
    white-space: nowrap; color: inherit !important;
}
.radar-cell {font-size: .85rem; line-height: 1.35; overflow-wrap: anywhere;}
.radar-time {white-space: nowrap; font-size: .78rem; font-variant-numeric: lining-nums tabular-nums;}
.radar-badge {display: inline-block; font-size: .68rem; white-space: nowrap;
    padding: 0 .3rem; margin-left: .18rem; border-radius: .35rem;
    background: var(--colors-success-soft, #e4efe9); color: var(--colors-success, #215a42);}
.radar-summary {opacity: .75; white-space: nowrap; text-overflow: ellipsis; overflow: hidden;}
@media(max-width: 640px) {
    .st-key-radar_list [data-testid="stHorizontalBlock"] {gap: .3rem;}
    .st-key-radar_list [data-testid="stColumn"]:nth-child(2) {min-width: 4.35rem !important;}
    .st-key-radar_list [data-testid="stColumn"]:nth-child(3) {min-width: 2.5rem !important;}
}
</style>
"""


def now():
    return datetime.now(radar.SHANGHAI_TZ)


def require_password():
    password, proof = radar_session.credential(st.secrets)
    if radar_session.is_authenticated(st.session_state, proof):
        return True
    radar_session.clear_session(st.session_state)
    with auth_gate_card(code="M38", title="钉钉事项雷达"):
        if not proof:
            st.error("请先配置钉钉事项雷达密码。")
            return False
        with st.form("radar_login", clear_on_submit=True, border=False):
            supplied = st.text_input("访问密码", type="password")
            if st.form_submit_button("解锁", type="primary"):
                if budget_auth.is_budget_password_valid(supplied, password):
                    st.session_state["m38_auth"] = proof
                    st.rerun()
                st.error("密码不正确。")
    return False


def select_items(items, view, person=None, keyword=""):
    keyword = keyword.strip().casefold()
    filtered = []
    for item in items:
        if view == VIEWS[-1]:
            if item["status"] not in ("done", "merged"):
                continue
        elif item["status"] != "open":
            continue
        if view == "待我办" and item["direction"] not in ("incoming", "mutual"):
            continue
        if view == "等对方反馈" and item["direction"] not in ("outgoing", "mutual"):
            continue
        if view == "疑似可了结" and not item["suspected_done"]:
            continue
        if person and item["person"] != person:
            continue
        fields = (item[key] for key in ("title", "summary", "person", "conversation_name", "user_note"))
        if keyword and not any(keyword in field.casefold() for field in fields):
            continue
        filtered.append(item)
    return sorted(filtered, key=lambda item: radar.parse_shanghai_time(
        item["closed_at"] if view == VIEWS[-1] else item["last_event_at"]
    ), reverse=True)


def is_local_mode(environ=None):
    environ = os.environ if environ is None else environ
    return (sys.platform == "win32" and not any(environ.get(key) for key in
            ("STREAMLIT_CLOUD", "STREAMLIT_SHARING_MODE", "IS_STREAMLIT_CLOUD")) and bool(shutil.which("dws")))


def _finish_write():
    state = st.session_state
    finished, toast, error = radar_session.finish_write(state)
    if finished and state.pop("m38_m14_transfer", False):
        # M14 rereads its shared ledger on the next visit, so the new todo shows without a manual refresh.
        state.pop("todo_local_initialized", None)
        if error and not error.startswith(m14_bridge.TRANSFER_FAILED):
            state["m38_write_error"] = f"已写入 M14，但雷达未能了结：{error} 再点一次“转M14”不会重复新增。"
    if toast:
        st.toast(radar_session.markdown_literal(toast))
    return finished


def _submit(mutator, toast, optimistic=False, before_save=None):
    if not radar_session.is_authenticated(st.session_state, radar_session.credential(st.secrets)[1]):
        st.rerun()
    radar_session.submit_mutation(st.session_state, mutator, toast, secrets=st.secrets, optimistic=optimistic,
                                  before_save=before_save)


def _round_button(item, suffix="", archived=False):
    if item["status"] not in ("open", "done"):
        return
    restoring = item["status"] == "done"

    def change():
        at = now()
        if restoring:
            mutate = lambda doc: radar.apply_user_restore(doc, item["id"], at, item if archived else None)
        else:
            mutate = lambda doc: radar.apply_user_close(doc, item["id"], at)
        verb = "已恢复" if restoring else "已了结"
        _submit(mutate, f"{verb}《{item['title']}》", optimistic=True)

    st.button("✓", key=f"m38_round_{item['id']}_{suffix}",
              type="secondary" if restoring else "tertiary",
              help="恢复到待跟踪" if restoring else "标记了结", on_click=change,
              disabled=bool(st.session_state.get("m38_pending")))


def _transfer_button(item):
    """Move one open item to M14: add the todo first, then close it here with a note."""
    def transfer():
        at, secrets = now(), st.secrets
        _submit(lambda doc: radar.apply_user_close(doc, item["id"], at, m14_bridge.TRANSFER_NOTE),
                f"已转入 M14《{item['title']}》", optimistic=True,
                before_save=lambda: m14_bridge.transfer_to_m14(item, secrets=secrets))
        if st.session_state.get("m38_pending"):
            st.session_state["m38_m14_transfer"] = True

    st.button("转M14", key=f"m38_to14_{item['id']}", help="转为 M14 待办（带上截止日），并在雷达中了结",
              on_click=transfer, disabled=bool(st.session_state.get("m38_pending")))


def _badges(item):
    badges = [DIRECTIONS[item["direction"]]]
    for condition, label in (
        (item["priority"] == "urgent", "紧急"), (item["suspected_done"], "疑似可了结"),
        (item["reopened_at"], "重开"), (item["update_count"], f"更新×{item['update_count']}"),
        (item["possible_duplicate_of"], "疑似重复"), (item["status"] == "merged", "已合并"),
    ):
        if condition:
            badges.append(label)
    return "".join(f'<span class="radar-badge">{escape(label)}</span>' for label in badges)


def _item_details(item, doc, archived):
    with st.expander("进展与依据"):
        for entry in reversed(item["timeline"]):
            prefix = "了结前 · " if entry["before_close"] else ""
            st.text(f"{radar.format_display_time(entry['at'])}  {prefix}{entry['note']}")
        if item["evidence"]:
            st.caption("对话摘录")
            for entry in reversed(item["evidence"]):
                st.text(entry["quote"])
        if item["suspected_done_reason"]:
            st.text(f"疑似了结依据  {item['suspected_done_reason']}")
        if item["reopen_reason"]:
            st.text(f"重开依据  {item['reopen_reason']}")
        if archived or item["status"] == "merged":
            if item["user_note"]:
                st.text(item["user_note"])
            return
        key = item["id"]
        pending = bool(st.session_state.get("m38_pending"))
        with st.form(f"m38_edit_{key}"):
            note = st.text_area("备注", value=item["user_note"], max_chars=2000)
            priority = st.selectbox("优先级", ("normal", "urgent"), index=int(item["priority"] == "urgent"),
                                    format_func=lambda value: "普通" if value == "normal" else "紧急")
            if st.form_submit_button("保存", disabled=pending):
                at = now()
                updates = {field: value for field, value in (("user_note", note), ("priority", priority))
                           if value != item[field]}
                _submit(lambda doc: radar.apply_user_edit(doc, key, at, **updates), "已保存备注与优先级")
        targets = {row["id"]: row["title"] for row in doc["items"] if row["status"] == "open" and row["id"] != key}
        if targets:
            preferred = item["possible_duplicate_of"] if item["possible_duplicate_of"] in targets else None
            options = [None, *targets]
            target = st.selectbox("合并到…", options, index=options.index(preferred), key=f"m38_merge_{key}",
                                  format_func=lambda value: targets[value] if value else "选择目标事项")
            if st.button("合并事项", key=f"m38_merge_save_{key}", disabled=not target or pending):
                at = now()
                _submit(lambda doc: radar.apply_user_merge(doc, key, target, at), "已合并事项")


def _render_item(item, doc):
    archived = item["id"] in doc["archived_tombstones"]
    toggle, stamp, person, matter, action = st.columns([0.7, 1.5, 2.2, 8.6, 1.0], vertical_alignment="center")
    with toggle:
        _round_button(item, archived=archived)
    shown_at = item["closed_at"] if item["status"] in ("done", "merged") else item["last_event_at"]
    stamp.html(f'<div class="radar-cell radar-time">{radar.format_display_time(shown_at)}</div>')
    group = (f'<span class="radar-badge">{escape(item["conversation_name"] or "群聊")}</span>'
             if item["source_type"] == "group" else "")
    person.html(f'<div class="radar-cell">{escape(item["person"] or "—")}{group}</div>')
    deadline = f" · 截止 {escape(item['deadline'])}" if item["deadline"] else ""
    matter.html(f'<div class="radar-cell"><strong>{escape(item["title"])}</strong>{_badges(item)}'
                f'<div class="radar-summary">{escape(item["summary"])}{deadline}</div></div>')
    if item["status"] == "open":
        with action:
            _transfer_button(item)
    _item_details(item, doc, archived)


def _followups(doc):
    for item in doc["items"]:
        if item["status"] != "done" or not item["followup_alert"]:
            continue
        note, reopen, ignore = st.columns([6, 2, 2], vertical_alignment="center")
        note.html(f'<div role="status">⚠️ <strong>{escape(item["title"])}</strong> · '
                  f'{escape(item["followup_alert_note"])}</div>')
        key = item["id"]
        pending = bool(st.session_state.get("m38_pending"))
        if reopen.button("重新打开", key=f"m38_followup_restore_{key}", disabled=pending):
            at = now()
            _submit(lambda doc: radar.apply_user_restore(doc, key, at), "已重新打开事项", optimistic=True)
        if ignore.button("忽略提醒", key=f"m38_followup_dismiss_{key}", disabled=pending):
            at = now()
            _submit(lambda doc: radar.apply_user_dismiss_followup_alert(doc, key, at), "已忽略提醒")


def _archive_month(month, doc):
    cache = st.session_state.setdefault("m38_months", {})
    tombstones = {key: row for key, row in doc["archived_tombstones"].items() if row["archived_month"] == month}

    def verified_rows(data):
        snapshots = data["items"]
        return [item for key, tombstone in tombstones.items()
                if (item := snapshots.get(key, {}).get(tombstone["snapshot"])) is not None]

    rows = verified_rows(cache[month]) if month in cache else []
    if len(rows) != len(tombstones):
        loaded = cloud.load_archive_month(month, secrets=st.secrets)
        if not loaded["ok"]:
            st.warning(loaded["message"])
            return []
        cache[month] = loaded["document"]
        rows = verified_rows(cache[month])
        if len(rows) != len(tombstones):
            st.warning("有归档快照未通过核对，请刷新后重试。")
    return rows


def _recent_restores(doc):
    candidates = [(item["closed_at"], item["id"], item) for item in doc["items"] if item["status"] == "done"]
    candidates.extend((row["closed_at"], key, None) for key, row in doc["archived_tombstones"].items())
    if not candidates:
        return
    st.caption("最近了结 · 快捷恢复")
    months, displayed = {}, 0
    with st.container(key="radar_recent"):
        for _, key, item in sorted(candidates, key=lambda row: radar.parse_shanghai_time(row[0]), reverse=True):
            archived = item is None
            if archived:
                month = doc["archived_tombstones"][key]["archived_month"]
                if month not in months:
                    months[month] = {row["id"]: row for row in _archive_month(month, doc)}
                item = months[month].get(key)
            if not item or item["status"] != "done":
                continue
            control, label = st.columns([0.7, 13.3], vertical_alignment="center")
            with control:
                _round_button(item, suffix="recent", archived=archived)
            label.text(f"{radar.format_display_time(item['closed_at'])}  {item['title']}")
            displayed += 1
            if displayed == 5:
                break


def _manual():
    with st.expander("新建手工事项"), st.form("m38_manual", clear_on_submit=True):
        title = st.text_input("事项标题", max_chars=60)
        person = st.text_input("人物", max_chars=40)
        summary = st.text_area("摘要", max_chars=300)
        direction = st.selectbox("方向", list(DIRECTIONS), format_func=DIRECTIONS.get)
        deadline = st.date_input("截止日", value=None, format="YYYY-MM-DD")
        if st.form_submit_button("新建", disabled=bool(st.session_state.get("m38_pending"))):
            if not title.strip():
                st.error("请输入事项标题。")
                return
            at, key = now(), uuid4().hex
            _submit(lambda doc: radar.apply_user_create_manual(
                doc, at, item_id=key, title=title, person=person, summary=summary,
                direction=direction, deadline=deadline.isoformat() if deadline else None,
            ), "已新建事项")


def _settings(doc):
    with st.expander("监控设置"), st.form("m38_settings"):
        fields = {"whitelist_groups": "重点群白名单", "blacklist_groups": "群黑名单", "blacklist_senders": "发送者黑名单"}
        settings = {}
        for key, label in fields.items():
            raw = st.text_area(label, value="\n".join(doc["settings"][key]), help="每行填写一个名称或 ID")
            settings[key] = list(dict.fromkeys(line.strip() for line in raw.splitlines() if line.strip()))
        settings["reopen_on_followup"] = st.toggle("对方实质追问时自动重开", value=doc["settings"]["reopen_on_followup"])
        if st.form_submit_button("保存", disabled=bool(st.session_state.get("m38_pending"))):
            at = now()
            changes = {field: value for field, value in settings.items() if value != doc["settings"][field]}
            _submit(lambda doc: radar.apply_user_settings(doc, doc["settings"] | changes, at), "已保存监控设置")


def _health(config):
    state = st.session_state
    status = state.get("m38_status")
    info_col, refresh_col = st.columns([6, 1.5], vertical_alignment="center")
    if status:
        stamp = radar.parse_shanghai_time(status["last_run_at"]).strftime("%H:%M")
        check = "✓" if status["status"] == "ok" else "失败"
        info_col.text(f"最近检查 {stamp} {check}（{status['machine_id']}）")
    if refresh_col.button("🔄 刷新", key="m38_refresh", disabled=bool(state.get("m38_pending"))):
        radar_session.invalidate_cache(state)
        st.rerun()
    if state.get("m38_status_error"):
        st.warning(state["m38_status_error"])
    elif radar.collector_is_stale(status, now(), config):
        st.error("采集器可能已停止")
    if is_local_mode():
        try:
            running = collector.is_run_locked(radar.LOCAL_DIR / collector.LOCK_NAME)
        except (OSError, collector.LocalConfigError):
            st.warning("无法核对本机采集锁。")
            running = True
        if st.button("⚡ 立即同步", disabled=running):
            try:
                executable = shutil.which("pythonw.exe") or sys.executable
                subprocess.Popen([executable, str(radar.ROOT / "scripts" / "dingtalk_radar_sync.py"), "run", "--force"],
                                 cwd=radar.ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                st.toast("已启动本机采集器")
            except OSError:
                st.error("无法启动本机采集器。")
        if running:
            st.caption("采集进行中")
    else:
        st.caption("在已配置采集器的 Windows 电脑上执行")
        st.code("python scripts/dingtalk_radar_sync.py run --force", language="powershell")


@st.fragment(run_every="0.4s")
def _watch_pending():
    if not radar_session.is_authenticated(st.session_state, radar_session.credential(st.secrets)[1]):
        st.rerun(scope="app")
    if _finish_write():
        st.rerun()
    elif st.session_state.get("m38_pending"):
        st.caption("正在同步到私有云…")


@st.fragment
def board(config):
    if not radar_session.is_authenticated(st.session_state, radar_session.credential(st.secrets)[1]):
        st.rerun()
    _finish_write()
    radar_session.load_cloud(st.session_state, st.secrets)
    if st.session_state.get("m38_pending"):
        _watch_pending()
    _health(config)
    state = st.session_state
    for key in ("m38_document_error", "m38_write_error"):
        if state.get(key):
            st.error(state[key])
    doc = state.get("m38_document")
    if doc is None:
        return
    st.html(CSS)
    _followups(doc)
    view = st.radio("事项筛选", VIEWS, horizontal=True)
    dataset = doc["items"]
    if view == VIEWS[-1]:
        _recent_restores(doc)
        months = sorted({tombstone["archived_month"] for tombstone in doc["archived_tombstones"].values()}, reverse=True)
        month = st.selectbox("归档月份", [None, *months], format_func=lambda entry: entry or "近期了结")
        if month:
            dataset = _archive_month(month, doc)
    eligible = select_items(dataset, view)
    people = sorted({item["person"] for item in eligible if item["person"]})
    first, second = st.columns([1, 2])
    person = first.selectbox("人物", [None, *people], format_func=lambda name: name or "全部人物")
    keyword = second.text_input("搜索", placeholder="标题、摘要、人物或备注")
    with st.container(key="radar_list"):
        items = select_items(eligible, view, person, keyword)
        if not items:
            st.caption("没有符合条件的事项")
        for item in items:
            _render_item(item, doc)
    _manual()
    _settings(doc)
    with st.expander("最近运行摘要"):
        status = state.get("m38_status")
        if status:
            st.text(f"已确认水位线  {radar.format_display_time(status['last_watermark'], full=True)}")
            st.text(f"连续失败  {status['consecutive_failures']}  ·  校验失败累计  {status['validation_failure_count']}")
            if status["error_category"]:
                st.text(f"故障类型  {status['error_category']}")
        else:
            st.caption("还没有云端心跳")


def main():
    st.set_page_config(page_title="钉钉事项雷达", page_icon="📡", layout="wide")
    render_home_link()
    if require_password():
        st.title("钉钉事项雷达")
        st.caption("需要正式排进待办的事项点“转M14”：在 M14 新建一条待办（带上截止日），并在这里了结。")
        if "pages/14_todos.py" in registered_page_paths():
            st.page_link("pages/14_todos.py", label="前往 M14 待办清单 →")
        board(radar.load_config())


if __name__ == "__main__":
    main()
