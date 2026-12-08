"""Exercise the combined M14 view without a server or live repositories."""

import ast
from concurrent.futures import Future
from datetime import date, datetime, timedelta
from hashlib import sha256
from pathlib import Path
import shutil
import sys
from threading import Event, current_thread
from types import SimpleNamespace
from unittest.mock import Mock

from bs4 import BeautifulSoup
import pytest
from streamlit.testing.v1 import AppTest

from tests.test_page_cloud_refresh import ContentsAPI
from tests.test_todo_db import patched_todo_storage
from utils import dingtalk_radar as radar
from utils import dingtalk_radar_session as session
from utils import dingtalk_radar_sync as cloud
from utils import github_backup_sync, m14_dingtalk_bridge as bridge, todo_db
from utils.todo_calendar import render_calendar_html


ROOT = Path(__file__).resolve().parents[1]
M14 = "pages/14_todos.py"
M38 = "pages/37_38_dingtalk_radar.py"
NOW = radar.parse_shanghai_time("2026-12-08T16:00:00+08:00")
SHA = "a" * 40


def matter(item_id, **values):
    return {
        "id": item_id, "status": "open", "deadline": None, "direction": "incoming",
        "title": item_id, "last_event_at": NOW.isoformat(), **values,
    }


def ids(items):
    return [item["id"] for item in items]


@pytest.mark.parametrize(("value", "expected"), [
    (None, ("", "")), ("", ("", "")), ("  ", ("", "")),
    ("2026-12-08", ("2026-12-08", "")),
    ("2026-12-08T15:00:00+08:00", ("2026-12-08", "15:00")),
    ("2026-12-08T00:00:00+08:00", ("2026-12-08", "")),
    ("2026-12-08T17:30:00Z", ("2026-12-09", "01:30")),
    ("2026-02-30", ("", "")), ("2026-W50-2", ("", "")),
    ("本周内", ("", "")), (20261208, ("", "")),
])
def test_strict_deadline_parsing(value, expected):
    assert bridge.parse_radar_deadline(value) == expected


def test_partition_and_filter_use_real_deadlines_and_recent_active_document_only():
    source = [
        matter("with-date", deadline="2026-12-17", direction="mutual"),
        matter("exact-boundary", status="done", deadline="2026-12-08", closed_at=NOW - timedelta(days=14)),
        matter("old", status="done", deadline="2026-12-08", followup_alert=True,
               closed_at=NOW - timedelta(days=14, seconds=1)),
        matter("merged", status="merged", deadline="2026-12-08", followup_alert=True),
        matter("urgent", priority="urgent", direction="outgoing"),
        matter("bi", direction="mutual", last_event_at=NOW + timedelta(minutes=10), suspected_done=True),
        matter("in", title="2026-12-08 15:00 前提交", summary="截止日是明天", user_note="Straße"),
        matter("out", direction="outgoing", last_event_at=NOW + timedelta(minutes=20)),
        *(matter(f"done-{i}", status="done", closed_at=NOW - timedelta(days=i)) for i in range(7)),
    ]
    doc = {"items": source, "archived_tombstones": {"archived": {"deadline": "2026-12-08", "followup_alert": True}}}
    groups = bridge.partition_radar_items(doc, NOW)
    assert ids(groups["dated_open"]) == ["with-date"]
    assert ids(groups["dated_done"]) == ["exact-boundary"]
    assert ids(groups["temp_open"]) == ["urgent", "bi", "in", "out"]
    assert ids(groups["temp_recent_done"]) == [f"done-{i}" for i in range(5)]
    assert groups["followup_alert_count"] == 1
    assert groups["counts"] == {
        "total_open": 5, "dated_open": 1, "temp_open": 4, "incoming_open": 3,
        "outgoing_open": 2, "suspected_done_open": 1,
    }
    assert ids(bridge.filter_radar_items(groups["temp_open"], "STRASSE", "待我办")) == ["in"]
    assert ids(bridge.filter_radar_items(groups["temp_open"], direction_filter="等回复")) == ["urgent", "bi", "out"]
    assert ids(bridge.filter_radar_items(groups["temp_open"], direction_filter="疑似可了结")) == ["bi"]
    assert ids(bridge.filter_radar_items(groups["dated_open"], "12-17")) == ["with-date"]
    assert "due_date" not in source[0]


