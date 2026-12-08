import os
import json
import re
import sqlite3
import uuid
from datetime import date, datetime, timedelta, timezone


ROOT_DIR = os.path.dirname(os.path.dirname(__file__))
DB_PATH = os.path.join(ROOT_DIR, "data", "todos.db")
BACKUP_MD_PATH = os.path.join(ROOT_DIR, "data", "todo_items_backup.md")
CHAT_SCHEMA_VERSION = 2


def now_datetime():
    return datetime.now(timezone(timedelta(hours=8))).replace(tzinfo=None)


def today():
    return now_datetime().date()


def get_connection():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_connection()
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS todo_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            content TEXT NOT NULL,
            record_date TEXT NOT NULL,
            due_date TEXT NOT NULL DEFAULT '',
            due_time TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'pending',
            is_archived INTEGER NOT NULL DEFAULT 0,
            completed_at TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.commit()
    columns = {row[1] for row in conn.execute("PRAGMA table_info(todo_items)")}
    if "uid" not in columns:
        conn.execute("ALTER TABLE todo_items ADD COLUMN uid TEXT NOT NULL DEFAULT ''")
        conn.commit()
    should_restore = _count_records(conn) == 0 and os.path.exists(BACKUP_MD_PATH)
    migration_version = conn.execute("PRAGMA user_version").fetchone()[0]
    conn.close()
    if should_restore:
        restore_from_markdown_backup()
    if migration_version < 1:
        split_multiline_todos()
        conn = get_connection()
        conn.execute("PRAGMA user_version = 1")
        conn.commit()
        conn.close()
    records = get_todos(view="all")
    try:
        with open(BACKUP_MD_PATH, encoding="utf-8") as backup_file:
            backup_records = parse_markdown_backup(backup_file.read())
    except FileNotFoundError:
        backup_records = None
    if backup_records != parse_markdown_backup(build_markdown_backup(records)):
        write_markdown_backup(records)


def _count_records(conn):
    row = conn.execute("SELECT COUNT(*) AS total FROM todo_items").fetchone()
    return int(row["total"] or 0)


def has_local_todos():
    if not os.path.exists(DB_PATH):
        return False
    conn = None
    try:
        conn = get_connection()
        table = conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'todo_items'"
        ).fetchone()
        if not table:
            return False
        return _count_records(conn) > 0
    except sqlite3.Error:
        return False
    finally:
        if conn is not None:
            conn.close()


def add_todo(content, record_date=None, due_date=None, due_time=None, uid=None):
    content = str(content or "").strip()
    if not content:
        raise ValueError("content cannot be empty")

    today = now_datetime().date()
    extracted_date, extracted_time = extract_due_fields(content, today)
    record_date = str(record_date or today.isoformat())
    due_date = _normalize_date_text(due_date) or extracted_date
    due_time = _normalize_time_text(due_time) or extracted_time
    now = now_datetime().isoformat(sep=" ", timespec="microseconds")

    conn = get_connection()
    cur = conn.execute(
        """
        INSERT INTO todo_items
            (content, record_date, due_date, due_time, status, is_archived, completed_at, created_at, updated_at, uid)
        VALUES (?, ?, ?, ?, 'pending', 0, '', ?, ?, ?)
        """,
        (content, record_date, due_date, due_time, now, now, uid or str(uuid.uuid4())),
    )
    conn.commit()
    record_id = cur.lastrowid
    conn.close()
    sync_backup_file()
    return record_id


def add_todos_from_text(content, record_date=None, due_date=None, due_time=None):
    items = split_todo_text(content)
    if not items:
        raise ValueError("content cannot be empty")
    return [add_todo(item, record_date=record_date, due_date=due_date, due_time=due_time) for item in items]


