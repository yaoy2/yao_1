"""M38 stays its own board; one click turns a radar item into an ordinary M14 todo."""

from concurrent.futures import Future
from datetime import date, datetime, timedelta
from hashlib import sha256
from pathlib import Path
import shutil
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from streamlit.testing.v1 import AppTest

from tests.test_page_cloud_refresh import ContentsAPI
from tests.test_todo_chat import FakeGitHub, service as chat_service
from tests.test_todo_db import patched_todo_storage
from utils import dingtalk_radar as radar
from utils import dingtalk_radar_session as session
from utils import dingtalk_radar_sync as cloud
from utils import github_backup_sync, m14_dingtalk_bridge as bridge, todo_db


ROOT = Path(__file__).resolve().parents[1]
M14 = "pages/14_todos.py"
M38 = "pages/37_38_dingtalk_radar.py"
NOW = radar.parse_shanghai_time("2026-12-08T16:00:00+08:00")
SHA = "a" * 40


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


def test_m14_pages_do_not_read_the_radar():
    for path in (M14, "utils/todo_calendar.py"):
        source = (ROOT / path).read_text(encoding="utf-8")
        assert "dingtalk" not in source and "m38_" not in source and "radar" not in source


def test_content_is_one_line_with_its_source_and_the_request_id_is_stable():
    item = {"id": "x", "title": "收齐\n个人通讯费  报销材料", "person": "郭洋", "source_type": "direct",
            "conversation_name": "", "deadline": None, "reopened_at": None}
    assert bridge.m14_content(item) == "收齐 个人通讯费 报销材料（钉钉·郭洋）"
    group = {**item, "person": "", "source_type": "group", "conversation_name": "院务会"}
    assert bridge.m14_content(group) == "收齐 个人通讯费 报销材料（钉钉·院务会）"
    assert bridge.m14_content({**item, "person": "", "source_type": "manual"}) == "收齐 个人通讯费 报销材料（M38）"

    first = bridge.transfer_request_id(item)
    assert first == bridge.transfer_request_id(dict(item)) and len(first) == 36
    # A reopened item, a retitled item or a new deadline is a new request, not a replay.
    for change in ({"reopened_at": NOW.isoformat()}, {"title": "另一件事"}, {"deadline": "2026-12-18"}):
        assert bridge.transfer_request_id({**item, **change}) != first


def test_transfer_adds_one_todo_and_a_retry_does_not_add_again():
    remote = FakeGitHub()
    item = {"id": "due", "title": "确定学习统计表提交时限", "person": "张勇", "source_type": "direct",
            "conversation_name": "", "deadline": "2026-12-15T17:00:00+08:00", "reopened_at": None}
    first = bridge.transfer_to_m14(item, service=chat_service(remote))
    again = bridge.transfer_to_m14(item, service=chat_service(remote))
    assert (first["created"], again["created"], remote.writes) == (1, 0, 1)
    record = todo_db.parse_markdown_backup(remote.content)[0]
    assert (record["content"], record["due_date"], record["due_time"]) == (
        "确定学习统计表提交时限（钉钉·张勇）", "2026-12-15", "17:00")

    remote.conflict = True
    with pytest.raises(RuntimeError, match=f"^{bridge.TRANSFER_FAILED}："):
        bridge.transfer_to_m14({**item, "id": "other"}, service=chat_service(remote))
    broken = SimpleNamespace(add=Mock(side_effect=ConnectionError("socket detail")))
    with pytest.raises(RuntimeError, match=f"^{bridge.TRANSFER_FAILED}：暂时无法连接待办仓库。$"):
        bridge.transfer_to_m14(item, service=broken)


def test_failed_before_save_rolls_back_without_touching_the_radar(monkeypatch):
    doc = radar.apply_user_create_manual(radar.new_document(NOW), NOW, item_id="x", title="事项")
    write = Mock(side_effect=AssertionError("radar must not be written"))
    monkeypatch.setattr(cloud, "mutate_document", write)
    state = {"m38_document": doc, "m38_sha": SHA}
    message = f"{bridge.TRANSFER_FAILED}：示例"
    session.submit_mutation(state, lambda current: radar.apply_user_close(current, "x", NOW), "unused",
                            before_save=Mock(side_effect=RuntimeError(message)))
    assert state["m38_document"]["items"][0]["status"] == "done"
    state["m38_pending"][0].result(timeout=5)
    assert session.finish_write(state) == (True, None, message)
    assert state["m38_document"] is doc and state["m38_sha"] == SHA
    write.assert_not_called()


def test_close_note_is_recorded_on_the_timeline():
    doc = radar.apply_user_create_manual(radar.new_document(NOW), NOW, item_id="x", title="事项")
    closed = radar.apply_user_close(doc, "x", NOW, bridge.TRANSFER_NOTE)
    assert closed["items"][0]["timeline"][-1]["note"] == "转入 M14 待办"
    assert radar.apply_user_close(doc, "x", NOW)["items"][0]["timeline"][-1]["note"] == "手动了结"


