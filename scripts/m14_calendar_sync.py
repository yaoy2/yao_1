"""Run the private M14 and CalDAV synchronization worker."""

import argparse
import ipaddress
import json
import os
import sqlite3
import sys
import time
from hashlib import sha256
from pathlib import Path
from urllib.parse import unquote, urlsplit, urlunsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import requests
from dotenv import load_dotenv
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from utils import github_backup_sync
from utils.m14_caldav import CalDAVCollection, CalDAVError, discover_calendar_home, resolve_collection
from utils.m14_calendar_sync import exclusive_sync, save_state, sync_once
from utils.m14_events import EventLedger
from utils.todo_chat import local_service


DEFAULT_ACCOUNT_URL = "https://caldav.icloud.com/"
RETRY_AFTER_FAILURE = 120
COLLECTIONS = {"tasks": ("M14 待办", "VTODO"), "events": ("M14 日程", "VEVENT")}


def principal_url(value):
    if any(ch.isspace() or ord(ch) < 32 or ch in "\\?#" for ch in value):
        raise ValueError("M14_CALDAV_URL 必须是没有参数的 CalDAV 账户地址。")
    try:
        parsed = urlsplit(value)
        host = parsed.hostname
    except ValueError:
        raise ValueError("M14_CALDAV_URL 的账户地址无效。") from None
    if (not host or "%" in host or parsed.username is not None or parsed.password is not None
            or parsed.scheme not in {"http", "https"}):
        raise ValueError("M14_CALDAV_URL 必须是没有内嵌凭据的 CalDAV 账户地址。")
    try:
        if parsed.port == 0:
            raise ValueError()
    except ValueError:
        raise ValueError("M14_CALDAV_URL 的端口无效。") from None
    if parsed.scheme == "http":
        try:
            loopback = ipaddress.ip_address(host).is_loopback
        except ValueError:
            loopback = host == "localhost"
        if not loopback:
            raise ValueError("CalDAV 仅允许 HTTPS，本机回环测试可使用 HTTP。")
    if "//" in parsed.path:
        raise ValueError("M14_CALDAV_URL 的账户路径无效。")
    for part in parsed.path.split("/"):
        decoded = unquote(part)
        if decoded in {".", ".."} or any(ch in "/\\%" or ord(ch) < 33 or ord(ch) == 127 for ch in decoded):
            raise ValueError("M14_CALDAV_URL 的账户路径无效。")
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path.rstrip("/") + "/", "", ""))


def caldav_settings(environ):
    fields = ("M14_CALDAV_USERNAME", "M14_CALDAV_PASSWORD")
    missing = [field for field in fields if not environ.get(field)]
    if missing:
        raise ValueError("缺少同步配置：" + ", ".join(missing))
    username, password = (environ[field] for field in fields)
    if ":" in username or not username.strip():
        raise ValueError("M14_CALDAV_USERNAME 无效。")
    return principal_url(environ.get("M14_CALDAV_URL") or DEFAULT_ACCOUNT_URL), username, password


def caldav_session(url):
    """Retry read-only requests on dropped connections; writes stay single-shot and conditional."""
    session = requests.Session()
    if url.startswith("http://"):
        session.trust_env = False
    retry = Retry(total=2, connect=2, read=2, status=0, other=0, backoff_factor=1, raise_on_status=False,
                  allowed_methods=frozenset({"GET", "HEAD", "OPTIONS", "PROPFIND", "REPORT"}))
    session.mount("https://", HTTPAdapter(max_retries=retry))
    session.mount("http://", HTTPAdapter(max_retries=retry))
    return session


def collections_path(state_path):
    return state_path.with_name(state_path.stem + ".collections.json")


def resolve_collections(session, url, username, password, state_path, scope):
    """Find or create the two dedicated lists once, then reuse the remembered addresses."""
    path = collections_path(state_path)
    with exclusive_sync(state_path):
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            saved = None
        if saved is None:
            home = discover_calendar_home(session, url, username, password)
            saved = {"version": 1, "scope": scope}
            for key, (name, component) in COLLECTIONS.items():
                saved[key] = resolve_collection(session, home, username, password, name, component)
            save_state(path, saved)
        elif (not isinstance(saved, dict) or saved.get("version") != 1 or saved.get("scope") != scope
              or not all(isinstance(saved.get(key), str) and saved[key] for key in COLLECTIONS)):
            raise ValueError("列表记录属于其他账户或格式未知，已停止同步。")
    return tuple(CalDAVCollection(saved[key], username, password, component, session=session)
                 for key, (_, component) in COLLECTIONS.items())


