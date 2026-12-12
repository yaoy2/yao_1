"""M21：Awesome Design MD 本地只读展示入口。"""

from __future__ import annotations

import importlib

import streamlit as st

from utils import awesome_design_md as designs
from utils.styles import load_css
from utils.ui_theme import render_home_link

if not hasattr(designs, "filter_designs"):
    designs = importlib.reload(designs)


@st.fragment
def render_reader():
    items = designs.discover_designs()
    if not items:
        st.warning("暂时没有可用的设计文档。")
        return

    search, picker = st.columns([1, 1])
    query = search.text_input("筛选设计系统", icon=":material/search:", placeholder="输入品牌名或关键词，如 apple、dark")
    matches = designs.filter_designs(items, query)
    if not matches:
        st.info("没有匹配的设计系统。请缩短关键词，或清空筛选查看全部。")
        return

    slug = picker.selectbox(
        f"选择设计系统（{len(matches)}）", list(matches),
        format_func=lambda value: matches[value]["title"],
    )
    selected = matches[slug]
    try:
        metadata, body = designs.load_design_document(selected)
        size = selected["design_path"].stat().st_size
    except OSError:
        st.warning("当前文档已移动或暂时无法读取，请重新选择。")
        return
    sections = designs.heading_names(body)

    total, document, headings = st.columns(3)
    total.metric("本地设计系统", len(items))
    document.metric("当前文档大小", f"{size / 1024:.1f} KB")
    headings.metric("主要章节", len(sections))
    st.subheader(selected["title"])
    if selected["description"]:
        st.info(selected["description"])
    st.caption(f"仓库来源：assets/awesome-design-md/design-md/{slug}/DESIGN.md")
    if sections:
        st.caption("章节：" + " · ".join(sections))

    st.markdown("#### DESIGN.md")
    st.markdown(body, unsafe_allow_html=False)
    readme = designs.load_readme(selected)
    if readme:
        with st.expander("查看来源说明（只读）"):
            st.code(readme, language="markdown")
    with st.expander("查看文件头元数据（只读）"):
        st.code("\n".join(f"{key}: {value}" for key, value in metadata.items()), language="yaml")


st.set_page_config(page_title="Awesome Design MD", page_icon="🧩", layout="wide")
render_home_link()
st.markdown(f"<style>{load_css('showcase.css')}</style>", unsafe_allow_html=True)
st.markdown(
    '<div class="showcase"><section class="showcase-intro">'
    '<div class="showcase-kicker">M21 · DESIGN REFERENCE</div>'
    '<h1>🧩 Awesome Design MD</h1>'
    '<p>按品牌、配色或风格检索本地设计规范，查看原文和章节。页面只读。</p>'
    '</section></div>',
    unsafe_allow_html=True,
)
render_reader()
