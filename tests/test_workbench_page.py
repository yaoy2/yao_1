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


def summary(app):
    return next(caption.value for caption in app.caption if caption.value.startswith("在收"))


def test_page_shows_the_four_columns_urge_text_and_todos(monkeypatch):
    today = datetime.now(ledger.BEIJING).date()
    item = make_item(deadline=today.isoformat(), checked_at=stamp(minutes=5), targets=[
        ledger.new_target("甲一", "一系"), ledger.new_target("乙二", "二系", status=ledger.DONE, source="钉钉"),
        ledger.new_target("丙三", "二系", status=ledger.CHECK, note="附件 <打不开>")])
    app = open_page(monkeypatch, make_document(item), [
        {"content": "交报告", "due_date": (today + timedelta(days=1)).isoformat(), "due_time": "17:00"},
        {"content": "以后再说", "due_date": "", "due_time": ""}])
    assert [tab.label for tab in app.tabs] == ["收件", "催办", "待办"]
    assert summary(app) == "在收 1 项 · 已过期 0 项 · 今明截止 1 项 · 待你核对 1 条 · 催办 1 人 · 明天前到期的待办 1 条"
    body = html(app)
    heads = [body.index(f'<div class="wb-th">{label}</div>') for label in ("材料名", "收件时间", "通知出处", "收缴情况", "学校要求")]
    assert heads == sorted(heads)
    cells = [body.index(text) for text in ("信息登记表", f"{today.month}月{today.day}日", "12月22日会议纪要", "已交 1 / 3")]
    assert cells == sorted(cells)
    outside = body.split("<summary>已交")[0]
    assert "没交 1</b>　甲一" in outside and "要你核对 1</b>　丙三" in outside
    assert "乙二" not in outside and "乙二" in body
    assert "甲一" in body and "今天截止" in body and "&lt;打不开&gt;" in body and "<打不开>" not in body
    assert len(app.code) == 1 and "甲一老师您好" in app.code[0].value and "丙三" not in app.code[0].value


def test_stale_check_is_called_out_before_urging(monkeypatch):
    app = open_page(monkeypatch, make_document(make_item(checked_at=stamp(hours=40))))
    assert "已超过一天没有更新" in html(app)
    assert any("催之前请先核对" in warning.value for warning in app.warning)


def test_breakdown_is_folded_with_submissions_and_does_not_count_exemptions_twice(monkeypatch):
    item = make_item(targets=[
        ledger.new_target("甲一", "一系", "纪要", status=ledger.DONE, source="邮箱"),
        ledger.new_target("甲一", "一系", "签到表", status=ledger.EXEMPT),
        ledger.new_target("乙二", "二系", "纪要", status=ledger.DONE, source="邮箱"),
        ledger.new_target("乙二", "二系", "签到表", status=ledger.DONE, source="邮箱")])
    body = html(open_page(monkeypatch, make_document(item)))
    outside, inside = body.split("<summary>已交 3 / 3")
    assert "纪要 2/2" in inside and "签到表 1/1（免交 1）" in inside
    assert "纪要 2/2" not in outside and "没交" not in outside


def test_split_dates_and_manual_confirmation_have_distinct_counts(monkeypatch):
    item = make_item(deadline="2026-12-28", targets=[
        ledger.new_target("甲一", "一系", status=ledger.DONE, source=ledger.CONFIRMED, note="用户已确认"),
        ledger.new_target("乙二", "二系", deadline="2026-12-29")])
    outside, inside = html(open_page(monkeypatch, make_document(item))).split("<summary>已交 1 / 2")
    assert "12月28日 1/1" in inside and "12月29日 0/1" in inside and "含用户确认 1" in inside
    assert "乙二" in outside and "甲一" not in outside


def test_one_person_missing_several_parts_is_listed_once_with_the_parts(monkeypatch):
    item = make_item(checked_at=stamp(minutes=5), targets=[
        ledger.new_target(name, "一系", part) for name in ("甲一", "乙二") for part in ("统计表", "参训详单")])
    item["targets"][3].update(status=ledger.DONE, source="邮箱")
    outside = html(open_page(monkeypatch, make_document(item))).split("<summary>已交 1 / 4")[0]
    assert "没交 2</b>　甲一（统计表、参训详单）、乙二（统计表）" in outside


