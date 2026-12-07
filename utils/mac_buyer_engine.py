"""M37 deterministic recommendation engine.

Every number here is a documented rule, not an LLM judgement:
memory simulator -> per-dimension scores (0-100) -> weighted overall score.
Price is scored on fixed anchors so adding or removing a candidate never
changes another candidate's score.
"""

from itertools import combinations
import math

from utils import mac_buyer as mac


# ---------------------------------------------------------------- memory simulator

MUSIC_OPTIONS = ("关闭", "偶尔", "常开")
LOCAL_MODEL_OPTIONS = {"关闭": 0.0, "偶尔跑 7–8B 量化小模型": 6.0, "偶尔跑 14B 量化模型": 10.5}
SIM_DEFAULTS = {
    "tabs": 15, "docs": 10, "ai_apps": 4, "agents": 3,
    "wechat": True, "qq": True, "dingtalk": True,
    "docker": True, "docker_budget_gb": 4.0, "cu_browsers": 2,
    "music": "偶尔", "local_model": "关闭",
}
CONCURRENCY = 0.6     # share of per-app spikes assumed to coincide
MIN_FILL = 0.85       # typical load should fit in 85% of RAM
COMFORT_FILL = 0.80   # heavy peak should fit in 80% of RAM (memory pressure stays green)
GROWTH = 1.2          # ~4 years of heavier apps and more parallel agents
MEMORY_SIZES = (8, 16, 18, 24, 32, 36, 48, 64, 96, 128, 192, 256, 512)


def simulate(params=None):
    p = {**SIM_DEFAULTS, **(params or {})}
    items = []

    def add(label, typical, peak, kind="app"):
        items.append({"label": label, "typical": round(typical, 2), "peak": round(peak, 2), "kind": kind})

    add("macOS 与系统后台", 4.0, 6.0)
    if p["tabs"]:
        add(f"浏览器 {p['tabs']} 个标签页", 0.6 + 0.10 * p["tabs"], 1.0 + 0.20 * p["tabs"])
    if p["docs"]:
        add(f"办公文档 {p['docs']} 个", 0.4 + 0.06 * p["docs"], 0.8 + 0.20 * p["docs"])
    if p["ai_apps"]:
        add(f"AI 桌面应用 {p['ai_apps']} 个", 0.75 * p["ai_apps"], 1.25 * p["ai_apps"])
    if p["agents"]:
        add(f"并行 Agent {p['agents']} 个（命令行、工具调用、代码执行）", 0.3 * p["agents"], 0.8 * p["agents"])
    for key, label, typical, peak in (("wechat", "微信", 0.6, 1.2), ("qq", "QQ", 0.5, 1.0),
                                      ("dingtalk", "钉钉", 0.8, 1.6)):
        if p[key]:
            add(label, typical, peak)
    if p["docker"]:
        budget = float(p["docker_budget_gb"])
        add(f"Docker（内存上限 {budget:g}GB）", 0.8 + 0.6 * budget, 1.0 + budget)
    if p["cu_browsers"]:
        add(f"Computer Use 额外浏览器 {p['cu_browsers']} 个", 1.0 * p["cu_browsers"], 2.0 * p["cu_browsers"])
    if p["music"] == "偶尔":
        add("音乐 / 影音（偶尔）", 0.0, 0.4)
    elif p["music"] == "常开":
        add("音乐 / 影音（常开）", 0.3, 0.5)
    model_gb = LOCAL_MODEL_OPTIONS[p["local_model"]]
    if model_gb:
        add(f"本地模型（{p['local_model']}，加载时整块占用）", 0.0, model_gb, kind="model")

    typical = sum(item["typical"] for item in items)
    spikes = sum(item["peak"] - item["typical"] for item in items if item["kind"] == "app")
    peak = typical + CONCURRENCY * spikes + model_gb
    long_term = peak * GROWTH

    def smallest(need, fill):
        return next((size for size in MEMORY_SIZES if size * fill >= need), MEMORY_SIZES[-1])

    result = {
        "params": p, "items": items,
        "typical": round(typical, 1), "peak": round(peak, 1), "long_term": round(long_term, 1),
        "min_gb": smallest(typical, MIN_FILL), "comfort_gb": smallest(peak, COMFORT_FILL),
        "long_term_gb": smallest(long_term, COMFORT_FILL),
    }
    result["headroom"] = [{"size": size, "typical_free": round(size - typical, 1), "peak_free": round(size - peak, 1),
                           "level": memory_level(size, result)} for size in (16, 24, 32, 36, 48, 64, 96, 128)]
    spikes_sorted = sorted(items, key=lambda item: item["peak"] - item["typical"], reverse=True)
    result["pressure"] = [f"{item['label']}：峰值比常态多约 {item['peak'] - item['typical']:.1f}GB"
                          for item in spikes_sorted[:3] if item["peak"] > item["typical"]]
    return result


