from copy import deepcopy
import json

import pytest

from utils import mac_buyer as mac


AT = "2026-12-06T18:00:00+08:00"
CLASSIC = "经典模具（Liquid Retina XDR）"
OLED = "PROLED 新模具（OLED）"


def variant(vid, **changes):
    data = {
        "id": vid, "product": "Mac mini", "screen_in": None, "chassis": "2024 款机身",
        "release": "2026-08", "sold_new": True, "chip": "M5 Pro", "cpu_cores": 18,
        "cpu_split": "6P+12E", "gpu_cores": 20, "memory_options": [24, 32, 48, 64],
        "bandwidth_gbs": 307, "ssd_options": [512, 1024, 2048], "display": None, "weight_kg": 0.73,
        "ports": None, "external_displays": None, "battery": None,
        "gb6_single": 4200, "gb6_multi": 26600, "gb6_source": "Geekbench",
        "power_idle_w": 6, "power_max_w": 145, "cn_price": None,
        "sources": ["https://example.test/spec"], "verified_at": "2026-12-06", "notes": "",
    }
    data.update(changes)
    return data


@pytest.fixture
def catalog():
    laptop = {"product": "MacBook Pro", "screen_in": 14, "chassis": CLASSIC, "release": "2024-10-30"}
    return mac.validate_catalog({
        "schema_version": 1, "verified_at": "2026-12-06", "lineup_notes": "测试规格", "unverified": [],
        "third_party": [],
        "variants": [
            variant("mini-m6", chip="M6", cpu_cores=12, gpu_cores=12, memory_options=[16, 24, 32],
                    ssd_options=[256, 512, 1024], gb6_single=4130, gb6_multi=16500),
            variant("mini-m5-pro", cn_price={"base_price": 10999, "base_memory_gb": 24, "base_ssd_gb": 512,
                                             "memory_add": {"24": 0, "48": 3000}, "ssd_add": {"512": 0, "1024": 1500},
                                             "source": "https://example.test/price", "verified_at": "2026-12-06"}),
            variant("mini-m4-pro-low", chip="M4 Pro", sold_new=False, cpu_cores=12, gpu_cores=16,
                    memory_options=[24, 48, 64], gb6_single=3900, gb6_multi=22400),
            variant("mini-m4-pro-high", chip="M4 Pro", sold_new=False, cpu_cores=14, gpu_cores=20,
                    memory_options=[24, 48, 64]),
            variant("mbp14-m6", **{**laptop, "chip": "M6", "cpu_cores": 12, "gpu_cores": 12, "release": "2026-08-25"}),
            variant("mbp14-pro-classic", **laptop),
            variant("mbp14-pro-oled", **{**laptop, "chassis": OLED, "release": "2026-10-27",
                                       "experience_note": "屏幕频闪提示", "thermal_adj": -2, "thermal_note": "；散热修正"}),
            variant("mbp14-max", **{**laptop, "chip": "M4 Max", "sold_new": False, "cpu_cores": 14,
                                   "gpu_cores": 32, "memory_options": [36], "ssd_options": [1024]}),
            variant("mbp16-max", **{**laptop, "screen_in": 16, "chip": "M4 Max", "sold_new": False,
                                   "cpu_cores": 16, "gpu_cores": 40, "memory_options": [48], "ssd_options": [1024]}),
        ],
    })


def fields(**changes):
    return {
        "product": "Mac mini", "chip": "M5 Pro", "cpu_cores": 18, "gpu_cores": 20,
        "memory_gb": 48, "ssd_gb": 512, "price": 16496, "channel": "拼多多", "condition": "全新",
        **changes,
    }


def document(*rows):
    result = mac.empty_document()
    for row in rows:
        result, _ = mac.add_quote(result, fields(**row), at=AT)
    return result


def test_catalog_options_are_linked_by_chassis_cores_and_memory(catalog):
    mini = ("Mac mini", None, None)
    assert mac.screen_options(catalog) == [14, 16]
    assert mac.chassis_options(catalog, 14) == [CLASSIC, OLED]
    assert mac.chip_options(catalog, "MacBook Pro", 14, CLASSIC) == ["M6", "M5 Pro", "M4 Max"]
    assert mac.chip_options(catalog, "MacBook Pro", 14, OLED) == ["M5 Pro"]
    assert mac.chip_options(catalog, "Mac mini", None, "忽略") == mac.chip_options(catalog, *mini)
    assert mac.core_options(catalog, *mini, "M4 Pro") == [(12, 16), (14, 20)]
    assert mac.memory_options(catalog, *mini, "M4 Pro", (12, 16)) == [24, 48, 64]
    assert mac.memory_options(catalog, *mini, "M4 Pro", (99, 99)) == []
    assert mac.ssd_options(catalog, *mini, "M6", (12, 12), 24) == [256, 512, 1024]
    assert mac.ssd_options(catalog, *mini, "M6", (12, 12), 48) == []


