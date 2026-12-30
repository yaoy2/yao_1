"""M40 收件进度台账：只记谁交没交，不记材料内容。真实名单只在私有仓库。"""

from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
import json
import re

LEDGER_VERSION = 9
SCHEMA_VERSION = 1
REPO_PATH = "data/collection_ledger.json"
MAX_DOCUMENT_BYTES = 900_000
BEIJING = timezone(timedelta(hours=8))

DONE, MISSING, CHECK, EXEMPT = "已交", "暂未查到", "待核", "免交"
STATUSES = (DONE, MISSING, CHECK, EXEMPT)
CYCLES = {"weekly": "每周", "monthly": "每月", "once": "临时"}
CHANNELS = ("钉钉", "邮箱", "本地")
CONFIRMED = "用户确认"
FINISHED_BY_USER = "你在工作台点了收完"
STATES = ("open", "done", "closed")
STALE_HOURS = 26
# 沿用已有的交件方式字段，兼容仍在读取第一版台账的客户端。
TRACK_ONLY = "仅跟踪，不催办"

_ITEM_KEYS = {"id", "title", "cycle", "period", "start", "deadline", "channels", "how", "rules",
              "state", "checked_at", "check_note", "targets"}
_TARGET_KEYS = {"name", "unit", "part", "deadline", "status", "at", "source", "note"}
_TEMPLATE_KEYS = {"id", "title", "cycle", "channels", "how", "rules", "targets", "calendar"}
# 后加的字段，旧台账里可能没有。notice 是通知出处，due 接在日期后面显示，如“下班前”。
# official_ 开头的是学校通知要求的报送时间、要交的材料、命名格式和收件人，与学院内部收件时间分开记。
_ADDED_KEYS = {"notice", "due", "official_due", "official_needs", "official_naming", "official_to"}
_EDITABLE = {"title", "period", "deadline", "due", "notice", "how", "rules",
             "official_due", "official_needs", "official_naming", "official_to"}
# 手机号、身份证号、银行卡号都是长数字串，不允许进入台账。
_LONG_NUMBER = re.compile(r"\d(?:[ -]?\d){10,}")


def now():
    return datetime.now(BEIJING).isoformat(timespec="seconds")


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _text(value, label, limit, required=False):
    _require(type(value) is str and len(value) <= limit and "\x00" not in value, f"{label}无效。")
    _require(value.strip() or not required, f"{label}不能为空。")
    _require(not _LONG_NUMBER.search(value), f"{label}里有长数字，可能是证件号或电话，不能写入台账。")


def _day(value, label):
    try:
        _require(date.fromisoformat(value).isoformat() == value, f"{label}无效。")
    except (TypeError, ValueError):
        raise ValueError(f"{label}无效。") from None


def _moment(value, label):
    try:
        _require(datetime.fromisoformat(value).utcoffset() is not None, f"{label}要带时区。")
    except (TypeError, ValueError):
        raise ValueError(f"{label}无效。") from None


def empty_document():
    return {"schema_version": SCHEMA_VERSION, "revision": 0, "updated_at": now(), "templates": [], "items": []}


def new_target(name, unit, part="", deadline="", status=MISSING, at="", source="", note=""):
    return {"name": name, "unit": unit, "part": part, "deadline": deadline,
            "status": status, "at": at, "source": source, "note": note}


def _validate_target(target):
    _require(type(target) is dict and set(target) == _TARGET_KEYS, "应交对象格式无效。")
    _text(target["name"], "姓名", 40, True)
    _text(target["unit"], "单位", 40, True)
    _text(target["part"], "材料名", 40)
    _text(target["source"], "来源", 20)
    _text(target["note"], "说明", 200)
    _require(target["status"] in STATUSES, "交件状态无效。")
    if target["deadline"]:
        _day(target["deadline"], "截止日期")
    if target["at"]:
        _moment(target["at"], "交件时间")


def _keys_fit(entry, required):
    """缺字段才算格式不对。以后新加的字段照常读取并原样保留，免得还没更新的页面整页读不出。"""
    if type(entry) is not dict or not required <= set(entry):
        return False
    for key in set(entry) - required - _ADDED_KEYS:
        _text(json.dumps(entry[key], ensure_ascii=False), "新字段", 2000)
    return True


