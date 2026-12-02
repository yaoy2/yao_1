import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

try:
    from scripts import m14_calendar_sync as worker
except ImportError as exc:
    raise unittest.SkipTest("M14 calendar tests require integrations/m14/requirements.txt") from exc
from utils.m14_caldav import CalDAVError


class CalendarWorkerTest(unittest.TestCase):
    def test_only_read_requests_are_retried(self):
        with worker.caldav_session("https://caldav.icloud.com/") as session:
            retry = session.get_adapter("https://p1-caldav.icloud.com.cn/").max_retries
        self.assertEqual(2, retry.total)
        self.assertIn("PROPFIND", retry.allowed_methods)
        self.assertIn("REPORT", retry.allowed_methods)
        for method in ("PUT", "DELETE", "MKCALENDAR"):
            self.assertNotIn(method, retry.allowed_methods)

    def test_failed_round_retries_soon_and_success_waits_full_interval(self):
        todos = Mock(secrets={}, environ={}, session=None)
        backup = {"enabled": True, "repo": "yaoy2/yao_1-data", "branch": "main"}
        counts = dict.fromkeys(("tasks_to_m14", "tasks_to_phone", "events_to_m14", "events_to_phone",
                                "conflicts", "unlinked", "invalid"), 0)
        with tempfile.TemporaryDirectory() as directory, \
                patch.dict("os.environ", {"M14_CALDAV_USERNAME": "me", "M14_CALDAV_PASSWORD": "pw"}), \
                patch.object(worker, "local_service", return_value=todos), \
                patch.object(worker.github_backup_sync, "get_backup_sync_config", return_value=backup), \
                patch.object(worker, "EventLedger"), \
                patch.object(worker, "resolve_collections", return_value=(Mock(), Mock())), \
                patch.object(worker, "sync_once", side_effect=[CalDAVError("CalDAV 连接中断"), counts]), \
                patch.object(worker.time, "sleep", side_effect=[None, KeyboardInterrupt]) as sleep, \
                patch("sys.stderr"):
            result = worker.main(["--state", str(Path(directory) / "state.json")])
        self.assertEqual(130, result)
        self.assertEqual([120, 1800], [call.args[0] for call in sleep.call_args_list])


if __name__ == "__main__":
    unittest.main()
