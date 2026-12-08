import importlib
import os
import re
import sys
import tempfile
from datetime import date, datetime
from html import escape
from pathlib import Path

import streamlit as st


sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from utils import budget_auth, github_backup_sync, todo_db
from utils import todo_calendar
from utils import ui_theme
from utils import dingtalk_radar as radar, dingtalk_radar_session as radar_session, m14_dingtalk_bridge as radar_bridge
from utils.todo_backup_validation import validate_todo_backup


# A running Cloud session can retain the pre-chat module after the page updates.
# Refresh it before init_db so the UID migration and date helpers update together.
if getattr(todo_db, "CHAT_SCHEMA_VERSION", 0) < 2:
    todo_db = importlib.reload(todo_db)

st.set_page_config(page_title="待办清单", page_icon="✓", layout="wide")

if getattr(todo_calendar, "TODO_CALENDAR_VERSION", 0) < 2:
    todo_calendar = importlib.reload(todo_calendar)
render_calendar_html = todo_calendar.render_calendar_html
shift_month = todo_calendar.shift_month

if not hasattr(ui_theme, "registered_page_paths"):
    ui_theme = importlib.reload(ui_theme)
registered_page_paths = ui_theme.registered_page_paths
render_home_link = ui_theme.render_home_link

render_home_link()


DUE_TIME_OPTIONS = ["", "09:30", "10:00", "11:30", "14:00", "17:00"]


def require_todo_auth():
    configured_password = budget_auth.get_budget_password(st.secrets, os.environ)
    if not configured_password:
        st.title("✓ 待办清单")
        st.warning("待办清单密码还没有配置。请在 Streamlit secrets 中设置 budget_password，或在本机设置 BUDGET_PASSWORD。")
        st.stop()

    if st.session_state.get("todo_authenticated"):
        return

    st.title("✓ 待办清单")
    st.info("请输入密码后查看和操作待办清单。")
    with st.form("todo_auth_form"):
        input_password = st.text_input("访问密码", type="password")
        submitted = st.form_submit_button("进入待办清单", use_container_width=True)

    if submitted:
        if budget_auth.is_budget_password_valid(input_password, configured_password):
            st.session_state["todo_authenticated"] = True
            st.rerun()
        else:
            st.error("密码不正确，请重新输入。")

    st.stop()


def restore_todo_backup_from_github():
    if todo_db.has_local_todos():
        return
    backup_path = Path(todo_db.BACKUP_MD_PATH)
    if backup_path.exists() and backup_path.stat().st_size:
        try:
            local_records = validate_todo_remote_backup(
                {"ok": True, "sha": "local-backup", "content": backup_path.read_text(encoding="utf-8")})
            if local_records:
                return
        except (ValueError, OSError, UnicodeError) as exc:
            st.error(f"本机待办备份无法完整读取，已保留原文件并停止初始化，避免覆盖：{exc}")
            st.stop()
    try:
        result = github_backup_sync.read_file_from_github(
            "data/todo_items_backup.md",
            secrets=st.secrets,
            environ=os.environ,
        )
        if not result.get("ok"):
            st.warning("待办远端备份未能核对，已暂停初始化以保留原有记录；恢复连接后重试。")
            st.stop()
        validate_todo_remote_backup(result)
        backup_path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=backup_path.parent,
                                             prefix=".todo-restore-", suffix=".tmp", delete=False) as temporary_file:
                temporary_path = Path(temporary_file.name)
                temporary_file.write(result["content"])
            os.replace(temporary_path, backup_path)
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
        github_backup_sync.remember_local_sync_baseline(
            backup_path, "data/todo_items_backup.md", result["content"], result["sha"],
            secrets=st.secrets, environ=os.environ,
        )
        return result
    except Exception as exc:
        st.warning(f"待办备份从 GitHub 恢复失败，已暂停初始化以保留原有记录：{exc}")
        st.stop()


def validate_todo_remote_backup(result):
    """Reject partial or ambiguous snapshots before importing or publishing records."""
    text = result.get("content")
    if not result.get("ok") or not result.get("sha") or not isinstance(text, str):
        raise ValueError("备份版本无效")
    return validate_todo_backup(text)


def todo_record_snapshot(records):
    # UID identifies a task across devices; numeric IDs can legitimately be remapped.
    return {todo_db.record_uid(record): {
                **{key: value for key, value in record.items() if key not in {"id", "uid"}},
                "uid": todo_db.record_uid(record)}
            for record in records}


