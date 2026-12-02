import unittest
from datetime import date, datetime, timezone
from unittest.mock import Mock
from xml.etree import ElementTree as ET

try:
    from icalendar import Calendar
except ImportError as exc:
    raise unittest.SkipTest("M14 calendar tests require integrations/m14/requirements.txt") from exc

from utils.m14_caldav import (
    CALDAV,
    DAV,
    CalDAVCollection,
    CalDAVConflict,
    CalDAVError,
    calendar_uid,
    discover_calendar_home,
    read_task,
    resolve_collection,
    write_task,
)


COLLECTION = "https://sync.example.test/owner/m14/"
PHONE_TASK = (
    "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Apple//Calendar//EN\r\n"
    "BEGIN:VTODO\r\nUID:from-phone\r\nSUMMARY:核对材料\r\n"
    "DTSTAMP:20261201T000000Z\r\nDTSTART;TZID=Asia/Shanghai:20261202T090000\r\n"
    "DUE;TZID=Asia/Shanghai:20261202T103000\r\nSTATUS:NEEDS-ACTION\r\n"
    "DESCRIPTION:手机备注\r\nX-APPLE-TEST:A1\r\n"
    "BEGIN:VALARM\r\nTRIGGER:-PT15M\r\nACTION:DISPLAY\r\nDESCRIPTION:提示\r\n"
    "END:VALARM\r\nEND:VTODO\r\nEND:VCALENDAR\r\n"
)


def response(status, body=""):
    return Mock(status_code=status, content=body.encode("utf-8"))


def multistatus(href, properties, status="HTTP/1.1 200 OK"):
    root = ET.Element(f"{{{DAV}}}multistatus")
    item = ET.SubElement(root, f"{{{DAV}}}response")
    ET.SubElement(item, f"{{{DAV}}}href").text = href
    propstat = ET.SubElement(item, f"{{{DAV}}}propstat")
    ET.SubElement(propstat, f"{{{DAV}}}status").text = status
    prop = ET.SubElement(propstat, f"{{{DAV}}}prop")
    for tag, text in properties.items():
        node = ET.SubElement(prop, tag)
        if isinstance(text, ET.Element):
            node.append(text)
        else:
            node.text = text
    return ET.tostring(root, encoding="unicode")


class TaskFormatTests(unittest.TestCase):
    def test_date_only_timed_and_undated(self):
        for due_date, due_time, expected in (
            ("2026-12-02", "10:30", datetime(2026, 12, 2, 2, 30, tzinfo=timezone.utc)),
            ("2026-12-02", "", date(2026, 12, 2)),
            ("", "", None),
        ):
            with self.subTest(due_date=due_date, due_time=due_time):
                fields = {"content": "提交，确认\n另附资料", "due_date": due_date,
                          "due_time": due_time, "done": False}
                text = write_task("m14-中文-id", fields)
                self.assertEqual(read_task(text), fields)
                self.assertEqual(calendar_uid(text, "VTODO"), "m14-中文-id")
                task = Calendar.from_ical(text).walk("VTODO")[0]
                actual = task.decoded("DUE") if "DUE" in task else None
                self.assertEqual(actual, expected)
                self.assertEqual(str(task["STATUS"]), "NEEDS-ACTION")
                self.assertEqual(task.walk("VALARM"), [])

    def test_phone_completion_and_reopen_preserve_unmanaged_properties(self):
        fields = read_task(PHONE_TASK)
        self.assertEqual(fields, {"content": "核对材料", "due_date": "2026-12-02",
                                  "due_time": "10:30", "done": False})
        self.assertEqual(write_task("from-phone", fields, PHONE_TASK), PHONE_TASK)
        fields.update(done=True)
        completed = write_task("from-phone", fields, PHONE_TASK, "2026-12-02 11:30:00")
        task = Calendar.from_ical(completed).walk("VTODO")[0]
        self.assertTrue(read_task(completed)["done"])
        self.assertEqual(task["COMPLETED"].dt, datetime(2026, 12, 2, 3, 30, tzinfo=timezone.utc))
        self.assertEqual(str(task["DESCRIPTION"]), "手机备注")
        self.assertEqual(str(task["X-APPLE-TEST"]), "A1")
        self.assertEqual(len(task.walk("VALARM")), 1)
        self.assertEqual(task["DTSTART"].dt.hour, 9)

        fields.update(done=False, due_date="", due_time="")
        reopened = write_task("from-phone", fields, completed)
        reopened_task = Calendar.from_ical(reopened).walk("VTODO")[0]
        self.assertEqual(read_task(reopened), fields)
        self.assertNotIn("COMPLETED", reopened_task)
        self.assertNotIn("DTSTART", reopened_task)
        self.assertNotIn("DUE", reopened_task)
        self.assertEqual(reopened_task["PERCENT-COMPLETE"], 0)

    def test_start_only_phone_reminder_and_status(self):
        text = PHONE_TASK.replace("DUE;TZID=Asia/Shanghai:20261202T103000\r\n", "")
        self.assertEqual(read_task(text)["due_time"], "09:00")
        text = text.replace("STATUS:NEEDS-ACTION", "STATUS:COMPLETED\r\nCOMPLETED:20261202T020000Z")
        self.assertTrue(read_task(text)["done"])
        text = text.replace("STATUS:COMPLETED", "STATUS:NEEDS-ACTION")
        self.assertFalse(read_task(text)["done"])