def memory_level(size, sim):
    if size * MIN_FILL < sim["typical"]:
        return "不足：日常负载就会频繁交换"
    if size * COMFORT_FILL < sim["peak"]:
        return "可用：重度并发时会压缩/交换"
    if size * COMFORT_FILL < sim["long_term"]:
        return "舒适：当前峰值有余量"
    if size * COMFORT_FILL < sim["long_term"] * 1.5:
        return "长期舒适：留足几年增长"
    return "明显过剩：多出的容量很难用上"


def _interpolate(x, anchors):
    if x <= anchors[0][0]:
        return anchors[0][1]
    for (x0, y0), (x1, y1) in zip(anchors, anchors[1:]):
        if x <= x1:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return anchors[-1][1]


def memory_anchors(sim):
    a1 = sim["typical"] / MIN_FILL
    a2 = max(sim["peak"] / COMFORT_FILL, a1 + 1)
    a3 = max(sim["long_term"] / COMFORT_FILL, a2 + 1)
    return [(0.75 * sim["typical"], 0.0), (a1, 50.0), (a2, 80.0), (a3, 95.0), (2 * a3, 100.0)]


def memory_score(memory_gb, sim):
    return _interpolate(memory_gb, memory_anchors(sim))


# ---------------------------------------------------------------- scoring rules

DIMENSIONS = (
    ("price", "价格"),
    ("memory", "内存与多任务"),
    ("cpu", "CPU 实际性能"),
    ("experience", "屏幕 / 便携 / 体验"),
    ("ssd", "SSD 容量与扩展"),
    ("always_on", "散热与 7×24 常驻"),
)
DIM_LABELS = dict(DIMENSIONS)
FIT_DIMS = tuple(name for name, _ in DIMENSIONS if name != "price")

PRESETS = {
    "云端AI与重度办公（默认）": {"price": 25, "memory": 30, "cpu": 15, "experience": 10, "ssd": 10, "always_on": 10},
    "极致性价比": {"price": 45, "memory": 25, "cpu": 10, "experience": 5, "ssd": 10, "always_on": 5},
    "7×24 常驻主机": {"price": 25, "memory": 30, "cpu": 10, "experience": 5, "ssd": 10, "always_on": 20},
    "移动办公优先": {"price": 25, "memory": 25, "cpu": 10, "experience": 25, "ssd": 15, "always_on": 0},
}
DEFAULT_PRESET = "云端AI与重度办公（默认）"

PORTABILITY = ("基本固定在桌前", "很少出门，但没有别的笔记本", "每周带出门几次", "经常移动办公")
DEFAULT_PORTABILITY = PORTABILITY[1]
# Experience score by form factor. The user already owns a monitor, keyboard and mouse,
# so a desktop costs nothing extra at the desk; a laptop earns points only for portability.
EXPERIENCE_TABLE = {
    "基本固定在桌前": {"Mac mini": 80, "Mac Studio": 80, 14: 70, 16: 72},
    "很少出门，但没有别的笔记本": {"Mac mini": 60, "Mac Studio": 58, 14: 82, 16: 78},
    "每周带出门几次": {"Mac mini": 35, "Mac Studio": 32, 14: 88, 16: 80},
    "经常移动办公": {"Mac mini": 10, "Mac Studio": 8, 14: 95, 16: 85},
}

