"""Bundled community PUBG maps and their source attribution (M26)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import streamlit as st


ASSET_ROOT = Path(__file__).resolve().parents[1] / "assets" / "pubg-secret-maps"
SOURCE_CHECKED_ON = "2026-10-02"


def load_catalog() -> list[dict]:
    """Return a fresh catalog; browsing maps never requires a network request."""
    path = ASSET_ROOT / "catalog.json"
    stat = path.stat()
    return _read_catalog(str(path), stat.st_mtime_ns, stat.st_size)


@st.cache_data(max_entries=2, show_spinner=False)
def _read_catalog(path, modified_ns, size):
    return json.loads(Path(path).read_text(encoding="utf-8"))["maps"]


@st.cache_data(max_entries=8, show_spinner=False)
def _read_verified_image(path, sha256, modified_ns, size):
    data = Path(path).read_bytes()
    if hashlib.sha256(data).hexdigest() != sha256:
        raise ValueError("地图文件校验失败，请重新获取原图")
    return data


def load_map_image(image_id: str) -> bytes:
    """Read only a catalog-listed original and detect damaged bundled assets."""
    for map_info in load_catalog():
        for image in map_info["images"]:
            if image["id"] != image_id:
                continue
            path = (ASSET_ROOT / image["filename"]).resolve()
            if path.parent != ASSET_ROOT.resolve():
                raise ValueError("地图文件路径无效")
            stat = path.stat()
            return _read_verified_image(str(path), image["sha256"], stat.st_mtime_ns, stat.st_size)
    raise ValueError("未找到对应的地图图片")