def split_todo_text(content):
    items = []
    for raw_line in str(content or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.lstrip("#").strip() in {"今日重点待办", "待办", "待办清单"}:
            continue
        line = re.sub(r"^[-*•]\s+", "", line)
        line = re.sub(r"^\d+[.)、]\s*", "", line)
        line = re.sub(r"^\[[ xX]\]\s*", "", line)
        line = line.strip()
        if line and line not in items:
            items.append(line)
    return items


def split_multiline_todos():
    records = get_todos(view="all")
    changed = 0
    for record in records:
        if record.get("is_archived"):
            continue
        content = str(record.get("content") or "")
        items = split_todo_text(content)
        if len(items) <= 1:
            continue
        for item in items:
            _insert_todo_record(
                {
                    "content": item,
                    "record_date": record.get("record_date"),
                    "due_date": record.get("due_date"),
                    "due_time": record.get("due_time"),
                    "status": record.get("status") or "pending",
                    "is_archived": bool(record.get("is_archived")),
                    "completed_at": record.get("completed_at") or "",
                    "created_at": record.get("created_at"),
                    "updated_at": record.get("updated_at"),
                }
            )
        archive_todo(record["id"])
        changed += 1
    return changed


def update_todo(record_id, content=None, due_date=None, due_time=None):
    fields = []
    values = []
    if content is not None:
        content = str(content).strip()
        if not content:
            raise ValueError("content cannot be empty")
        fields.append("content = ?")
        values.append(content)
    if due_date is not None:
        fields.append("due_date = ?")
        values.append(_normalize_date_text(due_date))
    if due_time is not None:
        fields.append("due_time = ?")
        values.append(_normalize_time_text(due_time))
    if not fields:
        return 0
    fields.append("updated_at = ?")
    values.append(now_datetime().isoformat(sep=" ", timespec="microseconds"))
    values.append(record_id)

    conn = get_connection()
    cur = conn.execute(f"UPDATE todo_items SET {', '.join(fields)} WHERE id = ?", values)
    conn.commit()
    changed = cur.rowcount
    conn.close()
    if changed:
        sync_backup_file()
    return changed


def complete_todo(record_id):
    now = now_datetime().isoformat(sep=" ", timespec="microseconds")
    conn = get_connection()
    cur = conn.execute(
        """
        UPDATE todo_items
        SET status = 'done', is_archived = 1, completed_at = ?, updated_at = ?
        WHERE id = ? AND status != 'done'
        """,
        (now, now, record_id),
    )
    conn.commit()
    changed = cur.rowcount
    conn.close()
    if changed:
        sync_backup_file()
    return changed


def archive_todo(record_id):
    now = now_datetime().isoformat(sep=" ", timespec="microseconds")
    conn = get_connection()
    cur = conn.execute(
        """
        UPDATE todo_items
        SET is_archived = 1, updated_at = ?
        WHERE id = ?
        """,
        (now, record_id),
    )
    conn.commit()
    changed = cur.rowcount
    conn.close()
    if changed:
        sync_backup_file()
    return changed


def delete_todo(record_id):
    now = now_datetime().isoformat(sep=" ", timespec="microseconds")
    conn = get_connection()
    cur = conn.execute(
        """
        UPDATE todo_items
        SET status = 'deleted', is_archived = 1, updated_at = ?
        WHERE id = ?
        """,
        (now, record_id),
    )
    conn.commit()
    changed = cur.rowcount
    conn.close()
    if changed:
        sync_backup_file()
    return changed


def reopen_todo(record_id):
    now = now_datetime().isoformat(sep=" ", timespec="microseconds")
    conn = get_connection()
    cur = conn.execute(
        """
        UPDATE todo_items
        SET status = 'pending', is_archived = 0, completed_at = '', updated_at = ?
        WHERE id = ?
        """,
        (now, record_id),
    )
    conn.commit()
    changed = cur.rowcount
    conn.close()
    if changed:
        sync_backup_file()
    return changed


def get_todos(keyword=None, view="active"):
    conn = get_connection()
    conditions = []
    values = []
    if view == "active":
        conditions.append("is_archived = 0")
    elif view == "archived":
        conditions.append("is_archived = 1")
        conditions.append("status != 'deleted'")
    elif view == "list":
        conditions.append("(is_archived = 0 OR status = 'done')")
        conditions.append("status != 'deleted'")
    elif view != "all":
        raise ValueError("view must be active, archived, all, or list")

    keyword = str(keyword or "").strip()
    if keyword:
        like = f"%{keyword}%"
        conditions.append(
            "(content LIKE ? OR record_date LIKE ? OR due_date LIKE ? OR due_time LIKE ? OR status LIKE ?)"
        )
        values.extend([like, like, like, like, like])

    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    order_by = "is_archived ASC, datetime(created_at) DESC, id DESC"
    if view != "all":
        # Group unfinished items first, then deadlines farthest first within each group.
        # Keep the canonical backup/import order unchanged.
        order_by = "CASE WHEN status = 'done' THEN 1 ELSE 0 END ASC, due_date DESC, due_time DESC, " + order_by
    rows = conn.execute(
        f"""
        SELECT * FROM todo_items
        {where}
        ORDER BY {order_by}
        """,
        values,
    ).fetchall()
    conn.close()
    return [_record_from_row(row) for row in rows]


def _record_from_row(row):
    item = dict(row)
    item["is_archived"] = bool(item.get("is_archived", 0))
    item["uid"] = record_uid(item)
    return item


def record_uid(record):
    """Keep legacy identities stable across machines; new records use UUID4."""
    if record.get("uid"):
        return str(record["uid"])
    identity = f"m14:{record.get('id')}:{record.get('record_date')}:{record.get('created_at')}"
    return str(uuid.uuid5(uuid.NAMESPACE_URL, identity))


def extract_due_fields(text, base_date=None):
    base_date = base_date or now_datetime().date()
    text = str(text or "")
    due_date = _extract_due_date(text, base_date)
    due_time = _extract_due_time(text)
    return due_date, due_time


def _extract_due_date(text, base_date):
    absolute = re.search(r"(20\d{2})[-/.年](\d{1,2})[-/.月](\d{1,2})日?", text)
    if absolute:
        return _safe_date(int(absolute.group(1)), int(absolute.group(2)), int(absolute.group(3)))

    month_day = re.search(r"(?<!\d)(\d{1,2})月(\d{1,2})日?", text)
    if month_day:
        month = int(month_day.group(1))
        day = int(month_day.group(2))
        year = base_date.year
        parsed = _date_or_none(year, month, day)
        if parsed and parsed < base_date:
            parsed = _date_or_none(year + 1, month, day)
        return parsed.isoformat() if parsed else ""

    relative_days = {
        "今天": 0,
        "明天": 1,
        "后天": 2,
        "大后天": 3,
    }
    for word, offset in sorted(relative_days.items(), key=lambda item: len(item[0]), reverse=True):
        if word in text:
            return (base_date + timedelta(days=offset)).isoformat()

    weekday_match = re.search(r"(下周|本周|这周|周|星期)([一二三四五六日天])", text)
    if weekday_match:
        prefix = weekday_match.group(1)
        target = "一二三四五六日天".index(weekday_match.group(2))
        if target == 7:
            target = 6
        current = base_date.weekday()
        delta = target - current
        if prefix == "下周":
            delta += 7
            if delta <= 0:
                delta += 7
        elif delta < 0:
            delta += 7
        return (base_date + timedelta(days=delta)).isoformat()

    return ""


def _extract_due_time(text):
    colon = re.search(r"(上午|早上|下午|晚上|中午)?\s*(?<!\d)(\d{1,2})[:：](\d{2})(?!\d)", text)
    if colon:
        period = colon.group(1) or ""
        hour = int(colon.group(2))
        minute = int(colon.group(3))
    else:
        chinese = re.search(r"(上午|早上|下午|晚上|中午)?\s*(?<!\d)(\d{1,2})\s*点\s*(半|\d{1,2}分?)?(?!\s*\d)", text)
        if not chinese:
            return ""
        period = chinese.group(1) or ""
        hour = int(chinese.group(2))
        minute_text = chinese.group(3) or ""
        minute = 30 if minute_text == "半" else int(re.sub(r"\D", "", minute_text) or 0)
    if period in ("下午", "晚上") and hour < 12:
        hour += 12
    if period == "中午" and hour < 11:
        hour += 12
    if 0 <= hour <= 23 and 0 <= minute <= 59:
        return f"{hour:02d}:{minute:02d}"
    return ""


def _safe_date(year, month, day):
    parsed = _date_or_none(year, month, day)
    return parsed.isoformat() if parsed else ""


def _date_or_none(year, month, day):
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _normalize_date_text(value):
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = str(value).strip()
    if not text:
        return ""
    parsed = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})$", text)
    if not parsed:
        return text
    return _safe_date(int(parsed.group(1)), int(parsed.group(2)), int(parsed.group(3)))


