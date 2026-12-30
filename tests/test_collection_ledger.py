from copy import deepcopy
from datetime import date, datetime, timedelta
import base64
import json

import pytest

from scripts import collection_ledger as command
from utils import collection_ledger as ledger
from utils import collection_ledger_sync as cloud


def stamp(**delta):
    return (datetime.now(ledger.BEIJING) - timedelta(**delta)).isoformat(timespec="seconds")


def make_item(item_id="form", **changes):
    item = {"id": item_id, "title": "信息登记表", "cycle": "once", "period": "", "start": "2026-12-11",
            "deadline": "2026-12-28", "channels": ["钉钉", "邮箱"], "how": "发给我", "rules": "", "state": "open",
            "notice": "12月22日会议纪要", "due": "", "checked_at": "", "check_note": "",
            "targets": [ledger.new_target("甲一", "一系"), ledger.new_target("乙二", "二系")]}
    return {**item, **changes}


def make_document(*items):
    document = ledger.empty_document()
    for item in items or (make_item(),):
        document = ledger.add_item(document, item)
    return document


def check(item="form", **changes):
    return {"item": item, "checked_at": stamp(minutes=1), **changes}


def test_receiving_everything_closes_the_item_and_a_correction_reopens_it():
    document = ledger.apply_check(make_document(), check(updates=[
        {"name": "甲一", "status": ledger.DONE, "source": "钉钉"}, {"name": "乙二", "status": ledger.EXEMPT, "note": "长期病假"}]))
    assert document["items"][0]["state"] == "done" and ledger.progress(document["items"][0]) == (1, 1)
    assert ledger.urge_list(document) == []
    reopened = ledger.apply_check(document, check(updates=[
        {"name": "甲一", "status": ledger.MISSING, "note": "交的是空模板", "correct": True}]))
    assert reopened["items"][0]["state"] == "open"


def test_a_failed_search_cannot_take_back_a_received_form():
    document = ledger.apply_check(make_document(), check(updates=[{"name": "甲一", "status": ledger.DONE, "source": "邮箱"}]))
    with pytest.raises(ValueError, match="不能直接退回"):
        ledger.apply_check(document, check(updates=[{"name": "甲一", "status": ledger.MISSING}]))


def test_user_confirmation_is_not_a_file_receipt_and_can_be_supplemented():
    confirmed = {"name": "甲一", "status": ledger.DONE, "source": ledger.CONFIRMED}
    with pytest.raises(ValueError, match="说明依据"):
        ledger.apply_check(make_document(), check(updates=[confirmed]))
    document = ledger.apply_check(make_document(), check(updates=[{**confirmed, "note": "已确认，待收原件"}]))
    assert ledger.progress(document["items"][0]) == (1, 2)
    assert document["items"][0]["targets"][0]["at"] == ""
    assert [p["name"] for p in ledger.urge_list(document)] == ["乙二"]
    updated = ledger.apply_check(document, check(updates=[{**confirmed, "source": "邮箱", "at": stamp(minutes=2)}]))
    assert ledger.progress(updated["items"][0]) == (1, 2)
    assert updated["items"][0]["targets"][0]["source"] == "邮箱"


def test_weekly_cutover_hides_the_new_week_until_its_exact_beijing_deadline():
    previous = make_item("weekly-2026-12-21", cycle="weekly", start="2026-12-21", deadline="2026-12-25",
                         period="上期", due="16:00前", targets=[
                             ledger.new_target("甲一", "一系", status=ledger.DONE, source="邮箱")])
    upcoming = make_item("weekly-2026-12-28", cycle="weekly", start="2026-12-28", deadline="2027-01-01",
                         period="本期", due="16：00前")
    document = make_document(previous, upcoming)
    initial = deepcopy(document)
    cutoff = datetime.fromisoformat("2027-01-01T08:00:00+00:00")
    for moment in (cutoff - timedelta(days=4), cutoff - timedelta(seconds=1)):
        assert not ledger.open_items(document, moment)
        assert not ledger.due_items(document, date(2027, 1, 2), moment)
        assert not ledger.urge_list(document, moment)
    assert [i["period"] for i in ledger.open_items(document, cutoff)] == ["本期"]
    assert len(ledger.urge_list(document, cutoff)) == 2
    assert document == initial


