"""Streamlit entry point for M37."""
from datetime import datetime
from importlib import reload
from io import BytesIO

import pandas as pd
import streamlit as st

from utils import mac_buyer as mac
from utils import mac_buyer_engine as engine
from utils import mac_buyer_sync as cloud
from utils.mac_buyer_showcase import render_showcase
from utils.ui_theme import render_home_link


# Cloud can rerun an updated page while its worker still holds the previous engine.
if getattr(engine, "UPGRADE_EVALUATION_VERSION", 0) < 2:
    engine = reload(engine)


SEED_MESSAGE = "已载入 7 条初始报价，下次保存时一并入库。"
PRICE_KEY = "m37_price"
TAB_KEY = "m37_tab"
REFRESH_KEY = "m37_refresh_app"
DELETE_KEY = "m37_delete_ids"
DELETE_CONFIRM_KEY = "m37_delete_confirm"
PICK_TITLES = ("综合最优", "最低成本达标", "Mac mini 首选", "MacBook Pro 首选")
TAB_NAMES = ("报价展示", "记报价", "升级值不值", "价格走势", "内存估算", "报价管理", "规格与评分说明")
STORAGE_OPTIONS = (256, 512, 1024, 2048, 4096, 8192)
TEXT_LABELS = {"warranty": "保修", "shop": "店铺", "url": "商品链接", "terms": "优惠条件", "note": "备注"}
QUOTE_LABELS = {
    "id": "报价编号", "product": "产品", "screen_in": "屏幕", "chassis": "模具", "chip": "芯片",
    "cpu_cores": "CPU 核心", "gpu_cores": "GPU 核心", "memory_gb": "内存（GB）", "ssd_gb": "SSD（GB）",
    "price": "实际报价（元）", "channel": "渠道", "condition": "商品状态", "region": "版本", **TEXT_LABELS,
    "quoted_at": "报价时间", "created_at": "记录时间", "updated_at": "更新时间", "source": "记录来源",
}


def _choice(key, options):
    if options and (key not in st.session_state or st.session_state[key] not in options):
        st.session_state[key] = options[0]


def _reset_page():
    for key in list(st.session_state):
        if key.startswith("m37_"):
            del st.session_state[key]


def _apply_cloud(result):
    document, seeded = mac.ensure_seed(result["document"])
    st.session_state.update(m37_document=document, m37_sha=result["sha"], m37_seed_pending=seeded)


def persist(new_document, message, retry=None):
    state = st.session_state
    if state["m37_seed_pending"]:
        new_document = mac.stamp_seed_import(new_document)
    result = cloud.save_document(new_document, state["m37_sha"], secrets=st.secrets)
    if result.get("conflict"):
        latest = cloud.load_document(secrets=st.secrets)
        if not latest["ok"]:
            state["m37_entry_error"] = latest["message"]
            return False
        if retry is None:
            _apply_cloud(latest)
            for key in list(state):
                if key.startswith("m37_edit_"):
                    del state[key]
            state["m37_entry_error"] = "其他设备刚更新了报价账本，已重新读取最新数据，请重新操作。"
            return False
        document, seeded = mac.ensure_seed(latest["document"])
        try:
            new_document = retry(document)
        except ValueError as error:
            state["m37_entry_error"] = str(error)
            return False
        if seeded:
            new_document = mac.stamp_seed_import(new_document)
        result = cloud.save_document(new_document, latest["sha"], secrets=st.secrets)
    if not result["ok"]:
        state["m37_entry_error"] = result["message"]
        return False
    state.update(m37_document=result["document"], m37_sha=result["sha"], m37_seed_pending=False)
    state["m37_flash"] = message
    return True


def _preset_changed():
    preset = st.session_state["m37_preset"]
    for name, value in engine.PRESETS[preset].items():
        st.session_state[f"m37_weight_{name}"] = value


def _settings():
    state = st.session_state
    settings = {}
    with st.expander("筛选与评分设置", expanded=False):
        settings["preset"] = st.selectbox("评分预设", tuple(engine.PRESETS), key="m37_preset",
                                          on_change=_preset_changed)
        weights = {}
        columns = st.columns(3)
        for index, (name, label) in enumerate(engine.DIM_LABELS.items()):
            key = f"m37_weight_{name}"
            state.setdefault(key, engine.PRESETS[settings["preset"]][name])
            weights[name] = columns[index % len(columns)].slider(label, 0, 60, step=1, key=key)
        if not any(weights.values()):
            st.error("评分权重不能全部为 0。当前使用默认权重。")
            weights = dict(engine.DEFAULT_SETTINGS["weights"])
        settings["weights"] = weights
        settings["portability"] = st.selectbox("便携需求", engine.PORTABILITY,
                                               index=engine.PORTABILITY.index(engine.DEFAULT_PORTABILITY),
                                               key="m37_portability")
        budget, memory, storage = st.columns(3)
        settings["budget_max"] = budget.number_input("最高预算（元）", min_value=0, value=None, step=100,
                                                      placeholder="不限", key="m37_budget_max")
        settings["min_memory"] = memory.selectbox("最低内存", (None, 16, 24, 32, 36, 48, 64),
                                                   format_func=lambda size: "不限" if size is None else f"{size}GB",
                                                   key="m37_min_memory")
        settings["min_ssd"] = storage.selectbox("最低 SSD", (None, 512, 1024, 2048),
                                               format_func=lambda size: "不限" if size is None else mac.format_storage(size),
                                               key="m37_min_ssd")
        settings["form"] = st.radio("机型形态", engine.FORMS, horizontal=True, key="m37_form")
        columns = st.columns(3)
        toggles = {
            "include_max": "包含 Max / Ultra 芯片", "accept_discontinued": "接受已停售机型（官翻 / 库存）",
            "include_refurb": "官翻进入排名", "include_used": "二手进入排名",
            "include_unverified": "纳入待核实配置", "hide_stale": "隐藏过期报价的配置",
        }
        for index, (name, label) in enumerate(toggles.items()):
            settings[name] = columns[index % len(columns)].toggle(label, engine.DEFAULT_SETTINGS[name], key=f"m37_{name}")
        settings["valid_days"] = st.slider("报价有效期（天）", 1, 60, 7, key="m37_valid_days")
        rate = engine.yuan_per_point(weights)
        st.caption(f"当前权重下，1 分综合分约等于 ¥{rate:,.0f} 的价格差。"
                   if rate is not None else "价格权重为 0，不折算金额")
    return settings


