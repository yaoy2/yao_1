"""Turn one M38 radar item into an ordinary M14 todo on the shared M14 ledger."""

from datetime import date
import uuid

from utils import dingtalk_radar as radar, todo_chat


_TRANSFER_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "yao_1/M38-to-M14")
TRANSFER_NOTE = "转入 M14 待办"
TRANSFER_FAILED = "未能转入 M14，雷达未修改"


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


def _one_line(value):
    return " ".join(str(value or "").split())


def m14_content(item):
    """Title plus where it came from, kept to one line so M14 stores exactly one todo."""
    who = _one_line(item.get("person")) or _one_line(item.get("conversation_name"))
    source = "钉钉" if item.get("source_type") in ("direct", "group") else "M38"
    return f"{_one_line(item.get('title'))}（{source}·{who}）" if who else f"{_one_line(item.get('title'))}（{source}）"


def transfer_request_id(item):
    """Stable across retries of one click, so an uncertain network result never adds a second todo."""
    due_date, due_time = parse_radar_deadline(item.get("deadline"))
    key = "\n".join((str(item["id"]), str(item.get("reopened_at") or ""), m14_content(item), due_date, due_time))
    return str(uuid.uuid5(_TRANSFER_NAMESPACE, key))


def transfer_to_m14(item, *, secrets=None, environ=None, service=None):
    """Add the todo or raise RuntimeError starting with TRANSFER_FAILED; never a partial result."""
    try:
        due_date, due_time = parse_radar_deadline(item.get("deadline"))
        service = service or todo_chat.TodoChatService(secrets=secrets, environ=environ)
        return service.add(m14_content(item), transfer_request_id(item),
                           due_date=due_date or None, due_time=due_time or None)
    except (RuntimeError, ValueError) as exc:
        raise RuntimeError(f"{TRANSFER_FAILED}：{exc}") from exc
    except Exception as exc:
        raise RuntimeError(f"{TRANSFER_FAILED}：暂时无法连接待办仓库。") from exc
