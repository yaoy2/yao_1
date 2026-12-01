"""Code and private runtime locations for the local index."""

from contextlib import contextmanager
import os
from pathlib import Path
import site
import sys


CODE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("DRIVE_FINDER_DATA_DIR") or
                CODE_DIR.parents[1] / "outputs" / "drive-finder").expanduser().resolve()
DB = DATA_DIR / "index.db"
RUNTIME = DATA_DIR / "runtime"

# A local install can keep packages next to the model files. A normal virtual
# environment needs no extra search path.
packages = str(RUNTIME / "packages")
if os.path.isdir(packages):
    site.addsitedir(packages)
    if packages in sys.path:
        sys.path.remove(packages)
    sys.path.insert(0, packages)


@contextmanager
def file_lock(path):
    """Take the cross-process lock used by existing local indexes."""
    with path.open("a+b") as handle:
        if not path.stat().st_size:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError(f"无法取得索引写锁，请检查是否有另一项更新正在运行。锁文件为 {path}") from exc
        yield
