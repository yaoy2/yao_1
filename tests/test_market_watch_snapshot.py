import datetime
import json
from pathlib import Path
import unittest
from unittest.mock import patch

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

    def test_render_markdown_handles_missing_quote_fields_gracefully(self):
        md = snap.render_markdown(
            {
                "snapshot_time": "2026-12-01 10:30:00",
                "slot": "10:30",
                "today": "2026-12-01",
                "is_trading_day": True,
                "futures_month": "2612",
                "playbook": {"ok": True, "date": "2026-11-30", "target_window": "次日", "focus_summary": "盯量能"},
                "turnover": {
                    "minute": None,
                    "sh_yi": None,
                    "sz_yi": 4500.0,
                    "two_market_yi": None,
                    "three_market_yi": None,
                    "prev_same_minute_two_yi": None,
                    "yod_change_pct": None,
                    "projected_full_day_two_yi": None,
                },
                "breadth": {"ok": False, "message": "timeout"},
                "indices": {
                    "sh000001": {
                        "name": "上证指数",
                        "last": 3650.0,
                        "pct": None,
                        "open": None,
                        "open_pct": None,
                        "high": 3660.0,
                        "low": None,
                        "amount_yi": None,
                    }
                },
                "futures": {
                    "IF2612": {
                        "last": 4200.0,
                        "pct": None,
                        "basis": None,
                        "oi": 100000,
                        "oi_change": None,
                    }
                },
                "hk": {
                    "03308": {"name": "金鹰商贸", "last": None, "pct": None, "low": None, "high": None},
                },
                "macro": {"HKDCNY": {"last": 0.92}, "A50": {"last": None}},
                "tracked_stocks": {
                    "300308": {
                        "name": "中际旭创",
                        "last": None,
                        "pct": None,
                        "open": None,
                        "open_pct": None,
                        "low": None,
                        "high": None,
                        "vwap": None,
                        "amount_yi": None,
                        "turnover_pct": None,
                        "bid1_yi": None,
                        "yod": {},
                    }
                },
                "global": {"us.DJI": {"name": "道琼斯", "last": 44000.0, "pct": None}},
            }
        )
        self.assertIn("IF2612", md)
        self.assertIn("基差 **`-`**", md)
        self.assertIn("中际旭创", md)
        self.assertIn("道琼斯", md)
        self.assertNotIn("None%", md)
        self.assertNotIn("None亿", md)

    def test_load_latest_playbook_rejects_failed_integrity_check(self):
        fake_index = {
            "ok": True,
            "index": {
                "entries": [
                    {"date": "2026-11-30", "sealed_at": "2026-11-30T21:00:00+08:00"},
                ]
            },
        }
        tampered_entry = {
            "ok": True,
            "entry": {
                "date": "2026-11-30",
                "sealed_at": "2026-11-30T21:00:00+08:00",
                "payload": {
                    "tactical_playbook": {"focus_summary": "盯 300308 与 03308.HK"},
                    "predictions": [],
                },
            },
            "integrity": {"ok": False, "computed_sha256": "0" * 64, "issues": ["正文 SHA-256 与档案封存哈希不一致"]},
        }
        with patch.object(snap.cloud, "load_index", return_value=fake_index), \
                patch.object(snap.cloud, "load_entry", return_value=tampered_entry):
            res = snap.load_latest_playbook()
        self.assertFalse(res["ok"])
        self.assertIn("完整性校验失败", res["message"])
        self.assertNotIn("extracted_a_codes", res)
        self.assertNotIn("extracted_hk_codes", res)

    def test_watchlist_validation_and_spec_parsing(self):
        from utils import market_review as review

        self.assertEqual(review.normalize_watchlist_code("sh600000"), "600000")
        self.assertEqual(review.normalize_watchlist_code("sz300001"), "300001")
        self.assertEqual(review.normalize_watchlist_code("00700.hk"), "00700.HK")
        with self.assertRaises(ValueError):
            review.normalize_watchlist_code("INVALID")

        parsed = snap.parse_watchlist_spec("600000:测试标的:核心观察")
        self.assertEqual(parsed, {"code": "600000", "name": "测试标的", "note": "核心观察"})

        wl = review.validate_watchlist(
            {
                "schema_version": 1,
                "updated_at": "2026-12-02T11:00:00+08:00",
                "items": [
                    {"code": "sh600000", "name": "示例A"},
                    {"code": "600000", "name": "重复应去重"},
                    {"code": "00700.hk", "name": "示例HK"},
                ],
            }
        )
        self.assertEqual([it["code"] for it in wl["items"]], ["600000", "00700.HK"])

    def test_load_private_watchlist_and_star_rendering(self):
        fake_wl = {
            "ok": True,
            "watchlist": {
                "schema_version": 1,
                "updated_at": "2026-12-02T11:05:00+08:00",
                "items": [
                    {"code": "600000", "name": "示例A", "note": "", "added_at": ""},
                    {"code": "00700.HK", "name": "示例HK", "note": "", "added_at": ""},
                ],
            },
        }
        with patch.object(snap.cloud, "load_watchlist", return_value=fake_wl):
            res = snap.load_private_watchlist()
        self.assertTrue(res["ok"])
        self.assertEqual(res["a_codes"], ["600000"])
        self.assertEqual(res["hk_codes"], ["00700"])

        md = snap.render_markdown(
            {
                "snapshot_time": "2026-12-02 11:05:00",
                "slot": "11:00",
                "today": "2026-12-02",
                "is_trading_day": True,
                "futures_month": "2612",
                "playbook": {"ok": True, "date": "2026-12-01", "target_window": "次日", "focus_summary": "盯量能"},
                "watchlist": {"ok": True, "a_codes": ["600000"], "hk_codes": []},
                "turnover": {},
                "breadth": {"ok": False},
                "indices": {},
                "futures": {},
                "hk": {},
                "macro": {},
                "tracked_stocks": {
                    "600000": {
                        "name": "示例A",
                        "last": 10.0,
                        "pct": 1.25,
                        "open": 9.9,
                        "open_pct": 0.2,
                        "low": 9.8,
                        "high": 10.1,
                        "vwap": 9.95,
                        "amount_yi": 1.2,
                        "turnover_pct": 0.5,
                        "bid1_yi": 0.0,
                        "yod": {"yod_change_pct": 12.3},
                    }
                },
                "global": {},
            }
        )
        self.assertIn("私有自选股 ★", md)
        self.assertIn("`600000` ★", md)

    def test_kline_profile_and_stock_archetype_classification(self):
        # Construct 16 synthetic daily bars with ~12% daily range and -40% drawdown from 60D high
        klines = [["2026-10-01", "50.0", "50.0", "52.0", "48.0", "10000"]]
        price = 32.0
        for day in range(2, 17):
            hi = round(price * 1.06, 2)
            lo = round(price * 0.94, 2)
            klines.append([f"2026-11-{day:02d}", str(price), str(price), str(hi), str(lo), "20000"])
        prof = snap.compute_kline_profile(klines, last_price=31.2)
        self.assertEqual(prof["high60"], 52.0)
        self.assertEqual(prof["drawdown60_pct"], -40.0)
        self.assertGreaterEqual(prof["atr14_pct"], 11.0)

        thin_tag = snap.classify_stock_archetype({"float_mcap_yi": 75.0, "bid5_wan": 50.0, "ask5_wan": 80.0}, prof)
        self.assertEqual(thin_tag, "D·高波薄盘")

        inst_tag = snap.classify_stock_archetype(
            {"float_mcap_yi": 2000.0, "bid5_wan": 1500.0, "ask5_wan": 1600.0},
            {"atr14_pct": 4.2},
        )
        self.assertEqual(inst_tag, "A·机构大票")

        def_tag = snap.classify_stock_archetype(
            {"float_mcap_yi": 5000.0, "bid5_wan": 3000.0, "ask5_wan": 2800.0},
            {"atr14_pct": 2.1},
        )
        self.assertEqual(def_tag, "E·低波权重")


if __name__ == "__main__":
    unittest.main()
