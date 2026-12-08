import base64
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

import pytest

from utils import github_backup_sync, budget_db, web_memo_db


class FakeResponse:
    def __init__(self, status_code, payload=None):
        self.status_code = status_code
        self._payload = payload or {}

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self):
        self.get_calls = []
        self.put_calls = []

    def get(self, url, headers=None, params=None, timeout=None):
        self.get_calls.append({"url": url, "headers": headers, "params": params, "timeout": timeout})
        return FakeResponse(200, {"sha": "old-sha"})

    def put(self, url, headers=None, json=None, timeout=None):
        self.put_calls.append({"url": url, "headers": headers, "json": json, "timeout": timeout})
        return FakeResponse(200, {"content": {"path": "data/budget_ledger_backup.md", "sha": "new-sha"}})


class FakeDownloadSession:
    def __init__(self, status_code=200, content="backup text"):
        self.status_code = status_code
        self.content = content
        self.get_calls = []

    def get(self, url, headers=None, params=None, timeout=None):
        self.get_calls.append({"url": url, "headers": headers, "params": params, "timeout": timeout})
        if self.status_code == 200:
            payload = {"sha": "remote-sha", "content": base64.b64encode(self.content.encode("utf-8")).decode("ascii")}
        else:
            payload = {}
        return FakeResponse(self.status_code, payload)


def test_private_repo_cache_expires_and_isolates_credentials_and_branches(monkeypatch):
    sync = github_backup_sync
    cache = {}
    clock = Mock(return_value=100.0)
    remote = Mock()
    remote.get.return_value = FakeResponse(200, {"private": True, "full_name": sync.DEFAULT_REPO})
    monkeypatch.setattr(sync, "_verified_repos", cache)
    monkeypatch.setattr(sync, "monotonic", clock)
    monkeypatch.setattr(sync, "_session", lambda *_: remote)

    def require(condition, message):
        if not condition:
            raise ValueError(message)

    config = {"repo": sync.DEFAULT_REPO, "branch": "main", "token": "first-token"}
    assert sync.open_verified_private_repo(config, None, require, "unavailable", "unverified")[0] is remote
    sync.open_verified_private_repo(config, None, require, "unavailable", "unverified")
    remote.get.assert_called_once()
    sync.open_verified_private_repo({**config, "token": "second-token"}, None, require, "unavailable", "unverified")
    sync.open_verified_private_repo({**config, "branch": "another"}, None, require, "unavailable", "unverified")
    assert remote.get.call_count == 3
    assert "token" not in repr(cache)

    with pytest.raises(RuntimeError, match="公开代码仓库"):
        sync.open_verified_private_repo({**config, "repo": sync.PUBLIC_APP_REPO}, None, require, "unavailable", "unverified")
    assert remote.get.call_count == 3

    clock.return_value += sync._PRIVATE_REPO_TTL
    remote.get.return_value = FakeResponse(200, {"private": False, "full_name": sync.DEFAULT_REPO})
    for _ in range(2):
        with pytest.raises(ValueError, match="unverified"):
            sync.open_verified_private_repo(config, None, require, "unavailable", "unverified")
    assert remote.get.call_count == 5