PRICE_BEST, PRICE_WORST = 5_000, 35_000
SINGLE_BASE, MULTI_NEED = 2_600, 12_000
SSD_LAPTOP = [(256, 10), (512, 60), (1024, 85), (2048, 95), (4096, 99), (8192, 100)]
SSD_DESKTOP = [(256, 30), (512, 70), (1024, 88), (2048, 96), (4096, 99), (8192, 100)]
NEUTRAL = 55.0

DEFAULT_SETTINGS = {
    "preset": DEFAULT_PRESET,
    "weights": dict(PRESETS[DEFAULT_PRESET]),
    "portability": DEFAULT_PORTABILITY,
    "budget_max": None, "min_memory": None, "min_ssd": None, "form": "全部",
    "include_max": True, "accept_discontinued": True,
    "include_refurb": True, "include_used": False,
    "include_unverified": True, "hide_stale": False, "valid_days": 7,
}
FORMS = ("全部", "只看台式机", "只看笔记本")


def accepted_conditions(settings):
    conditions = ["全新", "未知"]
    if settings["include_refurb"]:
        conditions.append("官翻")
    if settings["include_used"]:
        conditions.append("二手")
    return tuple(conditions)


def normalized_weights(weights):
    total = sum(max(0, weights.get(name, 0)) for name, _ in DIMENSIONS)
    if total <= 0:
        raise ValueError("评分权重不能全部为 0。")
    return {name: max(0, weights.get(name, 0)) / total for name, _ in DIMENSIONS}


def yuan_per_point(weights):
    """How many yuan one overall point is worth under these weights."""
    share = normalized_weights(weights)["price"]
    return None if share == 0 else (PRICE_WORST - PRICE_BEST) / (100 * share)


def price_score(price):
    return max(0.0, min(100.0, (PRICE_WORST - price) / (PRICE_WORST - PRICE_BEST) * 100))


def _log_score(value, base, ratio_for_40):
    return max(0.0, min(100.0, 60 + 40 * math.log(value / base) / math.log(ratio_for_40)))


def cpu_score(variant):
    if not variant or not variant.get("gb6_single") or not variant.get("gb6_multi"):
        return NEUTRAL, "缺少 Geekbench 6 跑分，按中性分计，不加分"
    single = _log_score(variant["gb6_single"], SINGLE_BASE, 1.5)
    multi = _log_score(variant["gb6_multi"], MULTI_NEED, 2.0)
    score = 0.4 * single + 0.6 * multi
    return score, (f"GB6 单核 {variant['gb6_single']:,} / 多核 {variant['gb6_multi']:,}；"
                   f"多核超过需求线 {MULTI_NEED:,} 的 2 倍后不再加分")


def ssd_score(ssd_gb, product):
    table = SSD_LAPTOP if product == "MacBook Pro" else SSD_DESKTOP
    score = _interpolate(ssd_gb, table)
    note = "笔记本外接硬盘影响移动使用，看重内置容量" if product == "MacBook Pro" else "台式机可低成本外接 SSD，内置容量权重较低"
    return score, f"{mac.format_storage(ssd_gb)}：{note}"


def experience_score(product, screen_in, portability, variant):
    table = EXPERIENCE_TABLE[portability]
    base = table[screen_in] if product == "MacBook Pro" else table[product]
    adjust = (variant or {}).get("experience_adj", 0)
    experience_note = (variant or {}).get("experience_note")
    note = {"Mac mini": "接现有显示器和键鼠，桌面体验完整", "Mac Studio": "接现有显示器，机身更大、接口更多"}.get(
        product, f"{screen_in} 英寸内置屏，可随身带走")
    if experience_note or adjust:
        note += f"；{experience_note or '机身差异调整'}"
    return max(0.0, min(100.0, base + adjust)), f"{note}（便携需求：{portability}）"


