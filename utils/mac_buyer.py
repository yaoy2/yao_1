"""M37 Mac purchase desk: quote ledger, verified hardware catalog and price statistics."""

from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
import json
import math
from pathlib import Path
import re
from typing import NamedTuple
import uuid


REPO_PATH = "data/mac_buyer_quotes.json"
CATALOG_PATH = Path(__file__).resolve().parents[1] / "config" / "mac_buyer_catalog.json"
MAX_DOCUMENT_BYTES = 900_000
BEIJING = timezone(timedelta(hours=8))

PRODUCTS = ("Mac mini", "MacBook Pro", "Mac Studio")
MAIN_CHANNELS = ("拼多多", "京东")
OTHER_CHANNELS = ("苹果官网", "天猫/淘宝", "闲鱼", "线下门店", "其他")
CHANNELS = MAIN_CHANNELS + OTHER_CHANNELS + ("未知",)
DEFAULT_CONDITION = "全新"
CONDITIONS = (DEFAULT_CONDITION, "官翻", "二手", "未知")
REGIONS = ("国行", "海外版", "未知")
SOURCES = ("manual", "seed", "import")
TEXT_FIELDS = ("warranty", "shop", "url", "terms", "note")
ConfigKey = NamedTuple("ConfigKey", [("product", str), ("screen_in", int | None), ("chassis", str | None),
                                    ("chip", str), ("cpu_cores", int | None), ("gpu_cores", int | None),
                                    ("memory_gb", int), ("ssd_gb", int)])
CONFIG_FIELDS = ConfigKey._fields
QUOTE_FIELDS = (("id",) + CONFIG_FIELDS + ("price", "channel", "condition", "region") + TEXT_FIELDS
                + ("quoted_at", "created_at", "updated_at", "source"))
EDITABLE_FIELDS = CONFIG_FIELDS + ("price", "channel", "condition", "region") + TEXT_FIELDS + ("quoted_at",)
MIN_PRICE, MAX_PRICE = 1_000, 300_000
MAX_TEXT = 2_000
CHIP_PATTERN = r"M\d+( Pro| Max| Ultra)?"

# Seven quotes the user supplied before the tool existed.
SEED_AT = "2026-12-06T00:00:00+08:00"
SEED_NOTE = "初始报价（2026-12-06 记录，具体时刻未知）"
SEED_QUOTES = (
    {"product": "Mac mini", "screen_in": None, "chip": "M4 Pro", "cpu_cores": None, "gpu_cores": None,
     "memory_gb": 24, "ssd_gb": 512, "price": 7800, "note": SEED_NOTE + "；用户未提供 CPU/GPU 核心数"},
    {"product": "Mac mini", "screen_in": None, "chip": "M5 Pro", "cpu_cores": 18, "gpu_cores": 20,
     "memory_gb": 48, "ssd_gb": 512, "price": 16496, "note": SEED_NOTE},
    {"product": "Mac mini", "screen_in": None, "chip": "M5 Pro", "cpu_cores": 18, "gpu_cores": 20,
     "memory_gb": 48, "ssd_gb": 1024, "price": 18596, "note": SEED_NOTE},
    {"product": "Mac mini", "screen_in": None, "chip": "M5 Pro", "cpu_cores": 18, "gpu_cores": 20,
     "memory_gb": 64, "ssd_gb": 512, "price": 19696, "note": SEED_NOTE},
    {"product": "Mac mini", "screen_in": None, "chip": "M5 Pro", "cpu_cores": 18, "gpu_cores": 20,
     "memory_gb": 64, "ssd_gb": 2048, "price": 25796, "note": SEED_NOTE},
    {"product": "MacBook Pro", "screen_in": 14, "chip": "M4 Max", "cpu_cores": 14, "gpu_cores": 32,
     "memory_gb": 36, "ssd_gb": 1024, "price": 24347, "note": SEED_NOTE},
    {"product": "MacBook Pro", "screen_in": 16, "chip": "M4 Max", "cpu_cores": 16, "gpu_cores": 40,
     "memory_gb": 48, "ssd_gb": 1024, "price": 26000, "note": SEED_NOTE + "；用户原始记录标注 16+40 待核实"},
)


def now():
    return datetime.now(BEIJING).isoformat(timespec="seconds")


