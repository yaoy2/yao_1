"""M32 · Read the private Ni Haixia collection as an exhibition or a reference shelf."""

import hashlib
import math
import os
import re
from collections import Counter
from html import escape
from pathlib import Path

import streamlit as st

from utils import budget_auth
from utils import nihaixia_knowledge as knowledge
from utils.ui_theme import render_home_link


HALL, BOOKS, TOUR, INDEX, SOURCES = "展厅", "专题书架", "现场讲解", "知识索引", "来源与下载"
ALL_DOMAINS = "全部主题"
DOMAIN_HINTS = {
    "framework": ("体系", "总纲"),
    "ziwei": ("紫微",),
    "timing": ("限运", "流年", "大限"),
    "minggua": ("四柱", "命卦"),
    "yijing": ("人间道", "易经"),
    "earth": ("阳宅", "地脉"),
    "supplements": ("补充",),
    "cases": ("命例", "冲突取舍"),
}
CSS = (Path(__file__).resolve().parents[1] / "assets" / "nihaixia_exhibit.css").read_text(encoding="utf-8")


def clear_private_session():
    for key in list(st.session_state):
        if key.startswith("m32_"):
            del st.session_state[key]


def submit_access(password, fingerprint):
    accepted = budget_auth.is_budget_password_valid(st.session_state.get("m32_password", ""), password)
    clear_private_session()
    if accepted:
        st.session_state["m32_authenticated"] = fingerprint
    else:
        st.session_state["m32_denied"] = True


def require_auth():
    password = budget_auth.get_budget_password(st.secrets, os.environ)
    if not password:
        clear_private_session()
        st.info("知识库访问密码尚未配置，请沿用工具箱的统一访问密码配置。")
        st.stop()
    fingerprint = hashlib.sha256(password.encode("utf-8")).hexdigest()
    if st.session_state.get("m32_authenticated") == fingerprint:
        return
    if "m32_authenticated" in st.session_state or "m32_library" in st.session_state:
        clear_private_session()
    masthead()
    st.caption("使用工具箱统一访问密码进入展厅。")
    with st.container(key="m32_login"), st.form("m32_login"):
        st.text_input("访问密码", type="password", key="m32_password")
        st.form_submit_button("进入知识库", type="primary", on_click=submit_access, args=(password, fingerprint))
    if st.session_state.get("m32_denied"):
        st.error("密码不正确，请重新输入。")
    st.stop()


def masthead(manifest=None):
    if manifest:
        counts = manifest["counts"]
        legend = (f"{counts['entries']:,} 项藏目　／　{counts['rules']:,} 条研习规则"
                  f"　／　{counts['comparisons']:,} 项条件对照")
    else:
        legend = "紫微斗数　／　四柱命卦　／　易经与人间道"
    st.markdown(f"""
<header class="m32-cover">
<div class="m32-cover-type"><p class="m32-kicker">倪海厦 · 玄学知识库</p>
<h1>天纪研习展</h1><p class="m32-cover-meta">{legend}</p></div>
<div class="m32-book" aria-hidden="true"><i></i><span>天紀</span><b>研習</b></div>
</header>""", unsafe_allow_html=True)


def open_index(domain=ALL_DOMAINS):
    st.session_state.update(m32_view=INDEX, m32_search_domain=domain,
                            m32_query="", m32_kinds=list(knowledge.KINDS))


def guides_in_order(entries):
    guides = [entry for entry in entries if entry.get("order") == 0]
    return sorted(guides, key=lambda e: (e.get("provenance") or [{}])[0].get("file", e["title"]))


def guide_domain(guide):
    subject = re.split(r"[:：]", guide["title"], maxsplit=1)[0]
    for domain, hints in DOMAIN_HINTS.items():
        if any(hint in subject for hint in hints):
            return domain
    return guide["domain"]


def display_sources(entry):
    refs = entry.get("sources") or []
    quotations = [(e.get("quote_exact") or e.get("excerpt")) for e in entry.get("rule", {}).get("evidence", [])]
    if refs:
        st.markdown("**出处与定位**")
        for ref in refs:
            st.caption(ref)
    for quotation in dict.fromkeys(filter(None, quotations)):
        st.markdown("**原文短引**")
        st.text(quotation)


def follow_link(history_key, trail, destination):
    if destination in trail:
        st.session_state[history_key] = trail[:trail.index(destination) + 1]
    else:
        st.session_state[history_key] = [*trail, destination]