def test_unresolved_weeks_remain_open_but_the_latest_finished_week_stops_immediately():
    past = make_item("prior", cycle="weekly", deadline="2026-12-18")
    current = make_item("new", cycle="weekly", deadline="2026-12-25", targets=[
        ledger.new_target("甲一", "一系", status=ledger.DONE, source="邮箱")])
    document = make_document(past, current, make_item("monthly", cycle="monthly", deadline="2027-01-04"))
    today = datetime(2026, 12, 28, tzinfo=ledger.BEIJING)
    for moment in (today, today + timedelta(days=7)):
        assert [i["id"] for i in ledger.open_items(document, moment)] == ["prior", "monthly"]


def test_explicit_end_stops_checks_without_changing_the_submission_history():
    document = ledger.apply_check(make_document(), check(updates=[
        {"name": "甲一", "status": ledger.DONE, "source": "邮箱"}]))
    closed = ledger.apply_check(document, check(close_reason="主办方已书面通知结束收件"))
    item = closed["items"][0]
    assert item["state"] == "closed" and item["check_note"] == "主办方已书面通知结束收件"
    assert item["targets"] == document["items"][0]["targets"] and ledger.progress(item) == (1, 2)
    assert not ledger.open_items(closed) and not ledger.urge_list(closed)
    assert not ledger.due_items(closed, date.max)
    with pytest.raises(ValueError, match="已结束"):
        ledger.apply_check(closed, check())
    with pytest.raises(ValueError, match="结束依据"):
        ledger.apply_check(document, check(close_reason="  "))
    with pytest.raises(ValueError, match="单独登记"):
        ledger.apply_check(document, check(close_reason="取消", updates=[{"name": "乙二", "status": ledger.EXEMPT}]))


def test_correction_stays_pending_until_the_correct_form_arrives():
    document = make_document(make_item(targets=[
        ledger.new_target("甲一", "一系", status=ledger.DONE, source="钉钉"),
        ledger.new_target("乙二", "二系", status=ledger.EXEMPT)]))
    pending = ledger.apply_check(document, check(updates=[
        {"name": "甲一", "status": ledger.CHECK, "source": "钉钉", "correct": True, "note": "表种不符，待重填"}]))
    assert ledger.open_items(pending) and not ledger.urge_list(pending)
    assert not ledger.by_status(pending["items"][0], ledger.MISSING)
    done = ledger.apply_check(pending, check(updates=[{"name": "甲一", "status": ledger.DONE, "source": "邮箱"}]))
    assert not ledger.open_items(done) and ledger.progress(done["items"][0]) == (1, 1)


@pytest.mark.parametrize("update, message", [
    ({"name": "丙三", "status": ledger.DONE, "source": "钉钉"}, "没有这个人"),
    ({"name": "甲一", "status": ledger.DONE}, "写明来源"),
    ({"name": "甲一", "status": ledger.CHECK}, "写明原因"),
    ({"name": "甲一", "status": ledger.CHECK, "note": "电话 13800000000"}, "长数字"),
    ({"name": "甲一", "status": ledger.CHECK, "note": "510100 19900101 1234"}, "长数字"),
    ({"name": "甲一", "status": "交了"}, "状态无效"),
])
def test_bad_updates_are_refused(update, message):
    with pytest.raises(ValueError, match=message):
        ledger.apply_check(make_document(), check(updates=[update]))


def test_checks_must_move_forward_in_time():
    document = ledger.apply_check(make_document(), check())
    with pytest.raises(ValueError, match="早于"):
        ledger.apply_check(document, {"item": "form", "checked_at": stamp(hours=2)})
    with pytest.raises(ValueError, match="不能晚于"):
        ledger.apply_check(document, {"item": "form", "checked_at": stamp(hours=-2)})