def parse_time(value):
    moment = datetime.fromisoformat(value)
    return moment if moment.tzinfo else moment.replace(tzinfo=BEIJING)


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def empty_document():
    return {"schema_version": 1, "revision": 0, "updated_at": now(), "seed_imported": False, "quotes": []}


def _optional_int(value, label, low, high):
    if value is None:
        return
    _require(type(value) is int and low <= value <= high, f"{label}无效。")


def validate_quote(quote):
    _require(type(quote) is dict and set(quote) == set(QUOTE_FIELDS), "报价字段不完整或版本不兼容。")
    _require(type(quote["id"]) is str and re.fullmatch(r"[a-f0-9]{32}", quote["id"]), "报价编号无效。")
    _require(quote["product"] in PRODUCTS, "产品类型无效。")
    if quote["product"] == "MacBook Pro":
        _require(type(quote["screen_in"]) is int and quote["screen_in"] in (14, 16),
                 "MacBook Pro 需要选择 14 或 16 英寸。")
        chassis = quote["chassis"]
        _require(chassis is None or type(chassis) is str and bool(chassis.strip()) and len(chassis) <= 40,
                 "机身模具无效。")
    else:
        _require(quote["screen_in"] is None, "只有 MacBook Pro 有屏幕尺寸。")
        _require(quote["chassis"] is None, "只有 MacBook Pro 可以记录机身模具。")
    _require(type(quote["chip"]) is str and re.fullmatch(CHIP_PATTERN, quote["chip"]), "芯片型号无效。")
    _optional_int(quote["cpu_cores"], "CPU 核心数", 4, 64)
    _optional_int(quote["gpu_cores"], "GPU 核心数", 4, 128)
    _require((quote["cpu_cores"] is None) == (quote["gpu_cores"] is None), "CPU 与 GPU 核心数需同时填写或同时未知。")
    _require(type(quote["memory_gb"]) is int and 8 <= quote["memory_gb"] <= 1024, "内存容量无效。")
    _require(type(quote["ssd_gb"]) is int and 128 <= quote["ssd_gb"] <= 16384, "SSD 容量无效。")
    _require(type(quote["price"]) is int and MIN_PRICE <= quote["price"] <= MAX_PRICE,
             f"报价需在 ¥{MIN_PRICE:,} 至 ¥{MAX_PRICE:,} 之间。")
    _require(quote["channel"] in CHANNELS, "价格来源无效。")
    _require(quote["condition"] in CONDITIONS, "商品状态无效。")
    _require(quote["region"] in REGIONS, "版本地区无效。")
    for field in TEXT_FIELDS:
        _require(type(quote[field]) is str and len(quote[field]) <= MAX_TEXT, "文字备注过长或格式无效。")
    for field in ("created_at", "updated_at") + (("quoted_at",) if quote["quoted_at"] is not None else ()):
        try:
            parse_time(quote[field])
        except (TypeError, ValueError):
            raise ValueError("报价时间格式无效。") from None
    _require(quote["source"] in SOURCES, "报价来源标记无效。")
    return quote


def validate_document(document):
    _require(type(document) is dict and set(document) == {"schema_version", "revision", "updated_at",
                                                           "seed_imported", "quotes"}, "报价账本结构无效。")
    _require(type(document["schema_version"]) is int and document["schema_version"] == 1, "报价账本版本不兼容。")
    _require(type(document["revision"]) is int and document["revision"] >= 0, "账本修订号无效。")
    _require(type(document["seed_imported"]) is bool, "初始化标记无效。")
    try:
        parse_time(document["updated_at"])
    except (TypeError, ValueError):
        raise ValueError("账本更新时间格式无效。") from None
    _require(type(document["quotes"]) is list, "报价列表无效。")
    ids = [validate_quote(quote)["id"] for quote in document["quotes"]]
    _require(len(ids) == len(set(ids)), "报价编号重复。")
    _require(len(serialize(document).encode("utf-8")) <= MAX_DOCUMENT_BYTES, "报价账本超出容量。")
    return document


def serialize(document):
    return json.dumps(document, ensure_ascii=False, indent=2) + "\n"


