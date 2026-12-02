import tempfile
import threading
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch
from wsgiref.simple_server import WSGIRequestHandler, make_server

import requests

try:
    from radicale import Application, config
except ImportError:
    Application = None

try:
    from tests.test_m14_events import FakeGitHub as FakeEventGitHub
    from tests.test_todo_chat import FakeGitHub as FakeTodoGitHub
    from scripts.m14_calendar_sync import resolve_collections
    from utils.m14_caldav import (CalDAVCollection, discover_calendar_home, find_collections, read_task,
                                  resolve_collection)
    from utils.m14_calendar_sync import sync_once
    from utils.m14_events import EventLedger, parse_calendar_event
    from utils.todo_chat import TodoChatService
except ImportError as exc:
    raise unittest.SkipTest("M14 calendar tests require integrations/m14/requirements.txt") from exc


class QuietHandler(WSGIRequestHandler):
    def log_request(self, code="-", size="-"):
        pass


def phone_task(uid, title, due, *, done=False):
    lines = [
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Test Phone//Reminders//EN",
        "BEGIN:VTODO", f"UID:{uid}", "DTSTAMP:20261201T020000Z", f"SUMMARY:{title}",
    ]
    if due:
        lines.append(due)
    if done:
        lines.extend(("STATUS:COMPLETED", "COMPLETED:20261201T030000Z", "PERCENT-COMPLETE:100"))
    else:
        lines.extend(("STATUS:NEEDS-ACTION", "PERCENT-COMPLETE:0"))
    return "\r\n".join([*lines, "END:VTODO", "END:VCALENDAR", ""])


def phone_event(uid, start):
    return "\r\n".join((
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Test Phone//Calendar//EN",
        "BEGIN:VEVENT", f"UID:{uid}", "DTSTAMP:20261201T020000Z", f"DTSTART:{start}",
        "SUMMARY:手机新增活动", "END:VEVENT", "END:VCALENDAR", "",
    ))