class CalDAVTests(unittest.TestCase):
    def make_collection(self, *replies):
        session = Mock()
        session.request.side_effect = replies
        return CalDAVCollection(COLLECTION, "owner", "testing-only", "VTODO", session), session

    def test_ensure_creates_and_verifies_task_only_collection(self):
        types = multistatus("/owner/m14/", {
            f"{{{CALDAV}}}supported-calendar-component-set": ET.Element(
                f"{{{CALDAV}}}comp", name="VTODO"),
        })
        dav, session = self.make_collection(response(404), response(201), response(207, types))
        dav.ensure("M14 reminders")
        first, second, third = session.request.call_args_list
        self.assertEqual([first.args[0], second.args[0], third.args[0]],
                         ["PROPFIND", "MKCALENDAR", "PROPFIND"])
        body = ET.fromstring(second.kwargs["data"])
        self.assertEqual(body.tag, f"{{{CALDAV}}}mkcalendar")
        self.assertEqual(body.findtext(f".//{{{DAV}}}displayname"), "M14 reminders")
        self.assertEqual(body.find(f".//{{{CALDAV}}}comp").get("name"), "VTODO")

    def test_verify_never_recreates_a_missing_collection(self):
        dav, session = self.make_collection(response(404))
        with self.assertRaises(CalDAVError):
            dav.verify()
        self.assertEqual(session.request.call_count, 1)

    def test_list_and_conditional_updates_reuse_phone_resource_path(self):
        listing = multistatus("/owner/m14/phone-generated.ics", {
            f"{{{DAV}}}getetag": '"known-version"',
            f"{{{CALDAV}}}calendar-data": PHONE_TASK,
        })
        dav, session = self.make_collection(response(207, listing), response(204), response(201))
        item = dav.list()["from-phone"]
        self.assertEqual(item.etag, '"known-version"')
        self.assertEqual(read_task(item.text)["content"], "核对材料")
        dav.put(item.uid, item.text, previous=item)
        fields = read_task(item.text)
        dav.put("a/new/id", write_task("a/new/id", fields))
        report, update, create = session.request.call_args_list
        self.assertEqual(report.args[0], "REPORT")
        self.assertEqual(report.kwargs["headers"]["Depth"], "1")
        query = ET.fromstring(report.kwargs["data"])
        self.assertEqual([node.get("name") for node in query.iter(f"{{{CALDAV}}}comp-filter")],
                         ["VCALENDAR", "VTODO"])
        self.assertEqual(update.args[1], COLLECTION + "phone-generated.ics")
        self.assertEqual(update.kwargs["headers"]["If-Match"], '"known-version"')
        self.assertEqual(create.kwargs["headers"]["If-None-Match"], "*")
        self.assertEqual(create.args[1].count("/"), COLLECTION.count("/"))
        for call in (report, update, create):
            self.assertFalse(call.kwargs["allow_redirects"])
            self.assertTrue(call.kwargs["verify"])

    def test_conflicts_and_invalid_resources_are_explicit(self):
        for status in (409, 412):
            with self.subTest(status=status):
                dav, _ = self.make_collection(response(status))
                with self.assertRaises(CalDAVConflict):
                    dav.put("from-phone", PHONE_TASK)

        for href in (
            "https://elsewhere.test/owner/m14/phone.ics",
            "/owner/m14-other/phone.ics",
            "/owner/m14/%2e%2e/phone.ics",
            "/owner/m14/%252e%252e.ics",
            "/owner/m14/nested/item.ics",
        ):
            with self.subTest(href=href):
                listing = multistatus(href, {
                    f"{{{DAV}}}getetag": '"etag"',
                    f"{{{CALDAV}}}calendar-data": PHONE_TASK,
                })
                dav, session = self.make_collection(response(207, listing))
                with self.assertRaises(CalDAVError):
                    dav.list()
                self.assertEqual(session.request.call_count, 1)

    def test_recurrence_can_be_listed_without_editing_it_as_a_single_task(self):
        fields = read_task(PHONE_TASK)
        recurring = PHONE_TASK.replace("SUMMARY:核对材料", "SUMMARY:核对材料\r\nRRULE:FREQ=WEEKLY")
        occurrence = (
            "BEGIN:VTODO\r\nUID:from-phone\r\nSUMMARY:另一期\r\n"
            "DTSTAMP:20261201T000000Z\r\nRECURRENCE-ID;TZID=Asia/Shanghai:20261209T090000\r\n"
            "END:VTODO\r\n"
        )
        for text in (recurring, recurring.replace("END:VCALENDAR", occurrence + "END:VCALENDAR")):
            with self.subTest(length=len(text)):
                listing = multistatus("/owner/m14/recurring.ics", {
                    f"{{{DAV}}}getetag": '"etag"',
                    f"{{{CALDAV}}}calendar-data": text,
                })
                dav, _ = self.make_collection(response(207, listing))
                item = dav.list()["from-phone"]
                self.assertEqual(item.text, text)
                with self.assertRaises(CalDAVError):
                    read_task(item.text)
                with self.assertRaises(CalDAVError):
                    write_task(item.uid, fields, prior_text=item.text)

    def test_failed_item_does_not_look_like_an_empty_collection(self):
        listing = multistatus("/owner/m14/phone.ics", {}, "HTTP/1.1 403 Forbidden")
        dav, _ = self.make_collection(response(207, listing))
        with self.assertRaises(CalDAVError):
            dav.list()

    def test_insecure_remote_url_and_wrong_collection_type_are_rejected(self):
        with self.assertRaises(ValueError):
            CalDAVCollection("http://example.test/owner/m14/", "owner", "test", "VTODO")
        types = multistatus("/owner/m14/", {
            f"{{{CALDAV}}}supported-calendar-component-set": ET.Element(
                f"{{{CALDAV}}}comp", name="VEVENT"),
        })
        dav, session = self.make_collection(response(207, types))
        with self.assertRaises(CalDAVError):
            dav.ensure("M14 reminders")
        self.assertEqual(session.request.call_count, 1)


