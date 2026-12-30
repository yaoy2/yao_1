"""M40 台账在私有仓库的读写。按版本号比对后保存，保存后读回核验。"""

import base64
import importlib
import json

from utils import collection_ledger as ledger
from utils import github_backup_sync as sync

# Streamlit Cloud keeps imported modules across reruns; pick up a ledger module from an older deploy.
if getattr(ledger, "LEDGER_VERSION", 0) < 1:
    ledger = importlib.reload(ledger)

SYNC_MODULE_VERSION = 2
PRIVATE_REPO = "yaoy2/yao_1-data"
BRANCH = "main"
CONFLICT = "台账刚被其他设备更新，本次没有覆盖。"


class LedgerFormatError(ValueError):
    """连接正常，内容却不合这一版的格式。"""


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _connection(secrets, environ, session):
    config = sync.get_backup_sync_config(secrets, environ)
    _require(config["enabled"] and config["repo"].casefold() == PRIVATE_REPO.casefold()
             and config["branch"] == BRANCH, "私有同步配置不可用。")
    return sync.open_verified_private_repo(config, session, _require, "私有仓库不可用。", "私有仓库未确认。")


def _current(transport, headers):
    response = sync.get_private_contents(transport, headers, PRIVATE_REPO, ledger.REPO_PATH, BRANCH)
    if response.status_code == 404:
        return None, None
    _require(response.status_code == 200, "远端内容不可用。")
    decoded, sha = sync.decode_private_contents(
        response.json(), ledger.MAX_DOCUMENT_BYTES, _require,
        format_error="远端格式无效。", version_error="远端版本无效。", size_error="内容超出容量。",
    )
    try:
        return ledger.validate_document(json.loads(decoded)), sha
    except (ValueError, KeyError, TypeError) as error:
        raise LedgerFormatError(str(error)) from error


def load_document(secrets=None, environ=None, session=None):
    try:
        document, sha = _current(*_connection(secrets, environ, session))
        return {"ok": True, "document": document, "sha": sha}
    except LedgerFormatError as error:
        return {"ok": False, "message": f"台账连上了，但内容和页面这一版对不上（{error}）。记录没有丢，多半是页面还在更新，过几分钟再点「刷新」。"}
    except Exception:
        return {"ok": False, "message": "收件台账暂时没连上，记录没有丢，请稍后点「刷新」。"}


def save_document(document, expected_sha, secrets=None, environ=None, session=None):
    started = False
    try:
        ledger.validate_document(document)
        transport, headers = _connection(secrets, environ, session)
        current, sha = _current(transport, headers)
        if sha != expected_sha:
            return {"ok": False, "conflict": True, "message": CONFLICT}
        _require(current is None or document["revision"] == current["revision"] + 1, "台账序号不连续。")
        payload = {"message": "data: update collection ledger", "branch": BRANCH,
                   "content": base64.b64encode(ledger.serialize(document).encode("utf-8")).decode("ascii")}
        if sha is not None:
            payload["sha"] = sha
        started = True
        response = transport.put(f"{sync.API_ROOT}/repos/{PRIVATE_REPO}/contents/{ledger.REPO_PATH}",
                                 headers=headers, json=payload, timeout=30, allow_redirects=False)
        if response.status_code in (409, 422):
            return {"ok": False, "conflict": True, "message": CONFLICT}
        _require(response.status_code in (200, 201), "保存响应无效。")
        verified, verified_sha = _current(transport, headers)
        _require(verified_sha == response.json().get("content", {}).get("sha") and verified == document, "读回核验失败。")
        return {"ok": True, "document": verified, "sha": verified_sha}
    except Exception:
        return {"ok": False, "message": "保存结果没有确认，请重新读取台账核对。" if started else
                "台账没有保存，请检查内容和私有数据连接。"}


def change(operation, secrets=None, environ=None, session=None):
    """读取、修改、保存。遇到冲突时用最新台账重做一次。内容不合规时抛出 ValueError。"""
    result = {"ok": False, "message": CONFLICT}
    for _attempt in range(2):
        loaded = load_document(secrets, environ, session)
        if not loaded["ok"]:
            return loaded
        if loaded["document"] is None:
            return {"ok": False, "message": "还没有收件台账。"}
        document = operation(loaded["document"])
        if document["revision"] == loaded["document"]["revision"]:
            return loaded
        result = save_document(document, loaded["sha"], secrets, environ, session)
        if not result.get("conflict"):
            break
    return result
