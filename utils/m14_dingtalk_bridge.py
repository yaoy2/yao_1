"""Read-only projections of M38 items for the M14 list and calendar."""

from datetime import date, datetime, timedelta
from heapq import merge

from utils import dingtalk_radar as radar


_NO_EVENT_TIME = datetime.min.replace(tzinfo=radar.SHANGHAI_TZ)
_SEARCH_FIELDS = ("title", "summary", "person", "conversation_name", "user_note", "deadline")
_CALENDAR_FIELDS = (
    "id", "title", "summary", "person", "source_type", "conversation_name", "direction", "status",
    "due_date", "due_time", "last_event_at", "closed_at", "suspected_done",
)


def parse_radar_deadline(value):
    if not isinstance(value, str) or not value.strip():
        return "", ""
    try:
        if len(value) == 10:
            day = date.fromisoformat(value)
            return (value, "") if day.isoformat() == value else ("", "")
        moment = radar.parse_shanghai_time(value)
        stamp = moment.strftime("%H:%M")
        return moment.date().isoformat(), "" if stamp == "00:00" else stamp
    except (ValueError, OverflowError, OSError, TypeError):
        return "", ""


def _event_time(value):
    return radar.parse_shanghai_time(value) if value else _NO_EVENT_TIME


def partition_radar_items(doc, now, *, done_window_days=14, recent_temp_done_limit=5):
    dated_open, dated_done, temp_open, temp_done = [], [], [], []
    counts = dict.fromkeys(
        ("total_open", "dated_open", "temp_open", "incoming_open", "outgoing_open", "suspected_done_open"), 0
    )
    followup_alert_count = 0
    now = radar.parse_shanghai_time(now)
    since = now - timedelta(days=done_window_days)
    for item in doc["items"]:
        status = item.get("status")
        if status not in ("open", "done"):
            continue
        due_date, due_time = parse_radar_deadline(item.get("deadline"))
        if status == "done":
            followup_alert_count += bool(item.get("followup_alert"))
            if not due_date:
                temp_done.append(item)
            elif since <= _event_time(item.get("closed_at")) <= now:
                dated_done.append({**item, "due_date": due_date, "due_time": due_time})
            continue

        direction = item.get("direction")
        counts["total_open"] += 1
        counts["incoming_open"] += direction in ("incoming", "mutual")
        counts["outgoing_open"] += direction == "outgoing"
        counts["suspected_done_open"] += bool(item.get("suspected_done"))
        if due_date:
            dated_open.append({**item, "due_date": due_date, "due_time": due_time})
        else:
            temp_open.append(item)

    temp_open.sort(key=lambda item: (
        item.get("priority") == "urgent", item.get("direction") != "outgoing",
        _event_time(item.get("last_event_at")),
    ), reverse=True)
    temp_done.sort(key=lambda item: _event_time(item.get("closed_at")), reverse=True)
    counts["dated_open"], counts["temp_open"] = len(dated_open), len(temp_open)
    return {
        "dated_open": dated_open, "dated_done": dated_done, "temp_open": temp_open,
        "temp_recent_done": temp_done[:max(0, recent_temp_done_limit)],
        "followup_alert_count": followup_alert_count, "counts": counts,
    }


def filter_radar_items(items, keyword="", direction_filter="全部"):
    keyword = keyword.strip().casefold()
    directions = {"待我办": ("incoming", "mutual"), "等回复": ("outgoing", "mutual")}
    allowed = directions.get(direction_filter)
    return [
        item for item in items
        if (allowed is None or item.get("direction") in allowed)
        and (direction_filter != "疑似可了结" or item.get("suspected_done"))
        and (not keyword or any(keyword in str(item.get(field) or "").casefold() for field in _SEARCH_FIELDS))
    ]


def _deadline_key(item):
    return str(item.get("due_date") or ""), str(item.get("due_time") or "")


def merge_main_list_entries(manual_records, radar_dated_entries, *, source_filter="全部"):
    manual = [{"kind": "manual", "record": record} for record in manual_records] if source_filter != "📡 钉钉" else []
    if source_filter == "手工待办":
        return manual
    dated = sorted(radar_dated_entries, key=lambda item: (
        item.get("status") != "done", *_deadline_key(item), _event_time(item.get("last_event_at")),
    ), reverse=True)
    radar_rows = [
        {"kind": "radar", "item": item, "due_date": item["due_date"], "due_time": item["due_time"]}
        for item in dated
    ]
    if not radar_rows:
        return manual

    def display_key(row):
        item = row["record"] if row["kind"] == "manual" else row["item"]
        return item.get("status") != "done", *_deadline_key(item)

    # Manual rows are already in this order in get_todos(view="list"). Merge
    # the two ordered streams so ties retain the original SQL display order.
    return list(merge(manual, radar_rows, key=display_key, reverse=True))


def to_calendar_radar_records(dated_items):
    return [
        {field: item.get(field) for field in _CALENDAR_FIELDS}
        for item in dated_items if item.get("due_date")
    ]
