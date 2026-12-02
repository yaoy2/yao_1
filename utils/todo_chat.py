"""Chat access to M14; GitHub is the shared ledger, never a second todo store."""

import hashlib
import importlib.util
import json
import os
import re
import shutil
import tempfile
import tomllib
import uuid
from contextlib import contextmanager
from datetime import date
from pathlib import Path

from utils import github_backup_sync, todo_db
from utils.github_cli import GitHubCliSession
from utils.todo_backup_validation import validate_todo_backup

REPO_PATH = "data/todo_items_backup.md"


def local_secrets():
    path = Path(todo_db.ROOT_DIR) / ".streamlit" / "secrets.toml"
    return tomllib.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}



def local_service():
    secrets = local_secrets()
    if github_backup_sync.get_backup_sync_config(secrets)["enabled"]:
        return TodoChatService(secrets=secrets)
    executable = shutil.which("gh")
    if not executable:
        raise ValueError("请配置 GITHUB_BACKUP_TOKEN，或先登录本机 GitHub CLI。")
    # The custom transport ignores Authorization headers and uses gh's own login.
    return TodoChatService(secrets=secrets, session=GitHubCliSession(executable),
                           environ={**os.environ, "GITHUB_BACKUP_TOKEN": "handled-by-gh-cli"})


@contextmanager
def snapshot_db(records):
    # A separate module instance avoids changing the Streamlit module's global paths.
    spec = importlib.util.spec_from_file_location("m14_snapshot", todo_db.__file__)
    db = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(db)
    with tempfile.TemporaryDirectory(prefix="m14-") as directory:
        db.DB_PATH = str(Path(directory) / "todos.db")
        db.BACKUP_MD_PATH = str(Path(directory) / "backup.md")
        db.init_db()
        db.import_todo_records(records)
        yield db


def revision(record):
    data = {key: value for key, value in record.items() if key not in {"id", "revision"}}
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def public_record(record):
    return {**record, "revision": revision(record)}


def validate_due(value, kind):
    if value is None or value == "":
        return
    if kind == "date":
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ValueError("截止日期请使用 YYYY-MM-DD。")
        date.fromisoformat(value)
    elif not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value):
        raise ValueError("截止时间请使用 HH:MM。")


def validate_content(content):
    if not content or len(content) > 8000 or re.search(r"^## TODO-|^### 内容\s*$", content, re.M):
        raise ValueError("请输入有效待办内容（最多 8000 字），不能包含备份控制标题。")


