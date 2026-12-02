"""Reconcile the private M14 ledgers with two dedicated CalDAV collections."""

import hashlib
import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile

from utils import todo_db
from utils.m14_caldav import CalDAVConflict, CalDAVError, read_task, write_task
from utils.m14_events import parse_calendar_event
from utils.todo_chat import validate_content, validate_due


PHONE_TODO_NAMESPACE = uuid.UUID("7dfd8792-48a2-4a8f-9556-8d810adf7362")
MAX_REMOVALS_PER_ROUND = 10
TASK_FIELDS = (("content",), ("due_date", "due_time"), ("done",))


@contextmanager
def exclusive_sync(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    # The separate lock survives individual checkpoint writes and is released on process exit.
    connection = sqlite3.connect(str(path) + ".lock.db", timeout=0)
    try:
        try:
            connection.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError as exc:
            raise RuntimeError("已有一个日历同步进程正在执行，或无法锁定同步目录。") from exc
        yield
    finally:
        connection.close()


def save_state(path, state):
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, suffix=".tmp",
                            delete=False) as stream:
        temporary = Path(stream.name)
        try:
            json.dump(state, stream, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            stream.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def load_state(path):
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"version": 1, "started_at": todo_db.now_datetime().isoformat(sep=" ", timespec="microseconds"),
                "tasks": {}, "events": {}}
    if (not isinstance(state, dict) or state.get("version") != 1 or
            not isinstance(state.get("started_at"), str) or not state["started_at"] or
            not all(isinstance(state.get(key), dict) for key in ("tasks", "events"))):
        raise ValueError("同步状态文件格式未知，已停止同步。")
    return state


def task_projection(record):
    due_date = record.get("due_date") or ""
    return {"content": record["content"], "due_date": due_date,
            "due_time": (record.get("due_time") or "") if due_date else "",
            "done": record["status"] == "done"}


def hold_mass_removals(removals, source_has_items, counts):
    """Treat a sudden mass removal as a read glitch: follow no removals this round, keep both sides."""
    if len(removals) > MAX_REMOVALS_PER_ROUND or (len(removals) > 1 and not source_has_items):
        counts["held"] += len(removals)
        return []
    return removals


def synced_versions(link):
    """Task states this link has already agreed on or written; anything else is a fresh edit."""
    pending = link.get("pending") or {}
    versions = (link.get("base"), pending.get("target"), pending.get("left"), pending.get("right"))
    return [version for version in versions if version is not None]


def merge_task(left, right, base, pending):
    if left == right or right is None:
        return left
    if left is None:
        return right
    if base is None and pending is None:
        return None
    target = {}
    for keys in TASK_FIELDS:
        a = tuple(left[key] for key in keys)
        b = tuple(right[key] for key in keys)
        if a == b:
            target.update(zip(keys, a))
            continue
        if pending is None:
            original = tuple(base[key] for key in keys)
            intended = original
            a_changed, b_changed = a != original, b != original
        else:
            intended = tuple(pending["target"][key] for key in keys)
            before_a = pending["left"]
            before_b = pending["right"]
            a_changed = before_a is not None and a not in (intended, tuple(before_a[key] for key in keys))
            b_changed = before_b is not None and b not in (intended, tuple(before_b[key] for key in keys))
        if a_changed and b_changed:
            return None
        target.update(zip(keys, a if a_changed else b if b_changed else intended))
    return target