def _normalize_time_text(value):
    if value is None:
        return ""
    if hasattr(value, "strftime"):
        return value.strftime("%H:%M")
    text = str(value).strip()
    if not text:
        return ""
    matched = re.match(r"^(\d{1,2})[:：](\d{1,2})$", text)
    if not matched:
        return text
    hour = int(matched.group(1))
    minute = int(matched.group(2))
    if 0 <= hour <= 23 and 0 <= minute <= 59:
        return f"{hour:02d}:{minute:02d}"
    return ""


def build_markdown_backup(records=None):
    records = get_todos(view="all") if records is None else records
    generated_at = now_datetime().isoformat(sep=" ", timespec="microseconds")
    lines = [
        "# 待办清单备份",
        "",
        f"- 生成时间：{generated_at}",
        f"- 记录数量：{len(records)}",
        "",
    ]
    for record in records:
        lines.extend(
            [
                f"## TODO-{int(record.get('id') or 0)}",
                "",
                f"- 唯一标识：{record_uid(record)}",
                f"- 发布日期：{record.get('record_date', '')}",
                f"- 截止日期：{record.get('due_date', '')}",
                f"- 截止时间：{record.get('due_time', '')}",
                f"- 状态：{record.get('status', 'pending')}",
                f"- 归档：{'是' if record.get('is_archived') else '否'}",
                f"- 完成时间：{record.get('completed_at', '')}",
                f"- 创建时间：{record.get('created_at', '')}",
                f"- 更新时间：{record.get('updated_at', '')}",
                "",
                "### 内容",
                "",
                str(record.get("content", "")).strip(),
                "",
            ]
        )
    return "\n".join(lines).strip() + "\n"


