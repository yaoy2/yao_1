import csv
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

import audit


class AuditTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.folder = Path(d.name)
        self.store = self.folder / "test-status"
        self.store.mkdir()
        self.shots = self.folder / "全部截图"
        self.shots.mkdir()
        self.files = []
        self.entries = []
        self.hints = []
        for i in (1, 2):
            row = dict(id=f"test{i}", version="abc", favorite=i == 1, edited=i == 2, width=10,
                       height=20, expected=6, date=f"2026-01-0{i} 00:00:00", source="system")
            self.files.append(row)
            name = f"2026010{i}_test.png"
            data = b"sample"
            (self.shots / name).write_bytes(data)
            record = dict(file=name, key=f"test{i}-abc", width=10, height=20, bytes=len(data),
                          sha=hashlib.sha256(data).hexdigest())
            self.entries.append(record)
            self.hints.append(dict(key=record["key"], sha=record["sha"], kind="text", douyin=True))
        self.save("screens.json", self.files)
        self.save("status.json", dict(phase="complete", fullAccess=True, total=2, system=2,
                                       copied=2, failed=0, bytes=12))
        for name in ("initial-hearts.json", "before-hearts.json", "after-hearts.json"):
            self.save(name, ["test1", "other"])
        self.save_lines("records.jsonl", self.entries)
        self.save_lines("hints.jsonl", self.hints)

    def save(self, name, content):
        (self.store/name).write_text(json.dumps(content), encoding="utf-8")

    def save_lines(self, name, content):
        (self.store/name).write_text("".join(json.dumps(row)+"\n" for row in content), encoding="utf-8")

    def test_receipt_binds_both_copies_even_with_same_hash(self):
        rows, summary = audit.verify(self.store, self.folder, require_hints=True)
        self.assertEqual((summary["items"], summary["unique_content"], summary["shot_hearts"]), (2, 1, 1))
        result = audit.write_index(rows, self.folder, "20260101")
        self.assertNotEqual(result, audit.write_index(rows, self.folder, "20260101"))
        with result.open(encoding="utf-8-sig") as file:
            saved = list(csv.reader(file))
        self.assertEqual([r[2] for r in saved[1:]], ["是", "否"])
        self.assertEqual([r[6] for r in saved[1:]], ["原始截图", "编辑后可见版"])

    def test_changed_favorites_of_same_count(self):
        self.save("after-hearts.json", ["test2", "other"])
        _, summary = audit.verify(self.store, self.folder)
        self.assertEqual(summary["missing_hearts"], 1)
        self.assertEqual(summary["added_hearts"], 1)

    def test_layout_hints_need_matching_hash(self):
        for row in self.hints:
            row["douyin"] = False
        self.save_lines("hints.jsonl", self.hints)
        self.save("toolbar.json", {self.entries[0]["key"]: self.entries[0]["sha"], self.entries[1]["key"]: "stale"})
        rows, _ = audit.verify(self.store, self.folder)
        self.assertEqual([r["douyin"] for r in rows], [True, False])

    def test_changed_local_file_and_bad_paths(self):
        file = self.shots / self.entries[0]["file"]
        file.write_bytes(b"edited")
        with self.assertRaises(ValueError):
            audit.verify(self.store, self.folder)
        self.entries[0]["file"] = "../test.png"
        self.save_lines("records.jsonl", self.entries)
        with self.assertRaises(ValueError):
            audit.verify(self.store, self.folder)

    def test_skip_unfinished_suggestions(self):
        self.save_lines("hints.jsonl", self.hints[:1])
        with self.assertRaises(ValueError):
            audit.verify(self.store, self.folder, require_hints=True)