def always_on_score(product, screen_in, chip, variant):
    tier = mac.chip_tier(chip)
    power = (variant or {}).get("power_idle_w")
    if product == "Mac mini":
        score, note = 90.0, "为长期开机设计，体积小、静音"
    elif product == "Mac Studio":
        score, note = 92.0, "散热余量最大，适合长期满载"
    elif screen_in == 16:
        score, note = 72.0, "可插电常开；笔记本长期插电合盖跑服务不如台式机省心"
    else:
        score, note = 70.0, "可插电常开；14 英寸机身散热余量较小"
        if tier in ("Max", "Ultra"):
            score, note = 62.0, "14 英寸机身压 Max 芯片，持续高负载时风扇和降频压力更大"
    if power:
        note += f"；官方待机功耗约 {power:g}W"
    note += (variant or {}).get("thermal_note", "")
    return max(0.0, min(100.0, score + (variant or {}).get("thermal_adj", 0))), note


def score_candidate(candidate, settings, sim):
    variant = candidate["variant"]
    dims, notes = {}, {}
    dims["price"] = price_score(candidate["price"])
    notes["price"] = f"当前有效最低价 ¥{candidate['price']:,}（¥{PRICE_BEST:,}=100 分，¥{PRICE_WORST:,}=0 分，线性）"
    dims["memory"] = memory_score(candidate["memory_gb"], sim)
    notes["memory"] = f"{candidate['memory_gb']}GB：{memory_level(candidate['memory_gb'], sim)}"
    dims["cpu"], notes["cpu"] = cpu_score(variant)
    if candidate["estimated_cores"] and variant:
        why = "核心数未知" if candidate["key"].cpu_cores is None else "配置未能精确匹配"
        notes["cpu"] += f"；{why}，按 {variant['cpu_cores']}+{variant['gpu_cores']} 低配估算"
    dims["experience"], notes["experience"] = experience_score(
        candidate["product"], candidate["screen_in"], settings["portability"], variant)
    dims["ssd"], notes["ssd"] = ssd_score(candidate["ssd_gb"], candidate["product"])
    dims["always_on"], notes["always_on"] = always_on_score(
        candidate["product"], candidate["screen_in"], candidate["chip"], variant)
    weights = normalized_weights(settings["weights"])
    contrib = {name: weights[name] * dims[name] for name in dims}
    fit_share = 1 - weights["price"]
    fit = sum(contrib[name] for name in FIT_DIMS) / fit_share if fit_share > 0 else 0.0
    return {"dims": dims, "notes": notes, "contrib": contrib, "overall": sum(contrib.values()), "fit": fit}


# ---------------------------------------------------------------- candidates and ranking

def build_candidates(document, catalog, settings, at):
    candidates = []
    conditions = accepted_conditions(settings)
    for key, quotes in mac.group_quotes(document, catalog).items():
        stats = mac.config_stats(quotes, at, settings["valid_days"], conditions)
        raw = next((mac.config_key(quote) for quote in quotes if quote["chassis"] != key.chassis), key)
        status, reasons, verify_notes = mac.verify_config(catalog, raw)
        variant, estimated = mac.scoring_variant(catalog, key)
        candidates.append({
            "key": key, "label": mac.config_label(key), "product": key.product, "screen_in": key.screen_in,
            "chip": key.chip, "tier": mac.chip_tier(key.chip), "generation": mac.chip_generation(key.chip),
            "memory_gb": key.memory_gb, "ssd_gb": key.ssd_gb, "quotes": quotes,
            "stats": stats, "price": stats["price"],
            "status": status, "reasons": reasons, "variant": variant, "estimated_cores": estimated,
            "chassis_inferred": raw.chassis != key.chassis, "verify_notes": verify_notes,
            "official_price": mac.official_price(catalog, key),
            "discontinued": variant is not None and variant["sold_new"] is False,
        })
    return candidates