def test_weekly_template_opens_each_period_once():
    template = {"id": "weekly", "title": "例会纪要和考勤表", "cycle": "weekly", "channels": ["邮箱"], "how": "发邮件给我", "rules": "",
                "notice": "9月7日会议纪要", "due": "16:00前",
                "targets": [ledger.new_target("甲一", "一系", "纪要"), ledger.new_target("甲一", "一系", "考勤表")],
                "calendar": [{"period": "第1周", "start": "2026-09-14", "deadline": "2026-09-18"},
                             {"period": "第2周", "start": "2026-09-21", "deadline": "2026-09-25"}]}
    document = {**ledger.empty_document(), "templates": [template]}
    first = ledger.roll(document, date(2026, 9, 15))
    assert [item["period"] for item in first["items"]] == ["第1周"]
    assert first["items"][0]["notice"] == "9月7日会议纪要" and ledger.schedule(first["items"][0]) == [(date(2026, 9, 18), "9月18日16:00前", "")]
    assert ledger.roll(first, date(2026, 9, 20)) is first
    second = ledger.roll(first, date(2026, 9, 21))
    assert [item["period"] for item in second["items"]] == ["第1周", "第2周"]
    second["items"][1]["targets"][0]["status"] = ledger.DONE
    assert second["templates"][0]["targets"][0]["status"] == ledger.MISSING
    closed = ledger.apply_check(first, check(first["items"][0]["id"], close_reason="本周例会取消"))
    rolled = ledger.roll(closed, date(2026, 9, 25))
    assert [i["state"] for i in rolled["items"]] == ["closed", "open"]
    assert [i["period"] for i in ledger.open_items(rolled, datetime(2026, 9, 25, 16, tzinfo=ledger.BEIJING))] == ["第2周"]
    for target in template["targets"]:
        target["status"] = ledger.EXEMPT
    exempt = ledger.roll(document, date(2026, 9, 25))
    assert [i["state"] for i in exempt["items"]] == ["done", "done"]


def test_urging_merges_by_person_and_leaves_out_uncertain_ones():
    report = make_item("report", title="学院月报", period="12月", deadline="2026-12-29", targets=[
        ledger.new_target("甲一", "一系", deadline="2026-12-27"),
        ledger.new_target("乙二", "二系", status=ledger.CHECK, note="附件打不开")])
    people = ledger.urge_list(make_document(make_item(), report))
    assert [person["name"] for person in people] == ["甲一", "乙二"]
    assert [entry["title"] for entry in people[0]["missing"]] == ["学院月报（12月）", "信息登记表"]
    text = ledger.urge_text(people[0], date(2026, 12, 28))
    assert "1. 学院月报（12月），截止日是12月27日" in text and "2. 信息登记表，请在12月28日前发给我" in text
    assert "学院月报" not in ledger.urge_text(people[1], date(2026, 12, 28))


def test_tracking_dates_stay_in_collections_without_becoming_deadlines_or_reminders():
    track = make_item("reference", how=ledger.TRACK_ONLY, title="会议材料", deadline="2026-12-22")
    regular = make_item("regular", deadline="2026-12-28")
    document = make_document(track, regular)
    assert [i["id"] for i in ledger.open_items(document)] == ["reference", "regular"]
    assert ledger.due_items(document, date(2026, 12, 27)) == []
    assert [i["id"] for i in ledger.due_items(document, date(2026, 12, 28))] == ["regular"]
    people = ledger.urge_list(document)
    assert len(people) == 2
    for person in people:
        assert [row["title"] for row in person["missing"]] == ["信息登记表"]


def test_tracking_only_still_accepts_receipts_and_stops_when_complete():
    document = make_document(make_item(how=ledger.TRACK_ONLY))
    assert not ledger.urge_list(document)
    partial = ledger.apply_check(document, check(updates=[
        {"name": "甲一", "status": ledger.DONE, "source": "邮箱"}]))
    assert ledger.progress(ledger.open_items(partial)[0]) == (1, 2)
    assert not ledger.urge_list(partial)
    done = ledger.apply_check(partial, check(updates=[
        {"name": "乙二", "status": ledger.DONE, "source": "钉钉"}]))
    assert not ledger.open_items(done)
    assert ledger.tracking_only(ledger.validate_document(json.loads(ledger.serialize(done)))["items"][0])


def test_new_collections_need_a_notice_but_older_ledgers_still_load():
    with pytest.raises(ValueError, match="通知出处"):
        make_document(make_item(notice=""))
    document = make_document()
    for key in ("notice", "due"):
        del document["items"][0][key]
    ledger.validate_document(document)
    assert ledger.schedule(document["items"][0]) == [(date(2026, 12, 28), "12月28日", "")]
    assert "请在12月28日前发给我" in ledger.urge_text(ledger.urge_list(document)[0], date(2026, 12, 27))