def main(argv=None):
    parser = argparse.ArgumentParser(description="在 M14 和 iPhone 的专用 CalDAV 列表间同步")
    parser.add_argument("--env-file", type=Path, help="读取该配置文件，沿用进程已有的环境变量")
    parser.add_argument("--state", type=Path, help="本机持久同步状态文件")
    parser.add_argument("--once", action="store_true", help="同步一次并返回结果")
    parser.add_argument("--interval", type=int, default=1800, help="每轮间隔秒数，最低 20，默认 1800（30 分钟）")
    parser.add_argument("--log-file", type=Path, help="把结果和错误追加到该文件（后台无窗口运行时使用）")
    args = parser.parse_args(argv)
    if args.interval < 20:
        parser.error("--interval 不能小于 20 秒。")
    if args.log_file is not None:
        log_file = args.log_file.expanduser()
        log_file.parent.mkdir(parents=True, exist_ok=True)
        if log_file.is_file() and log_file.stat().st_size > 1_000_000:
            os.replace(log_file, log_file.with_name(log_file.name + ".1"))
        sys.stdout = sys.stderr = open(log_file, "a", encoding="utf-8", buffering=1)
    if args.env_file is not None:
        env_file = args.env_file.expanduser()
        if not env_file.is_file():
            parser.error("--env-file 指定的配置文件不存在。")
        try:
            load_dotenv(env_file, override=False)
        except (OSError, UnicodeError):
            parser.error("无法读取 --env-file 指定的配置文件。")
    try:
        url, username, password = caldav_settings(os.environ)
    except ValueError as exc:
        parser.error(str(exc))
    try:
        todos = local_service()
        backup = github_backup_sync.get_backup_sync_config(todos.secrets, todos.environ)
    except (OSError, ValueError, RuntimeError):
        parser.error("无法读取 M14 私有数据仓库配置，请检查本机 M14 设置和 GitHub 登录。")
    if not backup["enabled"] or backup["repo"].casefold() != "yaoy2/yao_1-data":
        parser.error("同步需要已配置访问权限的私有数据仓库 yaoy2/yao_1-data。")

    configured_state = os.environ.get("M14_CALDAV_STATE_FILE")
    state_path = args.state or (Path(configured_state) if configured_state else
                                Path.home() / ".m14-calendar" / "state.json")
    state_path = state_path.expanduser()
    scope = sha256(json.dumps((url, username, backup["repo"].casefold(), backup["branch"]))
                   .encode("utf-8")).hexdigest()
    events = EventLedger(secrets=todos.secrets, environ=todos.environ, session=todos.session)
    try:
        with caldav_session(url) as session:
            tasks_dav = events_dav = None
            while True:
                delay = args.interval
                try:
                    if tasks_dav is None:
                        tasks_dav, events_dav = resolve_collections(
                            session, url, username, password, state_path, scope)
                    tasks_dav.verify()
                    events_dav.verify()
                    counts = sync_once(todos, events, tasks_dav, events_dav, state_path, scope=scope)
                except (OSError, ValueError, RuntimeError, sqlite3.Error) as exc:
                    # CalDAV messages are fixed texts without item content; other errors only show their type.
                    detail = f"：{exc}" if isinstance(exc, CalDAVError) else ""
                    if exc.__cause__ is not None:
                        detail += f"（底层：{type(exc.__cause__).__name__}）"
                    print(f"{time.strftime('%Y-%m-%d %H:%M:%S')} M14 日历同步未确认完成"
                          f"（{type(exc).__name__}）{detail}", file=sys.stderr, flush=True)
                    if args.once:
                        return 1
                    # A dropped round should not wait a full long interval before the next attempt.
                    delay = min(args.interval, RETRY_AFTER_FAILURE)
                else:
                    if args.once or any(counts.values()):
                        print(time.strftime("%Y-%m-%d %H:%M:%S"), json.dumps(counts, sort_keys=True), flush=True)
                    if args.once:
                        return 0
                # Do not reuse pooled connections across long idle gaps; start each round fresh.
                session.close()
                time.sleep(delay)
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
