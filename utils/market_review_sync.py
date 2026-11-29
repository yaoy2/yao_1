"""M35 private repository sync with write-once immutability and SHA-256 read-back verification."""

import base64
import json
import re

from utils import github_backup_sync as sync
from utils import market_review as review


PRIVATE_REPO = "yaoy2/yao_1-data"
BRANCH = "main"
SHA_RE = re.compile(r"^[a-f0-9]{40,64}$")


def _require(condition, message):
    if not condition:
        raise ValueError(message)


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


def _read_json(transport, headers, repo_path):
    response = transport.get(
        f"{sync.API_ROOT}/repos/{PRIVATE_REPO}/contents/{repo_path}",
        headers=headers,
        params={"ref": BRANCH},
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
    return json.loads(decoded.decode("utf-8")), sha


def _write_json(transport, headers, repo_path, document, message, *, expected_sha=None):
    encoded = review.pretty_json(document).encode("utf-8")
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
    verified, verified_sha = _read_json(transport, headers, repo_path)
    _require(
        new_sha and verified_sha == new_sha and verified == document,
        f"写入后读回核验不一致：{repo_path}",
    )
    return verified, verified_sha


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
    """Write-once immutable seal & publish to private repo. Refuses overwriting existing dates."""
    clean_date = review.validate_iso_date(entry_date)
    transport, headers = _connection(secrets, environ, session)

    raw_index, idx_sha = _read_json(transport, headers, review.INDEX_PATH)
    index_doc = review.validate_index(raw_index) if raw_index is not None else review.empty_index()

    if any(item["date"] == clean_date for item in index_doc["entries"]):
        raise FileExistsError(f"{clean_date} 已在索引中封存，按不可篡改规则禁止覆盖或修正原档。")

    path = review.entry_repo_path(clean_date)
    existing, _ = _read_json(transport, headers, path)
    if existing is not None:
        raise FileExistsError(f"远端文件 {path} 已存在，按不可篡改规则禁止覆盖或修正原档。")

    # Link hash chain to the latest existing sealed entry (chronologically prior or newest in index)
    prior_entries = sorted(index_doc["entries"], key=lambda x: (x["date"], x["sealed_at"]))
    prev_hash = prior_entries[-1]["content_sha256"] if prior_entries else ""

    sealed = review.seal_entry(clean_date, payload, sealed_at=sealed_at, prev_entry_sha256=prev_hash)
    # Write-once: expected_sha=None causes GitHub API to reject if the file appeared concurrently.
    saved_entry, entry_sha = _write_json(
        transport,
        headers,
        path,
        sealed,
        f"data(m35): seal market review {clean_date}",
        expected_sha=None,
    )

    new_record = review.build_index_record(saved_entry)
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
    saved_index, new_idx_sha = _write_json(
        transport,
        headers,
        review.INDEX_PATH,
        updated_index,
        f"data(m35): register market review {clean_date} in index",
        expected_sha=idx_sha,
    )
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


def audit_archive(secrets=None, environ=None, session=None):
    """Audit SHA-256 seals and hash chain continuity across every entry in yaoy2/yao_1-data."""
    loaded = load_all_archive(secrets=secrets, environ=environ, session=session)
    if not loaded["ok"]:
        return loaded
    index_doc = loaded["index"]
    entries = loaded["entries"]
    integrity = loaded["integrity"]
    chain_issues = []
    chronological = sorted(index_doc["entries"], key=lambda x: (x["date"], x["sealed_at"]))
    prev_hash = ""
    for meta in chronological:
        d = meta["date"]
        if meta.get("prev_entry_sha256", "") != prev_hash:
            chain_issues.append(f"{d} 前序哈希链断裂（预期 {prev_hash[:12] or '空'}，实际 {meta.get('prev_entry_sha256', '')[:12] or '空'}）。")
        prev_hash = meta["content_sha256"]
    entry_issues = {d: info["issues"] for d, info in integrity.items() if not info["ok"]}
    return {
        "ok": not chain_issues and not entry_issues,
        "count": len(index_doc["entries"]),
        "dates": [m["date"] for m in index_doc["entries"]],
        "chain_issues": chain_issues,
        "entry_issues": entry_issues,
        "entries_loaded": len(entries),
    }