def sync_tasks(service, collection, state, checkpoint, counts):
    records, sha = service.calendar_snapshot()
    items = collection.list()
    links = state["tasks"]
    for dav_uid in items.keys() - links.keys():
        uid = dav_uid if dav_uid in records else str(uuid.uuid5(PHONE_TODO_NAMESPACE, dav_uid))
        links[dav_uid] = {"uid": uid}
    linked = [link["uid"] for link in links.values()]
    if len(linked) != len(set(linked)):
        raise RuntimeError("待办同步发现多个手机条目对应同一 M14 编号，已停止待办同步。")
    for uid in records.keys() - set(linked):
        record = records[uid]
        finished_since_start = record["status"] == "done" and (record.get("completed_at") or "") >= state["started_at"]
        if record["status"] != "deleted" and (not record["is_archived"] or finished_since_start):
            links[uid] = {"uid": uid}

    incoming = {}
    outgoing = []
    m14_removals = []    # (dav uid, M14 uid): removed on the phone, unchanged in M14
    phone_removals = []  # (dav uid, item): removed in M14, unchanged on the phone
    forget = []          # links to drop so the item is matched afresh next round
    for dav_uid, link in links.items():
        uid = link["uid"]
        record, item = records.get(uid), items.get(dav_uid)
        if link.get("detached"):
            # A detached item comes back only if M14 makes it active again (e.g. reopened).
            if record is not None and record["status"] == "pending" and not record["is_archived"] and item is None:
                forget.append(dav_uid)
            continue
        left_seen, right_seen = link.get("left_seen"), link.get("right_seen")
        if record is not None:
            link["left_seen"] = True
        if item is not None:
            link["right_seen"] = True
        suppressed = record is not None and (
            record["status"] == "deleted" or (record["is_archived"] and record["status"] != "done"))
        phone_gone = bool(right_seen) and item is None
        m14_gone = (bool(left_seen) and record is None) or suppressed
        if phone_gone or m14_gone:
            synced = synced_versions(link)
            if (phone_gone and (record is None or suppressed)) or (not phone_gone and item is None):
                forget.append(dav_uid)  # gone on both sides, or never reached the other side
            elif phone_gone and record["status"] == "done":
                # Clearing completed reminders on the phone keeps the M14 completion record.
                link["detached"] = True
            elif phone_gone:
                if task_projection(record) in synced:
                    m14_removals.append((dav_uid, uid))
                else:
                    forget.append(dav_uid)  # edited in M14 after the phone removal: send it again
            else:
                try:
                    right = read_task(item.text)
                except (CalDAVError, ValueError):
                    right = None
                if right is not None and right in synced:
                    phone_removals.append((dav_uid, item))
                else:
                    link["detached"] = True  # edited on the phone after the M14 removal: keep the phone copy
                    counts["unlinked"] += 1
            continue
        left = task_projection(record) if record else None
        try:
            right = read_task(item.text) if item else None
            if right is not None:
                validate_content(right["content"])
                validate_due(right["due_date"], "date")
                validate_due(right["due_time"], "time")
        except (CalDAVError, ValueError):
            counts["invalid"] += 1
            continue
        if left == right:
            link["base"] = left
            link.pop("pending", None)
            continue
        target = merge_task(left, right, link.get("base"), link.get("pending"))
        if target is None:
            counts["conflicts"] += 1
            continue
        link["pending"] = {"left": left, "right": right, "target": target}
        if left != target:
            incoming[uid] = target.copy()
            if record and not record.get("due_date") and not target["due_date"]:
                incoming[uid]["due_time"] = record.get("due_time") or ""
        if right != target:
            text = write_task(dav_uid, target, prior_text=item.text if item else None,
                              completed_at=record.get("completed_at") if record else None)
            outgoing.append((dav_uid, text, item))

    active = [r for r in records.values() if r["status"] != "deleted" and not (r["is_archived"] and r["status"] != "done")]
    m14_removals = hold_mass_removals(m14_removals, bool(items), counts)
    phone_removals = hold_mass_removals(phone_removals, bool(active), counts)
    for dav_uid in forget:
        links.pop(dav_uid, None)
    checkpoint()
    if incoming or m14_removals:
        service.apply_calendar_changes(sha, incoming, deletes=[uid for _, uid in m14_removals])
        for link in links.values():
            if link["uid"] in incoming:
                link["left_seen"] = True
                link["pending"]["left"] = link["pending"]["target"]
        for dav_uid, _ in m14_removals:
            links[dav_uid]["detached"] = True
        counts["tasks_to_m14"] += len(incoming)
        counts["removed_in_m14"] += len(m14_removals)
        checkpoint()
    for uid, text, item in outgoing:
        try:
            collection.put(uid, text, previous=item)
        except CalDAVConflict:
            counts["conflicts"] += 1
            continue
        links[uid]["right_seen"] = True
        links[uid]["pending"]["right"] = links[uid]["pending"]["target"]
        counts["tasks_to_phone"] += 1
        checkpoint()
    for dav_uid, item in phone_removals:
        try:
            collection.delete(item)
        except CalDAVConflict:
            counts["conflicts"] += 1
            continue
        links[dav_uid]["detached"] = True
        counts["removed_on_phone"] += 1
        checkpoint()