def _clean_fields(fields):
    _require(set(fields) <= set(EDITABLE_FIELDS), "包含不支持的报价字段。")
    cleaned = {}
    for field, value in fields.items():
        if field in TEXT_FIELDS:
            value = str(value or "").strip()
        elif field in ("price", "memory_gb", "ssd_gb", "cpu_cores", "gpu_cores", "screen_in") and value is not None:
            if type(value) is float and value.is_integer():
                value = int(value)
        cleaned[field] = value
    return cleaned


def new_quote(fields, at=None, source="manual"):
    stamp = at or now()
    condition = "未知" if source == "import" else DEFAULT_CONDITION
    quote = {"id": uuid.uuid4().hex, "screen_in": None, "chassis": None, "cpu_cores": None, "gpu_cores": None,
             "channel": "未知", "condition": condition, "region": "未知",
             "quoted_at": stamp, "created_at": stamp, "updated_at": stamp, "source": source}
    quote.update({field: "" for field in TEXT_FIELDS})
    quote.update(_clean_fields(fields))
    return validate_quote(quote)


def _commit(document, quotes, at=None, **extra):
    updated = deepcopy(document)
    updated.update(extra)
    updated["quotes"] = quotes
    updated["revision"] = document["revision"] + 1
    updated["updated_at"] = at or now()
    return validate_document(updated)


def add_quote(document, fields, at=None, source="manual"):
    quote = new_quote(fields, at=at, source=source)
    return _commit(document, deepcopy(document["quotes"]) + [quote], at), quote


def update_quote(document, quote_id, changes, at=None):
    quotes = deepcopy(document["quotes"])
    target = next((quote for quote in quotes if quote["id"] == quote_id), None)
    _require(target is not None, "没有找到这条报价，可能已被删除。")
    target.update(_clean_fields(changes))
    target["updated_at"] = at or now()
    validate_quote(target)
    return _commit(document, quotes, at)


def delete_quotes(document, quote_ids, at=None):
    """Remove the chosen quotes in one save; ids another device already removed are skipped."""
    ids = set(quote_ids)
    quotes = [quote for quote in document["quotes"] if quote["id"] not in ids]
    _require(len(quotes) < len(document["quotes"]), "选中的报价已被删除。")
    return _commit(document, deepcopy(quotes), at)


def ensure_seed(document=None, at=None):
    """Import the user's initial quotes exactly once, tracked by a durable marker."""
    document = deepcopy(document) if document is not None else empty_document()
    if document["seed_imported"]:
        return document, False
    stamp = at or now()
    seeded = [new_quote({**item, "quoted_at": None, "warranty": "未知"}, at=SEED_AT, source="seed")
              for item in SEED_QUOTES]
    return _commit(document, document["quotes"] + seeded, stamp, seed_imported=True), True


def stamp_seed_import(document, at=None):
    """Replace placeholder creation times when the initial quotes are first saved."""
    stamp = at or now()
    quotes = deepcopy(document["quotes"])
    for quote in quotes:
        if quote["source"] == "seed" and quote["created_at"] == SEED_AT:
            quote["created_at"] = stamp
            if parse_time(quote["updated_at"]) < parse_time(stamp):
                quote["updated_at"] = stamp
    return validate_document({**document, "quotes": quotes})


def check_transition(before, after):
    """Saves must move forward from the copy the page loaded."""
    validate_document(after)
    if before is not None:
        _require(after["revision"] > before["revision"], "账本修订号没有前进，未保存。")
        _require(not before["seed_imported"] or after["seed_imported"], "初始报价标记不能重置。")


# ---------------------------------------------------------------- configs

def config_key(item):
    return ConfigKey(**{field: item[field] for field in CONFIG_FIELDS})


def format_storage(gb):
    if gb >= 1024 and gb % 1024 == 0:
        return f"{gb // 1024}TB"
    return f"{gb}GB"


def format_product(product, screen_in):
    return f"MacBook Pro {screen_in}″" if product == "MacBook Pro" else product


def format_cores(cpu, gpu):
    return "核心数未知" if cpu is None else f"{cpu}+{gpu}"


def config_label(key):
    product = format_product(key.product, key.screen_in)
    if key.product == "MacBook Pro":
        product += f" {chassis_short(key.chassis)}"
    cores = format_cores(key.cpu_cores, key.gpu_cores)
    return f"{product} · {key.chip} {cores} · {key.memory_gb}GB · {format_storage(key.ssd_gb)}"


