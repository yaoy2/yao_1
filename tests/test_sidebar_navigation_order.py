import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest

from utils import ui_theme
from utils.ui_theme import _get_sidebar_tools, _load_homepage_tools


ROOT = Path(__file__).resolve().parents[1]


def test_navigation_cache_refreshes_when_homepage_changes(tmp_path, monkeypatch):
    monkeypatch.setattr(ui_theme, "__file__", str(tmp_path / "utils" / "ui_theme.py"))
    homepage = tmp_path / "hello.py"
    homepage.write_text('TOOLS = [{"title": "First", "code": "M01"}]', encoding="utf-8")
    ui_theme._parse_homepage_tools.cache_clear()
    with patch.object(ui_theme.ast, "parse", wraps=ui_theme.ast.parse) as parse:
        first = _load_homepage_tools()
        first[0]["title"] = "Local edit"
        assert _load_homepage_tools()[0]["title"] == "First"
        assert parse.call_count == 1
        homepage.write_text('TOOLS = [{"title": "Second title", "code": "M02"}]', encoding="utf-8")
        assert _load_homepage_tools()[0]["code"] == "M02"
        assert parse.call_count == 2


def test_sidebar_pins_frequent_tools_before_other_modules():
    tools = _get_sidebar_tools(_load_homepage_tools())
    codes = [tool["code"] for tool in tools]
    assert codes[:4] == ["M15", "M14", "M08", "M06"]
    assert codes[4:24] == ["M40", "M39", "M38", "M37", "M36", "M34", "M33", "M32", "M31", "M30", "M29", "M28", "M27", "M26", "M25", "M23", "M22", "M21", "M20", "M19"]
    assert tools[4]["page"] == "pages/39_40_workbench.py"
    assert tools[4]["section"] == "行政" and tools[4]["locked"] is True
    assert tools[5]["page"] == "pages/38_39_pubg_vault.py"
    assert tools[5]["section"] == "个人" and "locked" not in tools[5]
    assert tools[6]["page"] == "pages/37_38_dingtalk_radar.py"
    assert tools[6]["section"] == "行政" and tools[6]["locked"] is True
    assert tools[codes.index("M37")]["page"] == "pages/36_37_mac_buyer.py"
    assert tools[codes.index("M37")]["section"] == "个人"
    assert "locked" not in tools[codes.index("M37")]
    assert tools[codes.index("M36")]["page"] == "pages/35_36_drive_finder.py"
    assert tools[codes.index("M35")]["page"] == "pages/archived_modules.py"
    assert tools[codes.index("M35")]["blocked"] is True
    assert tools[codes.index("M35")]["section"] == "archived"
    assert tools[codes.index("M34")]["page"] == "pages/33_34_work_guides.py"
    assert tools[codes.index("M34")]["locked"] is True
    assert tools[codes.index("M33")]["page"] == "pages/32_33_chinese_history.py"
    assert tools[codes.index("M33")]["section"] == "个人"
    assert tools[codes.index("M32")]["page"] == "pages/31_32_nihaixia_knowledge.py"
    assert tools[codes.index("M32")]["locked"] is True
    assert tools[codes.index("M31")]["page"] == "pages/30_31_qq_archive.py"
    assert tools[codes.index("M31")]["section"] == "行政"
    assert tools[codes.index("M30")]["page"] == "pages/29_30_title_review.py"
    assert tools[codes.index("M30")]["section"] == "行政"
    assert tools[codes.index("M29")]["page"] == "pages/28_29_life_decision_guide.py"
    assert tools[codes.index("M29")]["section"] == "个人"
    assert tools[codes.index("M28")]["page"] == "pages/27_28_newspaper.py"
    assert tools[codes.index("M28")]["section"] == "个人"
    assert tools[codes.index("M27")]["page"] == "pages/26_27_ai_discussion_room.py"
    assert tools[codes.index("M27")]["section"] == "个人"
    assert codes[-11:] == ["M35", "M24", "M18", "M17", "M16", "M11", "M05", "M04", "M03", "M02", "M01"]
    assert tools[codes.index("M24")]["blocked"] is True
    assert tools[codes.index("M16")]["blocked"] is True
    assert tools[codes.index("M17")]["blocked"] is True
    assert tools[codes.index("M20")].get("blocked", False) is False
    assert tools[codes.index("M20")]["section"] == "行政"
    assert tools[codes.index("M11")]["blocked"] is True
    assert tools[codes.index("M13")]["section"] == "个人"
    assert tools[codes.index("M13")]["locked"] is True


class _FakeSidebar:
    def __init__(self):
        self.markdown_calls = []

    def markdown(self, body, **kwargs):
        self.markdown_calls.append((body, kwargs))


class _FakeContainer:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False


class _FakeStreamlit:
    def __init__(self):
        self.sidebar = _FakeSidebar()
        self.markdown_calls = []
        self.container_calls = []
        self.button_calls = []
        self.switch_page_calls = []

    def markdown(self, body, **kwargs):
        self.markdown_calls.append((body, kwargs))

    def container(self, *, key, **kwargs):
        self.container_calls.append((key, kwargs))
        return _FakeContainer()

    def button(self, label, **kwargs):
        self.button_calls.append((label, kwargs))
        return True

    def switch_page(self, page):
        self.switch_page_calls.append(page)


