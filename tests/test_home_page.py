import unittest
from pathlib import Path
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from streamlit.testing.v1 import AppTest

import hello
from utils.ui_theme import _streamlit_page_href


def home_html(app):
    assert not app.exception
    html = "".join(item.value for item in app.main.markdown if not item.value.startswith("<style>"))
    return BeautifulSoup(html, "html.parser")


def test_home_search_matches_across_sections_and_clears_back_to_selection(monkeypatch):
    def no_network(*args, **kwargs):
        raise AssertionError("Searching the public catalog must stay offline")

    monkeypatch.setattr("requests.sessions.Session.request", no_network)
    app = AppTest.from_file(hello.__file__, default_timeout=10)
    app.query_params["section"] = "个人"
    app.run()
    page = home_html(app)
    original = [card["id"] for card in page.select(".store-card")]
    assert original[0] == "module-M39" and "module-M20" not in original
    assert page.select_one("[aria-current=page]").text == "个人"
    assert "已暂停" in page.select_one("#module-M28").text
    assert "查看说明" in page.select_one("#module-M28").text
    for query, code, target in (
        ("  m20  月报 ", "M20", "20_ding2026"),
        ("需密码 待办 M14", "M14", "todos"),
        ("需密码 OpenAI M13", "M13", "13_llm_budget"),
        ("M24 已归档", "M24", "archived_modules?m=M24"),
    ):
        app.text_input(key="home_search").set_value(query).run()
        page = home_html(app)
        card, = page.select(".store-card")
        assert card["id"] == f"module-{code}"
        link, = card.select("a")
        assert link["href"] == target and link["target"] == "_self"
        assert "1 个模块" in page.select_one("#modules").text
    app.text_input(key="home_search").set_value("<script>unknown</script>").run()
    assert not home_html(app).select(".store-card, script") and app.info
    app.text_input(key="home_search").set_value("  ").run()
    assert original == [card["id"] for card in home_html(app).select(".store-card")]


def test_home_links_preserve_app_prefix_and_cover_each_tool_once_in_navigation():
    app = AppTest.from_file(hello.__file__).run()
    page = home_html(app)
    assert [item.text for item in page.select(".quick-code")] == ["M15", "M14", "M08", "M06"]
    assert len(page.select(".quick-links .tool-lock")) == 2
    links = [item["href"] for item in page.select(".nav-flyout a")]
    assert len(set(links)) == len(links) == len(hello.TOOLS)
    prefix = "https://example.test/~/+/"
    assert all(urljoin(prefix, a["href"]).startswith(prefix) for a in page.select("a"))
    app.query_params["section"] = "教学"
    app.run()
    assert home_html(app).select_one(".empty a")["href"] == "?section=archived"
    app.query_params["section"] = "invalid"
    app.run()
    assert home_html(app).select_one("[aria-current=page]").text == "行政"


def test_public_cards_escape_text_and_do_not_render_extra_fields():
    tool = {**hello.TOOLS[0], "title": "<script>bad()</script>", "desc": "<b>demo</b>",
            "internal_notes": "do not publish"}
    html = hello.build_store_html([tool])
    assert "&lt;script&gt;" in html and "&lt;b&gt;" in html
    assert "<script>" not in html and "do not publish" not in html