def chassis_short(chassis):
    return chassis.split("（", 1)[0] if chassis else "模具未知"


def chip_tier(chip):
    for tier in ("Ultra", "Max", "Pro"):
        if chip.endswith(tier):
            return tier
    return "标准"


def chip_generation(chip):
    match = re.match(r"M(\d+)", chip)
    return int(match.group(1)) if match else 0


# ---------------------------------------------------------------- catalog

_CATALOG_FIELDS = {"schema_version", "verified_at", "lineup_notes", "unverified", "variants", "third_party"}
_VARIANT_FIELDS = {
    "id", "product", "screen_in", "chassis", "release", "sold_new", "chip", "cpu_cores", "cpu_split",
    "gpu_cores", "memory_options", "bandwidth_gbs", "ssd_options", "display", "weight_kg", "ports",
    "external_displays", "battery", "gb6_single", "gb6_multi", "gb6_source", "power_idle_w",
    "power_max_w", "cn_price", "sources", "verified_at", "notes",
}
_OPTIONAL_FIELDS = {"experience_adj", "experience_note", "thermal_adj", "thermal_note"}
_PRICE_FIELDS = {"base_price", "base_memory_gb", "base_ssd_gb", "memory_add", "ssd_add", "source", "verified_at"}
_THIRD_PARTY_FIELDS = {"product", "metric", "value", "condition", "source", "url"}


def _string_list(value):
    return type(value) is list and all(type(item) is str for item in value)


def _positive_int(value):
    return type(value) is int and value > 0


def _number(value):
    return type(value) is int or type(value) is float and math.isfinite(value)


def _date(value, allow_month=False):
    if type(value) is not str:
        return False
    if allow_month and re.fullmatch(r"\d{4}-\d{2}", value):
        value += "-01"
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _validate_price(pricing):
    if pricing is None:
        return
    _require(type(pricing) is dict and set(pricing) == _PRICE_FIELDS, "官网价格字段无效。")
    for field in ("base_price", "base_memory_gb", "base_ssd_gb"):
        _require(_positive_int(pricing[field]), f"官网价格 {field} 无效。")
    for field in ("memory_add", "ssd_add"):
        amounts = pricing[field]
        _require(type(amounts) is dict and all(
            type(size) is str and re.fullmatch(r"[1-9][0-9]*", size) and type(amount) is int and amount >= 0
            for size, amount in amounts.items()
        ), f"官网价格 {field} 无效。")
    _require(type(pricing["source"]) is str and _date(pricing["verified_at"]), "官网价格来源或日期无效。")


def _validate_variant(variant):
    _require(type(variant) is dict and _VARIANT_FIELDS <= set(variant) <= _VARIANT_FIELDS | _OPTIONAL_FIELDS,
             "规格条目字段不完整或包含未知字段。")
    _require(type(variant["id"]) is str and variant["id"].strip(), "规格编号无效。")
    _require(variant["product"] in PRODUCTS, "规格产品无效。")
    screen = variant["screen_in"]
    if variant["product"] == "MacBook Pro":
        _require(type(screen) is int and screen in (14, 16), "规格屏幕尺寸无效。")
    else:
        _require(screen is None, "台式机规格不能包含屏幕尺寸。")
    _require(type(variant["chassis"]) is str and variant["chassis"].strip(), "规格模具无效。")
    _require(_date(variant["release"], allow_month=True) and _date(variant["verified_at"]), "规格日期无效。")
    _require(type(variant["sold_new"]) is bool, "在售标记无效。")
    _require(type(variant["chip"]) is str and re.fullmatch(CHIP_PATTERN, variant["chip"]), "规格芯片型号无效。")
    for field in ("cpu_cores", "gpu_cores"):
        _require(_positive_int(variant[field]), f"规格 {field} 无效。")
    for field in ("memory_options", "ssd_options"):
        sizes = variant[field]
        _require(type(sizes) is list and sizes and all(map(_positive_int, sizes)) and sizes == sorted(set(sizes)),
                 f"规格 {field} 必须为升序正整数列表。")
    for field in ("cpu_split", "display", "ports", "external_displays", "battery", "gb6_source"):
        _require(variant[field] is None or type(variant[field]) is str, f"规格 {field} 无效。")
    for field in ("bandwidth_gbs", "gb6_single", "gb6_multi"):
        _require(variant[field] is None or _positive_int(variant[field]), f"规格 {field} 无效。")
    for field in ("weight_kg", "power_idle_w", "power_max_w"):
        _require(variant[field] is None or _number(variant[field]) and variant[field] >= 0, f"规格 {field} 无效。")
    for field in ("experience_adj", "thermal_adj"):
        _require(_number(variant.get(field, 0)), f"规格 {field} 无效。")
    for field in ("notes", "experience_note", "thermal_note"):
        _require(type(variant.get(field, "")) is str, f"规格 {field} 无效。")
    _require(_string_list(variant["sources"]), "规格来源无效。")
    _validate_price(variant["cn_price"])


