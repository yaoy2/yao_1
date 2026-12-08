import json
import hashlib
import os
import re
import sqlite3
from io import BytesIO
from datetime import datetime
from html import escape


ROOT_DIR = os.path.dirname(os.path.dirname(__file__))
DB_PATH = os.path.join(ROOT_DIR, "data", "web_memos.db")
PALETTES_PATH = os.path.join(ROOT_DIR, "data", "color_palettes.md")
BACKUP_MD_PATH = os.path.join(ROOT_DIR, "data", "web_memos_backup.md")

DEFAULT_PALETTE = {
    "id": 0,
    "name": "默认色卡",
    "colors": ["#1B3A5C", "#4A90D9", "#E8F0FE"],
}

MEMO_EXCLUDED_PALETTE_NAMES = {"樱桃苏打", "橘子派对"}

DEFAULT_TAGS = [
    "摘录",
    "观点",
    "待办",
    "写作素材",
    "工作记录",
    "工具想法",
    "金句",
    "行政日常",
    "学生工作",
    "竞赛",
]


def get_connection():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def has_local_memos():
    if not os.path.exists(DB_PATH):
        return False
    conn = None
    try:
        conn = get_connection()
        table = conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'web_memos'"
        ).fetchone()
        if not table:
            return False
        row = conn.execute("SELECT COUNT(*) AS total FROM web_memos").fetchone()
        return int(row["total"] or 0) > 0
    except sqlite3.Error:
        return False
    finally:
        if conn is not None:
            conn.close()


def init_db():
    conn = get_connection()
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS web_memos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            memo_date TEXT NOT NULL,
            content TEXT NOT NULL,
            category TEXT NOT NULL DEFAULT '待整理',
            tags_json TEXT NOT NULL DEFAULT '[]',
            palette_id INTEGER NOT NULL DEFAULT 0,
            palette_name TEXT NOT NULL DEFAULT '',
            palette_colors_json TEXT NOT NULL DEFAULT '[]',
            display_order INTEGER NOT NULL DEFAULT 0,
            is_archived INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    cols = [row[1] for row in conn.execute("PRAGMA table_info(web_memos)").fetchall()]
    if "display_order" not in cols:
        conn.execute("ALTER TABLE web_memos ADD COLUMN display_order INTEGER NOT NULL DEFAULT 0")
    if "is_archived" not in cols:
        conn.execute("ALTER TABLE web_memos ADD COLUMN is_archived INTEGER NOT NULL DEFAULT 0")
    if conn.execute("SELECT 1 FROM web_memos WHERE display_order = 0 LIMIT 1").fetchone():
        conn.execute("UPDATE web_memos SET display_order = id WHERE display_order = 0")
        conn.commit()
    conn.close()
    if get_memo_count() > 0:
        archive_duplicate_memos()
    else:
        restore_from_markdown_backup()
    records = get_memos(include_archived=True)
    try:
        with open(BACKUP_MD_PATH, encoding="utf-8") as backup_file:
            backup_records = parse_markdown_backup(backup_file.read())
    except FileNotFoundError:
        backup_records = None
    if backup_records != parse_markdown_backup(build_markdown_backup(records)):
        write_markdown_backup(records)


def parse_palettes(text=None):
    if text is None:
        if not os.path.exists(PALETTES_PATH):
            return [DEFAULT_PALETTE]
        with open(PALETTES_PATH, "r", encoding="utf-8") as f:
            text = f.read()

    palettes = []
    blocks = re.split(r"(?=\n##\s*\d+)", "\n" + text)
    for block in blocks:
        title = re.search(r"\n##\s*(\d+)[、.．]?\s*(.+)", block)
        if not title:
            continue
        colors = re.findall(r"#[0-9A-Fa-f]{6}", block)
        if not colors:
            continue
        palettes.append(
            {
                "id": int(title.group(1)),
                "name": title.group(2).strip(),
                "colors": colors[:3],
            }
        )
    return palettes or [DEFAULT_PALETTE]


def pick_palette(index, palettes=None):
    palettes = palettes or parse_palettes()
    if not palettes:
        return DEFAULT_PALETTE
    return palettes[index % len(palettes)]