class TodoChatService:
    def __init__(self, secrets=None, environ=None, session=None):
        self.secrets = secrets
        self.environ = os.environ if environ is None else environ
        self.session = session

    def _read(self):
        result = github_backup_sync.read_file_from_github(
            REPO_PATH, secrets=self.secrets, environ=self.environ, session=self.session)
        if not result.get("ok"):
            raise RuntimeError("无法读取 M14 远端备份；请检查 GitHub 连接，未写入待办。")
        text = result["content"]
        try:
            records = validate_todo_backup(text)
        except ValueError as exc:
            raise RuntimeError("M14 备份格式无效，已停止写入，避免丢失记录。") from exc
        count = re.search(r"^- 记录数量：(\d+)\s*$", text, re.M)
        if not result.get("sha") or not count or int(count[1]) != len(records):
            raise RuntimeError("M14 备份格式或版本无效，已停止写入，避免丢失记录。")
        ids = [item["id"] for item in records]
        uids = [todo_db.record_uid(item) for item in records]
        if len(set(ids)) != len(ids) or len(set(uids)) != len(uids) or any(i <= 0 for i in ids):
            raise RuntimeError("M14 备份存在重复或无效标识，已停止写入。")
        return records, result["sha"]

    def _write(self, db, sha, message="data: update M14 from chat"):
        result = github_backup_sync.sync_file_to_github(
            db.BACKUP_MD_PATH, REPO_PATH, message,
            secrets=self.secrets, environ=self.environ, session=self.session, expected_sha=sha)
        if not result.get("ok"):
            raise RuntimeError("待办没有同步成功，请检查连接后重试。")
        return result

    def list(self, keyword="", view="active", offset=0, limit=50):
        if offset < 0 or not 1 <= limit <= 100:
            raise ValueError("分页范围无效。")
        records, _ = self._read()
        with snapshot_db(records) as db:
            matches = db.get_todos(keyword=keyword, view=view)
            matches = [r for r in matches if r["status"] != "deleted"]
            return {"items": [public_record(r) for r in matches[offset:offset + limit]],
                    "total": len(matches), "next_offset": offset + limit if offset + limit < len(matches) else None}

    def add(self, content, request_id, due_date=None, due_time=None):
        """A stable request UUID makes retries safe even after an ambiguous network result."""
        request_uuid = uuid.UUID(request_id)
        content = str(content).strip()
        content = re.sub(r"^(?:提醒我\s*[:：]?|待办\s*[:：]?|todo\b\s*[:：]?)\s*", "", content, flags=re.I)
        validate_content(content)
        validate_due(due_date, "date")
        validate_due(due_time, "time")
        records, sha = self._read()
        with snapshot_db(records) as db:
            items = db.split_todo_text(content)
            if not items or len(items) > 50:
                raise ValueError("每次请添加 1 至 50 条待办。")
            existing = {r["uid"]: r for r in db.get_todos(view="all")}
            previous_batch = [existing[str(uuid.uuid5(request_uuid, str(index)))]
                              for index in range(50) if str(uuid.uuid5(request_uuid, str(index))) in existing]
            if previous_batch and len(previous_batch) != len(items):
                raise ValueError("请求标识已用于另一批待办；请核对后使用新的 request_id。")
            created, results = 0, []
            for index, text in enumerate(items):
                uid = str(uuid.uuid5(request_uuid, str(index)))
                if uid in existing:
                    # The same operation key must not silently refer to a different request.
                    previous = existing[uid]
                    if previous["content"] != text or (due_date is not None and previous["due_date"] != due_date) or (due_time is not None and previous["due_time"] != due_time):
                        raise ValueError("请求标识已用于另一条内容；请核对后使用新的 request_id。")
                    results.append(previous)
                    continue
                record_id = db.add_todo(text, due_date=due_date, due_time=due_time, uid=uid)
                results.append(next(r for r in db.get_todos(view="all") if r["id"] == record_id))
                created += 1
            if created:
                self._write(db, sha)
            return {"ok": True, "created": created, "items": [public_record(r) for r in results],
                    "notifications": False}

    def update(self, uid, expected_revision, due_date=None, due_time=None, done=None, content=None):
        validate_due(due_date, "date")
        validate_due(due_time, "time")
        if content is not None:
            content = content.strip()
            validate_content(content)
        if content is None and due_date is None and due_time is None and done is None:
            raise ValueError("请提供待办内容、截止日期、截止时间或完成状态。")
        records, sha = self._read()
        with snapshot_db(records) as db:
            record = next((r for r in db.get_todos(view="all") if r["uid"] == uid and r["status"] != "deleted"), None)
            if record is None:
                raise ValueError("没有找到该待办，请先查询清单。")
            if revision(record) != expected_revision:
                raise RuntimeError("该待办已变化，请重新查询并核对后再修改。")
            db.update_todo(record["id"], content=content, due_date=due_date, due_time=due_time)
            if done is True:
                db.complete_todo(record["id"])
            elif done is False:
                db.reopen_todo(record["id"])
            self._write(db, sha)
            updated = next(r for r in db.get_todos(view="all") if r["uid"] == uid)
            return {"ok": True, "item": public_record(updated), "notifications": False}

    def calendar_snapshot(self):
        """Read one validated version, including tombstones and archived records."""
        records, sha = self._read()
        return {todo_db.record_uid(record): record for record in records}, sha

    def apply_calendar_changes(self, expected_sha, updates, deletes=()):
        """Apply phone edits and phone removals as one conditional write to the M14 ledger.

        Removals use the page's soft delete and never touch completed records, so clearing
        completed reminders on the phone keeps the M14 completion history.
        """
        if not updates and not deletes:
            return
        records, sha = self.calendar_snapshot()
        if sha != expected_sha:
            raise RuntimeError("M14 已变化，待办同步将在下轮重新核对。")
        with snapshot_db(records.values()) as db:
            by_uid = {record["uid"]: record for record in db.get_todos(view="all")}
            for uid, fields in updates.items():
                uuid.UUID(uid)
                content = fields["content"].strip()
                due_date, due_time = fields["due_date"], fields["due_time"]
                validate_content(content)
                validate_due(due_date, "date")
                validate_due(due_time, "time")
                record = by_uid.get(uid)
                if record and (record["status"] == "deleted" or
                               (record["is_archived"] and record["status"] != "done")):
                    raise RuntimeError("不能通过日历恢复已删除或人工归档的待办。")
                record_id = record["id"] if record else db.add_todo(content, uid=uid)
                # The phone supplied a concrete due value, including the absence of a due date.
                db.update_todo(record_id, content=content, due_date=due_date, due_time=due_time)
                was_done = bool(record and record["status"] == "done")
                if fields["done"] and not was_done:
                    db.complete_todo(record_id)
                elif was_done and not fields["done"]:
                    db.reopen_todo(record_id)
            for uid in deletes:
                record = by_uid.get(uid)
                if record and record["status"] == "pending" and not record["is_archived"]:
                    db.delete_todo(record["id"])
            self._write(db, sha, "data: sync M14 reminders")
