import datetime
import json
from pathlib import Path
import unittest

from scripts import market_watch_snapshot as snap

ROOT = Path(__file__).resolve().parents[1]
SCHEDULE_PATH = ROOT / "config" / "m35_watch_schedule.json"


class TestM35WatchScheduleConfig(unittest.TestCase):
    def test_schedule_blueprint_structure_and_slots(self):
        cfg = json.loads(SCHEDULE_PATH.read_text(encoding="utf-8"))
        self.assertEqual(cfg["module"], "M35")
        self.assertEqual(cfg["weekdays"], [1, 2, 3, 4, 5])
        self.assertTrue(cfg["binding_policy"]["bindToCurrentThread"])
        self.assertTrue(cfg["binding_policy"]["freshSession"])

        slots = [t["slot"] for t in cfg["tasks"]]
        self.assertEqual(
            slots,
            [
                "09:30", "10:00", "10:30", "11:00", "11:30",
                "13:00", "13:30", "14:00", "14:30", "14:45",
                "15:00", "16:30",
            ],
        )
        titles = [t["title"] for t in cfg["tasks"]]
        self.assertEqual(len(titles), len(set(titles)))

        for task in cfg["tasks"]:
            self.assertIn("scripts/market_watch_snapshot.py", task["prompt"])
            if task["mode"] in ("intraday_watch", "close_flash"):
                self.assertIn(f"--slot {task['slot']}", task["prompt"])
                self.assertNotIn("delegate_task", task["prompt"])
            elif task["mode"] == "post_market_review":
                self.assertEqual(task["slot"], "16:30")
                self.assertIn("orchestrator_capabilities", task["prompt"])
                self.assertIn("delegate_task", task["prompt"])
                self.assertIn("gpt-6.2-sol", task["prompt"])
                self.assertIn("publish_market_review.py", task["prompt"])


class TestMarketWatchSnapshotHelpers(unittest.TestCase):
    def test_front_month_cffex_contract_rollover(self):
        # Dec 2026: 3rd Friday is 2026-12-18
        self.assertEqual(snap.third_friday(2026, 12), datetime.date(2026, 12, 18))
        self.assertEqual(snap.front_month_cffex_code(datetime.date(2026, 12, 1)), "2612")
        self.assertEqual(snap.front_month_cffex_code(datetime.date(2026, 12, 18)), "2612")
        self.assertEqual(snap.front_month_cffex_code(datetime.date(2026, 12, 19)), "2701")
        self.assertEqual(snap.front_month_cffex_code(datetime.date(2026, 12, 21)), "2701")

    def test_extract_tickers_from_entry(self):
        fake_entry = {
            "payload": {
                "tactical_playbook": {
                    "focus_summary": "盯 03308.HK 与 300308，兼顾 688525、002281 和指数 000001",
                    "scenarios": [{"action": "观察 300469 与 300308"}],
                },
                "predictions": [
                    {"statement": "跟踪 688525 与 03308.HK"},
                ],
            }
        }
        a_codes, hk_codes = snap.extract_tickers_from_entry(fake_entry)
        self.assertEqual(a_codes, ["300308", "688525", "002281", "300469"])
        self.assertEqual(hk_codes, ["03308"])

    def test_compute_vwap_star_vs_main_board(self):
        # Main/ChiNext: volume is in lots (100 shares)
        self.assertEqual(snap.compute_vwap(500_000_000.0, 10_000.0, is_star_board=False), 500.0)
        # STAR board (688xxx): volume is in shares
        self.assertEqual(snap.compute_vwap(148_000_000.0, 1_000_000.0, is_star_board=True), 148.0)
        self.assertIsNone(snap.compute_vwap(0.0, 0.0, is_star_board=False))

    def test_compute_yod_turnover_and_projection(self):
        today_rows = ["0930 3650 100 10000000000", "1030 3655 500 900000000000"]
        prev_rows = [
            "0930 3660 120 12000000000",
            "1030 3665 600 1000000000000",
            "1500 3674 1500 2300000000000",
        ]
        res = snap.compute_yod_turnover(today_rows, prev_rows)
        self.assertEqual(res["minute"], "1030")
        self.assertEqual(res["today_yi"], 9000.0)
        self.assertEqual(res["prev_same_minute_yi"], 10000.0)
        self.assertEqual(res["yod_change_pct"], -10.0)
        self.assertEqual(res["projected_full_day_yi"], 20700.0)

    def test_render_markdown_non_trading_day(self):
        md = snap.render_markdown(
            {
                "snapshot_time": "2026-12-05 09:30:05",
                "slot": "09:30",
                "today": "2026-12-05",
                "sh000001_quote_date": "20261204",
                "is_trading_day": False,
            }
        )
        self.assertIn("非 A 股交易日", md)
        self.assertIn("20261204", md)


if __name__ == "__main__":
    unittest.main()
