"""M39 private ledger and screenshots with compare-and-swap saves and verified read-back."""

import base64
import importlib
import json
import re

from utils import github_backup_sync as sync
from utils import pubg_vault as vault

# Streamlit Cloud keeps imported modules across reruns; pick up a ledger module from an older deploy.
if getattr(vault, "VAULT_VERSION", 0) < 2:
    vault = importlib.reload(vault)

SYNC_MODULE_VERSION = 2
PRIVATE_REPO = "yaoy2/yao_1-data"
BRANCH = "main"
CONFLICT = "其他设备刚更新了 PUBG 仓库，本次未覆盖。"


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _connection(secrets, environ, session):
    config = sync.get_backup_sync_config(secrets, environ)
    _require(config["enabled"] and config["repo"].casefold() == PRIVATE_REPO.casefold()
             and config["branch"] == BRANCH, "私有同步配置不可用。")
    return sync.open_verified_private_repo(config, session, _require, "私有仓库不可用。", "私有仓库未确认。")


def _read(transport, headers, path, max_bytes):
    response = sync.get_private_contents(transport, headers, PRIVATE_REPO, path, BRANCH)
    if response.status_code == 404:
        return None, None
    _require(response.status_code == 200, "远端内容不可用。")
    return sync.decode_private_contents(
        response.json(), max_bytes, _require,
        format_error="远端格式无效。", version_error="远端版本无效。", size_error="内容超出容量。",
    )


def _current(transport, headers):
    decoded, sha = _read(transport, headers, vault.REPO_PATH, vault.MAX_DOCUMENT_BYTES)
    if decoded is None:
        return None, None
    return vault.validate_document(vault.upgrade_document(json.loads(decoded))), sha


def _put(transport, headers, path, data, message, sha=None):
    payload = {"message": message, "branch": BRANCH, "content": base64.b64encode(data).decode("ascii")}
    if sha is not None:
        payload["sha"] = sha
    return transport.put(f"{sync.API_ROOT}/repos/{PRIVATE_REPO}/contents/{path}",
                         headers=headers, json=payload, timeout=30, allow_redirects=False)


def load_document(secrets=None, environ=None, session=None):
    try:
        transport, headers = _connection(secrets, environ, session)
        document, sha = _current(transport, headers)
        return {"ok": True, "document": document, "sha": sha}
    except Exception:
        return {"ok": False, "message": "PUBG 仓库暂时未读到，请检查私有数据连接后重试。"}


def save_document(document, expected_sha, secrets=None, environ=None, session=None):
    started = False
    try:
        vault.validate_document(document)
        _require(expected_sha is None or type(expected_sha) is str and re.fullmatch(r"[a-f0-9]{40,64}", expected_sha),
                 "缺少有效版本。")
        transport, headers = _connection(secrets, environ, session)
        current, sha = _current(transport, headers)
        if sha != expected_sha:
            return {"ok": False, "conflict": True, "message": CONFLICT}
        vault.check_transition(current, document)
        started = True
        response = _put(transport, headers, vault.REPO_PATH, vault.serialize(document).encode("utf-8"),
                        "data: update pubg vault", sha)
        if response.status_code in (409, 422):
            return {"ok": False, "conflict": True, "message": CONFLICT}
        _require(response.status_code in (200, 201), "保存响应无效。")
        new_sha = response.json().get("content", {}).get("sha")
        verified, verified_sha = _current(transport, headers)
        _require(new_sha and new_sha == verified_sha and verified == document, "保存读回核验失败。")
        return {"ok": True, "document": verified, "sha": verified_sha}
    except Exception:
        message = ("保存结果尚未确认，请刷新核对后再操作。" if started else
                   "PUBG 仓库未保存，请检查填写内容和私有数据连接后重试。")
        return {"ok": False, "message": message}


def upload_shot(data, extension, secrets=None, environ=None, session=None):
    """Store one screenshot under a content-addressed path; an identical existing file is reused."""
    try:
        path = vault.shot_path(data, extension)
        _require(len(data) <= vault.MAX_SHOT_BYTES, "截图过大。")
        transport, headers = _connection(secrets, environ, session)
        existing, _sha = _read(transport, headers, path, vault.MAX_SHOT_BYTES)
        if existing is None:
            response = _put(transport, headers, path, data, "data: add pubg vault screenshot")
            _require(response.status_code in (200, 201, 422), "截图上传失败。")
            existing, _sha = _read(transport, headers, path, vault.MAX_SHOT_BYTES)
        _require(existing == data, "截图读回核验失败。")
        return {"ok": True, "path": path}
    except Exception:
        return {"ok": False, "message": "截图未上传成功，本条记录没有保存，请重试。"}


def load_shot(path, secrets=None, environ=None, session=None):
    try:
        _require(vault.SHOT_PATTERN.fullmatch(path) is not None, "截图路径无效。")
        transport, headers = _connection(secrets, environ, session)
        data, _sha = _read(transport, headers, path, vault.MAX_SHOT_BYTES)
        _require(data is not None and vault.shot_matches(path, data), "截图内容核验失败。")
        return {"ok": True, "data": data}
    except Exception:
        return {"ok": False, "message": "这张截图暂时没读到。"}
