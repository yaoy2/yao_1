import ast
import re
from contextlib import nullcontext
from functools import lru_cache
from html import escape
from pathlib import Path
from urllib.parse import quote, urlencode

import streamlit as st
from streamlit.runtime.scriptrunner import get_script_run_ctx

from utils.styles import load_theme_css
from utils.tool_catalog import PINNED_CODES, matching_tools, tool_order
from utils.version import version_badge_text


UI_THEME_VERSION = 8
ARCHIVE_PAGE = "pages/archived_modules.py"
_OVERVIEW = {"section": "导航", "code": "索引", "title": "项目总览", "page": "pages/project_overview.py"}
_BRAND = '<div class="custom-nav-title"><span class="custom-nav-brand-mark">Y</span>YaoYao 工具箱</div>'


def _load_homepage_tools():
    hello_path = Path(__file__).parent.parent / "hello.py"
    try:
        version = hello_path.stat()
        tools = _parse_homepage_tools(hello_path, version.st_mtime_ns, version.st_size)
    except (OSError, SyntaxError, ValueError):
        return []
    # Callers may sort or annotate their own copy without changing the cache.
    return [dict(tool) for tool in tools]


@lru_cache(maxsize=1)
def _parse_homepage_tools(hello_path, modified_ns, size):
    """Refresh the navigation only when its source file changes."""
    module = ast.parse(hello_path.read_text(encoding="utf-8"))
    for node in module.body:
        if not isinstance(node, ast.Assign):
            continue
        if not any(isinstance(target, ast.Name) and target.id == "TOOLS" for target in node.targets):
            continue
        tools = ast.literal_eval(node.value)
        if isinstance(tools, list) and all(isinstance(tool, dict) for tool in tools):
            return tools
        return []
    return []


def _get_sidebar_tools(tools):
    return sorted(tools, key=lambda tool: (tool.get("code") not in PINNED_CODES, tool_order(tool)))


@lru_cache(maxsize=128)
def _streamlit_page_href(page_path):
    page_name = Path(str(page_path)).name
    match = re.match(r"([0-9]*)[_ -]*(.*)\.py$", page_name)
    if not match:
        return "#"
    url_path = re.sub(r"[_ ]+", "_", match.group(2)).strip() or match.group(1)
    return f"/{quote(url_path)}"


def tool_query_params(tool):
    return {"m": tool["code"]} if tool.get("page") == ARCHIVE_PAGE else None


def tool_page_href(tool):
    # Relative targets keep the deployment prefix, including Cloud's /~/+/ frame.
    href = _streamlit_page_href(tool.get("page", "")).lstrip("/")
    params = tool_query_params(tool)
    return f"{href}?{urlencode(params)}" if params else href


def registered_page_paths():
    """Legacy multipage apps register sibling scripts; standalone pages do not."""
    context = get_script_run_ctx(suppress_warning=True)
    if context is None:
        return {}
    pages = context.pages_manager.get_pages()
    if len(pages) < 2:
        return {}
    main_dir = Path(context.main_script_path).parent
    paths = {}
    for page in pages.values():
        if page.get("script_path"):
            path = Path(page["script_path"])
            if path.is_relative_to(main_dir) and page.get("url_pathname"):
                paths[path.relative_to(main_dir).as_posix()] = (str(path), page["url_pathname"])
    return paths


@lru_cache(maxsize=100)
def native_page(script_path, url_path):
    # The page registry already supplies the route. Reuse the immutable link
    # target instead of resolving its Windows path again for every link.
    return st.Page(script_path, url_path=url_path)


