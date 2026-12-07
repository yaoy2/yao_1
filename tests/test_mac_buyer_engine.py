from copy import deepcopy

import pytest

from tests.test_mac_buyer import AT, CLASSIC, OLED, catalog, document
from utils import mac_buyer as mac
from utils import mac_buyer_engine as engine


DEFAULT = engine.DEFAULT_SETTINGS


def rank(doc, catalog, **settings):
    return engine.rank(doc, catalog, {**DEFAULT, **settings}, engine.simulate(), AT)


def test_default_simulation_and_full_model_load():
    sim = engine.simulate()
    names = ("typical", "peak", "long_term", "min_gb", "comfort_gb", "long_term_gb")
    assert tuple(sim[name] for name in names) == (18.1, 27.3, 32.7, 24, 36, 48)
    assert all(item["kind"] == "app" for item in sim["items"])
    with_model = engine.simulate({"local_model": "偶尔跑 7–8B 量化小模型"})
    assert with_model["items"][-1]["kind"] == "model"
    assert with_model["peak"] - sim["peak"] == pytest.approx(6.0)


def test_memory_marginal_return_decreases_per_gb():
    sim = engine.simulate()
    s24, s32, s48, s64, s128 = (engine.memory_score(size, sim) for size in (24, 32, 48, 64, 128))
    assert (s32 - s24) / 8 > (s48 - s32) / 16 > (s64 - s48) / 16 > 0
    assert s48 - s32 > 10 and s64 - s48 < 5 and s128 - s64 < 5


def test_new_cheaper_quote_changes_top_and_explanation_reuses_settings(catalog):
    before = document({"ssd_gb": 512}, {"ssd_gb": 1024, "price": 21000})
    after = document({"ssd_gb": 512}, {"ssd_gb": 1024, "price": 21000}, {"ssd_gb": 1024, "price": 15500})
    old, new = rank(before, catalog)["ranked"], rank(after, catalog)["ranked"]
    assert old[0]["ssd_gb"] == 512 and new[0]["ssd_gb"] == 1024
    flash = engine.top_change(old, new, DEFAULT)
    assert old[0]["label"] in flash and new[0]["label"] in flash
    assert engine.top_change(new, new, DEFAULT) is None


def test_budget_and_weight_change_ranking(catalog):
    doc = document({"memory_gb": 24, "price": 9000}, {"memory_gb": 48, "price": 16000})
    assert rank(doc, catalog)["ranked"][0]["memory_gb"] == 48
    budget = rank(doc, catalog, budget_max=10000)
    assert budget["ranked"][0]["memory_gb"] == 24
    assert budget["excluded"][0]["excluded"] == "超出预算 ¥10,000"
    assert rank(doc, catalog, weights=engine.PRESETS["极致性价比"])["ranked"][0]["memory_gb"] == 24


def test_upgrade_pairs_calculate_units_and_value(catalog):
    doc = document(
        {"memory_gb": 32, "price": 10000}, {"memory_gb": 48, "price": 14000}, {"memory_gb": 64, "price": 13000},
        {"memory_gb": 48, "price": 16000, "ssd_gb": 1024}, {"memory_gb": 48, "price": 22000, "ssd_gb": 2048},
    )
    pairs = engine.upgrade_pairs(rank(doc, catalog)["priced"], DEFAULT)
    worthwhile = next(row for row in pairs if row["kind"] == "内存" and "32GB" in row["from"] and "48GB" in row["to"])
    assert worthwhile["cost"] == 4000 and worthwhile["pct"] == 0.4
    assert worthwhile["per_unit"] == "¥250 / GB" and worthwhile["verdict"] == "值得"
    fair = next(row for row in pairs if row["kind"] == "SSD" and "512GB" in row["from"] and "1TB" in row["to"])
    assert fair["cost"] == 2000 and fair["per_unit"] == "¥4,000 / TB"
    assert fair["verdict"] == "看情况" and fair["plus"].endswith("（台式机也可外接 SSD 扩容）")
    expensive = next(row for row in pairs if row["kind"] == "SSD" and "1TB" in row["from"] and "2TB" in row["to"])
    assert expensive["cost"] == 6000 and expensive["verdict"] == "不值"
    cheaper_high = next(row for row in pairs if row["kind"] == "内存" and "48GB" in row["from"] and "64GB" in row["to"])
    assert cheaper_high["cost"] == -1000 and cheaper_high["verdict"] == "高配不贵反便宜，直接选高配"