def _validate_common(entry, label):
    _text(entry["id"], f"{label}编号", 60, True)
    _text(entry["title"], "标题", 80, True)
    _require(entry["cycle"] in CYCLES, "周期无效。")
    _require(type(entry["channels"]) is list and entry["channels"]
             and set(entry["channels"]) <= set(CHANNELS), "查收渠道无效。")
    _text(entry["how"], "交件方式", 80)
    _text(entry.get("notice", ""), "通知出处", 120)
    _text(entry.get("due", ""), "收件时点", 20)
    _text(entry.get("official_due", ""), "官方报送时间", 40)
    _text(entry.get("official_needs", ""), "学校要的材料", 120)
    _text(entry.get("official_naming", ""), "学校要求的命名", 160)
    receivers = entry.get("official_to", [])
    _require(type(receivers) is list and len(receivers) <= 6, "官方收件人无效。")
    for receiver in receivers:
        _text(receiver, "官方收件人", 60, True)
    _text(entry["rules"], "查收规则", 2000)
    _require(type(entry["targets"]) is list and entry["targets"], "应交名单不能为空。")
    for target in entry["targets"]:
        _validate_target(target)
    keys = [(target["name"], target["part"]) for target in entry["targets"]]
    _require(len(keys) == len(set(keys)), "应交名单有重复。")


def validate_document(document):
    _require(type(document) is dict and set(document) == {"schema_version", "revision", "updated_at", "templates", "items"},
             "台账格式无效。")
    _require(document["schema_version"] == SCHEMA_VERSION, "台账版本不支持。")
    _require(type(document["revision"]) is int and document["revision"] >= 0, "台账序号无效。")
    _moment(document["updated_at"], "更新时间")
    for template in document["templates"]:
        _require(_keys_fit(template, _TEMPLATE_KEYS), "模板格式无效。")
        _validate_common(template, "模板")
        for slot in template["calendar"]:
            _require(type(slot) is dict and set(slot) == {"period", "start", "deadline"}, "模板日历无效。")
            _text(slot["period"], "期次", 40, True)
            _day(slot["start"], "开始日期")
            _day(slot["deadline"], "截止日期")
    for item in document["items"]:
        _require(_keys_fit(item, _ITEM_KEYS), "收件项格式无效。")
        _validate_common(item, "收件")
        _text(item["period"], "期次", 40)
        _day(item["start"], "开始日期")
        _day(item["deadline"], "截止日期")
        _require(item["state"] in STATES, "收件状态无效。")
        _text(item["check_note"], "查收说明", 300)
        if item["checked_at"]:
            _moment(item["checked_at"], "查收时间")
    ids = [item["id"] for item in document["items"]]
    _require(len(ids) == len(set(ids)), "收件项编号重复。")
    _require(len(serialize(document).encode("utf-8")) <= MAX_DOCUMENT_BYTES, "台账超出容量。")
    return document


def serialize(document):
    return json.dumps(document, ensure_ascii=False, indent=1) + "\n"


def _commit(document):
    document["revision"] += 1
    document["updated_at"] = now()
    return validate_document(document)


def _settle(item):
    """收齐后自动停止查收，出现新的缺项时恢复。"""
    if item["state"] != "closed":
        waiting = any(target["status"] in (MISSING, CHECK) for target in item["targets"])
        item["state"] = "open" if waiting else "done"


def add_item(document, item):
    document = deepcopy(document)
    _require(all(other["id"] != item["id"] for other in document["items"]), "已有同编号的收件项。")
    _require(str(item.get("notice", "")).strip(), "新收件项要写明通知出处。")
    item = deepcopy(item)
    _settle(item)
    document["items"].append(item)
    return _commit(document)


def roll(document, today):
    """按模板日历开出已到日期的新一期。没有新的就原样返回。"""
    known = {item["id"] for item in document["items"]}
    fresh = []
    for template in document["templates"]:
        for slot in template["calendar"]:
            item_id = f"{template['id']}-{slot['start']}"
            if item_id in known or date.fromisoformat(slot["start"]) > today:
                continue
            item = {
                "id": item_id, "period": slot["period"], "start": slot["start"], "deadline": slot["deadline"],
                "state": "open", "checked_at": "", "check_note": "",
                "notice": template.get("notice", ""), "due": template.get("due", ""),
                "official_due": template.get("official_due", ""), "official_needs": template.get("official_needs", ""),
                "official_naming": template.get("official_naming", ""), "official_to": list(template.get("official_to", [])),
                **{key: deepcopy(template[key]) for key in ("title", "cycle", "channels", "how", "rules", "targets")},
            }
            _settle(item)
            fresh.append(item)
    if not fresh:
        return document
    document = deepcopy(document)
    document["items"] += fresh
    return _commit(document)


