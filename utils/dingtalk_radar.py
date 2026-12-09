"""Pure domain operations for the M38 private matter ledger."""

from collections import defaultdict
from copy import deepcopy
from datetime import date, datetime, time, timedelta, timezone
from difflib import SequenceMatcher
from hashlib import sha256
import json
from pathlib import Path
import re
import unicodedata
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

REPO_PATH = "data/dingtalk_radar.json"
STATUS_REPO_PATH = "data/dingtalk_radar_status.json"
ARCHIVE_DIR_PREFIX = "data/dingtalk_radar_archive"
MAX_DOCUMENT_BYTES = 900 * 1024
ROOT = Path(__file__).resolve().parents[1]
LOCAL_DIR = ROOT / ".local" / "dingtalk_radar"
CONFIG_PATH = ROOT / "config" / "dingtalk_radar_config.json"
SCHEMA_PATH = ROOT / "config" / "dingtalk_radar_extraction_schema.json"
try:
    SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")
except ZoneInfoNotFoundError:
    SHANGHAI_TZ = timezone(timedelta(hours=8))

DIRECTIONS = {"incoming", "outgoing", "mutual"}
PRIORITIES = {"normal", "urgent"}
SOURCES = {"direct", "group", "manual"}
SETTINGS = {"whitelist_groups": [], "blacklist_groups": [], "blacklist_senders": [], "reopen_on_followup": True}
MAX_HASHES = 6000
MAX_TIMELINE = 20
MAX_EVIDENCE = 12
TEXT_LIMITS = {
    "person": 40, "conversation_id": 512, "conversation_name": 160, "title": 60, "summary": 300,
    "timeline_note": 240, "evidence_quote": 200, "suspected_done_reason": 240, "user_note": 2000,
}
ERROR_CATEGORIES = {
    "config_error", "permission_error", "capture_error", "extraction_error", "validation_error",
    "network_error", "conflict", "uncertain", "not_found", "local_error",
}
ITEM_KEYS = set("""
id status direction priority person source_type conversation_id conversation_name title summary deadline
suspected_done suspected_done_reason reopened_by reopened_at reopen_reason reopen_source followup_alert
followup_alert_note possible_duplicate_of merged_into first_event_at last_event_at update_count
timeline_total_count user_note closed_at closed_by timeline evidence evidence_ids
""".split())


class RadarValidationError(ValueError):
    pass


class ExtractionValidationError(RadarValidationError):
    pass


def _require(condition):
    if not condition:
        raise RadarValidationError("雷达数据校验未通过。")


def parse_shanghai_time(value):
    try:
        if isinstance(value, datetime):
            dt = value
        elif type(value) in (int, float) or (isinstance(value, str) and re.fullmatch(r"-?\d{9,16}(\.\d+)?", value)):
            seconds = float(value)
            dt = datetime.fromtimestamp(seconds / 1000 if abs(seconds) >= 1e11 else seconds, timezone.utc)
        else:
            dt = datetime.fromisoformat(value)
        return dt.astimezone(SHANGHAI_TZ) if dt.tzinfo else dt.replace(tzinfo=SHANGHAI_TZ)
    except (ValueError, OverflowError, OSError, TypeError):
        raise RadarValidationError("雷达时间格式无效。") from None


def iso_time(value):
    return parse_shanghai_time(value).isoformat()


def format_list_all_time(dt):
    return parse_shanghai_time(dt).strftime("%Y-%m-%d %H:%M:%S")


def format_list_mentions_time(dt):
    return parse_shanghai_time(dt).isoformat(timespec="seconds")


def format_display_time(value, full=False):
    return parse_shanghai_time(value).strftime("%Y-%m-%d %H:%M" if full else "%m-%d %H:%M") if value else "—"


def load_config():
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def is_workday(value, config):
    day = parse_shanghai_time(value).date()
    calendar = config["workday_calendar"].get(str(day.year), {})
    day_key = day.isoformat()
    return day_key in calendar.get("makeup_workdays", ()) or (
        day.weekday() < 5 and day_key not in calendar.get("holidays", ())
    )


def collector_is_stale(status, now, config):
    now = parse_shanghai_time(now)
    schedule = config["schedule"]
    if not is_workday(now, config) or not time.fromisoformat(schedule["start"]) <= now.time() <= time.fromisoformat(schedule["end"]):
        return False
    last = (status or {}).get("last_success_at")
    anchor = parse_shanghai_time(last) if last else datetime.combine(
        now.date(), time.fromisoformat(schedule["start"]), SHANGHAI_TZ
    )
    return now - anchor > timedelta(minutes=config["stale_alert_minutes"])