def test_merge_keeps_manual_sql_order_and_inserts_dated_rows_by_status_date_time():
    manual = [
        matter("m-late", due_date="2026-12-12", due_time="16:00"),
        matter("m-equal-1", due_date="2026-12-12", due_time="09:00"),
        matter("m-equal-2", due_date="2026-12-12", due_time="09:00"),
        matter("m-undated", due_date=None),
        matter("m-done", status="done", due_date="2026-12-30"),
        matter("m-done-undated", status="done", due_date=""),
    ]
    dated = [
        matter("r-done", status="done", due_date="2026-12-29", due_time=""),
        matter("r-tie-older", due_date="2026-12-12", due_time="12:00"),
        matter("r-tie-newer", due_date="2026-12-12", due_time="12:00", last_event_at=NOW + timedelta(minutes=1)),
        matter("r-later", due_date="2026-12-13", due_time=""),
        matter("r-earlier", due_date="2026-12-11", due_time=""),
    ]

    def merged_ids(rows):
        return [(row["record"] if row["kind"] == "manual" else row["item"])["id"] for row in rows]

    rows = bridge.merge_main_list_entries(manual, dated)
    assert merged_ids(rows) == [
        "r-later", "m-late", "r-tie-newer", "r-tie-older", "m-equal-1", "m-equal-2", "r-earlier",
        "m-undated", "m-done", "r-done", "m-done-undated",
    ]
    assert [row["record"] for row in rows if row["kind"] == "manual"] == manual
    assert merged_ids(bridge.merge_main_list_entries(manual, [])) == ids(manual)
    assert merged_ids(bridge.merge_main_list_entries(manual, dated, source_filter="手工待办")) == ids(manual)
    assert merged_ids(bridge.merge_main_list_entries(manual, dated, source_filter="📡 钉钉")) == [
        "r-later", "r-tie-newer", "r-tie-older", "r-earlier", "r-done",
    ]


def test_calendar_legacy_bytes_and_safe_radar_projection():
    manual = [
        {"content": "Done <original>", "due_date": "2026-12-08", "due_time": "11:00", "status": "done", "is_archived": True},
        {"content": "No date"},
    ]
    events = [{"title": "Synced event", "start": "2026-12-08T10:00:00+08:00"}]
    args = (manual, date(2026, 12, 1))
    options = {"today": date(2026, 12, 8), "events": events}
    original = render_calendar_html(*args, **options)
    # Fingerprint of this fixture rendered by the previous calendar implementation.
    assert sha256(original.encode()).hexdigest() == "9e8eff8ff57a52611307db9b2665e7756bc966c2636d980432ba51ecdf0531f8"
    assert render_calendar_html(*args, **options, radar_records=[]) == original

    unsafe = '<script>alert("fixture")</script>'
    projected = bridge.to_calendar_radar_records([
        matter("done", status="done", due_date="2026-12-08", due_time=unsafe, title=unsafe, person=unsafe,
               summary=unsafe, conversation_name=unsafe, source_type="group", user_note="excluded"),
        matter("undated", title="undated", due_date=""),
        matter("invalid", title="invalid", due_date="2026-02-30"),
    ])
    assert ids(projected) == ["done", "invalid"]
    assert "user_note" not in projected[0]
    rendered = render_calendar_html(*args, **options, radar_records=projected)
    document = BeautifulSoup(rendered, "html.parser")
    capsule = document.select_one('[data-date="2026-12-08"] .todo-calendar-radar.done')
    assert capsule.summary.s.get_text() == f"📡 {unsafe}"
    assert f"来源：钉钉（{unsafe} · {unsafe}）" in capsule.get_text()
    assert f"截止：2026-12-08 {unsafe}" in capsule.get_text()
    assert capsule.select_one(".todo-calendar-content").get_text() == f"{unsafe}\n{unsafe}"
    assert not document.select("script, .todo-calendar-undated .todo-calendar-radar")
    assert "invalid" not in document.get_text()


def test_session_auth_rotates_proof_and_clears_every_radar_key():
    state = {"todo_authenticated": True}
    shared = {"budget_password": "合成密码"}
    assert session.try_auto_unlock_from_budget(state, shared, {})
    assert state["m38_auth"] == sha256("M38:合成密码".encode()).hexdigest()
    state.update(m38_document={"items": []}, m38_pending=object(), m38_last_load=5, m38_months={})
    dedicated = {**shared, "dingtalk_radar_password": "独立密码"}
    assert not session.try_auto_unlock_from_budget(state, dedicated, {})
    assert state == {"todo_authenticated": True}
    assert not session.try_auto_unlock_from_budget(state, dedicated, {})
    assert not session.try_auto_unlock_from_budget({}, shared, {})
    assert session.credential(shared, {"DINGTALK_RADAR_PASSWORD": "env"})[0] == "env"
    assert session.credential(dedicated, {"DINGTALK_RADAR_PASSWORD": "env"})[0] == "独立密码"
    assert session.markdown_literal("[x](https://example.test)\n<value>") == r"\[x\]\(https://example.test\) \<value\>"