def pick_palette_for_record(record, palettes=None, index=None):
    palettes = palettes or parse_palettes()
    if not palettes:
        return DEFAULT_PALETTE
    if index is not None:
        return pick_palette(index, palettes)
    key = f"{record.get('memo_date', '')}|{record.get('content', '')}"
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
    return palettes[int(digest, 16) % len(palettes)]


def memo_display_palettes(palettes=None):
    palettes = palettes or parse_palettes()
    filtered = [
        palette
        for palette in palettes
        if palette.get("name") not in MEMO_EXCLUDED_PALETTE_NAMES
    ]
    return filtered or palettes or [DEFAULT_PALETTE]


def split_tags(text):
    if not text:
        return []
    parts = re.split(r"[、,，\s]+", str(text))
    return normalize_tags(parts)


def normalize_tags(tags):
    normalized = []
    for tag in tags or []:
        tag = str(tag).strip()
        if tag and tag not in normalized:
            normalized.append(tag)
    return normalized


def merge_tags(*tag_groups, limit=8):
    merged = []
    for group in tag_groups:
        for tag in group or []:
            tag = str(tag).strip()
            if tag and tag not in merged:
                merged.append(tag)
    return merged[:limit]


def classify_content(content):
    text = content.strip()
    lowered = text.lower()
    tags = []

    if any(word in text for word in ["待办", "TODO", "todo", "记得", "跟进", "安排", "需要处理", "明天"]):
        category = "待办"
    elif any(word in text for word in ["段子", "哈哈", "笑死", "吐槽"]):
        category = "段子"
    elif any(word in text for word in ["金句", "一句", "格言", "警句"]) or text.startswith(("“", "\"")):
        category = "金句"
    elif any(word in lowered for word in ["ai", "llm", "chatgpt", "codex"]) or any(word in text for word in ["工具", "自动化", "模型", "页面", "功能"]):
        category = "工具想法"
    elif any(word in text for word in ["我觉得", "我认为", "本质", "原则", "判断", "思考", "复盘"]):
        category = "观点"
    elif any(word in text for word in ["通知", "新闻稿", "汇报", "讲话稿", "方案", "材料", "标题"]):
        category = "写作素材"
    elif any(word in text for word in ["会议", "流程", "学院", "行政", "课表", "报销", "预算"]):
        category = "工作记录"
    else:
        category = "摘录"

    keyword_tags = [
        ("会议", "会议"),
        ("行政", "行政日常"),
        ("汇报", "写作素材"),
        ("通知", "写作素材"),
        ("新闻稿", "写作素材"),
        ("写作", "写作素材"),
        ("沟通", "沟通"),
        ("AI", "AI"),
        ("ai", "AI"),
        ("工具", "工具想法"),
        ("自动化", "工具想法"),
        ("学生", "学生工作"),
        ("竞赛", "竞赛"),
        ("预算", "预算管理"),
        ("报销", "预算管理"),
        ("课表", "教学协调"),
    ]
    for needle, tag in keyword_tags:
        if needle in content and tag not in tags:
            tags.append(tag)

    if category not in tags:
        tags.insert(0, category)

    return category, tags[:6]


def _record_from_row(row):
    item = dict(row)
    item["tags"] = json.loads(item.pop("tags_json") or "[]")
    item["palette_colors"] = json.loads(item.pop("palette_colors_json") or "[]")
    item["is_archived"] = bool(item.get("is_archived", 0))
    return item


def _next_display_order():
    conn = get_connection()
    row = conn.execute("SELECT COALESCE(MAX(display_order), 0) + 1 AS next_order FROM web_memos").fetchone()
    conn.close()
    return int(row["next_order"] or 1)


def get_memo_count():
    conn = get_connection()
    row = conn.execute("SELECT COUNT(*) AS total FROM web_memos").fetchone()
    conn.close()
    return int(row["total"] or 0)


