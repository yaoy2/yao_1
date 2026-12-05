import base64
from copy import deepcopy
import hashlib
import json
from unittest.mock import Mock

import pytest

from tests.test_mac_buyer import AT, document
from utils import mac_buyer as mac
from utils import mac_buyer_sync as cloud


CONFIG = {"github_backup": {"token": "test-only", "repo": cloud.PRIVATE_REPO, "branch": "main"}}


class Remote:
    def __init__(self, initial=None):
        self.document = deepcopy(initial)
        self.sha = self.digest(initial) if initial is not None else None
        self.writes = []
        self.reads = []
        self.private = True
        self.put_status = None
        self.bad_readback = False

    @staticmethod
    def digest(document):
        return hashlib.sha1(mac.serialize(document).encode()).hexdigest()

    def get(self, url, **kwargs):
        assert kwargs["allow_redirects"] is False
        self.reads.append(url)
        if "/contents/" not in url:
            return Mock(status_code=200, json=lambda: {"private": self.private, "full_name": cloud.PRIVATE_REPO})
        assert url.endswith(mac.REPO_PATH) and kwargs["params"] == {"ref": "main"}
        if self.document is None:
            return Mock(status_code=404)
        outgoing = deepcopy(self.document)
        if self.bad_readback and self.writes:
            outgoing["quotes"][0]["price"] += 1
        return Mock(status_code=200, json=lambda: {
            "encoding": "base64", "sha": self.sha, "content": base64.b64encode(mac.serialize(outgoing).encode()).decode(),
        })

    def put(self, url, **kwargs):
        payload = kwargs["json"]
        assert url.endswith(mac.REPO_PATH) and kwargs["allow_redirects"] is False
        self.writes.append(deepcopy(payload))
        if self.put_status:
            return Mock(status_code=self.put_status)
        assert payload.get("sha") == self.sha
        self.document = json.loads(base64.b64decode(payload["content"]))
        self.sha = self.digest(self.document)
        return Mock(status_code=200, json=lambda: {"content": {"sha": self.sha}})


def test_404_returns_none_only_in_confirmed_private_repository():
    remote = Remote()
    assert cloud.load_document(CONFIG, {}, remote) == {"ok": True, "document": None, "sha": None}
    remote.private = False
    remote.reads.clear()
    assert not cloud.load_document(CONFIG, {}, remote)["ok"]
    assert len(remote.reads) == 1


@pytest.mark.parametrize("config", [
    {"github_backup": {"token": "test-only", "repo": "yaoy2/yao_1"}},
    {"github_backup": {"token": "test-only", "repo": cloud.PRIVATE_REPO, "branch": "other"}},
    {},
])
def test_public_repository_or_missing_configuration_makes_no_requests(config):
    transport = Mock()
    assert not cloud.load_document(config, {}, transport)["ok"]
    assert not cloud.save_document(document({}), None, config, {}, transport)["ok"]
    assert not transport.mock_calls


def test_create_and_edit_confirm_content_after_writing():
    remote = Remote()
    before = document({})
    first = cloud.save_document(before, None, CONFIG, {}, remote)
    assert first == {"ok": True, "document": before, "sha": remote.sha}
    assert remote.writes[0]["message"] == "data: update mac buyer quotes"
    assert "sha" not in remote.writes[0]
    assert len(remote.reads) == 3
    after = mac.update_quote(before, before["quotes"][0]["id"], {"price": 9999}, AT)
    second = cloud.save_document(after, first["sha"], CONFIG, {}, remote)
    assert second == {"ok": True, "document": after, "sha": remote.sha}
    assert remote.writes[1]["sha"] == first["sha"]
    assert not cloud.save_document(after, second["sha"], CONFIG, {}, remote)["ok"]
    assert len(remote.writes) == 2


@pytest.mark.parametrize("status", [409, 422])
def test_sha_mismatch_and_http_conflict_preserve_remote(status):
    before = document({})
    after = mac.update_quote(before, before["quotes"][0]["id"], {"price": 9999}, AT)
    remote = Remote(before)
    result = cloud.save_document(after, "f" * 40, CONFIG, {}, remote)
    assert result == {"ok": False, "conflict": True, "message": "其他设备刚更新了报价账本，本次未覆盖。"}
    assert not remote.writes
    remote.put_status = status
    assert cloud.save_document(after, remote.sha, CONFIG, {}, remote) == result
    assert remote.document == before


def test_failed_readback_and_errors_do_not_report_success_or_leak_credentials():
    remote = Remote()
    remote.bad_readback = True
    result = cloud.save_document(document({}), None, CONFIG, {}, remote)
    assert not result["ok"] and "尚未确认" in result["message"]
    transport = Mock()
    transport.get.side_effect = RuntimeError("private-token-marker")
    assert cloud.load_document(CONFIG, {}, transport) == {
        "ok": False, "message": "报价账本暂时未读到，请检查私有数据连接后重试。",
    }
    result = cloud.save_document(document({}), None, CONFIG, {}, transport)
    assert not result["ok"] and "private-token-marker" not in json.dumps(result)