def event_revision(text):
    if text is None:
        return None
    calendar, _ = parse_calendar_event(text)
    return hashlib.sha256(calendar.to_ical()).hexdigest()


def sync_events(ledger, collection, state, checkpoint, counts):
    events, sha = ledger.read()
    items = collection.list()
    links = state["events"]
    incoming = {}
    outgoing = []
    ledger_removals = []
    phone_removals = []
    for uid in events.keys() | items.keys() | links.keys():
        left = events.get(uid)
        item = items.get(uid)
        right = item.text if item else None
        try:
            digest_left, digest_right = event_revision(left), event_revision(right)
        except ValueError:
            counts["invalid"] += 1
            continue
        base = links.get(uid)
        if base and (left is None or right is None):
            # Follow a removal only when the other side still holds the last synced version;
            # otherwise forget the link so the edited copy is sent across again next round.
            if left is not None and digest_left == base:
                ledger_removals.append(uid)
            elif right is not None and digest_right == base:
                phone_removals.append((uid, item))
            else:
                links.pop(uid, None)
        elif digest_left == digest_right:
            links[uid] = digest_left
        elif left is None or digest_left == base:
            incoming[uid] = (right, digest_right)
        elif right is None or digest_right == base:
            outgoing.append((uid, left, digest_left, item))
        else:
            counts["conflicts"] += 1

    ledger_removals = hold_mass_removals(ledger_removals, bool(items), counts)
    phone_removals = hold_mass_removals(phone_removals, bool(events), counts)
    if incoming or ledger_removals:
        updated = {**events, **{uid: value[0] for uid, value in incoming.items()}}
        for uid in ledger_removals:
            updated.pop(uid, None)
        ledger.write(updated, expected_sha=sha)
        links.update({uid: value[1] for uid, value in incoming.items()})
        for uid in ledger_removals:
            links.pop(uid, None)
        counts["events_to_m14"] += len(incoming)
        counts["removed_in_m14"] += len(ledger_removals)
    checkpoint()
    for uid, text, digest, item in outgoing:
        try:
            collection.put(uid, text, previous=item)
        except CalDAVConflict:
            counts["conflicts"] += 1
            continue
        links[uid] = digest
        counts["events_to_phone"] += 1
        checkpoint()
    for uid, item in phone_removals:
        try:
            collection.delete(item)
        except CalDAVConflict:
            counts["conflicts"] += 1
            continue
        links.pop(uid, None)
        counts["removed_on_phone"] += 1
        checkpoint()


def sync_once(todo_service, event_ledger, tasks_dav, events_dav, state_path, *, scope=None):
    """Use conditional writes on both sides. Leave conflicts and removals for review."""
    path = Path(state_path)
    counts = dict.fromkeys(("tasks_to_m14", "tasks_to_phone", "events_to_m14", "events_to_phone",
                            "removed_in_m14", "removed_on_phone", "held", "conflicts", "unlinked", "invalid"), 0)
    with exclusive_sync(path):
        state = load_state(path)
        if scope is not None:
            if state.get("scope", scope) != scope:
                raise ValueError("同步状态属于其他账户或数据分支，请使用对应的状态文件。")
            state["scope"] = scope

        def checkpoint():
            save_state(path, state)

        sync_tasks(todo_service, tasks_dav, state, checkpoint, counts)
        sync_events(event_ledger, events_dav, state, checkpoint, counts)
    return counts
