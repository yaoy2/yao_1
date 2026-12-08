from copy import deepcopy
from datetime import date
from pathlib import Path
from unittest.mock import Mock

from bs4 import BeautifulSoup
from streamlit.elements.lib import policies
from streamlit.testing.v1 import AppTest

from tests.test_mac_buyer import AT, CLASSIC, OLED, catalog, document, fields
from utils import mac_buyer as mac
from utils import mac_buyer_engine as engine
from utils import mac_buyer_sync as cloud


PAGE = Path(__file__).resolve().parents[1] / "pages" / "36_37_mac_buyer.py"


def button(app, label):
    return next(item for item in app.button if item.label == label)


def showcase(app):
    tab = next(tab for tab in app.tabs if tab.label == "报价展示")
    return BeautifulSoup(tab.get("html")[0].proto.body, "html.parser")


def harness(monkeypatch, catalog):
    state = {"document": None, "sha": None, "conflicts": 0, "load_error": None}

    def load(**kwargs):
        if state["load_error"]:
            return {"ok": False, "message": state["load_error"]}
        return {"ok": True, "document": deepcopy(state["document"]), "sha": state["sha"]}

    def save(document, expected_sha, **kwargs):
        if state["conflicts"]:
            state["conflicts"] -= 1
            return {"ok": False, "conflict": True, "message": cloud.CONFLICT}
        assert expected_sha == state["sha"]
        mac.check_transition(state["document"], document)
        state["document"] = deepcopy(document)
        state["sha"] = str(document["revision"]).zfill(40)
        return {"ok": True, "document": deepcopy(document), "sha": state["sha"]}

    monkeypatch.setattr(mac, "load_catalog", lambda: catalog)
    monkeypatch.setattr(mac, "now", lambda: AT)
    monkeypatch.setattr(cloud, "load_document", Mock(side_effect=load))
    monkeypatch.setattr(cloud, "save_document", Mock(side_effect=save))
    return AppTest.from_file(str(PAGE), default_timeout=30), state


def choose_initial_mini(app):
    app.selectbox(key="m37_chip").set_value("M5 Pro").run()
    app.selectbox(key="m37_memory").set_value(48).run()
    app.selectbox(key="m37_ssd").set_value(1024).run()
    app.radio(key="m37_channel").set_value("京东").run()


def enter(app, price):
    app.number_input(key="m37_price").set_value(price)
    return button(app, "记录报价并更新推荐").click().run()


def test_first_load_seed_cards_and_tab_selection_do_not_write(monkeypatch, catalog):
    app, state = harness(monkeypatch, catalog)
    app.run()
    assert not app.exception and not app.error
    assert [tab.label for tab in app.tabs] == [
        "报价展示", "记报价", "升级值不值", "价格走势", "内存估算", "报价管理", "规格与评分说明",
    ]
    assert any("已载入 7 条初始报价" in item.value for item in app.info)
    cards = showcase(app)
    assert {"综合最优", "最低成本达标", "Mac mini 首选", "MacBook Pro 首选"} <= {
        tag.get_text() for tag in cards.select(".m37-tag-pick")
    }
    assert len(cards.select("article")) == 7
    assert all("待入库" in cell.get_text() for cell in cards.select(".m37-time"))
    assert len(app.get("vega_lite_chart")) == 2
    assert not next(tab for tab in app.tabs if tab.label == "价格走势").metric
    app.session_state["m37_tab"] = "价格走势"
    app.run()
    assert not app.exception
    assert len(app.get("vega_lite_chart")) == 3
    cloud.load_document.assert_called_once()
    cloud.save_document.assert_not_called()
    assert state["document"] is None


