import ast
import re
from functools import lru_cache
from html import escape
from pathlib import Path
from urllib.parse import quote, urlencode

import streamlit as st
from streamlit.runtime.scriptrunner import get_script_run_ctx


UI_THEME_VERSION = 5
ARCHIVE_PAGE = "pages/archived_modules.py"
_PINNED_SIDEBAR_CODES = {"M15", "M14", "M08", "M06"}


def _load_homepage_tools():
    hello_path = Path(__file__).resolve().parents[1] / "hello.py"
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
    try:
        module = ast.parse(hello_path.read_text(encoding="utf-8"))
    except Exception:
        return []
    for node in module.body:
        if not isinstance(node, ast.Assign):
            continue
        if not any(isinstance(target, ast.Name) and target.id == "TOOLS" for target in node.targets):
            continue
        try:
            return ast.literal_eval(node.value)
        except Exception:
            return []
    return []


def _nav_sort_key(tool):
    code = str(tool.get("code", "M0")).removeprefix("M")
    try:
        module_number = int(code)
    except ValueError:
        module_number = 0
    return (tool.get("code") in _PINNED_SIDEBAR_CODES, not bool(tool.get("blocked")), module_number)


def _get_sidebar_tools(tools):
    return sorted(tools, key=_nav_sort_key, reverse=True)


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
    href = _streamlit_page_href(tool.get("page", ""))
    params = tool_query_params(tool)
    # Keep archive links relative so embedded and base-path deployments retain their prefix.
    return f"{href.lstrip('/')}?{urlencode(params)}" if params else href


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


def render_sidebar_nav() -> None:
    _inject_theme()
    tools = _load_homepage_tools()
    if not tools:
        return
    ordered_tools = _get_sidebar_tools(tools)

    def marks(tool):
        lock = " 🔒" if tool.get("locked") else ""
        blocked_on_right = tool.get("blocked_mark_position") == "right"
        blocked_mark = "❌ " if tool.get("blocked") and not blocked_on_right else ""
        blocked_suffix = " ❌" if tool.get("blocked") and blocked_on_right else ""
        return blocked_mark, lock + blocked_suffix

    def item_html(tool):
        title = escape(str(tool.get("title", "")))
        code = escape(str(tool.get("code", "")))
        tag = escape(str(tool.get("tag", "")))
        href = escape(tool_page_href(tool), quote=True)
        prefix, suffix = marks(tool)
        return (
            f'<a class="custom-nav-item" href="{href}" target="_self" title="{code} · {title}">'
            f'<span class="custom-nav-code">{code}</span>'
            f'<span class="custom-nav-main"><strong><span class="custom-nav-marks">{prefix}</span>'
            f'<span class="custom-nav-label">{title}</span>'
            f'<span class="custom-nav-marks">{suffix}</span></strong><em>{tag}</em></span>'
            "</a>"
        )

    brand = '<div class="custom-nav-title"><span class="custom-nav-brand-mark">Y</span>YaoYao 工具箱</div>'
    overview = '''
        <a class="custom-nav-item" href="project_overview" target="_self" title="项目总览">
          <span class="custom-nav-code">索引</span>
          <span class="custom-nav-main"><strong>项目总览</strong><em>用途 · 状态 · 简要更新</em></span>
        </a>
    '''
    sections = '<div class="custom-nav-section">全部模块</div>'
    registered = registered_page_paths()
    if not registered:
        nav_html = "".join(item_html(tool) for tool in ordered_tools)
        st.sidebar.markdown(brand + overview + sections + nav_html, unsafe_allow_html=True)
        return

    context = get_script_run_ctx(suppress_warning=True)
    current_page = context.pages_manager.get_pages().get(context.page_script_hash, {})
    archive_page = registered.get(ARCHIVE_PAGE)
    # Streamlit leaves the address bar unchanged on same-page links with new parameters.
    on_archive_page = archive_page and current_page.get("url_pathname") == archive_page[1]
    with st.sidebar.container(key="sidebar-page-links"):
        st.markdown(brand, unsafe_allow_html=True)
        if "pages/project_overview.py" in registered:
            st.page_link(native_page(*registered["pages/project_overview.py"]),
                         label="`索引` **项目总览** *用途 · 状态 · 简要更新*")
        else:
            st.markdown(overview, unsafe_allow_html=True)
        st.markdown(sections, unsafe_allow_html=True)
        for tool in ordered_tools:
            if tool["page"] in registered and not (on_archive_page and tool["page"] == ARCHIVE_PAGE):
                prefix, suffix = marks(tool)
                st.page_link(native_page(*registered[tool["page"]]),
                             label=f"`{tool['code']}` **{prefix}{tool['title']}{suffix}** *{tool['tag']}*",
                             query_params=tool_query_params(tool))
            else:
                st.markdown(item_html(tool), unsafe_allow_html=True)


@lru_cache(maxsize=1)
def load_theme_css() -> str:
    """Read immutable bundled styles once per process, never cache UI rendering."""
    directory = Path(__file__).parent
    return "\n".join(
        (directory / name).read_text(encoding="utf-8")
        for name in ("theme_tokens.css", "ui_theme.css")
    )


def _inject_theme() -> None:
    # Streamlit rebuilds the style element on each rerun and page change.
    st.markdown(f"<style>\n{load_theme_css()}\n</style>", unsafe_allow_html=True)


def apply_global_theme(*, include_sidebar: bool = True) -> None:
    """Apply the shared shell; independent apps can keep their own navigation."""
    if include_sidebar:
        render_sidebar_nav()
    else:
        _inject_theme()


def render_home_link(*, include_sidebar: bool = True) -> None:
    """Initialize a toolbox page before authentication, then render its home control."""
    apply_global_theme(include_sidebar=include_sidebar)
    with st.container(key="home-link-fixed"):
        if st.button("回到主页", icon="🏠", width="content"):
            st.switch_page("hello.py")


def apply_home_theme() -> None:
    from utils.home_theme import apply_home_theme as _apply_home_theme

    _apply_home_theme()
