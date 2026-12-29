import importlib
from html import escape
from urllib.parse import quote

import streamlit as st

from utils import home_theme, ui_theme
from utils.tool_catalog import SECTION_LABELS, filter_projects, project_status, tool_order

if getattr(ui_theme, "UI_THEME_VERSION", 0) < 9:
    ui_theme = importlib.reload(ui_theme)
# Refresh legacy Cloud imports so stylesheet changes become visible immediately.
if getattr(home_theme, "HOME_THEME_VERSION", 0) < 5:
    home_theme = importlib.reload(home_theme)
from utils.home_theme import apply_home_theme
from utils.version import get_app_version

TOOLS = [
    {
        "title": "工作台",
        "desc": "在一页里看收件进度、缺交名单、按人合并的催办文字和未完成待办。进度由本机定时查收后更新。",
        "tag": "收件进度 · 催办 · 待办",
        "created": "2026_12_27",
        "page": "pages/39_40_workbench.py",
        "code": "M40",
        "pinned": True,
        "icon": "🗂️",
        "accent": "green",
        "locked": True,
        "section": "行政",
    },
    {
        "title": "PUBG 仓库",
        "desc": "记录游戏时间、内容和截图；登记 G币数量与到期时间，越快到期越靠前；记下每天开到和分解的武器，管理成长武器库存。",
        "tag": "G币到期 · 开箱分解 · 成长武器",
        "created": "2026_12_09",
        "page": "pages/38_39_pubg_vault.py",
        "code": "M39",
        "icon": "🎒",
        "accent": "amber",
        "section": "个人",
    },
    {
        "title": "钉钉事项雷达",
        "desc": "跟踪钉钉对话中的待办、回复与追问，核对原文依据并管理事项进展。",
        "tag": "事项跟踪 · 进展 · 原文依据",
        "created": "2026_12_08",
        "page": "pages/37_38_dingtalk_radar.py",
        "code": "M38",
        "icon": "📡",
        "accent": "cyan",
        "locked": True,
        "section": "行政",
    },
    {
        "title": "MAC跟踪",
        "desc": "记录各渠道 Mac 报价，按云端 AI 与重度办公的真实需求评分排名，算清内存、硬盘、芯片升级值不值和要不要等价。",
        "tag": "报价记录 · 需求评分 · 升级分析",
        "created": "2026_12_06",
        "page": "pages/36_37_mac_buyer.py",
        "code": "M37",
        "icon": "💻",
        "accent": "cyan",
        "section": "个人",
    },
    {
        "title": "本地文档查找",
        "desc": "用记得的事情或大意查找 GoogleDrive 文件，凭正文片段、页码和原件路径核对结果。查看本机查询与索引更新用法。",
        "tag": "自然语言 · 正文检索",
        "created": "2026_12_02",
        "page": "pages/35_36_drive_finder.py",
        "code": "M36",
        "icon": "🔎",
        "accent": "green",
        "section": "个人",
    },
    {
        "title": "市场复盘日志",
        "desc": "查看原市场复盘日历和政策归档功能说明。看盘及复盘任务已停止。",
        "tag": "已停用",
        "created": "2026_11_29",
        "page": "pages/archived_modules.py",
        "code": "M35",
        "icon": "📅",
        "accent": "cyan",
        "blocked": True,
        "blocked_mark_position": "right",
        "section": "archived",
    },
    {
        "title": "工作导航",
        "desc": "按工作查阅办理地图、对接单位、要求与踩坑提醒，自行维护指南、流程节点和历年办理记录。",
        "tag": "工作指南 · 流程 · 历年记录",
        "created": "2026_11_17",
        "page": "pages/33_34_work_guides.py",
        "code": "M34",
        "icon": "🧭",
        "accent": "green",
        "locked": True,
        "section": "行政",
    },
    {
        "title": "中国通史图读",
        "desc": "从武王伐纣读到秦朝兴亡、楚汉相争与汉朝建立；两卷16节，配古今地名、战局地图和人物典故。",
        "tag": "历史 · 图文阅读",
        "created": "2026_11_15",
        "page": "pages/32_33_chinese_history.py",
        "code": "M33",
        "icon": "📚",
        "accent": "green",
        "section": "个人",
    },
    {
        "title": "倪海厦知识库",
        "desc": "按体系查阅紫微、命卦、易经人间道与阳宅地脉，完整保留规则、条件、例外、专题推导及出处。手动指令更新。",
        "tag": "知识积累 · 全文检索",
        "created": "2026_10_30",
        "page": "pages/31_32_nihaixia_knowledge.py",
        "code": "M32",
        "icon": "☯",
        "accent": "amber",
        "locked": True,
        "section": "个人",
    },
    {
        "title": "QQ 归档机器人",
        "desc": "介绍 QQ 群消息与附件归档、按需 AI 整理、保存位置和验收进度；接收与处理由 L 电脑运行。",
        "tag": "群归档 · AI 整理",
        "created": "2026_10_26",
        "page": "pages/30_31_qq_archive.py",
        "code": "M31",
        "icon": "🤖",
        "accent": "cyan",
        "section": "行政",
    },
    {
        "title": "职称评审",
        "desc": "查阅已确认的评审要求，登记收件，按材料出处保存逐人初审、待补问题与学院汇总。",
        "tag": "收件 · 初审 · 汇总",
        "created": "2026_10_09",
        "page": "pages/29_30_title_review.py",
        "code": "M30",
        "icon": "📋",
        "accent": "cyan",
        "section": "行政",
    },
    {
        "title": "人生指南",
        "desc": "翻阅《高性价比人生指南》PDF，按关键词、章节和条件检索；输入具体问题定位相关条目，查看原文与出处。",
        "tag": "阅读 · 检索 · 决策",
        "created": "2026_10_06",
        "page": "pages/28_29_life_decision_guide.py",
        "code": "M29",
        "icon": "📖",
        "accent": "green",
        "section": "个人",
    },
    {
        "title": "Newspaper",
        "desc": "每日新闻项目已暂停，自动更新、即时采集及阅读同步停止；历史日报、收藏和笔记保留。",
        "tag": "已暂停",
        "created": "2026_10_04",
        "page": "pages/27_28_newspaper.py",
        "code": "M28",
        "paused": True,
        "accent": "amber",
        "section": "个人",
    },
    {
        "title": "问山集",
        "desc": "同一输入同时交给 GPT、Grok、Gemini，分栏查看各自回答；每个模型保留独立上下文，支持连续对话、单独重试和导出。需启动本机工作台并登录对应工具。",
        "tag": "AI 对照",
        "created": "2026_10_04",
        "page": "pages/26_27_ai_discussion_room.py",
        "code": "M27",
        "accent": "green",
        "section": "个人",
    },
    {
        "title": "PUBG 密室地图",
        "desc": "切换地图查看高清密室位置标记，支持缩放、拖动和原图下载，排除帕拉莫和卡拉金。",
        "tag": "游戏地图",
        "created": "2026_10_02",
        "page": "pages/25_26_pubg_secret_maps.py",
        "code": "M26",
        "accent": "amber",
        "section": "个人",
    },
    {
        "title": "随手传",
        "desc": "手机用蜂窝网络发送原文件，办公电脑 L 自动按日期保存，不压缩、不覆盖。",
        "tag": "手机传文件",
        "created": "2026_09_21",
        "page": "pages/24_25_phone_transfer.py",
        "code": "M25",
        "accent": "cyan",
        "section": "行政",
    },
    {
        "title": "邮件工作台",
        "desc": "集中筛选邮件、跟进到期待办和查阅简报。",
        "tag": "已弃用",
        "created": "2026_09_06",
        "page": "pages/archived_modules.py",
        "code": "M24",
        "accent": "cyan",
        "locked": False,
        "blocked": True,
        "blocked_mark_position": "right",
        "section": "archived",
    },
    {
        "title": "docker-monitor",
        "desc": "只读展示本机三个 Docker 任务：TrendRadar、AIHOT 增量、德亚显卡报价，均走同一条钉钉。",
        "tag": "Docker 监控",
        "created": "2026_09_03",
        "page": "pages/22_23_docker_monitor.py",
        "code": "M23",
        "accent": "green",
        "section": "个人",
    },
    {
        "title": "Planner-Executor",
        "desc": "展示按任务选路的 GPT/Luna 与 Codex/Grok 协作：小改直接完成、执行量大再委派，并记录真实样本与总成本边界。",
        "tag": "AI 协作",
        "created": "2026_08_31",
        "page": "pages/21_22_gpt_planner_luna_executor.py",
        "code": "M22",
        "accent": "magenta",
        "section": "个人",
    },
    {
        "title": "Awesome Design MD",
        "desc": "只读浏览本地拉取的 74 组品牌 DESIGN.md 设计规范，为页面设计和 AI 生成界面提供视觉参考。",
        "tag": "视觉资产",
        "created": "2026_08_31",
        "page": "pages/20_21_awesome_design_md.py",
        "code": "M21",
        "accent": "cyan",
        "section": "个人",
    },
    {
        "title": "文件分发",
        "desc": "月报、纪要、考勤、发票、新闻、发文、专项材料和个人收藏。在 Ding2026 中双击对应平台的程序，核对后分发。",
        "tag": "本地工具",
        "created": "2026_08_31",
        "page": "pages/19_20_ding2026.py",
        "code": "M20",
        "accent": "green",
        "section": "行政",
    },
    {
        "title": "概念寓言馆",
        "desc": "Codex 把概念写成寓言，本馆集中保存，便于检索与重读。",
        "tag": "概念学习",
        "created": "2026_08_26",
        "page": "pages/18_19_concept_fables.py",
        "code": "M19",
        "accent": "magenta",
        "section": "个人",
    },
    {
        "title": "评分工作台使用说明",
        "desc": "说明旧评分工具的操作流程、分数口径和工作资料位置。",
        "tag": "已归档",
        "created": "2026_07_12",
        "page": "pages/archived_modules.py",
        "code": "M18",
        "accent": "amber",
        "blocked": True,
        "section": "archived",
    },
    {
        "title": "教学评分工作台",
        "desc": "按任务管理小组评分，审核个人调整并导出成绩工作簿。",
        "tag": "已停用",
        "created": "2026_07_12",
        "page": "pages/archived_modules.py",
        "code": "M17",
        "accent": "green",
        "blocked": True,
        "blocked_mark_position": "right",
        "section": "archived",
    },
    {
        "title": "旧版报告评分与成绩联动",
        "desc": "整理小组报告和组员名单，把评分结果匹配到成绩表。",
        "tag": "已停用",
        "created": "2026_07_05",
        "page": "pages/archived_modules.py",
        "code": "M16",
        "accent": "cyan",
        "blocked": True,
        "blocked_mark_position": "right",
        "section": "archived",
    },
    {
        "title": "邮件通知编辑器",
        "desc": "粘贴通知全文后自动识别标题、编号、正文、落款和日期，并嵌入现有邮件排版工具一键预览与导出。",
        "tag": "通知排版",
        "created": "2026_07_01",
        "page": "pages/15_0_email_notice.py",
        "code": "M15",
        "accent": "amber",
        "section": "行政",
    },
    {
        "title": "待办清单",
        "desc": "记录日常待办、自动识别截止日期和时间，完成后软归档，并通过本地备份和 GitHub 同步保护数据。",
        "tag": "任务管理",
        "created": "2026_06_29",
        "page": "pages/14_todos.py",
        "code": "M14",
        "pinned": True,
        "accent": "green",
        "locked": True,
        "section": "行政",
    },
    {
        "title": "LLM 余额管理",
        "desc": "输入一个 OpenAI Admin API Key，查看各项目的月度消费上限、已用金额、预计剩余额度和每把 Key 的到期时间。",
        "tag": "AI 工具管理",
        "created": "2026_06_22",
        "page": "pages/00_13_llm_budget.py",
        "code": "M13",
        "accent": "cyan",
        "locked": True,
        "section": "个人",
    },
    {
        "title": "Recorder_笔记",
        "desc": "集中查看录音转写稿、AI 整理稿及备注。",
        "tag": "已停用",
        "created": "2026_05_24",
        "page": "pages/archived_modules.py",
        "code": "M11",
        "accent": "green",
        "locked": False,
        "blocked": True,
        "blocked_mark_position": "right",
        "section": "archived",
    },
    {
        "title": "灵感便签盒",
        "desc": "快速记录灵感、摘录、待办和写作素材，支持标签、色卡和 Markdown 硬备份。",
        "tag": "知识管理",
        "created": "2026_05_24",
        "page": "pages/03_10_memos.py",
        "code": "M10",
        "accent": "cyan",
        "section": "个人",
    },
    {
        "title": "配色方案预览",
        "desc": "查看沉淀的配色组合，为 PPT、通知和页面视觉提供参考。",
        "tag": "视觉资产",
        "created": "2026_05_17",
        "page": "pages/04_9_palette.py",
        "code": "M09",
        "accent": "amber",
        "section": "个人",
    },
    {
        "title": "预算速记台账",
        "desc": "记录支出、查看分类预算和导出流水，服务学院预算过程管理。",
        "tag": "预算管理",
        "created": "2026_05_16",
        "page": "pages/05_8_budget.py",
        "code": "M08",
        "pinned": True,
        "accent": "magenta",
        "locked": True,
        "section": "行政",
    },
    {
        "title": "微信归档",
        "desc": "把微信文章和网页内容沉淀为可复用资料，减少信息流失。",
        "tag": "知识归档",
        "created": "2026_05_04",
        "page": "pages/06_7_wechat.py",
        "code": "M07",
        "accent": "green",
        "section": "个人",
    },
    {
        "title": "课表查询-2026-2027-1",
        "desc": "查询 2026—2027 学年第一学期教师课表，支持日常协调、教室和教学安排确认。",
        "tag": "教学协调",
        "created": "2026_04_30",
        "page": "pages/07_6_schedule.py",
        "code": "M06",
        "accent": "cyan",
        "section": "行政",
    },
    {
        "title": "万能合并机",
        "desc": "把分散文件合成便于归档、转交和复核的结果，降低整理成本。",
        "tag": "文件整理",
        "created": "2025_12_18",
        "page": "pages/archived_modules.py",
        "code": "M05",
        "accent": "amber",
        "blocked": True,
        "section": "archived",
    },
    {
        "title": "Word 收割机",
        "desc": "从 Word 材料中提取、整理和汇总内容，适合行政材料批处理。",
        "tag": "文档处理",
        "created": "2025_12_17",
        "page": "pages/archived_modules.py",
        "code": "M04",
        "accent": "magenta",
        "blocked": True,
        "section": "archived",
    },
    {
        "title": "名单核对",
        "desc": "处理名单、报名表、汇总表之间的匹配、遗漏和交叉确认。",
        "tag": "名单治理",
        "created": "2025_12_12",
        "page": "pages/archived_modules.py",
        "code": "M03",
        "accent": "green",
        "blocked": True,
        "section": "archived",
    },
    {
        "title": "文件比对",
        "desc": "快速发现文件、名单与提交材料之间的差异，减少人工逐行核对。",
        "tag": "核对校验",
        "created": "2025_12_12",
        "page": "pages/archived_modules.py",
        "code": "M02",
        "accent": "cyan",
        "blocked": True,
        "section": "archived",
    },
    {
        "title": "报告评分",
        "desc": "已弃用：旧版提示词评分流程过期，后续改用 DeepSeek 网页版完成评分。",
        "tag": "已弃用",
        "created": "2025_12_12",
        "page": "pages/archived_modules.py",
        "code": "M01",
        "accent": "amber",
        "blocked": True,
        "section": "archived",
    },
]