def href_prop(namespace, name, href):
    value = ET.Element(f"{{{DAV}}}href")
    value.text = href
    return {f"{{{namespace}}}{name}": value}


def home_listing(*collections):
    root = ET.Element(f"{{{DAV}}}multistatus")
    for href, name, components in collections:
        item = ET.SubElement(root, f"{{{DAV}}}response")
        ET.SubElement(item, f"{{{DAV}}}href").text = href
        propstat = ET.SubElement(item, f"{{{DAV}}}propstat")
        ET.SubElement(propstat, f"{{{DAV}}}status").text = "HTTP/1.1 200 OK"
        prop = ET.SubElement(propstat, f"{{{DAV}}}prop")
        types = ET.SubElement(prop, f"{{{DAV}}}resourcetype")
        ET.SubElement(types, f"{{{DAV}}}collection")
        if components:
            ET.SubElement(types, f"{{{CALDAV}}}calendar")
            supported = ET.SubElement(prop, f"{{{CALDAV}}}supported-calendar-component-set")
            for component in components:
                ET.SubElement(supported, f"{{{CALDAV}}}comp", name=component)
        if name is not None:
            ET.SubElement(prop, f"{{{DAV}}}displayname").text = name
    return ET.tostring(root, encoding="unicode")


ICLOUD_HOME = "https://p222-caldav.icloud.com.cn:443/1234/calendars/"