def edit_entry(document, change):
    """修改收件项或模板的说明。改收件时间必须同时写明新的通知出处，不改交件状态。"""
    _require(type(change) is dict and len({"item", "template"} & set(change)) == 1, "要写明修改哪一项。")
    kind = "item" if "item" in change else "template"
    fields = {key: value for key, value in change.items() if key != kind}
    _require(fields and set(fields) <= (_EDITABLE if kind == "item" else _EDITABLE - {"period", "deadline"}), "修改内容格式无效。")
    document = deepcopy(document)
    entry = next((entry for entry in document[f"{kind}s"] if entry["id"] == change[kind]), None)
    _require(entry is not None, "没有这项收件。")
    if any(key in fields and fields[key] != entry.get(key, "") for key in ("deadline", "due")) or "notice" in fields:
        _require(str(fields.get("notice", "")).strip(), "改收件时间时要写明通知出处。")
    entry.update(fields)
    return _commit(document)


def apply_check(document, result):
    """写入一次查收结果。

    已交的不会因为这次没查到就退回，确需更正时逐条写明 correct 和原因。
    明确结束的期次只记依据，保留真实交件记录。
    """
    _require(type(result) is dict and set(result) <= {"item", "checked_at", "check_note", "updates", "close_reason"}
             and {"item", "checked_at"} <= set(result), "查收结果格式无效。")
    document = deepcopy(document)
    item = next((entry for entry in document["items"] if entry["id"] == result["item"]), None)
    _require(item is not None, "没有这项收件。")
    _require(item["state"] != "closed", "该期收件已结束，不能继续写入查收结果。")
    _moment(result["checked_at"], "查收时间")
    _require(datetime.fromisoformat(result["checked_at"]) <= datetime.now(BEIJING) + timedelta(minutes=5), "查收时间不能晚于现在。")
    _require(not item["checked_at"] or datetime.fromisoformat(result["checked_at"])
             >= datetime.fromisoformat(item["checked_at"]), "这次查收早于台账已有记录。")
    if "close_reason" in result:
        _text(result["close_reason"], "结束依据", 300, True)
        _require(not result.get("updates") and not result.get("check_note"), "结束收件时请单独登记结束依据。")
        _require(item["state"] == "open", "该期已收齐，无需另行结束。")
        item.update(state="closed", checked_at=result["checked_at"], check_note=result["close_reason"].strip())
        return _commit(document)
    rows = {(target["name"], target["part"]): target for target in item["targets"]}
    for update in result.get("updates", []):
        _require(type(update) is dict and {"name", "status"} <= set(update)
                 and set(update) <= {"name", "part", "status", "at", "source", "note", "correct"}, "更新内容格式无效。")
        row = rows.get((update["name"], update.get("part", "")))
        _require(row is not None, "应交名单里没有这个人或这份材料。")
        if row["status"] in (DONE, EXEMPT) and update["status"] in (MISSING, CHECK):
            _require(update.get("correct") is True and str(update.get("note", "")).strip(),
                     "已交或免交的不能直接退回，更正时要写明原因。")
        if update["status"] == DONE:
            _require(update.get("source") in (*CHANNELS, CONFIRMED), "标为已交时要写明来源。")
            if update["source"] == CONFIRMED:
                _require(str(update.get("note", "")).strip(), "按用户确认登记时要说明依据。")
        if update["status"] == CHECK:
            _require(str(update.get("note", "")).strip(), "标为待核时要写明原因。")
        row.update(status=update["status"], at=update.get("at", ""), source=update.get("source", ""),
                   note=update.get("note", ""))
    item["checked_at"], item["check_note"] = result["checked_at"], result.get("check_note", "")
    _settle(item)
    return _commit(document)


def finish_item(document, item_id):
    """用户在页面点了「收完」。不再查收和催办，谁交没交照实保留。"""
    document = deepcopy(document)
    item = next((entry for entry in document["items"] if entry["id"] == item_id), None)
    _require(item is not None, "没有这项收件。")
    if item["state"] != "open":
        return document
    item.update(state="closed", check_note=f"{datetime.now(BEIJING):%m-%d %H:%M} {FINISHED_BY_USER}")
    return _commit(document)


def reopen_item(document, item_id):
    """点错了可以恢复，下次查收照常进行。"""
    document = deepcopy(document)
    item = next((entry for entry in document["items"] if entry["id"] == item_id), None)
    _require(item is not None, "没有这项收件。")
    if item["state"] != "closed":
        return document
    item.update(state="open", check_note="")
    _settle(item)
    return _commit(document)


# ---- 给页面用的整理 ----

def full_title(item):
    return f"{item['title']}（{item['period']}）" if item["period"] else item["title"]


def deadline_of(item, target):
    return date.fromisoformat(target["deadline"] or item["deadline"])


def tracking_only(item):
    """只有会议日或对外报送日时，日期用于核对进度，不作为内部交件期限。"""
    return item["how"] == TRACK_ONLY