def test_fields_added_later_are_kept_and_do_not_make_the_ledger_unreadable():
    document = make_document()
    document["items"][0]["future_field"] = ["以后加的内容"]
    checked = ledger.apply_check(ledger.validate_document(document), check())
    assert checked["items"][0]["future_field"] == ["以后加的内容"]
    document["items"][0]["future_field"] = "13800000000"
    with pytest.raises(ValueError, match="长数字"):
        ledger.validate_document(document)
    del document["items"][0]["future_field"], document["items"][0]["title"]
    with pytest.raises(ValueError, match="格式无效"):
        ledger.validate_document(document)


def test_load_tells_a_format_problem_from_a_connection_problem():
    broken = make_document()
    del broken["items"][0]["title"]
    result = cloud.load_document(session=FakeGitHub(broken), **OPTIONS)
    assert not result["ok"] and "对不上" in result["message"] and "没有丢" in result["message"]
    result = cloud.load_document(session=FakeGitHub(make_document(), private=False), **OPTIONS)
    assert not result["ok"] and "没连上" in result["message"]


def test_changing_the_date_requires_the_new_notice_and_keeps_receipts():
    document = ledger.apply_check(make_document(), check(updates=[{"name": "甲一", "status": ledger.DONE, "source": "钉钉"}]))
    with pytest.raises(ValueError, match="通知出处"):
        ledger.edit_entry(document, {"item": "form", "deadline": "2026-12-29"})
    with pytest.raises(ValueError, match="格式无效"):
        ledger.edit_entry(document, {"item": "form", "targets": []})
    with pytest.raises(ValueError, match="没有这项"):
        ledger.edit_entry(document, {"item": "other", "title": "新名称"})
    moved = ledger.edit_entry(document, {"item": "form", "deadline": "2026-12-29", "due": "下班前", "notice": "12月28日邮件"})
    assert moved["revision"] == document["revision"] + 1
    assert ledger.schedule(moved["items"][0]) == [(date(2026, 12, 29), "12月29日下班前", "")]
    assert moved["items"][0]["targets"] == document["items"][0]["targets"]
    assert "请在12月29日下班前发给我" in ledger.urge_text(ledger.urge_list(moved)[0], date(2026, 12, 28))


def test_schedule_names_the_units_with_their_own_date_and_merges_parts_by_person():
    item = make_item(targets=[ledger.new_target("甲一", "一系", "纪要"), ledger.new_target("甲一", "一系", "考勤表"),
                              ledger.new_target("乙二", "二系", deadline="2026-12-29"), ledger.new_target("丙三", "二系", deadline="2026-12-29")])
    assert ledger.schedule(item) == [(date(2026, 12, 28), "12月28日", ""), (date(2026, 12, 29), "12月29日", "二系")]
    assert ledger.people_names(item["targets"]) == ["甲一（纪要、考勤表）", "乙二", "丙三"]


def test_old_checks_are_marked_stale():
    moment = datetime.now(ledger.BEIJING)
    assert ledger.is_stale(make_item(), moment)
    assert ledger.is_stale(make_item(checked_at=stamp(hours=30)), moment)
    assert not ledger.is_stale(make_item(checked_at=stamp(hours=3)), moment)


class FakeGitHub:
    def __init__(self, document=None, private=True):
        self.content, self.private, self.puts, self.conflicts = document, private, 0, 0

    def _reply(self, status, body):
        return type("Reply", (), {"status_code": status, "json": lambda _self: body})()

    @property
    def sha(self):
        return f"{self.puts + 1:040x}"

    def get(self, url, **_options):
        if not url.endswith(ledger.REPO_PATH):
            return self._reply(200, {"private": self.private, "full_name": cloud.PRIVATE_REPO})
        if self.content is None:
            return self._reply(404, {})
        data = base64.b64encode(ledger.serialize(self.content).encode()).decode()
        return self._reply(200, {"encoding": "base64", "sha": self.sha, "content": data})

    def put(self, _url, json=None, **_options):
        if self.conflicts:
            self.conflicts -= 1
            return self._reply(409, {})
        assert json.get("sha") == (self.sha if self.content else None)
        self.content = globals()["json"].loads(base64.b64decode(json["content"]))
        self.puts += 1
        return self._reply(201, {"content": {"sha": self.sha}})


