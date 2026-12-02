"""M35 private repository sync with write-once immutability and SHA-256 read-back verification."""

import base64
from datetime import datetime, timedelta, timezone
import json
import re

from utils import github_backup_sync as sync
from utils import market_review as review


PRIVATE_REPO = "yaoy2/yao_1-data"
BRANCH = "main"
SHA_RE = re.compile(r"^[a-f0-9]{40,64}$")
MAX_PUBLISH_ATTEMPTS = 3


class _RefConflictError(RuntimeError):
    """Raised when the remote branch advanced before an atomic ref update."""


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _parse_sealed_at(value):
    try:
        dt = datetime.fromisoformat(str(value))
    except ValueError as exc:
        raise ValueError(f"封存时间格式无效：{value!r}") from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=review.BJ_TZ)
    return dt.astimezone(timezone.utc)


def _seal_sort_key(meta):
    return (_parse_sealed_at(meta["sealed_at"]), meta["date"])


def _chain_issues(entries):
    issues = []
    ordered = sorted(entries, key=_seal_sort_key)
    prev_hash = ""
    for meta in ordered:
        d = meta["date"]
        if meta.get("prev_entry_sha256", "") != prev_hash:
            issues.append(
                f"{d} 前序哈希链断裂（预期 {prev_hash[:12] or '空'}，实际 {meta.get('prev_entry_sha256', '')[:12] or '空'}）。"
            )
        prev_hash = meta["content_sha256"]
    return issues


def _resolve_seal_timestamp(clean_date, sealed_at, tail):
    if sealed_at is not None and str(sealed_at).strip():
        clean_ts = str(sealed_at).strip()
        candidate_key = (_parse_sealed_at(clean_ts), clean_date)
        if tail is not None and candidate_key <= _seal_sort_key(tail):
            raise ValueError(
                f"封存时间 {clean_ts} 必须晚于最新已封存记录（{tail['date']} @ {tail['sealed_at']}），以免破坏哈希链顺序。"
            )
        return clean_ts
    now_iso = review.now_beijing_iso()
    if tail is not None and (_parse_sealed_at(now_iso), clean_date) <= _seal_sort_key(tail):
        next_dt = (_parse_sealed_at(tail["sealed_at"]) + timedelta(seconds=1)).astimezone(review.BJ_TZ)
        return next_dt.replace(microsecond=0).isoformat()
    return now_iso


def _connection(secrets=None, environ=None, session=None):
    config = sync.get_backup_sync_config(secrets, environ)
    _require(
        config["enabled"]
        and config["repo"].casefold() == PRIVATE_REPO.casefold()
        and config["branch"] == BRANCH,
        "私有复盘仓库同步配置不可用。",
    )
    transport = sync._session(config, session)
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {config['token']}",
        "X-GitHub-Api-Version": "2022-11-28",
        "Cache-Control": "no-cache, no-store",
    }
    response = transport.get(
        f"{sync.API_ROOT}/repos/{PRIVATE_REPO}",
        headers=headers,
        timeout=20,
        allow_redirects=False,
    )
    _require(response.status_code == 200, "私有仓库不可用。")
    metadata = response.json()
    _require(
        type(metadata) is dict
        and metadata.get("private") is True
        and str(metadata.get("full_name", "")).casefold() == PRIVATE_REPO.casefold(),
        "目标数据仓库未确认为私有仓库，已停止访问。",
    )
    return transport, headers


def _read_text(transport, headers, repo_path, *, ref=BRANCH):
    response = transport.get(
        f"{sync.API_ROOT}/repos/{PRIVATE_REPO}/contents/{repo_path}",
        headers=headers,
        params={"ref": ref},
        timeout=20,
        allow_redirects=False,
    )
    if response.status_code == 404:
        return None, None
    _require(response.status_code == 200, f"无法读取远端文件：{repo_path}")
    payload = response.json()
    _require(type(payload) is dict and payload.get("encoding") == "base64", "远端文件格式无效。")
    sha = payload.get("sha")
    _require(type(sha) is str and SHA_RE.fullmatch(sha), "远端版本哈希无效。")
    raw_b64 = payload.get("content")
    _require(type(raw_b64) is str and len(raw_b64) <= review.MAX_DOCUMENT_BYTES * 2, "文件内容超出上限。")
    decoded = base64.b64decode("".join(raw_b64.split()), validate=True)
    _require(len(decoded) <= review.MAX_DOCUMENT_BYTES, "解码后文件超出上限。")
    return decoded.decode("utf-8"), sha


