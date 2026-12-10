import html
import json
import os
from pathlib import Path
from collections import defaultdict

import pandas as pd
import streamlit as st
from utils import github_backup_sync
from utils.ui_theme import render_home_link


st.set_page_config(page_title="课表查询-2026-2027-1", page_icon="📚", layout="wide")
render_home_link()

# ── 路径配置（相对于项目根目录）───────────────────────────
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
DATA_DIR.mkdir(exist_ok=True)

SCHEDULE_TERM = "2026-2027-1"
SCHEDULE_CACHE_PATH = DATA_DIR / "schedule_cache.json"
CATEGORY_CACHE_PATH = DATA_DIR / "teacher_category_cache.json"
SCHEDULE_METADATA_PATH = DATA_DIR / "schedule_metadata.json"
# 院务会名单属于人员数据，存于私有数据仓库，由学院数据源同步，不写在公开代码里。
COUNCIL_MEMBERS_PATH = DATA_DIR / "council_members.json"

WEEKDAYS = ["星期一", "星期二", "星期三", "星期四", "星期五"]
PERIODS = list(range(1, 15))
CATEGORY_ORDER = ["医学信息工程系", "健康服务与管理系", "医学影像技术系", "院内其余老师"]


# ── 缓存读取 ──────────────────────────────────────────────
def _load_cache(path: Path):
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def fetch_schedule_data(refresh=False):
    """课表数据存于私有数据仓库：本地缺失时下载，点“刷新数据”时重新下载。"""
    attempted = st.session_state.setdefault("schedule_download_attempts", set())
    for path in (SCHEDULE_CACHE_PATH, CATEGORY_CACHE_PATH, SCHEDULE_METADATA_PATH, COUNCIL_MEMBERS_PATH):
        if not refresh and (path.exists() or path.name in attempted):
            continue
        attempted.add(path.name)
        try:
            github_backup_sync.ensure_local_file(
                path, f"data/{path.name}", secrets=st.secrets, environ=os.environ, refresh=refresh)
        except Exception as exc:
            st.warning(f"读取 {path.name} 失败，当前显示本环境已有课表：{exc}")
    if refresh:
        st.session_state["schedule_refresh_generation"] = st.session_state.get("schedule_refresh_generation", 0) + 1


# ── 本学期课表数据 ────────────────────────────────────────
def load_schedule_records() -> list[dict]:
    """仅读取已导入的本学期数据，避免旧 Excel 重新覆盖课表。"""
    cached = _load_cache(SCHEDULE_CACHE_PATH)
    if not isinstance(cached, list):
        return []
    return [rec for rec in cached if rec.get("term") == SCHEDULE_TERM]


def load_council_members() -> set[str]:
    cached = _load_cache(COUNCIL_MEMBERS_PATH)
    members = cached.get("members") if isinstance(cached, dict) else None
    return {str(name) for name in members} if isinstance(members, list) else set()


def record_matches_filter(rec: dict, selected_filter: str, council_members: set[str] | None = None) -> bool:
    if selected_filter == "全部教师":
        return True
    if selected_filter == "院务会":
        council = load_council_members() if council_members is None else council_members
        return any(t in council for t in rec["teachers"])
    return selected_filter in rec["teachers"]


def build_teacher_category_map(records: list[dict]) -> dict[str, str]:
    """沿用 M06 教师分组，未收录教师放入院内其余老师。"""
    cached = _load_cache(CATEGORY_CACHE_PATH) or {}
    return {teacher: cached.get(teacher, "院内其余老师") for rec in records for teacher in rec["teachers"]}


def build_period_grid(records: list[dict], selected_filter: str,
                      council_members: set[str] | None = None) -> dict[str, dict[int, list[dict]]]:
    grid: dict[str, dict[int, list[dict]]] = {d: {p: [] for p in PERIODS} for d in WEEKDAYS}
    if selected_filter == "院务会" and council_members is None:
        council_members = load_council_members()
    for rec in records:
        if rec["weekday"] not in WEEKDAYS:
            continue
        if not record_matches_filter(rec, selected_filter, council_members):
            continue
        for p in range(rec["start_period"], rec["end_period"] + 1):
            if p in PERIODS:
                grid[rec["weekday"]][p].append(rec)
    return grid