@pytest.mark.parametrize("code, title", [
    ("M11", "Recorder_笔记"),
    ("M16", "旧版报告评分与成绩联动"),
    ("M17", "教学评分工作台"),
])
def test_retired_tool_shows_cross_to_right_of_title_without_lock(monkeypatch, code, title):
    fake_st = _FakeStreamlit()
    monkeypatch.setattr(ui_theme, "st", fake_st)

    ui_theme.render_sidebar_nav()

    assert len(fake_st.sidebar.markdown_calls) == 1
    nav_body, _kwargs = fake_st.sidebar.markdown_calls[0]
    retired_link = re.search(
        rf'<a class="custom-nav-item[^"]*"[^>]*title="{re.escape(code)} · {re.escape(title)}">.*?</a>',
        nav_body,
        re.DOTALL,
    ).group(0)
    assert f'<span class="custom-nav-label">{title}</span>' in retired_link
    assert '<span class="custom-nav-marks" title="已停用" aria-label="已停用">×</span>' in retired_link
    assert retired_link.index(f"{title}</span>") < retired_link.index("×")
    assert retired_link.count("×") == 1
    assert "🔒" not in retired_link
    assert "is-locked" not in retired_link and "需密码" not in retired_link
    assert f'href="archived_modules?m={code}"' in retired_link


def test_home_link_uses_streamlit_homepage_route(monkeypatch):
    fake_st = _FakeStreamlit()
    monkeypatch.setattr(ui_theme, "st", fake_st)
    monkeypatch.setattr(ui_theme, "_load_homepage_tools", lambda: [])
    monkeypatch.setattr(ui_theme, "get_script_run_ctx", lambda **kwargs: None)

    ui_theme.render_home_link()

    assert fake_st.container_calls == [("home-link-fixed", {"horizontal": True, "vertical_alignment": "center"})]
    assert fake_st.button_calls == [
        (
            "回到主页",
            {
                "width": "content",
            },
        )
    ]
    assert fake_st.switch_page_calls == ["hello.py"]
    css = "\n".join(body for body, _kwargs in fake_st.markdown_calls)
    assert ".st-key-home-link-fixed" in css
    assert 'href="/"' not in css
    assert '<div class="page-breadcrumb" aria-label="当前位置">YaoYao</div>' in css


def test_sidebar_matches_homepage_warm_editorial_tokens(monkeypatch):
    fake_st = _FakeStreamlit()
    monkeypatch.setattr(ui_theme, "st", fake_st)
    monkeypatch.setattr(
        ui_theme,
        "_load_homepage_tools",
        lambda: [
            {
                "title": "示例工具",
                "code": "M21",
                "tag": "视觉资产",
                "page": "pages/20_21_awesome_design_md.py",
            }
        ],
    )

    ui_theme.render_sidebar_nav()

    assert len(fake_st.sidebar.markdown_calls) == 1
    nav_body, nav_kwargs = fake_st.sidebar.markdown_calls[0]
    assert nav_kwargs == {"unsafe_allow_html": True}
    assert "custom-nav-brand-mark" in nav_body
    assert "示例工具" in nav_body

    css = "\n".join(body for body, _kwargs in fake_st.markdown_calls)
    assert '[data-testid="stSidebar"] .custom-nav-item' in css
    assert '--font-text: "PingFang SC", "Inter"' in css
    assert 'font-family: var(--font-text)' in css
    for token in ("#b84a27", "#faf8f4", "#f2eee6", "#1f1b18", "#6f665b", "#9b2242"):
        assert token in css
    assert "SimSun" not in css
    assert "rgba(57, 223, 247" not in css
    assert "!important" in css


@pytest.mark.parametrize(("script", "params", "section", "code", "title"), [
    ("14_todos.py", {}, "行政", "M14", "待办清单"),
    ("00_13_llm_budget.py", {}, "个人", "M13", "LLM 余额管理"),
    ("archived_modules.py", {"m": "M17"}, "已归档", "M17", "教学评分工作台"),
    ("archived_modules.py", {"m": "missing"}, "已归档", "", "已归档模块"),
    ("project_overview.py", {}, "导航", "索引", "项目总览"),
])
def test_breadcrumb_matches_page_metadata(tmp_path, monkeypatch, script, params, section, code, title):
    fake_st = _FakeStreamlit()
    fake_st.query_params = params
    context = SimpleNamespace(
        page_script_hash="active",
        pages_manager=SimpleNamespace(get_pages=lambda: {
            "active": {"script_path": str(tmp_path / "pages" / script), "url_pathname": script[:-3]},
        }),
    )
    monkeypatch.setattr(ui_theme, "st", fake_st)
    monkeypatch.setattr(ui_theme, "get_script_run_ctx", lambda **kwargs: context)

    ui_theme.render_home_link(include_sidebar=False)

    crumb = fake_st.markdown_calls[-1][0]
    assert all(label in crumb for label in ("YaoYao", section, code, title))
    assert ('class="breadcrumb-code"' in crumb) == bool(code)
    assert "<a " not in crumb and "href=" not in crumb


