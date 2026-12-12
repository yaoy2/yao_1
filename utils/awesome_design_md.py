"""Read-only catalog helpers for the M21 Awesome Design MD page."""

from __future__ import annotations

import os
import re
from functools import lru_cache
from pathlib import Path
from stat import S_ISREG
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[1]
REPOSITORY_ROOT = PROJECT_ROOT / "assets" / "awesome-design-md"
DESIGN_ROOT = REPOSITORY_ROOT / "design-md"
_TOP_LEVEL_METADATA_RE = re.compile(r"^([A-Za-z0-9_-]+):\s*(.*?)\s*$")
_HEADING_RE = re.compile(r"^#{2,3}\s+(.+?)\s*$", re.MULTILINE)


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        return value[1:-1]
    return value


def split_frontmatter(text: str) -> tuple[dict[str, str], str]:
    """Return simple top-level YAML frontmatter and the Markdown body."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, text

    try:
        end = next(index for index, line in enumerate(lines[1:], start=1) if line.strip() == "---")
    except StopIteration:
        return {}, text

    metadata: dict[str, str] = {}
    for line in lines[1:end]:
        match = _TOP_LEVEL_METADATA_RE.match(line)
        if match and not line.startswith((" ", "\t")):
            metadata[match.group(1)] = _unquote(match.group(2))
    body = "\n".join(lines[end + 1 :]).strip()
    return metadata, body


def _display_name(slug: str, metadata: dict[str, str]) -> str:
    name = metadata.get("name", "").strip()
    if name:
        return name.removesuffix("-design-analysis")
    return slug.replace("-", " ").replace("_", " ").title()


@lru_cache(maxsize=128)
def _design_summary(path: Path, modified_ns: int, size: int) -> tuple[str, str]:
    """Only a changed document needs to be read again. Cache immutable fields."""
    metadata, _ = split_frontmatter(path.read_text(encoding="utf-8"))
    return _display_name(path.parent.name, metadata), metadata.get("description", "")


def discover_designs(root: Path = REPOSITORY_ROOT) -> list[dict[str, Any]]:
    """Discover brand folders containing a DESIGN.md without changing the source."""
    design_root = Path(root) / "design-md"
    try:
        with os.scandir(design_root) as entries:
            slugs = sorted((entry.name for entry in entries if entry.is_dir()), key=str.casefold)
    except (FileNotFoundError, NotADirectoryError):
        return []

    records: list[dict[str, Any]] = []
    for slug in slugs:
        folder = design_root / slug
        design_path = folder / "DESIGN.md"
        try:
            version = design_path.stat()
            if not S_ISREG(version.st_mode):
                continue
            title, description = _design_summary(design_path, version.st_mtime_ns, version.st_size)
        except FileNotFoundError:
            continue
        readme_path = folder / "README.md"
        records.append(
            {
                "slug": slug,
                "title": title,
                "description": description,
                "design_path": design_path,
                "readme_path": readme_path if readme_path.is_file() else None,
            }
        )
    return records


def filter_designs(items, query: str) -> dict[str, dict]:
    """Index matching records once for both selectbox labels and selections."""
    terms = query.casefold().split()
    matches = {}
    for item in items:
        if terms:
            text = " ".join((item["slug"], item["title"], item["description"])).casefold()
            if not all(term in text for term in terms):
                continue
        matches[item["slug"]] = item
    return matches


def load_design_document(record: dict[str, Any]) -> tuple[dict[str, str], str]:
    """Load one selected DESIGN.md and return metadata plus Markdown body."""
    path = Path(record["design_path"])
    return split_frontmatter(path.read_text(encoding="utf-8"))


def load_readme(record: dict[str, Any]) -> str:
    """Load the optional source README for one selected design system."""
    path = record.get("readme_path")
    if not path:
        return ""
    return Path(path).read_text(encoding="utf-8").strip()


def heading_names(body: str) -> list[str]:
    """Return the main section names used for a compact page summary."""
    return [match.group(1).strip() for match in _HEADING_RE.finditer(body)]