def day_text(day):
    return f"{day.month}月{day.day}日"


def schedule(item):
    """收件时间，按日期排列。个别单位另有日期时单独列出，写明是谁。"""
    days = {}
    for target in item["targets"]:
        units = days.setdefault(deadline_of(item, target), [])
        if target["unit"] not in units:
            units.append(target["unit"])
    usual = date.fromisoformat(item["deadline"])
    return [(day, day_text(day) + item.get("due", ""), "" if day == usual else "、".join(units))
            for day, units in sorted(days.items())]


def next_deadline(item):
    """还有人没交时，取其中最早的截止日。"""
    days = [deadline_of(item, target) for target in item["targets"] if target["status"] in (MISSING, CHECK)]
    return min(days) if days else date.fromisoformat(item["deadline"])


def weekly_cutoff(item):
    """周材料的开始日期用于搜索邮件，到了收件时点才切换核对周次。"""
    clock = re.search(r"(?<!\d)([01]?\d|2[0-3])[:：]([0-5]\d)(?!\d)", item.get("due", ""))
    hour, minute = map(int, clock.groups()) if clock else (0, 0)
    return datetime.fromisoformat(item["deadline"]).replace(hour=hour, minute=minute, tzinfo=BEIJING)


def open_items(document, moment=None):
    """查收、工作台和催办共用同一范围。收齐或明确结束的当期立即退出。"""
    moment = moment or datetime.now(BEIJING)
    rows = (item for item in document["items"] if item["state"] == "open"
            and (item["cycle"] != "weekly" or weekly_cutoff(item) <= moment))
    return sorted(rows, key=lambda item: (next_deadline(item), item["id"]))


def due_items(document, through, moment=None):
    return [item for item in open_items(document, moment) if not tracking_only(item) and next_deadline(item) <= through]


def by_status(item, *statuses):
    return [target for target in item["targets"] if target["status"] in statuses]


def progress(item):
    due = [target for target in item["targets"] if target["status"] != EXEMPT]
    return sum(target["status"] == DONE for target in due), len(due)


def people_names(targets):
    """同一个人缺几样时合成一条，如“甲一（纪要、考勤表）”。"""
    parts = {}
    for target in targets:
        parts.setdefault(target["name"], []).append(target["part"])
    return [name + (f"（{'、'.join(filter(None, owned))}）" if any(owned) else "") for name, owned in parts.items()]


def group_by_unit(targets):
    groups = {}
    for target in targets:
        label = f"{target['name']}（{target['part']}）" if target["part"] else target["name"]
        groups.setdefault(target["unit"], []).append(label)
    return groups


def days_text(day, today):
    left = (day - today).days
    if left < 0:
        return f"已过 {-left} 天"
    return {0: "今天截止", 1: "明天截止"}.get(left, f"还有 {left} 天")


def is_stale(item, moment):
    """查收记录过旧时，“暂未查到”不能当作没交。"""
    return not item["checked_at"] or moment - datetime.fromisoformat(item["checked_at"]) > timedelta(hours=STALE_HOURS)


def urge_list(document, moment=None):
    """按人合并所缺材料。只列暂未查到的，待核的先由本人判断。"""
    people = {}
    for item in open_items(document, moment):
        if tracking_only(item):
            continue
        for target in by_status(item, MISSING):
            person = people.setdefault(target["name"], {"name": target["name"], "unit": target["unit"], "missing": []})
            person["missing"].append({"title": full_title(item), "part": target["part"],
                                      "deadline": deadline_of(item, target), "due": item.get("due", ""),
                                      "how": item["how"]})
    for person in people.values():
        person["missing"].sort(key=lambda entry: entry["deadline"])
    return sorted(people.values(), key=lambda person: (person["missing"][0]["deadline"], -len(person["missing"]), person["name"]))


def urge_text(person, today):
    def line(entry):
        what = entry["title"] + (f"的{entry['part']}" if entry["part"] else "")
        when = day_text(entry["deadline"])
        return what, (f"截止日是{when}" if entry["deadline"] < today
                      else f"请在{when}{entry['due'] or '前'}{entry['how'] or '发给我'}")

    entries = [line(entry) for entry in person["missing"]]
    if len(entries) == 1:
        body = f"{entries[0][0]}目前还没查到您的提交记录，{entries[0][1]}。"
    else:
        body = "以下材料目前还没查到您的提交记录：\n" + "\n".join(
            f"{index}. {what}，{when}" for index, (what, when) in enumerate(entries, 1)) + "\n"
    return f"{person['name']}老师您好，{body}如果已经交了，请告诉我一声，我再核对。谢谢！"