def pending_todo_sync_sha():
    pending_sha = st.session_state.get("todo_pending_sync_sha")
    if pending_sha:
        return pending_sha
    try:
        baseline = github_backup_sync.get_local_sync_baseline(
            todo_db.BACKUP_MD_PATH, "data/todo_items_backup.md", secrets=st.secrets, environ=os.environ)
    except (OSError, ValueError, RuntimeError) as exc:
        st.session_state["todo_pending_sync_sha"] = "invalid-local-baseline"
        st.session_state["todo_sync_error"] = f"本机同步基线无法读取，已暂停合并和写入以保留待办记录：{exc}"
        return "invalid-local-baseline"
    if not baseline:
        return None
    try:
        baseline_records = validate_todo_backup(baseline["content"])
        baseline_sha = baseline["sha"]
        if not baseline_sha:
            raise ValueError("同步基线缺少版本")
    except (KeyError, ValueError):
        # An unreadable baseline cannot establish that overwriting the local DB is safe.
        st.session_state["todo_pending_sync_sha"] = "invalid-local-baseline"
        st.session_state["todo_sync_error"] = "本机同步基线无效，已暂停合并和写入以保留待办记录。"
        return "invalid-local-baseline"
    if todo_record_snapshot(baseline_records) != todo_record_snapshot(todo_db.get_todos(view="all")):
        pending_sha = baseline_sha
        st.session_state["todo_pending_sync_sha"] = pending_sha
        return pending_sha
    return None


def warn_todo_sync_pending(message):
    st.session_state["todo_sync_error"] = message
    st.warning(message)


def confirm_pending_todo_sync(remote_result, remote_records, local_records):
    """Recover a lost success response only when all three complete snapshots agree."""
    local_snapshot = todo_record_snapshot(local_records)
    if todo_record_snapshot(remote_records) != local_snapshot:
        return False
    backup_records = validate_todo_backup(Path(todo_db.BACKUP_MD_PATH).read_text(encoding="utf-8"))
    if todo_record_snapshot(backup_records) != local_snapshot:
        raise ValueError("本机备份与当前待办数据库不一致，需先核对")
    github_backup_sync.remember_local_sync_baseline(
        todo_db.BACKUP_MD_PATH, "data/todo_items_backup.md", remote_result["content"], remote_result["sha"],
        secrets=st.secrets, environ=os.environ)
    st.session_state["todo_observed_remote_sha"] = remote_result["sha"]
    st.session_state.pop("todo_pending_sync_sha", None)
    st.session_state.pop("todo_sync_error", None)
    return True


def merge_remote_todos_from_github(remote_result=None):
    pending_sha = pending_todo_sync_sha()
    try:
        result = remote_result if remote_result is not None else github_backup_sync.read_file_from_github(
            "data/todo_items_backup.md",
            secrets=st.secrets,
            environ=os.environ,
        )
    except Exception as exc:
        st.warning(f"待办备份从 GitHub 读取失败，将继续使用当前环境本地备份：{exc}")
        return False
    if not result.get("ok"):
        st.warning("暂时无法核对 GitHub 上的待办备份；当前环境记录仍保留，恢复连接后再同步。")
        return False

    try:
        remote_records = validate_todo_remote_backup(result)
    except ValueError as exc:
        st.warning(f"GitHub 待办备份无法完整核对，已停止合并和写入：{exc}")
        return False
    if pending_sha:
        if result["sha"] != pending_sha:
            try:
                if confirm_pending_todo_sync(result, remote_records, todo_db.get_todos(view="all")):
                    return True
            except (ValueError, OSError, RuntimeError) as exc:
                warn_todo_sync_pending(f"待办同步状态无法完整核对，当前环境记录仍保留：{exc}")
                return False
            warn_todo_sync_pending("远端待办已变化，当前环境未同步的修改仍保留；已暂停合并，请先核对双方记录。")
            return False
        st.session_state["todo_observed_remote_sha"] = result["sha"]
        return True
    inserted = todo_db.import_todo_records(remote_records)
    if inserted:
        st.info(f"已从 GitHub 备份合并 {inserted} 条待办。")
    github_backup_sync.remember_local_sync_baseline(
        todo_db.BACKUP_MD_PATH, "data/todo_items_backup.md", result["content"], result["sha"],
        secrets=st.secrets, environ=os.environ)
    st.session_state["todo_observed_remote_sha"] = result["sha"]
    return True


def refresh_todos_if_needed(refresh=False):
    if refresh or "todo_local_initialized" not in st.session_state:
        st.session_state["todo_local_initialized"] = False
        remote_result = restore_todo_backup_from_github()
        todo_db.init_db()
        st.session_state["todo_local_initialized"] = True
        merge_remote_todos_from_github(remote_result)
    if not st.session_state["todo_local_initialized"]:
        st.warning("待办尚未完成初始化，请刷新云端后重试。")
        st.stop()