def show_entry(original, lookup, *, context, expanded=False):
    base = f"{context}_{original['id']}"
    history_key = f"m32_history_{base}"
    trail = [i for i in st.session_state.get(history_key, [original["id"]]) if i in lookup]
    entry = lookup[trail[-1]] if trail else original
    label = f"{original['title']} · {original['kind']}"
    panel = st.expander(label, expanded=expanded, key=f"m32_record_{base}", on_change="rerun")
    if panel.open:
        with panel:
            if len(trail) > 1:
                st.button("返回上篇", key=f"m32_back_{base}", on_click=follow_link,
                          args=(history_key, trail, trail[-2]))
                st.subheader(entry["title"])
            metadata = [knowledge.DOMAINS[entry["domain"]]]
            if entry.get("series"):
                metadata.extend([entry["series"], f"第 {entry['number']} 篇", entry.get("section", "")])
            st.caption("　／　".join(filter(None, metadata)))
            st.markdown(knowledge.reader_markdown(entry["body"]))
            display_sources(entry)
            links = {}
            for ref in entry.get("related", []):
                dest = ref["id"]
                if dest in lookup and dest != entry["id"] and dest not in links:
                    title = lookup[dest]["title"]
                    note = ref.get("label", "")
                    links[dest] = f"{note} · {title}" if note and note != title else title
            if links:
                if len(links) <= 3:
                    st.markdown("**关联篇目**")
                    for dest, name in links.items():
                        st.button(name, key=f"m32_rel_{base}_{dest}", on_click=follow_link,
                                  args=(history_key, trail, dest))
                else:
                    options = {f"{i}　{name}": dest for i, (dest, name) in enumerate(links.items(), 1)}
                    selected = st.selectbox("关联篇目", list(options), key=f"m32_related_{base}_{entry['id']}",
                                            index=None, placeholder="按标题或序号查找")
                    if selected:
                        st.button("阅读关联篇目", key=f"m32_follow_{base}", on_click=follow_link,
                                  args=(history_key, trail, options[selected]))
            st.caption("条目编号　" + entry["id"])
            st.download_button("下载本篇 Markdown", knowledge.export_markdown([entry], entry["title"]),
                               "倪海厦知识专题.md", "text/markdown", key=f"m32_save_{base}")


def move_tour(entry_id=None):
    st.session_state["m32_view"] = TOUR
    if entry_id:
        st.session_state["m32_tour_entry"] = entry_id


def collect_books(entries):
    books, catalogues = {}, {}
    for entry in entries:
        folders = []
        for origin in entry.get("provenance", []):
            folder, _, name = origin.get("file", "").replace("\\", "/").rpartition("/")
            folders.append(folder)
            if name.startswith("00_") and name.endswith("目录.md"):
                catalogues[folder] = entry
        if entry.get("series"):
            title, date = entry["series"], entry.get("series_date", "")
            key = f"{date} · {title}" if date else title
            book = books.setdefault(key, {"title": title, "date": date, "parts": [], "folders": set()})
            book["parts"].append(entry)
            book["folders"].update(folders)
    for book in books.values():
        book["parts"].sort(key=lambda e: (e["number"], e["title"]))
        book["catalogue"] = next((catalogues[f] for f in sorted(book["folders"]) if f in catalogues), None)
    return dict(sorted(books.items(), key=lambda pair: (pair[1]["date"], len(pair[1]["parts"])), reverse=True))


def open_book(book_key):
    st.session_state.update(m32_view=BOOKS, m32_book=book_key)


def render_books(books, lookup):
    selected = st.selectbox("选辑", list(books), key="m32_book")
    book = books[selected]
    parts = book["parts"]
    st.subheader(book["title"])
    st.caption(f"{book['date']}　／　共 {len(parts)} 篇")
    sections = list(dict.fromkeys(e["section"] for e in parts if e.get("section")))
    section = st.selectbox("分节", ["全部分节", *sections], key=f"m32_section_{selected}")
    matches = [e for e in parts if section == "全部分节" or e.get("section") == section]
    choices = {}
    if book["catalogue"]:
        choices["本辑总目录"] = book["catalogue"]
    for e in matches:
        number = e["number"]
        title = re.sub(rf"^0*{number}(?:[\.、．]\s*|\s+)", "", e["title"])
        choices[f"{number:03d}　{title}"] = e
    first_article = int(section != "全部分节" and bool(book["catalogue"]))
    choice = st.selectbox("选篇", list(choices), index=first_article, key=f"m32_part_{selected}_{section}")
    show_entry(choices[choice], lookup, context="book", expanded=True)