def _card_html(rec: dict) -> str:
    teacher_full = html.escape(rec["teacher_label"])
    teacher_short = html.escape(rec["teacher_label"][:3])
    course = html.escape(rec["course"])
    cls = html.escape(rec["class_group"]) if rec["class_group"] else "未标注班级"
    room = html.escape(rec["classroom"]) if rec["classroom"] else "未标注教室"
    source = html.escape(rec["sheet"])
    period_text = f"第{rec['start_period']}-{rec['end_period']}节"
    weeks = html.escape(rec.get("week_text") or "原文未完整列出")
    teaching_type = html.escape(rec.get("teaching_type") or "未标注")
    source_note = "<div>原表信息已省略，未列出内容请核对教务课表。</div>" if rec.get("source_truncated") else ""
    source_note += "".join(f"<div>{html.escape(note)}</div>" for note in rec.get("import_notes", []))
    return (
        "<div class='teacher-card'>"
        "<details>"
        "<summary class='teacher-summary'>"
        f"<div class='teacher-name'>{teacher_short}</div>"
        "</summary>"
        "<div class='teacher-detail'>"
        f"<div><span class='k'>教师</span> {teacher_full}</div>"
        f"<div><span class='k'>课程</span> {course}</div>"
        f"<div><span class='k'>节次</span> {period_text}</div>"
        f"<div><span class='k'>周次</span> {weeks}</div>"
        f"<div><span class='k'>类型</span> {teaching_type}</div>"
        f"<div><span class='k'>教室</span> {room}</div>"
        f"<div><span class='k'>班级</span> {cls}</div>"
        f"<div><span class='k'>来源</span> {source}</div>"
        f"{source_note}"
        "</div>"
        "</details>"
        "</div>"
    )


def render_grid(table_html: str) -> None:
    table_style = """
    <style>
        .tb-wrap {overflow-x:auto;}
        table.tb {border-collapse:collapse; width:100%; min-width:1200px; background:var(--colors-canvas);}
        .tb th, .tb td {border:1px solid var(--colors-hairline); vertical-align:top; padding:8px;}
        .tb th {background:var(--colors-canvas-parchment); font-weight: 600; color:var(--colors-ink);}
        .period-col {width:96px; min-width:96px; text-align:center; background:var(--colors-surface-pearl); font-weight: 600;}
        .period-time {margin-top:4px; font-size:11px; font-weight:400; line-height:1.35; color:var(--colors-ink-muted-80); white-space:nowrap; font-variant-numeric:tabular-nums;}
        .dept-grid {display:grid; grid-template-columns:repeat(4, minmax(0, 1fr)); gap:6px;}
        .dept-col {min-width:0;}
        .teacher-card {display:block; width:100%; margin:4px 0; border:1px solid var(--colors-primary-soft); background:var(--colors-surface-pearl); border-radius:8px; font-size:12px;}
        .teacher-card details {display:block;}
        .teacher-summary {list-style:none; cursor:pointer; padding:6px 7px;}
        .teacher-summary::-webkit-details-marker {display:none;}
        .teacher-name {font-size:12px; font-weight: 600; color:var(--colors-primary); line-height:1.2; text-align:center; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;}
        .teacher-detail {font-size:11px; color:var(--colors-ink-muted-80); border-top:1px solid var(--colors-hairline); padding:6px 7px; line-height:1.4; word-break:break-all;}
        .teacher-detail .k {display:inline-block; min-width:28px; color:var(--colors-ink-muted-48);}
        @media (max-width: 1280px) {.dept-grid {grid-template-columns:repeat(4, minmax(0, 1fr));}}
        </style>
    """
    st.markdown(table_style, unsafe_allow_html=True)
    st.markdown(table_html, unsafe_allow_html=True)


def build_grid_html(grid, teacher_category_map, period_times) -> str:
    rows = []
    for p in PERIODS:
        time_text = html.escape(period_times.get(str(p), "时间未标注"))
        row = [f"<td class='period-col'><div>第{p}节</div><div class='period-time'>{time_text}</div></td>"]
        for d in WEEKDAYS:
            items = grid[d][p]
            if not items:
                row.append("<td style='color:var(--colors-ink-muted-48);'>-</td>")
            else:
                cell_unique: dict[tuple, dict] = {}
                for rec in items:
                    ckey = (
                        tuple(sorted(rec["teachers"])), rec["course"], rec.get("course_code"),
                        rec["start_period"], rec["end_period"], rec.get("week_text"),
                        rec.get("teaching_type"), rec["classroom"], rec["class_group"],
                        rec.get("student_count"), rec.get("source_truncated"),
                    )
                    if ckey not in cell_unique:
                        cell_unique[ckey] = rec.copy()
                    else:
                        existing = cell_unique[ckey]
                        for field in ["classroom", "class_group", "sheet"]:
                            v1 = set(str(existing.get(field, "")).split("、"))
                            v2 = set(str(rec.get(field, "")).split("、"))
                            existing[field] = "、".join(sorted({x.strip() for x in (v1 | v2) if x.strip()}))

                grouped = defaultdict(list)
                for rec in cell_unique.values():
                    cat = "院内其余老师"
                    for t in rec["teachers"]:
                        if t in teacher_category_map:
                            cat = teacher_category_map[t]
                            break
                    if cat not in CATEGORY_ORDER:
                        cat = "院内其余老师"
                    grouped[cat].append(rec)

                col_html = []
                for cat in CATEGORY_ORDER:
                    cards = "".join(_card_html(rec) for rec in grouped.get(cat, []))
                    col_html.append(f"<div class='dept-col'>{cards}</div>")
                row.append("<td><div class='dept-grid'>" + "".join(col_html) + "</div></td>")
        rows.append("<tr>" + "".join(row) + "</tr>")

    header = "".join(f"<th>{d}</th>" for d in WEEKDAYS)
    return (
        "<div class='tb-wrap'><table class='tb'>"
        "<thead><tr><th class='period-col'>节次</th>" + header + "</tr></thead>"
        "<tbody>"
        + "".join(rows)
        + "</tbody></table></div>"
    )