def _current_page_meta(tools, *, read_archive_query=True):
    meta = {"section": "", "code": "", "title": "", "url_pathname": "", "page": "",
            "is_archive": False, "is_overview": False}
    context = get_script_run_ctx(suppress_warning=True)
    if context is None:
        return meta
    current = context.pages_manager.get_pages().get(context.page_script_hash, {})
    if not current.get("script_path"):
        return meta
    page = "pages/" + Path(current["script_path"]).name
    meta.update(page=page, url_pathname=current.get("url_pathname", ""))
    if page == _OVERVIEW["page"]:
        meta.update(_OVERVIEW, is_overview=True)
    elif page == ARCHIVE_PAGE:
        code = st.query_params.get("m") if read_archive_query else None
        tool = next((item for item in tools if item.get("page") == page and item.get("code") == code), None)
        meta.update(is_archive=True, section="已归档", code=tool["code"] if tool else "",
                    title=tool["title"] if tool else "已归档模块")
    else:
        tool = next((item for item in tools if item.get("page") == page), None)
        if tool:
            meta.update(section=tool.get("section", ""), code=tool["code"], title=tool["title"])
    return meta


def _sidebar_groups(tools):
    groups = {"置顶常用": [], "行政": [], "教学": [], "个人": [], "已归档": []}
    for tool in tools:
        if tool.get("blocked"):
            groups["已归档"].append(tool)
        elif tool.get("code") in PINNED_CODES:
            groups["置顶常用"].append(tool)
        elif tool.get("section") in ("行政", "教学"):
            groups[tool["section"]].append(tool)
        else:
            groups["个人"].append(tool)
    return groups


def _section_html(label):
    return f'<div class="custom-nav-section">{label}</div>'


def _footer_html():
    return f'<div class="custom-nav-footer">{version_badge_text()}</div>'


def _sidebar_title(tool):
    title = str(tool.get("title", ""))
    return f"{title}（已暂停）" if tool.get("paused") and not tool.get("blocked") else title


def _item_html(tool, *, active=False):
    title = escape(_sidebar_title(tool))
    code = escape(str(tool.get("code", "")))
    href = "project_overview" if tool is _OVERVIEW else escape(tool_page_href(tool), quote=True)
    classes = "custom-nav-item" + (" is-current" if active else "")
    status = ""
    if tool.get("blocked"):
        classes += " is-blocked"
        status = '<span class="custom-nav-marks" title="已停用" aria-label="已停用">×</span>'
    elif tool.get("locked"):
        classes += " is-locked"
        status = '<span class="custom-nav-marks" title="需密码" aria-label="需密码"></span>'
    return (
        f'<a class="{classes}" href="{href}" target="_self" title="{code} · {title}">'
        f'<span class="custom-nav-code">{code}</span>'
        f'<span class="custom-nav-label">{title}</span>{status}</a>'
    )


def _is_current(tool, current, registered):
    route = registered.get(tool.get("page"))
    same_page = current["url_pathname"] == route[1] if route else tool.get("page") == current["page"]
    return same_page and (tool.get("page") != ARCHIVE_PAGE or tool.get("code") == current["code"])


def _render_nav_item(tool, registered, current):
    active = _is_current(tool, current, registered)
    route = registered.get(tool.get("page"))
    # Native same-page archive links leave the address bar unchanged for new parameters.
    use_native = route and not (current["is_archive"] and tool.get("page") == ARCHIVE_PAGE)
    with st.container(key="sidebar-nav-current", gap=None) if active else nullcontext():
        if not use_native:
            st.markdown(_item_html(tool, active=active), unsafe_allow_html=True)
            return
        code, title = tool["code"], _sidebar_title(tool)
        mark = " *×*" if tool.get("blocked") else ""
        lock_key = f"sidebar-nav-lock-{code}" if tool.get("locked") and not tool.get("blocked") else None
        with st.container(key=lock_key, gap=None) if lock_key else nullcontext():
            tag = tool.get("tag", "用途 · 状态 · 简要更新")
            st.page_link(native_page(*route), label=f"`{code}` **{title}**{mark}",
                         help=f"{code} · {title} — {tag}", width="stretch",
                         query_params=tool_query_params(tool))