def render_hall(manifest, guides, books):
    if guides:
        opening = guides[0]
        first_paragraph = knowledge.reader_markdown(opening["body"]).strip().split("\n\n")[0]
        with st.container(key="m32_opening"):
            st.caption("开卷　／　" + opening["title"])
            st.markdown(first_paragraph)
            st.button("进入现场讲解", key="m32_begin_tour", on_click=move_tour, args=(opening["id"],),
                      icon=":material/play_circle:", type="primary")
    if books:
        st.subheader("专题书架")
        st.caption(f"共 {len(books)} 辑　／　{sum(len(book['parts']) for book in books.values())} 篇编号专题")
        items = list(books.items())
        for start in range(0, len(items), 3):
            for column, (key, book) in zip(st.columns(3), items[start:start + 3]):
                with column:
                    st.button(f"{book['title']} · {len(book['parts'])} 篇", key=f"m32_booklink_{key}",
                              width="stretch", on_click=open_book, args=(key,))
    st.subheader("分门阅藏")
    available = [domain for domain in knowledge.DOMAINS if manifest["domains"].get(domain, 0)]
    for start in range(0, len(available), 4):
        columns = st.columns(4, gap="small")
        for column, domain in zip(columns, available[start:start + 4]):
            with column:
                title = knowledge.DOMAINS[domain]
                count = manifest["domains"][domain]
                st.button(f"{title} · {count:,} 项", key=f"m32_shelf_{domain}", width="stretch",
                          on_click=open_index, args=(domain,))


def render_tour(entries, guides, lookup):
    if not guides:
        st.info("当前版尚无体系导读，可以从知识索引选择专题。")
        st.button("打开知识索引", on_click=open_index)
        return
    guide_map = {entry["id"]: entry for entry in guides}
    ids = list(guide_map)
    if st.session_state.get("m32_tour_entry") not in guide_map:
        st.session_state["m32_tour_entry"] = ids[0]
    active = st.selectbox("选择讲次", ids, format_func=lambda value: guide_map[value]["title"],
                          key="m32_tour_entry")
    guide = guide_map[active]
    position = ids.index(active)
    st.progress((position + 1) / len(ids), text=f"第 {position + 1} 讲　／　共 {len(ids)} 讲")
    with st.container(key="m32_lectern"):
        st.markdown(f'<h2 class="m32-lecture-title">{escape(guide["title"])}</h2>', unsafe_allow_html=True)
        st.markdown(knowledge.reader_markdown(guide["body"]))
    with st.container(horizontal=True):
        st.button("上一讲", disabled=position == 0, on_click=move_tour, args=(ids[max(0, position - 1)],))
        if position + 1 < len(ids):
            st.button("下一讲", type="primary", on_click=move_tour, args=(ids[position + 1],))
        else:
            st.button("回到展厅", type="primary", on_click=lambda: st.session_state.update(m32_view=HALL))

    domain = guide_domain(guide)
    st.subheader("对照阅读")
    related = [e for e in entries if e["domain"] == domain and e["id"] != active]
    for kind in ("规则", "条件对照", "专题"):
        candidate = next((e for e in related if e["kind"] == kind), None)
        if candidate:
            show_entry(candidate, lookup, context="tour")
    st.button("浏览本主题全部藏目", on_click=open_index, args=(domain,))


