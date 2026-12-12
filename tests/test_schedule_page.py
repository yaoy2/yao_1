import ast
import html
import json
import shutil
import unittest
from collections import defaultdict
from pathlib import Path
from unittest.mock import Mock

from bs4 import BeautifulSoup
from streamlit.testing.v1 import AppTest

from utils import github_backup_sync
from utils.schedule_docx import is_physical_education
from utils.ui_theme import _load_homepage_tools


ROOT = Path(__file__).resolve().parents[1]


def test_missing_schedule_downloads_only_retry_after_explicit_refresh(tmp_path, monkeypatch):
    page = tmp_path / "pages" / "07_6_schedule.py"
    page.parent.mkdir()
    shutil.copyfile(ROOT / "pages" / page.name, page)
    download = Mock(side_effect=RuntimeError("offline"))
    monkeypatch.setattr(github_backup_sync, "ensure_local_file", download)

    app = AppTest.from_file(str(page)).run()
    assert not app.exception
    assert download.call_count == 4
    app.run()
    assert download.call_count == 4
    next(button for button in app.button if button.label == "刷新数据").click().run()
    assert not app.exception
    assert download.call_count == 8
    assert all(call.kwargs["refresh"] for call in download.call_args_list[4:])


def test_schedule_cache_reads_council_once_and_invalidates_on_refresh(tmp_path, monkeypatch):
    page = tmp_path / "pages" / "07_6_schedule.py"
    page.parent.mkdir()
    shutil.copyfile(ROOT / "pages" / page.name, page)
    data = tmp_path / "data"
    data.mkdir()
    record = {
        "term": "2026-2027-1", "teachers": ["示例教师"], "teacher_label": "示例教师",
        "weekday": "星期一", "start_period": 1, "end_period": 2, "course": "示例课程",
        "class_group": "", "classroom": "", "sheet": "示例来源",
    }
    for filename, value in {
        "schedule_cache.json": [record] * 5, "schedule_metadata.json": {},
        "teacher_category_cache.json": {}, "council_members.json": {"members": ["示例教师"]},
    }.items():
        (data / filename).write_text(json.dumps(value), encoding="utf-8")
    original_read = Path.read_text
    reads = []

    def tracked_read(path, *args, **kwargs):
        if path.parent == data:
            reads.append(path.name)
        return original_read(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", tracked_read)
    monkeypatch.setattr(github_backup_sync, "ensure_local_file", Mock(return_value={"ok": True}))
    app = AppTest.from_file(str(page)).run()
    app.selectbox[0].select("院务会").run()
    assert not app.exception
    assert app.metric[2].value == "5"
    assert reads.count("council_members.json") == 1
    assert len(reads) == 4

    next(button for button in app.button if button.label == "刷新数据").click().run()
    assert not app.exception and len(reads) == 8
    app.run()
    assert len(reads) == 8


def load_schedule_functions():
    path = ROOT / "pages" / "07_6_schedule.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    constants = {"PROJECT_ROOT", "DATA_DIR", "SCHEDULE_TERM", "SCHEDULE_CACHE_PATH", "CATEGORY_CACHE_PATH", "SCHEDULE_METADATA_PATH", "WEEKDAYS", "PERIODS", "CATEGORY_ORDER", "COUNCIL_MEMBERS_PATH"}
    nodes = [node for node in tree.body if (isinstance(node, ast.FunctionDef) and not node.decorator_list) or (
        isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id in constants for target in node.targets)
    )]
    namespace = {"__file__": str(path), "Path": Path, "html": html, "json": json, "defaultdict": defaultdict}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(path), "exec"), namespace)
    return namespace


def test_council_filter_handles_missing_roster_and_late_joint_lessons(tmp_path):
    page = load_schedule_functions()
    roster = tmp_path / "council_members.json"
    page["COUNCIL_MEMBERS_PATH"] = roster
    joint = {"teachers": ["示例甲", "示例乙"], "weekday": "星期一", "start_period": 13, "end_period": 14}
    other = dict(joint, teachers=["示例甲"])
    assert page["load_council_members"]() == set()
    assert not page["record_matches_filter"](joint, "院务会")

    roster.write_text(json.dumps({"members": ["示例乙"]}), encoding="utf-8")
    assert page["load_council_members"]() == {"示例乙"}
    grid = page["build_period_grid"]([joint, other], "院务会")
    assert grid["星期一"][13] == grid["星期一"][14] == [joint]
    assert page["build_period_grid"]([joint, other], "全部教师")["星期一"][14] == [joint, other]


def test_existing_m06_entry_is_updated_without_adding_another_module():
    entry, = [tool for tool in _load_homepage_tools() if tool["code"] == "M06"]
    assert entry["title"] == "课表查询-2026-2027-1"
    assert entry["page"] == "pages/07_6_schedule.py"


