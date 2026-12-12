"""Small, file-aware cache for the toolbox's bundled stylesheets."""

from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=8)
def _read_theme_css(file_keys):
    return "\n".join(path.read_text(encoding="utf-8") for path, _, _ in file_keys)


def load_css(*names: str) -> str:
    directory = Path(__file__).parent
    keys = []
    for name in names:
        path = directory / name
        stat = path.stat()
        keys.append((path, stat.st_mtime_ns, stat.st_size))
    return _read_theme_css(tuple(keys))


def load_theme_css(*extra_files: str) -> str:
    return load_css("theme_tokens.css", "ui_theme.css", *extra_files)