def exclusion_reason(candidate, settings):
    if candidate["price"] is None:
        return "没有符合商品状态条件的报价"
    if settings["budget_max"] is not None and candidate["price"] > settings["budget_max"]:
        return f"超出预算 ¥{settings['budget_max']:,}"
    if settings["min_memory"] and candidate["memory_gb"] < settings["min_memory"]:
        return f"内存低于 {settings['min_memory']}GB"
    if settings["min_ssd"] and candidate["ssd_gb"] < settings["min_ssd"]:
        return f"SSD 低于 {mac.format_storage(settings['min_ssd'])}"
    if settings["form"] == "只看台式机" and candidate["product"] == "MacBook Pro":
        return "只看台式机"
    if settings["form"] == "只看笔记本" and candidate["product"] != "MacBook Pro":
        return "只看笔记本"
    if not settings["include_max"] and candidate["tier"] in ("Max", "Ultra"):
        return "已设置不看 Max / Ultra"
    if not settings["accept_discontinued"] and candidate["discontinued"]:
        return "已设置不看停售机型"
    if not settings["include_unverified"] and candidate["status"] == "待核实":
        return "已设置不看待核实配置"
    if settings["hide_stale"] and candidate["stats"]["stale"]:
        return "报价已过期"
    return None


def _dominates(a, b):
    """a dominates b: not more expensive and at least as good on every need dimension."""
    if a["price"] > b["price"]:
        return False
    better = a["price"] < b["price"]
    for name in FIT_DIMS:
        if a["score"]["dims"][name] < b["score"]["dims"][name] - 1e-9:
            return False
        if a["score"]["dims"][name] > b["score"]["dims"][name] + 1e-9:
            better = True
    return better


def rank(document, catalog, settings, sim, at):
    ranked, excluded, priced = [], [], []
    for candidate in build_candidates(document, catalog, settings, at):
        if candidate["price"] is not None:
            candidate["score"] = score_candidate(candidate, settings, sim)
            priced.append(candidate)
        reason = exclusion_reason(candidate, settings)
        if reason:
            candidate["excluded"] = reason
            excluded.append(candidate)
        else:
            ranked.append(candidate)
    ranked.sort(key=lambda item: (-item["score"]["overall"], item["price"], item["label"]))
    for position, item in enumerate(ranked, start=1):
        item["rank"] = position
        item["dominated_by"] = next((other["label"] for other in ranked if other is not item and _dominates(other, item)),
                                    None)
    return {"ranked": ranked, "excluded": excluded, "priced": priced}


def picks(ranked, sim):
    if not ranked:
        return {}
    result = {"综合最优": ranked[0]}
    meets = [item for item in ranked if item["memory_gb"] >= sim["min_gb"] and item["score"]["fit"] >= 70]
    if meets:
        result["最低成本达标"] = min(meets, key=lambda item: (item["price"], -item["score"]["overall"]))
    result["多任务最舒适"] = max(ranked, key=lambda item: (round(item["score"]["dims"]["memory"], 6),
                                                         item["score"]["fit"], -item["price"]))
    for title, product in (("Mac mini 首选", "Mac mini"), ("MacBook Pro 首选", "MacBook Pro"),
                           ("Mac Studio 首选", "Mac Studio")):
        found = next((item for item in ranked if item["product"] == product), None)
        if found:
            result[title] = found
    return result


# ---------------------------------------------------------------- explanations

def _money(points, rate):
    return None if rate is None else points * rate