def _beijing_label(stamp):
    return mac.parse_time(stamp).astimezone(mac.BEIJING).strftime("%Y-%m-%d %H:%M")


def _core_label(cores):
    return mac.format_cores(*cores) if cores is not None else "核心数未知"


def _text_inputs(prefix, fields=None):
    placeholders = {"shop": "例如品牌自营", "terms": "例如百亿补贴、国补、优惠券"}
    for field, label in TEXT_LABELS.items():
        st.text_input(label, value=(fields or {}).get(field, ""), max_chars=mac.MAX_TEXT,
                      placeholder=placeholders.get(field), key=prefix + field)


def _submit_quote(catalog, settings, sim, is_manual=False):
    state = st.session_state
    # 保存结果和提示显示在整页顶部，记报价局部刷新后要再整页刷新一次。
    state[REFRESH_KEY] = True
    prefix = "m37_custom_" if is_manual else "m37_"
    price = state[prefix + "price"]
    if price is None:
        state["m37_entry_error"] = "请先填写实际报价。"
        return
    product = state[prefix + "product"]
    screen = state.get(prefix + "screen") if product == "MacBook Pro" else None
    chassis = state.get(prefix + "chassis") if product == "MacBook Pro" else None
    if is_manual:
        cpu, gpu = state[prefix + "cpu"], state[prefix + "gpu"]
        channel = state[prefix + "channel"]
    else:
        cpu, gpu = state.get(prefix + "cores") or (None, None)
        channel = state[prefix + "channel"]
        if channel == "其他渠道":
            channel = state["m37_other_channel"]
    stamp = mac.now()
    fields = {
        "product": product, "screen_in": screen, "chassis": chassis, "chip": state[prefix + "chip"].strip(),
        "cpu_cores": cpu, "gpu_cores": gpu, "memory_gb": state[prefix + "memory"], "ssd_gb": state[prefix + "ssd"],
        "price": price, "channel": channel, "condition": state[prefix + "condition"], "quoted_at": stamp,
    }
    fields.update({field: state.get(prefix + field, "") for field in TEXT_LABELS})
    if not is_manual:
        fields["region"] = state["m37_region"]

    before = state["m37_document"]
    quote = None

    def append(document):
        nonlocal before, quote
        before = document
        updated, quote = mac.add_quote(document, fields, at=stamp)
        return updated

    try:
        document = append(before)
    except ValueError as error:
        state["m37_entry_error"] = str(error)
        return
    if persist(document, "报价已保存。", retry=append):
        state["m37_flash"] = mac.save_feedback(before, quote, catalog)
        old_ranking = engine.rank(before, catalog, settings, sim, stamp)["ranked"]
        new_ranking = engine.rank(state["m37_document"], catalog, settings, sim, stamp)["ranked"]
        state["m37_rank_flash"] = engine.top_change(old_ranking, new_ranking, settings)
        state[prefix + "price"] = None
        state[prefix + "condition"] = mac.DEFAULT_CONDITION