def test_session_load_uses_ttl_force_hot_reload_and_preserves_pending_document(monkeypatch):
    state = {}
    doc = {"items": []}
    status_loader = Mock(return_value=cloud.result("not_found", document=None))
    doc_loader = Mock(return_value=cloud.result("ok", document=doc, sha=SHA))
    hot = SimpleNamespace(SYNC_MODULE_VERSION=3, load_status=status_loader, load_document=doc_loader)
    stale = SimpleNamespace(SYNC_MODULE_VERSION=2)
    reload = Mock(return_value=hot)
    monkeypatch.setattr(session, "cloud", stale)
    monkeypatch.setattr(session.importlib, "reload", reload)
    session.load_cloud(state, {})
    reload.assert_called_once_with(stale)
    assert state["m38_document"] is doc and state["m38_sha"] == SHA
    session.load_cloud(state, {})
    doc_loader.assert_called_once()

    future = Future()
    state["m38_pending"] = (future, doc, SHA, "test")
    optimistic = {"items": [{"id": "optimistic"}]}
    state["m38_document"] = optimistic
    session.load_cloud(state, {}, force=True)
    assert status_loader.call_count == 2
    doc_loader.assert_called_once()
    assert state["m38_document"] is optimistic
    assert session.finish_write(state) == (False, None, None)
    session.invalidate_cache(state)
    assert "m38_last_load" not in state


def test_missing_radar_configuration_finishes_without_a_network_call(monkeypatch):
    monkeypatch.setattr(github_backup_sync, "get_backup_sync_config", lambda *_: {
        "enabled": False, "repo": cloud.PRIVATE_REPO, "branch": cloud.BRANCH,
    })
    open_repo = Mock(side_effect=AssertionError("unexpected network"))
    monkeypatch.setattr(github_backup_sync, "open_verified_private_repo", open_repo)
    state = {}
    session.load_cloud(state, {})
    assert state["m38_status_error"] == state["m38_document_error"] == cloud.MESSAGES["config_error"]
    assert "m38_document" not in state
    open_repo.assert_not_called()


@pytest.fixture
def page_app(tmp_path, monkeypatch):
    # Both pages use the same in-memory Streamlit session as they do under hello.py.
    main = tmp_path / "hello.py"
    main.write_text("", encoding="utf-8")
    (tmp_path / "pages").mkdir()
    for page in (M14, M38):
        shutil.copyfile(ROOT / page, tmp_path / page)
    monkeypatch.setenv("STREAMLIT_CLOUD", "fixture")
    schedule = SimpleNamespace(list=lambda **_: {"items": []})
    monkeypatch.setitem(sys.modules, "utils.m14_events", SimpleNamespace(EventLedger=lambda **_: schedule))
    monkeypatch.setattr(cloud, "load_archive_month", Mock(side_effect=AssertionError("unexpected archive read")))
    with patched_todo_storage(tmp_path):
        todo_db.init_db()
        ids_manual = [
            todo_db.add_todo("手工稍後", due_date="2026-12-12", due_time="17:00"),
            todo_db.add_todo("手工當天", due_date="2026-12-08", due_time="10:00"),
            todo_db.add_todo("手工無截止日"),
        ]
        api = ContentsAPI("todo_items_backup.md", todo_db.build_markdown_backup(todo_db.get_todos(view="all")))
        monkeypatch.setattr(github_backup_sync, "_session", lambda *_: api)
        app = AppTest.from_file(str(main), default_timeout=10)
        app.secrets.update({"budget_password": "budget-fixture", "GITHUB_BACKUP_TOKEN": "fake-token"})
        app.session_state["todo_authenticated"] = True
        app.session_state["todo_calendar_month"] = date(2026, 12, 1)
        yield app, api, ids_manual