def _read_json(transport, headers, repo_path, *, ref=BRANCH):
    text, sha = _read_text(transport, headers, repo_path, ref=ref)
    if text is None:
        return None, None
    return json.loads(text), sha


def _read_branch_head(transport, headers):
    response = transport.get(
        f"{sync.API_ROOT}/repos/{PRIVATE_REPO}/git/ref/heads/{BRANCH}",
        headers=headers,
        timeout=20,
        allow_redirects=False,
    )
    _require(response.status_code == 200, f"无法读取远端分支引用：heads/{BRANCH}")
    payload = response.json()
    head_sha = (payload.get("object") or {}).get("sha") if type(payload) is dict else None
    _require(type(head_sha) is str and SHA_RE.fullmatch(head_sha), "远端分支提交哈希无效。")
    return head_sha


def _commit_files_atomic(transport, headers, files_to_write, message, *, head_sha):
    """Write multiple files in a single Git commit with CAS ref update and read-back verification."""
    _require(bool(files_to_write), "缺少待提交的远端文件。")
    commit_resp = transport.get(
        f"{sync.API_ROOT}/repos/{PRIVATE_REPO}/git/commits/{head_sha}",
        headers=headers,
        timeout=20,
        allow_redirects=False,
    )
    _require(commit_resp.status_code == 200, f"无法读取远端提交对象：{head_sha}")
    commit_payload = commit_resp.json()
    base_tree_sha = (commit_payload.get("tree") or {}).get("sha") if type(commit_payload) is dict else None
    _require(type(base_tree_sha) is str and SHA_RE.fullmatch(base_tree_sha), "远端树对象哈希无效。")

    tree_entries = []
    expected_blob_shas = {}
    for repo_path, text in files_to_write.items():
        encoded = text.encode("utf-8")
        _require(len(encoded) <= review.MAX_DOCUMENT_BYTES, f"写入内容超出上限：{repo_path}")
        blob_resp = transport.post(
            f"{sync.API_ROOT}/repos/{PRIVATE_REPO}/git/blobs",
            headers=headers,
            json={
                "content": base64.b64encode(encoded).decode("ascii"),
                "encoding": "base64",
            },
            timeout=25,
            allow_redirects=False,
        )
        _require(blob_resp.status_code in (200, 201), f"创建远端文件对象失败（{repo_path}）：HTTP {blob_resp.status_code}")
        blob_sha = (blob_resp.json() or {}).get("sha")
        _require(type(blob_sha) is str and SHA_RE.fullmatch(blob_sha), f"远端文件对象哈希无效：{repo_path}")
        expected_blob_shas[repo_path] = blob_sha
        tree_entries.append({
            "path": repo_path,
            "mode": "100644",
            "type": "blob",
            "sha": blob_sha,
        })

    tree_resp = transport.post(
        f"{sync.API_ROOT}/repos/{PRIVATE_REPO}/git/trees",
        headers=headers,
        json={"base_tree": base_tree_sha, "tree": tree_entries},
        timeout=25,
        allow_redirects=False,
    )
    _require(tree_resp.status_code in (200, 201), f"创建远端目录树失败：HTTP {tree_resp.status_code}")
    new_tree_sha = (tree_resp.json() or {}).get("sha")
    _require(type(new_tree_sha) is str and SHA_RE.fullmatch(new_tree_sha), "新目录树哈希无效。")

    new_commit_resp = transport.post(
        f"{sync.API_ROOT}/repos/{PRIVATE_REPO}/git/commits",
        headers=headers,
        json={"message": message, "tree": new_tree_sha, "parents": [head_sha]},
        timeout=25,
        allow_redirects=False,
    )
    _require(new_commit_resp.status_code in (200, 201), f"创建远端提交失败：HTTP {new_commit_resp.status_code}")
    new_commit_sha = (new_commit_resp.json() or {}).get("sha")
    _require(type(new_commit_sha) is str and SHA_RE.fullmatch(new_commit_sha), "新提交哈希无效。")

    ref_resp = transport.patch(
        f"{sync.API_ROOT}/repos/{PRIVATE_REPO}/git/refs/heads/{BRANCH}",
        headers=headers,
        json={"sha": new_commit_sha, "force": False},
        timeout=25,
        allow_redirects=False,
    )
    if ref_resp.status_code in (409, 422):
        raise _RefConflictError("云端分支版本冲突，未写入。")
    _require(ref_resp.status_code == 200, f"更新远端分支引用失败：HTTP {ref_resp.status_code}")
    ref_payload = ref_resp.json()
    updated_head = (ref_payload.get("object") or {}).get("sha") if type(ref_payload) is dict else None
    _require(updated_head == new_commit_sha, "更新远端分支后提交哈希未确认。")

    verified_files = {}
    for repo_path, text in files_to_write.items():
        verified, verified_sha = _read_text(transport, headers, repo_path, ref=new_commit_sha)
        _require(
            verified_sha == expected_blob_shas[repo_path] and verified == text,
            f"写入后读回核验不一致：{repo_path}",
        )
        verified_files[repo_path] = (verified, verified_sha)
    return verified_files