def test_roundtrip_and_duplicate_configuration_do_not_overwrite(catalog):
    result = document({"price": 12000, "note": "小票"}, {"price": 12500})
    loaded = mac.validate_document(json.loads(mac.serialize(result)))
    assert loaded == result
    quotes = next(iter(mac.group_quotes(loaded, catalog).values()))
    assert [q["price"] for q in quotes] == [12000, 12500]
    assert len({q["id"] for q in quotes}) == 2
    edited = mac.update_quote(loaded, quotes[1]["id"], {"price": 11900}, AT)
    deleted = mac.delete_quotes(edited, [quotes[0]["id"], "already-gone"], AT)
    assert [q["price"] for q in deleted["quotes"]] == [11900]
    assert deleted["revision"] == loaded["revision"] + 2
    assert quotes[1]["price"] == 12500
    with pytest.raises(ValueError):
        mac.delete_quotes(deleted, [quotes[0]["id"]], AT)


@pytest.mark.parametrize("changes", [{"chassis": CLASSIC},
                                    {"product": "MacBook Pro", "screen_in": 14, "chassis": " "},
                                    {"product": "MacBook Pro", "screen_in": 14, "chassis": "x" * 41}])
def test_quote_chassis_validation(changes):
    with pytest.raises(ValueError):
        mac.new_quote(fields(**changes), AT)


def test_current_prices_staleness_and_recent_channels():
    result = document(
        {"price": 10200, "quoted_at": "2026-11-01T12:00:00+08:00"},
        {"price": 12000, "quoted_at": "2026-12-03T12:00:00+08:00"},
        {"price": 13000, "channel": "京东", "quoted_at": "2026-12-05T12:00:00+08:00"},
    )
    stats = mac.config_stats(result["quotes"], AT)
    assert stats["price"] == 12000 and not stats["stale"]
    assert {key: value["price"] for key, value in stats["latest_by_channel"].items()} == {"拼多多": 12000, "京东": 13000}
    stale = mac.config_stats(result["quotes"], "2026-12-30T18:00:00+08:00")
    assert stale["stale"] and stale["price"] == 13000
    assert any("可能过期" in flag for flag in stale["flags"])


def test_history_uses_accepted_conditions_and_falls_back_only_for_statistics():
    result = document({"price": 10000}, {"price": 11000}, {"price": 5000, "condition": "二手", "channel": "闲鱼"})
    stats = mac.config_stats(result["quotes"], AT, conditions=("全新",))
    assert (stats["hist_low"], stats["hist_high"], stats["hist_avg"]) == (10000, 11000, 10500)
    assert (stats["gap_to_low"], stats["change"], stats["change_pct"]) == (1000, 1000, 0.1)
    assert stats["count"] == 3 and stats["accepted_count"] == 2
    assert stats["latest_by_channel"]["闲鱼"]["price"] == 5000
    fallback = mac.config_stats(result["quotes"], AT, conditions=("官翻",))
    assert fallback["best"] is None
    assert (fallback["hist_low"], fallback["hist_high"], fallback["hist_avg"], fallback["change"]) == (5000, 11000, 8667, -6000)


def test_date_only_quotes_stay_valid_for_the_last_calendar_day():
    quote = document({"quoted_at": "2026-12-05"})["quotes"][0]
    assert mac.quote_time_label(quote) == "2026-12-05"
    assert not mac.config_stats([quote], "2026-12-12T21:00:00+08:00")["stale"]
    assert mac.config_stats([quote], "2026-12-13T00:00:00+08:00")["stale"]