def mock_cloud_read(monkeypatch, code, doc=None):
    loaded = Mock(return_value=cloud.result(code, document=doc, sha=SHA if doc else None))
    heartbeat = None
    if code == "ok":
        stamp = datetime.now(radar.SHANGHAI_TZ).isoformat()
        heartbeat = {
            "machine_id": "fixture", "last_run_at": stamp, "last_success_at": stamp, "status": "ok",
            "consecutive_failures": 0, "validation_failure_count": 0, "last_watermark": None, "error_category": None,
        }
    status = Mock(return_value=cloud.result(code, document=heartbeat))
    monkeypatch.setattr(cloud, "load_document", loaded)
    monkeypatch.setattr(cloud, "load_status", status)
    return loaded, status


def html_page(app):
    return "\n".join(node.proto.body for node in app.get("html"))


def item_key(item_id, status="open", section="dated"):
    return f"m14_radar_{section}_{item_id}_{status}"


def manual_keys(app):
    return [box.key for box in app.checkbox if box.key.startswith("todo_done_")]


@pytest.mark.parametrize("code", ["not_found", "network_error", "config_error"])
def test_manual_order_checkbox_and_save_survive_radar_read_outcomes(page_app, monkeypatch, code):
    app, api, ids_manual = page_app
    mock_cloud_read(monkeypatch, code)
    app.switch_page(M14).run()
    assert not app.exception and not app.error
    assert manual_keys(app) == [f"todo_done_{key}_pending" for key in ids_manual]
    assert [metric.value for metric in app.metric] == ["3", "0", "3"]
    assert not app.pills
    if code != "not_found":
        assert any(warning.value == cloud.MESSAGES[code] for warning in app.warning)

    far, near, none = ids_manual
    app.checkbox(key=f"todo_done_{far}_pending").check().run()
    assert not app.exception and not app.error
    assert manual_keys(app) == [f"todo_done_{near}_pending", f"todo_done_{none}_pending", f"todo_done_{far}_done"]
    app.text_input(key=f"todo_due_date_{none}").set_value("2026-12-19")
    app.button(key=f"save_due_{none}").click().run()
    assert not app.exception and not app.error
    assert manual_keys(app) == [f"todo_done_{none}_pending", f"todo_done_{near}_pending", f"todo_done_{far}_done"]
    assert len(api.writes) == 2
    assert todo_db.parse_markdown_backup(api.content) == todo_db.get_todos(view="all")


def test_independent_password_hides_document_until_unlock_and_refresh_reloads_both(page_app, monkeypatch):
    app, _, _ = page_app
    doc = radar.apply_user_create_manual(radar.new_document(NOW), NOW, item_id="secret", title="受保护雷达内容",
                                         person="独立密钥资料", deadline="2026-12-08")
    loaded, status = mock_cloud_read(monkeypatch, "ok", doc)
    app.secrets["dingtalk_radar_password"] = "dedicated-fixture"
    # Simulate a cached document left behind by a previous password.
    app.session_state["m38_auth"] = "invalid-proof"
    app.session_state["m38_document"] = doc
    app.switch_page(M14).run()
    assert not app.exception and not app.error
    assert "m38_document" not in app.session_state
    assert "受保护雷达内容" not in html_page(app)
    assert not any("钉钉" in caption.value for caption in app.caption)
    assert not app.radio and all(box.key.startswith("todo_done_") for box in app.checkbox)
    assert any(form.proto.form.form_id == "m14_radar_login" for form in app.get("form"))
    loaded.assert_not_called()
    status.assert_not_called()

    login = next(field for field in app.text_input if field.label == "独立访问密码")
    login.set_value("wrong")
    app.button(key="FormSubmitter:m14_radar_login-解锁").click().run()
    assert not app.exception and not app.error
    assert any(warning.value == "密码不正确。" for warning in app.warning)
    loaded.assert_not_called()
    next(field for field in app.text_input if field.label == "独立访问密码").set_value("dedicated-fixture")
    app.button(key="FormSubmitter:m14_radar_login-解锁").click().run()
    assert not app.exception and not app.error
    assert "受保护雷达内容" in html_page(app)
    assert app.checkbox(key=item_key("secret")).value is False
    assert any("最近检查 " in caption.value and "✓" in caption.value for caption in app.caption)
    assert any(link.proto.label == "管理 M38 / 看归档 →" for link in app.main.get("page_link"))
    loaded.assert_called_once()
    status.assert_called_once()

    app.run()
    loaded.assert_called_once()
    app.button(key="todo_remote_refresh").click().run()
    assert not app.exception and loaded.call_count == status.call_count == 2
    assert any(link.proto.label == "去 M38 详情" for link in app.main.get("page_link"))
    loaded.return_value = cloud.result("network_error")
    app.button(key="todo_remote_refresh").click().run()
    assert not app.exception and not app.error
    assert "受保护雷达内容" not in html_page(app)
    assert any(warning.value == cloud.MESSAGES["network_error"] for warning in app.warning)