class DiscoveryTests(unittest.TestCase):
    def session(self, *replies):
        session = Mock()
        session.request.side_effect = replies
        return session

    def test_icloud_redirect_and_cross_host_home_are_followed(self):
        redirect = Mock(status_code=301, headers={"Location": "https://p01-caldav.icloud.com/"}, content=b"")
        principal = response(207, multistatus("/", href_prop(DAV, "current-user-principal", "/1234/principal/")))
        home = response(207, multistatus("/1234/principal/", href_prop(CALDAV, "calendar-home-set", ICLOUD_HOME)))
        session = self.session(redirect, principal, home)
        self.assertEqual(discover_calendar_home(session, "https://caldav.icloud.com/", "me", "app-pw"),
                         ICLOUD_HOME)
        urls = [call.args[1] for call in session.request.call_args_list]
        self.assertEqual(urls, ["https://caldav.icloud.com/", "https://p01-caldav.icloud.com/",
                                "https://p01-caldav.icloud.com/1234/principal/"])
        for call in session.request.call_args_list:
            self.assertFalse(call.kwargs["allow_redirects"])
            self.assertEqual(call.kwargs["auth"], ("me", "app-pw"))

    def test_credentials_are_not_sent_to_foreign_or_insecure_hosts(self):
        for target in ("https://collector.example/1234/calendars/", "http://p222-caldav.icloud.com.cn/1234/"):
            with self.subTest(target=target):
                principal = response(207, multistatus("/", href_prop(DAV, "current-user-principal", "/1234/p/")))
                home = response(207, multistatus("/1234/p/", href_prop(CALDAV, "calendar-home-set", target)))
                session = self.session(principal, home)
                with self.assertRaises(CalDAVError):
                    discover_calendar_home(session, "https://caldav.icloud.com/", "me", "app-pw")
                self.assertEqual(session.request.call_count, 2)

    def test_wrong_password_is_reported_plainly(self):
        session = self.session(Mock(status_code=401, headers={}, content=b""))
        with self.assertRaisesRegex(CalDAVError, "401"):
            discover_calendar_home(session, "https://caldav.icloud.com/", "me", "wrong")

    def test_existing_list_is_found_by_name_and_type(self):
        listing = home_listing(
            ("/1234/calendars/", None, None),
            ("/1234/calendars/A/", "M14 待办", ["VEVENT"]),
            ("/1234/calendars/B/", "M14 待办", ["VTODO"]),
            ("/1234/calendars/C/", "Reminders", ["VTODO"]),
        )
        session = self.session(response(207, listing))
        url = resolve_collection(session, ICLOUD_HOME, "me", "pw", "M14 待办", "VTODO")
        self.assertEqual(url, ICLOUD_HOME + "B/")
        self.assertEqual(session.request.call_count, 1)

    def test_missing_list_is_created_once_and_duplicates_stop(self):
        empty = home_listing(("/1234/calendars/", None, None))
        created = home_listing(("/1234/calendars/NEW/", "M14 日程", ["VEVENT"]))
        session = self.session(response(207, empty), response(201), response(207, created))
        self.assertEqual(resolve_collection(session, ICLOUD_HOME, "me", "pw", "M14 日程", "VEVENT"),
                         ICLOUD_HOME + "NEW/")
        create = session.request.call_args_list[1]
        self.assertEqual(create.args[0], "MKCALENDAR")
        self.assertTrue(create.args[1].startswith(ICLOUD_HOME))
        self.assertEqual(ET.fromstring(create.kwargs["data"]).find(f".//{{{CALDAV}}}comp").get("name"), "VEVENT")

        twice = home_listing(("/1234/calendars/X/", "M14 日程", ["VEVENT"]),
                             ("/1234/calendars/Y/", "M14 日程", ["VEVENT"]))
        session = self.session(response(207, twice))
        with self.assertRaises(CalDAVError):
            resolve_collection(session, ICLOUD_HOME, "me", "pw", "M14 日程", "VEVENT")
        self.assertEqual(session.request.call_count, 1)

    def test_list_outside_the_home_is_rejected(self):
        listing = home_listing(("/9999/calendars/B/", "M14 待办", ["VTODO"]))
        with self.assertRaises(CalDAVError):
            resolve_collection(self.session(response(207, listing)), ICLOUD_HOME, "me", "pw", "M14 待办", "VTODO")


if __name__ == "__main__":
    unittest.main()