def test_fallback_groups_are_compact_and_query_free(monkeypatch, tmp_path):
    fake_st = _FakeStreamlit()
    script = tmp_path / "pages" / "archived_modules.py"
    context = SimpleNamespace(
        page_script_hash="active",
        pages_manager=SimpleNamespace(get_pages=lambda: {"active": {"script_path": str(script)}}),
    )
    monkeypatch.setattr(ui_theme, "st", fake_st)
    monkeypatch.setattr(ui_theme, "get_script_run_ctx", lambda **kwargs: context)

    ui_theme.render_sidebar_nav()

    [(html, _)] = fake_st.sidebar.markdown_calls
    headings = ["项目总览", ">置顶常用<", ">行政<", ">个人<", ">已归档 (11)<"]
    assert [html.index(label) for label in headings] == sorted(html.index(label) for label in headings)
    assert '<details class="custom-nav-archive">' in html
    before_archive, archive = html.split('<details class="custom-nav-archive">')
    assert before_archive.count('title="M14 · ') == 1
    assert before_archive.count('href="13_llm_budget"') == 1
    assert archive.count('href="archived_modules?m=') == 11
    assert html.count("YaoYao 工具箱") == 1
    assert "v1.0.0 · 2026-12-10" in html


def _sidebar_codes(block):
    return [link.proto.label.split("`")[1] for link in block.get("page_link")]


def test_registered_sidebar_groups_and_filter_render_flat_matches():
    app = AppTest.from_file(str(ROOT / "hello.py"), default_timeout=10).run()
    app.switch_page("pages/22_23_docker_monitor.py").run()
    assert not app.exception
    assert [item.value for item in app.sidebar.markdown if "custom-nav-section" in item.value] == [
        f'<div class="custom-nav-section">{label}</div>' for label in ("置顶常用", "行政", "个人")
    ]
    assert _sidebar_codes(app.sidebar)[:12] == [
        "索引", "M15", "M14", "M08", "M06", "M40", "M38", "M34", "M31", "M30", "M25", "M20",
    ]
    (archived,) = app.sidebar.expander
    assert archived.label == "已归档 (11)" and not archived.proto.expanded
    assert not _sidebar_codes(archived)
    app.session_state["sidebar_archive"] = True
    app.run()
    assert _sidebar_codes(app.sidebar.expander[0]) == [
        "M35", "M24", "M18", "M17", "M16", "M11", "M05", "M04", "M03", "M02", "M01",
    ]

    for query, expected in (
        (" m17 ", ["M17"]), ("教学评分工作台", ["M17"]), ("已停用", ["M35", "M17", "M16", "M11"]),
        ("m20  月报", ["M20"]), ("需密码 待办 M14", ["M14"]), ("已暂停", ["M28"]),
        ("需密码 OpenAI M13", ["M13"]),
    ):
        app.sidebar.text_input(key="sidebar_nav_filter").set_value(query).run()
        assert not app.exception
        assert not app.sidebar.expander
        assert _sidebar_codes(app.sidebar) == ["索引", *expected]
        assert not any("custom-nav-section" in element.value for element in app.sidebar.markdown)

    app.sidebar.text_input(key="sidebar_nav_filter").set_value("unmatched-filter").run()
    assert _sidebar_codes(app.sidebar) == ["索引"]
    assert any("没有匹配的模块" in item.value for item in app.sidebar.caption)

    app.switch_page("pages/project_overview.py").run()
    assert not app.exception
    assert not app.sidebar.text_input


@pytest.mark.parametrize("page", ["pages/project_overview.py", "pages/22_23_docker_monitor.py"])
def test_page_and_sidebar_share_one_catalog_read(page):
    app = AppTest.from_file(str(ROOT / "hello.py"), default_timeout=10)
    with patch.object(ui_theme, "_load_homepage_tools", wraps=_load_homepage_tools) as load:
        app.switch_page(page).run()
        assert not app.exception
        load.assert_called_once_with()


def test_registered_sidebar_opens_archive_and_marks_only_selected_entry():
    app = AppTest.from_file(str(ROOT / "hello.py"), default_timeout=10).run()
    app.switch_page("pages/archived_modules.py")
    app.query_params["m"] = "M17"
    app.run()
    assert not app.exception
    (archived,) = app.sidebar.expander
    assert archived.proto.expanded
    selected = [item.value for item in archived.markdown if "is-current" in item.value]
    assert len(selected) == 1 and 'href="archived_modules?m=M17"' in selected[0]
    breadcrumb = next(item.value for item in app.main.markdown if item.value.startswith('<div class="page-breadcrumb"'))
    assert "M17" in breadcrumb and "教学评分工作台" in breadcrumb