def get_homepage_tools(tools):
    return sorted(tools, key=tool_order)


def get_homepage_pages(tools, page_size=9):
    ordered_tools = get_homepage_tools(tools)
    pages = [
        ordered_tools[index : index + page_size]
        for index in range(0, len(ordered_tools), page_size)
    ]
    return pages or [[]]


def group_homepage_tools(tools):
    groups = {section: [] for section in SECTION_LABELS}
    for tool in get_homepage_tools(tools):
        section = "archived" if tool.get("blocked") else tool["section"]
        groups[section].append(tool)
    return groups


def build_section_href(section):
    return f"?section={quote(section)}"


def build_tool_status_icon_html(tool):
    if tool.get("blocked"):
        return (
            '<span class="tool-blocked" title="暂不开放" aria-label="已停用" role="img">'
            '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="m4 4 8 8m0-8-8 8"/></svg></span>'
        )
    if tool.get("paused"):
        return '<span class="tool-paused">已暂停</span>'
    if tool.get("locked"):
        return (
            '<span class="tool-lock" title="需要密码访问" aria-label="需要密码访问" role="img">'
            '<svg viewBox="0 0 16 16" aria-hidden="true">'
            '<path d="M5 7V5a3 3 0 0 1 6 0v2M3.5 7h9v7h-9z"/></svg></span>'
        )
    return ""