def compare(a, b, settings):
    """Explain what b gives over a: per-dimension contribution deltas and their yuan value."""
    rate = yuan_per_point(settings["weights"])
    deltas = []
    for name in FIT_DIMS:
        delta = b["score"]["contrib"][name] - a["score"]["contrib"][name]
        if delta:
            deltas.append({"dim": name, "label": DIM_LABELS[name], "points": delta, "yuan": _money(delta, rate)})
    deltas.sort(key=lambda item: -abs(item["points"]))
    gain = sum(item["points"] for item in deltas)
    cost = b["price"] - a["price"]
    price_points = b["score"]["contrib"]["price"] - a["score"]["contrib"]["price"]
    return {"cost": cost, "gain_points": gain, "gain_yuan": _money(gain, rate), "deltas": deltas,
            "price_points": price_points,
            "overall_diff": b["score"]["overall"] - a["score"]["overall"]}


def _delta_text(deltas, sign):
    parts = [f"{item['label']} {'+' if item['points'] > 0 else ''}{item['points']:.1f} 分"
             + (f"（约 ¥{abs(item['yuan']):,.0f}）" if item["yuan"] is not None else "")
             for item in deltas if abs(item["points"]) >= 0.05 and (item["points"] > 0) == (sign > 0)]
    return "、".join(parts)


def explain(entry, ranked, sim, settings):
    score = entry["score"]
    dims, notes = score["dims"], score["notes"]
    stats = entry["stats"]
    best = stats["best"]
    why = [f"综合 {score['overall']:.1f} 分（需求适用度 {score['fit']:.1f}），当前有效最低价 ¥{entry['price']:,}"
           f"（{best['channel']} · {best['condition']}）"]
    pros = [f"{DIM_LABELS[name]}：{notes[name]}" for name in FIT_DIMS if dims[name] >= 80]
    cons = [f"{DIM_LABELS[name]}：{notes[name]}" for name in FIT_DIMS if dims[name] < 60]
    overkill, risk = [], []
    if entry["tier"] in ("Max", "Ultra"):
        overkill.append(f"{entry['tier']} 芯片多出的 GPU 核心和内存带宽，对云端 AI + 办公几乎用不上，评分不为此加分")
    if entry["memory_gb"] * COMFORT_FILL >= sim["long_term"] * 1.5:
        overkill.append(f"{entry['memory_gb']}GB 远超长期需求（约 {sim['long_term']:.0f}GB），多出的容量几乎不加分")
    if entry["ssd_gb"] >= 4096:
        overkill.append("4TB 以上内置 SSD 对你的资料量收益很低")
    if entry["memory_gb"] < sim["min_gb"]:
        risk.append(f"低于推荐最低内存 {sim['min_gb']}GB，日常负载就可能频繁交换")
    elif entry["memory_gb"] < sim["comfort_gb"]:
        risk.append(f"重度并发峰值约 {sim['peak']:.0f}GB，{entry['memory_gb']}GB 会出现内存压缩 / 交换")
    flags = list(stats["flags"])
    if entry["status"] == "待核实":
        flags.append("配置待核实：" + "；".join(entry["reasons"]))
    if entry["official_price"]:
        saving = entry["official_price"] - entry["price"]
        why.append(f"苹果官网标价 ¥{entry['official_price']:,}，当前{'便宜' if saving >= 0 else '贵'} "
                   f"¥{abs(saving):,}（{abs(saving) / entry['official_price']:.0%}）")
    index = next((i for i, item in enumerate(ranked) if item["key"] == entry["key"]), -1)
    versus = None
    if 0 <= index < len(ranked) - 1:
        other = ranked[index + 1]
        diff = compare(other, entry, settings)
        versus = {"label": other["label"], "overall_diff": diff["overall_diff"], "cost": diff["cost"],
                  "plus": _delta_text(diff["deltas"], 1), "minus": _delta_text(diff["deltas"], -1)}
    cheaper = next((item for item in ranked if item["price"] < entry["price"] and item["key"] != entry["key"]), None)
    extra = None
    if cheaper is not None:
        diff = compare(cheaper, entry, settings)
        extra = {"label": cheaper["label"], "cost": diff["cost"], "gain_yuan": diff["gain_yuan"],
                 "plus": _delta_text(diff["deltas"], 1), "minus": _delta_text(diff["deltas"], -1)}
    return {"why": why, "pros": pros, "cons": cons, "overkill": overkill, "risk": risk, "flags": flags,
            "spec_notes": entry["verify_notes"], "versus": versus, "extra": extra, "signal": buy_signal(entry)}


