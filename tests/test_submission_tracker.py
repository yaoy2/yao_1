from datetime import datetime
import json

import pytest

from integrations.submission_tracker import tracker

ROSTER = [{"name": "张三", "unit": "甲系", "post": ""}, {"name": "张三丰", "unit": "甲系", "post": ""},
          {"name": "李四", "unit": "乙系", "post": "系主任"}, {"name": "王五", "unit": "乙系", "post": ""}]
PERSON = {"id": "form", "title": "登记表", "by": "person", "deadline": "2026-12-28", "since": "2026-12-11",
          "keywords": ["信息登记表"], "exclude": ["模板"]}
UNIT = {"id": "hours", "title": "学时证明", "by": "unit", "units": ["甲系", "乙系"], "deadline": "2026-12-25",
        "since": "2026-12-18", "keywords": ["学时证明"]}


def entry(name, sender="", source="钉钉"):
    return {"name": name, "sender": sender, "at": "2026-12-20 10:00", "source": source}


def statuses(result):
    return {row["name"]: row["status"] for row in result["rows"]}


def test_named_file_is_done_and_sender_only_needs_checking():
    result = tracker.evaluate(PERSON, ROSTER, [entry("张三丰-教师-员工信息登记表.docx", "李四"),
                                               entry("员工信息登记表(1).docx", "王五"),
                                               entry("员工信息登记表模板.docx", "李四"), entry("会议纪要.docx", "李四")])
    assert statuses(result) == {"张三": "未交", "张三丰": "已交", "李四": "未交", "王五": "待核"}


def test_unknown_submitter_is_listed_instead_of_dropped():
    result = tracker.evaluate(PERSON, ROSTER, [entry("赵六-员工信息登记表.docx", "赵六")])
    assert [item["sender"] for item in result["unmatched"]] == ["赵六"]


def test_unit_collection_uses_file_name_then_sender_unit():
    result = tracker.evaluate(UNIT, ROSTER, [entry("甲系学时证明汇总.zip", "张三"), entry("学时证明.zip", "李四")])
    assert statuses(result) == {"甲系": "已交", "乙系": "待核"}


def test_manual_mark_wins_and_reminder_only_names_missing():
    item = {**PERSON, "marks": {"李四": {"status": "免交", "note": "休假"}}, "not_expected": ["张三"]}
    result = tracker.evaluate(item, ROSTER, [entry("员工信息登记表.docx", "王五")])
    assert statuses(result) == {"张三丰": "未交", "李四": "免交", "王五": "待核"}
    text = tracker.reminder(result)
    assert "张三丰" in text and "12月28日" in text and "李四" not in text and "王五" not in text


@pytest.mark.parametrize("change", [{"complete": False}, {"hasMore": True}, {"failures": ["x"]}, {"messages": None}])
def test_incomplete_search_is_never_treated_as_complete(change):
    with pytest.raises(tracker.SearchIncomplete):
        tracker.parse_search({"complete": True, "hasMore": False, "failures": [], "messages": [], **change})


def test_search_failure_is_shown_on_the_page(tmp_path):
    def broken(_keyword, _since):
        raise tracker.SearchIncomplete("钉钉没有查全")

    (tmp_path / "李四-员工信息登记表.docx").write_text("x")
    result = tracker.refresh_item({**PERSON, "folders": [str(tmp_path)]}, ROSTER, search=broken)
    assert statuses(result)["李四"] == "已交" and result["problems"]
    page = tracker.render([result], datetime(2026, 12, 23, 14))
    assert "未交名单可能不准" in page and "还有 5 天" in page


def test_page_escapes_file_names():
    result = tracker.evaluate(PERSON, ROSTER, [entry("李四<script>alert(1)</script>信息登记表.docx")])
    assert "<script>alert" not in tracker.render([result], datetime(2026, 12, 23))


def test_mark_command_validates_and_saves(tmp_path, monkeypatch):
    monkeypatch.setattr(tracker, "DATA_DIR", tmp_path)
    tracker.write_json(tmp_path / "名单.json", ROSTER)
    tracker.write_json(tmp_path / "收件.json", [PERSON])
    assert tracker.main(["mark", "form", "李四", "已交", "--note", "邮件"]) == 0
    assert json.loads((tmp_path / "收件.json").read_text())[0]["marks"] == {"李四": {"status": "已交", "note": "邮件"}}
    with pytest.raises(SystemExit):
        tracker.main(["mark", "form", "无此人", "已交"])


def test_import_roster(tmp_path):
    from openpyxl import Workbook

    book = Workbook()
    for row in (["标题"], ["序号", "系部", "教师", "", "", "职务"], [1, "甲系", "张三", "", "", "主任"], [2, "甲系", None]):
        book.active.append(row)
    book.save(tmp_path / "a.xlsx")
    assert tracker.import_roster(tmp_path / "a.xlsx", "B", "C", "F", 3) == [{"name": "张三", "unit": "甲系", "post": "主任"}]
