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

from utils import github_backup_sync
from utils.m14_caldav import CalDAVCollection
from utils.m14_calendar_sync import sync_once
from utils.m14_events import EventLedger
from utils.todo_chat import local_service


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
    fields = ("M14_CALDAV_URL", "M14_CALDAV_USERNAME", "M14_CALDAV_PASSWORD")
    missing = [field for field in fields if not environ.get(field)]
    if missing:
        raise ValueError("缺少同步配置：" + ", ".join(missing))
    url, username, password = (environ[field] for field in fields)
    if ":" in username or not username.strip():
        raise ValueError("M14_CALDAV_USERNAME 无效。")
    return principal_url(url), username, password


def main(argv=None):
    parser = argparse.ArgumentParser(description="在 M14 和 iPhone 的专用 CalDAV 列表间同步")
    parser.add_argument("--env-file", type=Path, help="读取该配置文件，沿用进程已有的环境变量")
    parser.add_argument("--state", type=Path, help="本机持久同步状态文件")
    parser.add_argument("--once", action="store_true", help="同步一次并返回结果")
    parser.add_argument("--interval", type=int, default=60, help="每轮间隔秒数，最低 20，默认 60")
    args = parser.parse_args(argv)
    if args.interval < 20:
        parser.error("--interval 不能小于 20 秒。")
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
        with requests.Session() as session:
            if url.startswith("http://"):
                session.trust_env = False
            tasks_dav = CalDAVCollection(url + "m14-tasks/", username, password, "VTODO", session=session)
            events_dav = CalDAVCollection(url + "m14-events/", username, password, "VEVENT", session=session)
            while True:
                try:
                    tasks_dav.ensure("M14 待办")
                    events_dav.ensure("M14 日程")
                    counts = sync_once(todos, events, tasks_dav, events_dav, state_path, scope=scope)
                except (OSError, ValueError, RuntimeError, sqlite3.Error) as exc:
                    print(f"M14 日历同步未确认完成（{type(exc).__name__}）。", file=sys.stderr, flush=True)
                    if args.once:
                        return 1
                else:
                    if args.once or any(counts.values()):
                        print(json.dumps(counts, sort_keys=True), flush=True)
                    if args.once:
                        return 0
                time.sleep(args.interval)
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
