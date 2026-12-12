"""Public project descriptions and release notes, without loading business data."""

from __future__ import annotations

import json
import re
from html import escape
from pathlib import Path

import streamlit as st

from utils.tool_catalog import SECTION_LABELS, STATUS_LABELS, filter_projects, project_status
from utils.ui_theme import native_page, registered_page_paths, tool_page_href, tool_query_params


PROJECT_OVERVIEW_VERSION = 6
UPDATES_PATH = Path(__file__).resolve().parents[1] / "config" / "public_project_updates.json"


def _action(tool):
    return "进入项目" if project_status(tool) == "current" else "查看说明"


def build_project_rows(tools, *, native=False) -> str:
    rows = []
    for tool in tools:
        state = project_status(tool)
        locked = '<span class="overview-badge">需密码</span>' if tool.get("locked") else ""
        section = SECTION_LABELS.get(tool.get("section"), "")
        title = escape(tool["title"])
        if native:
            title_html = f'<strong class="overview-native-title">{title}</strong>'
            action_html = ""
        else:
            href = escape(tool_page_href(tool), quote=True)
            title_html = f'<a href="{href}" target="_self">{title}</a>'
            action_html = f'<a class="overview-open" href="{href}" target="_self">{_action(tool)} →</a>'
        rows.append(
            '<article class="overview-row">'
            '<div class="overview-name">'
            f'<span class="overview-code">{escape(tool["code"])}</span>'
            f'{title_html}'
            f'<span class="overview-badge overview-{state}">{STATUS_LABELS[state]}</span>{locked}'
            f'<small>{escape(section)} · {escape(tool.get("tag", ""))}</small>'
            '</div>'
            f'<p>{escape(tool.get("desc", ""))}</p>'
            f'{action_html}'
            '</article>'
        )
    return '<div class="overview-list">' + "".join(rows) + '</div>'


def render_project_rows(tools, *, key="overview-page-links", registered=None):
    if registered is None:
        registered = registered_page_paths()
    if not registered:
        st.markdown(build_project_rows(tools), unsafe_allow_html=True)
        return
    with st.container(key=key):
        for tool in tools:
            if tool["page"] not in registered:
                st.markdown(build_project_rows([tool]), unsafe_allow_html=True)
                continue
            st.markdown(build_project_rows([tool], native=True), unsafe_allow_html=True)
            st.page_link(native_page(*registered[tool["page"]]), label=f"{_action(tool)} →", help=tool["title"],
                         query_params=tool_query_params(tool))


def load_public_updates() -> list[dict]:
    updates = json.loads(UPDATES_PATH.read_text(encoding="utf-8"))
    return sorted(updates, key=lambda item: item["date"], reverse=True)


def build_update_rows(updates) -> str:
    rows = []
    for item in updates:
        commit = item.get("commit", "")
        source = (
            f'<a href="https://github.com/yaoy2/yao_1/commit/{commit}" target="_blank" '
            'rel="noopener noreferrer">查看变更 ↗</a>'
            if re.fullmatch(r"[0-9a-f]{7,40}", commit) else ""
        )
        rows.append(
            '<article class="overview-update">'
            f'<time>{escape(item["date"])}</time>'
            '<div>'
            f'<strong>{escape(item["title"])}</strong>'
            f'<p>{escape(item["summary"])}</p>'
            f'</div>{source}</article>'
        )
    return '<div class="overview-list">' + "".join(rows) + '</div>'
