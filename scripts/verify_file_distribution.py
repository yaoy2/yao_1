"""Check a packaged M20 against synthetic previews, then gate paired deliveries."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from integrations.file_distribution.rules import ENTRY_FILENAME, MAC_FILENAME, RELEASE_DATE, VERSION
from integrations.file_distribution.special import CONFIG
from scripts.build_file_distribution import source_info


def fixtures(root):
    for folder in ("会议与考勤", "新闻", "项目/甲", "项目/甲/分组", "专项包"):
        (root / folder).mkdir(parents=True, exist_ok=True)
    config = {"专项": [{"名称": "样例", "目标": "项目/甲", "匹配": "专项|Café",
                      "子目录": [{"名称": "分组", "匹配": "Café"}]}]}
    (root / CONFIG).parent.mkdir(parents=True)
    (root / CONFIG).write_text(json.dumps(config), encoding="utf-8")
    for name in ("医学影像系20261101考勤.jpg", "健康体育部第3周会议纪要.doc", "健服系20261004会议纪要.doc",
                 "学院活动新闻稿.doc", "专项包/.~残留", "专项包/附件.txt", "专项锁定.doc", ".~锁定.doc",
                 "专项冲突.txt", "项目/甲/专项冲突.txt", "专项重复.txt", "Cafe\u0301.txt"):
        (root / name).write_bytes(name.encode())
    (root / "项目/甲/已存.txt").write_bytes("专项重复.txt".encode())


EXPECTED = {
    "weekly": {
        "医学影像系20261101考勤.jpg": ["ready", "会议与考勤/2026-2027-1/10月/考勤/医学影像系/考勤表-医学影像系-第7周-20261101.jpg"],
        "健服系20261004会议纪要.doc": ["ready", "会议与考勤/2026-2027-1/10月/系部例会/健康服务与管理系/健康服务与管理系-会议纪要-第3周.doc"],
        "健康体育部第3周会议纪要.doc": ["review", ""],
    },
    "news": {"专项锁定.doc": ["locked", ""],
             "学院活动新闻稿.doc": ["ready", "新闻/2026-2027-1/学院活动新闻稿/学院活动新闻稿.doc"]},
    "special": {
        "专项锁定.doc": ["locked", ""],
        "专项包": ["ready", "项目/甲/专项包"],
        "专项冲突.txt": ["collision", "项目/甲/专项冲突.txt"],
        "专项重复.txt": ["duplicate", "项目/甲/专项重复.txt"],
        "Café.txt": ["ready", "项目/甲/分组/Café.txt"],
    },
}


def check(condition, message):
    if not condition:
        raise ValueError(message)


def snapshot(root):
    return {p.relative_to(root): p.read_bytes() if p.is_file() else None for p in root.rglob("*")}


def run_cases(command, entry, *, apply=False):
    results = {}
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve() / "Ding2026"
        fixtures(root)
        before = snapshot(root)
        for mode in EXPECTED:
            report = root.parent / f"{mode}.json"
            with (root / "专项锁定.doc").open("rb"):
                subprocess.run([*command, "--root", root, "--mode", mode, "--preview-report", report],
                               timeout=90, check=True)
            data = json.loads(report.read_text(encoding="utf-8"))
            check((data["version"], data["release_date"], data["entry"]) == (VERSION, RELEASE_DATE, entry)
                  and Path(data["root"]) == root and not data["warnings"], "程序版本、规则或根目录错误")
            if mode in ("news", "special"):
                check(data["locked_count"] == 1 and any(".~锁定.doc" in row["reason"] for row in data["items"]),
                      "锁文件名称或汇总缺失")
            rows = {}
            for item in data["items"]:
                target = Path(item["destination"]).relative_to(root).as_posix() if item["destination"] else ""
                rows[unicodedata.normalize("NFC", item["name"])] = [item["status"], unicodedata.normalize("NFC", target)]
            check(len(rows) == len(data["items"]) and rows == EXPECTED[mode], f"{mode} 预览不符 {rows}")
            check(snapshot(root) == before, "只读预览改变了样本")
            results[mode] = rows
        if apply:
            with (root / "专项锁定.doc").open("rb"):
                run = subprocess.run([*command, "--root", root, "--mode", "special", "--apply"], timeout=90)
            check(run.returncode == 1, "同名冲突未报告")
            for path, content in before.items():
                if content is None:
                    continue
                dest = root / path
                if path.parts[0] == "专项包" or path.name.startswith("Cafe"):
                    check(not dest.exists(), "专项原件尚未移动")
                    dest = root / "项目/甲" / ("分组" if len(path.parts) == 1 else "") / path
                check(dest.read_bytes() == content, "专项分发结果不符")
            check(len(list((root / "98_系统/文件分发记录").glob("*.jsonl"))) == 1, "缺少分发记录")
    return results


def verify(directory, platform):
    data = json.loads((directory / "build-manifest.json").read_text(encoding="utf-8"))
    entry = MAC_FILENAME if platform == "Mac" else ENTRY_FILENAME
    binary = Path(entry) / "Contents/MacOS" / Path(entry).stem if platform == "Mac" else Path(entry)
    for key, expected in dict(version=VERSION, release_date=RELEASE_DATE, entry=entry, platform=platform,
                              binary=binary.as_posix(), **source_info()).items():
        check(data.get(key) == expected, f"{platform} 的 {key} 不一致，禁止交付")
    check(data["sha256"] == hashlib.sha256((directory / binary).read_bytes()).hexdigest(), "程序哈希不一致")
    return directory / binary, entry


def verify_pair(mac, win):
    for directory, platform in ((mac, "Mac"), (win, "Win")):
        verify(directory, platform)
        result = json.loads((directory / "smoke.json").read_text(encoding="utf-8"))
        check(result == EXPECTED, f"{platform} 冒烟结果不一致，禁止交付")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--smoke", type=Path)
    group.add_argument("--pair", nargs=2, metavar=("MAC", "WIN"), type=Path)
    options = parser.parse_args()
    if options.pair:
        verify_pair(*options.pair)
        print("两平台版本、日期、提交、源文件、二进制及预览结果核对通过")
    else:
        mac = sys.platform == "darwin"
        exe, name = verify(options.smoke, "Mac" if mac else "Win")
        report = run_cases([exe.resolve()], name, apply=mac)
        (options.smoke / "smoke.json").write_text(json.dumps(report, ensure_ascii=False, sort_keys=True), encoding="utf-8")
        print("成品冒烟验证通过")
