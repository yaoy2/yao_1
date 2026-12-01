"""Private M14 calendar ledger using the existing GitHub version checks."""

import hashlib
import json
import os
import re
import tempfile
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from icalendar import Calendar, Event

from utils import github_backup_sync


REPO_PATH = "data/m14_calendar_events.json"
LOCAL_TIMEZONE = timezone(timedelta(hours=8))
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_DATETIME = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:\d{2})?")


def _input_time(value):
    if isinstance(value, str) and _DATE.fullmatch(value):
        return date.fromisoformat(value)
    if isinstance(value, str) and _DATETIME.fullmatch(value):
        parsed = datetime.fromisoformat(value)
        return (parsed if parsed.tzinfo else parsed.replace(tzinfo=LOCAL_TIMEZONE)).astimezone(timezone.utc)
    raise ValueError("日程日期请使用 YYYY-MM-DD，时间请使用 ISO 格式，例如 2026-12-04T14:00+08:00。")


def _local_time(value):
    if not isinstance(value, datetime):
        return datetime.combine(value, datetime.min.time(), LOCAL_TIMEZONE)
    return (value if value.tzinfo else value.replace(tzinfo=LOCAL_TIMEZONE)).astimezone(LOCAL_TIMEZONE)


def _validate_interval(start, end):
    if not isinstance(start, date):
        raise ValueError("日程缺少有效开始日期或时间。")
    if end is not None and (not isinstance(end, date) or isinstance(start, datetime) != isinstance(end, datetime)
                            or _local_time(end) <= _local_time(start)):
        raise ValueError("结束值须晚于开始值，且开始和结束须同为日期或同为日期时间。")


def _event_end(event, start):
    if "DTEND" in event:
        if "DURATION" in event:
            raise ValueError("日程不能同时包含结束时间和持续时间。")
        return event.decoded("DTEND")
    if "DURATION" in event:
        duration = event.decoded("DURATION")
        if not isinstance(duration, timedelta) or duration <= timedelta(0):
            raise ValueError("日程持续时间无效。")
        if not isinstance(start, datetime) and (duration.seconds or duration.microseconds):
            raise ValueError("全天日程的持续时间须为整天。")
        return start + duration
    return None


def parse_calendar_event(ics):
    """Return the calendar and master event, retaining any same-UID exceptions."""
    if not isinstance(ics, str) or not ics:
        raise ValueError("日程正文无效。")
    try:
        calendar = Calendar.from_ical(ics)
        if not isinstance(calendar, Calendar) or calendar.errors or str(calendar.get("VERSION")) != "2.0":
            raise ValueError("日程须为一个有效的 iCalendar 2.0 对象。")
        events = calendar.walk("VEVENT")
        if any(component.name not in {"VEVENT", "VTIMEZONE"} for component in calendar.subcomponents):
            raise ValueError("日程资源只能包含事件及其时区信息。")
        masters = [event for event in events if "RECURRENCE-ID" not in event]
        if len(masters) != 1:
            raise ValueError("每项日程须有且仅有一个主事件。")
        master = masters[0]
        uid = master.get("UID")
        if not isinstance(uid, str) or not uid.strip():
            raise ValueError("日程缺少唯一标识。")
        for event in events:
            if event.errors or event.get("UID") != uid:
                raise ValueError("同一项日程中的事件解析失败或唯一标识不一致。")
            if not isinstance(event.decoded("DTSTAMP"), datetime):
                raise ValueError("日程缺少有效时间戳。")
            start = event.decoded("DTSTART")
            _validate_interval(start, _event_end(event, start))
        return calendar, master
    except (TypeError, ValueError, KeyError, OverflowError) as exc:
        raise ValueError("iCalendar 日程格式或字段无效。") from exc


def _time_text(value):
    if isinstance(value, datetime):
        return _local_time(value).isoformat(timespec="seconds")
    return value.isoformat() if value is not None else None


def _public_event(ics, event):
    start = event.decoded("DTSTART")
    return {
        "uid": str(event["UID"]),
        "revision": hashlib.sha256(ics.encode("utf-8")).hexdigest(),
        "title": str(event.get("SUMMARY", "")),
        "start": _time_text(start),
        "end": _time_text(_event_end(event, start)),
        "all_day": not isinstance(start, datetime),
        "location": str(event.get("LOCATION", "")),
        "notes": str(event.get("DESCRIPTION", "")),
    }


