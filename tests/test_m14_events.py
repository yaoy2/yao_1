import base64
import hashlib
import json
import unittest
import uuid

try:
    from utils.m14_events import EventLedger, REPO_PATH, parse_calendar_event
except ModuleNotFoundError as exc:
    if exc.name != "icalendar":
        raise
    raise unittest.SkipTest("M14 calendar tests require integrations/m14/requirements.txt") from exc


class Response:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self.payload = payload

    def json(self):
        return self.payload


class FakeGitHub:
    def __init__(self):
        self.content = None
        self.writes = 0
        self.reject_write = False

    @property
    def sha(self):
        return hashlib.sha256(self.content.encode("utf-8")).hexdigest() if self.content is not None else None

    def get(self, url, **kwargs):
        if not url.endswith(f"/repos/yaoy2/yao_1-data/contents/{REPO_PATH}"):
            raise AssertionError(f"Wrong data target: {url}")
        if self.content is None:
            return Response(404, {})
        return Response(200, {"sha": self.sha, "content": base64.b64encode(self.content.encode("utf-8")).decode()})

    def put(self, url, *, json, **kwargs):
        if self.reject_write or json.get("sha") != self.sha:
            return Response(409, {})
        self.content = base64.b64decode(json["content"]).decode("utf-8")
        self.writes += 1
        return Response(200, {"content": {"sha": self.sha}})


def phone_event(*, uid="phone-event", summary="手机创建"):
    return "\r\n".join((
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Example//Phone Calendar//EN",
        "X-WR-CALNAME:M14", "BEGIN:VEVENT", f"UID:{uid}", "DTSTAMP:20261201T010000Z",
        "DTSTART:20261205T010000Z", "DTEND:20261205T023000Z", f"SUMMARY:{summary}",
        "LOCATION:会议室", "DESCRIPTION:手机备注", "X-APPLE-STRUCTURED-LOCATION:geo:1,2",
        "BEGIN:VALARM", "TRIGGER:-PT15M", "ACTION:DISPLAY", "DESCRIPTION:会前提醒", "END:VALARM",
        "END:VEVENT", "END:VCALENDAR", "",
    ))