def _write_text(transport, headers, repo_path, text, message, *, expected_sha=None):
    encoded = text.encode("utf-8")
    _require(len(encoded) <= review.MAX_DOCUMENT_BYTES, "写入内容超出上限。")
    body = {
        "message": message,
        "branch": BRANCH,
        "content": base64.b64encode(encoded).decode("ascii"),
    }
    if expected_sha is not None:
        body["sha"] = expected_sha
    response = transport.put(
        f"{sync.API_ROOT}/repos/{PRIVATE_REPO}/contents/{repo_path}",
        headers=headers,
        json=body,
        timeout=25,
        allow_redirects=False,
    )
    if response.status_code in (409, 422):
        raise RuntimeError(f"云端版本冲突或目标文件已存在（{repo_path}），未覆盖。")
    _require(response.status_code in (200, 201), f"写入远端失败：HTTP {response.status_code}")
    new_sha = response.json().get("content", {}).get("sha")
    verified, verified_sha = _read_text(transport, headers, repo_path)
    _require(
        new_sha and verified_sha == new_sha and verified == text,
        f"写入后读回核验不一致：{repo_path}",
    )
    return verified, verified_sha


def _write_json(transport, headers, repo_path, document, message, *, expected_sha=None):
    text = review.pretty_json(document)
    verified_text, verified_sha = _write_text(
        transport, headers, repo_path, text, message, expected_sha=expected_sha
    )
    return json.loads(verified_text), verified_sha


def load_index(secrets=None, environ=None, session=None):
    try:
        transport, headers = _connection(secrets, environ, session)
        doc, sha = _read_json(transport, headers, review.INDEX_PATH)
        if doc is None:
            return {"ok": True, "index": review.empty_index(), "sha": None}
        return {"ok": True, "index": review.validate_index(doc), "sha": sha}
    except Exception as exc:
        return {"ok": False, "message": f"复盘索引暂时未读到：{exc}"}


def load_entry(entry_date, *, index_record=None, secrets=None, environ=None, session=None):
    try:
        clean_date = review.validate_iso_date(entry_date)
        transport, headers = _connection(secrets, environ, session)
        entry_doc, entry_sha = _read_json(transport, headers, review.entry_repo_path(clean_date))
        if entry_doc is None:
            return {"ok": False, "not_found": True, "message": f"未找到 {clean_date} 的封存复盘记录。"}
        integrity = review.verify_entry_integrity(entry_doc, index_record=index_record)
        ver_doc, ver_sha = _read_json(transport, headers, review.verification_repo_path(clean_date))
        if ver_doc is not None:
            ver_doc = review.validate_verification_doc(
                ver_doc,
                expected_date=clean_date,
                expected_entry_sha256=entry_doc.get("content_sha256"),
            )
        return {
            "ok": True,
            "entry": entry_doc,
            "entry_sha": entry_sha,
            "integrity": integrity,
            "verification": ver_doc,
            "verification_sha": ver_sha,
        }
    except Exception as exc:
        return {"ok": False, "message": f"读取 {entry_date} 复盘记录失败：{exc}"}