def test_same_laptop_spec_in_two_chassis_creates_distinct_candidates_and_upgrade(catalog):
    common = {"product": "MacBook Pro", "screen_in": 14, "ssd_gb": 1024}
    result = rank(document({**common, "chassis": OLED, "price": 18000},
                           {**common, "chassis": CLASSIC, "price": 19000}), catalog)
    assert len(result["ranked"]) == 2
    assert {entry["key"].chassis for entry in result["ranked"]} == {OLED, CLASSIC}
    row, = engine.upgrade_pairs(result["priced"], DEFAULT)
    assert row["kind"] == "模具" and "经典模具" in row["from"] and "PROLED 新模具" in row["to"]
    assert row["cost"] == -1000 and "散热与 7×24 常驻" in row["minus"]


def test_upgrade_graphics_uses_workload_and_share_without_changing_office_result():
    doc = document({"cpu_cores": 15, "gpu_cores": 16, "price": 15000}, {"price": 16400})
    candidates = rank(doc, mac.load_catalog())["priced"]
    light, = engine.upgrade_pairs(candidates, DEFAULT)
    photo, = engine.upgrade_pairs(candidates, DEFAULT, graphics_workload="本地 Photoshop")
    render, = engine.upgrade_pairs(candidates, DEFAULT, graphics_workload="本地 Blender GPU 渲染")
    render_only, = engine.upgrade_pairs(candidates, DEFAULT, graphics_workload="本地 Blender GPU 渲染", graphics_share=1)

    for row in (light, photo, render, render_only):
        assert row["gain_yuan"] == 0 and row["verdict"] == "不值"
        assert row["cost"] == 1400
    assert light["graphics_uplift"] is None and light["graphics_verdict"] == "不值"
    assert photo["graphics_uplift"] == pytest.approx(0.0334, abs=0.0001)
    assert photo["graphics_verdict"] == "不值"
    assert render["graphics_uplift"] == pytest.approx(0.1526, abs=0.0001)
    assert render["graphics_gain_yuan"] == pytest.approx(15000 * render["graphics_uplift"] / 2)
    assert render["graphics_verdict"] == "看情况"
    assert render_only["graphics_verdict"] == "值得"


def test_graphics_needs_comparable_chip_benchmarks_and_keeps_memory_assessment(catalog):
    doc = document({}, {"memory_gb": 64, "price": 19000},
                   {"chip": "M4 Pro", "cpu_cores": 12, "gpu_cores": 16, "price": 12000})
    rows = engine.upgrade_pairs(rank(doc, catalog)["priced"], DEFAULT, graphics_workload="本地 Photoshop")
    memory, chip = rows
    assert memory["graphics_gain_yuan"] == memory["gain_yuan"]
    assert chip["graphics_gain_yuan"] is None and chip["graphics_verdict"] == "缺少对照跑分"


def test_cpu_has_diminishing_returns_and_does_not_reward_gpu_or_bandwidth(catalog):
    pro = catalog["variants"][1]
    maxed = {**pro, "gb6_single": 4900, "gb6_multi": 40000}
    assert maxed["gb6_multi"] > pro["gb6_multi"] >= 24000
    assert engine.cpu_score(maxed)[0] - engine.cpu_score(pro)[0] <= 8
    max_catalog = deepcopy(catalog)
    max_catalog["variants"].append({**maxed, "id": "mini-max-test", "chip": "M5 Max"})
    doc = document({}, {"chip": "M5 Max", "price": 22496})
    entries = rank(doc, max_catalog)["ranked"]
    assert [entry["chip"] for entry in entries] == ["M5 Pro", "M5 Max"]
    a = deepcopy(entries[0])
    b = deepcopy(a)
    b["variant"].update(gpu_cores=100, bandwidth_gbs=999)
    b["key"] = b["key"]._replace(gpu_cores=100)
    assert engine.score_candidate(a, DEFAULT, engine.simulate()) == engine.score_candidate(b, DEFAULT, engine.simulate())


def test_experience_note_is_included_without_score_adjustment():
    portability = engine.DEFAULT_PORTABILITY
    variant = {"experience_adj": 0, "experience_note": "240Hz PWM 频闪提示"}
    score, note = engine.experience_score("MacBook Pro", 14, portability, variant)

    assert score == engine.EXPERIENCE_TABLE[portability][14]
    assert f"；{variant['experience_note']}" in note