OPTIONS = {"environ": {"GITHUB_BACKUP_TOKEN": "test"}}


def test_command_line_omits_finished_and_closed_but_keeps_them_in_history(monkeypatch, tmp_path, capsys):
    today = datetime.now(ledger.BEIJING).date()
    week = make_item("week", cycle="weekly", deadline=today.isoformat(), targets=[
        ledger.new_target("甲一", "一系", status=ledger.DONE, source="邮箱")])
    remote = FakeGitHub(make_document(week, make_item("cancelled"), make_item("active")))
    original = cloud.change
    monkeypatch.setattr(command.cloud, "change", lambda operation, secrets=None: original(operation, session=remote, **OPTIONS))
    source = tmp_path / "close.json"
    source.write_text(json.dumps(check("cancelled", close_reason="用户确认结束")), encoding="utf-8")
    assert command.main(["apply", str(source)]) == 0
    assert json.loads(capsys.readouterr().out)["items"][0]["state"] == "closed"
    assert command.main(["show"]) == 0
    assert [i["id"] for i in json.loads(capsys.readouterr().out)["items"]] == ["active"]
    assert command.main(["show", "--all"]) == 0
    assert [i["state"] for i in json.loads(capsys.readouterr().out)["items"]] == ["done", "closed", "open"]
    assert remote.puts == 1


def test_items_finished_by_the_user_during_a_check_do_not_block_the_rest(monkeypatch, tmp_path, capsys):
    remote = FakeGitHub(ledger.finish_item(make_document(make_item(), make_item("other")), "form"))
    original = cloud.change
    monkeypatch.setattr(command.cloud, "change", lambda operation, secrets=None: original(operation, session=remote, **OPTIONS))
    source = tmp_path / "result.json"
    done = [{"name": "甲一", "status": ledger.DONE, "source": "钉钉"}]
    source.write_text(json.dumps([check(updates=done), check("other", updates=done)]), encoding="utf-8")
    assert command.main(["apply", str(source)]) == 0
    assert json.loads(capsys.readouterr().out)["skipped_closed"] == ["form"]
    assert [ledger.progress(item)[0] for item in remote.content["items"]] == [0, 1]
    assert remote.content["items"][0]["state"] == "closed"


def test_sync_saves_reads_back_and_retries_one_conflict():
    remote = FakeGitHub()
    document = make_document()
    assert cloud.save_document(document, None, session=remote, **OPTIONS)["ok"]
    remote.conflicts = 1
    result = cloud.change(lambda current: ledger.apply_check(current, check()), session=remote, **OPTIONS)
    assert result["ok"] and remote.puts == 2 and remote.content["revision"] == document["revision"] + 1


def test_sync_refuses_a_public_repo_and_a_stale_version():
    assert not cloud.load_document(session=FakeGitHub(make_document(), private=False), **OPTIONS)["ok"]
    result = cloud.save_document(make_document(), "f" * 40, session=FakeGitHub(make_document()), **OPTIONS)
    assert result["conflict"]


def test_command_line_applies_several_items_as_one_change(monkeypatch, tmp_path, capsys):
    remote = FakeGitHub(make_document(make_item(), make_item("other")))
    original = cloud.change
    monkeypatch.setattr(command.cloud, "change", lambda operation, secrets=None: original(operation, session=remote, **OPTIONS))
    base = remote.content["revision"]
    source = tmp_path / "result.json"
    source.write_text(json.dumps([check(updates=[{"name": "甲一", "status": ledger.DONE, "source": "钉钉"}]), check("other")]), encoding="utf-8")
    assert command.main(["apply", str(source)]) == 0
    assert json.loads(capsys.readouterr().out)["items"][0]["missing"] == {"二系": ["乙二"]}
    assert remote.puts == 1 and remote.content["revision"] == base + 1
    before = deepcopy(remote.content)
    source.write_text(json.dumps(check(updates=[{"name": "没有的人", "status": ledger.DONE, "source": "钉钉"}])), encoding="utf-8")
    assert command.main(["apply", str(source)]) == 1 and remote.content == before
