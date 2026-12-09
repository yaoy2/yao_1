"""M39 PUBG warehouse: notes, expiring G-Coin, crate/decompose log and weapon inventory."""

from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
import hashlib
from io import BytesIO
import json
import re
import uuid


# Streamlit Cloud can rerun an updated page while its worker still imports the previous module.
VAULT_VERSION = 2
REPO_PATH = "data/pubg_vault.json"
SHOT_DIR = "data/pubg_vault/shots"
SHOT_PATTERN = re.compile(r"data/pubg_vault/shots/[a-f0-9]{32}\.(png|jpg|webp)")
MAX_DOCUMENT_BYTES = 900_000
# The Contents API only inlines file bodies up to 1 MB, so keep every stored image below that.
MAX_SHOT_BYTES = 900_000
MAX_UPLOAD_BYTES = 30 * 1024 * 1024
MAX_SHOTS = 12
MAX_ITEMS = 60
MAX_TEXT = 4_000
MAX_NAME = 60
BEIJING = timezone(timedelta(hours=8))

EVENT_KINDS = ("开到", "分解")
WEAPON_STATUSES = ("持有", "已分解")
GCOIN_STATUSES = ("有效", "已用完")
DEFAULT_MAX_LEVEL = 10
# The game shows G-Coin time left in whole days; ">30 days" is shown as "31+天" without a date.
EXPIRY_CHOICES = ("7天", "15天", "30天", "31+天", "其他天数")
OPEN_ENDED_DAYS = 31
# Both dated G-Coin batches in the game list expire at 08:00 Beijing time (00:00 UTC).
GAME_EXPIRY_HOUR = 8

NOTE_FIELDS = ("id", "at", "title", "content", "shots", "created_at", "updated_at")
GCOIN_FIELDS = ("id", "amount", "expires_at", "open_ended", "note", "status", "created_at", "updated_at")
EVENT_FIELDS = ("id", "kind", "date", "items", "note", "shots", "created_at", "updated_at")
ITEM_FIELDS = ("skin", "gun", "level", "weapon_id")
WEAPON_FIELDS = ("id", "skin", "gun", "level", "max_level", "status", "obtained_on", "decomposed_on",
                 "note", "created_at", "updated_at")
DOCUMENT_FIELDS = ("schema_version", "revision", "updated_at", "notes", "gcoins", "events", "weapons")


def now():
    return datetime.now(BEIJING).isoformat(timespec="seconds")


def today():
    return datetime.now(BEIJING).date()


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def new_id():
    return uuid.uuid4().hex


def empty_document():
    return {"schema_version": 1, "revision": 0, "updated_at": now(),
            "notes": [], "gcoins": [], "events": [], "weapons": []}


def serialize(document):
    return json.dumps(document, ensure_ascii=False, indent=2) + "\n"


# ---------- validation ----------

def _check_iso(value, label):
    try:
        moment = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValueError(f"{label}格式无效。") from None
    _require(moment.tzinfo is not None, f"{label}缺少时区。")


def _check_day(value, label, optional=False):
    if optional and value is None:
        return
    _require(type(value) is str and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) is not None, f"{label}格式无效。")
    try:
        date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{label}不是有效日期。") from None


def _check_minute(value, label, optional=False):
    if optional and value is None:
        return
    _require(type(value) is str and re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}", value) is not None,
             f"{label}格式无效。")
    try:
        datetime.strptime(value, "%Y-%m-%d %H:%M")
    except ValueError:
        raise ValueError(f"{label}不是有效时间。") from None


def _check_text(value, label, limit=MAX_TEXT, required=False):
    _require(type(value) is str and len(value) <= limit, f"{label}过长或格式无效。")
    if required:
        _require(bool(value.strip()), f"{label}不能为空。")


def _check_level(value, label):
    _require(value is None or type(value) is int and 0 <= value <= 99, f"{label}无效。")


def _check_shots(shots):
    _require(type(shots) is list and len(shots) <= MAX_SHOTS, f"每条记录最多 {MAX_SHOTS} 张截图。")
    for path in shots:
        _require(type(path) is str and SHOT_PATTERN.fullmatch(path) is not None, "截图路径无效。")
    _require(len(shots) == len(set(shots)), "截图重复。")


