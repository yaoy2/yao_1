from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from utils.project_overview import filter_projects
from utils.ui_theme import _load_homepage_tools


def test_public_demo_works_without_a_local_index(tmp_path, monkeypatch):
    missing = tmp_path / "unconfigured"
    monkeypatch.setenv("DRIVE_FINDER_DATA_DIR", str(missing))
    entry, = filter_projects(_load_homepage_tools(), query="M36", section="个人")
    page = Path(__file__).resolve().parents[1] / entry["page"]
    with patch("sqlite3.connect", side_effect=AssertionError("Public demo opened a database")):
        app = AppTest.from_file(str(page)).run()
    assert not app.exception
    assert "M36" in app.title[0].value
    assert any("模拟" in heading.value for heading in app.subheader)
    commands = [item.value for item in app.code]
    assert any("drive_finder.py search" in line for line in commands)
    assert any("drive_finder.py refresh" in line for line in commands)
    assert not missing.exists()