def test_explanation_deltas_include_small_contributions_and_lookup_by_key(catalog):
    a, b = rank(document({"memory_gb": 64}, {"memory_gb": 65, "price": 16500}), catalog)["ranked"]
    diff = engine.compare(a, b, DEFAULT)
    assert diff["deltas"] and 0 < abs(diff["deltas"][0]["points"]) < 0.05
    assert sum(item["points"] for item in diff["deltas"]) + diff["price_points"] == pytest.approx(
        diff["overall_diff"], abs=1e-6)
    a_copy = {**a, "unrelated": True}
    assert engine.explain(a_copy, [a, b], engine.simulate(), DEFAULT)["versus"]["label"] == b["label"]


def test_state_filters_and_pareto_stay_stable_when_other_candidates_are_added(catalog):
    refurb = {"condition": "官翻", "price": 15000, "ssd_gb": 1024}
    inferior = {"price": 17000}
    used = {"condition": "二手", "price": 12000, "memory_gb": 64}
    original = rank(document(refurb, inferior, used), catalog)
    top, bottom = original["ranked"]
    assert top["stats"]["best"]["condition"] == "官翻"
    assert top["dominated_by"] is None and bottom["dominated_by"] == top["label"]
    assert original["excluded"][0]["excluded"] == "没有符合商品状态条件的报价"
    augmented = rank(document(refurb, inferior, used, {"memory_gb": 24, "price": 30000}), catalog)
    assert {item["key"]: item["score"] for item in augmented["ranked"]}[top["key"]] == top["score"]
    stale = document({"quoted_at": "2026-11-01T12:00:00+08:00"})
    assert any("可能过期" in flag for flag in rank(stale, catalog)["ranked"][0]["stats"]["flags"])
    assert rank(stale, catalog, hide_stale=True)["excluded"][0]["excluded"] == "报价已过期"


@pytest.mark.parametrize(("now_price", "latest", "message"), [
    (11000, "2026-12-01T12:00:00+08:00", "可以再等等"),
    (10200, "2026-12-01T12:00:00+08:00", "差不多可以下手"),
    (10050, "2026-12-01T12:00:00+08:00", "可以下手"),
    (11000, "2026-11-20T12:00:00+08:00", "先刷新价格"),
])
def test_buy_signal_historical_branches(catalog, now_price, latest, message):
    doc = document({"price": 10000, "quoted_at": "2026-11-01T12:00:00+08:00"},
                   {"price": now_price, "quoted_at": latest})
    assert engine.buy_signal(rank(doc, catalog)["ranked"][0]).startswith(message)


def test_buy_signal_single_accepted_quote_ignores_used_history(catalog):
    entry = rank(document({"price": 10000}, {"price": 5000, "condition": "二手"}), catalog)["ranked"][0]
    assert engine.buy_signal(entry).startswith("只有 1 条报价")


def test_discontinued_flag_uses_catalog_and_not_chip_generation(catalog):
    doc = document({}, {"chip": "M4 Pro", "memory_gb": 24, "cpu_cores": 12, "gpu_cores": 16},
                   {"chip": "M6", "memory_gb": 24, "cpu_cores": 12, "gpu_cores": 12})
    ranked = rank(doc, catalog)["ranked"]
    assert {entry["chip"]: entry["discontinued"] for entry in ranked} == {"M4 Pro": True, "M5 Pro": False, "M6": False}
    excluded, = rank(doc, catalog, accept_discontinued=False)["excluded"]
    assert excluded["chip"] == "M4 Pro" and excluded["excluded"] == "已设置不看停售机型"


def test_seed_candidate_explains_inferred_chassis_and_core_estimates():
    catalog = mac.load_catalog()
    doc, _ = mac.ensure_seed(at=AT)
    sim = engine.simulate()
    ranked = rank(doc, catalog)["ranked"]
    starter = next(entry for entry in ranked if entry["chip"] == "M4 Pro")
    assert starter["status"] == "待核实" and "按 12+16 低配估算" in starter["score"]["notes"]["cpu"]
    mbp14 = next(entry for entry in ranked if entry["product"] == "MacBook Pro" and entry["screen_in"] == 14)
    assert mbp14["status"] == "已核实" and mbp14["chassis_inferred"]
    assert "只存在于经典模具" in engine.explain(mbp14, ranked, sim, DEFAULT)["spec_notes"][0]
    after, _ = mac.add_quote(doc, {**mbp14["key"]._asdict(), "price": 23500}, at=AT)
    candidates = rank(after, catalog)["ranked"]
    merged, = [entry for entry in candidates if entry["key"] == mbp14["key"]]
    assert merged["stats"]["count"] == 2 and len(candidates) == 7
    assert engine.always_on_score("Mac mini", None, "M5 Pro", {"thermal_adj": 99})[0] == 100.0