@unittest.skipIf(Application is None, "Radicale is required for the loopback CalDAV integration test")
class CalendarRoundTripTest(unittest.TestCase):
    user = "test-owner"
    password = "test-only-password"

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="m14-test-caldav-")
        self.addCleanup(temporary.cleanup)
        directory = Path(temporary.name)
        password_file = directory / "users"
        password_file.write_text(f"{self.user}:{self.password}\n", encoding="utf-8")
        configuration = config.load()
        configuration.update({
            "auth": {"type": "htpasswd", "htpasswd_filename": str(password_file),
                     "htpasswd_encryption": "plain", "delay": 0},
            "rights": {"type": "owner_only"},
            "storage": {"filesystem_folder": str(directory / "collections")},
        }, "loopback test")
        server = make_server("127.0.0.1", 0, Application(configuration), handler_class=QuietHandler)
        self.addCleanup(server.server_close)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.shutdown)
        self.origin = f"http://127.0.0.1:{server.server_port}"
        self.phone = requests.Session()
        self.phone.trust_env = False
        self.phone.auth = (self.user, self.password)
        self.addCleanup(self.phone.close)
        self.tasks_url = f"{self.origin}/{self.user}/reminders/"
        self.events_url = f"{self.origin}/{self.user}/calendar/"
        bridge = requests.Session()
        bridge.trust_env = False
        self.addCleanup(bridge.close)
        self.tasks = CalDAVCollection(self.tasks_url, self.user, self.password, "VTODO", session=bridge)
        self.events = CalDAVCollection(self.events_url, self.user, self.password, "VEVENT", session=bridge)
        self.tasks.ensure("M14 待办")
        self.events.ensure("M14 日程")
        test_environment = {"GITHUB_BACKUP_TOKEN": "isolated-test-only"}
        self.todo_remote = FakeTodoGitHub()
        self.event_remote = FakeEventGitHub()
        self.todos = TodoChatService(environ=test_environment, session=self.todo_remote)
        self.ledger = EventLedger(environ=test_environment, session=self.event_remote)
        self.state_path = directory / "sync.json"

    def phone_put(self, url, text, *, new=False):
        condition = {"If-None-Match": "*"}
        if not new:
            current = self.phone.get(url, timeout=5)
            self.assertEqual(200, current.status_code, current.text)
            condition = {"If-Match": current.headers["ETag"]}
        response = self.phone.put(url, data=text.encode("utf-8"), timeout=5,
                                  headers={**condition, "Content-Type": "text/calendar; charset=utf-8"})
        self.assertIn(response.status_code, (201, 204), response.text)

    def sync(self):
        counts = sync_once(self.todos, self.ledger, self.tasks, self.events, self.state_path)
        self.assertEqual(0, counts["conflicts"], counts)
        self.assertEqual(0, counts["invalid"], counts)
        return counts

    def test_discovered_lists_are_remembered_and_used_for_sync(self):
        session = requests.Session()
        session.trust_env = False
        self.addCleanup(session.close)
        account = self.origin + "/"
        state = self.state_path.with_name("discovered.json")
        tasks, events = resolve_collections(session, account, self.user, self.password, state, "scope-a")
        self.assertEqual((self.tasks_url, self.events_url), (tasks.url, events.url))
        self.assertTrue(state.with_name("discovered.collections.json").is_file())
        with patch("scripts.m14_calendar_sync.discover_calendar_home", side_effect=AssertionError("rediscovered")):
            again = resolve_collections(session, account, self.user, self.password, state, "scope-a")
        self.assertEqual((tasks.url, events.url), (again[0].url, again[1].url))
        with self.assertRaises(ValueError):
            resolve_collections(session, account, self.user, self.password, state, "scope-b")

        home = discover_calendar_home(session, account, self.user, self.password)
        created = resolve_collection(session, home, self.user, self.password, "M14 新列表", "VTODO")
        self.assertEqual([created], find_collections(session, home, self.user, self.password, "M14 新列表", "VTODO"))
        self.assertEqual(created, resolve_collection(session, home, self.user, self.password, "M14 新列表", "VTODO"))

        todo = self.todos.add("发现后同步", str(uuid.uuid4()), "2026-12-03", "")["items"][0]
        tasks.verify()
        events.verify()
        counts = sync_once(self.todos, self.ledger, tasks, events, state)
        self.assertEqual(1, counts["tasks_to_phone"])
        self.assertEqual("发现后同步", read_task(self.tasks.list()[todo["uid"]].text)["content"])

    def phone_delete(self, url):
        response = self.phone.delete(url, timeout=5)
        self.assertIn(response.status_code, (200, 204), response.text)

    def test_removals_follow_both_ways_but_keep_completions_and_newer_edits(self):
        add = lambda text: self.todos.add(text, str(uuid.uuid4()), "2026-12-03", "")["items"][0]
        removed_on_phone, removed_in_m14, completed, edited = (add(t) for t in ("手机删", "网页删", "完成后清除", "网页改"))
        meeting = self.ledger.add("手机删的会议", str(uuid.uuid4()), "2026-12-04T14:00", "2026-12-04T15:00")["item"]
        self.sync()
        self.sync()
        phone_items = self.tasks.list()

        self.phone_delete(phone_items[removed_on_phone["uid"]].url)
        self.phone_delete(self.events.list()[meeting["uid"]].url)
        _, sha = self.todos.calendar_snapshot()
        self.todos.apply_calendar_changes(sha, {}, deletes=[removed_in_m14["uid"]])
        done_text = phone_task(completed["uid"], "完成后清除", "DUE;VALUE=DATE:20261203", done=True)
        self.phone_put(phone_items[completed["uid"]].url, done_text)
        self.phone_delete(phone_items[edited["uid"]].url)
        current = next(i for i in self.todos.list()["items"] if i["uid"] == edited["uid"])
        self.todos.update(edited["uid"], current["revision"], content="网页改了标题")

        counts = self.sync()
        self.assertEqual((2, 1, 1), (counts["removed_in_m14"], counts["removed_on_phone"], counts["tasks_to_m14"]))
        records = self.todos.calendar_snapshot()[0]
        self.assertEqual("deleted", records[removed_on_phone["uid"]]["status"])
        self.assertEqual("done", records[completed["uid"]]["status"])
        self.assertEqual([], self.ledger.list()["items"])
        self.assertNotIn(removed_in_m14["uid"], self.tasks.list())

        # Clearing the completed reminder on the phone keeps the M14 completion and does not resend it.
        self.phone_delete(self.tasks.list()[completed["uid"]].url)
        counts = self.sync()
        self.assertEqual(0, counts["removed_in_m14"])
        self.assertEqual("done", self.todos.calendar_snapshot()[0][completed["uid"]]["status"])
        # The title edited in M14 after the phone removal wins and is sent back to the phone.
        self.assertEqual(1, counts["tasks_to_phone"])
        self.assertEqual("网页改了标题", read_task(self.tasks.list()[edited["uid"]].text)["content"])
        self.assertNotIn(completed["uid"], self.tasks.list())
        self.assertFalse(any(self.sync().values()))

    def test_sudden_mass_removal_is_held(self):
        uids = [self.todos.add(f"批量{i}", str(uuid.uuid4()), "", "")["items"][0]["uid"] for i in range(12)]
        self.sync()
        self.sync()
        for item in self.tasks.list().values():
            self.phone_delete(item.url)
        counts = sync_once(self.todos, self.ledger, self.tasks, self.events, self.state_path)
        self.assertEqual(12, counts["held"])
        self.assertEqual(0, counts["removed_in_m14"])
        records = self.todos.calendar_snapshot()[0]
        self.assertTrue(all(records[uid]["status"] == "pending" for uid in uids))

    def test_new_items_both_directions_and_no_duplicates(self):
        todo = self.todos.add("电脑新增待办", str(uuid.uuid4()), "2026-12-03", "14:30")["items"][0]
        event = self.ledger.add("电脑新增会议", str(uuid.uuid4()), "2026-12-04T14:00", "2026-12-04T15:00")["item"]
        phone_todo_url = self.tasks_url + "phone-todo.ics"
        phone_event_url = self.events_url + "phone-event.ics"
        self.phone_put(phone_todo_url, phone_task("test-phone-todo", "手机新增待办", "DUE;VALUE=DATE:20261208"),
                       new=True)
        self.phone_put(phone_event_url, phone_event("test-phone-event", "20261205T013000Z"), new=True)

        counts = self.sync()
        self.assertEqual([1, 1, 1, 1], [counts[key] for key in (
            "tasks_to_m14", "tasks_to_phone", "events_to_m14", "events_to_phone")])
        self.assertEqual({"content": "电脑新增待办", "due_date": "2026-12-03", "due_time": "14:30", "done": False},
                         read_task(self.tasks.list()[todo["uid"]].text))
        from_phone = next(item for item in self.todos.calendar_snapshot()[0].values() if item["uid"] != todo["uid"])
        self.assertEqual(("手机新增待办", "2026-12-08", ""),
                         (from_phone["content"], from_phone["due_date"], from_phone["due_time"]))
        remote_event = parse_calendar_event(self.events.list()[event["uid"]].text)[1]
        self.assertEqual("电脑新增会议", str(remote_event["SUMMARY"]))
        self.assertEqual("2026-12-05T09:30:00+08:00", self.ledger.list("2026-12-05")["items"][0]["start"])
        history_before = (self.todo_remote.writes, self.event_remote.writes)
        for _ in range(2):
            self.assertFalse(any(self.sync().values()))
        self.assertEqual(history_before, (self.todo_remote.writes, self.event_remote.writes))
        self.assertEqual(2, len(self.tasks.list()))
        self.assertEqual(2, len(self.events.list()))

    def test_phone_complete_reopen_and_reschedule_write_back(self):
        todo_uid = "test-phone-todo"
        event_uid = "test-phone-event"
        todo_url = self.tasks_url + "phone-todo.ics"
        event_url = self.events_url + "phone-event.ics"
        self.phone_put(todo_url, phone_task(todo_uid, "学院月报", None), new=True)
        self.phone_put(event_url, phone_event(event_uid, "20261205T013000Z"), new=True)
        self.sync()
        todo = next(iter(self.todos.calendar_snapshot()[0].values()))
        self.assertEqual("", todo["due_date"])

        self.phone_put(todo_url, phone_task(todo_uid, "学院月报修订稿", "DUE:20261206T090000Z", done=True))
        self.phone_put(event_url, phone_event(event_uid, "20261205T023000Z"))
        self.sync()
        done = self.todos.calendar_snapshot()[0][todo["uid"]]
        self.assertEqual(("学院月报修订稿", "2026-12-06", "17:00", "done", True),
                         (done["content"], done["due_date"], done["due_time"], done["status"], done["is_archived"]))
        self.assertTrue(done["completed_at"])
        event = self.ledger.list()["items"][0]
        self.assertEqual("2026-12-05T10:30:00+08:00", event["start"])

        self.phone_put(todo_url, phone_task(todo_uid, "学院月报修订稿", None))
        self.sync()
        reopened = self.todos.calendar_snapshot()[0][todo["uid"]]
        self.assertEqual(("", "", "pending", False, ""),
                         (reopened["due_date"], reopened["due_time"], reopened["status"],
                          reopened["is_archived"], reopened["completed_at"]))

        current = self.todos.list(view="list")["items"][0]
        completed = self.todos.update(todo["uid"], current["revision"], done=True)["item"]
        self.sync()
        mirrored = self.phone.get(todo_url, timeout=5)
        self.assertEqual(200, mirrored.status_code, mirrored.text)
        self.assertTrue(read_task(mirrored.content.decode("utf-8"))["done"])
        self.todos.update(todo["uid"], completed["revision"], done=False)
        self.sync()
        mirrored = self.phone.get(todo_url, timeout=5)
        self.assertEqual(200, mirrored.status_code, mirrored.text)
        self.assertFalse(read_task(mirrored.content.decode("utf-8"))["done"])

        self.ledger.update(event_uid, event["revision"], start="2026-12-05T13:30+08:00")
        self.sync()
        changed_event = parse_calendar_event(self.events.list()[event_uid].text)[1]
        self.assertEqual("2026-12-05T05:30:00+00:00", changed_event.decoded("DTSTART").isoformat())
        self.assertFalse(any(self.sync().values()))

    def test_retry_after_partial_write_merges_independent_edits_and_holds_conflict(self):
        todo = self.todos.add("原始待办", str(uuid.uuid4()), "2026-12-03", "14:30")["items"][0]
        uid = todo["uid"]
        self.sync()
        todo_url = self.tasks.list()[uid].url
        self.todos.update(uid, todo["revision"], content="电脑改标题")
        self.phone_put(todo_url, phone_task(uid, "原始待办", "DUE:20261206T090000Z"))

        with patch.object(self.tasks, "put", side_effect=requests.ConnectionError("simulated network failure")):
            with self.assertRaises(requests.ConnectionError):
                self.sync()
        merged_on_m14 = self.todos.calendar_snapshot()[0][uid]
        self.assertEqual(("电脑改标题", "2026-12-06"), (merged_on_m14["content"], merged_on_m14["due_date"]))
        self.assertEqual("原始待办", read_task(self.tasks.list()[uid].text)["content"])

        self.phone_put(todo_url, phone_task(uid, "原始待办", "DUE:20261207T100000Z"))
        self.sync()
        merged = self.todos.list()["items"][0]
        self.assertEqual(("电脑改标题", "2026-12-07", "18:00"),
                         (merged["content"], merged["due_date"], merged["due_time"]))
        self.assertEqual("电脑改标题", read_task(self.tasks.list()[uid].text)["content"])

        self.todos.update(uid, merged["revision"], content="第二次电脑改标题")
        self.phone_put(todo_url, phone_task(uid, "手机改标题", "DUE:20261207T100000Z"))
        result = sync_once(self.todos, self.ledger, self.tasks, self.events, self.state_path)
        self.assertEqual(1, result["conflicts"])
        self.assertEqual("第二次电脑改标题", self.todos.calendar_snapshot()[0][uid]["content"])
        self.assertEqual("手机改标题", read_task(self.tasks.list()[uid].text)["content"])