@unittest.skipUnless((ROOT / "data" / "schedule_cache.json").exists(), "课表数据在私有数据仓库，本地未同步")
class SchedulePageTest(unittest.TestCase):
    def setUp(self):
        self.page = load_schedule_functions()
        self.records = self.page["load_schedule_records"]()

    def test_current_cache_contains_only_this_term_without_sports_or_stale_teachers(self):
        metadata = json.loads((ROOT / "data" / "schedule_metadata.json").read_text(encoding="utf-8"))
        self.assertEqual(237, len(self.records))
        self.assertEqual({"2026-2027-1"}, {r["term"] for r in self.records})
        self.assertFalse(any(is_physical_education(r["course"]) for r in self.records))
        teachers = {teacher for r in self.records for teacher in r["teachers"]}
        self.assertEqual(53, len(teachers))
        self.assertEqual(set(metadata["teachers"]), teachers)
        self.assertEqual(set(self.page["build_teacher_category_map"](self.records)), teachers)
        categories = json.loads((ROOT / "data" / "teacher_category_cache.json").read_text(encoding="utf-8"))
        self.assertEqual(set(categories), teachers)
        self.assertEqual(3, sum(r["source_truncated"] for r in self.records))
        self.assertEqual("department_summary_xlsx", metadata["source_format"])
        self.assertEqual(17, metadata["council_records_superseded"])
        self.assertEqual(3, metadata["source_overlap_count"])
        self.assertEqual("21:30-22:10", metadata["period_times"]["14"])

    def test_latest_workbook_overrides_stale_council_assignments(self):
        python_lessons = [r for r in self.records if r["teacher_label"] == "庞晨昕" and r["course"] == "程序设计基础（Python）"]
        self.assertEqual(2, len(python_lessons))
        self.assertEqual({"5-8周"}, {r["week_text"] for r in python_lessons})
        clinical_lessons = [r for r in self.records if r["teacher_label"] == "刘冬雪" and r["course"] == "临床医学概论"]
        self.assertEqual(4, len(clinical_lessons))
        self.assertNotIn("F3121人体解剖学实验室", {r["classroom"] for r in clinical_lessons})
        completed = [r for r in self.records if r.get("periods_from_previous")]
        self.assertEqual(1, len(completed))
        self.assertEqual(("熊亮宇", "星期三", 1, 2), (completed[0]["teacher_label"], completed[0]["weekday"], completed[0]["start_period"], completed[0]["end_period"]))
        self.assertIn("最新表未列节次", self.page["_card_html"](completed[0]))

    @unittest.skipUnless((ROOT / "data" / "council_members.json").is_file(), "本地未同步私有院务会名单")
    def test_council_members_come_from_private_data_file(self):
        members = self.page["load_council_members"]()
        self.assertIn("郭洋", members)
        self.assertNotIn("李娇阳", members)
        council = [r for r in self.records if self.page["record_matches_filter"](r, "院务会", members)]
        self.assertTrue(council)
        self.assertTrue(all(set(r["teachers"]) & members for r in council))
        self.page["_load_cache"] = lambda path: None
        self.assertEqual(set(), self.page["load_council_members"]())

    def test_old_semester_cache_cannot_reappear(self):
        self.page["_load_cache"] = lambda path: [{"term": "2025-2026-2"}, {"course": "旧课表"}]
        self.assertEqual([], self.page["load_schedule_records"]())

    def test_teacher_filters_keep_late_lessons(self):
        grid = self.page["build_period_grid"](self.records, "全部教师")
        for record in self.records:
            for period in range(record["start_period"], record["end_period"] + 1):
                self.assertIn(record, grid[record["weekday"]][period])
        self.assertTrue(any(grid[day][14] for day in self.page["WEEKDAYS"]))
        teacher_grid = self.page["build_period_grid"](self.records, "高静")
        self.assertTrue(all("高静" in r["teachers"] for day in teacher_grid.values() for items in day.values() for r in items))

    def test_grid_keeps_m06_layout_and_separate_week_room_details(self):
        first = dict(self.records[0], teachers=["示例教师"], teacher_label="示例教师", course="同一课程", weekday="星期四", start_period=6, end_period=8, week_text="1-8周", classroom="F3102", class_group="第一班")
        second = dict(first, week_text="9-16周", classroom="F3201", class_group="第二班")
        grid = self.page["build_period_grid"]([first, second], "全部教师")
        soup = BeautifulSoup(self.page["build_grid_html"](grid, {}, {}), "html.parser")
        self.assertEqual(14, len(soup.select("tbody tr")))
        self.assertEqual(["节次", *self.page["WEEKDAYS"]], [th.get_text() for th in soup.select("th")])
        cell = soup.select("tbody tr")[5].find_all("td")[4]
        self.assertEqual(4, len(cell.select(".dept-col")))
        cards = cell.select("details")
        self.assertEqual(2, len(cards))
        self.assertIn("1-8周", cards[0].get_text())
        self.assertIn("F3102", cards[0].get_text())
        self.assertNotIn("F3201", cards[0].get_text())
        self.assertIn("9-16周", cards[1].get_text())
        self.assertIn("第二班", cards[1].get_text())

    def test_source_text_is_escaped_and_truncation_is_visible(self):
        record = dict(self.records[0], course="<script>alert(1)</script>", source_truncated=True)
        card = self.page["_card_html"](record)
        self.assertNotIn("<script>", card)
        self.assertIn("&lt;script&gt;", card)
        self.assertIn("原表信息已省略", card)


if __name__ == "__main__":
    unittest.main()
