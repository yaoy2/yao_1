"""Run the three pages with isolated files and a simulated Contents API."""

import base64
import hashlib
import shutil
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from tests.test_github_backup_sync import FakeResponse
from utils import budget_db, dingtalk_radar_sync, github_backup_sync, todo_db, web_memo_db


ROOT = Path(__file__).resolve().parents[1]
PAGES = [
    ("03_10_memos.py", web_memo_db, "memo", "内容", "只保存"),
    ("05_8_budget.py", budget_db, "budget", "金额（元）", "💾 保存记录"),
    ("14_todos.py", todo_db, "todo", "待办文本", "保存待办"),
]


class ContentsAPI:
    def __init__(self, filename, content):
        self.filename = filename
        self.content = content
        self.sha = "initial-sha"
        self.reads = []
        self.writes = []

    def get(self, url, **kwargs):
        self.reads.append(url.rsplit("/", 1)[-1])
        if self.reads[-1] != self.filename:
            return FakeResponse(404)
        return FakeResponse(200, {"sha": self.sha, "content": base64.b64encode(self.content.encode()).decode()})

    def put(self, url, *, json, **kwargs):
        self.writes.append(json["sha"])
        assert url.endswith("/" + self.filename)
        if json["sha"] != self.sha:
            return FakeResponse(409)
        self.content = base64.b64decode(json["content"]).decode()
        self.sha = hashlib.sha256(self.content.encode()).hexdigest()
        return FakeResponse(200, {"content": {"sha": self.sha}})


@pytest.fixture(params=PAGES, ids=["memos", "budget", "todos"])
def page_session(request, tmp_path, monkeypatch):
    filename, db, prefix, field, label = request.param
    page = tmp_path / "pages" / filename
    page.parent.mkdir()
    shutil.copyfile(ROOT / "pages" / filename, page)
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    for key in ("DB_PATH", "BACKUP_MD_PATH", "BACKUP_XLSX_PATH", "PALETTES_PATH"):
        if hasattr(db, key):
            monkeypatch.setattr(db, key, str(data_dir / Path(getattr(db, key)).name))
    api = ContentsAPI(Path(db.BACKUP_MD_PATH).name, db.build_markdown_backup([]))
    monkeypatch.setattr(github_backup_sync, "_session", lambda *_: api)
    if prefix == "todo":
        # This API fixture models only the manual ledger.
        for name in ("load_status", "load_document"):
            monkeypatch.setattr(dingtalk_radar_sync, name, lambda **_: dingtalk_radar_sync.result("config_error"))
    app = AppTest.from_file(str(page), default_timeout=15)
    app.secrets["GITHUB_BACKUP_TOKEN"] = "test-token"
    app.secrets["budget_password"] = "test-password"
    if prefix in {"budget", "todo"}:
        app.session_state[f"{prefix}_authenticated"] = True
    app.run()
    assert not app.exception
    assert not app.error
    assert api.reads.count(api.filename) == 1
    return app, api, db, prefix, field, label, data_dir


def submit_record(app, prefix, field, label, value):
    fields = app.text_input if prefix == "budget" else app.text_area
    next(widget for widget in fields if widget.label == field).input(value)
    next(button for button in app.button if button.label == label).click().run()
    assert not app.exception


def test_refresh_is_explicit_and_consecutive_saves_advance_the_baseline(page_session):
    app, api, db, prefix, field, label, _ = page_session
    api.reads.clear()
    app.run().run()
    assert not app.exception
    assert api.reads == []

    submit_record(app, prefix, field, label, "10" if prefix == "budget" else "第一次录入")
    first_sha = api.sha
    submit_record(app, prefix, field, label, "20" if prefix == "budget" else "第二次录入")
    assert not app.error
    assert api.reads == [api.filename] * 2
    assert api.writes == ["initial-sha", first_sha]
    assert len(db.parse_markdown_backup(api.content)) == 2
    if prefix in {"memo", "budget"}:
        downloads = app.get("download_button")
        assert len(downloads) == (1 if prefix == "memo" else 2)
        assert all(item.proto.deferred_file_id and item.proto.ignore_rerun for item in downloads)
    baseline = github_backup_sync.get_local_sync_baseline(db.BACKUP_MD_PATH, f"data/{api.filename}")
    assert baseline["sha"] == api.sha
    assert baseline["content"] == api.content

    api.sha = "other-session-sha"
    saved_database = Path(db.DB_PATH).read_bytes()
    submit_record(app, prefix, field, label, "30" if prefix == "budget" else "冲突录入")
    assert Path(db.DB_PATH).read_bytes() == saved_database
    assert api.writes == ["initial-sha", first_sha]
    assert any("本次未修改本地记录" in message.value for message in [*app.warning, *app.error])

    api.reads.clear()
    app.button(key=f"{prefix}_remote_refresh").click().run()
    assert not app.exception
    assert api.reads == [api.filename]
    assert not app.error