def load_all_archive(secrets=None, environ=None, session=None):
    """Load index plus every sealed entry and optional verification record for search/scorecard."""
    try:
        transport, headers = _connection(secrets, environ, session)
        raw_index, idx_sha = _read_json(transport, headers, review.INDEX_PATH)
        index_doc = review.validate_index(raw_index) if raw_index is not None else review.empty_index()
        entries_by_date = {}
        integrity_by_date = {}
        verifications_by_date = {}
        for meta in index_doc.get("entries", []):
            d = meta["date"]
            entry_doc, _ = _read_json(transport, headers, meta["path"])
            if entry_doc is None:
                integrity_by_date[d] = {"ok": False, "computed_sha256": "", "issues": ["远端档案文件缺失。"]}
                continue
            entries_by_date[d] = entry_doc
            integrity_by_date[d] = review.verify_entry_integrity(entry_doc, index_record=meta)
            v_path = meta.get("verification_path") or review.verification_repo_path(d)
            if meta.get("verification_path"):
                v_doc, _ = _read_json(transport, headers, v_path)
                if v_doc is not None:
                    verifications_by_date[d] = review.validate_verification_doc(
                        v_doc, expected_date=d, expected_entry_sha256=entry_doc.get("content_sha256")
                    )
        return {
            "ok": True,
            "index": index_doc,
            "index_sha": idx_sha,
            "entries": entries_by_date,
            "integrity": integrity_by_date,
            "verifications": verifications_by_date,
        }
    except Exception as exc:
        return {"ok": False, "message": f"加载全库复盘档案失败：{exc}"}


def publish_entry(entry_date, payload, *, sealed_at=None, secrets=None, environ=None, session=None):
    """Write-once immutable seal & publish to private repo in a single atomic commit.

    Refuses overwriting existing dates. If an unindexed sealed entry file already exists
    with intact SHA-256, identical payload hash, and valid hash-chain continuity, registers
    it into index.json without overwriting the sealed entry file.
    """
    clean_date = review.validate_iso_date(entry_date)
    clean_payload = review.validate_payload(payload)
    expected_payload_sha = review.sha256_hex(review.canonical_json(clean_payload))
    transport, headers = _connection(secrets, environ, session)

    for attempt in range(MAX_PUBLISH_ATTEMPTS):
        head_sha = _read_branch_head(transport, headers)
        raw_index, _ = _read_json(transport, headers, review.INDEX_PATH, ref=head_sha)
        index_doc = review.validate_index(raw_index) if raw_index is not None else review.empty_index()

        if any(item["date"] == clean_date for item in index_doc["entries"]):
            raise FileExistsError(f"{clean_date} 已在索引中封存，按不可篡改规则禁止覆盖或修正原档。")

        existing_issues = _chain_issues(index_doc["entries"])
        _require(not existing_issues, "现有复盘索引哈希链异常，已停止写入：" + "；".join(existing_issues))

        path = review.entry_repo_path(clean_date)
        existing, existing_entry_sha = _read_json(transport, headers, path, ref=head_sha)
        files_to_commit = {}

        if existing is not None:
            integrity = review.verify_entry_integrity(existing)
            if not integrity["ok"] or existing.get("date") != clean_date:
                raise FileExistsError(f"远端文件 {path} 已存在且完整性校验未通过，按不可篡改规则禁止覆盖或修正原档。")
            if existing.get("content_sha256") != expected_payload_sha:
                raise FileExistsError(f"远端文件 {path} 已存在，按不可篡改规则禁止覆盖或修正原档。")
            if sealed_at is not None and str(sealed_at).strip() and existing.get("sealed_at") != str(sealed_at).strip():
                raise FileExistsError(f"远端文件 {path} 已存在且封存时间不同，按不可篡改规则禁止覆盖或修正原档。")
            sealed = existing
            new_record = review.build_index_record(sealed)
            recovery_issues = _chain_issues([*index_doc["entries"], new_record])
            _require(
                not recovery_issues,
                f"远端文件 {path} 已存在但未入索引，且无法衔接当前哈希链：" + "；".join(recovery_issues),
            )
            commit_msg = f"data(m35): register existing sealed market review {clean_date} in index"
        else:
            # Link hash chain strictly by sealing order so backfilling earlier dates stays chain-consistent.
            ordered_entries = sorted(index_doc["entries"], key=_seal_sort_key)
            tail = ordered_entries[-1] if ordered_entries else None
            prev_hash = tail["content_sha256"] if tail else ""
            seal_ts = _resolve_seal_timestamp(clean_date, sealed_at, tail)
            sealed = review.seal_entry(clean_date, clean_payload, sealed_at=seal_ts, prev_entry_sha256=prev_hash)
            new_record = review.build_index_record(sealed)
            files_to_commit[path] = review.pretty_json(sealed)
            commit_msg = f"data(m35): seal and register market review {clean_date}"

        updated_entries = sorted(
            [*index_doc["entries"], new_record],
            key=lambda item: item["date"],
            reverse=True,
        )
        updated_index = {
            "schema_version": review.SCHEMA_VERSION,
            "updated_at": sealed["sealed_at"],
            "entries": updated_entries,
        }
        review.validate_index(updated_index)
        files_to_commit[review.INDEX_PATH] = review.pretty_json(updated_index)

        try:
            committed = _commit_files_atomic(
                transport,
                headers,
                files_to_commit,
                commit_msg,
                head_sha=head_sha,
            )
        except _RefConflictError:
            if attempt + 1 < MAX_PUBLISH_ATTEMPTS:
                continue
            raise RuntimeError(f"云端版本持续冲突，{clean_date} 封存未写入，请稍后重试。") from None

        if path in committed:
            saved_entry = json.loads(committed[path][0])
            entry_sha = committed[path][1]
        else:
            saved_entry = sealed
            entry_sha = existing_entry_sha
        saved_index = json.loads(committed[review.INDEX_PATH][0])
        new_idx_sha = committed[review.INDEX_PATH][1]
        return {
            "ok": True,
            "entry": saved_entry,
            "entry_sha": entry_sha,
            "index": saved_index,
            "index_sha": new_idx_sha,
        }