def validate_catalog(catalog):
    _require(type(catalog) is dict and set(catalog) == _CATALOG_FIELDS, "规格库字段不完整或版本不兼容。")
    _require(type(catalog["schema_version"]) is int and catalog["schema_version"] == 1, "规格库版本不兼容。")
    _require(_date(catalog["verified_at"]) and type(catalog["lineup_notes"]) is str
             and _string_list(catalog["unverified"]), "规格库说明或日期无效。")
    _require(type(catalog["variants"]) is list, "规格列表无效。")
    ids = set()
    for variant in catalog["variants"]:
        _validate_variant(variant)
        _require(variant["id"] not in ids, "规格编号重复。")
        ids.add(variant["id"])
    _require(type(catalog["third_party"]) is list, "第三方数据列表无效。")
    for item in catalog["third_party"]:
        _require(type(item) is dict and set(item) == _THIRD_PARTY_FIELDS
                 and all(type(value) is str for value in item.values()), "第三方数据字段无效。")
    return catalog


@lru_cache(maxsize=4)
def _read_catalog(path_text, mtime):
    with open(path_text, encoding="utf-8") as handle:
        return validate_catalog(json.load(handle))


def load_catalog(path=CATALOG_PATH):
    path = Path(path)
    return deepcopy(_read_catalog(str(path), path.stat().st_mtime_ns))


def variants(catalog, product=None, screen_in=None, chassis=None, chip=None):
    found = []
    for variant in catalog["variants"]:
        if product is not None and variant["product"] != product:
            continue
        if variant["product"] == "MacBook Pro":
            if screen_in is not None and variant["screen_in"] != screen_in:
                continue
            if chassis is not None and variant["chassis"] != chassis:
                continue
        if chip is not None and variant["chip"] != chip:
            continue
        found.append(variant)
    return found


def screen_options(catalog):
    return sorted({variant["screen_in"] for variant in variants(catalog, "MacBook Pro")})


def chassis_options(catalog, screen_in):
    earliest = {}
    for variant in variants(catalog, "MacBook Pro", screen_in):
        chassis, release = variant["chassis"], variant["release"]
        earliest[chassis] = min(earliest.get(chassis, release), release)
    return sorted(earliest, key=lambda chassis: (earliest[chassis], chassis))


def chip_options(catalog, product, screen_in=None, chassis=None):
    chips = {variant["chip"] for variant in variants(catalog, product, screen_in, chassis)}
    tier_order = {"标准": 0, "Pro": 1, "Max": 2, "Ultra": 3}
    return sorted(chips, key=lambda chip: (-chip_generation(chip), tier_order[chip_tier(chip)], chip))


def _core_pool(pool, cores):
    if cores is None:
        return pool
    return [variant for variant in pool if (variant["cpu_cores"], variant["gpu_cores"]) == tuple(cores)]


def core_options(catalog, product, screen_in, chassis, chip):
    pairs = {(variant["cpu_cores"], variant["gpu_cores"])
             for variant in variants(catalog, product, screen_in, chassis, chip)}
    return sorted(pairs)


def memory_options(catalog, product, screen_in, chassis, chip, cores=None):
    pool = _core_pool(variants(catalog, product, screen_in, chassis, chip), cores)
    return sorted({size for variant in pool for size in variant["memory_options"]})