def test_showcase_orders_cards_by_recommendation_and_shows_every_saved_price(monkeypatch, catalog):
    app, state = harness(monkeypatch, catalog)
    ledger = {**mac.empty_document(), "seed_imported": True}
    for row, saved_at in (
        (fields(price=14000, channel="京东"), "2026-12-05T09:30:00+08:00"),
        (fields(price=15000, quoted_at="2026-12-04T10:40:00+08:00"), "2026-12-06T10:10:00+08:00"),
        (fields(price=11000, memory_gb=32), AT),
        (fields(price=8000, memory_gb=24, condition="二手", channel="闲鱼", quoted_at="2026-12-05"), AT),
    ):
        ledger, _ = mac.add_quote(ledger, row, at=saved_at)
    state.update(document=ledger, sha="a" * 40)
    app.run()

    assert not app.exception
    html = showcase(app)
    ranked, excluded = html.select(".m37-grid")
    scores = [float(score.get_text().split()[0]) for score in ranked.select(".m37-score strong")]
    assert len(scores) == 2 and scores == sorted(scores, reverse=True)
    assert len(html.select("tbody tr")) == 4
    card = next(article for article in ranked.select("article") if "48GB 内存" in article.get_text())
    rows = card.select("tbody tr")
    assert [row.select_one("td").get_text(" ") for row in rows] == ["¥15,000", "¥14,000 采用价"]
    assert "拼多多" in rows[0].get_text() and "京东" in rows[1].get_text()
    assert "2026-12-06 10:10" in rows[0].get_text() and "原报价 2026-12-04 10:40" in rows[0].get_text()
    assert "2026-12-05 09:30" in rows[1].get_text() and "原报价" not in rows[1].get_text()
    assert "¥8,000" in excluded.get_text() and "没有符合商品状态条件的报价" in excluded.get_text()
    assert excluded.select_one(".m37-time small").get_text() == "原报价 2026-12-05"


def test_upgrades_reload_an_engine_cached_before_graphics_support(monkeypatch):
    app, _ = harness(monkeypatch, mac.load_catalog())
    monkeypatch.delattr(engine, "UPGRADE_EVALUATION_VERSION", raising=False)
    monkeypatch.delattr(engine, "LIGHT_GRAPHICS")
    monkeypatch.delattr(engine, "GRAPHICS_BENCHMARKS")
    old_upgrade_pairs = Mock(side_effect=TypeError("legacy upgrade_pairs does not support graphics options"))
    monkeypatch.setattr(engine, "upgrade_pairs", old_upgrade_pairs)

    app.session_state["m37_tab"] = "升级值不值"
    app.run()

    assert not app.exception
    assert "本地 Photoshop" in app.selectbox(key="m37_graphics_workload").options
    assert any("兼顾作图结论" in item.value.columns for item in app.dataframe)
    old_upgrade_pairs.assert_not_called()
    cloud.save_document.assert_not_called()


def test_upgrades_display_office_and_graphics_conclusions_side_by_side(monkeypatch):
    app, state = harness(monkeypatch, mac.load_catalog())
    quotes = document({"cpu_cores": 15, "gpu_cores": 16, "price": 15000}, {"price": 16400})
    state.update(document={**quotes, "seed_imported": True}, sha="a" * 40)
    app.session_state["m37_tab"] = "升级值不值"
    app.run()

    def comparison():
        assert not app.exception
        table = next(item.value for item in app.dataframe if "兼顾作图结论" in item.value.columns)
        return table.iloc[0]

    assert comparison()["办公结论"] == comparison()["兼顾作图结论"] == "不值"
    app.selectbox(key="m37_graphics_workload").set_value("本地 Photoshop").run()
    assert comparison()["作图跑分变化"] == "+3.3%"
    assert comparison()["兼顾作图结论"] == "不值"
    app.selectbox(key="m37_graphics_workload").set_value("本地 Blender GPU 渲染").run()
    assert comparison()["作图跑分变化"] == "+15.3%"
    assert comparison()["办公结论"] == "不值" and comparison()["兼顾作图结论"] == "看情况"
    cloud.save_document.assert_not_called()


def test_price_history_shows_current_low_channel_spread_and_last_update(monkeypatch, catalog):
    app, state = harness(monkeypatch, catalog)
    quotes = document(
        {"price": 17000, "channel": "拼多多", "quoted_at": "2026-11-20T12:00:00+08:00"},
        {"price": 16000, "channel": "京东", "quoted_at": "2026-11-21T12:00:00+08:00"},
    )
    state.update(document={**quotes, "seed_imported": True}, sha="a" * 40)
    app.session_state["m37_tab"] = "价格走势"
    app.run()

    assert not app.exception
    history = next(tab for tab in app.tabs if tab.label == "价格走势")
    metrics = {item.label: item.value for item in history.metric}
    assert metrics["当前有效最低"] == "¥16,000"
    assert metrics["渠道价差"] == "¥1,000"
    assert metrics["最近更新"] == "2026-12-06 18:00"
    assert "京东 · 全新 · 可能过期" in {item.value for item in history.caption}


