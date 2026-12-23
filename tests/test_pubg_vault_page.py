from copy import deepcopy
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock

from streamlit.testing.v1 import AppTest

from tests.test_pubg_vault import AT
from utils import pubg_vault as vault
from utils import pubg_vault_sync as cloud


PAGE = Path(__file__).resolve().parents[1] / "pages" / "38_39_pubg_vault.py"


def harness(monkeypatch, document=None):
    state = {"document": document, "sha": "a" * 40 if document else None, "saves": 0}

    def load(**kwargs):
        return {"ok": True, "document": deepcopy(state["document"]), "sha": state["sha"]}

    def save(document, expected_sha, **kwargs):
        assert expected_sha == state["sha"]
        vault.check_transition(state["document"], document)
        state.update(document=deepcopy(document), sha=str(document["revision"]).zfill(40), saves=state["saves"] + 1)
        return {"ok": True, "document": deepcopy(document), "sha": state["sha"]}

    monkeypatch.setattr(cloud, "load_document", Mock(side_effect=load))
    monkeypatch.setattr(cloud, "save_document", Mock(side_effect=save))
    monkeypatch.setattr(cloud, "upload_shot", Mock(side_effect=AssertionError("no upload expected")))
    return AppTest.from_file(str(PAGE), default_timeout=30), state


def submit(app, label):
    next(button for button in app.button if button.label == label).click().run()


def test_empty_ledger_loads_without_writing(monkeypatch):
    app, state = harness(monkeypatch)
    app.run()
    assert not app.exception and not app.error
    assert [tab.label for tab in app.tabs] == ["G币", "开箱与分解", "成长武器", "记事"]
    assert app.metric[0].value == "0"
    assert state["saves"] == 0


def test_register_gcoin_with_game_days_left(monkeypatch):
    app, state = harness(monkeypatch)
    app.run()
    assert [label for label in app.segmented_control(key="m39_gc_choice").options] == list(vault.EXPIRY_CHOICES)
    assert not any(item.label.startswith("来源") for item in app.text_input)
    app.segmented_control(key="m39_gc_choice").set_value("15天").run()
    app.number_input[0].set_value(400)
    submit(app, "登记 G币")
    assert not app.exception and not app.error
    entry = state["document"]["gcoins"][0]
    assert entry["amount"] == 400 and entry["open_ended"] is False and entry["expires_at"].endswith(" 08:00")
    assert any("已登记 400 G币，15天" in item.value for item in app.success)
    assert app.metric[0].value == "400"


def test_register_gcoin_with_custom_days_requires_a_number(monkeypatch):
    app, state = harness(monkeypatch)
    app.run()
    app.segmented_control(key="m39_gc_choice").set_value("其他天数").run()
    app.number_input[0].set_value(50)
    submit(app, "登记 G币")
    assert state["saves"] == 0 and any("剩余天数" in item.value for item in app.error)
    app.number_input[1].set_value(3)
    submit(app, "登记 G币")
    assert state["saves"] == 1 and state["document"]["gcoins"][0]["expires_at"].endswith(" 08:00")


def test_gcoin_list_shows_days_left_and_registration_time(monkeypatch):
    document = vault.empty_document()
    at = vault.now()
    for amount, choice in ((9880, "31+天"), (500, "7天")):
        expiry = vault.expiry_from_choice(choice, datetime.fromisoformat(at))
        document = vault.add_gcoin(document, amount, expiry["expires_at"], expiry["open_ended"], at=at)
    app, _state = harness(monkeypatch, document)
    app.run()
    assert not app.exception and not app.error
    registered = datetime.fromisoformat(at).strftime("%m-%d %H:%M")
    texts = [item.value for item in app.markdown]
    assert texts.index("### 500") < texts.index("### 9,880")
    assert any("游戏显示 31+天" in text and f"登记 {registered}" in text for text in texts)
    assert app.metric[0].value == "10,380"


def test_expired_gcoins_move_to_history_and_leave_the_totals(monkeypatch):
    document = vault.empty_document()
    for amount, expires_at in ((500, "2020-01-02 08:00"), (400, "2999-01-01 08:00"), (300, "2999-01-01 08:00")):
        document = vault.add_gcoin(document, amount, expires_at, False, at=AT)
    used = next(entry["id"] for entry in document["gcoins"] if entry["amount"] == 300)
    document = vault.update_gcoin(document, used, status="已用完", at=AT)
    app, state = harness(monkeypatch, document)
    app.run()
    assert not app.exception and not app.error
    assert [item.value for item in app.metric][:2] == ["400", "0"]
    assert [item.label for item in app.expander][1:] == ["已用完（1）", "历史记录 · 过期未用，不计入统计（1）"]
    assert not any("**500**" in item.value or item.value == "### 500" for item in app.markdown)
    app.session_state["m39_gc_history"] = True
    app.run()
    assert not app.exception
    history = [item.value for item in app.markdown if "**500**" in item.value]
    assert len(history) == 1 and "已过期" in history[0] and "2020-01-02 08:00" in history[0]
    assert state["saves"] == 0


def test_decompose_from_inventory_marks_weapons(monkeypatch):
    document = vault.add_weapons(vault.empty_document(), vault.parse_weapon_lines(
        "宇宙之力 - KAR98K 9/10级\n时空使者 - M416 2/10级"), at=AT)
    app, state = harness(monkeypatch, document)
    app.session_state["m39_tab"] = "开箱与分解"
    app.run()
    app.segmented_control(key="m39_ev_kind").set_value("分解").run()
    target = next(w["id"] for w in document["weapons"] if w["gun"] == "M416")
    app.multiselect[0].set_value([target])
    app.text_area[0].set_value("最后的小夜曲 - M24 Lv.1")
    submit(app, "登记分解")
    assert not app.exception and not app.error
    saved = state["document"]
    assert [w["gun"] for w in vault.held_weapons(saved)] == ["KAR98K"]
    event = vault.sorted_events(saved)[0]
    assert event["kind"] == "分解" and [item["gun"] for item in event["items"]] == ["M416", "M24"]