def append_verification(entry_date, new_checks, *, secrets=None, environ=None, session=None):
    """Append post-hoc verification checks to verifications/<date>_checks.json without touching sealed entry."""
    clean_date = review.validate_iso_date(entry_date)
    _require(isinstance(new_checks, list) and len(new_checks) > 0, "请提供至少 1 条回验记录。")
    transport, headers = _connection(secrets, environ, session)

    raw_index, idx_sha = _read_json(transport, headers, review.INDEX_PATH)
    _require(raw_index is not None, "复盘索引不存在，无法回验。")
    index_doc = review.validate_index(raw_index)
    meta = next((item for item in index_doc["entries"] if item["date"] == clean_date), None)
    _require(meta is not None, f"未在索引中找到 {clean_date}。")

    entry_doc, _ = _read_json(transport, headers, meta["path"])
    _require(entry_doc is not None, f"远端原档 {meta['path']} 不存在。")
    integrity = review.verify_entry_integrity(entry_doc, index_record=meta)
    _require(integrity["ok"], "原档封存校验未通过，已停止追加回验：" + "；".join(integrity["issues"]))

    valid_pred_ids = {p["id"] for p in entry_doc["payload"].get("predictions", [])}
    for chk in new_checks:
        _require(
            isinstance(chk, dict) and chk.get("prediction_id") in valid_pred_ids,
            f"回验关联的预测 ID 不存在于原档：{chk.get('prediction_id') if isinstance(chk, dict) else chk!r}",
        )

    v_path = review.verification_repo_path(clean_date)
    existing_v, v_sha = _read_json(transport, headers, v_path)
    existing_checks = []
    if existing_v is not None:
        validated_existing = review.validate_verification_doc(
            existing_v, expected_date=clean_date, expected_entry_sha256=entry_doc["content_sha256"]
        )
        existing_checks = validated_existing["checks"]
    existing_ids = {c["check_id"] for c in existing_checks}
    for chk in new_checks:
        _require(chk.get("check_id") not in existing_ids, f"回验 ID 已存在，禁止覆盖历史回验：{chk.get('check_id')}")

    merged_doc = review.validate_verification_doc(
        {
            "schema_version": review.SCHEMA_VERSION,
            "entry_date": clean_date,
            "entry_sha256": entry_doc["content_sha256"],
            "checks": [*existing_checks, *new_checks],
        },
        expected_date=clean_date,
        expected_entry_sha256=entry_doc["content_sha256"],
    )
    saved_v, new_v_sha = _write_json(
        transport,
        headers,
        v_path,
        merged_doc,
        f"data(m35): append verification checks for {clean_date}",
        expected_sha=v_sha,
    )

    updated_entries = []
    for item in index_doc["entries"]:
        if item["date"] == clean_date:
            updated_entries.append(review.build_index_record(entry_doc, saved_v))
        else:
            updated_entries.append(item)
    updated_index = {
        "schema_version": review.SCHEMA_VERSION,
        "updated_at": review.now_beijing_iso(),
        "entries": updated_entries,
    }
    saved_index, new_idx_sha = _write_json(
        transport,
        headers,
        review.INDEX_PATH,
        updated_index,
        f"data(m35): update verification summary for {clean_date}",
        expected_sha=idx_sha,
    )
    return {
        "ok": True,
        "verification": saved_v,
        "verification_sha": new_v_sha,
        "index": saved_index,
        "index_sha": new_idx_sha,
    }


