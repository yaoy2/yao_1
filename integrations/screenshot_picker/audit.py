"""Independently verify the private screenshot export and its read-only heart snapshot."""

import argparse
import collections
import csv
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import stat
import uuid


def read_lines(path):
    result = {}
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            if line.strip():
                item = json.loads(line)
                result[item["key"]] = item
    return result


def check_sha(path, size, sha):
    metadata = path.lstat()
    if not stat.S_ISREG(metadata.st_mode) or metadata.st_size != size:
        raise ValueError("副本类型或大小不符")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for part in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(part)
    if digest.hexdigest() != sha:
        raise ValueError("副本哈希校验未通过")


def verify(store, folder, *, require_hints=False):
    meta = json.loads((store / "screens.json").read_text(encoding="utf-8"))
    records = read_lines(store / "records.jsonl")
    hints = read_lines(store / "hints.jsonl") if (store / "hints.jsonl").exists() else {}
    bars = json.loads((store / "toolbar.json").read_text(encoding="utf-8")) if (store / "toolbar.json").exists() else {}
    status = json.loads((store / "status.json").read_text(encoding="utf-8"))
    if status.get("phase") != "complete" or not status.get("fullAccess") or status.get("failed"):
        raise ValueError("归集尚未完整结束")
    if len(meta) != status["total"] or len(meta) != status["copied"] or len({a["id"] for a in meta}) != len(meta):
        raise ValueError("图库清单与归集数量不一致")
    initial = set(json.loads((store / "initial-hearts.json").read_text(encoding="utf-8")))
    before = set(json.loads((store / "before-hearts.json").read_text(encoding="utf-8")))
    after = set(json.loads((store / "after-hearts.json").read_text(encoding="utf-8")))
    photos = folder / "全部截图"
    names, rows, hashes = set(), [], set()
    for shot in meta:
        key = shot["id"] + "-" + shot["version"]
        r = records[key]
        file = r["file"]
        if file in names or Path(file).name != file or not file[0].isdecimal():
            raise ValueError("副本重名或文件名异常")
        if shot["favorite"] != (shot["id"] in before):
            raise ValueError("截图红心记录和导出前清单不符")
        if shot["expected"] and shot["expected"] != r["bytes"]:
            raise ValueError("源文件大小与副本不符")
        if (shot["width"], shot["height"]) != (r["width"], r["height"]):
            raise ValueError("当前版本与副本像素尺寸不符")
        check_sha(photos / file, r["bytes"], r["sha"])
        hint = hints.get(key, {})
        if hint.get("sha") != r["sha"]:
            hint = {}
        if require_hints and hint.get("kind") not in ("text", "mixed", "image"):
            raise ValueError("有截图尚未完成内容初筛")
        names.add(file)
        hashes.add(r["sha"])
        rows.append(dict(date=shot["date"], file=file, favorite=shot["favorite"], edited=shot["edited"],
                         source=shot["source"], width=r["width"], height=r["height"],
                         size=r["bytes"], sha=r["sha"], kind=hint.get("kind", "unknown"),
                         douyin=hint.get("douyin", False) or bars.get(key) == r["sha"]))
    if sum(row["size"] for row in rows) != status["bytes"]:
        raise ValueError("汇总字节数不符")
    extras = [p for p in photos.iterdir() if not p.name.startswith(".") and p.name not in names]
    summary = dict(items=len(rows), bytes=status["bytes"], unique_content=len(hashes), other_files=len(extras),
                   detected=status["system"], name_only=len(rows)-status["system"],
                   edits=sum(r["edited"] for r in rows), hearts=len(initial), final_hearts=len(after),
                   missing_hearts=len(initial-after), added_hearts=len(after-initial),
                   shot_hearts=sum(r["favorite"] for r in rows),
                   kinds=dict(collections.Counter(r["kind"] for r in rows)),
                   douyin=sum(r["douyin"] for r in rows))
    return rows, summary


def write_index(rows, folder, day):
    path = folder / ("截图索引-" + day + ".csv")
    if path.exists():
        path = path.with_name(f"{path.stem}-{uuid.uuid4().hex[:6]}.csv")
    with path.open("x", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["图库时间（北京时间）", "全部截图内文件名", "红心收藏（归集时）", "内容提示",
                         "抖音线索", "归集依据", "版本", "宽度", "高度", "字节数", "副本 SHA-256"])
        for r in rows:
            kind = {"text": "文字较多", "mixed": "图文混合", "image": "图片为主"}[r["kind"]]
            writer.writerow([r["date"], r["file"], "是" if r["favorite"] else "否", kind,
                             "疑似抖音" if r["douyin"] else "",
                             "系统截屏" if r["source"] == "system" else "截屏文件名",
                             "编辑后可见版" if r["edited"] else "原始截图",
                             r["width"], r["height"], r["size"], r["sha"]])
    return path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", action="store_true", help="完成全部内容提示后生成一份只读快照 CSV")
    args = parser.parse_args()
    os.umask(0o077)
    store = Path.home() / "Library/Application Support/YaoScreens"
    folder = Path.home() / "Pictures/截图整理"
    rows, summary = verify(store, folder, require_hints=args.index)
    print(json.dumps(summary, ensure_ascii=False))
    if args.index:
        day = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime("%Y%m%d")
        print(write_index(rows, folder, day))