def _check_record(record, fields, label):
    _require(type(record) is dict and set(record) == set(fields), f"{label}字段不完整或版本不兼容。")
    _require(type(record["id"]) is str and re.fullmatch(r"[a-f0-9]{32}", record["id"]) is not None,
             f"{label}编号无效。")
    _check_iso(record["created_at"], f"{label}创建时间")
    _check_iso(record["updated_at"], f"{label}更新时间")


def validate_note(note):
    _check_record(note, NOTE_FIELDS, "记事")
    _check_minute(note["at"], "记事时间")
    _check_text(note["title"], "记事标题", MAX_NAME * 2)
    _check_text(note["content"], "记事内容")
    _require(bool(note["title"].strip() or note["content"].strip() or note["shots"]), "记事需要标题、内容或截图。")
    _check_shots(note["shots"])
    return note


def validate_gcoin(entry):
    _check_record(entry, GCOIN_FIELDS, "G币")
    _require(type(entry["amount"]) is int and 1 <= entry["amount"] <= 10_000_000, "G币数量无效。")
    _check_minute(entry["expires_at"], "G币到期时间", optional=True)
    _require(type(entry["open_ended"]) is bool, "G币到期标记无效。")
    _require(not entry["open_ended"] or entry["expires_at"] is not None, "31+天的 G币需要最早到期时间。")
    _check_text(entry["note"], "G币备注")
    _require(entry["status"] in GCOIN_STATUSES, "G币状态无效。")
    return entry


def validate_item(item):
    _require(type(item) is dict and set(item) == set(ITEM_FIELDS), "武器条目字段不完整。")
    _check_text(item["skin"], "皮肤名称", MAX_NAME, required=True)
    _check_text(item["gun"], "枪械", MAX_NAME)
    _check_level(item["level"], "武器等级")
    weapon_id = item["weapon_id"]
    _require(weapon_id is None or type(weapon_id) is str and re.fullmatch(r"[a-f0-9]{32}", weapon_id) is not None,
             "武器关联编号无效。")
    return item


def validate_event(event):
    _check_record(event, EVENT_FIELDS, "开箱/分解记录")
    _require(event["kind"] in EVENT_KINDS, "记录类型无效。")
    _check_day(event["date"], "记录日期")
    _require(type(event["items"]) is list and 1 <= len(event["items"]) <= MAX_ITEMS,
             f"每条记录需要 1 至 {MAX_ITEMS} 把武器。")
    for item in event["items"]:
        validate_item(item)
    _check_text(event["note"], "记录备注")
    _check_shots(event["shots"])
    return event


def validate_weapon(weapon):
    _check_record(weapon, WEAPON_FIELDS, "武器")
    _check_text(weapon["skin"], "皮肤名称", MAX_NAME, required=True)
    _check_text(weapon["gun"], "枪械", MAX_NAME)
    _check_level(weapon["level"], "武器等级")
    _check_level(weapon["max_level"], "满级")
    if weapon["level"] is not None and weapon["max_level"] is not None:
        _require(weapon["level"] <= weapon["max_level"], "当前等级不能高于满级。")
    _require(weapon["status"] in WEAPON_STATUSES, "武器状态无效。")
    _check_day(weapon["obtained_on"], "开到日期", optional=True)
    _check_day(weapon["decomposed_on"], "分解日期", optional=True)
    _require((weapon["status"] == "已分解") == (weapon["decomposed_on"] is not None),
             "已分解的武器需要分解日期，持有中的武器不应有分解日期。")
    _check_text(weapon["note"], "武器备注")
    return weapon