def write_markdown_backup(records=None, path=None):
    path = BACKUP_MD_PATH if path is None else path
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as backup_file:
        backup_file.write(build_markdown_backup(records))
    return path


def sync_backup_file():
    return write_markdown_backup(get_todos(view="all"))


def parse_markdown_backup(text):
    records = []
    chunks = re.split(r"\n## TODO-", "\n" + str(text or ""))
    for chunk in chunks[1:]:
        lines = chunk.splitlines()
        if not lines:
            continue
        record_id = _coerce_int(lines[0].strip())
        meta = {
            "id": record_id,
            "record_date": "",
            "due_date": "",
            "due_time": "",
            "status": "pending",
            "is_archived": False,
            "completed_at": "",
            "created_at": "",
            "updated_at": "",
            "content": "",
        }
        content_lines = []
        in_content = False
        for line in lines[1:]:
            if not in_content and line.strip() == "### 内容":
                in_content = True
                continue
            if in_content:
                content_lines.append(line)
                continue
            _read_backup_meta_line(meta, line)
        meta["content"] = "\n".join(content_lines).strip()
        if meta["content"] and meta["record_date"]:
            records.append(meta)
    return records


def _read_backup_meta_line(meta, line):
    fields = {
        "- 唯一标识：": "uid",
        "- 发布日期：": "record_date",
        "- 截止日期：": "due_date",
        "- 截止时间：": "due_time",
        "- 状态：": "status",
        "- 完成时间：": "completed_at",
        "- 创建时间：": "created_at",
        "- 更新时间：": "updated_at",
    }
    for prefix, key in fields.items():
        if line.startswith(prefix):
            meta[key] = line.replace(prefix, "", 1).strip()
            return
    if line.startswith("- 归档："):
        meta["is_archived"] = line.replace("- 归档：", "", 1).strip() == "是"