class HomePageTest(unittest.TestCase):
    def test_home_page_uses_warm_editorial_shell(self):
        page_source = (Path(__file__).resolve().parents[1] / "hello.py").read_text(encoding="utf-8")
        theme_source = (Path(__file__).resolve().parents[1] / "utils" / "ui_theme.py").read_text(encoding="utf-8")
        streamlit_config = (Path(__file__).resolve().parents[1] / ".streamlit" / "config.toml").read_text(encoding="utf-8")

        self.assertNotIn("principle-chip", page_source)
        self.assertNotIn("command-hero", page_source)
        self.assertNotIn("工具矩阵预览", page_source)
        self.assertIn("apply_home_theme", page_source)
        self.assertIn("Don't worry. Be happy.", page_source)
        self.assertIn("lead-playful", page_source)
        home_css = Path(__file__).resolve().parents[1] / "utils" / "home_theme.css"
        styles = home_css.read_text(encoding="utf-8")
        self.assertIn("rgba(250, 248, 244, 0.92)", styles)
        self.assertIn("background: var(--colors-surface-paper)", styles)
        self.assertIn("font-variant-numeric: lining-nums tabular-nums", styles)
        self.assertNotIn("SimSun", styles)
        self.assertIn("YaoYao's Space · v{escape(get_app_version())}", page_source)
        self.assertNotIn("fonts.googleapis.com", page_source)
        self.assertNotIn("fonts.gstatic.com", page_source)
        self.assertIn("apple-home", page_source)
        self.assertIn("nav-flyout", page_source)
        self.assertIn("ui_theme.tool_page_href", page_source)
        self.assertIn("group_homepage_tools", page_source)
        self.assertIn("locked", page_source)
        self.assertIn("build_tool_status_icon_html", page_source)
        self.assertIn("tool-lock", page_source)
        self.assertIn("tool-blocked", page_source)
        self.assertIn('target="_self"', page_source)
        self.assertIn("quote-strip", page_source)
        self.assertIn("def apply_home_theme", theme_source)
        self.assertIn("from utils.home_theme import apply_home_theme", page_source)
        from utils.home_theme import apply_home_theme as imported_home_theme
        self.assertTrue(callable(imported_home_theme))
        self.assertIn("render_sidebar_nav()", theme_source)
        self.assertIn("_load_homepage_tools", theme_source)
        self.assertIn("hello.py", theme_source)
        self.assertIn("showSidebarNavigation = false", streamlit_config)
        self.assertNotIn("st.button", page_source)
        self.assertNotIn("st.switch_page", page_source)
        self.assertNotIn("st.page_link", page_source)

    def test_tools_are_module_number_sorted_with_highest_module_first(self):
        tools = hello.get_homepage_tools(hello.TOOLS)
        by_code = {tool["code"]: tool for tool in tools}
        codes = [tool["code"] for tool in tools]

        self.assertEqual(["M40", "M39", "M38", "M37", "M36", "M34", "M33", "M32", "M31", "M30", "M29", "M28", "M27", "M26", "M25", "M23", "M22", "M21", "M20", "M19"], codes[:20])
        self.assertEqual("pages/39_40_workbench.py", by_code["M40"]["page"])
        self.assertEqual("行政", by_code["M40"]["section"])
        self.assertTrue(by_code["M40"]["locked"])
        self.assertEqual("pages/38_39_pubg_vault.py", by_code["M39"]["page"])
        self.assertEqual("个人", by_code["M39"]["section"])
        self.assertEqual("pages/37_38_dingtalk_radar.py", by_code["M38"]["page"])
        self.assertEqual("钉钉事项雷达", by_code["M38"]["title"])
        self.assertTrue(by_code["M38"]["locked"])
        self.assertEqual("pages/archived_modules.py", by_code["M35"]["page"])
        self.assertEqual("市场复盘日志", by_code["M35"]["title"])
        self.assertTrue(by_code["M35"]["blocked"])
        self.assertEqual("archived", by_code["M35"]["section"])
        self.assertEqual("pages/33_34_work_guides.py", by_code["M34"]["page"])
        self.assertEqual("工作导航", by_code["M34"]["title"])
        self.assertTrue(by_code["M34"]["locked"])
        self.assertEqual("行政", by_code["M34"]["section"])
        self.assertEqual("pages/32_33_chinese_history.py", by_code["M33"]["page"])
        self.assertEqual("中国通史图读", by_code["M33"]["title"])
        self.assertEqual("pages/31_32_nihaixia_knowledge.py", by_code["M32"]["page"])
        self.assertTrue(by_code["M32"]["locked"])
        self.assertEqual("个人", by_code["M32"]["section"])
        self.assertEqual("pages/30_31_qq_archive.py", by_code["M31"]["page"])
        self.assertEqual("QQ 归档机器人", by_code["M31"]["title"])
        self.assertFalse(by_code["M31"].get("blocked", False))
        self.assertEqual("pages/29_30_title_review.py", by_code["M30"]["page"])
        self.assertEqual("职称评审", by_code["M30"]["title"])
        self.assertFalse(by_code["M30"].get("locked", False))
        self.assertEqual("pages/28_29_life_decision_guide.py", by_code["M29"]["page"])
        self.assertEqual("人生指南", by_code["M29"]["title"])
        self.assertEqual("📖", by_code["M29"]["icon"])
        self.assertEqual("pages/27_28_newspaper.py", by_code["M28"]["page"])
        self.assertEqual("Newspaper", by_code["M28"]["title"])
        self.assertEqual("pages/26_27_ai_discussion_room.py", by_code["M27"]["page"])
        self.assertEqual("问山集", by_code["M27"]["title"])
        self.assertEqual("pages/25_26_pubg_secret_maps.py", by_code["M26"]["page"])
        self.assertEqual("pages/24_25_phone_transfer.py", by_code["M25"]["page"])
        self.assertEqual("pages/22_23_docker_monitor.py", by_code["M23"]["page"])
        self.assertEqual("pages/21_22_gpt_planner_luna_executor.py", by_code["M22"]["page"])
        self.assertEqual("pages/20_21_awesome_design_md.py", by_code["M21"]["page"])
        self.assertEqual("pages/19_20_ding2026.py", by_code["M20"]["page"])
        self.assertEqual("文件分发", by_code["M20"]["title"])
        self.assertEqual("本地工具", by_code["M20"]["tag"])
        self.assertFalse(by_code["M20"].get("blocked", False))
        self.assertEqual("pages/18_19_concept_fables.py", by_code["M19"]["page"])
        self.assertEqual("pages/15_0_email_notice.py", by_code["M15"]["page"])
        self.assertTrue(by_code["M14"]["locked"])
        self.assertEqual(codes[codes.index("M06") : codes.index("M06") + 7], ["M06", "M35", "M24", "M18", "M17", "M16", "M11"])
        self.assertTrue(by_code["M16"]["blocked"])
        self.assertTrue(by_code["M17"]["blocked"])
        self.assertEqual("pages/00_13_llm_budget.py", by_code["M13"]["page"])
        self.assertTrue(by_code["M13"]["locked"])
        blocked_codes = {tool["code"] for tool in tools if tool.get("blocked")}
        self.assertEqual({"M01", "M02", "M03", "M04", "M05", "M11", "M16", "M17", "M18", "M24", "M35"}, blocked_codes)
        self.assertEqual("M01", tools[-1]["code"])
        self.assertEqual(39, len(tools))
        self.assertEqual(len(hello.TOOLS), len(set(codes)))

    def test_homepage_sections_match_approved_nav(self):
        tools = hello.TOOLS
        by_code = {tool["code"]: tool for tool in tools}
        self.assertEqual(["行政", "教学", "个人", "archived"], list(hello.SECTION_LABELS))
        self.assertEqual("已归档", hello.SECTION_LABELS["archived"])
        self.assertEqual("行政", by_code["M15"]["section"])
        self.assertEqual("行政", by_code["M31"]["section"])
        self.assertEqual("行政", by_code["M30"]["section"])
        self.assertEqual("行政", by_code["M14"]["section"])
        self.assertEqual("archived", by_code["M11"]["section"])
        self.assertEqual("行政", by_code["M08"]["section"])
        self.assertEqual("行政", by_code["M06"]["section"])
        self.assertEqual("行政", by_code["M20"]["section"])
        self.assertEqual("archived", by_code["M17"]["section"])
        self.assertEqual("archived", by_code["M18"]["section"])
        self.assertEqual("个人", by_code["M19"]["section"])
        self.assertEqual("个人", by_code["M10"]["section"])
        self.assertEqual("个人", by_code["M09"]["section"])
        self.assertEqual("个人", by_code["M07"]["section"])
        self.assertEqual("个人", by_code["M21"]["section"])
        self.assertEqual("个人", by_code["M22"]["section"])
        self.assertEqual("个人", by_code["M23"]["section"])
        self.assertEqual("个人", by_code["M26"]["section"])
        self.assertEqual("个人", by_code["M27"]["section"])
        self.assertEqual("个人", by_code["M28"]["section"])
        self.assertEqual("个人", by_code["M29"]["section"])
        self.assertEqual("个人", by_code["M13"]["section"])
        self.assertEqual("archived", by_code["M24"]["section"])
        groups = hello.group_homepage_tools(reversed(tools))
        admin_codes = [tool["code"] for tool in groups["行政"]]
        teaching_codes = [tool["code"] for tool in groups["教学"]]
        archived_codes = [tool["code"] for tool in groups["archived"]]
        self.assertEqual(["M40", "M38", "M34", "M31", "M30", "M25", "M20", "M15", "M14", "M08", "M06"], admin_codes)
        self.assertNotIn("M18", teaching_codes)
        personal_codes = [tool["code"] for tool in groups["个人"]]
        self.assertEqual(["M39", "M37", "M36", "M33", "M32"], personal_codes[:5])
        self.assertNotIn("M13", archived_codes)
        self.assertNotIn("M20", archived_codes)
        self.assertIn("M24", archived_codes)
        self.assertIn("M11", archived_codes)
        self.assertIn("M16", archived_codes)
        self.assertIn("M17", archived_codes)
        self.assertNotIn("M11", admin_codes)
        self.assertIn("M20", admin_codes)
        self.assertNotIn("M13", admin_codes)
        self.assertIn("M13", personal_codes)
        self.assertEqual("/20_ding2026", _streamlit_page_href("pages/19_20_ding2026.py"))
        self.assertEqual("/33_chinese_history", _streamlit_page_href(by_code["M33"]["page"]))

    def test_homepage_order_is_module_number_driven_instead_of_filename_driven(self):
        tools = hello.get_homepage_tools(hello.TOOLS)
        pages_dir = Path(__file__).resolve().parents[1] / "pages"

        actual_pages = [f"pages/{path.name}" for path in sorted(pages_dir.glob("*.py"))]
        self.assertIn("pages/15_0_email_notice.py", actual_pages)
        self.assertIn("pages/archived_modules.py", actual_pages)
        self.assertIn("pages/26_27_ai_discussion_room.py", actual_pages)
        self.assertNotEqual([tool["page"] for tool in tools], actual_pages)

        active_numbers = [int(tool["code"].removeprefix("M")) for tool in tools if not tool.get("blocked")]
        blocked_numbers = [int(tool["code"].removeprefix("M")) for tool in tools if tool.get("blocked")]
        self.assertEqual(sorted(active_numbers, reverse=True), active_numbers)
        self.assertEqual(sorted(blocked_numbers, reverse=True), blocked_numbers)
        self.assertTrue(all(not tool.get("blocked") for tool in tools[: len(active_numbers)]))
        self.assertFalse(Path(tools[0]["page"]).name.startswith("00_"))

    def test_homepage_keeps_blocked_cards_in_module_number_order(self):
        homepage_pages = hello.get_homepage_pages(hello.TOOLS)
        visible = [tool for page in homepage_pages for tool in page]
        archived_codes = ["M35", "M24", "M18", "M17", "M16", "M11", "M05", "M04", "M03", "M02", "M01"]
        self.assertEqual(["M40", "M39", "M38", "M37", "M36", "M34", "M33", "M32", "M31"], [tool["code"] for tool in homepage_pages[0]])
        self.assertEqual(["M30", "M29", "M28", "M27", "M26", "M25", "M23", "M22", "M21"], [tool["code"] for tool in homepage_pages[1]])
        self.assertTrue(all(len(page) == 9 for page in homepage_pages[:-1]))
        self.assertTrue(all(not tool.get("blocked") for tool in visible[:-len(archived_codes)]))
        self.assertEqual(archived_codes, [tool["code"] for tool in visible[-len(archived_codes):]])

    def test_retired_grading_tools_show_crosses_in_homepage_entries(self):
        by_code = {tool["code"]: tool for tool in hello.TOOLS}
        for code in ("M16", "M17"):
            tool = by_code[code]
            with self.subTest(module=code):
                self.assertEqual("archived", tool["section"])
                self.assertEqual("已停用", tool["tag"])
                self.assertEqual("right", tool["blocked_mark_position"])
                icon = hello.build_tool_status_icon_html(tool)
                self.assertIn('class="tool-blocked"', icon)
                self.assertIn('title="暂不开放"', icon)
                self.assertIn('aria-label="已停用"', icon)
                self.assertIn("<svg", icon)
                self.assertNotIn("tool-lock", icon)
                self.assertNotIn("🔒", icon)


if __name__ == "__main__":
    unittest.main()
