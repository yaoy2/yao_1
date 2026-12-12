"""Build a local SHA-1 / size rule book from verified 115 cleanup receipts."""
from __future__ import annotations

import argparse
import json
import os
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


FILE_REASONS = {
    "ad_graphic", "ad_link_installer", "game_or_platform_video",
    "confirmed_forum_shortcuts", "confirmed_game_promotion", "confirmed_promotional_document",
}
FOLDER_REASONS = {
    "confirmed_game_pair", "confirmed_promotion_pack", "confirmed_download_links",
    "confirmed_forum_publicity", "confirmed_platform_poster", "confirmed_download_text",
    "confirmed_forum_download_adverts", "confirmed_game_download_links", "confirmed_game_adverts",
    "confirmed_single_file_ad_match", "confirmed_contact_and_6_previews",
    "confirmed_repeated_promo_previews",
}
KNOWN_TYPES = {ext + "文件" for ext in (
    "JPG", "JPEG", "PNG", "GIF", "MP4", "HTML", "HTM", "TXT", "MHT", "MHTML", "URL", "APK", "CHM",
)}


@dataclass(frozen=True)
class Sample:
    batch: int
    download: str
    kind: str
    keys: frozenset[str]
    complete: bool


def _read(path: Path):
    return json.loads(path.read_bytes())


def _valid_id(value) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[1-9][0-9]*", value) is not None


