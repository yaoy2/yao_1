"""Read the release version of the main Streamlit toolbox."""

import re
from functools import lru_cache
from pathlib import Path


RELEASE_DATE = "2026-12-10"
_VERSION_FILE = Path(__file__).resolve().parents[1] / "VERSION"
_UNKNOWN = "0.0.0+unknown"
_NUMBER = r"(?:0|[1-9][0-9]*)"
_PRERELEASE = rf"(?:{_NUMBER}|[0-9]*[A-Za-z-][0-9A-Za-z-]*)"
_SEMVER = re.compile(
    rf"{_NUMBER}\.{_NUMBER}\.{_NUMBER}"
    rf"(?:-{_PRERELEASE}(?:\.{_PRERELEASE})*)?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?"
)


@lru_cache(maxsize=1)
def _read_version(path: Path, modified_ns: int, size: int) -> str:
    try:
        value = path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return _UNKNOWN
    return value if _SEMVER.fullmatch(value) else _UNKNOWN


def get_app_version() -> str:
    try:
        stat = _VERSION_FILE.stat()
    except OSError:
        return _UNKNOWN
    return _read_version(_VERSION_FILE, stat.st_mtime_ns, stat.st_size)


APP_VERSION = get_app_version()


def version_badge_text() -> str:
    return f"v{get_app_version()} · {RELEASE_DATE}"
