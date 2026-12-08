"""CAS and verified read-back for the M38 private GitHub ledger."""

import base64
import importlib
import json
import random
import re
import time

from utils import dingtalk_radar as radar
from utils import github_backup_sync as github

SYNC_MODULE_VERSION = 3
_REQUIRED_GITHUB_HELPERS = (
    "open_verified_private_repo",
    "get_private_contents",
    "decode_private_contents",
)


def _github_module():
    global github
    if not all(hasattr(github, name) for name in _REQUIRED_GITHUB_HELPERS):
        github = importlib.reload(github)
    return github

PRIVATE_REPO = "yaoy2/yao_1-data"
BRANCH = "main"
MESSAGES = {
    "conflict": "其他设备刚更新了雷达，请重试。",
    "uncertain": "云端保存结果尚未核实，请刷新后核对。",
    "config_error": "雷达私有仓库、分支或访问配置未通过核对。",
    "not_found": "云端尚无对应雷达记录。",
    "validation_error": "雷达数据或变更未通过校验。",
    "network_error": "暂时无法连接雷达私有仓库。",
}


class SyncError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(MESSAGES[code])


def result(code, **fields):
    return {"ok": code == "ok", "code": code, "message": MESSAGES.get(code, ""), **fields}


def _require(condition, message):
    if not condition:
        raise SyncError(message)


def _connection(secrets=None, environ=None, session=None):
    gh = _github_module()
    config = gh.get_backup_sync_config(secrets, environ)
    _require(config["enabled"] and config["repo"].casefold() == PRIVATE_REPO.casefold()
             and config["branch"] == BRANCH, "config_error")
    return gh.open_verified_private_repo(
        config, session, _require, "config_error", "config_error"
    )


def verify_private_repo(**options):
    try:
        _connection(**options)
        return result("ok")
    except SyncError as error:
        return result(error.code)
    except Exception:
        return result("network_error")


def _current(connection, path, validator):
    gh = _github_module()
    transport, headers = connection
    response = gh.get_private_contents(transport, headers, PRIVATE_REPO, path, BRANCH)
    if response.status_code == 404:
        # A missing ref, masked permission error or unexpected body must not
        # be used as the baseline of a first-write CAS.
        try:
            message = response.json().get("message", "")
        except (ValueError, AttributeError):
            raise SyncError("network_error") from None
        if message.casefold() == "not found":
            return None, None
        raise SyncError("config_error")
    _require(response.status_code == 200, "network_error")
    try:
        encoded, sha = gh.decode_private_contents(
            response.json(), radar.MAX_DOCUMENT_BYTES, _require, format_error="validation_error",
            version_error="validation_error", size_error="validation_error",
        )
        return validator(json.loads(encoded)), sha
    except (ValueError, TypeError, KeyError, AttributeError):
        raise SyncError("validation_error") from None


def _load(path, validator, **options):
    try:
        document, sha = _current(_connection(**options), path, validator)
        return result("ok" if sha else "not_found", document=document, sha=sha)
    except SyncError as error:
        return result(error.code)
    except Exception:
        return result("network_error")


def load_document(**options):
    return _load(radar.REPO_PATH, radar.validate_document, **options)


def load_status(**options):
    return _load(radar.STATUS_REPO_PATH, radar.validate_status_document, **options)


def _commit(connection, path, validator, document, sha, message):
    transport, headers = connection
    payload = {"message": message, "branch": BRANCH,
               "content": base64.b64encode(radar.serialize(document).encode("utf-8")).decode("ascii")}
    if sha is not None:
        payload["sha"] = sha
    try:
        response = transport.put(f"{github.API_ROOT}/repos/{PRIVATE_REPO}/contents/{path}",
                                 headers=headers, json=payload, timeout=20, allow_redirects=False)
        if response.status_code in (409, 422):
            return result("conflict")
        if response.status_code in (401, 403, 404):
            return result("config_error")
        if response.status_code not in (200, 201):
            return result("uncertain")
        new_sha = response.json().get("content", {}).get("sha")
        verified, verified_sha = _current(connection, path, validator)
        if not new_sha or new_sha != verified_sha or verified != document:
            return result("uncertain")
        return result("ok", document=verified, sha=verified_sha, changed=True)
    except Exception:
        return result("uncertain")


def _save(path, validator, document, expected_sha, message, transition=None, **options):
    try:
        validator(document)
        _require(expected_sha is None or (
            type(expected_sha) is str and bool(re.fullmatch(r"[a-f0-9]{40,64}", expected_sha))
        ), "validation_error")
        connection = _connection(**options)
        current, sha = _current(connection, path, validator)
        if sha != expected_sha:
            return result("conflict")
        if current == document:
            return result("ok", document=current, sha=sha, changed=False)
        if transition:
            transition(connection, current, document)
        return _commit(connection, path, validator, document, sha, message)
    except SyncError as error:
        return result(error.code)
    except (ValueError, TypeError, KeyError):
        return result("validation_error")
    except Exception:
        return result("network_error")