def add_memo(memo_date, content, classify=True, manual_tags=None):
    content = content.strip()
    if not content:
        raise ValueError("content cannot be empty")

    category, tags = classify_content(content) if classify else ("待整理", ["待整理"])
    tags = merge_tags(tags, manual_tags)
    palette = pick_palette(get_memo_count())
    colors = palette.get("colors") or DEFAULT_PALETTE["colors"]
    display_order = _next_display_order()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    conn = get_connection()
    conn.execute(
        """
        INSERT INTO web_memos
            (memo_date, content, category, tags_json, palette_id, palette_name, palette_colors_json, display_order, is_archived, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            str(memo_date),
            content,
            category,
            json.dumps(tags, ensure_ascii=False),
            int(palette.get("id", 0)),
            str(palette.get("name", "")),
            json.dumps(colors[:3], ensure_ascii=False),
            display_order,
            0,
            now,
            now,
        ),
    )
    conn.commit()
    conn.close()
    sync_backup_file()


def _insert_memo_record(record):
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    palette = pick_palette(get_memo_count())
    colors = palette.get("colors") or DEFAULT_PALETTE["colors"]
    tags = record.get("tags") or []
    display_order = int(record.get("display_order") or _next_display_order())
    is_archived = 1 if record.get("is_archived") else 0
    conn = get_connection()
    conn.execute(
        """
        INSERT INTO web_memos
            (memo_date, content, category, tags_json, palette_id, palette_name, palette_colors_json, display_order, is_archived, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            str(record.get("memo_date", "")),
            str(record.get("content", "")).strip(),
            str(record.get("category", "待整理") or "待整理"),
            json.dumps(tags, ensure_ascii=False),
            int(palette.get("id", 0)),
            str(record.get("palette_name") or palette.get("name", "")),
            json.dumps(colors[:3], ensure_ascii=False),
            display_order,
            is_archived,
            now,
            now,
        ),
    )
    conn.commit()
    conn.close()


def _memo_identity(record):
    record_id = _coerce_record_id(record.get("id"))
    if record_id:
        return ("id", record_id)
    return _memo_content_identity(record)


def _memo_content_identity(record):
    return (
        str(record.get("memo_date", "")).strip(),
        _normalize_memo_content(record.get("content", "")),
    )


def _normalize_memo_content(content):
    return re.sub(r"\s+", "", str(content or ""))


def _memo_identities(record):
    identities = {_memo_content_identity(record)}
    record_id = _coerce_record_id(record.get("id"))
    if record_id:
        identities.add(("id", record_id))
    return identities


def _coerce_record_id(value):
    try:
        record_id = int(value or 0)
    except (TypeError, ValueError):
        return 0
    return record_id if record_id > 0 else 0


def import_memo_records(records):
    existing_keys = set()
    for record in get_memos(include_archived=True):
        existing_keys.update(_memo_identities(record))
    inserted = 0
    for record in reversed(records or []):
        key = _memo_identity(record)
        if not key[0] or not key[1] or key in existing_keys:
            continue
        _insert_memo_record(record)
        existing_keys.update(_memo_identities(record))
        inserted += 1
    if inserted:
        archive_duplicate_memos()
        sync_backup_file()
    return inserted


def archive_duplicate_memos():
    records = get_memos(include_archived=True)
    seen = set()
    duplicate_ids = []
    for record in records:
        if record.get("is_archived"):
            continue
        key = (
            str(record.get("memo_date", "")).strip(),
            _normalize_memo_content(record.get("content", "")),
        )
        if not key[0] or not key[1]:
            continue
        if key in seen:
            duplicate_ids.append(record["id"])
        else:
            seen.add(key)
    if not duplicate_ids:
        return 0
    placeholders = ", ".join("?" for _ in duplicate_ids)
    conn = get_connection()
    cur = conn.execute(
        f"UPDATE web_memos SET is_archived = 1, updated_at = ? WHERE id IN ({placeholders})",
        [datetime.now().strftime("%Y-%m-%d %H:%M:%S"), *duplicate_ids],
    )
    conn.commit()
    changed = cur.rowcount
    conn.close()
    return changed