def _render_registered_sidebar(tools, registered, current):
    with st.container(key="sidebar-page-links", gap=None):
        st.markdown(_BRAND, unsafe_allow_html=True)
        _render_nav_item(_OVERVIEW, registered, current)
        query = ""
        if not current["is_overview"]:
            query = st.text_input("筛选模块", placeholder="搜编号、名称或用途", label_visibility="collapsed",
                                  icon=":material/search:", key="sidebar_nav_filter").strip()
        if query:
            matches = matching_tools(tools, query)
            for tool in matches:
                _render_nav_item(tool, registered, current)
            if not matches:
                st.caption("没有匹配的模块")
        else:
            groups = _sidebar_groups(tools)
            archived = groups.pop("已归档")
            for label, group in groups.items():
                if group:
                    st.markdown(_section_html(label), unsafe_allow_html=True)
                    for tool in group:
                        _render_nav_item(tool, registered, current)
            if archived:
                archive = st.expander(
                    f"已归档 ({len(archived)})", expanded=current["is_archive"],
                    key="sidebar_archive", on_change="rerun",
                )
                if archive.open:
                    with archive:
                        for tool in archived:
                            _render_nav_item(tool, registered, current)
        st.markdown(_footer_html(), unsafe_allow_html=True)


_fragment = getattr(st, "fragment", None)
if _fragment:
    _render_registered_sidebar = _fragment(_render_registered_sidebar)


def render_sidebar_nav(*, tools=None, current=None) -> None:
    _inject_theme()
    tools = _get_sidebar_tools(_load_homepage_tools() if tools is None else tools)
    if not tools:
        return
    registered = registered_page_paths()
    if current is None:
        current = _current_page_meta(tools, read_archive_query=bool(registered))
    if registered:
        with st.sidebar:
            _render_registered_sidebar(tools, registered, current)
        return

    groups = _sidebar_groups(tools)
    archived = groups.pop("已归档")
    parts = [_BRAND, _item_html(_OVERVIEW, active=current["is_overview"])]
    for label, group in groups.items():
        if group:
            parts.append(_section_html(label))
            parts.extend(_item_html(tool, active=_is_current(tool, current, {})) for tool in group)
    if archived:
        parts.append(f'<details class="custom-nav-archive"><summary>已归档 ({len(archived)})</summary>')
        parts.extend(_item_html(tool) for tool in archived)
        parts.append("</details>")
    parts.append(_footer_html())
    st.sidebar.markdown("".join(parts), unsafe_allow_html=True)


def _inject_theme() -> None:
    # Streamlit rebuilds the style element on each rerun and page change.
    st.markdown(f"<style>\n{load_theme_css()}\n</style>", unsafe_allow_html=True)


def apply_global_theme(*, include_sidebar: bool = True) -> None:
    """Apply the shared shell; independent apps can keep their own navigation."""
    if include_sidebar:
        render_sidebar_nav()
    else:
        _inject_theme()


def render_home_link(*, include_sidebar: bool = True, tools=None) -> None:
    """Initialize a toolbox page before authentication, then render its home control."""
    if tools is None:
        tools = _load_homepage_tools()
    current = _current_page_meta(tools)
    if include_sidebar:
        render_sidebar_nav(tools=tools, current=current)
    else:
        _inject_theme()
    crumbs = ["YaoYao"]
    divider = '<span class="breadcrumb-divider" aria-hidden="true">/</span>'
    if current["section"]:
        crumbs.append(escape(current["section"]))
    if current["title"]:
        code = f'<span class="breadcrumb-code">{escape(current["code"])}</span> ' if current["code"] else ""
        crumbs.append(f'{code}<span class="breadcrumb-title">{escape(current["title"])}</span>')
    with st.container(key="home-link-fixed", horizontal=True, vertical_alignment="center"):
        st.markdown(f'<div class="page-breadcrumb" aria-label="当前位置">{divider.join(crumbs)}</div>',
                    unsafe_allow_html=True)
        if st.button("回到主页", width="content"):
            st.switch_page("hello.py")


def apply_home_theme() -> None:
    from utils.home_theme import apply_home_theme as _apply_home_theme

    _apply_home_theme()
