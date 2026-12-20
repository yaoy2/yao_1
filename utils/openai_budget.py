"""Read-only OpenAI organization reports for M13. No credentials in reports or errors."""

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from urllib.parse import quote

import requests


BASE = "https://api.openai.com/v1/organization"
UTC = timezone.utc


class QueryError(Exception):
    """Safe to show to the user, even if the upstream error echoed a credential."""

    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status

    def check_auth(self):
        # A revoked credential invalidates the entire session, even mid-refresh.
        if self.status == 401:
            raise self


@dataclass(frozen=True)
class KeyInfo:
    id: str
    name: str
    status: str
    expires_at: datetime | None
    expiry_known: bool


@dataclass(frozen=True)
class Project:
    id: str
    name: str
    archived: bool
    limit: Decimal | None
    spent: Decimal | None
    keys: tuple[KeyInfo, ...]
    limit_error: str = ""
    keys_error: str = ""

    @property
    def remaining(self):
        if self.limit is None or self.spent is None:
            return None
        return self.limit - self.spent


@dataclass(frozen=True)
class Report:
    as_of: datetime
    projects: tuple[Project, ...]
    cost_error: str = ""
    unassigned: Decimal = Decimal(0)


def _get(session, token, path, params=None):
    try:
        response = session.get(
            BASE + path, params=params, headers={"Authorization": f"Bearer {token}"},
            timeout=(5, 20), allow_redirects=False,
        )
    except requests.RequestException:
        raise QueryError("连接 OpenAI 失败，请检查网络后刷新。") from None
    code = response.status_code
    if code != 200:
        message = {
            401: "认证失败，请检查 Admin API Key 是否正确且有效。",
            403: "无读取权限，请检查 Admin API Key 的权限。",
            404: "未找到该资源。",
            429: "请求过于频繁，请稍后刷新。",
        }.get(code, f"OpenAI 请求失败（HTTP {code}）。")
        raise QueryError(message, code)
    try:
        data = response.json(parse_float=Decimal)
    except ValueError:
        raise QueryError("OpenAI 未返回有效的 JSON 数据。") from None
    if not isinstance(data, dict):
        raise QueryError("OpenAI 返回的数据结构异常。")
    return data


def _items(session, token, path, params):
    # Projects and keys paginate by object ID. Costs use an opaque page cursor.
    cursor, field = ("page", "next_page") if path == "/costs" else ("after", "last_id")
    seen = set()
    while True:
        page = _get(session, token, path, params)
        rows = page.get("data")
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise QueryError("OpenAI 返回的列表不完整。")
        yield from rows
        if page.get("has_more") is False:
            return
        value = page.get(field)
        if not isinstance(value, str) or not value or value in seen:
            raise QueryError("分页信息不完整，请刷新重试。")
        seen.add(value)
        params = params | {cursor: value}


def _costs(session, token, now):
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    params = {
        "start_time": int(start.timestamp()), "end_time": int(now.timestamp()),
        "bucket_width": "1d", "limit": 31, "group_by": "project_id",
    }
    totals = {}
    if params["start_time"] == params["end_time"]:
        return totals
    for bucket in _items(session, token, "/costs", params):
        if not isinstance(bucket.get("results"), list):
            raise QueryError("费用记录不完整。")
        for result in bucket["results"]:
            try:
                pid = result["project_id"]
                amount = result["amount"]
                value = Decimal(str(amount["value"]))
                if not value.is_finite() or str(amount["currency"]).upper() != "USD":
                    raise ValueError
                totals[pid] = totals.get(pid, Decimal(0)) + value
            except (KeyError, TypeError, ValueError, InvalidOperation):
                raise QueryError("费用记录缺少项目、金额或美元币种信息。") from None
    return totals


def _limit(session, token, path):
    data = _get(session, token, path + "/spend_limit")
    cents = data.get("threshold_amount")
    if (type(cents) is not int or cents < 0 or data.get("interval") != "month"
            or str(data.get("currency")).upper() != "USD"):
        raise QueryError("未返回有效的美元月上限。")
    return Decimal(cents) / 100


def _key(row):
    if not isinstance(row.get("id"), str) or not row["id"]:
        raise QueryError("Key 列表缺少标识。")
    expires = None
    known = "expires_at" in row
    if row.get("expires_at") is not None:
        try:
            expires = datetime.fromtimestamp(int(row["expires_at"]), UTC)
        except (ValueError, OverflowError, TypeError, OSError):
            known = False
    status = {"active": "有效", "inactive": "已停用"}.get(str(row.get("status")), "状态未知")
    if row.get("deleted_at") is not None:
        status = "已撤销"
    elif row.get("owner_project_access") == "inactive":
        status = "已无项目权限"
    return KeyInfo(row["id"], str(row.get("name") or "未命名"), status, expires, known)


def _project(token, row, spent):
    pid = row["id"]
    path = "/projects/" + quote(pid, safe="")
    limit, keys = None, ()
    limit_error = keys_error = ""
    with requests.Session() as session:
        try:
            limit = _limit(session, token, path)
        except QueryError as error:
            error.check_auth()
            limit_error = "未设置或无法读取" if error.status == 404 else str(error)
        try:
            params = {"limit": 100, "status": "all", "owner_project_access": "any"}
            keys = tuple(_key(item) for item in _items(session, token, path + "/api_keys", params))
        except QueryError as error:
            error.check_auth()
            keys_error = str(error)
    return Project(pid, str(row.get("name") or pid), row.get("status") == "archived",
                   limit, spent, keys, limit_error, keys_error)


def fetch_report(token, *, now=None, progress=None):
    """Take one UTC month-to-date snapshot. Never replace unavailable costs with zero."""
    token = token.strip()
    if not token or not token.isascii() or not token.isprintable() or " " in token or token.startswith("sk-proj-"):
        raise QueryError("请输入一个有效的 OpenAI Admin API Key，不能使用普通项目 Key。")
    now = (now or datetime.now(UTC)).astimezone(UTC)
    cost_error = ""
    with requests.Session() as session:
        rows = {}
        params = {"limit": 100, "include_archived": "true"}
        for row in _items(session, token, "/projects", params):
            if not isinstance(row.get("id"), str) or not row["id"]:
                raise QueryError("项目列表缺少项目 ID。")
            rows[row["id"]] = row
        try:
            totals = _costs(session, token, now)
        except QueryError as error:
            error.check_auth()
            cost_error, totals = str(error), {}

    projects = []
    with ThreadPoolExecutor(max_workers=3) as pool:
        tasks = [
            pool.submit(_project, token, row, None if cost_error else totals.get(pid, Decimal(0)))
            for pid, row in rows.items()
        ]
        try:
            for task in as_completed(tasks):
                projects.append(task.result())
                if progress:
                    progress(len(projects), len(rows))
        finally:
            for task in tasks:
                task.cancel()
    projects.sort(key=lambda p: (p.archived, p.name.casefold(), p.id))
    unassigned = sum((amount for pid, amount in totals.items() if pid not in rows), Decimal(0))
    return Report(now, tuple(projects), cost_error, unassigned)
