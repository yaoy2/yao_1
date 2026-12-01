"""Public usage guide for the local GoogleDrive document finder."""

import streamlit as st

from utils.ui_theme import render_home_link


st.set_page_config(page_title="M36 · 本地文档查找", page_icon="🔎", layout="wide")
render_home_link()
st.title("M36 · 本地文档查找")
st.write(
    "记得文件里讲过什么，就可以用自己的话查找。工具在本机检索 GoogleDrive 索引，"
    "返回候选文件、命中位置和原文片段，方便直接打开原件核对。"
)

with st.container(border=True):
    st.subheader("模拟查询")
    question, result = st.columns([1, 1.5])
    with question:
        st.caption("你记得的大意")
        st.write("“布置自然展的时候，好像说过下雨要把门口那块牌子搬去哪儿。”")
    with result:
        st.caption("模拟文件与命中片段")
        st.markdown("`示例资料 / 自然展 / 布展手册.pdf`　·　第 4 页")
        st.write("“遇降雨，将入口处的导览立牌移至一楼连廊。”")

st.subheader("在本机查询")
st.markdown("[首次安装与模型准备 ↗](https://github.com/yaoy2/yao_1/tree/main/integrations/drive_finder)")
st.write("在工具箱仓库目录运行下面的命令，把引号内的示例换成想找的内容。")
st.code(
    'python integrations/drive_finder/drive_finder.py search "下雨时门口那块牌子要搬去哪儿"',
    language="powershell",
)
st.subheader("更新索引")
st.write("新增、修改或移动文件后，在同一目录执行更新。后续查询直接使用更新后的索引。")
st.code("python integrations/drive_finder/drive_finder.py refresh", language="powershell")