def _time(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("缺少时区")
    return parsed


def _consistent_rows(rows: list, parent: str) -> bool:
    return (
        isinstance(rows, list)
        and all(isinstance(r, list) and len(r) >= 6 and _valid_id(r[0]) and r[1] == parent
                and isinstance(r[2], str) and r[2] for r in rows)
        and len({r[0] for r in rows}) == len(rows)
    )


def _verified(plan: dict, receipt: dict, batch: int) -> bool:
    try:
        parent = plan["id"]
        path = plan["p"]
        selected, kept = plan["ids"], plan["retain"]
        return (
            _valid_id(parent) and receipt["id"] == parent
            and plan["stage"] == receipt["stage"] == f"b{batch}"
            and _time(plan["at"]) <= _time(receipt["checked"])
            and path == receipt["p"] and len(path) >= 3 and path[0][0] == "0"
            and path[1][1] == "云下载" and path[-1][0] is None
            and all(_valid_id(part[0]) for part in path[1:-1])
            and _consistent_rows(plan["before"], parent)
            and isinstance(selected, list) and bool(selected) and isinstance(kept, list)
            and isinstance(receipt["ids"], list) and isinstance(receipt["left"], list)
            and isinstance(plan["reasons"], dict)
            and set(plan["reasons"]) == set(selected)
            and sorted(kept + selected) == sorted(r[0] for r in plan["before"])
            and sorted(selected) == sorted(receipt["ids"]) and sorted(kept) == sorted(receipt["left"])
        )
    except (KeyError, TypeError, ValueError, IndexError, AttributeError):
        return False


def _approved_reason(reason: str, folder: bool) -> bool:
    if not folder:
        return reason in FILE_REASONS
    return reason in FOLDER_REASONS or re.fullmatch(r"template_[0-9]+", reason) is not None


def load_samples(source: Path, through: int | None = None) -> tuple[list[Sample], int]:
    """Use an assignment only when plan, path, selected IDs and post-check agree."""
    plans = {}
    skipped = 0
    for path in sorted(source.glob("checkpoint_b*_*.json")):
        match = re.fullmatch(r"checkpoint_b([1-9][0-9]*)_[0-9]+\.json", path.name)
        if not match or (through is not None and int(match[1]) > through):
            continue
        batch = int(match[1])
        for plan in _read(path):
            parent = plan.get("id")
            if not _valid_id(parent):
                skipped += 1
                continue
            done = source / f"checkpoint_done_{parent}.json"
            receipt = _read(done) if done.is_file() else {}
            if not _verified(plan, receipt, batch):
                skipped += 1
                continue
            if parent in plans:
                raise ValueError("同一父目录存在多份有效计划")
            plans[parent] = (plan, batch, _time(receipt["checked"]))

    snapshots = {}
    for path in source.glob("checkpoint_subs*.json"):
        for fid, snapshot in _read(path).items():
            if fid in snapshots and snapshots[fid] != snapshot:
                raise ValueError("子目录存在冲突快照")
            snapshots[fid] = snapshot

    def collect(row, ancestors, deadline, retained, keys):
        fid, _, name, kind, size, digest = row[:6]
        if kind != "文件夹":
            if not (_valid_id(size) and isinstance(digest, str)
                    and re.fullmatch(r"[A-Fa-f0-9]{40}", digest)):
                return False
            keys.add(digest.upper() + ":" + size)
            return kind in KNOWN_TYPES
        if fid in {a[0] for a in ancestors} or fid not in snapshots:
            return False
        snapshot = snapshots[fid]
        expected = ancestors + [[None, name]]
        rows = snapshot.get("rows")
        if (snapshot.get("id") != fid or snapshot.get("p") != expected
                or _time(snapshot["at"]) > deadline or not rows
                or not _consistent_rows(rows, fid)):
            return False
        # A retained wrapper can have a separate verified cleanup of its contents.
        # Count those decisions there, including all retained files, exactly once.
        if retained and fid in plans:
            child = plans[fid][0]
            if child["p"] == expected and child["before"] == rows:
                return False
        # Visit every child even after one fails, so kept siblings still veto a match.
        next_path = ancestors + [[fid, name]]
        valid = [collect(r, next_path, deadline, retained, keys) for r in rows]
        return all(valid)

    samples = []
    for parent, (plan, batch, deadline) in plans.items():
        path = plan["p"]
        download = path[2][0] or parent
        ancestors = path[:-1] + [[parent, path[-1][1]]]
        for row in plan["before"]:
            folder = row[3] == "文件夹"
            reason = plan["reasons"].get(row[0])
            approved = isinstance(reason, str) and _approved_reason(reason, folder)
            kind = ("folder" if folder else "file") if approved else "retained"
            keys = set()
            complete = collect(row, ancestors, deadline, not approved, keys)
            samples.append(Sample(batch, download, kind, frozenset(keys), complete))
    return samples, skipped


def build_book(samples: list[Sample]) -> dict:
    seen = defaultdict(set)
    protected = set()
    for item in samples:
        if item.kind not in {"file", "folder"} or not item.complete:
            protected.update(item.keys)
        else:
            for fingerprint in item.keys:
                seen[fingerprint].add(item.download)
    keys = sorted(k for k, parents in seen.items() if len(parents) >= 2 and k not in protected)
    return {"version": 1, "keys": keys}


def write_book(output: Path, book: dict, source: Path) -> None:
    dest = output.resolve()
    if dest.suffix.lower() != ".json" or dest.is_relative_to(source.resolve()):
        raise ValueError("须另存到原始回执目录以外的 JSON 文件")
    if not book["keys"]:
        raise ValueError("没有可用的指纹")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("x", encoding="utf-8") as stream:
        json.dump(book, stream, separators=(",", ":"))
        stream.write("\n")


def main() -> int:
    parser = argparse.ArgumentParser(description="从已核验的本机清理记录生成私有指纹库。默认只打印统计。")
    parser.add_argument("--source", type=Path,
                        default=Path(os.getenv("LOCALAPPDATA", ".")) / "Codex/115-cleanup/2026-12-12")
    parser.add_argument("--output", type=Path, help="本机私有 JSON 路径，请勿提交到代码仓库")
    args = parser.parse_args()
    if not args.source.is_dir():
        parser.error("找不到本机回执目录，请指定 --source")
    try:
        samples, skipped = load_samples(args.source)
        book = build_book(samples)
        if args.output:
            write_book(args.output, book, args.source)
    except FileExistsError:
        parser.error("目标已存在，未覆盖")
    except (KeyError, ValueError, TypeError, OSError, IndexError, AttributeError):
        parser.error("回执或输出路径无效，请检查快照、权限和目标位置")
    print(json.dumps({"samples": len(samples), "skipped_plans": skipped, "keys": len(book["keys"])}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