def file_version(path):
    try:
        stat = path.stat()
    except FileNotFoundError:
        return str(path), None, None
    return str(path), stat.st_mtime_ns, stat.st_size


@st.cache_data(scope="session", max_entries=2, show_spinner=False)
def load_schedule_inputs(file_versions, refresh_generation):
    records = load_schedule_records()
    teachers = sorted({t for rec in records for t in rec["teachers"] if t.strip()})
    metadata = _load_cache(SCHEDULE_METADATA_PATH) or {}
    return records, teachers, build_teacher_category_map(records), load_council_members(), metadata


@st.cache_data(scope="session", max_entries=12, show_spinner=False)
def build_schedule_view(file_versions, refresh_generation, selected_filter, _inputs):
    records, _, teacher_categories, council_members, metadata = _inputs
    matched = [rec for rec in records if record_matches_filter(rec, selected_filter, council_members)]
    grid = build_period_grid(matched, "全部教师")
    return matched, build_grid_html(grid, teacher_categories, metadata.get("period_times", {}))


# ── 主页面 ────────────────────────────────────────────────
st.title("📚 课表查询-2026-2027-1")
st.caption("健康医疗科技学院 · 2026—2027 学年第一学期，支持全院总课表与按教师查询。")
st.button("刷新数据", on_click=fetch_schedule_data, kwargs={"refresh": True})

fetch_schedule_data()
versions = tuple(file_version(path) for path in
                 (SCHEDULE_CACHE_PATH, CATEGORY_CACHE_PATH, SCHEDULE_METADATA_PATH, COUNCIL_MEMBERS_PATH))
generation = st.session_state.get("schedule_refresh_generation", 0)
inputs = load_schedule_inputs(versions, generation)
records, teacher_set, _, _, metadata = inputs

if not records:
    st.error("未找到 2026—2027 学年第一学期课表数据，请重新导入本学期教师课表。")
    st.stop()

selected_filter = st.selectbox("按教师查询", ["全部教师", "院务会"] + teacher_set, index=0)
matched, table_html = build_schedule_view(versions, generation, selected_filter, inputs)

col1, col2, col3 = st.columns(3)
with col1:
    st.metric("识别课程记录", len(records))
with col2:
    st.metric("教师人数", len(teacher_set))
with col3:
    st.metric("当前筛选记录", len(matched))

st.markdown("### 总课表（周一至周五，第1节至第14节）")
if metadata.get("source_overlap_count"):
    st.caption(f"最新分表有 {metadata['source_overlap_count']} 处同一教师时段重叠，已按原文保留，并在课程详情中标注。")
if metadata.get("truncated_source_cells"):
    st.caption(
        f"原表有 {metadata['truncated_source_cells']} 个单元格的信息已被省略，相关课程已保留提示；"
        "点击教师姓名查看周次、班级和教室。"
    )
render_grid(table_html)

if selected_filter != "全部教师":
    title = f"{selected_filter} 的课程明细"
    if selected_filter == "院务会":
        title = "院务会成员课程明细"
    st.markdown(f"### {title}")
    details = []
    for rec in sorted(matched, key=lambda item: (WEEKDAYS.index(item["weekday"]), item["start_period"], item["course"])):
        details.append(
            {
                "星期": rec["weekday"],
                "节次": f"{rec['start_period']}-{rec['end_period']}",
                "课程": rec["course"],
                "周次": rec.get("week_text") or "原文未完整列出",
                "类型": rec.get("teaching_type") or "未标注",
                "教师": rec["teacher_label"],
                "教室": rec["classroom"],
                "班级": rec["class_group"],
                "来源": rec["sheet"],
                "备注": "；".join((["原表信息已省略"] if rec.get("source_truncated") else []) + rec.get("import_notes", [])),
            }
        )
    if details:
        st.dataframe(pd.DataFrame(details), use_container_width=True, hide_index=True)
    else:
        st.info("本学期课表中没有该筛选条件下的课程。")
