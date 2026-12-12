"""Ordering and search for the public metadata in hello.TOOLS."""

SECTION_LABELS = {"行政": "行政", "教学": "教学", "个人": "个人", "archived": "已归档"}
STATUS_LABELS = {"current": "当前入口", "paused": "已暂停", "archived": "已归档"}
PINNED_CODES = ("M15", "M14", "M08", "M06")


def project_status(tool: dict) -> str:
    if tool.get("blocked"):
        return "archived"
    return "paused" if tool.get("paused") else "current"


def tool_order(tool: dict) -> tuple[bool, int]:
    """Active modules first, then archived ones, newest number first in each."""
    try:
        number = int(str(tool.get("code", "")).removeprefix("M"))
    except ValueError:
        number = 0
    return bool(tool.get("blocked")), -number


def matching_tools(tools, query="", section="all", status="all") -> list[dict]:
    """Match all words in public fields while preserving the caller's display order."""
    terms = query.casefold().split()
    result = []
    for tool in tools:
        if section != "all" and tool.get("section") != section:
            continue
        if status != "all" and project_status(tool) != status:
            continue
        if terms:
            fields = (str(tool.get(key, "")) for key in ("code", "title", "desc", "tag", "section"))
            text = " ".join(fields).casefold() + " " + STATUS_LABELS[project_status(tool)]
            if tool.get("locked"):
                text += " 需密码"
            if not all(term in text for term in terms):
                continue
        result.append(tool)
    return result


def filter_projects(tools, query="", section="all", status="all") -> list[dict]:
    return sorted(matching_tools(tools, query, section, status), key=tool_order)
