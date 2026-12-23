from datetime import date
import http.client
import json
import re
import threading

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


def make_desk(tmp_path, items=(PERSON, UNIT), found=(), search=None):
    tracker.write_json(tmp_path / "名单.json", ROSTER)
    tracker.write_json(tmp_path / "收件.json", list(items))
    desk = tracker.Desk(tmp_path, search or (lambda _keyword, _since: list(found)))
    desk.refresh()
    return desk


def desk_statuses(desk, item_id):
    return statuses(next(result for result in desk.results() if result["item"]["id"] == item_id))


def test_search_failure_is_shown_on_the_page(tmp_path):
    def broken(_keyword, _since):
        raise tracker.SearchIncomplete("钉钉没有查全")

    folder = tmp_path / "收"
    folder.mkdir()
    (folder / "李四-员工信息登记表.docx").write_text("x")
    desk = make_desk(tmp_path, [{**PERSON, "folders": [str(folder)]}], search=broken)
    assert desk_statuses(desk, "form")["李四"] == "已交"
    page = tracker.render_main(desk, date(2026, 12, 23))
    assert "未交名单可能不准" in page and "还有 5 天" in page


def test_page_escapes_file_names(tmp_path):
    desk = make_desk(tmp_path, found=[entry("李四<script>alert(1)</script>信息登记表.docx")])
    assert "<script>alert" not in tracker.render_main(desk)


def test_mark_moves_between_states_and_can_be_undone(tmp_path):
    desk = make_desk(tmp_path)
    desk.mark("form", "李四", "已交")
    assert desk_statuses(desk, "form")["李四"] == "已交"
    desk.mark("form", "李四", "清除")
    assert desk_statuses(desk, "form")["李四"] == "未交"
    with pytest.raises(ValueError):
        desk.mark("form", "无此人", "已交")


def test_new_file_overrides_an_earlier_not_received_mark(tmp_path):
    files = [entry("李四-员工信息登记表.docx")]
    desk = make_desk(tmp_path, found=files)
    desk.search = lambda _keyword, _since: list(files)
    desk.mark("form", "李四", "未交")
    desk.refresh()
    assert desk_statuses(desk, "form")["李四"] == "未交"
    files.append(entry("李四-员工信息登记表-新版.docx"))
    desk.refresh()
    assert desk_statuses(desk, "form")["李四"] == "已交"


def test_targets_can_be_added_and_removed(tmp_path):
    desk = make_desk(tmp_path)
    desk.add_target("hours", "学工")
    desk.add_target("form", "赵六", "丙系")
    assert desk_statuses(desk, "hours")["学工"] == "未交" and desk_statuses(desk, "form")["赵六"] == "未交"
    with pytest.raises(ValueError):
        desk.add_target("hours", "学工")
    desk.remove_target("hours", "学工")
    desk.remove_target("form", "李四")
    assert "学工" not in desk_statuses(desk, "hours") and "李四" not in desk_statuses(desk, "form")
    desk.add_target("form", "李四")
    assert desk_statuses(desk, "form")["李四"] == "未交"


def test_unit_alias_covers_the_roster_unit_name():
    item = {**UNIT, "units": ["学工"], "aliases": {"学工": ["乙系"]}}
    assert statuses(tracker.evaluate(item, ROSTER, [entry("学时证明.zip", "李四")])) == {"学工": "待核"}


def test_new_collection_is_checked_then_closed(tmp_path):
    desk = make_desk(tmp_path, found=[entry("甲系考核表.xlsx")])
    desk.add_item("年度考核表", "2026-12-30", "unit", "考核表", "甲系、学工")
    item = next(result["item"] for result in desk.results() if result["item"]["title"] == "年度考核表")
    assert desk_statuses(desk, item["id"]) == {"甲系": "已交", "学工": "未交"}
    desk.close_item(item["id"])
    assert item["id"] not in {result["item"]["id"] for result in desk.results()}
    for bad in (("", "2026-12-30", "unit", "x", "甲系"), ("a", "不是日期", "person", "x"), ("a", "2026-12-30", "unit", "x", "")):
        with pytest.raises(ValueError):
            desk.add_item(*bad)


def test_local_server_requires_page_token_and_local_host(tmp_path):
    desk = make_desk(tmp_path)
    server = tracker.build_server(desk, 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def call(method, path, body=None, **headers):
        connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        connection.request(method, path, body and json.dumps(body), headers)
        response = connection.getresponse()
        return response.status, response.read().decode()

    try:
        status, page = call("GET", "/")
        token = re.search("data-token='([^']+)'", page).group(1)
        change = {"action": "mark", "item": "hours", "who": "甲系", "status": "已交"}
        assert status == 200 and call("GET", "/", Host="evil.example")[0] == 403
        assert call("POST", "/api", change)[0] == 403 and desk_statuses(desk, "hours")["甲系"] == "未交"
        assert call("POST", "/api", change, **{"X-Tracker": token})[0] == 200
        assert desk_statuses(desk, "hours")["甲系"] == "已交"
        assert call("POST", "/api", {"action": "mark"}, **{"X-Tracker": token})[0] == 400
    finally:
        server.shutdown()
        server.server_close()


def test_import_roster(tmp_path):
    from openpyxl import Workbook

    book = Workbook()
    for row in (["标题"], ["序号", "系部", "教师", "", "", "职务"], [1, "甲系", "张三", "", "", "主任"], [2, "甲系", None]):
        book.active.append(row)
    book.save(tmp_path / "a.xlsx")
    assert tracker.import_roster(tmp_path / "a.xlsx", "B", "C", "F", 3) == [{"name": "张三", "unit": "甲系", "post": "主任"}]