def serialize(document):
    return json.dumps(document, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def fingerprint(item):
    return sha256(serialize(item).encode("utf-8")).hexdigest()


def _size(document):
    try:
        _require(len(serialize(document).encode("utf-8")) <= MAX_DOCUMENT_BYTES)
    except (ValueError, TypeError, UnicodeError):
        raise RadarValidationError("雷达文档超过容量或包含无效数据。") from None


def _keys(obj, keys):
    _require(type(obj) is dict and obj.keys() == keys)


def _string(value, limit=512, needed=False):
    _require(type(value) is str and len(value) <= limit and (not needed or bool(value.strip())))


def _nullable_text(value, limit=512):
    if value is not None:
        _string(value, limit, True)


def _timestamp(value, nullable=False):
    if value is None and nullable:
        return
    _string(value, 40, True)
    _require(bool(re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?\+08:00", value)))
    parse_shanghai_time(value)


def _deadline(value):
    if value is None:
        return
    _string(value, 40, True)
    if re.fullmatch(r"\d{4}-\d\d-\d\d", value):
        try:
            date.fromisoformat(value)
        except ValueError:
            raise RadarValidationError("截止日期无效。") from None
    else:
        _timestamp(value)


def _strings(values, count, limit=512):
    _require(type(values) is list and len(values) <= count)
    for value in values:
        _string(value, limit, True)
    _require(len(set(values)) == len(values))


def _integer(value, minimum=0):
    _require(type(value) is int and value >= minimum)


def _settings(settings):
    _keys(settings, SETTINGS.keys())
    for key in ("whitelist_groups", "blacklist_groups", "blacklist_senders"):
        _strings(settings[key], 1000)
    _require(type(settings["reopen_on_followup"]) is bool)


def _event(event):
    _keys(event, {"id", "at", "is_self"})
    _string(event["id"], needed=True)
    _timestamp(event["at"])
    _require(type(event["is_self"]) is bool)


def validate_item(item):
    _keys(item, ITEM_KEYS)
    _string(item["id"], needed=True)
    for field in ("status", "direction", "priority", "source_type"):
        _string(item[field], 20, True)
    _require(item["status"] in ("open", "done", "merged") and item["direction"] in DIRECTIONS
             and item["priority"] in PRIORITIES and item["source_type"] in SOURCES)
    for field in ("person", "conversation_id", "conversation_name", "title", "summary", "user_note"):
        _string(item[field], TEXT_LIMITS[field], field == "title")
    _deadline(item["deadline"])
    for field in ("suspected_done", "followup_alert"):
        _require(type(item[field]) is bool)
    for field in ("suspected_done_reason", "reopen_reason", "followup_alert_note"):
        _nullable_text(item[field], 240)
    for field in ("possible_duplicate_of", "merged_into"):
        _nullable_text(item[field])
        _require(item[field] != item["id"])
    for field in ("first_event_at", "last_event_at"):
        _timestamp(item[field])
    _require(parse_shanghai_time(item["first_event_at"]) <= parse_shanghai_time(item["last_event_at"]))
    for field in ("reopened_at", "closed_at"):
        _timestamp(item[field], nullable=True)
    _require(item["reopened_by"] in (None, "user", "collector") and item["closed_by"] in (None, "user"))
    _require((item["reopened_by"] is None) == (item["reopened_at"] is None))
    _require((item["closed_by"] is None) == (item["closed_at"] is None))
    if item["status"] != "open":
        _require(item["closed_at"] is not None)
    _require((item["status"] == "merged") == (item["merged_into"] is not None))
    _require(not item["followup_alert"] or (
        item["status"] == "done" and item["followup_alert_note"] is not None
    ))
    _integer(item["update_count"])
    _integer(item["timeline_total_count"])
    _require(type(item["timeline"]) is list and len(item["timeline"]) <= min(MAX_TIMELINE, item["timeline_total_count"]))
    for entry in item["timeline"]:
        _keys(entry, {"at", "note", "before_close"})
        _timestamp(entry["at"])
        _string(entry["note"], TEXT_LIMITS["timeline_note"], True)
        _require(type(entry["before_close"]) is bool)
    _strings(item["evidence_ids"], MAX_DOCUMENT_BYTES)
    ids = set(item["evidence_ids"])
    _require(type(item["evidence"]) is list and len(item["evidence"]) <= MAX_EVIDENCE)
    for entry in item["evidence"]:
        _keys(entry, {"quote", "events"})
        _string(entry["quote"], TEXT_LIMITS["evidence_quote"], True)
        _require(type(entry["events"]) is list and bool(entry["events"]))
        for event in entry["events"]:
            _event(event)
            _require(event["id"] in ids)
    source = item["reopen_source"]
    if source is not None:
        _event(source)
        _require(item["reopened_by"] == "collector" and source["id"] in ids and not source["is_self"])
    return item


def new_document(now=None):
    return {
        "schema_version": 1, "revision": 0, "updated_at": iso_time(now or datetime.now(SHANGHAI_TZ)),
        "watermark": None, "settings": deepcopy(SETTINGS), "active_groups": {}, "contact_cache": {},
        "processed_message_hashes": [], "items": [], "archived_tombstones": {},
    }


def validate_document(doc):
    _size(doc)
    _keys(doc, new_document().keys())
    _require(type(doc["schema_version"]) is int and doc["schema_version"] == 1)
    _integer(doc["revision"])
    _timestamp(doc["updated_at"])
    _timestamp(doc["watermark"], nullable=True)
    _settings(doc["settings"])
    _require(type(doc["active_groups"]) is dict and type(doc["contact_cache"]) is dict)
    for cid, entry in doc["active_groups"].items():
        _string(cid, needed=True)
        _keys(entry, {"name", "last_self_at"})
        _string(entry["name"], 160)
        _timestamp(entry["last_self_at"])
    for uid, name in doc["contact_cache"].items():
        _string(uid, needed=True)
        _string(name, 160, True)
    hashes = doc["processed_message_hashes"]
    _require(type(hashes) is list and len(hashes) <= MAX_HASHES)
    for entry in hashes:
        _keys(entry, {"h", "at"})
        _require(type(entry["h"]) is str and bool(re.fullmatch(r"[0-9a-f]{16}", entry["h"])))
        _timestamp(entry["at"])
    _require(len({entry["h"] for entry in hashes}) == len(hashes))
    _require(type(doc["items"]) is list and type(doc["archived_tombstones"]) is dict)
    items = {validate_item(item)["id"]: item for item in doc["items"]}
    _require(len(items) == len(doc["items"]) and not items.keys() & doc["archived_tombstones"].keys())
    ids = items.keys() | doc["archived_tombstones"].keys()
    for item in items.values():
        for ref in ("possible_duplicate_of", "merged_into"):
            _require(item[ref] is None or item[ref] in ids)
    for item_id, entry in doc["archived_tombstones"].items():
        _string(item_id, needed=True)
        _keys(entry, {"archived_month", "closed_at", "evidence_ids_count", "snapshot"})
        _require(valid_month(entry["archived_month"]))
        _timestamp(entry["closed_at"])
        _require(entry["archived_month"] == entry["closed_at"][:7])
        _integer(entry["evidence_ids_count"])
        _require(type(entry["snapshot"]) is str and bool(re.fullmatch(r"[0-9a-f]{64}", entry["snapshot"])))
    return doc


def validate_status_document(doc):
    _keys(doc, {"machine_id", "last_run_at", "last_success_at", "status", "consecutive_failures",
                "validation_failure_count", "last_watermark", "error_category"})
    _string(doc["machine_id"], 64, True)
    _require(bool(re.fullmatch(r"[a-zA-Z0-9_.-]+", doc["machine_id"])))
    _timestamp(doc["last_run_at"])
    for key in ("last_success_at", "last_watermark"):
        _timestamp(doc[key], nullable=True)
    _require(doc["status"] in ("ok", "error"))
    _integer(doc["consecutive_failures"])
    _integer(doc["validation_failure_count"])
    _require((doc["status"] == "ok" and doc["error_category"] is None and doc["consecutive_failures"] == 0)
             or (doc["status"] == "error" and doc["error_category"] in ERROR_CATEGORIES and doc["consecutive_failures"] > 0))
    return doc


def valid_month(month):
    return type(month) is str and bool(re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month))


def check_transition(before, after):
    if before is None:
        return
    _require(after["revision"] > before["revision"])
    old_watermark = before["watermark"]
    _require(not old_watermark or (
        after["watermark"] and parse_shanghai_time(after["watermark"]) >= parse_shanghai_time(old_watermark)
    ))
    old_items = {item["id"]: item for item in before["items"]}
    new_items = {item["id"]: item for item in after["items"]}
    tombstones = after["archived_tombstones"]
    _require((old_items.keys() | before["archived_tombstones"].keys()) <= (new_items.keys() | tombstones.keys()))
    for item_id, tombstone in before["archived_tombstones"].items():
        if item_id in tombstones:
            _require(tombstones[item_id] == tombstone)
        else:
            restored = new_items[item_id]
            _require(restored["status"] == "open" and restored["reopened_by"] == "user"
                     and restored["closed_at"] == tombstone["closed_at"]
                     and len(restored["evidence_ids"]) == tombstone["evidence_ids_count"])
    for item_id, previous in old_items.items():
        if item_id not in new_items:
            _require(previous["status"] in ("done", "merged") and not previous["followup_alert"]
                     and tombstones[item_id] == _tombstone(previous))
            continue
        item = new_items[item_id]
        old_ids = set(previous["evidence_ids"])
        _require(old_ids <= set(item["evidence_ids"]))
        # Evidence is an append-only sequence with a fixed hot window. Only a
        # suffix loss caused by appending genuinely new IDs can evict old excerpts.
        old_evidence = previous["evidence"]
        new_evidence = item["evidence"]
        if new_evidence != old_evidence:
            added = [entry for entry in new_evidence if entry not in old_evidence]
            fresh_ids = {event["id"] for entry in added for event in entry["events"]} - old_ids
            _require(len(added) <= len(fresh_ids)
                     and all(any(event["id"] not in old_ids for event in entry["events"]) for entry in added)
                     and (old_evidence + added)[-MAX_EVIDENCE:] == new_evidence)
        if previous["status"] == "done" and item["status"] == "open":
            _require(item["reopened_at"] is not None and item["reopened_at"] != previous["reopened_at"]
                     and parse_shanghai_time(item["reopened_at"]) >= parse_shanghai_time(previous["closed_at"]))
            if item["reopened_by"] != "user":
                source = item["reopen_source"]
                _require(item["reopened_by"] == "collector" and item["reopen_reason"] and source
                         and not source["is_self"] and source["id"] not in old_ids
                         and parse_shanghai_time(source["at"]) > parse_shanghai_time(previous["closed_at"]))
                matching = [event for entry in new_evidence for event in entry["events"] if event["id"] == source["id"]]
                _require(source in matching)


def _change(doc, now, mutate):
    new = deepcopy(doc)
    mutate(new)
    if new != doc:
        new["revision"] += 1
        new["updated_at"] = iso_time(now)
    return new


def _item(doc, item_id):
    for item in doc["items"]:
        if item["id"] == item_id:
            return item
    raise RadarValidationError("事项已变更，请刷新后重试。")


def _timeline(item, at, note, before_close=False):
    item["timeline"] = (item["timeline"] + [{"at": iso_time(at), "note": note, "before_close": before_close}])[-MAX_TIMELINE:]
    item["timeline_total_count"] += 1


def _restore(item, at, by, reason, source=None):
    if item["reopened_at"] and parse_shanghai_time(at) <= parse_shanghai_time(item["reopened_at"]):
        at = parse_shanghai_time(item["reopened_at"]) + timedelta(microseconds=1)
    item.update(status="open", reopened_by=by, reopened_at=iso_time(at), reopen_reason=reason,
                reopen_source=source, followup_alert=False, followup_alert_note=None)


def apply_user_close(doc, item_id, at, note="手动了结"):
    def update(new):
        item = _item(new, item_id)
        if item["status"] == "open":
            item.update(status="done", closed_by="user", closed_at=iso_time(at), followup_alert=False,
                        followup_alert_note=None)
            _timeline(item, at, note)
    return _change(doc, at, update)


def apply_user_restore(doc, item_id, at, archived_item=None):
    def update(new):
        if archived_item is not None and item_id in new["archived_tombstones"]:
            _require(_tombstone(archived_item) == new["archived_tombstones"][item_id])
            new["items"].append(deepcopy(archived_item))
            del new["archived_tombstones"][item_id]
        item = _item(new, item_id)
        if item["status"] == "done":
            _restore(item, at, "user", "手动恢复")
            _timeline(item, at, "手动恢复")
    return _change(doc, at, update)


def apply_user_merge(doc, source_id, target_id, at):
    def update(new):
        source, target = _item(new, source_id), _item(new, target_id)
        if source["status"] == "merged" and source["merged_into"] == target_id:
            return
        _require(source_id != target_id and source["status"] != "merged" and target["status"] == "open")
        known = set(target["evidence_ids"])
        additions = []
        for entry in source["evidence"]:
            fresh = [event for event in entry["events"] if event["id"] not in known]
            if fresh:
                additions.append(entry)
                known.update(event["id"] for event in fresh)
        target["evidence"] = (target["evidence"] + additions)[-MAX_EVIDENCE:]
        target["evidence_ids"] = list(dict.fromkeys(target["evidence_ids"] + source["evidence_ids"]))
        target["timeline"] = sorted(target["timeline"] + source["timeline"],
                                    key=lambda entry: parse_shanghai_time(entry["at"]))[-MAX_TIMELINE:]
        target["timeline_total_count"] += source["timeline_total_count"]
        target["first_event_at"] = iso_time(min(map(parse_shanghai_time, (target["first_event_at"], source["first_event_at"]))))
        target["last_event_at"] = iso_time(max(map(parse_shanghai_time, (target["last_event_at"], source["last_event_at"]))))
        target["update_count"] += source["update_count"]
        _timeline(target, at, "并入关联事项")
        source.update(status="merged", merged_into=target_id, closed_by="user", closed_at=iso_time(at),
                      followup_alert=False, followup_alert_note=None)
        _timeline(source, at, "已合并到关联事项")
    return _change(doc, at, update)


def apply_user_edit(doc, item_id, at, *, user_note=None, priority=None):
    def update(new):
        item = _item(new, item_id)
        if user_note is not None:
            _string(user_note, TEXT_LIMITS["user_note"])
            item["user_note"] = user_note
        if priority is not None:
            _require(priority in PRIORITIES)
            item["priority"] = priority
    return _change(doc, at, update)


def apply_user_settings(doc, settings, at):
    _settings(settings)
    return _change(doc, at, lambda new: new.update(settings=deepcopy(settings)))


def apply_user_dismiss_followup_alert(doc, item_id, at=None):
    def update(new):
        _item(new, item_id).update(followup_alert=False, followup_alert_note=None)
    return _change(doc, at or doc["updated_at"], update)


def _new_item(item_id, at, **fields):
    return dict(
        id=item_id, status="open", direction="incoming", priority="normal", person="", source_type="manual",
        conversation_id="", conversation_name="", title="", summary="", deadline=None, suspected_done=False,
        suspected_done_reason=None, reopened_by=None, reopened_at=None, reopen_reason=None, reopen_source=None,
        followup_alert=False, followup_alert_note=None, possible_duplicate_of=None, merged_into=None,
        first_event_at=iso_time(at), last_event_at=iso_time(at), update_count=0, timeline_total_count=0,
        user_note="", closed_at=None, closed_by=None, timeline=[], evidence=[], evidence_ids=[],
    ) | fields


def apply_user_create_manual(doc, at, *, item_id=None, title, person="", summary="", direction="incoming",
                             priority="normal", deadline=None, user_note=""):
    identity = item_id or fingerprint(["manual", iso_time(at), title, person, summary, direction,
                                       priority, deadline, user_note])[:32]
    item = _new_item(identity, at, title=title.strip(), person=person.strip(), summary=summary.strip(),
                     direction=direction, priority=priority, deadline=deadline, user_note=user_note)
    _timeline(item, at, "手工新建")
    validate_item(item)
    def update(new):
        if not any(existing["id"] == item["id"] for existing in new["items"]) and item["id"] not in new["archived_tombstones"]:
            new["items"].append(item)
    return _change(doc, at, update)


def normalize_for_quote_match(text):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text)).strip()