def ssd_options(catalog, product, screen_in, chassis, chip, cores=None, memory_gb=None):
    pool = _core_pool(variants(catalog, product, screen_in, chassis, chip), cores)
    if memory_gb is not None:
        pool = [variant for variant in pool if memory_gb in variant["memory_options"]]
    return sorted({size for variant in pool for size in variant["ssd_options"]})


def _key_pool(catalog, key):
    return variants(catalog, key.product, key.screen_in, key.chassis, key.chip)


def _key_cores(key):
    return None if key.cpu_cores is None else (key.cpu_cores, key.gpu_cores)


def _capacity_matches(variant, key):
    return key.memory_gb in variant["memory_options"] and key.ssd_gb in variant["ssd_options"]


def resolve_key(catalog, key):
    if key.product != "MacBook Pro" or key.chassis is not None:
        return key
    compatible = _core_pool(_key_pool(catalog, key), _key_cores(key))
    chassis = {variant["chassis"] for variant in compatible if _capacity_matches(variant, key)}
    return key._replace(chassis=next(iter(chassis))) if len(chassis) == 1 else key


def find_variant(catalog, key):
    key = resolve_key(catalog, key)
    if key.cpu_cores is None or (key.product == "MacBook Pro" and key.chassis is None):
        return None
    return next((variant for variant in _core_pool(_key_pool(catalog, key), _key_cores(key))
                 if _capacity_matches(variant, key)), None)


def verify_config(catalog, key):
    """A user quote never confirms a spec by itself."""
    resolved = resolve_key(catalog, key)
    reasons, notes = [], []
    if key.product == "MacBook Pro" and key.chassis is None:
        if resolved.chassis is None:
            reasons.append("报价未写明机身模具")
        else:
            notes.append(f"报价未写明模具；按苹果官方规格，该配置只存在于{chassis_short(resolved.chassis)}")
    if key.cpu_cores is None:
        reasons.append("报价未写明 CPU/GPU 核心数")
    pool = _key_pool(catalog, resolved)
    if not pool:
        reasons.append(f"规格库未收录 {format_product(key.product, key.screen_in)} 的 {key.chip}")
    else:
        cores = _core_pool(pool, _key_cores(key))
        if not cores:
            reasons.append(f"{key.chip} 没有 {key.cpu_cores}+{key.gpu_cores} 这一核心组合")
        else:
            memory = [variant for variant in cores if key.memory_gb in variant["memory_options"]]
            if not memory:
                reasons.append(f"官方规格中该芯片不提供 {key.memory_gb}GB 内存")
            if not any(key.ssd_gb in variant["ssd_options"] for variant in (memory or cores)):
                reasons.append(f"官方规格中该机型不提供 {format_storage(key.ssd_gb)} SSD")
    return ("待核实" if reasons else "已核实"), reasons, notes


def scoring_variant(catalog, key):
    """Use the lowest compatible variant when cores or chassis cannot be verified."""
    key = resolve_key(catalog, key)
    exact = find_variant(catalog, key)
    if exact is not None:
        return exact, False
    pool = _key_pool(catalog, key)
    cores = _core_pool(pool, _key_cores(key))
    if cores and key.cpu_cores is not None and (key.product != "MacBook Pro" or key.chassis is not None):
        return cores[0], False
    pool = cores or pool
    compatible = [variant for variant in pool if _capacity_matches(variant, key)]
    memory = [variant for variant in pool if key.memory_gb in variant["memory_options"]]
    variant = min(compatible or memory or pool,
                  key=lambda item: (item["cpu_cores"], item["gpu_cores"], item["chassis"]), default=None)
    return variant, True


def official_price(catalog, key):
    """Apple China list price for a config, built from the verified base price plus option prices."""
    variant = find_variant(catalog, key)
    pricing = (variant or {}).get("cn_price")
    if not pricing:
        return None
    memory_add = pricing["memory_add"].get(str(key.memory_gb))
    ssd_add = pricing["ssd_add"].get(str(key.ssd_gb))
    if memory_add is None or ssd_add is None:
        return None
    return pricing["base_price"] + memory_add + ssd_add


# ---------------------------------------------------------------- statistics

def quote_time(quote):
    fallback = SEED_AT if quote["source"] == "seed" else quote["created_at"]
    return parse_time(quote["quoted_at"] or fallback)


