"""Prepare a user-specific unpacked extension outside Git, without accessing 115."""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
from pathlib import Path

if __package__:
    from .build_cleanup_rules import build_book, load_samples
else:
    from build_cleanup_rules import build_book, load_samples

SRC = Path(__file__).resolve().parents[1] / "extension" / "cleanup"
FILES = (
    "manifest.json", "popup.js", "popup.css", "popup.html", "rules.js", "client.js",
    "controller.js", "scanner.js", "background.js", "icon16.png", "icon32.png",
    "icon48.png", "icon128.png",
)


def package(source: Path, target: Path) -> int:
    source, target = source.resolve(), target.resolve()
    if target.is_relative_to(source) or any((p / ".git").exists() for p in target.parents):
        raise ValueError("含有私人规则，请在回执和 Git 仓库以外选择新目录")
    audit = json.loads((source / "checkpoint_rootaudit.json").read_bytes())
    root_id = audit.get("cid")
    if (not isinstance(root_id, str) or not re.fullmatch(r"[1-9][0-9]{0,22}", root_id)
            or audit.get("rootPath") != [["0", "根目录"], [None, "云下载"]]):
        raise ValueError("云下载根目录无法确认")
    for path in source.glob("checkpoint_b*_*.json"):
        if re.fullmatch(r"checkpoint_b[1-9][0-9]*_[0-9]+\.json", path.name):
            for plan in json.loads(path.read_bytes()):
                if plan["p"][1] != [root_id, "云下载"]:
                    raise ValueError("回执含有其他根目录")
    samples, _ = load_samples(source)
    book = build_book(samples)
    if not book["keys"] or not all((SRC / name).is_file() for name in FILES):
        raise ValueError("缺少指纹或插件文件")
    target.mkdir(parents=True, exist_ok=False)
    for name in FILES:
        shutil.copyfile(SRC / name, target / name)
        if (SRC / name).read_bytes() != (target / name).read_bytes():
            raise OSError("插件文件复制不完整")
    private = {"rootId": root_id, "book": book}
    with (target / "local.json").open("x", encoding="utf-8") as stream:
        json.dump(private, stream, separators=(",", ":"))
    if json.loads((target / "local.json").read_bytes()) != private:
        raise OSError("指纹校验失败")
    return len(book["keys"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="从本机核验过的回执生成 115 浏览器插件，目录必须是新目录")
    parser.add_argument("--source", type=Path,
                        default=Path(os.getenv("LOCALAPPDATA", ".")) / "Codex/115-cleanup/2026-12-12")
    parser.add_argument("--out", type=Path, required=True, help="本地插件目录，不提交到 Git")
    args = parser.parse_args()
    print(f"已校验 {package(args.source, args.out)} 个指纹，插件目录 {args.out.resolve()}")