@st.fragment
def _quick_entry(catalog, settings, sim):
    # 选芯片、内存等只刷新本区域；点了记录按钮后才整页刷新，更新提示和推荐。
    if st.session_state.pop(REFRESH_KEY, False):
        st.rerun(scope="app")
    product = st.radio("产品", mac.PRODUCTS, horizontal=True, key="m37_product")
    screen = chassis = None
    if product == "MacBook Pro":
        screens = mac.screen_options(catalog)
        if not screens:
            st.info("规格库暂未提供此产品的配置。可在下方手动录入。")
            return
        _choice("m37_screen", screens)
        screen = st.radio("屏幕", screens, format_func=lambda size: f"{size} 英寸", horizontal=True, key="m37_screen")
        chassis_list = mac.chassis_options(catalog, screen)
        _choice("m37_chassis", chassis_list)
        chassis = st.radio("模具", chassis_list, format_func=mac.chassis_short, horizontal=True, key="m37_chassis")
        notes = dict.fromkeys(v["experience_note"] for v in mac.variants(catalog, product, screen, chassis)
                              if v.get("experience_note"))
        for note in notes:
            st.caption(note)
    chips = mac.chip_options(catalog, product, screen, chassis)
    if not chips:
        st.info("规格库暂未提供此产品的配置。可在下方手动录入。")
        return
    chip_col, core_col, memory_col, ssd_col = st.columns(4)
    _choice("m37_chip", chips)
    chip = chip_col.selectbox("芯片", chips, key="m37_chip")
    core_choices = [*mac.core_options(catalog, product, screen, chassis, chip), None]
    _choice("m37_cores", core_choices)
    cores = core_col.selectbox("CPU+GPU 核心", core_choices, format_func=_core_label, key="m37_cores")
    memory_choices = mac.memory_options(catalog, product, screen, chassis, chip, cores)
    _choice("m37_memory", memory_choices)
    memory = memory_col.selectbox("内存", memory_choices, format_func=lambda size: f"{size}GB", key="m37_memory")
    ssd_choices = mac.ssd_options(catalog, product, screen, chassis, chip, cores, memory)
    _choice("m37_ssd", ssd_choices)
    ssd = ssd_col.selectbox("SSD", ssd_choices, format_func=mac.format_storage, key="m37_ssd")

    key = mac.ConfigKey(product=product, screen_in=screen, chassis=chassis, chip=chip,
                        cpu_cores=cores[0] if cores else None, gpu_cores=cores[1] if cores else None,
                        memory_gb=memory, ssd_gb=ssd)
    status, reasons, _ = mac.verify_config(catalog, key)
    variant, _ = mac.scoring_variant(catalog, key)
    facts = []
    if variant:
        facts = [variant["chassis"], f"发布 {variant['release']}"]
        if variant["cpu_split"]:
            facts.append(f"CPU {variant['cpu_split']}")
        if variant["bandwidth_gbs"] is not None:
            facts.append(f"内存带宽 {variant['bandwidth_gbs']:g} GB/s")
        if variant["weight_kg"] is not None:
            facts.append(f"重量 {variant['weight_kg']:g} kg")
    facts.append("已核实规格" if status == "已核实" else "待核实：" + "；".join(reasons))
    list_price = mac.official_price(catalog, key)
    if list_price is not None:
        facts.append(f"苹果官网标价 ¥{list_price:,}")
    st.caption(" · ".join(facts))

    channel = st.radio("价格来源", (*mac.MAIN_CHANNELS, "其他渠道"), horizontal=True, key="m37_channel")
    if channel == "其他渠道":
        st.selectbox("其他渠道", mac.OTHER_CHANNELS, key="m37_other_channel")
    price, condition = st.columns((2, 1))
    price.number_input("实际报价（元）", value=None, min_value=1000, max_value=300000, step=100,
                       placeholder="例如 16496", key=PRICE_KEY)
    condition.selectbox("商品状态", mac.CONDITIONS, key="m37_condition")
    with st.expander("选填信息"):
        st.selectbox("版本", mac.REGIONS, key="m37_region")
        _text_inputs("m37_")
    st.button("记录报价并更新推荐", type="primary", key="m37_add", on_click=_submit_quote,
              args=(catalog, settings, sim))


def _custom_entry(catalog, settings, sim):
    prefix = "m37_custom_"
    with st.expander("录入规格库未收录的配置（会标记为待核实）"):
        with st.form("m37_custom_form"):
            product, screen, chassis = st.columns(3)
            product.selectbox("产品", mac.PRODUCTS, key=prefix + "product")
            screen.selectbox("屏幕", (14, 16), format_func=lambda size: f"{size} 英寸", key=prefix + "screen")
            chassis_choices = [*mac.chassis_options(catalog, None), None]
            chassis.selectbox("模具", chassis_choices, index=len(chassis_choices) - 1,
                              format_func=mac.chassis_short, key=prefix + "chassis")
            st.text_input("芯片", placeholder="例如 M6 Pro", key=prefix + "chip")
            cpu, gpu, memory, storage = st.columns(4)
            cpu.number_input("CPU 核心", min_value=4, max_value=64, value=None, step=1, key=prefix + "cpu")
            gpu.number_input("GPU 核心", min_value=4, max_value=128, value=None, step=1, key=prefix + "gpu")
            memory.number_input("内存", min_value=8, max_value=1024, value=24, step=1, key=prefix + "memory")
            storage.selectbox("SSD", STORAGE_OPTIONS, index=1, format_func=mac.format_storage, key=prefix + "ssd")
            channel, price, condition = st.columns(3)
            channel.selectbox("渠道", mac.CHANNELS[:-1], key=prefix + "channel")
            price.number_input("实际报价（元）", min_value=1000, max_value=300000, value=None,
                               step=100, key=prefix + "price")
            condition.selectbox("商品状态", mac.CONDITIONS, key=prefix + "condition")
            st.text_input("备注", max_chars=mac.MAX_TEXT, key=prefix + "note")
            st.form_submit_button("记录未收录配置报价", on_click=_submit_quote, args=(catalog, settings, sim, True))


def _table(rows, columns=None, **kwargs):
    st.dataframe(pd.DataFrame(rows, columns=columns), hide_index=True, width="stretch", **kwargs)


def _ranking_rows(ranked):
    prices = {entry["label"]: entry["price"] for entry in ranked}
    for entry in ranked:
        stats, dims = entry["stats"], entry["score"]["dims"]
        flags = list(stats["flags"])
        if entry["discontinued"]:
            flags.append("已停售")
        if stats["best"]["condition"] == "官翻":
            flags.append("官翻")
        dominator = entry["dominated_by"]
        if dominator:
            comparative = "更低" if prices[dominator] < entry["price"] else "同等"
            flags.append(f"被「{dominator}」以{comparative}价格全面压制")
        yield {
            "排名": entry["rank"], "配置": entry["label"], "规格状态": entry["status"],
            "有效最低价": entry["price"], "渠道": stats["best"]["channel"],
            "综合分": entry["score"]["overall"], "适用度": entry["score"]["fit"],
            "内存": dims["memory"], "CPU": dims["cpu"], "体验": dims["experience"],
            "SSD": dims["ssd"], "常驻": dims["always_on"], "价格分": dims["price"], "提示": "；".join(flags),
        }


