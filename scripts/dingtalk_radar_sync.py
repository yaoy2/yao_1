"""M38 collector entry point. Real reads and scheduling require explicit setup."""

import argparse
from contextlib import contextmanager
from datetime import datetime, timedelta
import errno
from itertools import chain
import json
import logging
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from utils import dingtalk_radar as radar
from utils import dingtalk_radar_capture as capture
from utils import dingtalk_radar_sync as cloud

LOG = logging.getLogger("dingtalk_radar")
CONFIG_NAME = "collector.local.json"
STATUS_NAME = "local_status.json"
LOCK_NAME = "run.lock"


class LocalConfigError(Exception):
    pass


class RunLocked(Exception):
    pass


@contextmanager
def run_lock(path):
    """Lock one byte with an OS-released, nonblocking Windows lock."""
    if sys.platform != "win32":
        raise LocalConfigError("雷达采集锁需要 Windows。")
    import msvcrt

    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as error:
            if error.errno in (errno.EACCES, errno.EDEADLK, errno.EAGAIN):
                raise RunLocked() from None
            raise
        try:
            yield
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


def is_run_locked(path):
    if not path.exists():
        return False
    try:
        with run_lock(path):
            return False
    except RunLocked:
        return True


def _validate_local(local):
    try:
        profile = local["dws_profile"]
        user_id = local["self_user_id"]
        names = local["self_names"]
        machine = local["machine_id"]
        effort = local.get("codex_reasoning_effort")
        model = local.get("codex_model")
        if not (
            type(profile) is str and re.fullmatch(r"[^:<>,\s]+:[^:<>,\s]+", profile)
            and type(user_id) is str and profile.split(":")[1] == user_id
            and type(names) is list and 1 <= len(names) <= 10
            and all(type(name) is str and 0 < len(name.strip()) <= 40 and "<" not in name for name in names)
            and type(machine) is str and re.fullmatch(r"[a-zA-Z0-9_.-]{1,64}", machine)
            and (effort is None or effort in ("minimal", "low", "medium", "high", "xhigh", "max", "ultra"))
            and (model is None or (type(model) is str and bool(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}", model))))
        ):
            raise ValueError
        return local
    except (ValueError, TypeError, KeyError, AttributeError):
        raise LocalConfigError("本机雷达配置无效，请运行 init-local 或检查账号与机器标识。") from None


def load_local(path):
    try:
        return _validate_local(json.loads(path.read_text(encoding="utf-8-sig")))
    except (ValueError, OSError, UnicodeError):
        raise LocalConfigError("本机雷达配置不可用，请运行 init-local。") from None


def init_local(args, directory):
    profile = args.dws_profile or input("DWS profile (corpId:userId): ").strip()
    user_id = args.self_user_id or profile.partition(":")[2]
    names = args.self_name or [input("本人钉钉显示姓名: ").strip()]
    machine = args.machine_id or input("非个人机器标识（英文、数字、点、横线或下划线）: ").strip()
    local = _validate_local(dict(dws_profile=profile, self_user_id=user_id, self_names=names, machine_id=machine,
                                 codex_model=args.codex_model, codex_reasoning_effort=args.codex_reasoning_effort))
    directory.mkdir(parents=True, exist_ok=True)
    try:
        with (directory / CONFIG_NAME).open("x", encoding="utf-8") as file:
            json.dump(local, file, ensure_ascii=False, indent=2)
    except FileExistsError:
        raise LocalConfigError("本机配置已存在，请直接编辑原配置。") from None
    LOG.info("本机雷达配置已生成。")
    return 0


def _require_cloud(response, optional=False):
    if not response["ok"] and not (optional and response["code"] == "not_found"):
        raise cloud.SyncError(response["code"])
    return response["document"]


def _local_status(path):
    try:
        return radar.validate_status_document(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError, KeyError):
        return None


def _write_local_status(path, status):
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, prefix="status-",
                                suffix="-可删.json", delete=False) as file:
            temporary = Path(file.name)
            file.write(radar.serialize(status))
        temporary.replace(path)
    finally:
        if temporary:
            temporary.unlink(missing_ok=True)


def _latest_time(*values):
    return max((value for value in values if value), key=radar.parse_shanghai_time, default=None)


def status_snapshot(local, previous_local, previous_cloud, now, watermark, category):
    now = radar.iso_time(now)
    previous_local = previous_local or {}
    previous_cloud = previous_cloud or {}
    last_success = _latest_time(previous_local.get("last_success_at"), previous_cloud.get("last_success_at"))
    last_status = max((previous_local, previous_cloud), key=lambda entry: radar.parse_shanghai_time(
        entry.get("last_run_at") or "2000-01-01 00:00:00"
    ))
    return radar.validate_status_document({
        "machine_id": local["machine_id"], "last_run_at": now, "last_success_at": last_success if category else now,
        "status": "error" if category else "ok", "consecutive_failures": last_status.get("consecutive_failures", 0) + 1 if category else 0,
        "validation_failure_count": max(previous_local.get("validation_failure_count", 0),
                                        previous_cloud.get("validation_failure_count", 0)) + int(category == "validation_error"),
        "last_watermark": _latest_time(watermark, previous_local.get("last_watermark"), previous_cloud.get("last_watermark")),
        "error_category": category,
    })


def should_publish_status(previous, current, has_new_messages, reconcile_today, interval_minutes):
    if not previous or has_new_messages or reconcile_today:
        return True
    last = radar.parse_shanghai_time(previous["last_run_at"])
    now = radar.parse_shanghai_time(current["last_run_at"])
    return (now.date() != last.date() or previous["status"] != current["status"]
            or previous["error_category"] != current["error_category"]
            or now - last >= timedelta(minutes=interval_minutes))


def _publish_status(path, local, now, watermark, category, has_messages, args, config):
    previous_local = _local_status(path)
    for _ in range(4):
        loaded = cloud.load_status()
        if loaded["code"] not in ("ok", "not_found"):
            _write_local_status(path, status_snapshot(local, previous_local, None, now, watermark, category))
            raise cloud.SyncError(loaded["code"])
        previous = loaded["document"]
        status = status_snapshot(local, previous_local, previous, now, watermark, category)
        _write_local_status(path, status)
        if previous and radar.parse_shanghai_time(previous["last_run_at"]) > radar.parse_shanghai_time(now):
            return
        if not should_publish_status(previous, status, has_messages, args.reconcile_today,
                                     config["heartbeat_max_interval_minutes"]):
            return
        saved = cloud.save_status(status, loaded["sha"])
        if saved["code"] != "conflict":
            _require_cloud(saved)
            return
    raise cloud.SyncError("conflict")


def _prepare_archive(doc, now, config):
    return cloud.archive_before_mutation(doc, now, config["archive_after_days"])


def _commit_batch(doc, extraction, messages, watermark, active, contacts, now, args, config):
    entries = [{"h": radar.message_hash(*capture.message_key(row)), "at": row["at"]} for row in messages.values()]

    def mutate(latest):
        return radar.apply_extraction(latest, extraction, messages, watermark, entries, active, contacts, now,
                                      active_group_ttl_hours=config["active_group_ttl_hours"])

    if args.dry_run:
        candidate = mutate(doc)
        if candidate != doc:
            radar.check_transition(doc, candidate)
        _, prune = radar.plan_monthly_archive(candidate, now, config["archive_after_days"])
        radar.validate_document(prune(candidate))
        return candidate
    return _require_cloud(cloud.mutate_document(mutate, prepare=lambda latest: _prepare_archive(latest, now, config)))


def run_collector(args, local, config, directory, now=None):
    fixed_clock = now is not None
    now = radar.parse_shanghai_time(now or datetime.now(radar.SHANGHAI_TZ))
    if not args.force and not radar.is_workday(now, config):
        LOG.info("当前为非工作日，已跳过。")
        return 0
    client = capture.DwsClient(local, raw_dir=directory / "raw" if args.save_raw else None)
    watermark, has_messages, category = None, False, None
    try:
        capture.prune_raw(directory / "raw")
        client.verify_identity()
        doc = _require_cloud(cloud.load_document(), optional=True) or radar.new_document(now)
        watermark = doc["watermark"]
        start, end = capture.capture_window(doc, now, config, args.lookback_minutes, args.reconcile_today)
        backfill = ()
        if args.reconcile_today and watermark:
            backlog = radar.parse_shanghai_time(watermark).replace(microsecond=0) - timedelta(seconds=config["overlap_seconds"])
            backfill = capture.segment_windows(backlog, min(start, end), config["max_segment_hours"])
        windows = chain(backfill, capture.segment_windows(start, end, config["max_segment_hours"]))
        for segment_start, segment_end in windows:
            rows = client.read_window(segment_start, segment_end, config["min_split_minutes"])
            eligible, active, contacts = capture.filter_messages(rows, doc, now, config["active_group_ttl_hours"],
                                                                  client.contact_name)
            new = capture.unseen_messages(eligible, doc)
            batches = capture.message_batches(new, config["batch_max_messages"], config["batch_max_chars"])
            has_messages = has_messages or bool(batches)
            for batch in batches:
                messages = capture.input_messages(batch)
                matters = capture.related_matters(doc, batch, now)
                extracted = capture.extract(messages, matters, local, config)
                radar.validate_extraction_result(extracted, messages, {item["id"]: item["conversation_id"] for item in matters})
                doc = _commit_batch(doc, extracted, messages, batch[-1]["at"], active, contacts, now, args, config)
                watermark = doc["watermark"]
            doc = _commit_batch(doc, capture.EMPTY_EXTRACTION, {}, segment_end, active, contacts, now, args, config)
            watermark = doc["watermark"]
    except radar.RadarValidationError:
        category = "validation_error"
    except capture.CaptureError as error:
        category = error.category
    except cloud.SyncError as error:
        category = error.code
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        category = "local_error"

    if not args.dry_run:
        try:
            finished_at = now if fixed_clock else datetime.now(radar.SHANGHAI_TZ)
            _publish_status(directory / STATUS_NAME, local, finished_at, watermark, category, has_messages, args, config)
        except (OSError, cloud.SyncError, ValueError):
            LOG.error("雷达心跳保存未核实。")
            category = category or "network_error"
    if category:
        LOG.error("雷达运行未完成 (%s)。", category)
        return 1
    LOG.info("雷达%s完成。", "试跑" if args.dry_run else "采集")
    return 0


def doctor(local, config, now=None):
    now = radar.parse_shanghai_time(now or datetime.now(radar.SHANGHAI_TZ))
    for year in sorted({str(now.year), "2027"}):
        if not config["workday_calendar"].get(year, {}).get("source"):
            LOG.warning("%s 年节假日未录入官方文号，按周一至周五运行。", year)
    try:
        client = capture.DwsClient(local)
        client.verify_identity()
        end = now.replace(microsecond=0) - timedelta(seconds=config["safe_end_lag_seconds"])
        client.read_feed("list-all", end - timedelta(seconds=1), end)
        capture.verify_codex_features()
        sample = {"example": {
            "id": "example", "conversation_id": "demo", "conversation_name": "演示", "source_type": "direct",
            "at": radar.iso_time(now), "sender_name": "演示角色", "is_self": False, "text": "请整理演示材料。",
        }}
        extracted = capture.extract(sample, [], {**local, "self_names": ["演示用户"]}, config)
        radar.validate_extraction_result(extracted, sample, set())
        verified = cloud.verify_private_repo()
        if not verified["ok"]:
            raise cloud.SyncError(verified["code"])
    except (capture.CaptureError, radar.RadarValidationError, cloud.SyncError, OSError, ValueError):
        LOG.error("雷达体检失败 (%s)。", sys.exc_info()[0].__name__)
        return 1
    LOG.info("雷达体检通过。")
    return 0


def _positive(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("请输入正整数。")
    return number


def main(argv=None, *, directory=None):
    parser = argparse.ArgumentParser(description="M38 钉钉事项雷达")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("doctor")
    collect = sub.add_parser("run")
    for flag in ("force", "dry-run", "reconcile-today", "save-raw"):
        collect.add_argument("--" + flag, action="store_true")
    collect.add_argument("--lookback-minutes", type=_positive, default=60)
    init = sub.add_parser("init-local")
    for field in ("dws-profile", "self-user-id", "machine-id", "codex-model", "codex-reasoning-effort"):
        init.add_argument("--" + field)
    init.add_argument("--self-name", action="append")
    args = parser.parse_args(argv)
    directory = directory or radar.LOCAL_DIR
    try:
        if args.command == "init-local":
            return init_local(args, directory)
        config = radar.load_config()
        if args.command == "doctor":
            return doctor(load_local(directory / CONFIG_NAME), config)
        with run_lock(directory / LOCK_NAME):
            return run_collector(args, load_local(directory / CONFIG_NAME), config, directory)
    except RunLocked:
        LOG.info("雷达采集器运行中。")
        return 3
    except (LocalConfigError, OSError, ValueError, EOFError):
        LOG.error("雷达本机配置或运行目录不可用。")
        return 1


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    raise SystemExit(main())
