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
        self.commits = {}  # commit_sha -> {"tree": tree_sha, "parents": [...], "files": dict}
        self.trees = {}  # tree_sha -> dict[repo_path, (text, blob_sha)]
        self.blobs = {}  # blob_sha -> text
        self.commit_log = []
        self.on_patch_ref = None
        init_tree = self._commit_snapshot({}, parents=[], message="init")
        self.head_sha = init_tree

    def _blob_sha(self, text):
        return hashlib.sha1(text.encode("utf-8")).hexdigest()

    def _tree_sha(self, snapshot):
        raw = json.dumps(sorted((k, v[1]) for k, v in snapshot.items())).encode("utf-8")
        return hashlib.sha1(b"tree:" + raw).hexdigest()

    def _commit_snapshot(self, snapshot, *, parents, message):
        tree_sha = self._tree_sha(snapshot)
        self.trees[tree_sha] = dict(snapshot)
        commit_raw = f"{tree_sha}|{','.join(parents)}|{message}|{len(self.commits)}".encode("utf-8")
        commit_sha = hashlib.sha1(b"commit:" + commit_raw).hexdigest()
        self.commits[commit_sha] = {"tree": tree_sha, "parents": list(parents), "message": message}
        self.files = dict(snapshot)
        self.head_sha = commit_sha
        return commit_sha

    def _snapshot_for_ref(self, ref):
        if not ref or ref == cloud.BRANCH:
            return self.files
        if ref in self.commits:
            return self.trees[self.commits[ref]["tree"]]
        return None

    def get(self, url, *, headers=None, params=None, timeout=20, allow_redirects=False):
        path = urlsplit(url).path
        if path == f"/repos/{cloud.PRIVATE_REPO}":
            return _FakeResponse(200, {"full_name": cloud.PRIVATE_REPO, "private": self.private})
        if path == f"/repos/{cloud.PRIVATE_REPO}/git/ref/heads/{cloud.BRANCH}":
            return _FakeResponse(200, {"ref": f"refs/heads/{cloud.BRANCH}", "object": {"sha": self.head_sha}})
        commit_prefix = f"/repos/{cloud.PRIVATE_REPO}/git/commits/"
        if path.startswith(commit_prefix):
            sha = path[len(commit_prefix):]
            commit = self.commits.get(sha)
            if not commit:
                return _FakeResponse(404, {"message": "Not Found"})
            return _FakeResponse(200, {"sha": sha, "tree": {"sha": commit["tree"]}, "parents": [{"sha": p} for p in commit["parents"]]})
        prefix = f"/repos/{cloud.PRIVATE_REPO}/contents/"
        if path.startswith(prefix):
            repo_path = path[len(prefix):]
            ref = (params or {}).get("ref")
            snapshot = self._snapshot_for_ref(ref)
            if snapshot is None or repo_path not in snapshot:
                return _FakeResponse(404, {"message": "Not Found"})
            text, sha = snapshot[repo_path]
            return _FakeResponse(
                200,
                {
                    "encoding": "base64",
                    "sha": sha,
                    "content": base64.b64encode(text.encode("utf-8")).decode("ascii"),
                },
            )
        return _FakeResponse(404)

    def post(self, url, *, headers=None, json=None, timeout=20, allow_redirects=False):
        path = urlsplit(url).path
        payload = json or {}
        if path == f"/repos/{cloud.PRIVATE_REPO}/git/blobs":
            raw = base64.b64decode(payload["content"]).decode("utf-8") if payload.get("encoding") == "base64" else payload["content"]
            sha = self._blob_sha(raw)
            self.blobs[sha] = raw
            return _FakeResponse(201, {"sha": sha})
        if path == f"/repos/{cloud.PRIVATE_REPO}/git/trees":
            base_tree = payload.get("base_tree")
            if base_tree not in self.trees:
                return _FakeResponse(422, {"message": "base_tree not found"})
            snapshot = dict(self.trees[base_tree])
            for entry in payload.get("tree", []):
                blob_sha = entry.get("sha")
                text = self.blobs[blob_sha] if blob_sha in self.blobs else entry["content"]
                sha = blob_sha or self._blob_sha(text)
                snapshot[entry["path"]] = (text, sha)
            new_tree_sha = self._tree_sha(snapshot)
            self.trees[new_tree_sha] = snapshot
            return _FakeResponse(201, {"sha": new_tree_sha})
        if path == f"/repos/{cloud.PRIVATE_REPO}/git/commits":
            tree_sha = payload["tree"]
            parents = list(payload.get("parents", []))
            message = payload.get("message", "")
            commit_raw = f"{tree_sha}|{','.join(parents)}|{message}|{len(self.commits)}".encode("utf-8")
            commit_sha = hashlib.sha1(b"commit:" + commit_raw).hexdigest()
            self.commits[commit_sha] = {"tree": tree_sha, "parents": parents, "message": message}
            return _FakeResponse(201, {"sha": commit_sha})
        return _FakeResponse(404)

    def patch(self, url, *, headers=None, json=None, timeout=20, allow_redirects=False):
        path = urlsplit(url).path
        if path != f"/repos/{cloud.PRIVATE_REPO}/git/refs/heads/{cloud.BRANCH}":
            return _FakeResponse(404)
        if self.on_patch_ref is not None:
            hook = self.on_patch_ref
            self.on_patch_ref = None
            hook(self)
        target_sha = (json or {}).get("sha")
        commit = self.commits.get(target_sha)
        if not commit:
            return _FakeResponse(422, {"message": "commit not found"})
        if not (json or {}).get("force") and self.head_sha not in commit["parents"]:
            return _FakeResponse(422, {"message": "Update is not a fast forward"})
        self.head_sha = target_sha
        self.files = dict(self.trees[commit["tree"]])
        self.commit_log.append(commit["message"])
        return _FakeResponse(200, {"ref": f"refs/heads/{cloud.BRANCH}", "object": {"sha": self.head_sha}})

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
        next_files = dict(self.files)
        next_files[repo_path] = (raw, new_sha)
        self._commit_snapshot(next_files, parents=[self.head_sha], message=(json or {}).get("message", "put"))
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

    def test_publish_entry_is_atomic_and_retries_cleanly_on_concurrent_update(self):
        session = _FakeGitHubSession()
        cloud.publish_entry(
            "2026-11-29", sample_payload(), sealed_at="2026-11-29T21:30:00+08:00", secrets=SECRETS, session=session
        )
        self.assertEqual(1, len(session.commit_log))

        # Simulate a concurrent verification append advancing HEAD right before publish_entry updates refs.
        seen_during_conflict = {}

        def _concurrent_verification(fake_session):
            seen_during_conflict["entry_exists_before_retry"] = review.entry_repo_path("2026-11-30") in fake_session.files
            cloud.append_verification(
                "2026-11-29",
                [
                    {
                        "check_id": "2026-11-30-p1",
                        "prediction_id": "P1",
                        "checked_on": "2026-11-30",
                        "status": "已命中",
                        "actual_data": "并发回验写入",
                        "lesson": "",
                        "sources": ["上交所"],
                    }
                ],
                secrets=SECRETS,
                session=fake_session,
            )

        session.on_patch_ref = _concurrent_verification
        second = cloud.publish_entry(
            "2026-11-30", sample_payload(), sealed_at="2026-11-30T21:00:00+08:00", secrets=SECRETS, session=session
        )
        self.assertTrue(second["ok"])
        self.assertFalse(seen_during_conflict["entry_exists_before_retry"])
        # Both the concurrent verification summary and the newly published entry must be in index.json.
        by_date = {item["date"]: item for item in second["index"]["entries"]}
        self.assertIn("2026-11-30", by_date)
        self.assertEqual(1, by_date["2026-11-29"]["verification_summary"]["hit"])
        audit = cloud.audit_archive(secrets=SECRETS, session=session)
        self.assertTrue(audit["ok"])
        self.assertEqual(2, audit["count"])

    def test_publish_entry_recovers_unindexed_orphan_only_for_identical_payload(self):
        session = _FakeGitHubSession()
        first = cloud.publish_entry(
            "2026-11-29", sample_payload(), sealed_at="2026-11-29T21:30:00+08:00", secrets=SECRETS, session=session
        )
        # Simulate a legacy orphan entry written without updating index.json
        orphan_payload = sample_payload()
        orphan_entry = review.seal_entry(
            "2026-11-30",
            orphan_payload,
            sealed_at="2026-11-30T21:00:00+08:00",
            prev_entry_sha256=first["entry"]["content_sha256"],
        )
        orphan_path = review.entry_repo_path("2026-11-30")
        orphan_raw = review.pretty_json(orphan_entry)
        orphan_sha = session._blob_sha(orphan_raw)
        next_files = dict(session.files)
        next_files[orphan_path] = (orphan_raw, orphan_sha)
        session._commit_snapshot(next_files, parents=[session.head_sha], message="simulate orphan entry")

        # Different payload MUST still be rejected as immutable overwrite attempt
        different = sample_payload()
        different["title"] = "试图改写的不同正文"
        with self.assertRaises(FileExistsError):
            cloud.publish_entry("2026-11-30", different, secrets=SECRETS, session=session)
        self.assertEqual((orphan_raw, orphan_sha), session.files[orphan_path])

        # Re-running with the exact same payload registers it in index.json without touching the sealed entry file
        recovered = cloud.publish_entry("2026-11-30", orphan_payload, secrets=SECRETS, session=session)
        self.assertTrue(recovered["ok"])
        self.assertEqual((orphan_raw, orphan_sha), session.files[orphan_path])
        self.assertIn("2026-11-30", [m["date"] for m in recovered["index"]["entries"]])
        audit = cloud.audit_archive(secrets=SECRETS, session=session)
        self.assertTrue(audit["ok"])
        self.assertEqual(2, audit["count"])

    def test_backfill_earlier_trading_date_keeps_hash_chain_and_audit_consistent(self):
        session = _FakeGitHubSession()
        p1 = sample_payload()
        p1["title"] = "11-29 复盘"
        p2 = sample_payload()
        p2["title"] = "11-30 复盘"
        p_backfill = sample_payload()
        p_backfill["title"] = "11-28 补录复盘"
        p4 = sample_payload()
        p4["title"] = "12-01 复盘"

        e1 = cloud.publish_entry("2026-11-29", p1, sealed_at="2026-11-29T21:30:00+08:00", secrets=SECRETS, session=session)
        e2 = cloud.publish_entry("2026-11-30", p2, sealed_at="2026-11-30T21:00:00+08:00", secrets=SECRETS, session=session)

        # Backfilling with an explicit timestamp earlier than current chain tail is rejected
        with self.assertRaises(ValueError):
            cloud.publish_entry(
                "2026-11-28", p_backfill, sealed_at="2026-11-28T20:00:00+08:00", secrets=SECRETS, session=session
            )

        # Backfilling an earlier trading date with a later seal timestamp links cleanly to 11-30
        e3 = cloud.publish_entry(
            "2026-11-28", p_backfill, sealed_at="2026-12-01T10:00:00+08:00", secrets=SECRETS, session=session
        )
        self.assertEqual(e2["entry"]["content_sha256"], e3["entry"]["prev_entry_sha256"])

        # Subsequent publish links to the latest sealed entry (2026-11-28), not 2026-11-30
        e4 = cloud.publish_entry("2026-12-01", p4, sealed_at="2026-12-01T21:00:00+08:00", secrets=SECRETS, session=session)
        self.assertEqual(e3["entry"]["content_sha256"], e4["entry"]["prev_entry_sha256"])

        # Index stays sorted by trading date descending while audit verifies the sealing hash chain
        self.assertEqual(["2026-12-01", "2026-11-30", "2026-11-29", "2026-11-28"], [m["date"] for m in e4["index"]["entries"]])
        audit = cloud.audit_archive(secrets=SECRETS, session=session)
        self.assertTrue(audit["ok"], audit)
        self.assertEqual(4, audit["count"])
        self.assertEqual([], audit["chain_issues"])


if __name__ == "__main__":
    unittest.main()