def validate_document(document):
    _require(type(document) is dict and set(document) == set(DOCUMENT_FIELDS), "PUBG 仓库账本结构无效。")
    _require(type(document["schema_version"]) is int and document["schema_version"] == 1, "账本版本不兼容。")
    _require(type(document["revision"]) is int and document["revision"] >= 0, "账本修订号无效。")
    _check_iso(document["updated_at"], "账本更新时间")
    ids = []
    for name, check in (("notes", validate_note), ("gcoins", validate_gcoin),
                        ("events", validate_event), ("weapons", validate_weapon)):
        _require(type(document[name]) is list, "账本列表无效。")
        ids.extend(check(record)["id"] for record in document[name])
    _require(len(ids) == len(set(ids)), "记录编号重复。")
    # An event may keep a link to an inventory row that was later deleted; the history line stays readable.
    _require(len(serialize(document).encode("utf-8")) <= MAX_DOCUMENT_BYTES, "账本超出容量。")
    return document


def upgrade_document(document):
    """Convert first-release G-Coin rows (with a source field) to the current layout in place."""
    if type(document) is dict and type(document.get("gcoins")) is list:
        for entry in document["gcoins"]:
            if type(entry) is dict and "source" in entry and "open_ended" not in entry:
                source = entry.pop("source")
                note = entry.get("note")
                if type(source) is str and source.strip() and type(note) is str:
                    entry["note"] = source.strip() + (f"；{note}" if note else "")
                entry["open_ended"] = False
    return document


def check_transition(before, after):
    if before is None:
        _require(after["revision"] >= 1, "新账本修订号无效。")
        return
    _require(after["revision"] == before["revision"] + 1, "账本修订号未按顺序递增，未覆盖。")


def shot_paths(document):
    paths = set()
    for name in ("notes", "events"):
        for record in document[name]:
            paths.update(record["shots"])
    return paths


# ---------- parsing ----------

_LEVEL_PATTERNS = (
    re.compile(r"(?i)\bLv\.?\s*(\d{1,2})\b"),
    re.compile(r"(\d{1,2})\s*/\s*(\d{1,2})\s*级"),
    re.compile(r"(\d{1,2})\s*级"),
)
_SPACED_SEPARATOR = re.compile(r"\s+[-－—–]\s+")
_DASH_SEPARATOR = re.compile(r"[－—–]")


def parse_weapon_line(text):
    """Read a game label such as "粉梦长眠 - 德拉贡诺夫 Lv.1" or "9/10级 宇宙之力 - KAR98K"."""
    line = " ".join(str(text).split())
    level = max_level = None
    for pattern in _LEVEL_PATTERNS:
        match = pattern.search(line)
        if match:
            level = int(match.group(1))
            if pattern.groups == 2:
                max_level = int(match.group(2))
            line = (line[:match.start()] + " " + line[match.end():]).strip(" ,，、()（）")
            break
    line = " ".join(line.split())
    for separator in (_SPACED_SEPARATOR, _DASH_SEPARATOR):
        parts = separator.split(line, maxsplit=1)
        if len(parts) == 2:
            break
    else:
        # Gun names such as SCAR-L or DP-28 contain hyphens, so only the first one separates the skin.
        parts = line.split("-", 1) if "-" in line else [line, ""]
    skin, gun = (part.strip(" -") for part in parts)
    _require(bool(skin), f"没有读到皮肤名称：{text}")
    _require(len(skin) <= MAX_NAME and len(gun) <= MAX_NAME, f"名称过长：{text}")
    if level is not None and max_level is not None:
        _require(level <= max_level, f"等级高于满级：{text}")
    return {"skin": skin, "gun": gun, "level": level, "max_level": max_level}


def parse_weapon_lines(text):
    lines = [line for line in str(text).splitlines() if line.strip()]
    _require(len(lines) <= MAX_ITEMS, f"一次最多登记 {MAX_ITEMS} 把武器。")
    return [parse_weapon_line(line) for line in lines]


def weapon_label(record):
    name = record["skin"] + (f" - {record['gun']}" if record["gun"] else "")
    level = record.get("level")
    if level is None:
        return name
    max_level = record.get("max_level")
    return name + (f"（{level}/{max_level}级）" if max_level else f"（Lv.{level}）")


# ---------- edits ----------

def _commit(document, at=None):
    result = deepcopy(document)
    result["revision"] = document["revision"] + 1
    result["updated_at"] = at or now()
    return result


