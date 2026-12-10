import os
import re
from pathlib import Path

from utils import version


ROOT = Path(__file__).resolve().parents[1]


def test_release_version_and_latest_documentation_agree():
    value = (ROOT / "VERSION").read_text(encoding="utf-8")
    assert re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}\n", value)
    release = value.strip()
    assert version.get_app_version() == version.APP_VERSION == release
    assert version.version_badge_text() == f"v{release} · {version.RELEASE_DATE}"
    for name in ("README.md", "README_EN.md", "README_ZH-CN.md"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert f"**v{release}**" in text and "(docs/guides/versioning.md)" in text
    for name in ("CHANGELOG.md", "CHANGELOG_EN.md", "CHANGELOG_ZH-CN.md"):
        text = (ROOT / name).read_text(encoding="utf-8")
        match = re.search(r"^## (v[^\n]+)", text, re.MULTILINE)
        assert match and match[1] == f"v{release} — {version.RELEASE_DATE}"


def test_version_cache_refreshes_and_degrades_for_missing_or_invalid_file(tmp_path, monkeypatch):
    path = tmp_path / "VERSION"
    monkeypatch.setattr(version, "_VERSION_FILE", path)
    assert version.get_app_version() == "0.0.0+unknown"

    path.write_text("1.2.3\n", encoding="utf-8")
    assert version.get_app_version() == "1.2.3"
    previous = path.stat()
    path.write_text("1.2.4\n", encoding="utf-8")
    os.utime(path, ns=(previous.st_atime_ns, previous.st_mtime_ns + 1_000_000))
    assert version.get_app_version() == "1.2.4"

    path.write_text("2.0.0-beta.1+build\n", encoding="utf-8")
    assert version.get_app_version() == "2.0.0-beta.1+build"
    for invalid in (b"01.2.4\n", b"1.2.4-01\n", b"\xff"):
        path.write_bytes(invalid)
        assert version.get_app_version() == "0.0.0+unknown"