def _flyout_html(items):
    if not items:
        return '<p class="nav-flyout-empty">暂无开放模块</p>'
    return "".join(
        f'<a href="{escape(ui_theme.tool_page_href(tool))}" target="_self">'
        f'<span class="fly-code">{escape(tool["code"])}</span>'
        f'<span>{escape(tool["title"])}</span>{build_tool_status_icon_html(tool)}</a>'
        for tool in items
    )


def build_nav_html(current_section, groups):
    cats = ['<a class="nav-cat" href="project_overview" target="_self">总览</a>']
    for section, items in groups.items():
        active = ' aria-current="page"' if section == current_section else ""
        label = escape(SECTION_LABELS[section])
        cats.append(
            '<div class="nav-group">'
            f'<a class="nav-cat" href="{build_section_href(section)}" target="_self"{active}>{label}</a>'
            '<div class="nav-flyout">'
            f'<div class="nav-flyout-list">{_flyout_html(items)}</div>'
            "</div></div>"
        )
    return (
        '<header class="global-nav"><div class="global-nav-inner">'
        '<a class="brand" href="./" target="_self"><span class="brand-mark">Y</span>YaoYao\'s Space</a>'
        f'<nav class="nav-links" aria-label="模块分类">{"".join(cats)}</nav>'
        '<a class="browse-link" href="#modules" target="_self">浏览模块 ↓</a>'
        "</div></header>"
    )


