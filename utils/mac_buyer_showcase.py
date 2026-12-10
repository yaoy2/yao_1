"""Compact product cards for the M37 quote ledger."""

from collections import defaultdict
from html import escape

from utils import mac_buyer as mac


_STYLE = """
<style>
.m37-quote-showcase { --quote-line: color-mix(in srgb, currentColor 18%, transparent); }
.m37-quote-showcase .m37-grid {
    display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: .65rem;
    align-items: start;
}
.m37-quote-showcase article {
    border: 1px solid var(--quote-line); border-radius: .65rem; padding: .7rem .8rem;
    min-width: 0;
}
.m37-quote-showcase header {
    display: flex; justify-content: space-between; flex-wrap: wrap;
    align-items: baseline; gap: .25rem .65rem;
}
.m37-quote-showcase h2, .m37-quote-showcase h3 { margin: 0; padding: 0; font-size: 1.08rem; }
.m37-quote-showcase h2 { margin-top: 1rem; margin-bottom: .35rem; }
.m37-quote-showcase .m37-score { white-space: nowrap; font-size: .85rem; }
.m37-quote-showcase .m37-score strong { margin-left: .35rem; font-size: 1rem; }
.m37-quote-showcase .m37-spec { margin: .18rem 0 .25rem; font-size: .83rem; }
.m37-quote-showcase .m37-tags { display: flex; flex-wrap: wrap; gap: .25rem; margin: .25rem 0; }
.m37-quote-showcase .m37-tag {
    border-radius: .25rem; padding: .05rem .34rem; font-size: .73rem;
    background: color-mix(in srgb, currentColor 8%, transparent);
}
.m37-quote-showcase .m37-tag-pick { background: var(--colors-success-soft, #e4efe9); color: var(--colors-success, #215a42); }
.m37-quote-showcase table { width: 100%; margin: .35rem 0 0; border-collapse: collapse; }
.m37-quote-showcase th, .m37-quote-showcase td {
    text-align: left; border: 0; padding: .18rem .38rem .18rem 0; vertical-align: top;
}
.m37-quote-showcase th { font-size: .72rem; font-weight: 500; }
.m37-quote-showcase td { border-top: 1px solid var(--quote-line); font-size: .8rem; }
.m37-quote-showcase .m37-price { white-space: nowrap; font-variant-numeric: tabular-nums; }
.m37-quote-showcase .m37-time { font-variant-numeric: tabular-nums; }
.m37-quote-showcase small { display: block; font-size: .68rem; opacity: .82; }
.m37-quote-showcase .m37-best td:first-child { box-shadow: inset 2px 0 var(--colors-success, #215a42); padding-left: .35rem; }
@media (max-width: 840px) {
    .m37-quote-showcase .m37-grid { grid-template-columns: minmax(0, 1fr); }
}
</style>
"""


def _quote_row(quote, best, seed_pending):
    ranked_quote = best is not None and quote["id"] == best["id"]
    row_class = ' class="m37-best"' if ranked_quote else ""
    price = f"¥{quote['price']:,}"
    price = f"<strong>{price}</strong><small>采用价</small>" if ranked_quote else price
    condition = "商品状态未填写" if quote["condition"] == "未知" else quote["condition"]
    source = f"{escape(quote['channel'])} <small>{escape(condition)}</small>"
    recorded_label = mac.recorded_time_label(quote, seed_pending)
    recorded = escape(recorded_label)
    quote_label = mac.quote_time_label(quote)
    if quote["quoted_at"] is None:
        recorded += "<small>原报价时刻未知</small>"
    elif quote_label != recorded_label:
        recorded += f"<small>原报价 {escape(quote_label)}</small>"
    return (f"<tr{row_class}><td class='m37-price'>{price}</td><td>{source}</td>"
            f"<td class='m37-time'>{recorded}</td></tr>")


def _card(entry, picks, seed_pending):
    key = entry["key"]
    product = mac.format_product(key.product, key.screen_in)
    specs = [key.chip, f"{key.memory_gb}GB 内存", f"{mac.format_storage(key.ssd_gb)} SSD",
             mac.format_cores(key.cpu_cores, key.gpu_cores)]
    if key.product == "MacBook Pro":
        specs.append(mac.chassis_short(key.chassis))
    score = ""
    tags = [f'<span class="m37-tag m37-tag-pick">{escape(label)}</span>' for label in picks]
    labels = [entry.get("excluded"), entry["status"] if entry["status"] == "待核实" else None,
              "已停售" if entry["discontinued"] else None,
              "报价可能过期" if entry["price"] is not None and entry["stats"]["stale"] else None]
    tags.extend(f'<span class="m37-tag">{escape(label)}</span>' for label in labels if label)
    if "rank" in entry:
        score = (f'<span class="m37-score">第 {entry["rank"]} 名 '
                 f'<strong>{entry["score"]["overall"]:.1f} 分</strong></span>')
    tags_html = f'<div class="m37-tags">{"".join(tags)}</div>' if tags else ""
    ordered = sorted(entry["quotes"], key=lambda quote: mac.parse_time(quote["created_at"]), reverse=True)
    best = entry["stats"]["best"] if "rank" in entry else None
    rows = "".join(_quote_row(quote, best, seed_pending) for quote in ordered)
    return (
        f'<article><header><h3>{escape(product)}</h3>{score}</header>'
        f'<p class="m37-spec">{escape(" · ".join(specs))}</p>{tags_html}'
        f'<table aria-label="{escape(entry["label"])} 的报价">'
        '<thead><tr><th scope="col">价格</th><th scope="col">渠道</th>'
        '<th scope="col">入库时间（北京时间）</th></tr></thead>'
        f'<tbody>{rows}</tbody></table></article>'
    )


def render_showcase(ranking, picks, seed_pending=False):
    picks_by_key = defaultdict(list)
    for label, entry in picks.items():
        picks_by_key[entry["key"]].append(label)
    ranked = "".join(_card(entry, picks_by_key[entry["key"]], seed_pending) for entry in ranking["ranked"])
    excluded = "".join(_card(entry, (), seed_pending) for entry in ranking["excluded"])
    content = f'<div class="m37-grid">{ranked}</div>' if ranked else ""
    if excluded:
        content += f'<h2>当前未进入推荐</h2><div class="m37-grid">{excluded}</div>'
    return f'{_STYLE}<section class="m37-quote-showcase" aria-label="报价展示">{content}</section>'