def load_policy_index(secrets=None, environ=None, session=None):
    """Load and SHA-256 verify the policy quotes index from yaoy2/yao_1-data."""
    try:
        transport, headers = _connection(secrets, environ, session)
        doc, sha = _read_json(transport, headers, review.POLICY_INDEX_PATH)
        if doc is None:
            return {"ok": True, "policy_index": review.empty_policy_index(), "sha": None}
        return {"ok": True, "policy_index": review.validate_policy_index(doc), "sha": sha}
    except Exception as exc:
        return {"ok": False, "message": f"政策原文库暂时未读到：{exc}"}


def load_watchlist(secrets=None, environ=None, session=None):
    """Load the mutable personal M35 watchlist from yaoy2/yao_1-data."""
    try:
        transport, headers = _connection(secrets, environ, session)
        doc, sha = _read_json(transport, headers, review.WATCHLIST_PATH)
        if doc is None:
            return {"ok": True, "watchlist": review.empty_watchlist(), "sha": None}
        return {"ok": True, "watchlist": review.validate_watchlist(doc), "sha": sha}
    except Exception as exc:
        return {"ok": False, "message": f"私有自选股列表暂时未读到：{exc}"}


def update_watchlist(
    *,
    add_items=None,
    remove_codes=None,
    secrets=None,
    environ=None,
    session=None,
):
    """Pull-merge-push the mutable personal M35 watchlist in yaoy2/yao_1-data with CAS protection."""
    clean_adds = [review.validate_watchlist_item(it) for it in (add_items or [])]
    clean_removes = {review.normalize_watchlist_code(c) for c in (remove_codes or [])}
    _require(bool(clean_adds or clean_removes), "请至少指定要新增或移除的自选股。")

    transport, headers = _connection(secrets, environ, session)
    raw_doc, existing_sha = _read_json(transport, headers, review.WATCHLIST_PATH)
    current = review.validate_watchlist(raw_doc) if raw_doc is not None else review.empty_watchlist()

    now_iso = review.now_beijing_iso()
    by_code = {it["code"]: dict(it) for it in current["items"]}
    order = [it["code"] for it in current["items"]]

    added_codes = []
    updated_codes = []
    for item in clean_adds:
        code = item["code"]
        if code in by_code:
            existing = by_code[code]
            changed = False
            if item["name"] and item["name"] != existing.get("name"):
                existing["name"] = item["name"]
                changed = True
            if item["note"] and item["note"] != existing.get("note"):
                existing["note"] = item["note"]
                changed = True
            if changed:
                updated_codes.append(code)
        else:
            item["added_at"] = item["added_at"] or now_iso
            by_code[code] = item
            order.append(code)
            added_codes.append(code)

    removed_actual = []
    if clean_removes:
        new_order = []
        for code in order:
            if code in clean_removes:
                by_code.pop(code, None)
                removed_actual.append(code)
            else:
                new_order.append(code)
        order = new_order

    next_doc = review.validate_watchlist(
        {
            "schema_version": review.SCHEMA_VERSION,
            "updated_at": now_iso,
            "items": [by_code[c] for c in order],
        }
    )
    saved_doc, new_sha = _write_json(
        transport,
        headers,
        review.WATCHLIST_PATH,
        next_doc,
        f"data(m35): update private watchlist (+{len(added_codes)}/-{len(removed_actual)})",
        expected_sha=existing_sha,
    )
    return {
        "ok": True,
        "added": added_codes,
        "updated": updated_codes,
        "removed": removed_actual,
        "watchlist": saved_doc,
        "sha": new_sha,
    }