def test_session_auth_and_helpers():
    shared = {"budget_password": "合成密码"}
    dedicated = {**shared, "dingtalk_radar_password": "独立密码"}
    proof = session.credential(shared, {})[1]
    assert proof == sha256("M38:合成密码".encode()).hexdigest()
    assert session.is_authenticated({"m38_auth": proof}, proof)
    assert not session.is_authenticated({"m38_auth": proof}, session.credential(dedicated, {})[1])
    assert not session.is_authenticated({"m38_auth": "非ASCII"}, proof)
    assert session.credential(shared, {"DINGTALK_RADAR_PASSWORD": "env"})[0] == "env"
    assert session.credential(dedicated, {"DINGTALK_RADAR_PASSWORD": "env"})[0] == "独立密码"
    state = {"todo_authenticated": True, "m38_auth": proof, "m38_document": {}, "m38_pending": object()}
    session.clear_session(state)
    assert state == {"todo_authenticated": True}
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
def pages(tmp_path, monkeypatch):
    # Both pages share one Streamlit session, as they do under hello.py.
    main = tmp_path / "hello.py"
    main.write_text("", encoding="utf-8")
    (tmp_path / "pages").mkdir()
    for page in (M14, M38):
        shutil.copyfile(ROOT / page, tmp_path / page)
    monkeypatch.setenv("STREAMLIT_CLOUD", "fixture")
    schedule = SimpleNamespace(list=lambda **_: {"items": []})
    monkeypatch.setitem(sys.modules, "utils.m14_events", SimpleNamespace(EventLedger=lambda **_: schedule))
    monkeypatch.setattr(cloud, "load_archive_month", Mock(side_effect=AssertionError("unexpected archive read")))
    stamp = datetime.now(radar.SHANGHAI_TZ).isoformat()
    heartbeat = {
        "machine_id": "fixture", "last_run_at": stamp, "last_success_at": stamp, "status": "ok",
        "consecutive_failures": 0, "validation_failure_count": 0, "last_watermark": None, "error_category": None,
    }
    monkeypatch.setattr(cloud, "load_status", Mock(return_value=cloud.result("ok", document=heartbeat)))
    with patched_todo_storage(tmp_path):
        todo_db.init_db()
        manual_id = todo_db.add_todo("手工待办", due_date="2026-12-12", due_time="17:00")
        api = ContentsAPI("todo_items_backup.md", todo_db.build_markdown_backup(todo_db.get_todos(view="all")))
        monkeypatch.setattr(github_backup_sync, "_session", lambda *_: api)
        app = AppTest.from_file(str(main), default_timeout=10)
        app.secrets.update({"budget_password": "budget-fixture", "GITHUB_BACKUP_TOKEN": "fake-token"})
        app.session_state["todo_authenticated"] = True
        app.session_state["todo_calendar_month"] = date(2026, 12, 1)
        yield app, api, manual_id


def finish(app):
    # With fakes the background save can already be collected during the click's own run.
    if "m38_pending" in app.session_state:
        app.session_state["m38_pending"][0].result(timeout=5)
        app.run()
    assert not app.exception and "m38_pending" not in app.session_state


def test_transfer_button_moves_one_item_and_m14_lists_only_manual_todos(pages, monkeypatch):
    app, api, manual_id = pages
    at = datetime.now(radar.SHANGHAI_TZ) - timedelta(minutes=1)
    doc = radar.apply_user_create_manual(radar.new_document(at), at, item_id="due", title="确定学习统计表提交时限",
                                         person="张勇", deadline="2026-12-15T17:00:00+08:00")
    doc = radar.apply_user_create_manual(doc, at, item_id="later", title="以后再说的钉钉事项")
    loaded = Mock(return_value=cloud.result("ok", document=doc, sha=SHA))
    monkeypatch.setattr(cloud, "load_document", loaded)
    replies = ["conflict", "ok"]

    def save(mutator, *, known_document, known_sha, secrets):
        if replies.pop(0) != "ok":
            return cloud.result("conflict")
        return cloud.result("ok", document=radar.validate_document(mutator(known_document)), sha="b" * 40)

    monkeypatch.setattr(cloud, "mutate_document", save)

    # M14 never reads or shows radar items, even when this browser has the radar unlocked.
    app.session_state["m38_auth"] = session.credential(app.secrets)[1]
    app.switch_page(M14).run()
    assert not app.exception and not app.error
    assert [box.key for box in app.checkbox] == [f"todo_done_{manual_id}_pending"]
    loaded.assert_not_called()

    app.switch_page(M38).run()
    assert not app.exception and not app.error
    assert sorted(button.key for button in app.button if (button.key or "").startswith("m38_to14_")) == [
        "m38_to14_due", "m38_to14_later",
    ]

    # The radar write fails after M14 already has the todo; the item stays open and says so.
    app.button(key="m38_to14_due").click().run()
    finish(app)
    assert len(todo_db.parse_markdown_backup(api.content)) == 2
    assert [item["status"] for item in app.session_state["m38_document"]["items"]] == ["open", "open"]
    assert any("已写入 M14，但雷达未能了结" in error.value for error in app.error)
    assert "todo_local_initialized" not in app.session_state

    # Clicking again closes the radar item without adding a second todo.
    writes_before = len(api.writes)
    app.button(key="m38_to14_due").click().run()
    finish(app)
    assert not app.error
    assert len(api.writes) == writes_before and len(todo_db.parse_markdown_backup(api.content)) == 2
    item = app.session_state["m38_document"]["items"][0]
    assert item["status"] == "done" and item["timeline"][-1]["note"] == bridge.TRANSFER_NOTE
    assert [button.key for button in app.button if (button.key or "").startswith("m38_to14_")] == ["m38_to14_later"]

    # M14 picks up the new todo from its ledger on the next visit, without 刷新云端.
    app.switch_page(M14).run()
    assert not app.exception and not app.error
    assert len([box for box in app.checkbox if box.key.startswith("todo_done_")]) == 2
    page_text = "\n".join(str(node.value) for node in app.markdown)
    assert "确定学习统计表提交时限（M38·张勇）" in page_text
    assert any("合并 1 条待办" in info.value for info in app.info)
    loaded.assert_called_once()
