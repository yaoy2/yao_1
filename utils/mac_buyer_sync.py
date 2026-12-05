"""M37 private quote ledger with compare-and-swap and verified read-back."""

import base64
import json
import re

from utils import github_backup_sync as sync
from utils import mac_buyer as mac


PRIVATE_REPO = "yaoy2/yao_1-data"
BRANCH = "main"
CONFLICT = "其他设备刚更新了报价账本，本次未覆盖。"


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _connection(secrets, environ, session):
    config = sync.get_backup_sync_config(secrets, environ)
    _require(config["enabled"] and config["repo"].casefold() == PRIVATE_REPO.casefold()
             and config["branch"] == BRANCH, "私有同步配置不可用。")
    transport = sync._session(config, session)
    headers = {"Accept": "application/vnd.github+json", "Authorization": f"Bearer {config['token']}",
               "X-GitHub-Api-Version": "2022-11-28", "Cache-Control": "no-cache, no-store"}
    response = transport.get(f"{sync.API_ROOT}/repos/{PRIVATE_REPO}", headers=headers,
                             timeout=20, allow_redirects=False)
    _require(response.status_code == 200, "私有仓库不可用。")
    metadata = response.json()
    _require(type(metadata) is dict and metadata.get("private") is True
             and str(metadata.get("full_name", "")).casefold() == PRIVATE_REPO.casefold(), "私有仓库未确认。")
    return transport, headers


def _current(transport, headers):
    response = transport.get(f"{sync.API_ROOT}/repos/{PRIVATE_REPO}/contents/{mac.REPO_PATH}",
                             headers=headers, params={"ref": BRANCH}, timeout=20, allow_redirects=False)
    if response.status_code == 404:
        return None, None
    _require(response.status_code == 200, "远端内容不可用。")
    payload = response.json()
    _require(type(payload) is dict and payload.get("encoding") == "base64", "远端格式无效。")
    sha = payload.get("sha")
    _require(type(sha) is str and re.fullmatch(r"[a-f0-9]{40,64}", sha), "远端版本无效。")
    content = payload.get("content")
    _require(type(content) is str and len(content) <= mac.MAX_DOCUMENT_BYTES * 2, "内容超出容量。")
    decoded = base64.b64decode("".join(content.split()), validate=True)
    _require(len(decoded) <= mac.MAX_DOCUMENT_BYTES, "内容超出容量。")
    return mac.validate_document(json.loads(decoded)), sha


def load_document(secrets=None, environ=None, session=None):
    try:
        transport, headers = _connection(secrets, environ, session)
        document, sha = _current(transport, headers)
        return {"ok": True, "document": document, "sha": sha}
    except Exception:
        return {"ok": False, "message": "报价账本暂时未读到，请检查私有数据连接后重试。"}


def save_document(document, expected_sha, secrets=None, environ=None, session=None):
    started = False
    try:
        mac.validate_document(document)
        _require(expected_sha is None or type(expected_sha) is str and re.fullmatch(r"[a-f0-9]{40,64}", expected_sha),
                 "缺少有效版本。")
        transport, headers = _connection(secrets, environ, session)
        current, sha = _current(transport, headers)
        if sha != expected_sha:
            return {"ok": False, "conflict": True, "message": CONFLICT}
        mac.check_transition(current, document)
        encoded = mac.serialize(document).encode("utf-8")
        payload = {"message": "data: update mac buyer quotes", "branch": BRANCH,
                   "content": base64.b64encode(encoded).decode("ascii")}
        if sha is not None:
            payload["sha"] = sha
        started = True
        response = transport.put(f"{sync.API_ROOT}/repos/{PRIVATE_REPO}/contents/{mac.REPO_PATH}",
                                 headers=headers, json=payload, timeout=20, allow_redirects=False)
        if response.status_code in (409, 422):
            return {"ok": False, "conflict": True, "message": CONFLICT}
        _require(response.status_code in (200, 201), "保存响应无效。")
        new_sha = response.json().get("content", {}).get("sha")
        verified, verified_sha = _current(transport, headers)
        _require(new_sha and new_sha == verified_sha and verified == document, "保存读回核验失败。")
        return {"ok": True, "document": verified, "sha": verified_sha}
    except Exception:
        message = ("保存结果尚未确认。请核对账本后再操作。" if started else
                   "报价账本未保存，请检查报价内容和私有数据连接后重试。")
        return {"ok": False, "message": message}
