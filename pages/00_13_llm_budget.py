"""M13 · Session-only OpenAI project budgets and key expiration dates."""

import hashlib

import streamlit as st

from utils import budget_auth, openai_budget
from utils.auth_gate import auth_gate_card
from utils.openai_budget_view import BEIJING, WEEK, money, render_projects
from utils.ui_theme import render_home_link


AUTH = "llm_budget_authenticated"


def clear_session():
    for key in list(st.session_state):
        if key.startswith("m13_") or key == AUTH:
            del st.session_state[key]


def require_auth():
    password = budget_auth.get_budget_password(st.secrets)
    if not password:
        # A standalone install has no shared credentials or stored reports to expose.
        if AUTH in st.session_state:
            clear_session()
        return
    fingerprint = hashlib.sha256(password.encode()).hexdigest()
    if st.session_state.get(AUTH) == fingerprint:
        return
    clear_session()
    with auth_gate_card(code="M13", title="LLM 余额管理", note="使用工具箱统一访问密码。"):
        with st.form("m13_login", clear_on_submit=True, border=False):
            entered = st.text_input("访问密码", type="password")
            submitted = st.form_submit_button("进入余额管理", type="primary")
        if submitted:
            if budget_auth.is_budget_password_valid(entered, password):
                st.session_state[AUTH] = fingerprint
                st.rerun()
            st.error("密码不正确，请重新输入。")
    st.stop()


def submit_key():
    st.session_state["m13_pending"] = st.session_state.pop("m13_input", "").strip()


def queue_refresh():
    st.session_state["m13_pending"] = st.session_state["m13_token"]


def refresh(token):
    bar = st.progress(0, text="读取 OpenAI 项目列表和本月费用…")

    def update(done, total):
        bar.progress(done / total, text=f"读取项目上限和 Key 到期时间 · {done} / {total}")

    try:
        report = openai_budget.fetch_report(token, progress=update)
    except openai_budget.QueryError as error:
        if error.status in (401, 403) or "m13_report" not in st.session_state:
            st.session_state.pop("m13_report", None)
            st.session_state.pop("m13_token", None)
            st.error(f"查询失败 · {error}")
        else:
            st.warning(f"刷新失败，仍显示上次查询的结果。{error}")
    else:
        st.session_state["m13_token"] = token
        st.session_state["m13_report"] = report
    finally:
        bar.empty()


def render_report(report):
    now = report.as_of
    projects = report.projects
    keys = [key for project in projects for key in project.keys]
    soon = sum(k.status == "有效" and k.expires_at is not None and now < k.expires_at <= now + WEEK
               for k in keys)
    spent = sum(p.spent for p in projects) if not report.cost_error else None
    with st.container(horizontal=True, vertical_alignment="center"):
        st.caption(f"OpenAI　·　{now:%Y-%m}（UTC）　·　查询于 {now.astimezone(BEIJING):%m-%d %H:%M:%S} 北京时间")
        st.button("刷新全部", key="m13_refresh", type="primary", on_click=queue_refresh)
        st.button("退出并清除", on_click=clear_session)
    if report.cost_error:
        st.warning(f"本月费用未能完整读取，已用和剩余暂不显示。{report.cost_error} 请检查 Usage API 读取权限。")
    if report.unassigned:
        st.caption(f"另有 {money(report.unassigned)} 的费用未匹配到项目，未计入项目合计。")
    if not projects:
        st.info("当前组织没有可列出的项目。")
        return
    counters = st.columns(4)
    counters[0].metric("项目数（含归档）", len(projects))
    counters[1].metric("项目本月已用", money(spent))
    counters[2].metric("已查到的 Key", len(keys))
    counters[3].metric("7 天内到期", soon)
    misses = sum(bool(p.keys_error) for p in projects)
    limits = sum(bool(p.limit_error) for p in projects)
    if misses or limits:
        st.caption(f"未查到月硬上限 {limits} 项，Key 列表读取失败 {misses} 项。展开相应项目查看原因。")
    with st.container(horizontal=True, vertical_alignment="center"):
        query = st.text_input("查找项目或 Key", placeholder="搜索项目、Key 名称或 ID", key="m13_search",
                              label_visibility="collapsed")
        expand = st.toggle("展开全部 Key", key="m13_expand")
    html = render_projects(report, query, expand)
    if html:
        st.html(html)
    else:
        st.info("没有匹配的项目或 Key。")
    st.caption("点击项目查看每把 Key 的到期时间（北京时间）。金额为美元，预计剩余按月硬上限减本月已报费用计算。"
               "费用可能延迟，实际调用还受组织、单把 Key 的限制及账户余额影响。")


st.set_page_config(page_title="LLM 余额管理 · YaoYao", page_icon="💰", layout="wide")
render_home_link()
require_auth()
st.title("LLM 余额管理")
if "m13_pending" in st.session_state:
    refresh(st.session_state.pop("m13_pending"))
if "m13_report" in st.session_state:
    render_report(st.session_state["m13_report"])
else:
    st.caption("OpenAI · 查询全部项目的月硬上限、本月已用、预计剩余和每把 Key 的到期时间。")
    with st.form("m13_connect", clear_on_submit=True):
        st.text_input("OpenAI Admin API Key", type="password", key="m13_input", autocomplete="off",
                      placeholder="粘贴组织管理员密钥")
        st.form_submit_button("查询全部项目", type="primary", on_click=submit_key)
    st.caption("密钥只在本次会话使用。工具箱服务器仅向 api.openai.com 发起只读查询，"
               "不保存到文件或备份。请使用有项目、项目密钥和费用读取权限的 Admin API Key。")
