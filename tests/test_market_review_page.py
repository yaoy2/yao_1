"""Streamlit AppTest suite for M35 market review calendar page."""

from copy import deepcopy
import hashlib
from pathlib import Path
from unittest.mock import Mock

import pytest
from streamlit.testing.v1 import AppTest

from utils import budget_auth
from utils import market_review as review
from utils import market_review_sync as cloud
from tests.test_market_review import sample_payload, sample_policy_items


PAGE = Path(__file__).resolve().parents[1] / "docs" / "history" / "m35" / "market_review_calendar.py"
PASSWORD = "unit-test-password"


def _build_fixture():
    e1 = review.seal_entry("2026-11-29", sample_payload(), sealed_at="2026-11-29T21:30:00+08:00")
    p2 = sample_payload()
    p2["title"] = "11/30 两融新规落地首日复盘"
    e2 = review.seal_entry(
        "2026-11-30", p2, sealed_at="2026-11-30T21:00:00+08:00", prev_entry_sha256=e1["content_sha256"]
    )
    index_doc = {
        "schema_version": 1,
        "updated_at": e2["sealed_at"],
        "entries": [review.build_index_record(e2), review.build_index_record(e1)],
    }
    policy_index = review.validate_policy_index(
        {
            "schema_version": 1,
            "updated_at": e2["sealed_at"],
            "scope_notes": {"2026-11-27": "通稿条目按官网发布时间排列。央行报告按发布日期列在当日末尾。"},
            "items": sample_policy_items(),
        }
    )
    return index_doc, {"2026-11-29": e1, "2026-11-30": e2}, policy_index


def _harness(monkeypatch, *, authenticated=True, tamper_date=None):
    index_doc, entries, policy_index = _build_fixture()
    by_date = {item["date"]: item for item in index_doc["entries"]}

    def fake_load_index(**kwargs):
        return {"ok": True, "index": deepcopy(index_doc), "sha": "a" * 40}

    def fake_load_policy_index(**kwargs):
        return {"ok": True, "policy_index": deepcopy(policy_index), "sha": "c" * 40}

    def fake_load_entry(date_str, *, index_record=None, **kwargs):
        entry = deepcopy(entries[date_str])
        if tamper_date == date_str:
            entry["payload"]["title"] = "被非法篡改后的标题"
        integrity = review.verify_entry_integrity(entry, index_record=index_record or by_date[date_str])
        return {
            "ok": True,
            "entry": entry,
            "entry_sha": "b" * 40,
            "integrity": integrity,
            "verification": None,
            "verification_sha": None,
        }

    def fake_load_all(**kwargs):
        return {
            "ok": True,
            "index": deepcopy(index_doc),
            "index_sha": "a" * 40,
            "entries": deepcopy(entries),
            "integrity": {d: review.verify_entry_integrity(e, by_date[d]) for d, e in entries.items()},
            "verifications": {},
        }

    idx_loader = Mock(side_effect=fake_load_index)
    monkeypatch.setattr(cloud, "load_index", idx_loader)
    monkeypatch.setattr(cloud, "load_policy_index", Mock(side_effect=fake_load_policy_index))
    monkeypatch.setattr(cloud, "load_entry", Mock(side_effect=fake_load_entry))
    monkeypatch.setattr(cloud, "load_all_archive", Mock(side_effect=fake_load_all))
    monkeypatch.setattr(budget_auth, "get_budget_password", lambda *args: PASSWORD)

    app = AppTest.from_file(str(PAGE), default_timeout=20)
    if authenticated:
        app.session_state["m35_authenticated"] = hashlib.sha256(PASSWORD.encode()).hexdigest()
    app.run()
    assert not app.exception
    return app, idx_loader


def _button(app, label):
    return next(item for item in app.button if item.label == label)