def test_source_search_and_direction_filter_both_views_and_keep_calendar(page_app, monkeypatch):
    app, _, ids_manual = page_app
    doc = radar.new_document(NOW)
    for number in range(10):
        doc = radar.apply_user_create_manual(
            doc, NOW, item_id=f"temp-{number}", title=f"沟通 {number}",
            direction={0: "outgoing", 1: "mutual"}.get(number, "incoming"),
        )
    unsafe = "<script>fixture</script>"
    doc = radar.apply_user_create_manual(
        doc, NOW, item_id="due", title=unsafe, summary=unsafe, person=unsafe, deadline="2026-12-08",
    )
    doc = radar.apply_user_create_manual(doc, NOW, item_id="closed", title="近期已了结")
    doc = radar.apply_user_close(doc, "closed", NOW)
    next(item for item in doc["items"] if item["id"] == "closed").update(
        followup_alert=True, followup_alert_note="追问示例",
    )
    mock_cloud_read(monkeypatch, "ok", radar.validate_document(doc))
    monkeypatch.setattr(radar, "collector_is_stale", lambda *_: True)

    app.switch_page(M14).run()
    assert not app.exception and not app.error
    assert {element.label for element in app.expander} >= {
        "展开其余 2 条临时沟通", "依据与详情", "近期已了结临时沟通（最近 5 条）", "对话摘录与详情",
    }
    assert any("有 1 条已了结钉钉事项收到新追问" in caption.value for caption in app.caption)
    warnings = [warning.value for warning in app.warning]
    assert any("采集器可能已停止" in warning for warning in warnings), warnings
    assert "<script>" not in html_page(app)
    assert "&lt;script&gt;fixture&lt;/script&gt;" in html_page(app)

    app.pills(key="m14_radar_direction").set_value("等回复").run()
    assert [box.key for box in app.checkbox if box.key.startswith("m14_radar_temp_")] == [
        item_key("temp-1", section="temp"), item_key("temp-0", section="temp"),
    ]
    app.radio(key="m14_todo_source").set_value("📡 钉钉").run()
    assert not manual_keys(app)
    next(field for field in app.text_input if field.label == "搜索").set_value("2026-12-08").run()
    assert [box.key for box in app.checkbox] == [item_key("due")]
    next(field for field in app.text_input if field.label == "搜索").set_value("").run()
    app.radio(key="m14_todo_source").set_value("手工待办").run()
    assert [box.key for box in app.checkbox] == [f"todo_done_{key}_pending" for key in ids_manual]
    assert BeautifulSoup(html_page(app), "html.parser").select_one(".todo-calendar-radar")


