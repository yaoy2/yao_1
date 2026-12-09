import base64
from copy import deepcopy
import hashlib
from unittest.mock import Mock

import pytest

from tests.test_pubg_vault import AT, png
from utils import pubg_vault as vault
from utils import pubg_vault_sync as cloud


CONFIG = {"github_backup": {"token": "test-only", "repo": cloud.PRIVATE_REPO, "branch": "main"}}


class Remote:
    """Fake private repository that stores every path written through the Contents API."""

    def __init__(self):
        self.files = {}
        self.private = True
        self.writes = []
        self.put_status = None

    def get(self, url, **kwargs):
        assert kwargs["allow_redirects"] is False
        if "/contents/" not in url:
            return Mock(status_code=200, json=lambda: {"private": self.private, "full_name": cloud.PRIVATE_REPO})
        path = url.split("/contents/", 1)[1]
        if path not in self.files:
            return Mock(status_code=404)
        data, sha = self.files[path]
        return Mock(status_code=200, json=lambda: {"encoding": "base64", "sha": sha,
                                                   "content": base64.b64encode(data).decode()})

    def put(self, url, **kwargs):
        path = url.split("/contents/", 1)[1]
        payload = kwargs["json"]
        self.writes.append(path)
        if self.put_status:
            return Mock(status_code=self.put_status)
        current = self.files.get(path)
        assert payload.get("sha") == (current[1] if current else None)
        data = base64.b64decode(payload["content"])
        sha = hashlib.sha1(data).hexdigest()
        self.files[path] = (data, sha)
        return Mock(status_code=201, json=lambda: {"content": {"sha": sha}})


def test_ledger_round_trip_and_conflict_protection():
    remote = Remote()
    assert cloud.load_document(CONFIG, {}, remote) == {"ok": True, "document": None, "sha": None}
    first = vault.add_gcoin(vault.empty_document(), 500, "2026-12-20 23:59", at=AT)
    saved = cloud.save_document(first, None, CONFIG, {}, remote)
    assert saved["ok"] and saved["document"] == first
    second = vault.add_gcoin(first, 100, None, at=AT)
    stale = cloud.save_document(second, "0" * 40, CONFIG, {}, remote)
    assert stale["conflict"] and remote.writes == [vault.REPO_PATH]
    assert cloud.save_document(second, saved["sha"], CONFIG, {}, remote)["ok"]
    skipped = cloud.save_document(vault.add_gcoin(deepcopy(first), 1, None, at=AT), None, CONFIG, {}, remote)
    assert not skipped["ok"]


def test_screenshot_upload_is_content_addressed_and_verified():
    remote = Remote()
    data = png()
    first = cloud.upload_shot(data, "png", CONFIG, {}, remote)
    again = cloud.upload_shot(data, "png", CONFIG, {}, remote)
    assert first == again == {"ok": True, "path": vault.shot_path(data, "png")}
    assert remote.writes == [first["path"]]
    assert cloud.load_shot(first["path"], CONFIG, {}, remote) == {"ok": True, "data": data}
    assert not cloud.load_shot("data/pubg_vault.json", CONFIG, {}, remote)["ok"]


@pytest.mark.parametrize("config", [
    {"github_backup": {"token": "test-only", "repo": "yaoy2/yao_1"}},
    {},
])
def test_public_repository_or_missing_configuration_makes_no_requests(config):
    transport = Mock()
    assert not cloud.load_document(config, {}, transport)["ok"]
    assert not cloud.upload_shot(png(), "png", config, {}, transport)["ok"]
    assert not transport.mock_calls


def test_non_private_repository_is_refused():
    remote = Remote()
    remote.private = False
    assert not cloud.load_document(CONFIG, {}, remote)["ok"]
    assert not cloud.upload_shot(png(), "png", CONFIG, {}, remote)["ok"]
    assert remote.writes == []