def buy_signal(entry):
    stats = entry["stats"]
    if stats["stale"]:
        return "先刷新价格：最近一条有效报价已过期，下单前再核对一次。"
    if stats.get("accepted_count", stats["count"]) < 2:
        return "只有 1 条报价：再比一家渠道（拼多多 / 京东），确认这个价不是孤例。"
    low = stats["hist_low"]
    gap = entry["price"] - low
    if gap <= low * 0.01:
        return "可以下手：当前价已在记录最低位附近，继续等的收益不大。"
    if gap <= low * 0.03:
        return f"差不多可以下手：比记录最低价高 ¥{gap:,}（{gap / low:.1%}），差距很小。"
    return f"可以再等等：近期出现过 ¥{low:,}，现在高 ¥{gap:,}（{gap / low:.1%}），多比几家或等降价。"


def top_change(before, after, settings):
    """Explain a change of the overall pick after a save."""
    if not after:
        return None
    new = after[0]
    if before and before[0]["key"] == new["key"]:
        return None
    if not before:
        return f"首个综合最优：{new['label']}。"
    old = next((item for item in after if item["key"] == before[0]["key"]), None)
    if old is None:
        return f"综合最优变为「{new['label']}」：原首选「{before[0]['label']}」已不在候选中。"
    diff = compare(old, new, settings)
    advantages = _delta_text(diff["deltas"], 1)
    reason = f"价格差 ¥{diff['cost']:+,}" + (f"，{advantages}" if advantages else "")
    return (f"综合最优由「{old['label']}」变为「{new['label']}」：{new['score']['overall']:.1f} 分 vs "
            f"{old['score']['overall']:.1f} 分（{reason}）。")


# ---------------------------------------------------------------- upgrade value

UPGRADE_KINDS = ("内存", "SSD", "芯片", "模具", "笔记本 vs 台式")
LIGHT_GRAPHICS = "日常图表 / 云端生图"
GRAPHICS_BENCHMARKS = {
    "本地 Photoshop": {
        "label": "Puget Bench for Photoshop（Standard 综合分）",
        "url": "https://www.pugetsystems.com/pugetbench/results/compare/Puget%20Bench%20for%20Photoshop/36/GPU/Apple%20M5%20Pro%2816%20Cores%29/Apple%20M5%20Pro%2820%20Cores%29/",
        "scores": {("M5 Pro", 15, 16): 16554.29, ("M5 Pro", 18, 20): 17106.63},
    },
    "本地 Blender GPU 渲染": {
        "label": "Blender Open Data（5.1.1，macOS GPU 中位数）",
        "url": "https://opendata.blender.org/benchmarks/query/?blender_version=5.1.1&group_by=device_name&operating_system=macOS",
        "scores": {("M5 Pro", 15, 16): 3775.62, ("M5 Pro", 18, 20): 4351.96},
    },
}


def _upgrade_kind(a, b):
    left, right = a["key"], b["key"]
    if left == right:
        return None
    if left._replace(memory_gb=right.memory_gb) == right:
        return "内存"
    if left._replace(ssd_gb=right.ssd_gb) == right:
        return "SSD"
    if (left.chip, left.cpu_cores) != (right.chip, right.cpu_cores) and left._replace(
        chip=right.chip, cpu_cores=right.cpu_cores, gpu_cores=right.gpu_cores
    ) == right:
        return "芯片"
    if left.product == right.product == "MacBook Pro" and left.chassis and right.chassis:
        if left._replace(chassis=right.chassis) == right:
            return "模具"
    if (left.product == "MacBook Pro") != (right.product == "MacBook Pro") and left._replace(
        product=right.product, screen_in=right.screen_in, chassis=right.chassis
    ) == right:
        return "笔记本 vs 台式"
    return None


