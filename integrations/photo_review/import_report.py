"""Pair a local read-only Photos report with its original PhotoKit inventory."""

import argparse
import datetime
import json
import os
from pathlib import Path

STORE = Path.home() / "Library" / "Application Support" / "YaoPhotoDesk"
GROUPS = {"视频待核": "video", "确证": "exact", "待核": "possible", "相似": "similar"}


def build_index(report, inventory):
    """Report numbers are for display only. Resolve all references to PhotoKit IDs."""
    with inventory.open(encoding="utf-8") as source:
        assets = [a for a in map(json.loads, source) if "i" in a]
    html = report.read_text(encoding="utf-8")
    start = '<script type="application/json" id="data">'
    if html.count(start) != 1:
        raise ValueError("没有找到唯一的照片报告数据块")
    data = json.loads(html.split(start, 1)[1].split("</script>", 1)[0])
    if not assets or len(assets) != len(data["a"]):
        raise ValueError("盘点记录与报告条数不一致")
    ids = [a["id"] for a in assets]
    if len(ids) != len(set(ids)) or not all(isinstance(v, str) and v for v in ids):
        raise ValueError("图库标识缺失或重复")

    def resolve(i):
        if type(i) is not int or not 0 <= i < len(ids):
            raise ValueError("无效的报告序号")
        return ids[i]

    items = []
    tz = datetime.timezone(datetime.timedelta(hours=8))
    for i, (a, row) in enumerate(zip(assets, data["a"])):
        name = next(r["name"] for r in a["resources"] if r["type"] in (1, 2))
        size = sum(r["size"] for r in a["resources"] if r["type"] in (1, 2, 3, 4, 9))
        date = (datetime.datetime.fromtimestamp(a["ts"], tz).strftime("%Y-%m-%d %H:%M:%S")
                if "ts" in a else "无日期")
        if (a["i"] != i or [name, date, size] != row[:3] or [a["w"], a["h"]] != row[4:6]
                or (a["type"] == 2) != ("V" in row[6]) or round(a["dur"]) != row[8]
                or a["albums"] != row[7]):
            raise ValueError(f"第 {i + 1} 项不匹配，请使用同一轮盘点的原始文件")
        items.append(dict(id=resolve(i), number=i + 1, name=name, bytes=size, category=row[3]))

    groups, seen = [], set()
    for numbers, kind, _score in data["g"]:
        members = [resolve(i) for i in numbers]
        if len(members) < 2 or len(set(members)) != len(members) or seen.intersection(members):
            raise ValueError("查重分组重复或不完整")
        if any((assets[i]["type"] == 2) != (kind == "视频待核") for i in numbers):
            raise ValueError("媒体类型不匹配")
        seen.update(members)
        groups.append(dict(kind=GROUPS[kind], members=members))
    return dict(items=items, groups=groups, picks=[resolve(i) for i in data["p"]])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("inventory", type=Path)
    args = parser.parse_args()
    catalog = build_index(args.report, args.inventory)
    os.umask(0o077)
    STORE.mkdir(mode=0o700, exist_ok=True)
    with (STORE / "Catalog.json").open("x", encoding="utf-8") as output:
        json.dump(catalog, output, ensure_ascii=False, separators=(",", ":"))
    print(f"已关联 {len(catalog['items'])} 项，{len(catalog['groups'])} 个比对组")