def test_product_screen_and_chassis_update_options(monkeypatch, catalog):
    app, _ = harness(monkeypatch, catalog)
    app.run()
    assert not {"屏幕", "模具"} & {item.label for item in app.radio}
    app.radio(key="m37_product").set_value("MacBook Pro").run()
    assert not app.exception
    assert app.radio(key="m37_screen").options == ["14 英寸", "16 英寸"]
    assert app.radio(key="m37_chassis").options == ["经典模具", "PROLED 新模具"]
    assert app.radio(key="m37_chassis").value == CLASSIC
    assert "M6" in app.selectbox(key="m37_chip").options
    app.radio(key="m37_chassis").set_value(OLED).run()
    assert not app.exception
    assert app.selectbox(key="m37_chip").options == ["M5 Pro"]
    assert any("屏幕频闪提示" in item.value for item in app.caption)
    app.radio(key="m37_product").set_value("Mac mini").run()
    assert not app.exception and not {"屏幕", "模具"} & {item.label for item in app.radio}


def test_save_clears_only_price_keeps_choices_and_displays_historical_comparison(monkeypatch, catalog):
    app, state = harness(monkeypatch, catalog)
    app.run()
    choose_initial_mini(app)
    app.text_input(key="m37_note").set_value("活动价")
    enter(app, 18000)
    assert not app.exception and not app.error
    cloud.save_document.assert_called_once()
    assert len(state["document"]["quotes"]) == 8 and state["document"]["quotes"][-1]["note"] == "活动价"
    seeds = [quote for quote in state["document"]["quotes"] if quote["source"] == "seed"]
    assert all(quote["created_at"] == AT and quote["quoted_at"] is None for quote in seeds)
    assert all(mac.quote_time_label(quote) == "2026-12-06（时刻未知）" for quote in seeds)
    assert app.number_input(key="m37_price").value is None
    assert app.radio(key="m37_product").value == "Mac mini" and app.radio(key="m37_channel").value == "京东"
    assert app.selectbox(key="m37_chip").value == "M5 Pro" and app.selectbox(key="m37_cores").value == (18, 20)
    assert app.selectbox(key="m37_memory").value == 48 and app.selectbox(key="m37_ssd").value == 1024
    assert app.text_input(key="m37_note").value == "活动价"
    assert not any("已载入 7 条初始报价" in item.value for item in app.info)
    assert "比该配置此前历史最低价 ¥18,596 低 ¥596，创新低。" in {item.value for item in app.success}


def test_two_submissions_for_the_same_config_append_twice(monkeypatch, catalog):
    app, state = harness(monkeypatch, catalog)
    app.run()
    choose_initial_mini(app)
    assert app.selectbox(key="m37_condition").value == "全新"
    app.selectbox(key="m37_condition").set_value("二手")
    enter(app, 18000)
    assert app.selectbox(key="m37_condition").value == "全新"
    enter(app, 17900)
    assert not app.exception and not app.error
    assert cloud.save_document.call_count == 2
    a, b = state["document"]["quotes"][-2:]
    assert mac.config_key(a) == mac.config_key(b) and a["id"] != b["id"]
    assert [a["price"], b["price"]] == [18000, 17900]
    assert [a["condition"], b["condition"]] == ["二手", "全新"]
    assert a["created_at"] == b["created_at"] == AT


def test_entry_tab_stays_selected_while_choosing_and_after_saving(monkeypatch, catalog):
    app, state = harness(monkeypatch, catalog)
    app.session_state["m37_tab"] = "记报价"
    app.run()
    choose_initial_mini(app)
    assert app.session_state["m37_tab"] == "记报价"
    enter(app, 18000)
    assert not app.exception and len(state["document"]["quotes"]) == 8
    assert app.session_state["m37_tab"] == "记报价"
    assert "m37_refresh_app" not in app.session_state
    assert any("创新低" in item.value for item in app.success)