class EventLedgerTest(unittest.TestCase):
    def setUp(self):
        self.remote = FakeGitHub()
        self.ledger = EventLedger(environ={"GITHUB_BACKUP_TOKEN": "test-only"}, session=self.remote)

    def test_first_add_and_retry_do_not_create_duplicates(self):
        request_id = str(uuid.uuid4())
        self.assertEqual(({}, None), self.ledger.read())
        item = self.ledger.add("例会", request_id, "2026-12-04T14:00", "2026-12-04T15:30+08:00")
        retry = self.ledger.add("例会", request_id, "2026-12-04T06:00Z", "2026-12-04T07:30Z")
        self.assertTrue(item["created"])
        self.assertFalse(retry["created"])
        self.assertEqual(item["item"], retry["item"])
        self.assertEqual("2026-12-04T14:00:00+08:00", item["item"]["start"])
        self.assertEqual("2026-12-04T15:30:00+08:00", item["item"]["end"])
        self.assertEqual(1, self.remote.writes)
        with self.assertRaisesRegex(ValueError, "请求标识"):
            self.ledger.add("改了标题", request_id, "2026-12-04T14:00", "2026-12-04T15:30")

    def test_date_only_and_start_only_and_exclusive_end(self):
        first = self.ledger.add("全天活动", str(uuid.uuid4()), "2026-12-04", "2026-12-06")["item"]
        second = self.ledger.add("单日活动", str(uuid.uuid4()), "2026-12-05")["item"]
        third = self.ledger.add("准点开始", str(uuid.uuid4()), "2026-12-06T00:00+08:00")["item"]
        self.assertTrue(first["all_day"])
        self.assertEqual("2026-12-06", first["end"])
        self.assertIsNone(second["end"])
        self.assertIsNone(third["end"])
        self.assertEqual([first["uid"], second["uid"]], [item["uid"] for item in self.ledger.list(
            "2026-12-05", "2026-12-06")["items"]])
        self.assertEqual([third], self.ledger.list("2026-12-06", "2026-12-07")["items"])
        first_page = self.ledger.list(limit=2)
        self.assertEqual((3, 2), (first_page["total"], first_page["next_offset"]))
        self.assertEqual([third], self.ledger.list(offset=first_page["next_offset"])["items"])

    def test_phone_record_stays_unchanged_until_an_edit_and_extras_survive(self):
        original = phone_event()
        self.ledger.write({"phone-event": original}, None)
        self.assertEqual({"phone-event": original}, self.ledger.read()[0])
        item = self.ledger.list()["items"][0]
        self.assertEqual(("手机创建", "会议室", "手机备注"), (item["title"], item["location"], item["notes"]))
        same = self.ledger.update(item["uid"], item["revision"], title=item["title"])["item"]
        self.assertEqual(item, same)
        self.assertEqual(1, self.remote.writes)
        changed = self.ledger.update(item["uid"], item["revision"], title="调整会议", start="2026-12-05T16:00",
                                     notes="第一行\n第二行", location="")["item"]
        self.assertEqual("2026-12-05T17:30:00+08:00", changed["end"])
        self.assertEqual("", changed["location"])
        ics, _ = self.ledger.read()
        calendar, event = parse_calendar_event(ics["phone-event"])
        self.assertEqual("M14", str(calendar["X-WR-CALNAME"]))
        self.assertEqual("geo:1,2", str(event["X-APPLE-STRUCTURED-LOCATION"]))
        self.assertEqual(1, len(event.walk("VALARM")))
        self.assertEqual("第一行\n第二行", self.ledger.list()["items"][0]["notes"])

    def test_phone_edit_invalidates_chat_revision_and_preserves_remote_updates(self):
        self.ledger.write({"phone-event": phone_event()}, None)
        stale = self.ledger.list()["items"][0]
        events, sha = self.ledger.read()
        events["phone-event"] = phone_event(summary="手机改过")
        self.ledger.write(events, sha)
        with self.assertRaisesRegex(RuntimeError, "已变化"):
            self.ledger.update(stale["uid"], stale["revision"], notes="本机陈旧写入")
        with self.assertRaisesRegex(RuntimeError, "远端数据已更新"):
            self.ledger.write({}, sha)
        self.remote.reject_write = True
        with self.assertRaisesRegex(RuntimeError, "HTTP 409"):
            self.ledger.add("并发提交", str(uuid.uuid4()), "2026-12-05")
        self.assertEqual("手机改过", self.ledger.list()["items"][0]["title"])
        self.assertEqual(2, self.remote.writes)

    def test_invalid_backup_and_events_never_get_written(self):
        for ics in ("BEGIN:VCALENDAR\nEND:VCALENDAR", phone_event(uid="mismatched"),
                    phone_event().replace("DTEND:20261205T023000Z", "DTEND:20261204T023000Z")):
            with self.subTest(ics=ics), self.assertRaises(ValueError):
                self.ledger.write({"phone-event": ics}, None)
        self.remote.content = json.dumps({"version": 1, "events": {"phone-event": "broken"}})
        with self.assertRaisesRegex(RuntimeError, "账本格式无效"):
            self.ledger.add("禁止覆盖", str(uuid.uuid4()), "2026-12-04")
        self.assertEqual(0, self.remote.writes)

    def test_preserve_same_uid_recurrence_overrides_and_reject_different_uids(self):
        recurrence = (
            "BEGIN:VEVENT\r\nUID:phone-event\r\nRECURRENCE-ID:20261212T010000Z\r\n"
            "DTSTAMP:20261201T010000Z\r\nDTSTART:20261212T030000Z\r\nSUMMARY:移动一次会议\r\nEND:VEVENT\r\n"
        )
        ics = phone_event().replace("SUMMARY:", "RRULE:FREQ=WEEKLY\r\nSUMMARY:", 1)
        ics = ics.replace("END:VCALENDAR", recurrence + "END:VCALENDAR")
        self.ledger.write({"phone-event": ics}, None)
        item = self.ledger.list()["items"][0]
        with self.assertRaisesRegex(ValueError, "重复日程"):
            self.ledger.update(item["uid"], item["revision"], start="2026-12-05T10:00")
        self.ledger.update(item["uid"], item["revision"], location="新地点")
        saved, _ = self.ledger.read()
        self.assertIn("RECURRENCE-ID:", saved["phone-event"])
        with self.assertRaises(ValueError):
            parse_calendar_event(ics.replace("UID:phone-event\r\nRECURRENCE-ID", "UID:other\r\nRECURRENCE-ID"))


if __name__ == "__main__":
    unittest.main()