def _why(entry, ranked, sim, settings):
    result = engine.explain(entry, ranked, sim, settings)
    sections = {
        "推荐理由": "why", "主要优势": "pros", "主要缺点": "cons", "性能 / 内存过剩": "overkill",
        "内存不足风险": "risk", "规格核实": "spec_notes", "数据提示": "flags",
    }
    for label, key in sections.items():
        if result[key]:
            st.markdown(f"**{label}：** " + "；".join(result[key]))
    if result["versus"]:
        versus = result["versus"]
        line = f"比下一名「{versus['label']}」高 {versus['overall_diff']:.1f} 分；价格差 ¥{versus['cost']:+,}"
        if versus["plus"]:
            line += f"；优势：{versus['plus']}"
        if versus["minus"]:
            line += f"；劣势：{versus['minus']}"
        st.markdown("**与下一名的差异：** " + line)
    if result["extra"]:
        extra = result["extra"]
        value = f"¥{extra['gain_yuan']:,.0f}" if extra["gain_yuan"] is not None else "价格权重为 0，不折算金额"
        line = f"比「{extra['label']}」多花 ¥{extra['cost']:,}，按你的权重约值 {value}"
        if extra["plus"]:
            line += f"；换来：{extra['plus']}"
        if extra["minus"]:
            line += f"；失去：{extra['minus']}"
        st.markdown("**与更便宜候选相比：** " + line)
    st.markdown(f"**下手建议：** {result['signal']}")


def _ranking_details(ranked, sim, settings):
    if ranked:
        import altair as alt

        scores = ("综合分", "适用度", "内存", "CPU", "体验", "SSD", "常驻", "价格分")
        _table(list(_ranking_rows(ranked)),
               column_config={name: st.column_config.NumberColumn(format="%.1f") for name in scores})
        by_key = {entry["key"]: entry for entry in ranked}
        _choice("m37_explain_key", list(by_key))
        selected = st.selectbox("查看推荐理由", list(by_key), format_func=lambda key: by_key[key]["label"],
                                key="m37_explain_key")
        _why(by_key[selected], ranked, sim, settings)
        chart_data = pd.DataFrame([
            {"配置": entry["label"], "价格（元）": entry["price"], "综合分": entry["score"]["overall"],
             "内存分": entry["score"]["dims"]["memory"],
             "产品形态": "笔记本" if entry["product"] == "MacBook Pro" else "台式机"}
            for entry in ranked
        ])
        for column, dimension in zip(st.columns(2), ("综合分", "内存分")):
            chart = alt.Chart(chart_data).mark_circle(size=75).encode(
                x=alt.X("价格（元）:Q", scale=alt.Scale(zero=False)), y=alt.Y(f"{dimension}:Q", scale=alt.Scale(domain=[0, 100])),
                color="产品形态:N", tooltip=["配置:N", alt.Tooltip("价格（元）:Q", format=",.0f"),
                                                alt.Tooltip(f"{dimension}:Q", format=".1f")],
            )
            column.altair_chart(chart, width="stretch")


def _showcase_tab(document, rank_result, sim, settings, seed_pending):
    ranked = rank_result["ranked"]
    count = len(ranked) + len(rank_result["excluded"])
    if not count:
        st.info("还没有报价。请在「记报价」录入第一条。")
        return
    st.caption(f"{count} 个配置 · {len(document['quotes'])} 条报价")
    picks = engine.picks(ranked, sim)
    st.html(render_showcase(rank_result, {title: picks[title] for title in PICK_TITLES if title in picks}, seed_pending))
    if ranked:
        with st.expander("评分明细与推荐理由"):
            _ranking_details(ranked, sim, settings)


def _upgrade_tab(rank_result, settings):
    if getattr(engine, "UPGRADE_EVALUATION_VERSION", 0) < 2:
        st.info("升级评估正在更新，请刷新页面后重试。")
        return
    st.caption("比较已记录报价中只差一项（内存、SSD、芯片、模具或形态）的配置。办公约值沿用当前评分权重。")
    workload_column, share_column = st.columns(2)
    workload = workload_column.selectbox("作图场景", (engine.LIGHT_GRAPHICS, *engine.GRAPHICS_BENCHMARKS),
                                         key="m37_graphics_workload")
    benchmark = engine.GRAPHICS_BENCHMARKS.get(workload)
    share = 0.0
    if benchmark:
        share = share_column.slider("本地作图在购机决策中的比重（%）", 0, 100, 50, step=10,
                                    key="m37_graphics_share") / 100
        st.caption("作图情景约值按办公与作图比重合计。作图部分按原配置价格 × 跑分变化估算。"
                   "内存和 SSD 沿用办公约值，大图、图层或缓存的额外容量收益未计入。")
        st.caption(f"参考跑分覆盖 M5 Pro 15+16 与 18+20。公开样本的内存、机型和系统版本可能不同。"
                   f" [{benchmark['label']}]({benchmark['url']})")
    else:
        st.caption("常规办公图表、网页可视化和云端生图按办公约值评估。")
    pairs = engine.upgrade_pairs(rank_result["priced"], settings, graphics_workload=workload, graphics_share=share)
    if not pairs:
        st.info("需要两条只差一项（内存、SSD、芯片、模具或形态）的报价才能比较。")
        return
    _table([{
        "类型": row["kind"], "从": row["from"], "到": row["to"], "多花": f"¥{row['cost']:,}",
        "增幅": f"{row['pct']:+.1%}", "办公结论": row["verdict"], "兼顾作图结论": row["graphics_verdict"],
        "办公约值": f"¥{row['gain_yuan']:,.0f}" if row["gain_yuan"] is not None else "—",
        "兼顾作图约值": f"¥{row['graphics_gain_yuan']:,.0f}" if row["graphics_gain_yuan"] is not None else "—",
        "作图跑分变化": f"{row['graphics_uplift']:+.1%}" if row["graphics_uplift"] is not None else "—",
        "单价": row["per_unit"], "办公换来": row["plus"], "办公失去": row["minus"],
    } for row in pairs])