def require_todo_remote_unchanged():
    try:
        result = github_backup_sync.read_file_from_github(
            "data/todo_items_backup.md", secrets=st.secrets, environ=os.environ)
        validate_todo_remote_backup(result)
        expected_sha = pending_todo_sync_sha() or st.session_state.get("todo_observed_remote_sha")
        if result["sha"] != expected_sha:
            st.warning("远端待办已变化，请刷新云端并核对后再操作；本次未修改本地记录。")
            return None
    except Exception as exc:
        st.warning(f"暂时无法核对最新待办，本次未修改，请稍后重试：{exc}")
        return None
    return result


def sync_todo_backup_to_github(expected_sha=None, remote_result=None):
    expected_sha = expected_sha or pending_todo_sync_sha()
    if not expected_sha:
        warn_todo_sync_pending("没有已核对的待办版本，本次未写入远端；请先刷新并核对记录。")
        return False
    st.session_state["todo_pending_sync_sha"] = expected_sha
    local_records = todo_db.get_todos(view="all")
    try:
        if remote_result is None:
            remote_result = github_backup_sync.read_file_from_github(
                "data/todo_items_backup.md", secrets=st.secrets, environ=os.environ)
    except Exception as exc:
        warn_todo_sync_pending(f"待办已保存在当前环境，但同步到 GitHub 前读取远端备份失败：{exc}")
        return False
    if remote_result.get("skipped") and remote_result.get("reason") == "missing_token":
        warn_todo_sync_pending("待办已保存在当前环境；如需跨部署保留，请在 Streamlit secrets 配置 GITHUB_BACKUP_TOKEN。")
        return False
    if not remote_result.get("ok"):
        warn_todo_sync_pending("待办已保存在当前环境，但未能核对 GitHub 备份，本次未写入远端。")
        return False
    try:
        remote_records = validate_todo_remote_backup(remote_result)
        if remote_result["sha"] != expected_sha:
            if confirm_pending_todo_sync(remote_result, remote_records, local_records):
                return True
            warn_todo_sync_pending("远端待办已在本次修改后变化；当前环境修改仍保留，本次未合并或覆盖，请先核对双方记录。")
            return False
        if remote_records and not local_records:
            warn_todo_sync_pending("GitHub 上还有待办备份，当前环境为空，已阻止空备份覆盖远端。")
            return False
        # Validate the file that will actually be uploaded, including any local additions.
        local_snapshot = validate_todo_remote_backup(
            {"ok": True, "sha": remote_result["sha"],
             "content": Path(todo_db.BACKUP_MD_PATH).read_text(encoding="utf-8")})
        if local_snapshot != todo_db.get_todos(view="all"):
            raise ValueError("本机备份与当前待办数据库不一致，需先核对")
    except (ValueError, OSError, UnicodeError, RuntimeError) as exc:
        warn_todo_sync_pending(f"待办已保存在当前环境，但备份无法完整核对，本次未写入远端：{exc}")
        return False

    try:
        result = github_backup_sync.sync_file_to_github(
            todo_db.BACKUP_MD_PATH,
            "data/todo_items_backup.md",
            "data: sync todo items backup",
            secrets=st.secrets,
            environ=os.environ,
            expected_sha=expected_sha,
            prechecked=True,
        )
    except Exception as exc:
        warn_todo_sync_pending(f"待办已保存在当前环境，但同步到 GitHub 失败：{exc}")
        return False
    if result.get("skipped") and result.get("reason") == "missing_token":
        warn_todo_sync_pending("待办已保存在当前环境；如需跨部署保留，请在 Streamlit secrets 配置 GITHUB_BACKUP_TOKEN。")
    elif not result.get("ok"):
        warn_todo_sync_pending("待办已保存在当前环境，但尚未同步到 GitHub；请恢复连接后重试。")
    if result.get("ok") and result.get("sha"):
        st.session_state["todo_observed_remote_sha"] = result["sha"]
        st.session_state.pop("todo_pending_sync_sha", None)
        st.session_state.pop("todo_sync_error", None)
        return True
    return False


def add_todo_from_page(todo_text, due_date, due_time):
    if re.search(r"^## TODO-|^### 内容\s*$", todo_text, re.M):
        raise ValueError("待办正文不能包含备份控制标题。")
    remote_result = require_todo_remote_unchanged()
    if remote_result is None:
        return False
    todo_db.add_todos_from_text(todo_text, record_date=todo_db.today().isoformat(),
                               due_date=due_date, due_time=due_time)
    st.session_state["todo_quick_add_saved"] = True
    synced = sync_todo_backup_to_github(expected_sha=remote_result["sha"], remote_result=remote_result)
    st.session_state["todo_save_notice"] = "synced" if synced else "pending"
    # Clear the submitted text and show the saved row even when the network failed.
    st.rerun()
    return True