def restore_from_markdown_backup(path=None):
    path = BACKUP_MD_PATH if path is None else path
    if not os.path.exists(path):
        return 0
    with open(path, "r", encoding="utf-8") as backup_file:
        records = parse_markdown_backup(backup_file.read())
    return import_todo_records(records, write_backup=False)


def has_markdown_backup_records(path=None):
    path = BACKUP_MD_PATH if path is None else path
    if not os.path.exists(path):
        return False
    with open(path, "r", encoding="utf-8") as backup_file:
        return bool(parse_markdown_backup(backup_file.read()))


def import_todo_records(records, write_backup=True):
    fields = ("content", "record_date", "due_date", "due_time", "status", "is_archived",
              "completed_at", "created_at", "updated_at")
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        rows = conn.execute("SELECT * FROM todo_items ORDER BY is_archived ASC, datetime(created_at) DESC, id DESC").fetchall()
        by_uid = {}
        by_legacy = {}
        by_content = {}

        def legacy_key(item):
            return (item.get("created_at"), item.get("record_date"), item.get("content"))

        def content_key(item):
            return (item.get("record_date"), _normalize_content(item.get("content", "")))

        def import_order_key(item):
            # Match SQLite datetime() ordering, including seconds, offsets and NULLs.
            seconds = conn.execute("SELECT strftime('%s', ?)", (item.get("created_at"),)).fetchone()[0]
            created_value = int(seconds) if seconds is not None else float("-inf")
            return (int(bool(item.get("is_archived"))), -created_value, -item["id"])

        def add_indexes(item):
            by_uid.setdefault(item["uid"], item)
            if item["uid"] == record_uid({**item, "uid": ""}):
                by_legacy.setdefault(legacy_key(item), []).append(item)
            by_content.setdefault(content_key(item), []).append(item)

        def remove_indexes(item):
            if by_uid.get(item["uid"]) is item:
                by_uid.pop(item["uid"], None)
            for index, key in ((by_legacy, legacy_key(item)), (by_content, content_key(item))):
                values = index.get(key, [])
                if item in values:
                    values.remove(item)
                if not values:
                    index.pop(key, None)

        for row in rows:
            item = _record_from_row(row)
            add_indexes(item)

        changed = 0
        for record in reversed(records or []):
            if not str(record.get("content") or "").strip():
                continue
            uid = record_uid(record)
            match = by_uid.get(uid)
            # Old deployments imported records with fresh numeric IDs and no UID.
            # Reconcile only an unambiguous legacy copy with the same creation event;
            # independently created records with explicit UIDs must remain separate.
            legacy_copies = [item for item in by_legacy.get(
                (record.get("created_at"), record.get("record_date"), record.get("content")), [])
                if item["uid"] != uid and record.get("created_at")]
            if len(legacy_copies) == 1:
                legacy = legacy_copies[0]
                if match is None:
                    conn.execute("UPDATE todo_items SET uid = ? WHERE id = ?", (uid, legacy["id"]))
                    remove_indexes(legacy)
                    legacy["uid"] = uid
                    add_indexes(legacy)
                    match = legacy
                    changed += 1
                else:
                    newest = max((match, legacy), key=lambda item: item["updated_at"])
                    if _merge_legacy_copy(match, legacy, conn=conn):
                        remove_indexes(match)
                        remove_indexes(legacy)
                        match.update({key: newest[key] for key in fields})
                        add_indexes(match)
                        changed += 1
            # Very old imports without identity metadata retain content/date deduplication.
            if match is None and not record.get("uid") and not record.get("created_at"):
                candidates = by_content.get(content_key(record), [])
                match = min(candidates, key=import_order_key) if candidates else None
            if match is not None:
                if str(record.get("updated_at") or "") > str(match.get("updated_at") or ""):
                    incoming = {key: record.get(key, match.get(key, "")) for key in fields}
                    remove_indexes(match)
                    conn.execute("UPDATE todo_items SET " + ", ".join(f"{key} = ?" for key in fields) +
                                 ", uid = ? WHERE id = ?", [incoming[key] for key in fields] + [match["uid"], match["id"]])
                    match.update(incoming)
                    add_indexes(match)
                    changed += 1
                continue
            inserted = _insert_todo_record(record, conn=conn)
            add_indexes(inserted)
            changed += 1
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    if changed and write_backup:
        sync_backup_file()
    return changed