def test_never_checked_item_does_not_claim_people_have_not_submitted(monkeypatch):
    body = html(open_page(monkeypatch, make_document(make_item(checked_at=""))))
    assert "还没查收" in body and "没交" not in body.replace("暂未查到", "")


def test_external_reference_date_is_visible_without_due_badge_or_urge(monkeypatch):
    today = datetime.now(ledger.BEIJING).date()
    item = make_item(how=ledger.TRACK_ONLY, deadline=today.isoformat(), checked_at=stamp(minutes=5))
    app = open_page(monkeypatch, make_document(item))
    assert "今明截止 0 项" in summary(app) and "催办 0 人" in summary(app)
    body = html(app)
    assert "甲一" in body and "仅跟踪，不催办" in body
    assert "今天截止" not in body and not app.code


def test_page_replaces_an_outdated_ledger_module_held_by_the_sync_module(monkeypatch):
    monkeypatch.setattr(cloud, "ledger", object())
    app = open_page(monkeypatch, make_document())
    assert cloud.ledger is ledger and "信息登记表" in html(app)


def test_login_page_exposes_only_the_version(monkeypatch):
    monkeypatch.setenv("WORKBENCH_PASSWORD", "test-only")
    app = AppTest.from_file(str(PAGE), default_timeout=30).run()
    assert f'data-m40-ledger="{ledger.LEDGER_VERSION}"' in html(app) and "wb-cell" not in html(app)


def test_unreadable_ledger_never_looks_like_everything_arrived(monkeypatch):
    app = open_page(monkeypatch, None, ledger_ok=False)
    assert any("台账没读到" in warning.value for warning in app.warning)
    assert 'class="wb-cell"' not in html(app) and not app.success and not app.info


def test_completed_week_moves_to_history_and_new_week_does_not_trigger_reminders(monkeypatch):
    today = datetime.now(ledger.BEIJING).date()
    last = make_item("last", cycle="weekly", deadline=(today - timedelta(days=3)).isoformat(),
                     title="上周例会", checked_at=stamp(minutes=5), targets=[
                         ledger.new_target("甲一", "一系", status=ledger.DONE, source="邮箱")])
    upcoming = make_item("next", cycle="weekly", title="下次例会", deadline=(today + timedelta(days=4)).isoformat())
    app = open_page(monkeypatch, make_document(last, upcoming))
    assert "在收 0 项" in summary(app) and "复核" not in summary(app)
    assert any(section.label == "已收完 1" for section in app.expander)
    assert any(message.value == "没有正在收的材料。" for message in app.info)
    assert "催办 0 人" in summary(app) and not app.code
    assert html(app).count("上周例会") == 1 and "下次例会" not in html(app)
    assert "已交 1 / 1" in html(app) and "未查到" not in html(app)


def test_closed_item_keeps_real_progress_and_shows_why_it_stopped(monkeypatch):
    closed = ledger.apply_check(make_document(), {"item": "form", "checked_at": stamp(minutes=2),
                                                  "close_reason": "主办方取消 <本期>"})
    app = open_page(monkeypatch, closed)
    assert "在收 0 项" in summary(app) and "催办 0 人" in summary(app) and not app.code
    assert "已交 0 / 2" in html(app) and "已结束" in html(app)
    assert "主办方取消 &lt;本期&gt;" in html(app) and "主办方取消 <本期>" not in html(app)