def update_memo(record_id, content=None, category=None, tags=None):
    fields = []
    values = []
    if content is not None:
        content = str(content).strip()
        if not content:
            raise ValueError("content cannot be empty")
        fields.append("content = ?")
        values.append(content)
    if category is not None:
        fields.append("category = ?")
        values.append(str(category).strip() or "待整理")
    if tags is not None:
        fields.append("tags_json = ?")
        values.append(json.dumps(normalize_tags(tags), ensure_ascii=False))
    if not fields:
        return 0
    fields.append("updated_at = ?")
    values.append(datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    values.append(record_id)
    conn = get_connection()
    cur = conn.execute(f"UPDATE web_memos SET {', '.join(fields)} WHERE id = ?", values)
    conn.commit()
    changed = cur.rowcount
    conn.close()
    if changed:
        sync_backup_file()
    return changed


def archive_memo(record_id):
    conn = get_connection()
    cur = conn.execute(
        "UPDATE web_memos SET is_archived = 1, updated_at = ? WHERE id = ?",
        (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), record_id),
    )
    conn.commit()
    changed = cur.rowcount
    conn.close()
    if changed:
        sync_backup_file()
    return changed


def move_memo(record_id, direction, visible_ids=None):
    records = get_memos()
    if visible_ids is not None:
        visible_ids = set(visible_ids)
        records = [record for record in records if record["id"] in visible_ids]
    ids = [record["id"] for record in records]
    if record_id not in ids:
        return False
    index = ids.index(record_id)
    if direction == "up":
        target_index = index - 1
    elif direction == "down":
        target_index = index + 1
    else:
        raise ValueError("direction must be up or down")
    if target_index < 0 or target_index >= len(records):
        return False

    current = records[index]
    target = records[target_index]
    conn = get_connection()
    conn.execute("UPDATE web_memos SET display_order = ? WHERE id = ?", (target["display_order"], current["id"]))
    conn.execute("UPDATE web_memos SET display_order = ? WHERE id = ?", (current["display_order"], target["id"]))
    conn.commit()
    conn.close()
    sync_backup_file()
    return True


def get_memos(category=None, keyword=None, include_archived=False):
    conn = get_connection()
    conditions = []
    values = []
    if not include_archived:
        conditions.append("is_archived = 0")
    if category and category != "全部":
        conditions.append("category = ?")
        values.append(category)
    if keyword:
        conditions.append("content LIKE ?")
        values.append(f"%{keyword}%")
    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    rows = conn.execute(
        f"SELECT * FROM web_memos {where} ORDER BY display_order DESC, memo_date DESC, id DESC",
        values,
    ).fetchall()
    conn.close()
    return [_record_from_row(row) for row in rows]


def get_categories():
    conn = get_connection()
    rows = conn.execute("SELECT DISTINCT category FROM web_memos ORDER BY category").fetchall()
    conn.close()
    return [row["category"] for row in rows]


def get_all_tags():
    conn = get_connection()
    rows = conn.execute("SELECT tags_json FROM web_memos").fetchall()
    conn.close()
    tags = list(DEFAULT_TAGS)
    for row in rows:
        try:
            tags.extend(json.loads(row["tags_json"] or "[]"))
        except json.JSONDecodeError:
            continue
    return sorted(normalize_tags(tags))


def build_markdown_export(records, include_system_fields=False):
    lines = ["# 灵感便签盒", ""]
    for record in records:
        tags = record.get("tags") or []
        tag_text = "、".join(tags) if tags else "无"
        lines.extend(
            [
                f"## {record.get('memo_date', '')}",
                "",
                str(record.get("content", "")).strip(),
                "",
                f"- 分类：{record.get('category', '待整理')}",
                f"- 标签：{tag_text}",
                f"- 色卡：{record.get('palette_name', '') or '默认色卡'}",
            ]
        )
        if include_system_fields:
            lines.extend(
                [
                    f"- ID：{int(record.get('id') or 0)}",
                    f"- 顺序：{int(record.get('display_order') or 0)}",
                    f"- 状态：{'已隐藏' if record.get('is_archived') else '正常'}",
                ]
            )
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def build_markdown_backup(records=None):
    records = get_memos(include_archived=True) if records is None else records
    generated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    return "\n".join(
        [
            "# 灵感便签盒备份",
            "",
            f"- 生成时间：{generated_at}",
            f"- 记录数量：{len(records)}",
            "",
            build_markdown_export(records, include_system_fields=True).strip(),
            "",
        ]
    )


def write_markdown_backup(records=None, path=None):
    path = BACKUP_MD_PATH if path is None else path
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as backup_file:
        backup_file.write(build_markdown_backup(records))
    return path


def sync_backup_file():
    write_markdown_backup(get_memos(include_archived=True))
    return BACKUP_MD_PATH