def test_verification_prioritizes_confirmed_facts_and_never_mutates_catalog(catalog):
    snapshot = deepcopy(catalog)
    partial = mac.config_key(mac.new_quote(fields(product="MacBook Pro", screen_in=14, chip="M4 Max",
                                                   memory_gb=36, ssd_gb=1024, cpu_cores=None, gpu_cores=None), AT))
    status, reasons, notes = mac.verify_config(catalog, partial)
    assert status == "待核实"
    assert reasons == ["报价未写明 CPU/GPU 核心数"]
    assert notes == ["报价未写明模具；按苹果官方规格，该配置只存在于经典模具"]
    confirmed = partial._replace(cpu_cores=14, gpu_cores=32)
    assert mac.verify_config(catalog, confirmed) == ("已核实", [], notes)
    ambiguous = confirmed._replace(chip="M5 Pro", cpu_cores=18, gpu_cores=20, memory_gb=48)
    assert mac.verify_config(catalog, ambiguous) == ("待核实", ["报价未写明机身模具"], [])
    assert mac.scoring_variant(catalog, ambiguous)[0]["chassis"] == OLED
    assert mac.scoring_variant(catalog, ambiguous)[1] is True
    assert mac.official_price(catalog, ambiguous) is None
    key = mac.config_key(mac.new_quote(fields(memory_gb=96), AT))
    assert mac.verify_config(catalog, key) == ("待核实", ["官方规格中该芯片不提供 96GB 内存"], [])
    unknown = key._replace(chip="M99", cpu_cores=None, gpu_cores=None)
    status, reasons, _ = mac.verify_config(catalog, unknown)
    assert status == "待核实" and reasons == ["报价未写明 CPU/GPU 核心数", "规格库未收录 Mac mini 的 M99"]
    assert catalog == snapshot


def test_catalog_validation_real_file_and_invalid_fields(catalog):
    assert mac.validate_catalog(mac.load_catalog())["schema_version"] == 1
    invalid = deepcopy(catalog)
    invalid["variants"][0].pop("cpu_split")
    with pytest.raises(ValueError, match="字段"):
        mac.validate_catalog(invalid)
    invalid = deepcopy(catalog)
    invalid["variants"][1]["id"] = invalid["variants"][0]["id"]
    with pytest.raises(ValueError, match="编号重复"):
        mac.validate_catalog(invalid)
    invalid = deepcopy(catalog)
    invalid["variants"][0]["ssd_options"] = [512, 256]
    with pytest.raises(ValueError, match="升序正整数"):
        mac.validate_catalog(invalid)
    invalid = deepcopy(catalog)
    invalid["variants"][1]["cn_price"]["memory_add"]["48"] = "3000"
    with pytest.raises(ValueError, match="memory_add"):
        mac.validate_catalog(invalid)


def test_official_price_uses_exact_config_and_requires_both_prices(catalog):
    key = mac.ConfigKey("Mac mini", None, None, "M5 Pro", 18, 20, 48, 1024)
    assert mac.official_price(catalog, key) == 15499
    assert mac.official_price(catalog, key._replace(memory_gb=64)) is None
    assert mac.official_price(catalog, key._replace(ssd_gb=2048)) is None
    assert mac.official_price(catalog, key._replace(cpu_cores=None, gpu_cores=None)) is None
    real = mac.load_catalog()
    assert mac.official_price(real, key) == 21249
    assert mac.official_price(real, key._replace(memory_gb=64, ssd_gb=2048)) == 27999
    assert mac.official_price(real, key._replace(product="MacBook Pro", screen_in=14, chassis=OLED)) == 29999


def test_seed_fields_and_resolved_history_use_original_quotes():
    result, imported = mac.ensure_seed(at=AT)
    again, repeated = mac.ensure_seed(result, at=AT)
    assert imported and not repeated and result == again and again["seed_imported"]
    assert len(again["quotes"]) == 7
    for quote in again["quotes"]:
        assert all(quote[name] == "未知" for name in ("channel", "region", "warranty"))
        assert quote["condition"] == "全新"
        assert quote["quoted_at"] is None and quote["chassis"] is None and quote["source"] == "seed"
        assert mac.quote_time_label(quote) == "2026-12-06（时刻未知）"
    starter, *middle, mbp14, mbp16 = again["quotes"]
    assert starter["cpu_cores"] is None and starter["gpu_cores"] is None
    assert starter["note"] == mac.SEED_NOTE + "；用户未提供 CPU/GPU 核心数"
    assert all(quote["note"] == mac.SEED_NOTE for quote in [*middle, mbp14])
    assert mbp16["note"] == mac.SEED_NOTE + "；用户原始记录标注 16+40 待核实"
    real = mac.load_catalog()
    for quote in (mbp14, mbp16):
        raw = mac.config_key(quote)
        assert mac.resolve_key(real, raw).chassis == CLASSIC and quote["chassis"] is None
        status, reasons, notes = mac.verify_config(real, raw)
        assert status == "已核实" and not reasons and "只存在于经典模具" in notes[0]
    raw = mac.config_key(mbp14)
    fields_with_chassis = {field: raw._asdict()[field] for field in mac.CONFIG_FIELDS}
    fields_with_chassis.update(chassis=CLASSIC, price=23000)
    after, added = mac.add_quote(again, fields_with_chassis, at=AT)
    assert "低 ¥1,347，创新低" in mac.save_feedback(again, added, real)
    assert len(mac.group_quotes(after, real)[mac.resolve_key(real, raw)]) == 2
