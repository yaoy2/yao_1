from datetime import datetime
from io import BytesIO
import json

import pytest
from PIL import Image

from utils import pubg_vault as vault


AT = "2026-12-09T22:00:00+08:00"
MOMENT = datetime(2026, 12, 9, 22, 0, tzinfo=vault.BEIJING)


def png(size=(40, 30), color=(200, 40, 90)):
    buffer = BytesIO()
    Image.new("RGB", size, color).save(buffer, "PNG")
    return buffer.getvalue()


@pytest.mark.parametrize("text, expected", [
    ("粉梦长眠 - 德拉贡诺夫 Lv.1", ("粉梦长眠", "德拉贡诺夫", 1, None)),
    ("最后的小夜曲 - M24", ("最后的小夜曲", "M24", None, None)),
    ("9/10级 宇宙之力 - KAR98K", ("宇宙之力", "KAR98K", 9, 10)),
    ("时空使者 - M416 2/10级", ("时空使者", "M416", 2, 10)),
    ("弥诺陶洛斯－AUG 2级", ("弥诺陶洛斯", "AUG", 2, None)),
    ("黑夜行者 - SCAR-L", ("黑夜行者", "SCAR-L", None, None)),
    ("只有皮肤名", ("只有皮肤名", "", None, None)),
])
def test_parse_weapon_line_reads_game_labels(text, expected):
    item = vault.parse_weapon_line(text)
    assert (item["skin"], item["gun"], item["level"], item["max_level"]) == expected


def test_parse_rejects_empty_and_impossible_levels():
    with pytest.raises(ValueError):
        vault.parse_weapon_line("Lv.3")
    with pytest.raises(ValueError):
        vault.parse_weapon_line("宇宙之力 - KAR98K 11/10级")
    assert vault.parse_weapon_lines("\n  \n") == []


def test_gcoins_sort_soonest_expiry_first_and_hide_expired_or_used():
    document = vault.empty_document()
    for amount, expires in ((300, "2026-12-30 23:59"), (100, "2026-12-11 12:00"), (900, None),
                            (50, "2026-12-01 00:00"), (200, "2026-12-15 08:00")):
        document = vault.add_gcoin(document, amount, expires, at=AT)
    used = next(entry for entry in document["gcoins"] if entry["amount"] == 200)
    document = vault.update_gcoin(document, used["id"], status="已用完", at=AT)
    live, closed = vault.sorted_gcoins(document, MOMENT)
    assert [entry["amount"] for entry in live] == [100, 300, 900]
    assert {entry["amount"] for entry in closed} == {50, 200}
    summary = vault.gcoin_summary(document, MOMENT)
    assert summary == {"total": 1300, "soon_total": 100, "next": live[0]}
    assert vault.remaining_label(live[0], MOMENT) == "剩 1 天"
    assert vault.urgency(live[0], MOMENT) == "red"
    assert vault.urgency(live[1], MOMENT) == "green"
    assert vault.remaining_label(live[2], MOMENT) == "不过期"


def test_days_left_map_to_the_game_08_00_expiry_shown_in_the_screenshot():
    seen = datetime(2026, 12, 9, 22, 58, tzinfo=vault.BEIJING)
    assert vault.expiry_from_choice("7天", seen) == {"expires_at": "2026-12-17 08:00", "open_ended": False}
    assert vault.expiry_from_choice("15天", seen) == {"expires_at": "2026-12-25 08:00", "open_ended": False}
    assert vault.expiry_from_choice("31+天", seen) == {"expires_at": "2027-01-10 08:00", "open_ended": True}
    assert vault.expiry_from_choice("其他天数", seen, 3)["expires_at"] == "2026-12-13 08:00"
    morning = datetime(2026, 12, 9, 7, 30, tzinfo=vault.BEIJING)
    assert vault.expiry_from_choice("7天", morning)["expires_at"] == "2026-12-16 08:00"
    with pytest.raises(ValueError):
        vault.expiry_from_choice("其他天数", seen)
    document = vault.empty_document()
    for amount, choice in ((9880, "31+天"), (500, "7天"), (400, "15天")):
        expiry = vault.expiry_from_choice(choice, seen)
        document = vault.add_gcoin(document, amount, expiry["expires_at"], expiry["open_ended"], at=AT)
    live, closed = vault.sorted_gcoins(document, seen)
    assert [entry["amount"] for entry in live] == [500, 400, 9880] and not closed
    assert [vault.remaining_label(entry, seen) for entry in live] == ["剩 7 天", "剩 15 天", "剩 31+ 天"]
    assert vault.registered_label(live[0]) == "12-09 22:00"
    later = datetime(2027, 1, 11, 9, 0, tzinfo=vault.BEIJING)
    live, closed = vault.sorted_gcoins(document, later)
    assert [entry["amount"] for entry in live] == [9880]
    assert vault.remaining_label(live[0], later) == "到期待核对" and vault.urgency(live[0], later) == "orange"