def _split_memo_backup_metadata(body_lines):
    prefixes = ("- 分类：", "- 标签：", "- 色卡：", "- ID：", "- 顺序：", "- 状态：")
    footer = None
    for index in range(len(body_lines) - 1, -1, -1):
        if not body_lines[index].startswith("- 分类："):
            continue
        tail = body_lines[index:]
        if (any(line.startswith("- 标签：") for line in tail)
                and all(not line.strip() or line.startswith(prefixes) for line in tail)):
            footer = (body_lines[:index], tail, "legacy_footer")
            # Current backups have a complete system footer. Its metadata must
            # win when pasted body text itself resembles an old-format header.
            if all(any(line.startswith(prefix) for line in tail)
                   for prefix in ("- ID：", "- 顺序：", "- 状态：")):
                return body_lines[:index], tail, "footer"
            break
    if "### 内容" in body_lines:
        marker = body_lines.index("### 内容")
        header = body_lines[:marker]
        if any(line.startswith(prefixes) for line in header) and all(
                not line.strip() or line.startswith(prefixes) for line in header):
            return body_lines[marker + 1:], header, "header"
    if footer is not None:
        return footer
    return body_lines, [], None


def _memo_backup_chunks(text):
    # Date headings also occur in pasted notes. A new record needs metadata at
    # the previous record's end or at its own beginning, not just a date heading.
    parts = re.split(r"(\n##[ \t]+)(?=\d{4}-\d{2}-\d{2}[ \t]*(?:\r?\n|$))", "\n" + text)
    candidates = []
    for index in range(1, len(parts), 2):
        prefix, chunk = parts[index:index + 2]
        _, _, kind = _split_memo_backup_metadata(chunk.splitlines()[1:])
        candidates.append((prefix, chunk, kind))
    uses_system_footers = any(kind == "footer" for _, _, kind in candidates)
    chunks = []
    pending = []
    previous_kind = None
    current_kind = None
    for prefix, chunk, kind in candidates:
        if uses_system_footers:
            boundary = previous_kind == "footer"
        else:
            boundary = (previous_kind == "legacy_footer" and current_kind != "header") or kind == "header"
        if pending and boundary:
            chunks.append("".join(pending))
            pending = []
        if not pending:
            pending.append(chunk)
            current_kind = kind
        else:
            pending.extend((prefix, chunk))
        previous_kind = kind
    if pending:
        chunks.append("".join(pending))
    return chunks


def parse_markdown_backup(text):
    records = []
    for chunk in _memo_backup_chunks(text):
        lines = chunk.splitlines()
        if not lines:
            continue
        memo_date = lines[0].strip()
        content_lines = []
        category = "待整理"
        tags = []
        palette_name = ""
        record_id = 0
        display_order = 0
        is_archived = False
        content_lines, metadata_lines, _ = _split_memo_backup_metadata(lines[1:])
        for line in metadata_lines:
            if line.startswith("- ID："):
                record_id = _coerce_record_id(line.replace("- ID：", "", 1).strip())
                continue
            if line.startswith("- 分类："):
                category = line.replace("- 分类：", "", 1).strip() or "待整理"
            elif line.startswith("- 标签："):
                tag_text = line.replace("- 标签：", "", 1).strip()
                tags = [] if tag_text == "无" else [tag.strip() for tag in tag_text.split("、") if tag.strip()]
            elif line.startswith("- 色卡："):
                palette_name = line.replace("- 色卡：", "", 1).strip()
            elif line.startswith("- 顺序："):
                try:
                    display_order = int(line.replace("- 顺序：", "", 1).strip() or 0)
                except ValueError:
                    display_order = 0
            elif line.startswith("- 状态："):
                is_archived = line.replace("- 状态：", "", 1).strip() == "已隐藏"
        content = "\n".join(content_lines).strip()
        if memo_date and content:
            records.append(
                {
                    "id": record_id,
                    "memo_date": memo_date,
                    "content": content,
                    "category": category,
                    "tags": tags,
                    "palette_name": palette_name,
                    "display_order": display_order,
                    "is_archived": is_archived,
                }
            )
    return records


