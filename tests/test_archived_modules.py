import json
import re
from datetime import date
from pathlib import Path
from urllib.parse import quote

import pytest
from streamlit.testing.v1 import AppTest

from utils.ui_theme import ARCHIVE_PAGE, _load_homepage_tools


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "config" / "archived_modules.json"
CODES = {"M01", "M02", "M03", "M04", "M05", "M11", "M13", "M16", "M17", "M18", "M24", "M35"}
SNAPSHOT = "https://github.com/yaoy2/yao_1/tree/archive/retired-modules-2026-12/"


def test_archive_data_is_public_and_matches_the_module_registry():
    source = DATA.read_text(encoding="utf-8")
    entries = json.loads(source)
    tools = {tool["code"]: tool for tool in _load_homepage_tools() if tool["page"] == ARCHIVE_PAGE}
    assert set(tools) == {entry["code"] for entry in entries} == CODES
    assert len(entries) == len(CODES)
    assert "@" not in source
    assert not re.search(r"(?i)\b(?:sk-|ghp_|github_pat_|bearer\s+)[a-z0-9_-]{8,}", source)

    for entry in entries:
        tool = tools[entry["code"]]
        assert tool["blocked"] and tool["section"] == "archived"
        assert entry["title"] == tool["title"]
        assert entry["purpose"].endswith("。")
        start, end = map(date.fromisoformat, entry["active"].split(" → "))
        assert start.isoformat() == tool["created"].replace("_", "-")
        assert start <= end
        assert 3 <= len(entry["did"]) <= 5
        assert 2 <= len(entry["looked"]) <= 3
        assert isinstance(entry["size"], int) and entry["size"] > 0
        assert entry["files"].startswith("pages/") and entry["files"].endswith(".py")
        assert entry["snapshot_url"] == SNAPSHOT + quote(entry["files"])
        if entry.get("image"):
            image = ROOT / entry["image"]
            assert image.relative_to(ROOT).parts[0] in {"assets", "docs"}
            assert image.stat().st_size <= 60 * 1024


@pytest.mark.parametrize("selected", [None, "M35", "M24", "M11", "M99"])
def test_archive_page_renders_all_entries_and_expands_only_the_selected_one(selected):
    app = AppTest.from_file(str(ROOT / ARCHIVE_PAGE))
    if selected:
        app.query_params["m"] = selected
    app.run()

    assert not app.exception
    assert [button.label for button in app.button] == ["回到主页"]
    assert app.title[0].value == "已归档模块"
    assert {item.label.rsplit(" · ", 1)[-1] for item in app.expander} == CODES
    assert len(app.expander) == len(CODES)
    expanded = [item.label for item in app.expander if item.proto.expanded]
    if selected in CODES:
        assert expanded == [app.expander[0].label] == [f"展开查看 · {selected}"]
    else:
        assert not expanded
    assert all("查看当时的代码快照" in item.markdown[0].value for item in app.expander)


def test_homepage_archived_cards_and_flyout_link_to_each_entry():
    app = AppTest.from_file(str(ROOT / "hello.py"))
    app.query_params["section"] = "archived"
    app.run()

    assert not app.exception
    html = "\n".join(item.value for item in app.main.markdown)
    assert set(re.findall(r'href="archived_modules\?m=(M\d{2})"', html)) == CODES
    assert 'href="archived_modules"' not in html


def test_sidebar_uses_native_links_to_enter_archive_and_anchors_within_it():
    app = AppTest.from_file(str(ROOT / "hello.py"))
    app.switch_page("pages/project_overview.py").run()
    assert not app.exception
    assert not app.sidebar.expander[0].get("page_link")
    app.session_state["sidebar_archive"] = True
    app.run()
    links = [link.proto for link in app.sidebar.get("page_link") if link.proto.page == "archived_modules"]
    assert {link.query_string for link in links} == {f"m={code}" for code in CODES}
    assert all(link.page_script_hash and not link.external for link in links)

    app.switch_page(ARCHIVE_PAGE)
    app.query_params["m"] = "M24"
    app.run()
    assert not app.exception
    html = "\n".join(item.value for item in app.sidebar.markdown)
    assert 'href="archived_modules?m=M11"' in html
    assert not any(link.proto.page == "archived_modules" for link in app.sidebar.get("page_link"))
    assert app.expander[0].label == "展开查看 · M24" and app.expander[0].proto.expanded
