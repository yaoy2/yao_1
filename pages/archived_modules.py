"""A read-only summary of the retired toolbox modules."""

import json
from pathlib import Path

import streamlit as st

from utils.ui_theme import render_home_link


ROOT = Path(__file__).resolve().parents[1]


def render_archive_entry(entry: dict, *, expanded: bool) -> None:
    with st.container(gap="xxsmall"):
        identity, purpose = st.columns([2, 3], vertical_alignment="center")
        identity.markdown(f"**{entry['code']} · {entry['title']}** :gray-background[已归档]")
        identity.caption(entry["active"])
        purpose.write(entry["purpose"])
        with st.expander(f"展开查看 · {entry['code']}", expanded=expanded):
            did = "\n".join(f"- {item}" for item in entry["did"])
            looked = "  \n".join(entry["looked"])
            st.markdown(
                f"**做了什么**\n\n{did}\n\n"
                f"**大概样子**\n\n{looked}\n\n"
                f"**规模**　移除 {entry['size']:,} 行 Python\n\n"
                f"[查看当时的代码快照]({entry['snapshot_url']})"
            )
            if entry.get("image"):
                st.image(str(ROOT / entry["image"]))


st.set_page_config(page_title="已归档模块 · YaoYao", layout="wide")
render_home_link()
st.title("已归档模块")

entries = json.loads((ROOT / "config" / "archived_modules.json").read_text(encoding="utf-8"))
selected = st.query_params.get("m")
for entry in sorted(entries, key=lambda item: item["code"] != selected):
    render_archive_entry(entry, expanded=entry["code"] == selected)