def test_finish_button_stops_the_item_keeps_the_record_and_can_be_undone(monkeypatch):
    stored = {"document": make_document(make_item(checked_at=stamp(minutes=5)), make_item("other", title="另一份材料"))}
    app = open_page(monkeypatch, stored["document"])

    def change(operation, secrets=None):
        stored["document"] = operation(stored["document"])
        return {"ok": True, "document": stored["document"], "sha": "b" * 40}

    monkeypatch.setattr(cloud, "change", change)
    app.button(key="wb_finish_form").click().run()
    assert not app.exception and "在收 1 项" in summary(app)
    assert "信息登记表" in app.toast[0].value and "已收完" in app.toast[0].value
    item = stored["document"]["items"][0]
    assert item["state"] == "closed" and ledger.FINISHED_BY_USER in item["check_note"]
    assert ledger.progress(item) == (0, 2)
    finished = html(app).split('<div class="wb-th">材料名</div>')[2]
    assert "信息登记表" in finished and "没交" not in finished.split("<summary>已交")[0]
    assert app.button(key="wb_finish_form").label == "恢复"
    app.button(key="wb_finish_form").click().run()
    assert "在收 2 项" in summary(app) and stored["document"]["items"][0]["state"] == "open"


def test_official_due_and_receivers_are_shown_and_finished_items_run_from_recent_to_old(monkeypatch):
    done = [ledger.new_target("乙二", "二系", status=ledger.DONE, source="钉钉")]
    app = open_page(monkeypatch, make_document(
        make_item(official_due="12月31日下班前", official_needs="统计表＋<详单>",
                  official_naming="姓名-职务-登记表", official_to=["reports@example.com", "<纸件> 交办公室"]),
        make_item("old", title="较早材料", deadline="2026-11-20", targets=done),
        make_item("new", title="较近材料", deadline="2026-12-20", targets=done)))
    body = html(app)
    parts = [body.index(text) for text in ("12月31日下班前", "统计表＋&lt;详单&gt;", "命名：姓名-职务-登记表", "reports@example.com")]
    assert parts == sorted(parts) and "&lt;纸件&gt; 交办公室" in body
    assert body.index("信息登记表") < body.index("较近材料") < body.index("较早材料")


def test_failed_save_leaves_the_item_open_and_says_so(monkeypatch):
    app = open_page(monkeypatch, make_document(make_item(checked_at=stamp(minutes=5))))
    monkeypatch.setattr(cloud, "change", lambda operation, secrets=None: {"ok": False, "message": "台账没有保存"})
    app.button(key="wb_finish_form").click().run()
    assert "在收 1 项" in summary(app) and not app.toast
    assert any("没有改成" in warning.value for warning in app.warning)


def test_overdue_and_finished_collections_are_told_apart(monkeypatch):
    today = datetime.now(ledger.BEIJING).date()
    late = make_item("late", title="过期材料", deadline=(today - timedelta(days=2)).isoformat(), checked_at=stamp(minutes=5))
    done = make_item("done", title="收齐材料", deadline=(today - timedelta(days=2)).isoformat(), checked_at=stamp(hours=90),
                     targets=[ledger.new_target("乙二", "二系", status=ledger.DONE, source="钉钉")])
    app = open_page(monkeypatch, make_document(late, done))
    assert "在收 1 项 · 已过期 1 项" in summary(app)
    _, open_table, finished_table = html(app).split('<div class="wb-th">材料名</div>')
    assert "过期材料" in open_table and "已过 2 天" in open_table and "收齐材料" not in open_table
    assert "已交 1 / 1" in finished_table and "已过" not in finished_table


def test_countdown_follows_the_date_that_is_still_open(monkeypatch):
    today = datetime.now(ledger.BEIJING).date()
    later = today + timedelta(days=5)
    item = make_item(deadline=today.isoformat(), checked_at=stamp(minutes=5), targets=[
        ledger.new_target("甲一", "一系"), ledger.new_target("乙二", "二系", deadline=later.isoformat())])
    body = html(open_page(monkeypatch, make_document(item)))
    assert f'{ledger.day_text(today)} <span class="wb-badge soon">今天截止</span>' in body and "还有 5 天" not in body
    item["targets"][0].update(status=ledger.DONE, source="钉钉")
    body = html(open_page(monkeypatch, make_document(item)))
    assert "今天截止" not in body and "还有 5 天" in body