def build_quick_links(tools):
    links = []
    for tool in sorted(tools, key=tool_order):
        if tool.get("pinned") and project_status(tool) == "current":
            links.append(
                f'<a href="{escape(ui_theme.tool_page_href(tool))}" target="_self">'
                f'<span class="quick-code">{escape(tool["code"])}</span>{escape(tool["title"])}'
                f'{build_tool_status_icon_html(tool)}</a>'
            )
    return f'<nav class="quick-links" aria-label="置顶常用">{"".join(links)}</nav>'


def build_store_html(tools):
    cards = []
    for tool in tools:
        code = escape(tool["code"])
        state = project_status(tool)
        action = "打开" if state == "current" else "查看说明"
        cards.append(
            f'<article class="store-card is-{state}" id="module-{code}">'
            f'<a class="card-link" href="{escape(ui_theme.tool_page_href(tool))}" target="_self">'
            f'<div class="store-meta"><span class="store-code">{code}</span>'
            f'<h3>{escape(tool["title"])}</h3>{build_tool_status_icon_html(tool)}'
            f'<span class="card-action">{action} <span aria-hidden="true">→</span></span></div>'
            f'<p>{escape(tool["desc"])}</p></a></article>'
        )
    return f'<div class="card-grid">{"".join(cards)}</div>'