def test_radar_cas_close_and_restore_cross_pages_with_pending_and_rollback(page_app, monkeypatch):
    app, api, ids_manual = page_app
    at = datetime.now(radar.SHANGHAI_TZ) - timedelta(minutes=1)
    doc = radar.apply_user_create_manual(radar.new_document(at), at, item_id="due", title="合成截止钉钉",
                                         deadline="2026-12-08T15:00:00+08:00", direction="mutual")
    doc = radar.apply_user_create_manual(doc, at, item_id="temp", title="合成临时钉钉", direction="outgoing")
    loaded, status = mock_cloud_read(monkeypatch, "ok", doc)
    close = Mock(wraps=radar.apply_user_close)
    restore = Mock(wraps=radar.apply_user_restore)
    monkeypatch.setattr(radar, "apply_user_close", close)
    monkeypatch.setattr(radar, "apply_user_restore", restore)
    release = Event()
    writes = []
    reply_code = "ok"

    def save(mutator, *, known_document, known_sha, secrets):
        writes.append((known_document, known_sha, current_thread().daemon))
        assert release.wait(5)
        if reply_code != "ok":
            return cloud.result(reply_code)
        return cloud.result("ok", document=radar.validate_document(mutator(known_document)), sha=f"{len(writes):040x}")

    monkeypatch.setattr(cloud, "mutate_document", save)
    app.switch_page(M14).run()
    assert not app.exception and not app.error
    assert app.session_state["m38_auth"] == session.credential(app.secrets)[1]
    assert not any(field.label == "独立访问密码" for field in app.text_input)
    assert [box.key for box in app.checkbox] == [
        item_key("temp", section="temp"), f"todo_done_{ids_manual[0]}_pending",
        item_key("due"), f"todo_done_{ids_manual[1]}_pending", f"todo_done_{ids_manual[2]}_pending",
    ]
    app.checkbox(key=item_key("due")).check().run()
    pending = app.session_state["m38_pending"][0]
    try:
        assert not app.exception and not pending.done()
        assert app.checkbox(key=item_key("temp", section="temp")).proto.disabled
        assert app.checkbox(key=item_key("due", "done")).proto.disabled
        assert BeautifulSoup(html_page(app), "html.parser").select_one(".todo-calendar-radar.done s")
        held = {"m38_pending": app.session_state["m38_pending"]}
        ignored = Mock()
        session.submit_mutation(held, ignored, "unused")
        ignored.assert_not_called()
    finally:
        release.set()
    pending.result(timeout=5)
    assert writes == [(doc, SHA, True)]

    app.switch_page(M38).run()
    assert not app.exception and not app.error
    assert app.session_state["m38_sha"] == "1".zfill(40)
    assert "m38_pending" not in app.session_state
    assert loaded.call_count == status.call_count == 1
    assert any(link.proto.label == "前往 M14 待办清单 →" for link in app.main.get("page_link"))
    assert close.call_count == 2

    app.switch_page(M14).run()
    confirmed = app.session_state["m38_document"]
    release.clear()
    reply_code = "network_error"
    app.checkbox(key=item_key("due", "done")).uncheck().run()
    pending = app.session_state["m38_pending"][0]
    release.set()
    pending.result(timeout=5)
    app.run()
    assert not app.exception and not app.error
    assert app.session_state["m38_document"] == confirmed
    assert app.session_state["m38_sha"] == "1".zfill(40)
    assert app.checkbox(key=item_key("due", "done")).value
    assert any(warning.value == cloud.MESSAGES["network_error"] for warning in app.warning)

    reply_code = "ok"
    app.checkbox(key=item_key("due", "done")).uncheck().run()
    if "m38_pending" in app.session_state:
        app.session_state["m38_pending"][0].result(timeout=5)
        app.run()
    assert not app.exception and not app.error
    assert app.checkbox(key=item_key("due")).value is False
    assert not BeautifulSoup(html_page(app), "html.parser").select_one(".todo-calendar-radar.done")
    assert app.session_state["m38_sha"] == "3".zfill(40)
    assert writes[1:] == [(confirmed, "1".zfill(40), True)] * 2
    assert all(call.args[1] == "due" and call.kwargs == {"archived_item": None} for call in restore.call_args_list)
    assert restore.call_count == 3 and api.writes == []

    app.switch_page(M38).run()
    app.button(key="m38_round_temp_").click().run()
    if "m38_pending" in app.session_state:
        app.session_state["m38_pending"][0].result(timeout=5)
    app.switch_page(M14).run()
    assert not app.exception and not app.error
    assert app.checkbox(key=item_key("temp", "done", "temp")).value
    assert app.session_state["m38_sha"] == "4".zfill(40)
    assert loaded.call_count == status.call_count == 1


def test_no_radar_cache_decorators_or_collector_entry_in_m14():
    for path in (M14, M38, "utils/dingtalk_radar_session.py", "utils/m14_dingtalk_bridge.py"):
        tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
        cached = [
            node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)
            if any("st.cache_data" in ast.unparse(decorator) for decorator in node.decorator_list)
        ]
        assert cached == (["load_month_events"] if path == M14 else [])
    m14 = (ROOT / M14).read_text(encoding="utf-8")
    assert "from pages" not in m14 and "from scripts" not in m14 and "import subprocess" not in m14
    bridge_source = (ROOT / "utils/m14_dingtalk_bridge.py").read_text(encoding="utf-8")
    functions = {node.name: node for node in ast.parse(bridge_source).body if isinstance(node, ast.FunctionDef)}
    assert "extract_due_fields" not in bridge_source
    for name in ("parse_radar_deadline", "partition_radar_items"):
        literals = {node.value for node in ast.walk(functions[name]) if isinstance(node, ast.Constant)}
        assert literals.isdisjoint({"title", "summary"})
