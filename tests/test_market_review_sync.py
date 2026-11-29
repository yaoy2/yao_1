"""Tests for M35 private cloud sync: write-once immutability, hash chain, and append-only checks."""

import base64
import hashlib
import json
import unittest
from urllib.parse import urlsplit

from utils import market_review as review
from utils import market_review_sync as cloud
from tests.test_market_review import sample_payload, sample_policy_items


class _FakeResponse:
    def __init__(self, status_code, payload=None):
        self.status_code = status_code
        self._payload = payload or {}

    def json(self):
        return self._payload


class _FakeGitHubSession:
    def __init__(self, private=True):
        self.private = private
        self.files = {}  # repo_path -> (text, sha)

    def _blob_sha(self, text):
        return hashlib.sha1(text.encode("utf-8")).hexdigest()

    def get(self, url, *, headers=None, params=None, timeout=20, allow_redirects=False):
        path = urlsplit(url).path
        if path == f"/repos/{cloud.PRIVATE_REPO}":
            return _FakeResponse(200, {"full_name": cloud.PRIVATE_REPO, "private": self.private})
        prefix = f"/repos/{cloud.PRIVATE_REPO}/contents/"
        if path.startswith(prefix):
            repo_path = path[len(prefix):]
            if repo_path not in self.files:
                return _FakeResponse(404, {"message": "Not Found"})
            text, sha = self.files[repo_path]
            return _FakeResponse(
                200,
                {
                    "encoding": "base64",
                    "sha": sha,
                    "content": base64.b64encode(text.encode("utf-8")).decode("ascii"),
                },
            )
        return _FakeResponse(404)

    def put(self, url, *, headers=None, json=None, timeout=20, allow_redirects=False):
        path = urlsplit(url).path
        prefix = f"/repos/{cloud.PRIVATE_REPO}/contents/"
        if not path.startswith(prefix):
            return _FakeResponse(404)
        repo_path = path[len(prefix):]
        expected_sha = (json or {}).get("sha")
        if repo_path in self.files:
            _, current_sha = self.files[repo_path]
            if expected_sha != current_sha:
                return _FakeResponse(409, {"message": "conflict"})
        elif expected_sha is not None:
            return _FakeResponse(422, {"message": "unexpected sha"})
        raw = base64.b64decode(json["content"]).decode("utf-8")
        new_sha = self._blob_sha(raw)
        self.files[repo_path] = (raw, new_sha)
        return _FakeResponse(201, {"content": {"sha": new_sha}})


SECRETS = {"github_backup": {"token": "test-token", "repo": cloud.PRIVATE_REPO, "branch": "main"}}