def _merge_legacy_copy(canonical, legacy, conn=None):
    fields = ("content", "record_date", "due_date", "due_time", "status", "is_archived",
              "completed_at", "created_at", "updated_at")
    # Equal timestamps with different state are ambiguous; retain both for review.
    if canonical["updated_at"] == legacy["updated_at"] and any(canonical[key] != legacy[key] for key in fields):
        return False
    newest = max((canonical, legacy), key=lambda item: item["updated_at"])
    owns_connection = conn is None
    conn = conn or get_connection()
    try:
        def merge():
            conn.execute("CREATE TABLE IF NOT EXISTS todo_uid_merge_history "
                         "(id INTEGER PRIMARY KEY, merged_at TEXT NOT NULL, original_records TEXT NOT NULL)")
            conn.execute("INSERT INTO todo_uid_merge_history (merged_at, original_records) VALUES (?, ?)",
                         (now_datetime().isoformat(), json.dumps([canonical, legacy], ensure_ascii=False)))
            conn.execute("UPDATE todo_items SET " + ", ".join(f"{key} = ?" for key in fields) + " WHERE id = ?",
                         [newest[key] for key in fields] + [canonical["id"]])
            conn.execute("DELETE FROM todo_items WHERE id = ?", (legacy["id"],))
        if owns_connection:
            with conn:
                merge()
        else:
            merge()
    finally:
        if owns_connection:
            conn.close()
    return True


def _insert_todo_record(record, conn=None):
    now = now_datetime().isoformat(sep=" ", timespec="microseconds")
    status = str(record.get("status") or "pending")
    is_archived = bool(record.get("is_archived") or status == "done")
    owns_connection = conn is None
    conn = conn or get_connection()
    try:
        record_id = _coerce_int(record.get("id")) or None
        if record_id and conn.execute("SELECT 1 FROM todo_items WHERE id = ?", (record_id,)).fetchone():
            record_id = None
        cursor = conn.execute(
            """
            INSERT INTO todo_items
                (content, record_date, due_date, due_time, status, is_archived, completed_at, created_at, updated_at, uid, id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(record.get("content", "")).strip(),
                str(record.get("record_date") or now_datetime().date().isoformat()),
                _normalize_date_text(record.get("due_date")),
                _normalize_time_text(record.get("due_time")),
                status,
                1 if is_archived else 0,
                str(record.get("completed_at") or ""),
                str(record.get("created_at") or now),
                str(record.get("updated_at") or now),
                record_uid(record) if record.get("id") or record.get("uid") else str(uuid.uuid4()),
                record_id,
            ),
        )
        if owns_connection:
            conn.commit()
        row = conn.execute("SELECT * FROM todo_items WHERE id = ?", (cursor.lastrowid,)).fetchone()
        return _record_from_row(row)
    finally:
        if owns_connection:
            conn.close()


def _todo_identities(record):
    identities = set()
    record_id = _coerce_int(record.get("id"))
    if record_id:
        identities.add(("id", record_id))
    content_key = (
        str(record.get("record_date", "")).strip(),
        _normalize_content(record.get("content", "")),
    )
    if content_key[0] and content_key[1]:
        identities.add(content_key)
    return identities


def _normalize_content(content):
    return re.sub(r"\s+", "", str(content or ""))


def _coerce_int(value):
    try:
        number = int(value or 0)
    except (TypeError, ValueError):
        return 0
    return number if number > 0 else 0