def test_first_release_gcoin_rows_are_upgraded_on_read():
    document = vault.add_gcoin(vault.empty_document(), 100, None, note="旧备注", at=AT)
    raw = json.loads(vault.serialize(document))
    entry = raw["gcoins"][0]
    del entry["open_ended"]
    entry["source"] = "活动奖励"
    upgraded = vault.validate_document(vault.upgrade_document(raw))
    assert upgraded["gcoins"][0]["note"] == "活动奖励；旧备注" and upgraded["gcoins"][0]["open_ended"] is False


def test_obtain_then_decompose_moves_inventory_and_keeps_history():
    document = vault.empty_document()
    document = vault.record_obtained(document, "2026-12-01", vault.parse_weapon_lines(
        "粉梦长眠 - 德拉贡诺夫 Lv.1\n最后的小夜曲 - M24 Lv.1"), at=AT)
    assert [w["obtained_on"] for w in vault.held_weapons(document)] == ["2026-12-01", "2026-12-01"]
    ids = [w["id"] for w in document["weapons"]]
    document = vault.record_decomposed(document, "2026-12-09", ids, vault.parse_weapon_lines("库存外 - AKM"),
                                       note="分解", at=AT)
    assert not vault.held_weapons(document)
    assert {w["decomposed_on"] for w in vault.decomposed_weapons(document)} == {"2026-12-09"}
    latest = vault.sorted_events(document)[0]
    assert latest["kind"] == "分解" and len(latest["items"]) == 3
    assert latest["items"][2]["weapon_id"] is None
    with pytest.raises(ValueError):
        vault.record_decomposed(document, "2026-12-10", ids[:1], at=AT)
    assert document["revision"] == 2


def test_weapon_inventory_sorts_by_level_and_toggles_status():
    document = vault.add_weapons(vault.empty_document(), vault.parse_weapon_lines(
        "萌系暴击 - MINI14 1/10级\n宇宙之力 - KAR98K 9/10级\n时空使者 - M416 2/10级"), at=AT)
    held = vault.held_weapons(document)
    assert [w["level"] for w in held] == [9, 2, 1]
    document = vault.update_weapon(document, held[0]["id"], status="已分解", at=AT)
    assert vault.decomposed_weapons(document)[0]["decomposed_on"] is not None
    document = vault.update_weapon(document, held[0]["id"], status="持有", at=AT)
    assert len(vault.held_weapons(document)) == 3
    with pytest.raises(ValueError):
        vault.update_weapon(document, held[0]["id"], level=11, at=AT)


def test_notes_search_and_validation():
    document = vault.add_note(vault.empty_document(), "2026-12-09 21:30", "吃鸡", "沙漠图第一", [], at=AT)
    document = vault.add_note(document, "2026-12-08 20:00", "", "雨林 3 杀", [], at=AT)
    assert [n["at"] for n in vault.sorted_notes(document)] == ["2026-12-09 21:30", "2026-12-08 20:00"]
    assert [n["title"] for n in vault.sorted_notes(document, "沙漠")] == ["吃鸡"]
    with pytest.raises(ValueError):
        vault.add_note(document, "2026-12-09 21:30", "", "", [], at=AT)
    with pytest.raises(ValueError):
        vault.add_note(document, "2026-12-09 21:30", "x", "", ["data/other/a.png"], at=AT)


def test_document_rejects_unknown_fields_and_checks_revision_order():
    document = vault.add_gcoin(vault.empty_document(), 10, None, at=AT)
    broken = dict(document, extra=1)
    with pytest.raises(ValueError):
        vault.validate_document(broken)
    vault.check_transition(None, document)
    newer = vault.add_gcoin(document, 20, None, at=AT)
    vault.check_transition(document, newer)
    with pytest.raises(ValueError):
        vault.check_transition(newer, document)


def test_prepare_shot_keeps_small_png_and_shrinks_large_images():
    data = png()
    assert vault.prepare_shot(data) == (data, "png")
    noisy = Image.effect_noise((2600, 2600), 90).convert("RGB")
    buffer = BytesIO()
    noisy.save(buffer, "PNG")
    shrunk, extension = vault.prepare_shot(buffer.getvalue())
    assert extension == "jpg" and len(shrunk) <= vault.MAX_SHOT_BYTES
    with pytest.raises(ValueError):
        vault.prepare_shot(b"not an image")
    path = vault.shot_path(data, "png")
    assert vault.SHOT_PATTERN.fullmatch(path) and vault.shot_matches(path, data)
    assert not vault.shot_matches(path, shrunk)
