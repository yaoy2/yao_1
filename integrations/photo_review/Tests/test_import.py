import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from import_report import build_index


class ImportTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.report = Path(temp.name) / "sample.html"
        self.source = Path(temp.name) / "sample.jsonl"
        self.assets = [
            dict(i=i, id=ident, type=2, w=120, h=120, dur=5, albums=[],
                 resources=[dict(type=2, size=700, name="same.mov")])
            for i, ident in enumerate(("first", "second"))
        ]
        self.report_data = dict(
            a=[["same.mov", "无日期", 700, "视频", 120, 120, "V", [], 5]] * 2,
            g=[[[1, 0], "视频待核", 0]], p=[],
        )

    def build(self):
        self.report.write_text('<script type="application/json" id="data">' +
                               json.dumps(self.report_data) + '</script>')
        self.source.write_text("".join(json.dumps(a) + "\n" for a in self.assets))
        return build_index(self.report, self.source)

    def test_per_item_mapping(self):
        result = self.build()
        self.assertEqual(result["groups"][0]["members"], ["second", "first"])
        self.assertEqual([a["number"] for a in result["items"]], [1, 2])

    def test_refuse_mismatched_or_duplicate_assets(self):
        self.assets[0]["id"] = "second"
        with self.assertRaises(ValueError):
            self.build()
        self.assets[0]["id"] = "first"
        self.assets[1]["resources"][0]["size"] += 1
        with self.assertRaises(ValueError):
            self.build()

    def test_refuse_bad_groups(self):
        for ids in ([-1, 0], [0, 0], [1, 2], [0]):
            self.report_data["g"][0][0] = ids
            with self.assertRaises(ValueError):
                self.build()