def test_one_conflict_replays_append_against_latest_document(monkeypatch, catalog):
    app, state = harness(monkeypatch, catalog)
    app.run()
    latest, _ = mac.ensure_seed(at=AT)
    latest, concurrent = mac.add_quote(latest, fields(price=17500), at=AT)
    state.update(document=latest, sha="f" * 40, conflicts=1)
    choose_initial_mini(app)
    enter(app, 18000)
    assert not app.exception and not app.error
    assert cloud.save_document.call_count == 2 and cloud.load_document.call_count == 2
    assert cloud.save_document.call_args.args[1] == "f" * 40
    assert len(state["document"]["quotes"]) == 9
    assert state["document"]["quotes"][-2] == concurrent
    assert app.number_input(key="m37_price").value is None


def test_two_conflicts_keep_unsaved_price_and_display_error(monkeypatch, catalog):
    app, state = harness(monkeypatch, catalog)
    state["conflicts"] = 2
    app.run()
    enter(app, 18000)
    assert not app.exception
    assert cloud.save_document.call_count == 2 and cloud.load_document.call_count == 2
    assert state["document"] is None
    assert app.error[0].value == cloud.CONFLICT
    assert app.number_input(key="m37_price").value == 18000


def test_edit_seed_saves_changes(monkeypatch, catalog):
    app, state = harness(monkeypatch, catalog)
    app.run()
    quote = app.session_state["m37_document"]["quotes"][0]
    app.selectbox(key="m37_manage_quote").set_value(quote["id"]).run()
    prefix = f"m37_edit_{quote['id']}_"
    app.date_input(key=prefix + "quoted_at").set_value(date(2026, 12, 5))
    app.selectbox(key=prefix + "channel").set_value("京东")
    app.selectbox(key=prefix + "cores").set_value((12, 16))
    button(app, "保存修改").click().run()
    assert not app.exception and not app.error
    saved = state["document"]["quotes"][0]
    assert (saved["channel"], saved["cpu_cores"], saved["gpu_cores"]) == ("京东", 12, 16)
    assert saved["quoted_at"] == "2026-12-05"


def test_delete_row_needs_confirmation_and_removes_several_quotes(monkeypatch, catalog):
    app, state = harness(monkeypatch, catalog)
    seeded, _ = mac.ensure_seed(at=AT)
    state.update(document=seeded, sha="a" * 40)
    app.run()
    quotes = seeded["quotes"]
    cheap = next(quote for quote in quotes if quote["price"] == 7800)
    other = quotes[-1]
    assert any("¥7,800" in option for option in app.multiselect(key="m37_delete_ids").options)
    assert button(app, "删除选中报价").disabled and app.checkbox(key="m37_delete_confirm").disabled
    app.multiselect(key="m37_delete_ids").set_value([cheap["id"], other["id"]]).run()
    assert button(app, "删除选中报价").disabled
    app.checkbox(key="m37_delete_confirm").check().run()
    state["conflicts"] = 1  # another device saved first; the delete replays on the latest ledger
    button(app, "删除选中报价").click().run()
    assert not app.exception and not app.error and cloud.save_document.call_count == 2
    remaining = {item["id"] for item in state["document"]["quotes"]}
    assert len(remaining) == 5 and not {cheap["id"], other["id"]} & remaining
    assert "已删除 2 条报价。" in {item.value for item in app.success}
    assert app.multiselect(key="m37_delete_ids").value == []
    assert not app.checkbox(key="m37_delete_confirm").value


def test_edit_conflict_reloads_form_without_replaying_stale_changes(monkeypatch, catalog):
    app, state = harness(monkeypatch, catalog)
    seeded, _ = mac.ensure_seed(at=AT)
    state.update(document=seeded, sha="a" * 40)
    app.run()
    quote_id = seeded["quotes"][0]["id"]
    prefix = f"m37_edit_{quote_id}_"
    remote = mac.update_quote(seeded, quote_id, {"price": 9000, "channel": "京东"}, at=AT)
    state.update(document=remote, sha="b" * 40, conflicts=1)
    app.number_input(key=prefix + "price").set_value(6000)
    button(app, "保存修改").click().run()
    assert not app.exception and cloud.save_document.call_count == 1
    assert app.error[0].value == "其他设备刚更新了报价账本，已重新读取最新数据，请重新操作。"
    assert app.number_input(key=prefix + "price").value == 9000
    assert app.selectbox(key=prefix + "channel").value == "京东"
    assert state["document"] == remote