def _text(value, label, limit, required=False):
    if not isinstance(value, str):
        raise ValueError(f"{label}须为文字。")
    value = value.strip()
    if len(value) > limit or (required and not value) or any(ord(ch) < 32 and ch not in "\n\t\r" for ch in value):
        raise ValueError(f"请输入有效{label}（最多 {limit} 字）。")
    return value.replace("\r\n", "\n").replace("\r", "\n")


def _unique_pairs(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("日程账本含有重复键。")
    return result


def _validate_events(events):
    if not isinstance(events, dict):
        raise ValueError("日程账本缺少记录表。")
    for uid, ics in events.items():
        _, event = parse_calendar_event(ics)
        if uid != str(event["UID"]):
            raise ValueError("日程账本记录的唯一标识与正文不一致。")


class EventLedger:
    def __init__(self, secrets=None, environ=None, session=None):
        self.secrets = secrets
        self.environ = os.environ if environ is None else environ
        self.session = session

    def read(self):
        result = github_backup_sync.read_file_from_github(
            REPO_PATH, secrets=self.secrets, environ=self.environ, session=self.session)
        if not result.get("ok"):
            if result.get("reason") == "missing_remote_file":
                return {}, None
            raise RuntimeError("无法读取 M14 日程账本，请检查私有仓库连接。")
        try:
            backup = json.loads(result["content"], object_pairs_hook=_unique_pairs)
            if not isinstance(backup, dict) or type(backup.get("version")) is not int or backup["version"] != 1:
                raise ValueError("日程账本版本无效。")
            events = backup["events"]
            _validate_events(events)
        except (ValueError, TypeError, KeyError) as exc:
            raise RuntimeError("M14 日程账本格式无效，已停止同步。") from exc
        return events, result["sha"]

    def write(self, events, expected_sha):
        if expected_sha is not None and (not isinstance(expected_sha, str) or not expected_sha):
            raise ValueError("日程账本版本无效，请重新读取。")
        _validate_events(events)
        content = json.dumps({"version": 1, "events": events}, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
        with tempfile.TemporaryDirectory(prefix="m14-calendar-") as directory:
            path = Path(directory) / "calendar.json"
            path.write_text(content, encoding="utf-8")
            result = github_backup_sync.sync_file_to_github(
                path, REPO_PATH, "data: update M14 calendar", secrets=self.secrets,
                environ=self.environ, session=self.session, expected_sha=expected_sha)
        if not result.get("ok") or not result.get("sha"):
            raise RuntimeError("M14 日程账本未确认保存，请检查连接后重试。")
        return result["sha"]

    def add(self, title, request_id, start, end=None, location="", notes=""):
        """Create a single event. Date-only end values are exclusive."""
        try:
            uid = str(uuid.UUID(request_id))
        except (TypeError, ValueError, AttributeError) as exc:
            raise ValueError("日程请求标识须为 UUID，重试时请复用。") from exc
        title = _text(title, "日程标题", 500, required=True)
        location = _text(location, "地点", 2000)
        notes = _text(notes, "备注", 8000)
        start_value = _input_time(start)
        end_value = _input_time(end) if end is not None else None
        _validate_interval(start_value, end_value)
        events, sha = self.read()
        if uid in events:
            ics = events[uid]
            _, event = parse_calendar_event(ics)
            item = _public_event(ics, event)
            expected = {"title": title, "start": _time_text(start_value), "end": _time_text(end_value),
                        "location": location, "notes": notes}
            if any(item[key] != value for key, value in expected.items()):
                raise ValueError("该请求标识所对应的日程内容已不同，请先查阅当前记录。")
            return {"ok": True, "created": False, "item": item}

        calendar = Calendar()
        calendar.add("VERSION", "2.0")
        calendar.add("PRODID", "-//YaoYao//M14 Calendar//EN")
        event = Event()
        event.add("UID", uid)
        event.add("DTSTAMP", datetime.now(timezone.utc))
        event.add("DTSTART", start_value)
        event.add("SUMMARY", title)
        if end_value is not None:
            event.add("DTEND", end_value)
        if location:
            event.add("LOCATION", location)
        if notes:
            event.add("DESCRIPTION", notes)
        calendar.add_component(event)
        ics = calendar.to_ical().decode("utf-8")
        events[uid] = ics
        self.write(events, sha)
        return {"ok": True, "created": True, "item": _public_event(ics, event)}

    def list(self, start=None, end=None, offset=0, limit=50):
        """List overlapping master events, with an inclusive start and exclusive end."""
        if offset < 0 or not 1 <= limit <= 100:
            raise ValueError("日程分页范围无效。")
        lower = _local_time(_input_time(start)) if start is not None else None
        upper = _local_time(_input_time(end)) if end is not None else None
        if lower is not None and upper is not None and lower >= upper:
            raise ValueError("查询结束值须晚于开始值。")
        events, _ = self.read()
        matches = []
        for ics in events.values():
            _, event = parse_calendar_event(ics)
            first = event.decoded("DTSTART")
            last = _event_end(event, first)
            first_local = _local_time(first)
            if last is None and not isinstance(first, datetime):
                last = first + timedelta(days=1)
            if ((lower is not None and (first_local < lower if last is None else _local_time(last) <= lower))
                    or (upper is not None and first_local >= upper)):
                continue
            matches.append((first_local, str(event["UID"]), _public_event(ics, event)))
        matches.sort(key=lambda match: match[:2])
        return {"items": [item for _, _, item in matches[offset:offset + limit]], "total": len(matches),
                "next_offset": offset + limit if offset + limit < len(matches) else None}

    def update(self, uid, expected_revision, *, title=None, start=None, end=None, location=None, notes=None):
        """Update only supplied fields; empty end/location/notes clears that value."""
        if all(value is None for value in (title, start, end, location, notes)):
            raise ValueError("请提供至少一项日程修改。")
        events, sha = self.read()
        if uid not in events:
            raise ValueError("没有找到该日程，请先查询。")
        ics = events[uid]
        calendar, event = parse_calendar_event(ics)
        previous = _public_event(ics, event)
        if previous["revision"] != expected_revision:
            raise RuntimeError("该日程已变化，请重新查询后修改。")
        for name, value, label, limit, required in (
                ("SUMMARY", title, "日程标题", 500, True),
                ("LOCATION", location, "地点", 2000, False),
                ("DESCRIPTION", notes, "备注", 8000, False)):
            if value is not None:
                value = _text(value, label, limit, required)
                event.pop(name, None)
                if value:
                    event.add(name, value)
        if start is not None or end is not None:
            if any(name in event for name in ("RRULE", "RDATE", "EXDATE")) or len(calendar.walk("VEVENT")) > 1:
                raise ValueError("重复日程请在苹果日历内调整时间，以保留重复规则和例外。")
            old_start = event.decoded("DTSTART")
            new_start = _input_time(start) if start is not None else old_start
            old_end = _event_end(event, old_start)
            if end is not None:
                new_end = _input_time(end) if end else None
            elif old_end is None:
                new_end = None
            elif isinstance(old_start, datetime) != isinstance(new_start, datetime):
                raise ValueError("切换全天或定时日程时，请同时提供新结束值或清空结束值。")
            elif isinstance(new_start, datetime):
                new_end = new_start + (_local_time(old_end) - _local_time(old_start))
            else:
                new_end = new_start + (old_end - old_start)
            _validate_interval(new_start, new_end)
            for key in ("DTSTART", "DTEND", "DURATION"):
                event.pop(key, None)
            event.add("DTSTART", new_start)
            if new_end is not None:
                event.add("DTEND", new_end)

        candidate = _public_event(ics, event)
        if previous == candidate:
            return {"ok": True, "item": previous}
        updated_at = datetime.now(timezone.utc)
        event.pop("DTSTAMP", None)
        event.pop("LAST-MODIFIED", None)
        event.add("DTSTAMP", updated_at)
        event.add("LAST-MODIFIED", updated_at)
        updated_ics = calendar.to_ical().decode("utf-8")
        events[uid] = updated_ics
        self.write(events, sha)
        return {"ok": True, "item": _public_event(updated_ics, event)}