class GithubBackupSyncTest(unittest.TestCase):
    def test_nested_config_takes_precedence_over_flat_and_environment_values(self):
        config = github_backup_sync.get_backup_sync_config(
            secrets={"github_backup": {"token": "nested-token", "repo": "owner/backup", "branch": "ledger"},
                     "github_backup_token": "flat-token"},
            environ={"GITHUB_BACKUP_TOKEN": "env-token", "GITHUB_BACKUP_REPO": "env/repo"},
        )
        self.assertEqual(config, {"enabled": True, "token": "nested-token", "repo": "owner/backup", "branch": "ledger"})

    def test_blank_nested_values_fall_back_to_flat_and_environment_values(self):
        config = github_backup_sync.get_backup_sync_config(
            secrets={"github_backup": {"token": " ", "repo": None}, "github_backup_token": "flat-token"},
            environ={"GITHUB_BACKUP_REPO": "owner/backup", "GITHUB_BACKUP_BRANCH": "ledger"},
        )
        self.assertEqual(config, {"enabled": True, "token": "flat-token", "repo": "owner/backup", "branch": "ledger"})

    def test_missing_token_skips_without_error(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            local_path = Path(tmpdir) / "backup.md"
            local_path.write_text("backup", encoding="utf-8")

            result = github_backup_sync.sync_file_to_github(
                local_path,
                "data/budget_ledger_backup.md",
                "data: sync backup",
                secrets={},
                environ={},
            )

        self.assertFalse(result["ok"])
        self.assertTrue(result["skipped"])
        self.assertEqual("missing_token", result["reason"])

    def test_sync_file_updates_github_contents_api(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            local_path = Path(tmpdir) / "backup.md"
            content = budget_db.build_markdown_backup([])
            local_path.write_text(content, encoding="utf-8")
            session = FakeSession()

            result = github_backup_sync.sync_file_to_github(
                local_path,
                "data/budget_ledger_backup.md",
                "data: sync backup",
                secrets={"github_backup_token": "token-1"},
                environ={},
                session=session,
                expected_sha="old-sha",
            )

        self.assertTrue(result["ok"])
        self.assertEqual(1, len(session.get_calls))
        self.assertEqual(1, len(session.put_calls))
        payload = session.put_calls[0]["json"]
        self.assertEqual("data: sync backup", payload["message"])
        self.assertEqual("main", payload["branch"])
        self.assertEqual("old-sha", payload["sha"])
        self.assertEqual(content, base64.b64decode(payload["content"]).decode("utf-8"))

    def test_download_file_skips_when_token_missing(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            local_path = Path(tmpdir) / "backup.md"

            result = github_backup_sync.download_file_from_github(
                local_path,
                "data/web_memos_backup.md",
                secrets={},
                environ={},
            )

        self.assertFalse(result["ok"])
        self.assertTrue(result["skipped"])
        self.assertEqual("missing_token", result["reason"])

    def test_download_file_writes_github_content_to_local_path(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            local_path = Path(tmpdir) / "backup.md"
            content = web_memo_db.build_markdown_backup([])
            session = FakeDownloadSession(content=content)

            result = github_backup_sync.download_file_from_github(
                local_path,
                "data/web_memos_backup.md",
                secrets={"github_backup_token": "token-1"},
                environ={},
                session=session,
            )

            restored_text = local_path.read_text(encoding="utf-8")

        self.assertTrue(result["ok"])
        self.assertEqual(content, restored_text)
        self.assertEqual(1, len(session.get_calls))
        self.assertEqual({"ref": "main"}, session.get_calls[0]["params"])


    def test_read_file_from_github_returns_text_without_writing_local_file(self):
        session = FakeDownloadSession(content="# backup\n\ncontent")

        result = github_backup_sync.read_file_from_github(
            "data/web_memos_backup.md",
            secrets={"github_backup_token": "token-1"},
            environ={},
            session=session,
        )

        self.assertTrue(result["ok"])
        self.assertEqual("# backup\n\ncontent", result["content"])
        self.assertEqual("data/web_memos_backup.md", result["path"])
        self.assertEqual(1, len(session.get_calls))

    def test_default_repo_is_private_data_repo(self):
        config = github_backup_sync.get_backup_sync_config(secrets={"github_backup_token": "t"}, environ={})
        self.assertEqual("yaoy2/yao_1-data", config["repo"])

    def test_public_app_repo_is_refused_for_read_and_write(self):
        secrets = {"github_backup_token": "t", "github_backup_repo": "YAOY2/yao_1"}
        session = FakeSession()
        with tempfile.TemporaryDirectory() as tmpdir:
            local_path = Path(tmpdir) / "backup.md"
            local_path.write_text("x", encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "公开代码仓库"):
                github_backup_sync.sync_file_to_github(local_path, "data/a.md", "m", secrets, {}, session)
        with self.assertRaisesRegex(RuntimeError, "公开代码仓库"):
            github_backup_sync.read_file_from_github("data/a.md", secrets, {}, session)
        self.assertEqual([], session.get_calls + session.put_calls)

    def test_ensure_local_file_downloads_only_when_missing_or_refreshing(self):
        secrets = {"github_backup_token": "t"}
        with tempfile.TemporaryDirectory() as tmpdir:
            local_path = Path(tmpdir) / "data" / "cache.json"
            session = FakeDownloadSession(content="remote")
            self.assertTrue(github_backup_sync.ensure_local_file(local_path, "data/cache.json", secrets, {}, session)["ok"])
            local_path.write_text("local", encoding="utf-8")
            github_backup_sync.ensure_local_file(local_path, "data/cache.json", secrets, {}, session)
            self.assertEqual("local", local_path.read_text(encoding="utf-8"))
            self.assertEqual(1, len(session.get_calls))
            with self.assertRaisesRegex(RuntimeError, "本机文件"):
                github_backup_sync.ensure_local_file(local_path, "data/cache.json", secrets, {}, session, refresh=True)
            self.assertEqual("local", local_path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
