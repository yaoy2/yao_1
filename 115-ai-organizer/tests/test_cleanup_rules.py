import json
import tempfile
import unittest
from pathlib import Path

from scripts.build_cleanup_rules import build_book, load_samples, write_book


DIGEST = "ab" * 20
KEY = DIGEST.upper() + ":100"
STAMP = "2026-12-12T21:00:00+08:00"


def file(fid, parent, digest=DIGEST, size="100", kind="JPG文件"):
    return [fid, parent, "example.jpg", kind, size, digest]


def folder(fid, parent):
    return [fid, parent, "sub", "文件夹", None, None]


def path(parent=None):
    result = [["0", "根目录"], ["1000", "云下载"]]
    if parent:
        result.append([parent, "sub"])
    return result + [[None, "sub"]]


def plan(parent, rows, reasons, ancestor=None):
    return {
        "id": parent, "p": path(ancestor), "before": rows, "at": STAMP, "stage": "b1",
        "ids": list(reasons), "reasons": reasons,
        "retain": [r[0] for r in rows if r[0] not in reasons],
    }


def plain(parent, fid):
    return plan(parent, [file(fid, parent)], {fid: "ad_graphic"})


def snapshot(fid, parent, rows):
    return {"id": fid, "p": path(parent), "rows": rows, "at": STAMP}


class CleanupRulesTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "receipts"
        self.source.mkdir()

    def save(self, name, obj):
        (self.source / f"checkpoint_{name}.json").write_text(json.dumps(obj), encoding="utf-8")

    def populate(self, plans, snapshots=None):
        self.save("b1_0", plans)
        self.save("subs_1", snapshots or {})
        for p in plans:
            receipt = {
                "id": p["id"], "p": p["p"], "stage": p["stage"], "ids": p["ids"],
                "left": p["retain"], "checked": "2026-12-12T13:01:00Z",
            }
            self.save("done_" + p["id"], receipt)

    def keys(self):
        return build_book(load_samples(self.source)[0])["keys"]

    def test_independent_downloads_and_only_anonymous_fingerprints(self):
        self.populate([plain("10", "11"), plain("20", "21")])
        samples, skipped = load_samples(self.source)
        self.assertEqual(skipped, 0)
        book = build_book(samples)
        self.assertEqual(book, {"version": 1, "keys": [KEY]})
        output = self.root / "private" / "rules.json"
        write_book(output, book, self.source)
        self.assertEqual(json.loads(output.read_bytes()), book)
        with self.assertRaises(FileExistsError):
            write_book(output, book, self.source)
        with self.assertRaises(ValueError):
            write_book(self.source / "rules.json", book, self.source)

    def test_same_parent_or_different_byte_count_does_not_qualify(self):
        self.populate([
            plan("10", [file("11", "10"), file("12", "10")],
                 {"11": "ad_graphic", "12": "ad_graphic"}),
            plan("20", [file("21", "20", size="101")], {"21": "ad_graphic"}),
        ])
        self.assertEqual(self.keys(), [])

    def test_missing_or_mismatched_receipts_are_skipped(self):
        self.populate([plain("10", "11"), plain("20", "21")])
        receipt_path = self.source / "checkpoint_done_20.json"
        receipt = json.loads(receipt_path.read_bytes())
        receipt_path.unlink()
        self.assertEqual(self.keys(), [])
        for change in [
            {"id": "9"}, {"p": path("300")}, {"stage": "b2"}, {"left": ["22"]},
            {"ids": ["22"]}, {"checked": "2026-12-12T12:55:00Z"},
        ]:
            with self.subTest(change=change):
                self.save("done_20", receipt | change)
                samples, skipped = load_samples(self.source)
                self.assertEqual((skipped, build_book(samples)["keys"]), (1, []))

    def test_unconfirmed_reason_and_explicit_keep_veto_content(self):
        for extra in [
            plan("30", [file("31", "30")], {"31": "unreviewed"}),
            plan("30", [file("31", "30"), file("32", "30", "cd" * 20)],
                 {"32": "ad_graphic"}),
        ]:
            self.populate([plain("10", "11"), plain("20", "21"), extra])
            self.assertEqual(self.keys(), [])

    def test_incomplete_or_wrong_tree_is_never_an_ad_vote(self):
        items = [plain("10", "11"), plan("20", [folder("22", "20")], {"22": "template_10"})]
        exact = snapshot("22", "20", [file("23", "22")])
        for snap in [
            {}, {"22": exact | {"p": path("90")}},
            {"22": exact | {"rows": [file("23", "50")]}},
            {"22": exact | {"rows": [file("23", "22"), folder("24", "22")]}},
            {"22": exact | {"rows": [file("23", "22"), file("23", "22")]}},
            {"22": exact | {"rows": [file("23", "22", size="0")]}},
            {"22": exact | {"rows": [file("23", "22", digest="bad")]}},
        ]:
            self.populate(items, snap)
            self.assertEqual(self.keys(), [])
        self.populate(items, {"22": exact})
        self.assertEqual(self.keys(), [KEY])

    def test_retained_wrapper_can_have_an_independently_verified_subplan(self):
        kept = file("24", "22", "cd" * 20)
        rows = [file("23", "22"), kept]
        wrapper = plan("20", [folder("22", "20"), file("21", "20", "cd" * 20)],
                       {"21": "ad_graphic"})
        subs = {"22": snapshot("22", "20", rows)}
        sibling = plan("30", [file("31", "30", "cd" * 20)], {"31": "ad_graphic"})
        self.populate([plain("10", "11"), plain("40", "41"), wrapper, sibling], subs)
        self.assertEqual(self.keys(), [])
        child = plan("22", rows, {"23": "ad_graphic"}, ancestor="20")
        self.populate([plain("10", "11"), wrapper, sibling, child], subs)
        self.assertEqual(self.keys(), [KEY])


if __name__ == "__main__":
    unittest.main()