def publish_policies(items, *, scope_note="", secrets=None, environ=None, session=None):
    """Append verbatim policy quotes to policies/index.json and archive per-day Markdown files.

    Existing policy quotes are immutable: attempting to alter the verbatim quote/title/date of an
    existing policy ID is rejected with FileExistsError.
    """
    _require(isinstance(items, list) and len(items) > 0, "请提供至少 1 条政策原文记录。")
    clean_incoming = [review.validate_policy_item(it) for it in items]
    transport, headers = _connection(secrets, environ, session)

    raw_index, idx_sha = _read_json(transport, headers, review.POLICY_INDEX_PATH)
    current = review.validate_policy_index(raw_index) if raw_index is not None else review.empty_policy_index()

    by_id = {it["id"]: dict(it) for it in current["items"]}
    touched_dates = set()
    added_ids = []
    for item in clean_incoming:
        pid = item["id"]
        if pid in by_id:
            if by_id[pid]["quote_sha256"] != item["quote_sha256"]:
                raise FileExistsError(f"政策条目 {pid} 原文已封存，禁止篡改历史原话。")
            # Allow associating additional review_dates or keywords without altering verbatim quote
            merged_dates = sorted(set(by_id[pid].get("review_dates", [])) | set(item.get("review_dates", [])))
            merged_kws = list(dict.fromkeys([*by_id[pid].get("keywords", []), *item.get("keywords", [])]))
            by_id[pid]["review_dates"] = merged_dates
            by_id[pid]["keywords"] = merged_kws
        else:
            by_id[pid] = item
            added_ids.append(pid)
        touched_dates.add(item["published_date"])

    all_items = review.sort_policy_items(list(by_id.values()), chronological=False)
    scope_notes = dict(current.get("scope_notes", {}))
    written_md = []
    for pub_date in sorted(touched_dates):
        if scope_note:
            scope_notes[pub_date] = scope_note
        day_items = [it for it in all_items if it["published_date"] == pub_date]
        md_path = review.policy_day_md_path(pub_date)
        _, existing_md_sha = _read_text(transport, headers, md_path)
        md_text = review.render_policy_day_markdown(
            pub_date, day_items, scope_note=scope_notes.get(pub_date, "")
        )
        _write_text(
            transport,
            headers,
            md_path,
            md_text,
            f"data(m35): archive policy quotes markdown for {pub_date}",
            expected_sha=existing_md_sha,
        )
        written_md.append(md_path)

    updated_index = review.validate_policy_index(
        {
            "schema_version": review.SCHEMA_VERSION,
            "updated_at": review.now_beijing_iso(),
            "scope_notes": scope_notes,
            "items": all_items,
        }
    )
    saved_index, new_idx_sha = _write_json(
        transport,
        headers,
        review.POLICY_INDEX_PATH,
        updated_index,
        f"data(m35): update policy quotes index ({', '.join(sorted(touched_dates))})",
        expected_sha=idx_sha,
    )
    return {
        "ok": True,
        "added_ids": added_ids,
        "written_md": written_md,
        "policy_index": saved_index,
        "index_sha": new_idx_sha,
    }


def audit_archive(secrets=None, environ=None, session=None):
    """Audit SHA-256 seals, hash chain continuity, and policy quote integrity in yaoy2/yao_1-data."""
    loaded = load_all_archive(secrets=secrets, environ=environ, session=session)
    if not loaded["ok"]:
        return loaded
    index_doc = loaded["index"]
    entries = loaded["entries"]
    integrity = loaded["integrity"]
    chain_issues = _chain_issues(index_doc["entries"])
    entry_issues = {d: info["issues"] for d, info in integrity.items() if not info["ok"]}

    policy_res = load_policy_index(secrets=secrets, environ=environ, session=session)
    policy_ok = bool(policy_res.get("ok"))
    policy_count = len(policy_res["policy_index"]["items"]) if policy_ok else 0
    policy_error = "" if policy_ok else policy_res.get("message", "政策原文库校验失败")

    return {
        "ok": not chain_issues and not entry_issues and policy_ok,
        "count": len(index_doc["entries"]),
        "dates": [m["date"] for m in index_doc["entries"]],
        "chain_issues": chain_issues,
        "entry_issues": entry_issues,
        "entries_loaded": len(entries),
        "policy_count": policy_count,
        "policy_error": policy_error,
    }