def _order(a, b, kind):
    """Return (lower, higher) so the comparison reads as an upgrade."""
    if kind == "内存":
        return (a, b) if a["memory_gb"] < b["memory_gb"] else (b, a)
    if kind == "SSD":
        return (a, b) if a["ssd_gb"] < b["ssd_gb"] else (b, a)
    if kind == "模具":
        def chassis_order(item):
            chassis = item["key"].chassis
            return (mac.chassis_short(chassis) != "经典模具", chassis)

        return (a, b) if chassis_order(a) <= chassis_order(b) else (b, a)
    if kind == "笔记本 vs 台式":
        return (a, b) if a["product"] != "MacBook Pro" else (b, a)
    return (a, b) if a["price"] <= b["price"] else (b, a)


def verdict(cost, value):
    if value is None:
        return "价格权重为 0，无法折算"
    if cost <= 0:
        return "高配不贵反便宜，直接选高配"
    if value >= cost * 1.2:
        return "值得"
    if value >= cost * 0.8:
        return "看情况"
    return "不值"


def _graphics_upgrade(low, high, kind, row, workload, share):
    if workload == LIGHT_GRAPHICS or share == 0 or kind in ("内存", "SSD"):
        return None, row["gain_yuan"], row["verdict"]

    scores = GRAPHICS_BENCHMARKS[workload]["scores"]
    left, right = low["key"], high["key"]
    before = scores.get((left.chip, left.cpu_cores, left.gpu_cores))
    after = scores.get((right.chip, right.cpu_cores, right.gpu_cores))
    if kind != "芯片" or before is None or after is None:
        return None, None, "缺少对照跑分"

    uplift = after / before - 1
    office_value = row["gain_yuan"]
    value = None if office_value is None else office_value * (1 - share) + low["price"] * uplift * share
    return uplift, value, verdict(row["cost"], value)


def upgrade_pairs(priced, settings, *, graphics_workload=LIGHT_GRAPHICS, graphics_share=0.5):
    rows = []
    for a, b in combinations(priced, 2):
        kind = _upgrade_kind(a, b)
        if not kind:
            continue
        low, high = _order(a, b, kind)
        diff = compare(low, high, settings)
        row = {"kind": kind, "from": low["label"], "to": high["label"], "cost": diff["cost"],
               "pct": diff["cost"] / low["price"], "gain_yuan": diff["gain_yuan"],
               "plus": _delta_text(diff["deltas"], 1), "minus": _delta_text(diff["deltas"], -1),
               "verdict": verdict(diff["cost"], diff["gain_yuan"])}
        if kind == "内存":
            row["per_unit"] = f"¥{diff['cost'] / (high['memory_gb'] - low['memory_gb']):,.0f} / GB"
        elif kind == "SSD":
            row["per_unit"] = f"¥{diff['cost'] / ((high['ssd_gb'] - low['ssd_gb']) / 1024):,.0f} / TB"
            if low["product"] != "MacBook Pro":
                row["plus"] += "（台式机也可外接 SSD 扩容）"
        else:
            row["per_unit"] = ""
        row["graphics_uplift"], row["graphics_gain_yuan"], row["graphics_verdict"] = _graphics_upgrade(
            low, high, kind, row, graphics_workload, graphics_share
        )
        rows.append(row)
    rows.sort(key=lambda row: (UPGRADE_KINDS.index(row["kind"]), row["from"], row["to"]))
    return rows


UPGRADE_EVALUATION_VERSION = 2