def resolve_home_section(raw_value):
    if isinstance(raw_value, list):
        raw_value = raw_value[0] if raw_value else None
    return raw_value if raw_value in SECTION_LABELS else "行政"


@st.fragment
def render_catalog(section, section_tools):
    heading, search = st.columns([1, 1], vertical_alignment="center", gap="small")
    query = search.text_input(
        "搜索全部模块", key="home_search", label_visibility="collapsed", icon=":material/search:",
        placeholder="搜索全部模块，如 M20 月报、待办",
    ).strip()
    items = filter_projects(TOOLS, query) if query else section_tools
    title = "搜索结果" if query else SECTION_LABELS[section]
    heading.markdown(
        f'<h2 class="store-head" id="modules">{escape(title)}<span>{len(items)} 个模块</span></h2>',
        unsafe_allow_html=True,
    )
    if items:
        st.markdown(build_store_html(items), unsafe_allow_html=True)
    elif query:
        st.info("没有匹配的模块。试试更短的关键词，或清空搜索框返回当前分类。")
    else:
        st.markdown(
            '<div class="empty">当前分类暂无开放模块。'
            f'<a href="{build_section_href("archived")}" target="_self">查看已归档模块 →</a></div>',
            unsafe_allow_html=True,
        )


def render_home():
    st.set_page_config(page_title="YaoYao's Space", page_icon="⚡", layout="wide")
    apply_home_theme()
    section = resolve_home_section(st.query_params.get("section"))
    groups = group_homepage_tools(TOOLS)
    by_code = {tool["code"]: tool for tool in TOOLS}
    with st.container(key="home-nav", gap=None):
        st.markdown(f'<div class="apple-home">{build_nav_html(section, groups)}</div>', unsafe_allow_html=True)
    st.markdown(
        f"""
        <section class="product-tile">
          <div class="eyebrow">Yao · Campus · AI Operations</div>
          <h1>学院行政智能中枢</h1>
          <p class="lead-playful">Don't worry. Be happy.</p>
          {build_quick_links(TOOLS)}
        </section>
        """,
        unsafe_allow_html=True,
    )
    with st.container(key="home-catalog", gap="small"):
        render_catalog(section, groups[section])

    newspaper = by_code.get("M28")
    newspaper_link = ""
    if newspaper:
        newspaper_link = (
            f'<a href="{escape(ui_theme.tool_page_href(newspaper))}" target="_self">'
            f'{escape(newspaper["title"])} {build_tool_status_icon_html(newspaper)}</a>'
        )
    st.markdown(
        f"""
        <section class="quote-strip">
          <h2>前方没有胜利，挺住意味一切</h2>
          <div class="fine">YaoYao's Space · v{escape(get_app_version())} {newspaper_link}</div>
        </section>
        """,
        unsafe_allow_html=True,
    )


# CLI imports this module to host the official ASGI app. The Streamlit script
# runner executes it as __main__, rendering the same homepage and pages.
if __name__ == "__main__":
    render_home()
else:
    from utils.phone_transfer_api import lifespan, routes, server_error

    app = st.App(__file__, routes=routes, lifespan=lifespan, exception_handlers={Exception: server_error})