def restore_from_markdown_backup(path=None):
    path = BACKUP_MD_PATH if path is None else path
    if not os.path.exists(path):
        return 0
    with open(path, "r", encoding="utf-8") as backup_file:
        records = parse_markdown_backup(backup_file.read())
    if records and all(_coerce_record_id(record.get("id")) for record in records):
        restore_synced_records(records)
        return len(records)
    for record in reversed(records):
        _insert_memo_record(record)
    return len(records)


def restore_synced_records(records):
    """Restore a checked snapshot, preserving IDs, body text and hidden records."""
    conn = get_connection()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    palettes = parse_palettes()
    try:
        conn.execute("BEGIN")
        conn.execute("DELETE FROM web_memos")
        for index, record in enumerate(records):
            record_id = _coerce_record_id(record.get("id"))
            content = str(record.get("content", "")).strip()
            memo_date = str(record.get("memo_date", "")).strip()
            if not record_id or not content or not memo_date:
                raise ValueError("synced memos must have positive IDs, dates and content")
            palette = next((item for item in palettes
                            if item.get("name") == record.get("palette_name")), pick_palette(index, palettes))
            colors = palette.get("colors") or DEFAULT_PALETTE["colors"]
            conn.execute(
                """INSERT INTO web_memos
                    (id, memo_date, content, category, tags_json, palette_id, palette_name,
                     palette_colors_json, display_order, is_archived, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (record_id, memo_date, content, str(record.get("category") or "待整理"),
                 json.dumps(record.get("tags") or [], ensure_ascii=False),
                 int(palette.get("id", 0)), str(record.get("palette_name") or palette.get("name", "")),
                 json.dumps(colors[:3], ensure_ascii=False), int(record.get("display_order") or record_id),
                 int(bool(record.get("is_archived"))), str(record.get("created_at") or now),
                 str(record.get("updated_at") or now)),
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    sync_backup_file()


def has_markdown_backup_records(path=None):
    path = BACKUP_MD_PATH if path is None else path
    if not os.path.exists(path):
        return False
    with open(path, "r", encoding="utf-8") as backup_file:
        return bool(parse_markdown_backup(backup_file.read()))


def _normalize_palette_colors(colors):
    colors = colors or DEFAULT_PALETTE["colors"]
    colors = list(colors)
    while len(colors) < 3:
        colors.append(colors[-1])
    return colors[:3]


def _hex_to_rgb(hex_code):
    hex_code = str(hex_code or "").strip().lstrip("#")
    if len(hex_code) != 6:
        return (0, 0, 0)
    try:
        return tuple(int(hex_code[index : index + 2], 16) for index in (0, 2, 4))
    except ValueError:
        return (0, 0, 0)


def _is_visually_black_text(hex_code):
    r, g, b = _hex_to_rgb(hex_code)
    luminance = 0.299 * r + 0.587 * g + 0.114 * b
    saturation_hint = max(r, g, b) - min(r, g, b)
    return luminance < 75 and saturation_hint < 70


def _avoid_black_text(preferred, fallback_candidates):
    if not _is_visually_black_text(preferred):
        return preferred
    for candidate in fallback_candidates:
        if candidate != preferred and not _is_visually_black_text(candidate):
            return candidate
    return preferred


def _memo_poster_excerpt(content, limit=18):
    lines = [line.strip() for line in str(content or "").splitlines() if line.strip()]
    text = lines[0] if lines else ""
    for separator in ["。", "，", "；", ";", "."]:
        if separator in text:
            text = text.split(separator, 1)[0] + separator
            break
    if len(text) > limit:
        text = text[:limit].rstrip("，。；;,. ") + "..."
    return text


def _color_luminance(hex_code):
    r, g, b = _hex_to_rgb(hex_code)
    return 0.299 * r + 0.587 * g + 0.114 * b


def _color_saturation(hex_code):
    r, g, b = _hex_to_rgb(hex_code)
    return max(r, g, b) - min(r, g, b)


def _memo_card_theme(colors, palette_index=None):
    c0, c1, c2 = _normalize_palette_colors(colors)
    sorted_by_sat = sorted([c0, c1, c2], key=_color_saturation)
    bg = sorted_by_sat[0]
    others = sorted_by_sat[1:]
    others.sort(key=_color_luminance, reverse=True)
    title, accent = others[0], others[1]
    body = "#2D3436" if _color_luminance(bg) > 100 else "#F0EDE8"
    title = _avoid_black_text(title, [accent, body])
    accent = _avoid_black_text(accent, [title, body])
    return {
        "title": title,
        "accent": accent,
        "card_bg": bg,
        "card_text": body,
    }


def build_memo_card_html(record, palettes=None, palette_index=None):
    palette = pick_palette_for_record(record, memo_display_palettes(palettes), index=palette_index)
    theme = _memo_card_theme(palette.get("colors"), palette_index)
    palette_name = palette.get("name") or DEFAULT_PALETTE["name"]
    tags = record.get("tags") or []
    tag_html = "".join(
        f'<span class="memo-tag {"memo-tag-main" if i == 0 else ""}">{escape(str(tag))}</span>'
        for i, tag in enumerate(tags)
    )
    poster_excerpt = _memo_poster_excerpt(record.get("content", ""))
    return f"""
    <article class="memo-card memo-card-poster" style="--main:{theme['title']};--accent:{theme['accent']};--card-text:{theme['card_text']};--card-pill-bg:{theme['accent']}18;--card-border:{theme['accent']}30;background:{theme['card_bg']};color:{theme['card_text']};">
      <div class="memo-poster-kicker" style="color:{theme['accent']};">{escape(record.get("memo_date", ""))} / {escape(palette_name)}</div>
      <div class="memo-poster-title" style="color:{theme['title']};">{escape(poster_excerpt)}</div>
      <div class="memo-tags">{tag_html}</div>
    </article>
    """


def build_memo_cards_html(records):
    palettes = memo_display_palettes(parse_palettes())
    indexed_records = list(enumerate(records))
    columns = _split_records_into_columns(indexed_records, 3)
    column_html = "".join(
        '<div class="memo-card-column">'
        + "".join(build_memo_card_html(record, palettes=palettes, palette_index=index) for index, record in column)
        + "</div>"
        for column in columns
    )
    return f"""
    <style>
    body {{
        margin: 0;
        font-family: "Microsoft YaHei", Arial, sans-serif;
        color: inherit;
    }}
    .memo-card-grid {{
        display: grid;
        grid-template-columns: repeat(3, minmax(0, 1fr));
        column-gap: .82rem;
        align-items: start;
    }}
    .memo-card-column {{
        display: flex;
        flex-direction: column;
        gap: .82rem;
    }}
    .memo-card {{
        position: relative;
        width: 100%;
        box-sizing: border-box;
        min-height: 210px;
        padding: 1.05rem 1rem 1rem;
        margin: 0;
        border: 1px solid var(--card-border);
        border-radius: 8px;
        box-shadow: 0 18px 30px rgba(24,34,48,.24);
        overflow: hidden;
    }}
    .memo-card::before {{
        content: "";
        position: absolute;
        inset: .46rem;
        border: 1px solid var(--card-border);
        border-radius: 7px;
        pointer-events: none;
    }}
    .memo-poster-kicker {{
        position: relative;
        color: var(--card-text);
        text-align: center;
        font-size: .76rem;
        font-weight: 800;
        letter-spacing: .42em;
        opacity: .86;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
    }}
    .memo-poster-title {{
        position: relative;
        min-height: 106px;
        display: flex;
        align-items: center;
        justify-content: center;
        color: var(--card-text);
        font-family: "Kaiti SC", KaiTi, STKaiti, "Songti SC", SimSun, serif;
        font-size: 1.62rem;
        font-weight: 850;
        line-height: 1.18;
        text-align: center;
        letter-spacing: .04em;
        padding: .65rem .2rem .35rem;
    }}
    .memo-tags {{
        position: relative;
        justify-content: center;
        margin-top: .25rem;
        display: flex;
        gap: .38rem;
        flex-wrap: wrap;
    }}
    .memo-tag {{
        font-size: .74rem;
        background: var(--card-pill-bg);
        color: var(--card-text);
        border: 1px solid var(--card-border);
        border-radius: 999px;
        padding: .16rem .52rem;
    }}
    .memo-tag-main {{
        color: var(--card-text);
        font-weight: 700;
    }}
    @media (max-width: 980px) {{
        .memo-card-grid {{
            grid-template-columns: 1fr;
        }}
    }}
    </style>
    <div class="memo-card-grid">{column_html}</div>
    """


def estimate_memo_cards_height(records):
    columns = _split_records_into_columns(records, 3)
    tallest_column = max(
        (sum(_estimate_memo_card_height(record) for record in column) + max(0, len(column) - 1) * 14)
        for column in columns
    )
    return min(2400, max(260, tallest_column + 34))


def _split_records_into_columns(records, column_count):
    columns = [[] for _ in range(column_count)]
    for index, record in enumerate(records):
        columns[index % column_count].append(record)
    return columns


def _estimate_memo_card_height(record):
    content = str(record.get("content", ""))
    visual_lines = 0
    for line in content.splitlines() or [""]:
        visual_lines += max(1, (len(line) + 17) // 18)
    tag_rows = 1 if record.get("tags") else 0
    return 122 + visual_lines * 28 + tag_rows * 30


def build_printable_html(records):
    blocks = []
    for record in records:
        tags = "、".join(record.get("tags") or [])
        blocks.append(
            f"""
            <article>
              <div class="date">{record.get('memo_date', '')}</div>
              <p>{_escape_html(record.get('content', ''))}</p>
              <div class="meta">分类：{_escape_html(record.get('category', '待整理'))} ｜ 标签：{_escape_html(tags)}</div>
            </article>
            """
        )
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>灵感便签盒导出</title>
<style>
body {{ font-family: "Microsoft YaHei", Arial, sans-serif; color: #182230; line-height: 1.7; margin: 42px; }}
h1 {{ font-size: 28px; }}
article {{ break-inside: avoid; border-bottom: 1px solid #e5e7eb; padding: 18px 0; }}
.date {{ font-weight: 700; color: #1B3A5C; }}
.meta {{ color: #667085; font-size: 13px; }}
@media print {{ body {{ margin: 22mm; }} }}
</style>
</head>
<body>
<h1>灵感便签盒</h1>
{''.join(blocks)}
</body>
</html>"""


def build_pdf_export(records):
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    buffer = BytesIO()
    font_name = _register_pdf_font()
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "MemoTitle",
        parent=styles["Title"],
        fontName=font_name,
        fontSize=20,
        leading=26,
        spaceAfter=10,
    )
    date_style = ParagraphStyle(
        "MemoDate",
        parent=styles["Heading2"],
        fontName=font_name,
        fontSize=12,
        leading=18,
        textColor="#1B3A5C",
        spaceBefore=8,
        spaceAfter=4,
    )
    body_style = ParagraphStyle(
        "MemoBody",
        parent=styles["BodyText"],
        fontName=font_name,
        fontSize=10.5,
        leading=18,
        spaceAfter=4,
    )
    meta_style = ParagraphStyle(
        "MemoMeta",
        parent=styles["BodyText"],
        fontName=font_name,
        fontSize=9,
        leading=14,
        textColor="#667085",
        spaceAfter=8,
    )

    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=20 * mm,
        rightMargin=20 * mm,
        topMargin=18 * mm,
        bottomMargin=18 * mm,
    )
    story = [Paragraph("灵感便签盒", title_style), Spacer(1, 4)]
    for record in records:
        tags = "、".join(record.get("tags") or [])
        story.append(Paragraph(_escape_html(record.get("memo_date", "")), date_style))
        story.append(Paragraph(_escape_html(record.get("content", "")).replace("\n", "<br/>"), body_style))
        story.append(
            Paragraph(
                _escape_html(
                    f"分类：{record.get('category', '待整理')} ｜ 标签：{tags} ｜ 色卡：{record.get('palette_name', '') or '默认色卡'}"
                ),
                meta_style,
            )
        )
    doc.build(story)
    return buffer.getvalue()


def _register_pdf_font():
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    candidates = [
        r"C:\Windows\Fonts\msyh.ttc",
        r"C:\Windows\Fonts\simhei.ttf",
        r"C:\Windows\Fonts\simsun.ttc",
    ]
    for path in candidates:
        if os.path.exists(path):
            font_name = "MemoChineseFont"
            if font_name not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont(font_name, path))
            return font_name
    return "Helvetica"


def _escape_html(value):
    return (
        str(value)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )
