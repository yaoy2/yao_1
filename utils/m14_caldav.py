"""CalDAV transport and task mapping for the dedicated M14 collections."""

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
from ipaddress import ip_address
import re
import uuid
from urllib.parse import unquote, urljoin, urlsplit, urlunsplit
from xml.etree import ElementTree as ET
from zoneinfo import ZoneInfo

import requests
from icalendar import Calendar, Todo


DAV = "DAV:"
CALDAV = "urn:ietf:params:xml:ns:caldav"
TIMEOUT = (5, 20)
TASK_TZ = ZoneInfo("Asia/Shanghai")
COMPONENTS = {"VTODO", "VEVENT"}
# iCloud serves the principal from caldav.icloud.com and the data from pNN-caldav.icloud.com(.cn).
ICLOUD_DOMAINS = ("icloud.com.cn", "icloud.com")
REDIRECTS = {301, 302, 303, 307, 308}
ET.register_namespace("d", DAV)
ET.register_namespace("c", CALDAV)


class CalDAVError(RuntimeError):
    """The server response or calendar data cannot be used safely."""


class CalDAVConflict(CalDAVError):
    """The server rejected a change because the resource has changed."""


@dataclass(frozen=True)
class DAVItem:
    uid: str
    url: str
    etag: str
    text: str


def _tag(namespace, name):
    return f"{{{namespace}}}{name}"


def _xml_body(element):
    return ET.tostring(element, encoding="utf-8", xml_declaration=True)


def _multistatus(response):
    try:
        data = response.content.decode("utf-8")
        if re.search(r"<!\s*(DOCTYPE|ENTITY)\b", data, re.I):
            raise ValueError
        root = ET.fromstring(data)
    except (ET.ParseError, ValueError) as exc:
        raise CalDAVError("CalDAV 返回了无效的 XML。") from exc
    if root.tag != _tag(DAV, "multistatus"):
        raise CalDAVError("CalDAV 未返回有效的资源列表。")
    return root.findall(_tag(DAV, "response"))


def _successful_properties(element):
    properties = {}
    for status in element.findall(_tag(DAV, "propstat")):
        line = status.findtext(_tag(DAV, "status"), "")
        if not re.match(r"^HTTP/\S+ 200(?:\s|$)", line):
            continue
        prop = status.find(_tag(DAV, "prop"))
        if prop is not None:
            properties.update({value.tag: value for value in prop})
    return properties


def _loopback(host):
    if host == "localhost":
        return True
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return False


def _safe_path(path):
    if not path.startswith("/") or "//" in path:
        return False
    for segment in path.split("/"):
        decoded = unquote(segment)
        if decoded in {".", ".."} or any(
            character in "/\\%" or ord(character) < 33 or ord(character) == 127
            for character in decoded
        ):
            return False
    return True


def _origin(url):
    return url.scheme, url.hostname, url.port or (443 if url.scheme == "https" else 80)


def _ical_lines(text):
    return text.replace("\r\n", "\n").replace("\r", "\n").rstrip("\n").replace("\n", "\r\n") + "\r\n"


def _calendar_components(text, component):
    try:
        calendar = Calendar.from_ical(text)
    except (TypeError, ValueError) as exc:
        raise CalDAVError("CalDAV 返回了无法解析的日历项目。") from exc
    items = [item for item in calendar.subcomponents if item.name == component]
    if calendar.name != "VCALENDAR" or not items or any(
        item.name not in {component, "VTIMEZONE"} for item in calendar.subcomponents
    ):
        raise CalDAVError("CalDAV 项目类型与专用列表不匹配。")
    uids = [item.get("UID") for item in items]
    if any(uid is None or isinstance(uid, list) or not str(uid).strip() for uid in uids):
        raise CalDAVError("CalDAV 项目缺少唯一标识。")
    if len({str(uid) for uid in uids}) != 1:
        raise CalDAVError("CalDAV 项目包含多个不同标识。")
    return calendar, items, str(uids[0])


def calendar_uid(text, component):
    return _calendar_components(text, component)[2]


def _strong_etag(value):
    return isinstance(value, str) and bool(re.fullmatch(r'"[^\x00-\x20\x7f"]*"', value))


def _mkcalendar_body(display_name, component):
    create = ET.Element(_tag(CALDAV, "mkcalendar"))
    prop = ET.SubElement(ET.SubElement(create, _tag(DAV, "set")), _tag(DAV, "prop"))
    ET.SubElement(prop, _tag(DAV, "displayname")).text = display_name
    supported = ET.SubElement(prop, _tag(CALDAV, "supported-calendar-component-set"))
    ET.SubElement(supported, _tag(CALDAV, "comp"), name=component)
    return _xml_body(create)


def _host_family(host):
    host = (host or "").lower().rstrip(".")
    if any(host == domain or host.endswith("." + domain) for domain in ICLOUD_DOMAINS):
        return "icloud"
    return host


def _discovery_url(url, family):
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        host = None
    if (not host or parts.username is not None or parts.query or parts.fragment
            or not _safe_path(parts.path or "/") or _host_family(host) != family
            or not (parts.scheme == "https" or (parts.scheme == "http" and _loopback(host)))):
        raise CalDAVError("CalDAV 账户返回了不可信的地址，已停止。")
    return urlunsplit((parts.scheme, parts.netloc, parts.path or "/", "", ""))


def _propfind(session, url, auth, properties, depth, family):
    query = ET.Element(_tag(DAV, "propfind"))
    prop = ET.SubElement(query, _tag(DAV, "prop"))
    for namespace, name in properties:
        ET.SubElement(prop, _tag(namespace, name))
    for _ in range(5):
        url = _discovery_url(url, family)
        try:
            response = session.request(
                "PROPFIND", url, auth=auth, timeout=TIMEOUT, allow_redirects=False, verify=True,
                headers={"Depth": depth, "Content-Type": "application/xml"}, data=_xml_body(query),
            )
        except requests.RequestException as exc:
            raise CalDAVError("CalDAV 连接中断，暂时无法读取账户。") from exc
        if response.status_code in REDIRECTS and response.headers.get("Location"):
            url = urljoin(url, response.headers["Location"])
            continue
        if response.status_code == 401:
            raise CalDAVError("CalDAV 账户名或 App 专用密码无效（HTTP 401）。")
        if response.status_code != 207:
            raise CalDAVError(f"CalDAV 账户读取失败（HTTP {response.status_code}）。")
        return url, _multistatus(response)
    raise CalDAVError("CalDAV 账户重定向次数过多。")


def _href_property(base, items, namespace, name):
    for item in items:
        value = _successful_properties(item).get(_tag(namespace, name))
        href = value.findtext(_tag(DAV, "href")) if value is not None else None
        if href:
            return urljoin(base, href.strip())
    return None


def discover_calendar_home(session, account_url, username, password):
    """Follow standard CalDAV discovery from the account URL to the calendar home collection."""
    family = _host_family(urlsplit(account_url).hostname)
    auth = (username, password)
    url, items = _propfind(session, account_url, auth, [(DAV, "current-user-principal")], "0", family)
    principal = _href_property(url, items, DAV, "current-user-principal")
    if principal is None:
        raise CalDAVError("CalDAV 账户没有返回用户地址。")
    url, items = _propfind(session, principal, auth, [(CALDAV, "calendar-home-set")], "0", family)
    home = _href_property(url, items, CALDAV, "calendar-home-set")
    if home is None:
        raise CalDAVError("CalDAV 账户没有返回日历目录。")
    return _discovery_url(home.rstrip("/") + "/", family)


def find_collections(session, home, username, password, display_name, component):
    """Return calendar collections in the home with this exact name and only this component type."""
    family = _host_family(urlsplit(home).hostname)
    home_parts = urlsplit(home)
    url, items = _propfind(session, home, (username, password), [
        (DAV, "resourcetype"), (DAV, "displayname"), (CALDAV, "supported-calendar-component-set"),
    ], "1", family)
    found = []
    for item in items:
        props = _successful_properties(item)
        types = props.get(_tag(DAV, "resourcetype"))
        components = props.get(_tag(CALDAV, "supported-calendar-component-set"))
        name = props.get(_tag(DAV, "displayname"))
        href = item.findtext(_tag(DAV, "href"), "")
        if (types is None or types.find(_tag(CALDAV, "calendar")) is None or components is None
                or name is None or (name.text or "").strip() != display_name
                or {comp.get("name") for comp in components} != {component}):
            continue
        target = urlsplit(_discovery_url(urljoin(url, href), family))
        path = target.path.rstrip("/") + "/"
        if _origin(target) != _origin(home_parts) or not path.startswith(home_parts.path) or path == home_parts.path:
            raise CalDAVError("CalDAV 列表不在账户日历目录内，已停止。")
        found.append(urlunsplit((home_parts.scheme, home_parts.netloc, path, "", "")))
    return found


def resolve_collection(session, home, username, password, display_name, component):
    """Find the dedicated list by name, or create it once with MKCALENDAR."""
    found = find_collections(session, home, username, password, display_name, component)
    if not found:
        target = home + str(uuid.uuid4()).upper() + "/"
        try:
            response = session.request(
                "MKCALENDAR", target, auth=(username, password), timeout=TIMEOUT, allow_redirects=False,
                verify=True, headers={"Content-Type": "application/xml"},
                data=_mkcalendar_body(display_name, component),
            )
        except requests.RequestException as exc:
            raise CalDAVError("CalDAV 连接中断，列表是否已创建尚未确认。") from exc
        if response.status_code not in {200, 201}:
            raise CalDAVError(f"无法创建「{display_name}」（HTTP {response.status_code}）。")
        found = find_collections(session, home, username, password, display_name, component)
    if len(found) != 1:
        raise CalDAVError(f"账户里「{display_name}」不是唯一的一个，请删除或改名多余的列表后再同步。")
    return found[0]


class CalDAVCollection:
    def __init__(self, url, username, password, component, session=None):
        try:
            target = urlsplit(url)
            self.origin = _origin(target)
        except ValueError as exc:
            raise ValueError("CalDAV 列表地址无效。") from exc
        if (not target.hostname or target.username is not None or target.query or target.fragment
                or not _safe_path(target.path) or target.path == "/"
                or target.scheme not in {"https", "http"}
                or (target.scheme == "http" and not _loopback(target.hostname))):
            raise ValueError("CalDAV 需要完整 HTTPS 列表地址，本机回环测试可使用 HTTP。")
        if component not in COMPONENTS:
            raise ValueError("CalDAV 列表类型必须为 VTODO 或 VEVENT。")
        if not username or not password:
            raise ValueError("需要独立的 CalDAV 登录凭据。")
        self.url = target._replace(path=target.path.rstrip("/") + "/").geturl()
        self.path = unquote(urlsplit(self.url).path)
        self.component = component
        self.auth = (username, password)
        self.session = requests.Session() if session is None else session

    def _request(self, method, url, *, expected, **kwargs):
        try:
            response = self.session.request(
                method, url, auth=self.auth, timeout=TIMEOUT, allow_redirects=False,
                verify=True, **kwargs,
            )
        except requests.RequestException as exc:
            raise CalDAVError("CalDAV 连接中断，操作结果尚未确认。") from exc
        if response.status_code in expected:
            return response
        if response.status_code in {409, 412}:
            raise CalDAVConflict(f"CalDAV 资源已变化（HTTP {response.status_code}），请重新同步。")
        raise CalDAVError(f"CalDAV {method} 请求失败（HTTP {response.status_code}）。")

    def _item_url(self, href, *, include_collection=False):
        try:
            raw = urlsplit(href)
            if raw.username is not None or raw.query or raw.fragment:
                raise ValueError
            raw_path = raw.path if raw.path.startswith("/") else "/" + raw.path
            if not _safe_path(raw_path):
                raise ValueError
            target = urlsplit(urljoin(self.url, href))
            if _origin(target) != self.origin or not _safe_path(target.path):
                raise ValueError
        except (TypeError, ValueError) as exc:
            raise CalDAVError("CalDAV 返回了不可用的资源路径。") from exc
        path = unquote(target.path)
        if include_collection and path.rstrip("/") + "/" == self.path:
            return None
        suffix = path.removeprefix(self.path)
        if path == suffix or not suffix or "/" in suffix:
            raise CalDAVError("CalDAV 资源超出专用列表范围。")
        # Always retain the configured authority, even for equivalent absolute hrefs.
        authority = urlsplit(self.url)
        return urlunsplit((authority.scheme, authority.netloc, target.path, "", ""))

    def _collection_components(self):
        query = ET.Element(_tag(DAV, "propfind"))
        prop = ET.SubElement(query, _tag(DAV, "prop"))
        ET.SubElement(prop, _tag(CALDAV, "supported-calendar-component-set"))
        response = self._request("PROPFIND", self.url, expected={207, 404},
                                 headers={"Depth": "0", "Content-Type": "application/xml"},
                                 data=_xml_body(query))
        if response.status_code == 404:
            return None
        for item in _multistatus(response):
            href = item.findtext(_tag(DAV, "href"), "")
            if not href or self._item_url(href, include_collection=True) is not None:
                continue
            components = _successful_properties(item).get(
                _tag(CALDAV, "supported-calendar-component-set"))
            if components is not None:
                return {component.get("name") for component in components}
        raise CalDAVError("无法核对 CalDAV 专用列表类型。")

    def _check_components(self, components):
        if components != {self.component}:
            raise CalDAVError("CalDAV 专用列表不存在或类型不匹配，已停止同步。")

    def ensure(self, display_name):
        components = self._collection_components()
        if components is None:
            self._request("MKCALENDAR", self.url, expected={201, 405, 409},
                          headers={"Content-Type": "application/xml"},
                          data=_mkcalendar_body(display_name, self.component))
            components = self._collection_components()
        self._check_components(components)

    def verify(self):
        """Confirm the remembered list still exists; never recreate it silently."""
        self._check_components(self._collection_components())

    def list(self):
        query = ET.Element(_tag(CALDAV, "calendar-query"))
        prop = ET.SubElement(query, _tag(DAV, "prop"))
        ET.SubElement(prop, _tag(DAV, "getetag"))
        ET.SubElement(prop, _tag(CALDAV, "calendar-data"))
        filters = ET.SubElement(query, _tag(CALDAV, "filter"))
        calendar = ET.SubElement(filters, _tag(CALDAV, "comp-filter"), name="VCALENDAR")
        ET.SubElement(calendar, _tag(CALDAV, "comp-filter"), name=self.component)
        response = self._request("REPORT", self.url, expected={207},
                                 headers={"Depth": "1", "Content-Type": "application/xml"},
                                 data=_xml_body(query))
        result = {}
        for resource in _multistatus(response):
            href = resource.findtext(_tag(DAV, "href"), "")
            if not href:
                raise CalDAVError("CalDAV 资源列表缺少路径。")
            url = self._item_url(href, include_collection=True)
            if url is None:
                continue
            props = _successful_properties(resource)
            data = props.get(_tag(CALDAV, "calendar-data"))
            etag_element = props.get(_tag(DAV, "getetag"))
            etag = etag_element.text if etag_element is not None else None
            if data is None or not data.text or not _strong_etag(etag):
                raise CalDAVError("CalDAV 项目缺少正文或有效版本，同步已中止。")
            text = _ical_lines(data.text)
            uid = calendar_uid(text, self.component)
            if uid in result:
                raise CalDAVError("CalDAV 列表存在重复项目标识，同步已中止。")
            result[uid] = DAVItem(uid, url, etag, text)
        return result

    def put(self, uid, text, previous=None):
        if calendar_uid(text, self.component) != uid:
            raise CalDAVError("CalDAV 待写入项目的标识不匹配。")
        headers = {"Content-Type": "text/calendar; charset=utf-8"}
        if previous is None:
            path = sha256(uid.encode("utf-8")).hexdigest() + ".ics"
            url = self.url + path
            headers["If-None-Match"] = "*"
        else:
            if previous.uid != uid or not _strong_etag(previous.etag):
                raise CalDAVError("CalDAV 缺少有效的更新版本。")
            url = self._item_url(previous.url)
            headers["If-Match"] = previous.etag
        self._request("PUT", url, expected={200, 201, 204}, headers=headers,
                      data=_ical_lines(text).encode("utf-8"))

    def delete(self, item):
        """Remove an item only if it is still the version we compared; a missing item counts as removed."""
        if not _strong_etag(item.etag):
            raise CalDAVError("CalDAV 缺少有效的删除版本。")
        self._request("DELETE", self._item_url(item.url), expected={200, 204, 404},
                      headers={"If-Match": item.etag})


def _task_date_time(task, key):
    value = task.get(key)
    if value is None:
        return None
    parsed = getattr(value, "dt", None)
    if isinstance(parsed, datetime):
        local = parsed.replace(tzinfo=TASK_TZ) if parsed.tzinfo is None else parsed.astimezone(TASK_TZ)
        return local
    if isinstance(parsed, date):
        return parsed
    raise CalDAVError("CalDAV 待办的日期格式无效。")


def _task_fields(task):
    due = _task_date_time(task, "DUE")
    if due is None:
        due = _task_date_time(task, "DTSTART")
        duration = getattr(task.get("DURATION"), "dt", None)
        if due is not None and isinstance(duration, timedelta):
            if not isinstance(due, datetime) and duration.seconds:
                due = datetime.combine(due, datetime.min.time(), TASK_TZ)
            due += duration
    status = str(task.get("STATUS", "")).strip().upper()
    if status in {"COMPLETED", "NEEDS-ACTION", "IN-PROCESS", "CANCELLED"}:
        done = status == "COMPLETED"
    else:
        done = bool(task.get("COMPLETED")) or str(task.get("PERCENT-COMPLETE", "")) == "100"
    return {
        "content": str(task.get("SUMMARY", "")).strip(),
        "due_date": due.strftime("%Y-%m-%d") if isinstance(due, datetime) else due.isoformat() if due else "",
        "due_time": due.strftime("%H:%M") if isinstance(due, datetime) else "",
        "done": done,
    }