def _check_schema(value, schema):
    types = {"object": dict, "array": list, "string": str, "integer": int, "boolean": bool, "null": type(None)}
    accepted = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
    _require(type(value) in [types[key] for key in accepted])
    if "enum" in schema:
        _require(value in schema["enum"])
    if type(value) is dict:
        _keys(value, set(schema["required"]))
        for key, field in schema["properties"].items():
            _check_schema(value[key], field)
    if type(value) is list:
        for item in value:
            _check_schema(item, schema["items"])


def validate_extraction_result(result, allowed_message_map, allowed_matter_ids):
    try:
        _check_schema(result, json.loads(SCHEMA_PATH.read_text(encoding="utf-8")))
        _require(len(result["operations"]) <= 200 and 0 <= result["ignored_count"] <= len(allowed_message_map))
        _string(result["run_digest"], 300)
        for op in result["operations"]:
            for key, limit in TEXT_LIMITS.items():
                if key in op and op[key] is not None:
                    _string(op[key], limit, key in {"conversation_id", "title", "timeline_note", "evidence_quote"})
            if op["op"] == "create":
                _require(op["matter_ref"] is None)
            else:
                _require(op["matter_ref"] in allowed_matter_ids)
                if isinstance(allowed_matter_ids, dict):
                    _require(allowed_matter_ids[op["matter_ref"]] == op["conversation_id"])
            _deadline(op["deadline"])
            ids = op["source_message_ids"]
            _strings(ids, len(allowed_message_map))
            _require(bool(ids) and all(key in allowed_message_map for key in ids))
            sources = [allowed_message_map[key] for key in ids]
            _require(all(message["conversation_id"] == op["conversation_id"] for message in sources))
            texts = [normalize_for_quote_match(message["text"]) for message in sources]
            quote = normalize_for_quote_match(op["evidence_quote"])
            _require(bool(quote) and any(quote in text for text in [*texts, " ".join(texts), "".join(texts)]))
    except (ValueError, TypeError, KeyError, OSError):
        raise ExtractionValidationError("提炼结果未通过字段或证据校验。") from None
    return result