def test_refurbished_and_discontinued_markers_and_used_exclusion(monkeypatch, catalog):
    app, state = harness(monkeypatch, catalog)
    seeded, _ = mac.ensure_seed(at=AT)
    seeded = mac.update_quote(seeded, seeded["quotes"][0]["id"], {"condition": "官翻"}, at=AT)
    seeded = mac.update_quote(seeded, seeded["quotes"][-1]["id"], {"condition": "二手"}, at=AT)
    state.update(document=seeded, sha="a" * 40)
    app.run()
    assert not app.exception
    ranking = next(item.value for item in app.dataframe if "规格状态" in item.value.columns)
    assert any("已停售" in tip and "官翻" in tip for tip in ranking["提示"])
    assert "没有符合商品状态条件的报价" in showcase(app).get_text()


def test_retry_load_failure_never_renders_tabs_then_recovers(monkeypatch, catalog):
    app, state = harness(monkeypatch, catalog)
    state["load_error"] = "报价账本暂时未读到，请检查私有数据连接后重试。"
    app.run()
    assert not app.exception and not app.tabs
    assert app.error[0].value == state["load_error"]
    button(app, "重新读取").click().run()
    assert not app.exception and not app.tabs and cloud.load_document.call_count == 2
    state["load_error"] = None
    button(app, "重新读取").click().run()
    assert not app.exception and app.tabs and not app.error


def test_preset_resets_sliders_and_simulator_state_is_available_before_ranking(monkeypatch, catalog):
    app, _ = harness(monkeypatch, catalog)
    app.run()
    app.selectbox(key="m37_preset").set_value("移动办公优先").run()
    assert not app.exception
    for name, weight in engine.PRESETS["移动办公优先"].items():
        assert app.slider(key=f"m37_weight_{name}").value == weight
    app.slider(key="m37_sim_tabs").set_value(60).run()
    assert next(item for item in app.metric if item.label == "典型负载").value == "22.6 GB"
    button(app, "恢复默认").click().run()
    assert not app.exception and app.slider(key="m37_sim_tabs").value == 15
    assert next(item for item in app.metric if item.label == "典型负载").value == "18.1 GB"


def test_simulator_reset_restores_all_widget_defaults(monkeypatch, catalog, capfd):
    app, _ = harness(monkeypatch, catalog)
    app.run()
    app.slider(key="m37_sim_tabs").set_value(60)
    app.radio(key="m37_sim_music").set_value("常开").run()
    assert app.slider(key="m37_sim_tabs").value == 60
    assert app.radio(key="m37_sim_music").value == "常开"
    monkeypatch.setattr(policies, "_shown_default_value_warning", False)
    capfd.readouterr()

    button(app, "恢复默认").click().run()

    assert not app.exception
    assert 'The widget with key "m37_sim_' not in capfd.readouterr().err
    memory = next(tab for tab in app.tabs if tab.label == "内存估算")
    widgets = [*memory.slider, *memory.toggle, *memory.radio, *memory.selectbox]
    assert {item.key: item.value for item in widgets} == {
        f"m37_sim_{name}": default for name, default in engine.SIM_DEFAULTS.items()
    }


def test_custom_form_records_unverified_entries_and_retains_partial_error(monkeypatch, catalog):
    app, state = harness(monkeypatch, catalog)
    app.run()
    assert app.selectbox(key="m37_custom_condition").value == "全新"
    app.selectbox(key="m37_custom_condition").set_value("官翻")
    app.text_input(key="m37_custom_chip").set_value("M99")
    app.number_input(key="m37_custom_price").set_value(12000)
    app.number_input(key="m37_custom_cpu").set_value(14)
    button(app, "记录未收录配置报价").click().run()
    assert "CPU 与 GPU 核心数需同时填写或同时未知。" in {error.value for error in app.error}
    cloud.save_document.assert_not_called()
    app.number_input(key="m37_custom_cpu").set_value(None)
    button(app, "记录未收录配置报价").click().run()
    assert not app.exception and not app.error
    quote = state["document"]["quotes"][-1]
    assert quote["chip"] == "M99" and quote["cpu_cores"] is None and quote["price"] == 12000
    assert quote["condition"] == "官翻" and app.selectbox(key="m37_custom_condition").value == "全新"
    assert mac.verify_config(catalog, mac.config_key(quote))[0] == "待核实"