def _single_task_calendar(text):
    calendar, items, uid = _calendar_components(text, "VTODO")
    recurrence = {"RRULE", "RDATE", "EXRULE", "EXDATE", "RECURRENCE-ID"}
    if len(items) != 1 or recurrence.intersection(items[0]):
        raise CalDAVError("M14 暂不处理重复提醒事项，原记录保留在手机列表中。")
    return calendar, items[0], uid


def read_task(text):
    return _task_fields(_single_task_calendar(text)[1])


def _update_task_due(task, due_date, due_time):
    starts = _task_date_time(task, "DTSTART")
    task.pop("DUE", None)
    task.pop("DURATION", None)
    if not due_date:
        task.pop("DTSTART", None)
        return
    if due_time:
        due = datetime.fromisoformat(f"{due_date}T{due_time}").replace(tzinfo=TASK_TZ)
    else:
        due = date.fromisoformat(due_date)
    if starts is not None and (isinstance(starts, datetime) != isinstance(due, datetime) or starts >= due):
        task.pop("DTSTART", None)
    task.add("DUE", due.astimezone(timezone.utc) if isinstance(due, datetime) else due)


def _completion_time(value, now):
    if not value:
        return now
    parsed = value if isinstance(value, datetime) else datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=TASK_TZ)
    return parsed.astimezone(timezone.utc)


def write_task(uid, fields, prior_text=None, completed_at=None):
    """Map M14-owned fields into a VTODO while retaining other client metadata."""
    if prior_text is None:
        calendar = Calendar()
        calendar.add("PRODID", "-//YaoYao M14//EN")
        calendar.add("VERSION", "2.0")
        task = Todo()
        task.add("UID", uid)
        calendar.add_component(task)
        previous = None
    else:
        calendar, task, previous_uid = _single_task_calendar(prior_text)
        if previous_uid != uid:
            raise CalDAVError("CalDAV 待办标识发生变化。")
        previous = _task_fields(task)

    desired = {key: fields[key] for key in ("content", "due_date", "due_time", "done")}
    if not desired["due_date"]:
        desired["due_time"] = ""
    if previous == desired:
        return _ical_lines(prior_text)
    if previous is None or previous["content"] != desired["content"]:
        task.pop("SUMMARY", None)
        task.add("SUMMARY", desired["content"])
    if previous is None or any(previous[key] != desired[key] for key in ("due_date", "due_time")):
        _update_task_due(task, desired["due_date"], desired["due_time"])
    now = datetime.now(timezone.utc).replace(microsecond=0)
    if previous is None or previous["done"] != desired["done"]:
        for key in ("STATUS", "PERCENT-COMPLETE", "COMPLETED"):
            task.pop(key, None)
        task.add("STATUS", "COMPLETED" if desired["done"] else "NEEDS-ACTION")
        task.add("PERCENT-COMPLETE", 100 if desired["done"] else 0)
        if desired["done"]:
            task.add("COMPLETED", _completion_time(completed_at, now))
    for key in ("DTSTAMP", "LAST-MODIFIED"):
        task.pop(key, None)
        task.add(key, now)
    return calendar.to_ical().decode("utf-8")
