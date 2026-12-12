"""Public navigation index; reads descriptions, never project business records."""

from collections import Counter
import importlib

import streamlit as st

from utils import project_overview, ui_theme

if getattr(ui_theme, "UI_THEME_VERSION", 0) < 8:
    ui_theme = importlib.reload(ui_theme)
if getattr(project_overview, "PROJECT_OVERVIEW_VERSION", 0) < 6:
    project_overview = importlib.reload(project_overview)

from utils.project_overview import (
    SECTION_LABELS,
    STATUS_LABELS,
    build_update_rows,
    filter_projects,
    load_public_updates,
    project_status,
    render_project_rows,
)
from utils.styles import load_css
from utils.ui_theme import _load_homepage_tools, registered_page_paths, render_home_link
from utils.version import get_app_version


@st.fragment
def render_catalog(tools):
    search_col, section_col, status_col = st.columns([3, 1, 1])
    query = search_col.text_input("搜索项目", icon=":material/search:", placeholder="输入编号、项目名或用途，如 M20 月报")
    section = section_col.selectbox(
        "分类", ["all", *SECTION_LABELS], format_func=lambda value: SECTION_LABELS.get(value, "全部分类")
    )
    status = status_col.selectbox(
        "状态", ["all", *STATUS_LABELS], format_func=lambda value: STATUS_LABELS.get(value, "全部状态")
    )
    selected = filter_projects(tools, query, section, status)
    if not selected:
        st.info("没有匹配的项目，可以缩短关键词或切换分类、状态。")
        return
    registered = registered_page_paths()
    if section != "all" or status != "all" or query.strip():
        st.caption(f"找到 {len(selected)} 个入口")
        render_project_rows(selected, registered=registered)
        return
    current = [tool for tool in selected if not tool.get("blocked")]
    archived = [tool for tool in selected if tool.get("blocked")]
    render_project_rows(current, registered=registered)
    if archived:
        archive = st.expander(f"已归档的 {len(archived)} 个入口", key="overview_archive", on_change="rerun")
        if archive.open:
            with archive:
                render_project_rows(archived, key="overview-page-links-archived", registered=registered)


tools = _load_homepage_tools()
st.set_page_config(page_title="项目总览 · YaoYao", page_icon="🗂️", layout="wide")
render_home_link(tools=tools)
st.markdown(f"<style>{load_css('project_overview.css')}</style>", unsafe_allow_html=True)
st.title("项目总览")
if not tools:
    st.warning("项目清单暂时无法读取，请稍后重试。")
    st.stop()

counts = Counter(project_status(tool) for tool in tools)
st.markdown(
    '<div class="overview-summary">'
    f'<span>共 <strong>{len(tools)}</strong> 个入口</span>'
    + "".join(f'<span>{label} <strong>{counts[key]}</strong></span>' for key, label in STATUS_LABELS.items())
    + f'<span class="overview-badge">v{get_app_version()}</span></div>',
    unsafe_allow_html=True,
)

projects_tab, updates_tab = st.tabs(["项目清单", "简要更新"])
with projects_tab:
    render_catalog(tools)

with updates_tab:
    try:
        updates = load_public_updates()
        st.caption("只保留影响使用的近期变化，按日期倒序排列。")
        st.markdown(build_update_rows(updates), unsafe_allow_html=True)
    except (OSError, ValueError, KeyError, TypeError):
        st.warning("更新摘要暂时无法读取，项目清单仍可正常使用。")
    st.markdown("[查看代码更新历史 ↗](https://github.com/yaoy2/yao_1/commits/main/)")