def message_hash(conversation_id, message_id):
    return fingerprint([conversation_id, message_id])[:16]


def _match_open(items, op):
    best, score = None, 0.0
    for item in items:
        if (item["status"], item["conversation_id"], normalize_for_quote_match(item["person"]).casefold()) != (
            "open", op["conversation_id"], normalize_for_quote_match(op["person"]).casefold()
        ):
            continue
        if set(op["source_message_ids"]) & set(item["evidence_ids"]):
            return item, 1.0
        ratios = [SequenceMatcher(None, a, b).ratio() for key in ("title", "summary")
                  if (a := normalize_for_quote_match(item[key])) and (b := normalize_for_quote_match(op[key]))]
        rating = max(ratios, default=0)
        if rating > score:
            best, score = item, rating
    return best, score


def _resolve_item(doc, op):
    item = next((item for item in doc["items"] if item["id"] == op["matter_ref"]), None)
    if op["op"] == "update":
        _require(item is not None and item["conversation_id"] == op["conversation_id"])
        seen = set()
        while item["status"] == "merged" and item["id"] not in seen:
            seen.add(item["id"])
            item = _item(doc, item["merged_into"])
        _require(item["status"] != "merged")
        return item, None
    match, score = _match_open(doc["items"], op)
    return (match, None) if score >= 0.78 else (None, match["id"] if score >= 0.55 else None)