def _find(records, record_id, label):
    for record in records:
        if record["id"] == record_id:
            return record
    raise ValueError(f"没有找到这条{label}，可能已被其他设备修改，请刷新。")


def _finish(document):
    return validate_document(document)


def add_note(document, at_minute, title, content, shots, at=None):
    result = _commit(document, at)
    stamp = result["updated_at"]
    result["notes"].append({"id": new_id(), "at": at_minute, "title": title.strip(), "content": content.strip(),
                            "shots": list(shots), "created_at": stamp, "updated_at": stamp})
    return _finish(result)


def update_note(document, note_id, at=None, **changes):
    result = _commit(document, at)
    note = _find(result["notes"], note_id, "记事")
    _require(set(changes) <= {"at", "title", "content", "shots"}, "记事修改字段无效。")
    note.update({key: value.strip() if isinstance(value, str) and key != "at" else value
                 for key, value in changes.items()})
    note["updated_at"] = result["updated_at"]
    return _finish(result)


def delete_record(document, collection, record_id, at=None):
    _require(collection in ("notes", "gcoins", "events", "weapons"), "删除对象无效。")
    result = _commit(document, at)
    before = len(result[collection])
    result[collection] = [record for record in result[collection] if record["id"] != record_id]
    _require(len(result[collection]) == before - 1, "没有找到要删除的记录，请刷新。")
    return _finish(result)


def expiry_from_days(days, moment, open_ended=False):
    """Turn the game's "N天" into the 08:00 expiry it implies; "31+天" keeps the earliest possible one."""
    _require(type(days) is int and 0 <= days <= 3650, "剩余天数无效。")
    _require(moment.tzinfo is not None, "登记时间缺少时区。")
    # The game rounds time left down to whole days, so the expiry is the first 08:00 at or after now + N days.
    target = moment.astimezone(BEIJING) + timedelta(days=days)
    expiry = target.replace(hour=GAME_EXPIRY_HOUR, minute=0, second=0, microsecond=0)
    if expiry < target:
        expiry += timedelta(days=1)
    return {"expires_at": expiry.strftime("%Y-%m-%d %H:%M"), "open_ended": open_ended}


def expiry_from_choice(choice, moment, custom_days=None):
    _require(choice in EXPIRY_CHOICES, "剩余时间选项无效。")
    if choice == "31+天":
        return expiry_from_days(OPEN_ENDED_DAYS, moment, open_ended=True)
    if choice == "其他天数":
        _require(custom_days is not None, "请填写剩余天数。")
        return expiry_from_days(int(custom_days), moment)
    return expiry_from_days(int(choice.removesuffix("天")), moment)


def add_gcoin(document, amount, expires_at, open_ended=False, note="", at=None):
    result = _commit(document, at)
    stamp = result["updated_at"]
    result["gcoins"].append({"id": new_id(), "amount": amount, "expires_at": expires_at, "open_ended": open_ended,
                             "note": note.strip(), "status": "有效", "created_at": stamp, "updated_at": stamp})
    return _finish(result)


def update_gcoin(document, gcoin_id, at=None, **changes):
    _require(set(changes) <= {"amount", "expires_at", "open_ended", "note", "status"}, "G币修改字段无效。")
    result = _commit(document, at)
    entry = _find(result["gcoins"], gcoin_id, "G币")
    entry.update({key: value.strip() if key == "note" else value for key, value in changes.items()})
    entry["updated_at"] = result["updated_at"]
    return _finish(result)


def _weapon(skin, gun, level, max_level, status, obtained_on, decomposed_on, note, stamp):
    return {"id": new_id(), "skin": skin, "gun": gun, "level": level, "max_level": max_level, "status": status,
            "obtained_on": obtained_on, "decomposed_on": decomposed_on, "note": note.strip(),
            "created_at": stamp, "updated_at": stamp}


def add_weapons(document, parsed, note="", obtained_on=None, default_max=DEFAULT_MAX_LEVEL, at=None):
    _require(parsed, "请至少填写一把武器。")
    result = _commit(document, at)
    stamp = result["updated_at"]
    for item in parsed:
        result["weapons"].append(_weapon(item["skin"], item["gun"], item["level"],
                                         item.get("max_level") or default_max, "持有",
                                         obtained_on, None, note, stamp))
    return _finish(result)


