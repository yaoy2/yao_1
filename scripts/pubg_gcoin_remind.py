"""M39 G币到期提醒：到期前 3 天和 1 天各发一条钉钉。只读取账本，不修改。

由 macOS 登录任务定时运行。安装方法见 docs/guides/m39_gcoin_reminder.md。
"""

import argparse
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import re
import sys
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from utils import pubg_vault as vault
from utils import pubg_vault_sync as cloud

STAGES = (1, 3)
PAGE = "https://whatsup.streamlit.app/39_pubg_vault"
STATE_PATH = Path.home() / "Library/Application Support/YaoYao/PUBG仓库/提醒记录.json"


def read_webhook(path):
    """从 TrendRadar 配置取钉钉机器人地址。"""
    text = Path(path).read_text(encoding="utf-8")
    block = re.search(r"^( +)dingtalk:[^\n]*\n((?:\1 +[^\n]*\n|\s*\n)+)", text + "\n", re.M)
    value = re.search(r"^\s+webhook_url:\s*[\"']?(https://[^\s\"'#]+)", block.group(2), re.M) if block else None
    if not value:
        raise RuntimeError("配置里没有钉钉机器人地址")
    return value.group(1)


def load_state(path):
    try:
        state = json.loads(Path(path).read_text(encoding="utf-8"))
        return {"sent": dict(state["sent"]), "failures": int(state["failures"])}
    except (OSError, ValueError, KeyError, TypeError):
        return {"sent": {}, "failures": 0}


def save_state(path, state):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def due_reminders(document, moment, sent):
    """返回 [(记录键, G币)]。改过到期时间的会重新提醒。"""
    due = []
    for entry in vault.sorted_gcoins(document, moment)[0]:
        if entry["expires_at"] is None:
            continue
        expires = datetime.strptime(entry["expires_at"], "%Y-%m-%d %H:%M").replace(tzinfo=vault.BEIJING)
        left = expires - moment
        stage = next((days for days in STAGES if timedelta(0) < left <= timedelta(days=days)), None)
        key = f"{entry['id']}|{entry['expires_at']}|{stage}"
        if stage and key not in sent:
            due.append((key, entry))
    return due


def build_message(entries, moment):
    # 标题保留 TrendRadar，沿用机器人现有消息的写法。
    title = f"TrendRadar PUBG｜{sum(entry['amount'] for entry in entries):,} G币快到期"
    lines = [f"### {title}", ""]
    for entry in entries:
        expires = datetime.strptime(entry["expires_at"], "%Y-%m-%d %H:%M")
        prefix = "最早 " if entry["open_ended"] else ""
        note = " ".join(entry["note"].split())
        lines.append(f"- **{entry['amount']:,} G币**　{prefix}{expires:%m月%d日 %H:%M} 到期，"
                     f"{vault.remaining_label(entry, moment)}" + (f"（{note}）" if note else ""))
    lines += ["", f"用掉后到 [PUBG 仓库]({PAGE}) 标记「已用完」，就不再提醒。"]
    return title, "\n".join(lines)


def send_dingtalk(webhook, title, text):
    body = json.dumps({"msgtype": "markdown", "markdown": {"title": title, "text": text}}, ensure_ascii=False)
    request = urllib.request.Request(webhook, data=body.encode("utf-8"),
                                     headers={"Content-Type": "application/json; charset=utf-8"})
    with urllib.request.urlopen(request, timeout=20) as response:
        result = json.loads(response.read().decode("utf-8"))
    if result.get("errcode") != 0:
        raise RuntimeError(f"钉钉没有接收：{result.get('errmsg', '原因不明')}")


def run(load, send, state_path, moment, dry_run=False):
    state = load_state(state_path)
    result = load()
    if not result["ok"] or result["document"] is None:
        state["failures"] += 1
        # 连续两次读不到才提醒一次，避免偶发断网打扰。
        if state["failures"] == 2 and not dry_run:
            send("TrendRadar PUBG｜到期提醒暂时失效",
                 "### TrendRadar PUBG｜到期提醒暂时失效\n\n连续两次没读到 G币记录，恢复前不会有到期提醒。"
                 f"\n\n可先到 [PUBG 仓库]({PAGE}) 查看。")
        if not dry_run:
            save_state(state_path, state)
        return "没读到 G币记录"
    due = due_reminders(result["document"], moment, state["sent"])
    if due:
        title, text = build_message([entry for _key, entry in due], moment)
        if dry_run:
            return text
        send(title, text)
        state["sent"].update({key: moment.isoformat(timespec="seconds") for key, _entry in due})
    if not dry_run:
        state["failures"] = 0
        save_state(state_path, state)
    return f"已提醒 {len(due)} 笔" if due else "没有要提醒的"


def main(argv=None):
    parser = argparse.ArgumentParser(description="M39 G币到期提醒")
    parser.add_argument("--config", required=True, help="TrendRadar 的 config.yaml")
    parser.add_argument("--dry-run", action="store_true", help="只显示内容，不发送也不记录")
    args = parser.parse_args(argv)
    moment = datetime.now(vault.BEIJING)
    try:
        webhook = read_webhook(args.config)
        outcome = run(cloud.load_document, lambda title, text: send_dingtalk(webhook, title, text),
                      STATE_PATH, moment, args.dry_run)
    except (OSError, ValueError, RuntimeError) as error:
        # 不输出异常里的网址，里面可能带机器人密钥。
        print(f"{moment:%Y-%m-%d %H:%M} 失败：{type(error).__name__}", flush=True)
        return 1
    print(f"{moment:%Y-%m-%d %H:%M} {outcome}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
