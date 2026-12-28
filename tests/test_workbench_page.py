from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import Mock

from streamlit.testing.v1 import AppTest

from tests.test_collection_ledger import make_document, make_item, stamp
from utils import collection_ledger as ledger
from utils import collection_ledger_sync as cloud
from utils import todo_chat

PAGE = Path(__file__).resolve().parents[1] / "pages" / "39_40_workbench.py"


def open_page(monkeypatch, document, todos=(), ledger_ok=True):
    monkeypatch.setenv("WORKBENCH_PASSWORD", "test-only")
    result = {"ok": True, "document": document, "sha": "a" * 40} if ledger_ok else {"ok": False, "message": "台账没读到"}
    monkeypatch.setattr(cloud, "load_document", Mock(return_value=result))
    monkeypatch.setattr(todo_chat.TodoChatService, "list", lambda self, **_options: {"items": list(todos)})
    app = AppTest.from_file(str(PAGE), default_timeout=30).run()
    app.text_input[0].set_value("test-only")
    app.button[-1].click().run()
    assert not app.exception
    return app


def html(app):
    return "".join(element.proto.body for element in app.get("html"))


def test_page_shows_missing_people_urge_text_and_todos(monkeypatch):
    today = datetime.now(ledger.BEIJING).date()
    item = make_item(deadline=today.isoformat(), checked_at=stamp(minutes=5), targets=[
        ledger.new_target("甲一", "一系"), ledger.new_target("乙二", "二系", status=ledger.DONE, source="钉钉"),
        ledger.new_target("丙三", "二系", status=ledger.CHECK, note="附件 <打不开>")])
    app = open_page(monkeypatch, make_document(item), [
        {"content": "交报告", "due_date": (today + timedelta(days=1)).isoformat(), "due_time": "17:00"},
        {"content": "以后再说", "due_date": "", "due_time": ""}])
    assert [tab.label for tab in app.tabs] == ["今天", "收件", "催办", "待办"]
    assert [metric.value for metric in app.metric] == ["1", "1", "1", "1"]
    body = html(app)
    assert "甲一" in body and "今天截止" in body and "&lt;打不开&gt;" in body and "<打不开>" not in body
    assert len(app.code) == 1 and "甲一老师您好" in app.code[0].value and "丙三" not in app.code[0].value


def test_stale_check_is_called_out_before_urging(monkeypatch):
    app = open_page(monkeypatch, make_document(make_item(checked_at=stamp(hours=40))))
    assert "已超过一天没有更新" in html(app)
    assert any("催之前请先核对" in warning.value for warning in app.warning)


def test_external_reference_date_is_visible_without_due_badge_or_urge(monkeypatch):
    today = datetime.now(ledger.BEIJING).date()
    item = make_item(how=ledger.TRACK_ONLY, deadline=today.isoformat(), checked_at=stamp(minutes=5))
    app = open_page(monkeypatch, make_document(item))
    assert [metric.value for metric in app.metric][:2] == ["0", "0"]
    body = html(app)
    assert "甲一" in body and "核对进度，不催办" in body
    assert "今天截止" not in body and not app.code


def test_unreadable_ledger_never_looks_like_everything_arrived(monkeypatch):
    app = open_page(monkeypatch, None, ledger_ok=False)
    assert any("台账没读到" in warning.value for warning in app.warning)
    assert not app.metric and not app.success and not app.info