def update_weapon(document, weapon_id, at=None, **changes):
    _require(set(changes) <= {"skin", "gun", "level", "max_level", "status", "obtained_on", "decomposed_on", "note"},
             "武器修改字段无效。")
    result = _commit(document, at)
    weapon = _find(result["weapons"], weapon_id, "武器")
    weapon.update({key: value.strip() if key in ("skin", "gun", "note") else value for key, value in changes.items()})
    if weapon["status"] == "持有":
        weapon["decomposed_on"] = None
    elif weapon["decomposed_on"] is None:
        weapon["decomposed_on"] = today().isoformat()
    weapon["updated_at"] = result["updated_at"]
    return _finish(result)


def record_obtained(document, day, parsed, note="", shots=(), add_to_inventory=True,
                    default_max=DEFAULT_MAX_LEVEL, at=None):
    _require(parsed, "请填写开到的武器。")
    result = _commit(document, at)
    stamp = result["updated_at"]
    items = []
    for entry in parsed:
        weapon_id = None
        if add_to_inventory:
            weapon = _weapon(entry["skin"], entry["gun"], entry["level"], entry.get("max_level") or default_max,
                             "持有", day, None, "", stamp)
            result["weapons"].append(weapon)
            weapon_id = weapon["id"]
        items.append({"skin": entry["skin"], "gun": entry["gun"], "level": entry["level"], "weapon_id": weapon_id})
    result["events"].append({"id": new_id(), "kind": "开到", "date": day, "items": items, "note": note.strip(),
                             "shots": list(shots), "created_at": stamp, "updated_at": stamp})
    return _finish(result)


def record_decomposed(document, day, weapon_ids=(), parsed=(), note="", shots=(), at=None):
    _require(weapon_ids or parsed, "请选择或填写分解的武器。")
    _require(len(set(weapon_ids)) == len(weapon_ids), "分解武器重复。")
    result = _commit(document, at)
    stamp = result["updated_at"]
    items = []
    for weapon_id in weapon_ids:
        weapon = _find(result["weapons"], weapon_id, "武器")
        _require(weapon["status"] == "持有", f"{weapon_label(weapon)} 已经分解过，请刷新。")
        weapon.update(status="已分解", decomposed_on=day, updated_at=stamp)
        items.append({"skin": weapon["skin"], "gun": weapon["gun"], "level": weapon["level"], "weapon_id": weapon_id})
    for entry in parsed:
        items.append({"skin": entry["skin"], "gun": entry["gun"], "level": entry["level"], "weapon_id": None})
    result["events"].append({"id": new_id(), "kind": "分解", "date": day, "items": items, "note": note.strip(),
                             "shots": list(shots), "created_at": stamp, "updated_at": stamp})
    return _finish(result)


# ---------- views ----------

def _expiry_moment(entry):
    return datetime.strptime(entry["expires_at"], "%Y-%m-%d %H:%M").replace(tzinfo=BEIJING)