def render_index(entries, lookup):
    query = st.text_input("检索正文、条件与推导", placeholder="输入关键词，多个词用空格隔开", key="m32_query")
    topic_column, kind_column = st.columns([1, 2])
    with topic_column:
        domain = st.selectbox("主题", [ALL_DOMAINS, *knowledge.DOMAINS],
                              format_func=lambda value: knowledge.DOMAINS.get(value, value),
                              key="m32_search_domain")
    with kind_column:
        if "m32_kinds" not in st.session_state:
            st.session_state["m32_kinds"] = list(knowledge.KINDS)
        kinds = st.multiselect("内容类型", knowledge.KINDS, key="m32_kinds")
    selected_domain = None if domain == ALL_DOMAINS else domain
    results = knowledge.search_entries(entries, query, selected_domain, set(kinds)) if kinds else []
    if not results:
        st.info("没有匹配的藏目。可减少关键词，或调整主题和内容类型。")
        return
    if selected_domain and not query.strip():
        chapters = {}
        names = Counter()
        for entry in results:
            if entry["kind"] in {"总纲", "专题", "疑点与取舍"}:
                title = f"{entry['title']} · {entry['kind']}"
                names[title] += 1
                label = title if names[title] == 1 else f"{title}（同名第 {names[title]} 篇）"
                chapters[label] = entry
        if chapters:
            chosen = st.selectbox("专题目录", list(chapters), index=None, placeholder="按篇名直接打开",
                                  key=f"m32_jump_{selected_domain}")
            if chosen in chapters:
                show_entry(chapters[chosen], lookup, context="jump", expanded=True)
    page_count = math.ceil(len(results) / 12)
    filter_key = hashlib.sha256(repr((query, domain, kinds, page_count)).encode()).hexdigest()[:12]
    with st.container(horizontal=True, vertical_alignment="bottom"):
        page = st.number_input("页码", min_value=1, max_value=page_count, value=1, step=1,
                               key="m32_page_" + filter_key, width=130)
        st.caption(f"共 {len(results):,} 项　／　{page_count:,} 页")
    for entry in results[(page - 1) * 12:page * 12]:
        show_entry(entry, lookup, context="index")


def render_sources(manifest, entries):
    counts = manifest["counts"]
    st.subheader("来源与版本")
    st.markdown("倪氏课堂、教材、学员笔记和各家补充材料按出处区分。研习者的理解、推演与原文短引分别标示。"
                "资料的页码、视频时点及仍有分歧的地方可在各篇展开查看。")
    st.caption(f"本版更新于 {manifest['updated_on']}　／　{counts['source_documents']:,} 份整理文档"
               f"　／　{counts['chapters']:,} 篇专题与说明")
    st.code(manifest["revision"], language=None)
    st.markdown("新增研习由你在原知识库项目发出更新指令后并入。这里的“刷新版本”读取已发布的分卷。")
    if st.checkbox("准备下载完整知识正文", key="m32_prepare_export"):
        st.download_button("下载完整知识库（Markdown）", knowledge.export_markdown(entries),
                           f"倪海厦知识库_{manifest['updated_on'].replace('-', '_')}.md", "text/markdown")


st.set_page_config(page_title="M32 · 天纪研习展", page_icon="☯", layout="wide")
render_home_link()
st.markdown("<style>" + CSS + "</style>", unsafe_allow_html=True)
require_auth()

if "m32_library" not in st.session_state:
    try:
        with st.spinner("正在读取知识库…"):
            st.session_state["m32_library"] = knowledge.load_library(secrets=st.secrets)
    except Exception:
        st.error("知识库暂时未读到。请稍后重试，或检查工具箱的私有数据连接。")
        if st.button("重试"):
            st.rerun()
        st.stop()

library = st.session_state["m32_library"]
manifest, entries = library["manifest"], library["entries"]
guides = guides_in_order(entries)
lookup = {e["id"]: e for e in entries}
books = collect_books(entries)
views = [HALL, *([BOOKS] if books else []), TOUR, INDEX, SOURCES]
if st.session_state.get("m32_view") not in views:
    st.session_state["m32_view"] = HALL
with st.container(key="m32_exhibition"):
    if st.session_state["m32_view"] == HALL:
        masthead(manifest)
    else:
        st.markdown('<div class="m32-mast">倪海厦<span>天纪研习展</span></div>', unsafe_allow_html=True)
    view = st.radio("阅读方式", views, horizontal=True, label_visibility="collapsed",
                    key="m32_view")
    if view == HALL:
        render_hall(manifest, guides, books)
    elif view == BOOKS:
        render_books(books, lookup)
    elif view == TOUR:
        render_tour(entries, guides, lookup)
    elif view == INDEX:
        render_index(entries, lookup)
    else:
        render_sources(manifest, entries)
    st.divider()
    with st.container(horizontal=True):
        st.button("刷新版本", key="m32_refresh", on_click=lambda: st.session_state.pop("m32_library", None))
        st.button("退出访问", key="m32_exit", on_click=clear_private_session)