def _history_tab(document, catalog, settings, at):
    groups = mac.group_quotes(document, catalog)
    if not groups:
        st.info("还没有报价记录。")
        return
    options = sorted(groups, key=mac.config_label)
    _choice("m37_history_key", options)
    key = st.selectbox("查看配置", options, format_func=mac.config_label, key="m37_history_key")
    quotes = groups[key]
    stats = mac.config_stats(quotes, at, settings["valid_days"], engine.accepted_conditions(settings))
    for column, label, field in zip(st.columns(3), ("历史最低", "历史最高", "历史均价"),
                                    ("hist_low", "hist_high", "hist_avg")):
        column.metric(label, f"¥{stats[field]:,}")
    current, spread, updated = st.columns(3)
    price = stats["price"]
    current.metric("当前有效最低", f"¥{price:,}" if price is not None else "—")
    if best := stats["best"]:
        caption = f"{best['channel']} · {best['condition']}"
        if stats["stale"]:
            caption += " · 可能过期"
        current.caption(caption)
    spread.metric("渠道价差", f"¥{stats['channel_spread']:,}")
    updated.metric("最近更新", _beijing_label(stats["last_updated"]))
    st.caption("历史统计按设置中纳入的商品状态计算。没有符合状态的报价时显示全部记录的统计。")
    import altair as alt

    history = pd.DataFrame([
        {"日期": mac.quote_time(quote).astimezone(mac.BEIJING).replace(tzinfo=None).isoformat(),
         "报价时间（北京时间）": mac.quote_time_label(quote), "价格（元）": quote["price"],
         "渠道": quote["channel"], "商品状态": quote["condition"], "顺序": index}
        for index, quote in enumerate(quotes)
    ])
    chart = alt.Chart(history).mark_line(point=True).encode(
        x=alt.X("日期:T", title="报价日期（北京时间）"),
        y=alt.Y("价格（元）:Q", scale=alt.Scale(zero=False)), color="渠道:N", detail="商品状态:N",
        order="顺序:Q", tooltip=["报价时间（北京时间）:N", "渠道:N", "商品状态:N",
                                 alt.Tooltip("价格（元）:Q", format=",.0f")],
    )
    st.altair_chart(chart, width="stretch")
    st.markdown("**各渠道最近报价**")
    _table([{"渠道": channel, "最近报价": quote["price"], "商品状态": quote["condition"],
             "报价时间（北京时间）": mac.quote_time_label(quote)}
            for channel, quote in stats["latest_by_channel"].items()])
    if stats["change"] is not None:
        st.caption(f"最近两条报价的变化 ¥{stats['change']:+,}（{stats['change_pct']:+.1%}）"
                   f" · 最近报价距历史最低 ¥{stats['gap_to_low']:,}")


def _sim_reset():
    for name, default in engine.SIM_DEFAULTS.items():
        st.session_state[f"m37_sim_{name}"] = default


def _sim_tab(sim):
    for name, default in engine.SIM_DEFAULTS.items():
        st.session_state.setdefault(f"m37_sim_{name}", default)

    columns = st.columns(3)
    sliders = {
        "tabs": ("标签页数", 60), "docs": ("文档数", 40), "ai_apps": ("AI 应用数", 10),
        "agents": ("并行 Agent 数", 10), "cu_browsers": ("Computer Use 额外浏览器", 6),
    }
    for index, (name, (label, limit)) in enumerate(sliders.items()):
        columns[index % len(columns)].slider(label, 0, limit, key=f"m37_sim_{name}")
    columns[2].slider("Docker 内存上限", 1.0, 16.0, step=0.5,
                      key="m37_sim_docker_budget_gb")
    for column, (name, label) in zip(st.columns(4), (("wechat", "微信"), ("qq", "QQ"), ("dingtalk", "钉钉"),
                                                    ("docker", "Docker"))):
        column.toggle(label, key=f"m37_sim_{name}")
    music, model = st.columns(2)
    music.radio("音乐", engine.MUSIC_OPTIONS, horizontal=True, key="m37_sim_music")
    model.selectbox("本地模型", tuple(engine.LOCAL_MODEL_OPTIONS), key="m37_sim_local_model")
    st.button("恢复默认", key="m37_sim_reset", on_click=_sim_reset)

    for metrics in (
        (("典型负载", "typical"), ("重度并发峰值", "peak"), ("约 4 年后的峰值", "long_term")),
        (("推荐最低", "min_gb"), ("推荐舒适", "comfort_gb"), ("长期舒适", "long_term_gb")),
    ):
        for column, (label, name) in zip(st.columns(3), metrics):
            column.metric(label, f"{sim[name]} GB")
    _table([{"项目": item["label"], "常态": f"{item['typical']:g} GB", "峰值": f"{item['peak']:g} GB"}
            for item in sim["items"]])
    _table([{"内存": f"{item['size']}GB", "常态剩余": f"{item['typical_free']:g} GB",
             "峰值剩余": f"{item['peak_free']:g} GB", "评价": item["level"]} for item in sim["headroom"]])
    if sim["pressure"]:
        st.markdown("**可能出现内存压力的场景**")
        st.markdown("\n".join(f"- {item}" for item in sim["pressure"]))
    st.caption("以上是估算，不是实机测试。macOS 会压缩内存、回收缓存，实际『已用内存』读数会与此不同。买机后可以对照活动监视器的内存压力和交换用量，回来调整这些参数。")