def quote_has_time(quote):
    stamp = quote["quoted_at"]
    return stamp is not None and not _date(stamp)


def quote_time_label(quote):
    moment = quote_time(quote).astimezone(BEIJING)
    if quote["quoted_at"] is None:
        return f"{moment:%Y-%m-%d}（时刻未知）"
    if not quote_has_time(quote):
        return f"{moment:%Y-%m-%d}"
    return f"{moment:%Y-%m-%d %H:%M}"


def recorded_time_label(quote, seed_pending=False):
    if quote["source"] == "seed" and quote["created_at"] == SEED_AT:
        return "待入库" if seed_pending else "时间未知"
    moment = parse_time(quote["created_at"]).astimezone(BEIJING)
    return f"{moment:%Y-%m-%d %H:%M}"


def age_days(quote, at):
    current, quoted = parse_time(at), quote_time(quote)
    if quote["quoted_at"] is not None and not quote_has_time(quote):
        return (current.astimezone(BEIJING).date() - quoted.date()).days
    return (current - quoted).total_seconds() / 86400


def group_quotes(document, catalog):
    groups = {}
    for quote in document["quotes"]:
        groups.setdefault(resolve_key(catalog, config_key(quote)), []).append(quote)
    for quotes in groups.values():
        quotes.sort(key=lambda quote: (quote_time(quote), quote["created_at"]))
    return groups


def config_stats(quotes, at, valid_days=7, conditions=("全新", "未知")):
    """Price facts for one configuration; quotes must be sorted oldest first."""
    ordered = sorted(quotes, key=lambda quote: (quote_time(quote), quote["created_at"]))
    latest_by_channel = {}
    for quote in ordered:
        latest_by_channel[quote["channel"]] = quote
    accepted = [quote for quote in ordered if quote["condition"] in conditions]
    history = accepted or ordered
    prices = [quote["price"] for quote in history]
    fresh = [quote for quote in accepted if age_days(quote, at) <= valid_days]
    stale = not fresh
    pool = fresh or accepted[-1:]
    best = min(pool, key=lambda quote: (quote["price"], -quote_time(quote).timestamp())) if pool else None
    latest = ordered[-1]
    current = history[-1]
    previous = history[-2] if len(history) > 1 else None
    channel_prices = [quote["price"] for quote in latest_by_channel.values()]
    flags = []
    if best is not None:
        if stale:
            flags.append(f"最近报价已超过 {valid_days} 天，可能过期")
        if best["condition"] == "未知":
            flags.append("商品状态未填写")
        if best["channel"] == "未知":
            flags.append("渠道未知")
        if best["quoted_at"] is None:
            flags.append("报价时间未知")
        if best["region"] == "海外版":
            flags.append("海外版")
    return {
        "count": len(ordered),
        "accepted_count": len(accepted),
        "best": best,
        "price": best["price"] if best else None,
        "stale": stale,
        "flags": flags,
        "latest": latest,
        "latest_by_channel": latest_by_channel,
        "hist_low": min(prices),
        "hist_high": max(prices),
        "hist_avg": round(sum(prices) / len(prices)),
        "last_updated": max(quote["updated_at"] for quote in ordered),
        "change": None if previous is None else current["price"] - previous["price"],
        "change_pct": None if previous is None else (current["price"] - previous["price"]) / previous["price"],
        "gap_to_low": current["price"] - min(prices),
        "channel_spread": (max(channel_prices) - min(channel_prices)) if len(channel_prices) > 1 else 0,
    }


def save_feedback(document_before, quote, catalog):
    """Compare a just-saved quote with the history of the same configuration before it was added."""
    key = resolve_key(catalog, config_key(quote))
    history = [item["price"] for item in document_before["quotes"]
               if resolve_key(catalog, config_key(item)) == key]
    if not history:
        return "这是该配置的第一条报价。"
    low = min(history)
    delta = quote["price"] - low
    if delta < 0:
        return f"比该配置此前历史最低价 ¥{low:,} 低 ¥{-delta:,}，创新低。"
    if delta == 0:
        return f"与该配置历史最低价 ¥{low:,} 持平。"
    return f"比该配置历史最低价 ¥{low:,} 高 ¥{delta:,}（+{delta / low:.1%}）。"