class MarketReviewSyncTest(unittest.TestCase):
    def test_publish_is_write_once_and_builds_hash_chain(self):
        session = _FakeGitHubSession()
        first = cloud.publish_entry(
            "2026-11-29", sample_payload(), sealed_at="2026-11-29T21:30:00+08:00", secrets=SECRETS, session=session
        )
        self.assertTrue(first["ok"])
        self.assertEqual("", first["entry"]["prev_entry_sha256"])

        # Re-publishing the exact same date MUST be rejected (immutable!)
        with self.assertRaises(FileExistsError):
            cloud.publish_entry(
                "2026-11-29", sample_payload(), sealed_at="2026-11-29T22:00:00+08:00", secrets=SECRETS, session=session
            )

        # Publishing next day links prev_entry_sha256 to 2026-11-29
        second = cloud.publish_entry(
            "2026-11-30", sample_payload(), sealed_at="2026-11-30T21:00:00+08:00", secrets=SECRETS, session=session
        )
        self.assertEqual(first["entry"]["content_sha256"], second["entry"]["prev_entry_sha256"])

        audit = cloud.audit_archive(secrets=SECRETS, session=session)
        self.assertTrue(audit["ok"])
        self.assertEqual(2, audit["count"])

    def test_append_verification_does_not_touch_sealed_entry(self):
        session = _FakeGitHubSession()
        pub = cloud.publish_entry(
            "2026-11-29", sample_payload(), sealed_at="2026-11-29T21:30:00+08:00", secrets=SECRETS, session=session
        )
        entry_path = review.entry_repo_path("2026-11-29")
        original_entry_bytes, original_entry_sha = session.files[entry_path]

        res = cloud.append_verification(
            "2026-11-29",
            [
                {
                    "check_id": "2026-12-04-p1",
                    "prediction_id": "P1",
                    "checked_on": "2026-12-04",
                    "status": "已命中",
                    "actual_data": "成交连续站稳 1.7 万亿上方",
                    "lesson": "量能作为情绪延续锚点有效",
                    "sources": ["沪深交易所"],
                }
            ],
            secrets=SECRETS,
            session=session,
        )
        self.assertTrue(res["ok"])
        # Original sealed entry MUST be byte-for-byte untouched!
        self.assertEqual((original_entry_bytes, original_entry_sha), session.files[entry_path])
        self.assertEqual(1, res["index"]["entries"][0]["verification_summary"]["hit"])

        # Duplicate check_id is rejected
        with self.assertRaises(ValueError):
            cloud.append_verification(
                "2026-11-29",
                [
                    {
                        "check_id": "2026-12-04-p1",
                        "prediction_id": "P1",
                        "checked_on": "2026-12-05",
                        "status": "已证伪",
                        "actual_data": "尝试改写旧回验",
                        "lesson": "",
                        "sources": [],
                    }
                ],
                secrets=SECRETS,
                session=session,
            )

    def test_audit_flags_remote_tampering(self):
        session = _FakeGitHubSession()
        cloud.publish_entry(
            "2026-11-29", sample_payload(), sealed_at="2026-11-29T21:30:00+08:00", secrets=SECRETS, session=session
        )
        entry_path = review.entry_repo_path("2026-11-29")
        tampered = json.loads(session.files[entry_path][0])
        tampered["payload"]["title"] = "暗中篡改过的标题"
        raw = review.pretty_json(tampered)
        session.files[entry_path] = (raw, session._blob_sha(raw))

        audit = cloud.audit_archive(secrets=SECRETS, session=session)
        self.assertFalse(audit["ok"])
        self.assertIn("2026-11-29", audit["entry_issues"])

    def test_publish_policies_writes_md_index_and_blocks_quote_tampering(self):
        session = _FakeGitHubSession()
        res = cloud.publish_policies(
            sample_policy_items(),
            scope_note="通稿条目按官网发布时间排列。央行报告按发布日期列在当日末尾。",
            secrets=SECRETS,
            session=session,
        )
        self.assertTrue(res["ok"])
        self.assertEqual(3, len(res["added_ids"]))
        md_path = review.policy_day_md_path("2026-11-27")
        self.assertIn(md_path, session.files)
        self.assertIn("加强输入性风险防范应对。", session.files[md_path][0])

        # Re-publishing same ID with additional review_date succeeds without touching quote
        same_item = dict(sample_policy_items()[0])
        same_item["review_dates"] = ["2026-11-29", "2026-11-30"]
        res2 = cloud.publish_policies([same_item], secrets=SECRETS, session=session)
        self.assertTrue(res2["ok"])
        loaded = cloud.load_policy_index(secrets=SECRETS, session=session)
        first_saved = next(i for i in loaded["policy_index"]["items"] if i["id"] == "2026-11-27-01")
        self.assertEqual(["2026-11-29", "2026-11-30"], first_saved["review_dates"])

        # Attempting to alter verbatim quote of existing policy ID MUST raise FileExistsError
        altered = dict(sample_policy_items()[0])
        altered["quote"] = "篡改后的官方原话"
        with self.assertRaises(FileExistsError):
            cloud.publish_policies([altered], secrets=SECRETS, session=session)

        audit = cloud.audit_archive(secrets=SECRETS, session=session)
        self.assertTrue(audit["ok"])
        self.assertEqual(3, audit["policy_count"])


if __name__ == "__main__":
    unittest.main()