def _check_archive_transition(connection, before, after):
    radar.check_transition(before, after)
    old = before["archived_tombstones"] if before else {}
    new = after["archived_tombstones"]
    changed_months = {}

    def snapshot(item_id, tombstone):
        month = tombstone["archived_month"]
        if month not in changed_months:
            changed_months[month], _ = _current(connection, _month_path(month), _archive_validator(month))
        archive = changed_months[month] or {"items": {}}
        item = archive["items"].get(item_id, {}).get(tombstone["snapshot"])
        _require(item is not None and radar._tombstone(item) == tombstone, "validation_error")
        return item

    for item_id in new.keys() - old.keys():
        snapshot(item_id, new[item_id])
    if before:
        items = {item["id"]: item for item in after["items"]}
        for item_id in old.keys() - new.keys():
            original = snapshot(item_id, old[item_id])
            restored = radar.apply_user_restore(
                {"items": [original], "updated_at": before["updated_at"], "revision": 0},
                item_id, items[item_id]["reopened_at"],
            )["items"][0]
            _require(restored == items[item_id], "validation_error")


def save_document(document, expected_sha, **options):
    return _save(radar.REPO_PATH, radar.validate_document, document, expected_sha, "data: update dingtalk radar",
                 transition=_check_archive_transition, **options)


def save_status(document, expected_sha, **options):
    return _save(radar.STATUS_REPO_PATH, radar.validate_status_document, document, expected_sha,
                 "data: update dingtalk radar status", **options)


def mutate_document(mutator_fn, max_retries=3, *, prepare=None, known_document=None, known_sha=None, **options):
    """Retry strictly on confirmed conflicts. Never replay an uncertain write."""
    use_known = (known_document is not None and type(known_sha) is str
                 and bool(re.fullmatch(r"[a-f0-9]{40,64}", known_sha)) and prepare is None)
    for attempt in range(max_retries + 1):
        try:
            connection = _connection(**options)
            if attempt == 0 and use_known:
                before, sha = known_document, known_sha
            else:
                before, sha = _current(connection, radar.REPO_PATH, radar.validate_document)
        except SyncError as error:
            return result(error.code)
        except Exception:
            return result("network_error")
        baseline = before if before is not None else radar.new_document()
        try:
            working = prepare(baseline) if prepare else baseline
            after = mutator_fn(working)
            if after == baseline:
                if attempt == 0 and use_known:
                    continue
                return result("ok", document=after, sha=sha, changed=False)
            after = after | {"revision": baseline["revision"] + 1}
            radar.validate_document(after)
            _check_archive_transition(connection, before, after)
        except SyncError as error:
            return result(error.code)
        except (ValueError, TypeError, KeyError):
            return result("validation_error")
        saved = _commit(connection, radar.REPO_PATH, radar.validate_document, after, sha, "data: update dingtalk radar")
        if saved["code"] != "conflict" or attempt == max_retries:
            return saved
        time.sleep(random.uniform(0.025, 0.075) * (2 ** attempt))


def _month_path(month):
    _require(radar.valid_month(month), "validation_error")
    return f"{radar.ARCHIVE_DIR_PREFIX}/{month}.json"


def _archive_validator(month):
    def validate(doc):
        radar._size(doc)
        radar._keys(doc, {"schema_version", "month", "items"})
        radar._require(type(doc["schema_version"]) is int and doc["schema_version"] == 1
                       and doc["month"] == month and type(doc["items"]) is dict)
        for item_id, snapshots in doc["items"].items():
            radar._require(type(snapshots) is dict and bool(snapshots))
            for digest, item in snapshots.items():
                radar.validate_item(item)
                radar._require(item["id"] == item_id and item["status"] in ("done", "merged")
                               and item["closed_at"][:7] == month and radar.fingerprint(item) == digest)
        return doc
    return validate


def load_archive_month(month, **options):
    try:
        return _load(_month_path(month), _archive_validator(month), **options)
    except SyncError as error:
        return result(error.code)


def archive_items_to_month(month_str, items, **options):
    try:
        path = _month_path(month_str)
        validator = _archive_validator(month_str)
        candidate = {}
        for item in items:
            radar.validate_item(item)
            candidate.setdefault(item["id"], {})[radar.fingerprint(item)] = item
        validator({"schema_version": 1, "month": month_str, "items": candidate})
    except (ValueError, TypeError, KeyError, SyncError):
        return result("validation_error")
    for attempt in range(4):
        loaded = _load(path, validator, **options)
        if loaded["code"] not in ("ok", "not_found"):
            return loaded
        current = loaded["document"] or {"schema_version": 1, "month": month_str, "items": {}}
        merged = {key: versions.copy() for key, versions in current["items"].items()}
        for item_id, versions in candidate.items():
            merged.setdefault(item_id, {}).update(versions)
        if merged == current["items"]:
            return result("ok", document=current, sha=loaded["sha"], changed=False)
        next_document = current | {"items": merged}
        saved = _save(path, validator, next_document, loaded["sha"],
                      f"data: archive dingtalk radar {month_str}", **options)
        if saved["code"] != "conflict" or attempt == 3:
            return saved
        time.sleep(random.uniform(0.025, 0.075) * (2 ** attempt))


def archive_before_mutation(doc, now, archive_after_days, **options):
    months, transform = radar.plan_monthly_archive(doc, now, archive_after_days)
    for month, items in months.items():
        saved = archive_items_to_month(month, items, **options)
        if not saved["ok"]:
            raise SyncError(saved["code"])
    return transform(doc)