def test_password_gate_and_logout_clear_private_state(monkeypatch):
    app, loader = _harness(monkeypatch, authenticated=False)
    loader.assert_not_called()
    app.text_input[0].set_value("wrong")
    _button(app, "进入市场复盘日志").click().run()
    assert app.error and not app.exception
    loader.assert_not_called()

    app.text_input[0].set_value(PASSWORD)
    _button(app, "进入市场复盘日志").click().run()
    assert not app.exception and loader.call_count == 1
    md = "\n".join(m.value for m in app.markdown)
    assert "原档已封存 · 不可篡改 · SHA-256 校验通过" in md

    _button(app, "退出访问").click().run()
    assert not app.exception
    assert "m35_index" not in app.session_state
    assert "m35_authenticated" not in app.session_state


def test_calendar_switches_dates_and_exposes_no_edit_controls(monkeypatch):
    app, _loader = _harness(monkeypatch, authenticated=True)
    # Default loads newest date (2026-11-30)
    assert any("11/30 两融新规落地首日复盘" in m.value for m in app.markdown)
    # Click day 29 on calendar grid
    _button(app, "29●").click().run()
    assert not app.exception
    md = "\n".join(m.value for m in app.markdown)
    assert "期指空杀空辟谣、存储财报排雷与后市推演" in md
    assert "次日 / 短期盯盘重点与应对预案" in md
    assert "加强输入性风险防范应对。" not in md
    app.session_state["m35_detail_tab"] = next(tab.label for tab in app.tabs if tab.label.startswith("政策原文"))
    app.run()
    assert not app.exception
    assert any("加强输入性风险防范应对。" in item.value for item in app.markdown)
    app.session_state["m35_detail_tab"] = next(tab.label for tab in app.tabs if tab.label.startswith("信息来源"))
    app.run()
    assert not app.exception
    md = "\n".join(item.value for item in app.markdown)
    assert "Codex · GPT 6.2-Sol Max" in md and "中金所 2026-11-27 每日行情" in md
    # Strictly read-only: no edit/save/delete buttons
    labels = [b.label for b in app.button]
    assert not any(any(k in lbl for k in ("保存", "编辑", "删除", "修改")) for lbl in labels)


def test_tampered_entry_triggers_visible_integrity_warning(monkeypatch):
    app, _loader = _harness(monkeypatch, authenticated=True, tamper_date="2026-11-30")
    md = "\n".join(m.value for m in app.markdown)
    assert "完整性校验异常" in md
    assert "SHA-256" in md


def test_policy_library_filters_keywords_and_jumps_to_review(monkeypatch):
    app, _loader = _harness(monkeypatch, authenticated=True)
    app.radio[0].set_value("政策原文库").run()
    assert not app.exception
    md = "\n".join(m.value for m in app.markdown)
    assert "严控增量、妥处存量、严防“爆雷”" in md

    # Click hot keyword chip "输入性风险 (2)"
    _button(app, "输入性风险 (2)").click().run()
    assert not app.exception
    md_filtered = "\n".join(m.value for m in app.markdown)
    assert "加强输入性风险防范应对。" in md_filtered
    assert "强化跨境跨市场跨行业风险监测应对" in md_filtered
    assert "严控增量、妥处存量、严防“爆雷”" not in md_filtered

    # Jump to linked review date 2026-11-29
    _button(app, "复盘 11-29").click().run()
    assert not app.exception
    assert app.session_state["m35_view"] == "日历复盘"
    assert app.session_state["m35_selected_date"] == "2026-11-29"


def test_scorecard_and_search_views_jump_back_to_calendar(monkeypatch):
    app, _loader = _harness(monkeypatch, authenticated=True)
    app.radio[0].set_value("预测回验台账").run()
    assert not app.exception
    assert any("累计可证伪预测" in m.value for m in app.markdown)

    app.radio[0].set_value("全库检索").run()
    assert not app.exception
    app.text_input[0].set_value("存储").run()
    assert not app.exception
    _button(app, "打开该日").click().run()
    assert not app.exception
    assert app.session_state["m35_view"] == "日历复盘"