def _quote_rows(quotes, seed_pending=False):
    sources = {"seed": "初始报价", "manual": "手动记录", "import": "导入"}
    for quote in quotes:
        yield {
            **{label: quote[field] for field, label in QUOTE_LABELS.items()},
            "报价时间": mac.quote_time_label(quote), "记录时间": mac.recorded_time_label(quote, seed_pending),
            "更新时间": _beijing_label(quote["updated_at"]), "记录来源": sources[quote["source"]],
        }


def _quote_label(quote):
    return f"{mac.quote_time_label(quote)} · {mac.config_label(mac.config_key(quote))} · ¥{quote['price']:,} · {quote['channel']}"


def _csv_field(value):
    if isinstance(value, str) and (value.startswith(("\t", "\r", "\n")) or value.lstrip().startswith(("=", "+", "-", "@"))):
        return "'" + value
    return value


def _excel_export(frame):
    target = BytesIO()
    with pd.ExcelWriter(target, engine="openpyxl") as writer:
        frame.to_excel(writer, index=False, sheet_name="报价")
        for row in writer.sheets["报价"].iter_rows():
            for cell in row:
                if cell.data_type == "f":
                    cell.data_type = "s"
    return target.getvalue()


def _quote_exports(document, seed_pending):
    def quote_frame():
        return pd.DataFrame(_quote_rows(document["quotes"], seed_pending), columns=QUOTE_LABELS.values())

    def csv_export():
        frame = quote_frame().apply(lambda column: column.map(_csv_field))
        return frame.to_csv(index=False).encode("utf-8-sig")

    name = f"M37_Mac报价_{mac.parse_time(mac.now()):%Y_%m_%d}"
    downloads = (
        ("导出 CSV", csv_export, ".csv", "text/csv"),
        ("导出 Excel", lambda: _excel_export(quote_frame()), ".xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
        ("导出 JSON（完整备份）", lambda: mac.serialize(document).encode("utf-8"), ".json", "application/json"),
    )
    for column, (label, data, ext, mime) in zip(st.columns(3), downloads):
        column.download_button(label, data, name + ext, mime, key="m37_export_" + ext[1:], on_click="ignore")
    st.caption("每次保存都会在私有库留下历史版本，误删误改可以从私有库历史找回。")


def _edit_quote(quote_id, prefix):
    state = st.session_state
    document = state["m37_document"]
    quote = next(quote for quote in document["quotes"] if quote["id"] == quote_id)
    day = state[prefix + "quoted_at"]
    stamp = day.isoformat() if day else None
    if day and mac.quote_has_time(quote):
        quoted = mac.quote_time(quote).astimezone(mac.BEIJING)
        stamp = quote["quoted_at"] if day == quoted.date() else datetime.combine(day, quoted.timetz()).isoformat()
    cores = state[prefix + "cores"] or (None, None)
    changes = {field: state[prefix + field] for field in ("price", "channel", "condition", "region", *TEXT_LABELS)}
    changes.update(quoted_at=stamp, cpu_cores=cores[0], gpu_cores=cores[1])
    if quote["product"] == "MacBook Pro":
        changes["chassis"] = state[prefix + "chassis"]
    try:
        updated = mac.update_quote(document, quote_id, changes)
    except ValueError as error:
        state["m37_entry_error"] = str(error)
        return
    persist(updated, "报价已修改。")


def _reset_delete_confirm():
    st.session_state[DELETE_CONFIRM_KEY] = False


def _delete_quotes(quote_ids):
    state = st.session_state

    def remove(document):
        return mac.delete_quotes(document, quote_ids)

    try:
        document = remove(state["m37_document"])
    except ValueError as error:
        state["m37_entry_error"] = str(error)
        return
    # 按编号删除，其他设备刚改过账本时对最新账本重做一次即可。
    if persist(document, f"已删除 {len(quote_ids)} 条报价。", retry=remove):
        state[DELETE_KEY] = []
        state[DELETE_CONFIRM_KEY] = False


def _delete_row(quotes):
    by_id = {quote["id"]: quote for quote in quotes}
    state = st.session_state
    # 切换配置筛选后，去掉已不在当前列表里的选择。
    kept = [qid for qid in state.get(DELETE_KEY, []) if qid in by_id]
    if kept != state.get(DELETE_KEY):
        state[DELETE_KEY] = kept
        state[DELETE_CONFIRM_KEY] = False
    pick, confirm, action = st.columns((6, 1.3, 1.5), vertical_alignment="bottom")
    chosen = pick.multiselect("删除报价", list(by_id), format_func=lambda qid: _quote_label(by_id[qid]),
                              key=DELETE_KEY, on_change=_reset_delete_confirm,
                              placeholder="选择要删除的报价，可直接输入价格或芯片搜索")
    confirmed = confirm.checkbox("确认删除", key=DELETE_CONFIRM_KEY, disabled=not chosen)
    action.button("删除选中报价", key="m37_delete", disabled=not (chosen and confirmed),
                  on_click=_delete_quotes, args=(chosen,))


def _edit_form(quote, catalog):
    quote_id = quote["id"]
    prefix = f"m37_edit_{quote_id}_"
    with st.form(prefix + "form"):
        price, channel, condition, region = st.columns(4)
        price.number_input("实际报价（元）", mac.MIN_PRICE, mac.MAX_PRICE, value=quote["price"], step=100,
                           key=prefix + "price")
        channel.selectbox("渠道", mac.CHANNELS, index=mac.CHANNELS.index(quote["channel"]), key=prefix + "channel")
        condition.selectbox("商品状态", mac.CONDITIONS, index=mac.CONDITIONS.index(quote["condition"]),
                            key=prefix + "condition")
        region.selectbox("版本", mac.REGIONS, index=mac.REGIONS.index(quote["region"]), key=prefix + "region")
        _text_inputs(prefix, quote)
        day = mac.quote_time(quote).astimezone(mac.BEIJING).date() if quote["quoted_at"] is not None else None
        st.date_input("报价日期", value=day, min_value=datetime(2006, 1, 1).date(),
                      max_value=max(day or datetime.now(mac.BEIJING).date(), datetime.now(mac.BEIJING).date()),
                      key=prefix + "quoted_at")
        key = mac.config_key(quote)
        if key.product == "MacBook Pro":
            chassis = list(dict.fromkeys([*mac.chassis_options(catalog, key.screen_in), key.chassis, None]))
            st.selectbox("模具", chassis, index=chassis.index(key.chassis), format_func=mac.chassis_short,
                         key=prefix + "chassis")
        # Both selectors belong to the same form, so core options cover all chassis of this size.
        stored = (key.cpu_cores, key.gpu_cores) if key.cpu_cores is not None else None
        cores = list(dict.fromkeys([*mac.core_options(catalog, key.product, key.screen_in, None, key.chip), stored, None]))
        st.selectbox("CPU+GPU 核心", cores, index=cores.index(stored), format_func=_core_label, key=prefix + "cores")
        st.form_submit_button("保存修改", on_click=_edit_quote, args=(quote_id, prefix))


def _management_tab(document, catalog, seed_pending):
    groups = mac.group_quotes(document, catalog)
    if groups:
        options = [None, *sorted(groups, key=mac.config_label)]
        _choice("m37_manage_filter", options)
        key = st.selectbox("按配置筛选", options, format_func=lambda key: "全部配置" if key is None else mac.config_label(key),
                           key="m37_manage_filter")
        quotes = sorted(document["quotes"] if key is None else groups[key], key=mac.quote_time, reverse=True)
        _table(list(_quote_rows(quotes, seed_pending)), QUOTE_LABELS.values())
        _delete_row(quotes)
        by_id = {quote["id"]: quote for quote in quotes}
        _choice("m37_manage_quote", list(by_id))
        selected = st.selectbox("选择报价", list(by_id), format_func=lambda qid: _quote_label(by_id[qid]),
                                key="m37_manage_quote")
        with st.expander("编辑选中的报价"):
            _edit_form(by_id[selected], catalog)
    else:
        st.info("还没有报价记录。")
    _quote_exports(document, seed_pending)


def _catalog_tab(catalog):
    st.subheader("规格库")
    st.caption("官方规格来自苹果技术规格页；跑分、功耗、持续性能来自所列第三方来源。用户报价不会被当作规格确认。")
    st.write(catalog["lineup_notes"])
    if catalog["unverified"]:
        with st.expander("待核实事项"):
            for note in catalog["unverified"]:
                st.write(note)
    rows = []
    for entry in catalog["variants"]:
        price = entry["cn_price"]
        price_label = (f"¥{price['base_price']:,}（{price['base_memory_gb']}GB / {mac.format_storage(price['base_ssd_gb'])}）"
                       if price else "—")
        rows.append({
            "产品": entry["product"], "屏幕": entry["screen_in"], "模具": entry["chassis"], "发布": entry["release"],
            "在售": "是" if entry["sold_new"] else "已停售", "芯片": entry["chip"],
            "CPU": f"{entry['cpu_cores']} 核" + (f"（{entry['cpu_split']}）" if entry["cpu_split"] else ""),
            "GPU": entry["gpu_cores"], "内存选项": " / ".join(f"{size}GB" for size in entry["memory_options"]),
            "带宽（GB/s）": entry["bandwidth_gbs"], "SSD 选项": " / ".join(map(mac.format_storage, entry["ssd_options"])),
            "重量（kg）": entry["weight_kg"], "屏幕类型": entry["display"], "外接显示器": entry["external_displays"],
            "GB6 单核": entry["gb6_single"], "GB6 多核": entry["gb6_multi"], "GB6 来源": entry["gb6_source"],
            "待机功耗（W）": entry["power_idle_w"], "最大功耗（W）": entry["power_max_w"],
            "官网起售价": price_label, "核实日期": entry["verified_at"],
        })
    _table(rows)
    if catalog["third_party"]:
        st.markdown("**第三方数据**")
        _table([{"机型": item["product"], "指标": item["metric"], "数值": item["value"],
                 "测试条件": item["condition"], "来源": item["source"], "链接": item["url"]}
                for item in catalog["third_party"]],
               column_config={"链接": st.column_config.LinkColumn()})


def _scoring_notes(settings):
    rate = engine.yuan_per_point(settings["weights"])
    equivalent = f"1 分 ≈ ¥{rate:,.0f}" if rate is not None else "价格权重为 0，不折算金额"
    st.subheader("评分说明")
    st.markdown(f"""
**两层评分**

- 需求适用度是内存、CPU、体验、SSD 和常驻五项的加权平均，反映机器对当前用法的匹配程度。
- 综合分把需求和报价放在一起。六项权重按总和归一化，再将各项分数乘权重后相加。
- 默认权重为价格 25、内存 30、CPU 15、体验 10、SSD 10、常驻 10。

**六个维度**

- 价格在 ¥5,000 时为 100 分，在 ¥35,000 时为 0 分，中间线性计分，区间外取端点分。
- 内存按容量分段插值。典型负载的 75% 对应 0 分，典型负载除以 0.85 对应 50 分。
- 峰值除以 0.80 对应 80 分，长期峰值除以 0.80 对应 95 分，后一个容量翻倍对应 100 分。
- CPU 使用 Geekbench 6 单核 40%、多核 60%。单核 2,600、多核 12,000 各对应 60 分，按对数增长。
- 单核达到基准 1.5 倍、多核达到基准 2 倍，各自封顶 100 分。任一跑分缺失时 CPU 按 55 分计。
- 体验由便携需求和机型形态共同决定，叠加规格库模具调整。台式机按已有显示器和键鼠计。
- SSD 按容量插值。笔记本 256GB、512GB、1TB、2TB、4TB、8TB 分别为 10、60、85、95、99、100 分。
- 同样容量的台式机分别为 30、70、88、96、99、100 分，反映台式机外接扩容的便利。
- 常驻基础分为 Mac mini 90、Mac Studio 92、16 英寸 MacBook Pro 72、14 英寸 MacBook Pro 70。
- 14 英寸 Max 或 Ultra 基础分为 62。规格库散热修正计入，结果限制在 0–100 分。

**升级折算与内存估算**

- 当前 {equivalent}。有价格权重时，按价格分线性区间和当前价格权重折算需求分差，供判断差价是否划算。
- 典型内存是系统与各应用常态用量之和。峰值计入各应用额外用量的 60%，再加上所选本地模型的全部用量。
- 长期峰值在当前峰值上预留 20%。推荐最低、推荐舒适、长期舒适分别按 85%、80%、80% 的内存填充率取可选档位。
- GPU 核心和带宽用于辨认及展示规格。云端 AI 的模型推理由服务端处理，本机评分集中在办公、并发和交互负载。
- 「升级值不值」可另外参考本地 Photoshop 或 Blender 的跑分与报价；推荐排名仍按办公需求评分。

**价格与数据**

- 「被压制」表示另一个候选价格至多相同、所有需求维度分数都至少相同，且价格或至少一个维度占优。
- 对过期报价，先刷新再判断。仅有一条符合状态的报价时，先比另一家渠道。
- 当前价高于历史最低不超过 1% 时可以下手，超过 1% 至 3% 时差距较小，超过 3% 时可等价。
- 报价为手动记录，下单前核对库存、优惠条件和商品状态。
- 规格来自规格库，跑分使用所列第三方数据。体验与常驻分由规则估算，可在设置里调整权重。
""")


def main():
    title = "MAC跟踪"
    st.set_page_config(page_title=title, page_icon="💻", layout="wide")
    render_home_link()
    st.title(title)
    st.caption("按云端 AI + 重度办公的真实需求，给每台候选 Mac 打分，并告诉你加钱升级值不值、要不要等价格。评分是确定性规则，不调用任何 AI。")
    state = st.session_state
    if "m37_document" not in state:
        result = cloud.load_document(secrets=st.secrets)
        if not result["ok"]:
            st.error(result["message"])
            st.button("重新读取", key="m37_reload", on_click=_reset_page)
            st.stop()
        _apply_cloud(result)

    try:
        catalog = mac.load_catalog()
    except (ValueError, OSError) as error:
        st.error(f"规格库读取失败：{error}")
        st.stop()

    # 本次已是整页刷新，记报价区域不必再触发一次。
    state.pop(REFRESH_KEY, None)
    if state["m37_seed_pending"]:
        st.info(SEED_MESSAGE)
    for key, show in (("m37_entry_error", st.error), ("m37_flash", st.success), ("m37_rank_flash", st.info)):
        message = state.pop(key, None)
        if message:
            show(message)

    document = state["m37_document"]
    at = mac.now()
    settings = _settings()
    sim = engine.simulate({name: state.get(f"m37_sim_{name}", default)
                           for name, default in engine.SIM_DEFAULTS.items()})
    rank_result = engine.rank(document, catalog, settings, sim, at)
    # 由服务端记住当前页签，整页刷新或顶部出现提示后仍停在原页签。
    showcase, entry, upgrade, history, memory, management, specs = st.tabs(
        TAB_NAMES, key=TAB_KEY, on_change="rerun")
    with showcase:
        _showcase_tab(document, rank_result, sim, settings, state["m37_seed_pending"])
    with entry:
        _quick_entry(catalog, settings, sim)
        _custom_entry(catalog, settings, sim)
    if upgrade.open:
        with upgrade:
            _upgrade_tab(rank_result, settings)
    else:
        for key in ("m37_graphics_workload", "m37_graphics_share"):
            if key in state:
                state[key] = state[key]
    if history.open:
        with history:
            _history_tab(document, catalog, settings, at)
    elif "m37_history_key" in state:
        state["m37_history_key"] = state["m37_history_key"]
    # Ranking and quote entry consume the simulator widget state on every run.
    with memory:
        _sim_tab(sim)
    with management:
        _management_tab(document, catalog, state["m37_seed_pending"])
    if specs.open:
        with specs:
            _catalog_tab(catalog)
            _scoring_notes(settings)


main()