def _apply_operation(doc, op, messages, now):
    item, duplicate = _resolve_item(doc, op)
    received = set(item["evidence_ids"]) if item else set()
    sources = [messages[key] for key in op["source_message_ids"] if messages[key]["id"] not in received]
    if not sources:
        return
    sources.sort(key=lambda row: parse_shanghai_time(row["at"]))
    first_at, last_at = sources[0]["at"], sources[-1]["at"]
    if item is None:
        uid = fingerprint([op["conversation_id"], sources[0]["id"], op["title"], op["person"]])[:32]
        if uid in doc["archived_tombstones"] or any(existing["id"] == uid for existing in doc["items"]):
            return
        item = _new_item(uid, first_at, direction=op["direction"], priority=op["priority"], person=op["person"],
                         source_type=sources[0]["source_type"], conversation_id=op["conversation_id"],
                         conversation_name=sources[0]["conversation_name"] or op["conversation_name"],
                         title=op["title"], possible_duplicate_of=duplicate)
        doc["items"].append(item)
    else:
        item["update_count"] += 1
    events = [{"id": row["id"], "at": iso_time(row["at"]), "is_self": row["is_self"]} for row in sources]
    closed = parse_shanghai_time(item["closed_at"]) if item["status"] == "done" else None
    early = [event for event in events if closed and parse_shanghai_time(event["at"]) <= closed]
    later = [event for event in events if event not in early]
    if early:
        _timeline(item, early[-1]["at"], op["timeline_note"], True)
    if later:
        _timeline(item, later[-1]["at"], op["timeline_note"])
    if closed and op["action_required"]:
        qualifying = [event for event in later if not event["is_self"]]
        if qualifying and doc["settings"]["reopen_on_followup"]:
            _restore(item, now, "collector", op["timeline_note"], qualifying[-1])
        elif qualifying:
            item.update(followup_alert=True, followup_alert_note=op["timeline_note"])
    # A closed item preserves the user's resolved state and the closed summary.
    if not closed or item["status"] == "open":
        item.update(summary=op["summary"], deadline=op["deadline"], suspected_done=op["suspected_done"],
                    suspected_done_reason=op["suspected_done_reason"])
    item["first_event_at"] = iso_time(min(map(parse_shanghai_time, (item["first_event_at"], first_at))))
    item["last_event_at"] = iso_time(max(map(parse_shanghai_time, (item["last_event_at"], last_at))))
    item["evidence_ids"].extend(event["id"] for event in events)
    item["evidence"] = (item["evidence"] + [{"quote": op["evidence_quote"], "events": events}])[-MAX_EVIDENCE:]


