"""Per-browser authentication and cloud state for the M38 board."""

from concurrent.futures import Future
from hashlib import sha256
import hmac
import importlib
import os
import re
from threading import Thread
from time import monotonic

from utils import budget_auth, dingtalk_radar as radar, dingtalk_radar_sync as cloud


def get_radar_password(secrets=None, environ=None):
    environ = os.environ if environ is None else environ
    return (
        budget_auth._read_mapping_value(secrets, "dingtalk_radar_password")
        or budget_auth._read_mapping_value(secrets, "DINGTALK_RADAR_PASSWORD")
        or budget_auth._read_mapping_value(environ, "DINGTALK_RADAR_PASSWORD")
        or budget_auth.get_budget_password(secrets, environ)
    )


def credential(secrets=None, environ=None):
    password = get_radar_password(secrets, environ)
    proof = sha256(f"M38:{password}".encode("utf-8")).hexdigest() if password else None
    return password, proof


def is_authenticated(session_state, proof):
    previous = session_state.get("m38_auth")
    return bool(proof and isinstance(previous, str) and previous.isascii()
                and hmac.compare_digest(previous, proof))


def clear_session(session_state):
    for key in list(session_state):
        if key.startswith("m38_"):
            del session_state[key]


def markdown_literal(text):
    return re.sub(r"([\\\[\]()*_!~$<>\x60])", r"\\\1", text).replace("\n", " ")


def invalidate_cache(session_state):
    session_state.pop("m38_last_load", None)


def load_cloud(session_state, secrets=None, force=False, ttl_seconds=60):
    global cloud
    if force:
        invalidate_cache(session_state)
    last_load = session_state.get("m38_last_load")
    if last_load is not None and monotonic() - last_load < ttl_seconds:
        return
    if getattr(cloud, "SYNC_MODULE_VERSION", 0) < 3:
        cloud = importlib.reload(cloud)
    session_state["m38_last_load"] = monotonic()
    for name, loader in (("status", cloud.load_status), ("document", cloud.load_document)):
        if name == "document" and session_state.get("m38_pending"):
            continue
        loaded = loader(secrets=secrets)
        error_key = f"m38_{name}_error"
        if loaded["code"] in ("ok", "not_found"):
            document = loaded["document"]
            if name == "document":
                document = document if document is not None else radar.new_document()
                session_state["m38_sha"] = loaded.get("sha")
            session_state[f"m38_{name}"] = document
            session_state.pop(error_key, None)
        else:
            session_state[error_key] = loaded["message"]


def finish_write(session_state):
    pending = session_state.get("m38_pending")
    if not pending or not pending[0].done():
        return False, None, None
    future, before, before_sha, toast = session_state.pop("m38_pending")
    try:
        saved = future.result()
    except Exception:
        saved = cloud.result("network_error")
    if saved["ok"]:
        session_state["m38_document"] = saved["document"]
        session_state["m38_sha"] = saved.get("sha")
        session_state.pop("m38_write_error", None)
        return True, toast, None

    session_state["m38_document"] = before
    session_state["m38_sha"] = before_sha
    session_state["m38_write_error"] = saved["message"]
    return True, None, saved["message"]


def submit_mutation(session_state, mutator, toast, *, secrets=None, optimistic=True, before_save=None):
    """Save in the background; before_save runs first and a failure leaves the radar unchanged."""
    if session_state.get("m38_pending"):
        return
    before = session_state["m38_document"]
    before_sha = session_state.get("m38_sha")
    if optimistic:
        try:
            session_state["m38_document"] = mutator(before)
        except ValueError:
            session_state["m38_write_error"] = cloud.MESSAGES["validation_error"]
            return

    future = Future()
    session_state["m38_pending"] = (future, before, before_sha, toast)
    session_state.pop("m38_write_error", None)

    def save():
        if before_save is not None:
            try:
                before_save()
            except Exception as exc:
                message = str(exc) if isinstance(exc, (RuntimeError, ValueError)) and str(exc) else ""
                future.set_result({"ok": False, "code": "local_error",
                                   "message": message or "前置写入失败，雷达未修改。"})
                return
        try:
            future.set_result(cloud.mutate_document(
                mutator, known_document=before, known_sha=before_sha, secrets=secrets,
            ))
        except Exception:
            future.set_result(cloud.result("network_error"))

    Thread(target=save, daemon=True, name="m38-cas").start()
