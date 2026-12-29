"""Resolve root-level Office/WPS owner files without modifying them."""

from pathlib import Path
import stat
import subprocess
import sys
import unicodedata

PREFIXES = ("~$", ".~")


class LockedFile(Exception):
    """A document is in use or its owner could not be distinguished safely."""


def _key(name):
    return unicodedata.normalize("NFC", name).casefold()


def _names(name):
    normalized = unicodedata.normalize("NFC", name)
    return {_key(prefix + tail) for prefix in PREFIXES
            for tail in (name, name[2:], normalized[2:]) if tail}


def marker_index(root):
    return {_key(p.name): p for p in root.iterdir() if p.name.startswith(PREFIXES)}


def markers(path, index=None):
    if index is None:
        index = marker_index(path.parent)
    return tuple(index[key] for key in sorted(_names(path.name)) if key in index)


def _owner(marker, candidates):
    """Only use a unique full filename. A username or shared suffix is insufficient."""
    try:
        with marker.open("rb") as stream:
            raw = stream.read(65536)
    except OSError:
        return None
    texts = [_key(raw.decode(codec, errors="ignore")) for codec in ("utf-8", "utf-16-le", "utf-16-be", "gb18030")]
    hits = [p for p in candidates if any(_key(p.name) in text for text in texts)]
    return hits[0] if len(hits) == 1 else None


def _busy(path):
    """Return True, False, or unknown. Run before acquiring our own read handles."""
    from .engine import _read_locked

    if sys.platform == "darwin":
        try:
            proc = subprocess.run(["/usr/sbin/lsof", "-nP", "-Fp", "--", str(path)],
                                  capture_output=True, timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            return None
        if proc.stdout.startswith(b"p"):
            return True
        if proc.returncode != 1 or proc.stderr.strip():
            return None
    try:
        with _read_locked(path, exclusive=True):
            return False
    except OSError as exc:
        if isinstance(exc, BlockingIOError) or getattr(exc, "winerror", None) in (32, 33):
            return True
        return None


def _regular(path):
    info = path.lstat()
    return stat.S_ISREG(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 0x400


def check(path, *, exclusive=False, index=None):
    """Check one direct source. Never interpret stale owner files inside a package."""
    from .engine import _read_locked

    locks = markers(path, index)
    for marker in locks:
        try:
            if not _regular(marker):
                raise LockedFile(f"锁文件 {marker.name} 不是普通文件，无法确认占用")
            siblings = [p for p in path.parent.iterdir()
                        if not p.name.startswith((".", "~$")) and _key(marker.name) in _names(p.name) and _regular(p)]
            owner = _owner(marker, siblings)
            busy = _busy(path)
            if busy is True:
                raise LockedFile(f"原件正在使用，锁文件 {marker.name}")
            if owner is not None and owner != path and busy is False:
                continue
            held = _busy(marker)
            if busy is False and held is False:
                continue  # neither the source nor the lock is open
            if busy is False and owner is None and any(_busy(p) is True for p in siblings if p != path):
                continue  # a different open document accounts for this shortened lock name
            detail = "锁文件仍在使用" if held and (owner == path or len(siblings) == 1) else "无法确认锁文件归属或占用"
            raise LockedFile(f"{detail}，锁文件 {marker.name}")
        except FileNotFoundError:
            if marker.exists():
                raise LockedFile(f"核对时文件发生变化，锁文件 {marker.name}") from None
        except OSError:
            raise LockedFile(f"无法确认占用，锁文件 {marker.name}") from None
    if exclusive:
        try:
            with _read_locked(path, exclusive=True):
                pass
        except OSError as exc:
            if isinstance(exc, BlockingIOError) or getattr(exc, "winerror", None) in (32, 33):
                raise LockedFile("原件无法独占打开，请关闭文件后重试") from None
            raise
    return locks


def check_new_markers(path, previous):
    for marker in markers(path):
        if marker not in previous:
            raise LockedFile(f"核对后出现新锁文件 {marker.name}，请重新预览")