def remaining_label(entry, moment):
    if entry["expires_at"] is None:
        return "不过期"
    left = _expiry_moment(entry) - moment
    plus = "+" if entry["open_ended"] else ""
    if left.total_seconds() <= 0:
        return "到期待核对" if entry["open_ended"] else "已过期"
    if left < timedelta(days=1):
        hours = max(1, int(left.total_seconds() // 3600))
        return f"剩 {hours}{plus} 小时"
    return f"剩 {left.days}{plus} 天"


def registered_label(entry):
    return datetime.fromisoformat(entry["created_at"]).astimezone(BEIJING).strftime("%m-%d %H:%M")


def urgency(entry, moment):
    """red within 3 days, orange within 7 days, green otherwise; gray when not countable."""
    if entry["status"] != "有效":
        return "gray"
    if entry["expires_at"] is None:
        return "blue"
    left = _expiry_moment(entry) - moment
    if left.total_seconds() <= 0:
        return "orange" if entry["open_ended"] else "gray"
    if left <= timedelta(days=3):
        return "red"
    if left <= timedelta(days=7):
        return "orange"
    return "green"


def is_live(entry, moment):
    return entry["status"] == "有效" and (entry["expires_at"] is None or entry["open_ended"]
                                          or _expiry_moment(entry) > moment)


def sorted_gcoins(document, moment):
    """Live coins first, soonest expiry on top and never-expiring last; then expired and used ones."""
    live = [entry for entry in document["gcoins"] if is_live(entry, moment)]
    live.sort(key=lambda entry: (entry["expires_at"] is None, entry["expires_at"] or "", entry["created_at"]))
    closed = [entry for entry in document["gcoins"] if not is_live(entry, moment)]
    closed.sort(key=lambda entry: (entry["expires_at"] or "9999", entry["created_at"]), reverse=True)
    return live, closed


def gcoin_summary(document, moment, within_days=7):
    live, _closed = sorted_gcoins(document, moment)
    limit = moment + timedelta(days=within_days)
    soon = [entry for entry in live if entry["expires_at"] is not None and _expiry_moment(entry) <= limit]
    return {"total": sum(entry["amount"] for entry in live), "soon_total": sum(entry["amount"] for entry in soon),
            "next": live[0] if live and live[0]["expires_at"] is not None else None}


def held_weapons(document):
    held = [weapon for weapon in document["weapons"] if weapon["status"] == "持有"]
    return sorted(held, key=lambda weapon: (-(weapon["level"] or 0), weapon["gun"], weapon["skin"]))


def decomposed_weapons(document):
    gone = [weapon for weapon in document["weapons"] if weapon["status"] == "已分解"]
    return sorted(gone, key=lambda weapon: (weapon["decomposed_on"] or "", weapon["updated_at"]), reverse=True)


def sorted_events(document, kind=None):
    events = [event for event in document["events"] if kind is None or event["kind"] == kind]
    return sorted(events, key=lambda event: (event["date"], event["created_at"]), reverse=True)


def sorted_notes(document, query=""):
    words = query.casefold().split()
    notes = [note for note in document["notes"]
             if all(word in (note["title"] + "\n" + note["content"]).casefold() for word in words)]
    return sorted(notes, key=lambda note: (note["at"], note["created_at"]), reverse=True)


# ---------- screenshots ----------

def prepare_shot(data):
    """Return (bytes, extension) for an uploaded screenshot, re-encoding only when it is too large."""
    from PIL import Image, UnidentifiedImageError

    _require(type(data) is bytes and 0 < len(data) <= MAX_UPLOAD_BYTES, "截图为空或超过 30 MB。")
    try:
        with Image.open(BytesIO(data)) as probe:
            probe.verify()
        image = Image.open(BytesIO(data))
        image.load()
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError):
        raise ValueError("这个文件不是可读取的图片。") from None
    kind = {"PNG": "png", "JPEG": "jpg", "WEBP": "webp"}.get(image.format)
    if kind and len(data) <= MAX_SHOT_BYTES:
        return data, kind
    image = image.convert("RGB")
    longest = 2400
    quality = 88
    while True:
        frame = image.copy()
        frame.thumbnail((longest, longest))
        buffer = BytesIO()
        frame.save(buffer, "JPEG", quality=quality, optimize=True)
        encoded = buffer.getvalue()
        if len(encoded) <= MAX_SHOT_BYTES:
            return encoded, "jpg"
        _require(longest > 400, "截图压缩后仍然过大。")
        if quality > 70:
            quality -= 8
        else:
            longest = int(longest * 0.8)


def shot_path(data, extension):
    _require(extension in ("png", "jpg", "webp"), "截图格式无效。")
    return f"{SHOT_DIR}/{hashlib.sha256(data).hexdigest()[:32]}.{extension}"


def shot_matches(path, data):
    return SHOT_PATTERN.fullmatch(path) is not None and \
        hashlib.sha256(data).hexdigest()[:32] == path.rsplit("/", 1)[1].split(".", 1)[0]