def apply_extraction(doc, extraction_result, batch_messages, new_watermark, processed_entries,
                     active_groups_updates, contact_updates, now, active_group_ttl_hours=72):
    messages = batch_messages if isinstance(batch_messages, dict) else {
        message["id"]: message for message in batch_messages
    }
    def update(new):
        hashed = {entry["h"]: entry for entry in new["processed_message_hashes"]}
        for op in extraction_result["operations"]:
            # If another collector already committed the entire batch, no
            # extraction operation may run again against newer user state.
            if all(message_hash(messages[key]["conversation_id"], messages[key]["id"]) in hashed
                   for key in op["source_message_ids"]):
                continue
            _apply_operation(new, op, messages, now)
        age = parse_shanghai_time(now) - timedelta(hours=48)
        for entry in processed_entries:
            hashed.setdefault(entry["h"], entry)
        new["processed_message_hashes"] = sorted(
            (entry for entry in hashed.values() if parse_shanghai_time(entry["at"]) >= age),
            key=lambda entry: (parse_shanghai_time(entry["at"]), entry["h"]),
        )[-MAX_HASHES:]
        for cid, update in active_groups_updates.items():
            old = new["active_groups"].get(cid)
            if not old or parse_shanghai_time(update["last_self_at"]) > parse_shanghai_time(old["last_self_at"]):
                new["active_groups"][cid] = deepcopy(update)
        cutoff = parse_shanghai_time(now) - timedelta(hours=active_group_ttl_hours)
        new["active_groups"] = {
            cid: entry for cid, entry in new["active_groups"].items()
            if parse_shanghai_time(entry["last_self_at"]) >= cutoff
        }
        for uid, name in contact_updates.items():
            new["contact_cache"].setdefault(uid, name)
        if new_watermark and (not new["watermark"] or parse_shanghai_time(new_watermark) > parse_shanghai_time(new["watermark"])):
            new["watermark"] = iso_time(new_watermark)
    return _change(doc, now, update)


def _tombstone(item):
    return {"archived_month": item["closed_at"][:7], "closed_at": item["closed_at"],
            "evidence_ids_count": len(item["evidence_ids"]), "snapshot": fingerprint(item)}


def plan_monthly_archive(doc, now, archive_after_days=45):
    cutoff = parse_shanghai_time(now) - timedelta(days=archive_after_days)
    months = defaultdict(list)
    for item in doc["items"]:
        if (item["status"] in ("done", "merged") and not item["followup_alert"]
                and parse_shanghai_time(item["closed_at"]) < cutoff):
            months[item["closed_at"][:7]].append(deepcopy(item))
    archived = {item["id"]: _tombstone(item) for rows in months.values() for item in rows}

    def transform(latest):
        def update(new):
            for item in new["items"]:
                if item["id"] in archived:
                    _require(_tombstone(item) == archived[item["id"]])
                    new["archived_tombstones"][item["id"]] = archived[item["id"]]
            new["items"] = [item for item in new["items"] if item["id"] not in archived]
        return _change(latest, now, update)

    return dict(months), transform