def apply_style():
    st.markdown(
        """
        <style>
        /* Dense editing applies only to saved task rows, not forms or navigation. */
        [class*="st-key-todo-row-"] [data-testid="stHorizontalBlock"] { gap: .35rem; }
        [class*="st-key-todo-row-"] :is([data-testid="stTextInput"], [data-testid="stSelectbox"]) { margin-bottom: 0; }
        [class*="st-key-todo-row-"] div[data-baseweb="input"],
        [class*="st-key-todo-row-"] div[data-baseweb="select"] > div {
            min-height: 32px;
            border: 1px solid var(--colors-hairline);
            border-radius: var(--rounded-sm);
        }
        [class*="st-key-todo-row-"] input { padding: .25rem .4rem; font-size: .82rem; }
        [class*="st-key-todo-row-"] [data-testid="stButton"] button {
            min-height: 32px;
            padding: .2rem .35rem;
        }
        [class*="st-key-delete_todo_"] button { color: var(--colors-danger); }
        .todo-row-text {
            display: flex;
            align-items: center;
            min-height: 32px;
            color: var(--colors-ink);
            font-size: .9rem;
            font-weight: 400;
            line-height: 1.45;
            overflow-wrap: anywhere;
        }
        .todo-row-text.done { color: var(--colors-ink-muted-48); text-decoration: line-through; }
        .todo-date-inline {
            min-height: 32px;
            display: flex;
            align-items: center;
            justify-content: flex-end;
            color: var(--colors-ink-muted-48);
            font-size: .78rem;
            font-variant-numeric: tabular-nums;
        }
        .todo-meta { display: flex; flex-wrap: wrap; gap: .5rem; color: var(--colors-ink-muted-48); font-size: .82rem; }
        .todo-pill { padding: .15rem .5rem; border-radius: var(--rounded-pill); background: var(--colors-canvas-parchment); }
        .m14-radar-row { font-size: .85rem; line-height: 1.4; min-width: 0; overflow-wrap: anywhere; }
        .m14-radar-row .todo-row-text { display: inline; min-height: 0; }
        .m14-radar-meta { display: flex; flex-wrap: wrap; gap: .25rem; align-items: center; }
        .m14-radar-badge { font-size: .72rem; padding: 0 .3rem; border-radius: .35rem;
            background: var(--colors-canvas-parchment, #f5f5f7); }
        .m14-radar-source { background: #e8f6fa; color: #0e6b82; }
        .m14-radar-summary { opacity: .75; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
        @media (max-width: 720px) {
            [class*="st-key-todo-row-"] [data-testid="stButton"] button,
            [class*="st-key-todo-row-"] div[data-baseweb="input"],
            [class*="st-key-todo-row-"] div[data-baseweb="select"] > div { min-height: 44px; }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _date_value(value):
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        return None


def _compact_date_label(value):
    date_value = _date_value(value)
    if date_value:
        return date_value.strftime("%m-%d") if date_value.year == todo_db.today().year else date_value.isoformat()
    return str(value or "")


def _full_date_from_compact(value, fallback_year=None):
    text = str(value or "").strip()
    if not text:
        return ""
    if _date_value(text):
        return text
    normalized = text.replace("/", "-").replace(".", "-")
    year = fallback_year or todo_db.today().year
    try:
        return datetime.strptime(f"{year}-{normalized}", "%Y-%m-%d").date().isoformat()
    except ValueError:
        return ""


def _due_time_options(value=""):
    stored_value = str(value or "").strip()
    if stored_value and stored_value not in DUE_TIME_OPTIONS:
        return ["", stored_value, *DUE_TIME_OPTIONS[1:]]
    return DUE_TIME_OPTIONS


def _due_time_index(value, options):
    stored_value = str(value or "").strip()
    try:
        return options.index(stored_value)
    except ValueError:
        return 0


def _escape_html(value):
    return (
        str(value)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def change_calendar_month(offset):
    today = todo_db.today()
    current = st.session_state.get("todo_calendar_month", today.replace(day=1))
    st.session_state["todo_calendar_month"] = shift_month(current, offset) if offset else today.replace(day=1)


@st.cache_data(ttl=300, show_spinner=False, scope="session")
def load_month_events(month):
    """Read-only M14 schedule items for one month; None when the private ledger is unavailable."""
    try:
        from utils.m14_events import EventLedger
        ledger = EventLedger(secrets=st.secrets, environ=os.environ)
        page = ledger.list(start=month.isoformat(), end=shift_month(month, 1).isoformat(), limit=100)
    except Exception:
        return None
    return page["items"]


def render_todo_calendar(records, radar_records=()):
    today = todo_db.today()
    month = st.session_state.get("todo_calendar_month", today.replace(day=1))
    events = load_month_events(month)
    with st.container(border=True):
        with st.container(key="todo-calendar-navigation"):
            previous_year_col, previous_month_col, month_col, next_month_col, next_year_col = st.columns(
                [1, 1, 4, 1, 1], gap="small", vertical_alignment="center"
            )
            with previous_year_col:
                st.button("«", help="上一年", key="todo_calendar_previous_year",
                          on_click=change_calendar_month, args=(-12,),
                          disabled=month.year == 1, use_container_width=True)
            with previous_month_col:
                st.button("‹", help="上一月", key="todo_calendar_previous", on_click=change_calendar_month,
                          args=(-1,), disabled=month == date.min, use_container_width=True)
            with month_col:
                st.markdown(
                    f'<div class="todo-calendar-month-label" role="heading" aria-level="3">{month.year} 年 {month.month} 月</div>',
                    unsafe_allow_html=True,
                )
            with next_month_col:
                st.button("›", help="下一月", key="todo_calendar_next", on_click=change_calendar_month,
                          args=(1,), disabled=month == date(9999, 12, 1), use_container_width=True)
            with next_year_col:
                st.button("»", help="下一年", key="todo_calendar_next_year",
                          on_click=change_calendar_month, args=(12,),
                          disabled=month.year == 9999, use_container_width=True)
        caption = "按截止日期排列，点击简称展开详情；已完成任务显示中划线；绿色为与 iPhone 日历同步的 M14 日程。"
        if events is None:
            caption += " 日程暂时无法读取。"
        if radar_records:
            caption += " 青色为带截止日期的钉钉事项。"
        st.caption(caption)
        st.html(render_calendar_html(records, month, today=today, events=events or (), radar_records=radar_records))


def prepare_todo_edit(record_id):
    expected = st.session_state.get(f"todo_revision_{record_id}")
    remote_result = require_todo_remote_unchanged()
    if remote_result is None:
        return False
    record = next((r for r in todo_db.get_todos(view="all") if r["id"] == record_id), None)
    current = f"{record['uid']}:{record['updated_at']}" if record else None
    if not expected or current != expected or record.get("status") == "deleted":
        st.warning("这条待办已在其他入口变化，已刷新；请核对后再操作。")
        return False
    record["_sync_remote"] = remote_result
    return record


def save_todo_due_fields(record_id):
    record = prepare_todo_edit(record_id)
    if not record:
        return
    new_due_date = st.session_state.get(f"todo_due_date_{record_id}")
    new_due_time = st.session_state.get(f"todo_due_time_{record_id}")
    original_date = _date_value(record.get("due_date"))
    due_date_val = _full_date_from_compact(new_due_date, original_date.year if original_date else None)
    if str(new_due_date or "").strip() and not due_date_val:
        st.warning("截止日期无效，请填写 MM-DD 或 YYYY-MM-DD。")
        return
    due_time_val = str(new_due_time or "")
    todo_db.update_todo(record_id, due_date=due_date_val, due_time=due_time_val)
    remote_result = record["_sync_remote"]
    sync_todo_backup_to_github(expected_sha=remote_result["sha"], remote_result=remote_result)


def delete_todo_record(record_id):
    record = prepare_todo_edit(record_id)
    if not record:
        return
    todo_db.delete_todo(record_id)
    remote_result = record["_sync_remote"]
    sync_todo_backup_to_github(expected_sha=remote_result["sha"], remote_result=remote_result)


def toggle_todo_done(record_id, checkbox_key):
    record = prepare_todo_edit(record_id)
    if not record:
        return
    if st.session_state.get(checkbox_key):
        todo_db.complete_todo(record_id)
    else:
        todo_db.reopen_todo(record_id)
    remote_result = record["_sync_remote"]
    sync_todo_backup_to_github(expected_sha=remote_result["sha"], remote_result=remote_result)


def render_todo_record(record):
    # Refresh saved values when another device changes this record, preserving unsaved edits otherwise.
    revision_key = f"todo_revision_{record['id']}"
    revision = f"{record['uid']}:{record['updated_at']}"
    if st.session_state.get(revision_key) != revision:
        st.session_state[f"todo_due_date_{record['id']}"] = _compact_date_label(record.get("due_date"))
        st.session_state[f"todo_due_time_{record['id']}"] = str(record.get("due_time") or "")
        st.session_state[revision_key] = revision
    with st.container(key=f"todo-row-{record['id']}"):
        done = record.get("status") == "done"
        stored_due_date = _compact_date_label(record.get("due_date"))
        stored_due_time = str(record.get("due_time") or "")

        check_col, body_col, created_col, spacer_col, due_date_col, due_time_col, save_col, delete_col = st.columns(
            [0.25, 5, 0.75, 0.2, 1, 0.8, 0.35, 0.35],
            gap="small",
            vertical_alignment="center",
        )
        with check_col:
            checkbox_key = f"todo_done_{record['id']}_{record.get('status')}"
            st.checkbox(
                "完成",
                value=done,
                key=checkbox_key,
                label_visibility="collapsed",
                on_change=toggle_todo_done,
                args=(record["id"], checkbox_key),
            )

        with body_col:
            content_class = "todo-row-text done" if done else "todo-row-text"
            st.markdown(
                f"""<div class="{content_class}">{_escape_html(record.get('content', ''))}</div>""",
                unsafe_allow_html=True,
            )
        with created_col:
            st.markdown(
                f"""<div class="todo-date-inline">{_escape_html(_compact_date_label(record.get('record_date', '')))}</div>""",
                unsafe_allow_html=True,
            )
        with spacer_col:
            st.empty()
        with due_date_col:
            st.text_input(
                "截止日期",
                value=stored_due_date,
                key=f"todo_due_date_{record['id']}",
                label_visibility="collapsed",
            )
        with due_time_col:
            due_time_options = _due_time_options(stored_due_time)
            st.selectbox(
                "截止时间",
                options=due_time_options,
                index=_due_time_index(stored_due_time, due_time_options),
                key=f"todo_due_time_{record['id']}",
                label_visibility="collapsed",
            )
        with save_col:
            st.button(
                "✓",
                key=f"save_due_{record['id']}",
                help="保存截止日期/时间",
                use_container_width=True,
                on_click=save_todo_due_fields,
                args=(record["id"],),
            )
        with delete_col:
            st.button(
                "×",
                key=f"delete_todo_{record['id']}",
                help="删除这条待办",
                use_container_width=True,
                on_click=delete_todo_record,
                args=(record["id"],),
            )


def render_radar_login():
    password, proof = radar_session.credential(st.secrets)
    if not proof:
        return
    with st.form("m14_radar_login", clear_on_submit=True):
        supplied = st.text_input("独立访问密码", type="password")
        if st.form_submit_button("解锁"):
            if budget_auth.is_budget_password_valid(supplied, password):
                st.session_state["m38_auth"] = proof
                st.rerun()
            st.warning("密码不正确。")


def radar_page_link(label):
    if "pages/37_38_dingtalk_radar.py" in registered_page_paths():
        st.page_link("pages/37_38_dingtalk_radar.py", label=label)


@st.fragment(run_every="0.4s")
def _watch_radar_pending():
    state = st.session_state
    if not state.get("todo_authenticated") or not radar_session.is_authenticated(
        state, radar_session.credential(st.secrets)[1]
    ):
        st.rerun(scope="app")
    pending = state.get("m38_pending")
    if pending and pending[0].done():
        st.rerun(scope="app")
    if pending:
        st.caption("正在同步到私有云…")


def render_radar_status(counts, now):
    state = st.session_state
    status = state.get("m38_status")
    total, incoming, outgoing, dated = (
        counts.get(key, 0) for key in ("total_open", "incoming_open", "outgoing_open", "dated_open")
    )
    message = f"📡 钉钉待跟进 {total} 条（待我办 {incoming} · 等回复 {outgoing}，其中 {dated} 条带截止日）"
    if status and not state.get("m38_status_error"):
        stamp = radar.parse_shanghai_time(status["last_run_at"]).strftime("%H:%M")
        result = "✓" if status["status"] == "ok" else "失败"
        message += f" · 最近检查 {stamp} {result}"
    count_col, link_col = st.columns([4, 1], vertical_alignment="center")
    count_col.caption(message)
    with link_col:
        radar_page_link("管理 M38 / 看归档 →")

    errors = dict.fromkeys(state.get(key) for key in ("m38_document_error", "m38_status_error", "m38_write_error"))
    for error in errors:
        if error:
            st.warning(error)
    if not state.get("m38_status_error"):
        try:
            stale = radar.collector_is_stale(status, now, radar.load_config())
        except (OSError, ValueError, KeyError, TypeError):
            st.caption("📡 暂时无法核对钉钉采集器心跳。")
        else:
            if stale:
                st.warning("📡 钉钉采集器可能已停止")


def toggle_radar_item(item, checkbox_key):
    state = st.session_state
    # The status determines the displayed value, including after a rollback.
    restoring = item["status"] == "done"
    checked = state[checkbox_key]
    del state[checkbox_key]
    if checked == restoring or not state.get("todo_authenticated") or not radar_session.is_authenticated(
        state, radar_session.credential(st.secrets)[1]
    ):
        return
    at = datetime.now(radar.SHANGHAI_TZ)
    if restoring:
        mutate = lambda doc: radar.apply_user_restore(doc, item["id"], at, archived_item=None)
    else:
        mutate = lambda doc: radar.apply_user_close(doc, item["id"], at)
    verb = "已恢复" if restoring else "已了结"
    radar_session.submit_mutation(state, mutate, f"{verb}《{item['title']}》", secrets=st.secrets)


def render_radar_details(item, dated):
    with st.expander("对话摘录与详情" if dated else "依据与详情"):
        if item.get("timeline"):
            st.caption("最近进展")
            for entry in reversed(item["timeline"]):
                stamp = radar.format_display_time(entry["at"])
                st.text(f"{stamp}  {entry['note']}")
        if item.get("evidence"):
            st.caption("对话摘录")
            for entry in reversed(item["evidence"]):
                st.text(entry["quote"])
        if item.get("user_note"):
            st.caption("备注")
            st.text(item["user_note"])
        radar_page_link("去 M38 详情" if dated else "去 M38 详情/编辑")


def render_radar_item(item, *, dated=False):
    done = item["status"] == "done"
    section = "dated" if dated else "temp"
    checkbox_key = f"m14_radar_{section}_{item['id']}_{item['status']}"
    columns = st.columns([0.25, 6, 1.6] if dated else [0.25, 7.6], gap="small", vertical_alignment="center")
    columns[0].checkbox(
        "了结钉钉事项", value=done, key=checkbox_key, label_visibility="collapsed",
        disabled=bool(st.session_state.get("m38_pending")), on_change=toggle_radar_item, args=(item, checkbox_key),
    )
    direction = {"incoming": "待我办", "outgoing": "等回复", "mutual": "双向"}[item["direction"]]
    badges = [direction]
    for condition, label in (
        (done, "已了结"), (item.get("priority") == "urgent", "紧急"), (item.get("suspected_done"), "疑似可了结"),
        (item.get("reopened_at"), "重开"), (item.get("update_count"), f"更新×{item.get('update_count')}"),
    ):
        if condition:
            badges.append(label)
    badges_html = "".join(f'<span class="m14-radar-badge">{escape(label)}</span>' for label in badges)
    person = item.get("person") or "—"
    if item.get("source_type") == "group":
        person += f" [{item.get('conversation_name') or '群聊'}]"
    stamp = radar.format_display_time(item.get("closed_at") if done else item.get("last_event_at"))
    title = escape(item["title"])
    summary = escape(item.get("summary") or "")
    title_class = "todo-row-text done" if done else "todo-row-text"
    if dated:
        due = " ".join(part for part in (item["due_date"][5:], item["due_time"]) if part)
        columns[2].html(f'<div class="todo-date-inline">{escape(due)}</div>')
    with columns[1], st.container(gap="xxsmall"):
        st.html(
            '<div class="m14-radar-row"><div class="m14-radar-meta">'
            f'<span class="m14-radar-badge m14-radar-source">📡 钉钉</span>{badges_html}'
            f'<strong>{escape(person)}</strong><small>{escape(stamp)}</small></div>'
            f'<div class="{title_class}">{title}</div>'
            f'<div class="m14-radar-summary">{summary}</div></div>'
        )
        render_radar_details(item, dated)


def render_radar_temporary(items, keyword):
    title_col, filter_col = st.columns([2, 3], vertical_alignment="center")
    title_col.markdown(f"**📡 钉钉临时沟通（{len(items['temp_open'])} 条未了结）**")
    with filter_col:
        direction = st.pills(
            "沟通方向", ("全部", "待我办", "等回复", "疑似可了结"),
            default="全部", key="m14_radar_direction", label_visibility="collapsed",
        ) or "全部"
    if items["followup_alert_count"]:
        st.caption(f"⚠️ 有 {items['followup_alert_count']} 条已了结钉钉事项收到新追问，请前往 M38 处理")
    open_items = radar_bridge.filter_radar_items(items["temp_open"], keyword, direction)
    recent = radar_bridge.filter_radar_items(items["temp_recent_done"], keyword, direction)
    if not open_items:
        st.caption("没有匹配的临时沟通。")
    for item in open_items[:8]:
        render_radar_item(item)
    if rest := open_items[8:]:
        with st.expander(f"展开其余 {len(rest)} 条临时沟通"):
            for item in rest:
                render_radar_item(item)
    if recent:
        with st.expander("近期已了结临时沟通（最近 5 条）"):
            for item in recent:
                render_radar_item(item)


require_todo_auth()
apply_style()
refresh = st.button("刷新云端", key="todo_remote_refresh")
if refresh:
    radar_session.invalidate_cache(st.session_state)
refresh_todos_if_needed(refresh=refresh)

records_all = todo_db.get_todos(view="all")
radar_unlocked = radar_session.try_auto_unlock_from_budget(st.session_state, st.secrets)
radar_items = None
radar_dated = []
radar_has_temporary = False
if radar_unlocked:
    _, radar_toast, _ = radar_session.finish_write(st.session_state)
    if radar_toast:
        st.toast(radar_session.markdown_literal(radar_toast))
    radar_session.load_cloud(st.session_state, st.secrets)
    radar_now = datetime.now(radar.SHANGHAI_TZ)
    radar_doc = st.session_state.get("m38_document")
    if radar_doc is not None and not st.session_state.get("m38_document_error"):
        radar_items = radar_bridge.partition_radar_items(radar_doc, radar_now)
        radar_dated = radar_items["dated_open"] + radar_items["dated_done"]
        radar_has_temporary = any(radar_items[key] for key in ("temp_open", "temp_recent_done", "followup_alert_count"))

active_count = len([record for record in records_all if not record.get("is_archived")])
archived_count = len(
    [record for record in records_all if record.get("is_archived") and record.get("status") != "deleted"]
)

st.markdown(
    """
    <div>
      <div class="todo-title">✓ 待办清单</div>
      <div class="todo-subtitle">未完成在上，已完成在下；各组按截止时间倒序，无截止日期的放在组末。</div>
    </div>
    """,
    unsafe_allow_html=True,
)

metric_a, metric_b, metric_c = st.columns(3)
metric_a.metric("未完成", active_count)
metric_b.metric("已归档", archived_count)
metric_c.metric("全部记录", len(records_all))

if radar_unlocked:
    render_radar_status(radar_items["counts"] if radar_items else {}, radar_now)
    if st.session_state.get("m38_pending"):
        _watch_radar_pending()
render_todo_calendar(records_all, radar_bridge.to_calendar_radar_records(radar_dated))

if st.session_state.pop("todo_save_notice", None) == "synced":
    st.success("待办已保存并同步。")
if pending_todo_sync_sha():
    st.warning(st.session_state.get("todo_sync_error") or "当前环境有已保存、尚未同步的待办修改。")
    if st.button("重试同步", key="todo_retry_sync", help="仅同步已保存的修改，不会重复新增待办"):
        if sync_todo_backup_to_github():
            st.session_state["todo_save_notice"] = "synced"
            st.rerun()

with st.container(border=True):
    st.subheader("快速新增")
    if st.session_state.pop("todo_quick_add_saved", False):
        st.session_state["todo_quick_add_text"] = ""
    with st.form("todo_quick_add", clear_on_submit=False):
        todo_text = st.text_area("待办文本", placeholder="例如：明天下午3点前提交学院材料", height=96,
                                 key="todo_quick_add_text")
        parsed_due_date, parsed_due_time = todo_db.extract_due_fields(todo_text, todo_db.today())
        col_date, col_time, col_save = st.columns([1, 1, 1], vertical_alignment="bottom")
        with col_date:
            due_date = st.date_input("截止日期", value=_date_value(parsed_due_date))
        with col_time:
            quick_due_time_options = _due_time_options(parsed_due_time)
            due_time = st.selectbox(
                "截止时间",
                options=quick_due_time_options,
                index=_due_time_index(parsed_due_time, quick_due_time_options),
            )
        with col_save:
            submitted = st.form_submit_button("保存待办", type="primary", use_container_width=True)
        if submitted:
            try:
                add_todo_from_page(todo_text, due_date, due_time)
            except ValueError as exc:
                st.error(str(exc) or "请输入待办内容后再保存。")

with st.container(border=True):
    search_col, source_col = st.columns([3, 2], gap="medium", vertical_alignment="bottom")
    with search_col:
        keyword = st.text_input("搜索", placeholder="搜索内容、发布日期、截止日期或时间")
    source_filter = "全部"
    if radar_unlocked:
        with source_col:
            source_filter = st.radio(
                "来源", ("全部", "手工待办", "📡 钉钉"), horizontal=True,
                label_visibility="collapsed", key="m14_todo_source",
            )
        if radar_has_temporary and source_filter != "手工待办":
            render_radar_temporary(radar_items, keyword)
    else:
        render_radar_login()

    display_records = todo_db.get_todos(keyword=keyword, view="list")
    filtered_dated_radar = radar_bridge.filter_radar_items(radar_dated, keyword)
    entries = radar_bridge.merge_main_list_entries(display_records, filtered_dated_radar, source_filter=source_filter)

    if not entries:
        st.info("当前没有匹配的待办。")
    for entry in entries:
        if entry["kind"] == "manual":
            render_todo_record(entry["record"])
        else:
            render_radar_item(entry["item"], dated=True)
