"""Verify or download the two pinned public models used by Drive Finder."""
import argparse
from dataclasses import dataclass
import hashlib
from http.client import HTTPException
from importlib import metadata
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
from urllib.request import Request, urlopen


HERE = Path(__file__).resolve().parent
DATA = Path(os.environ.get("DRIVE_FINDER_DATA_DIR") or HERE.parents[1] / "outputs/drive-finder").expanduser()


@dataclass(frozen=True)
class Artifact:
    repo: str
    revision: str
    source: str
    destination: str
    size: int
    sha256: str

    @property
    def url(self):
        return f"https://huggingface.co/{self.repo}/resolve/{self.revision}/{self.source}?download=true"


BGE = "Xenova/bge-small-zh-v1.5", "75c43b069aac4d136ba6bc1122f995fedcfd2781"
MMARCO = "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1", "1427fd652930e4ba29e8149678df786c240d8825"
FILES = (
    Artifact(*BGE, "onnx/model_quantized.onnx", "bge-small-zh-v1.5/model_quantized.onnx",
             24010842, "15b717c382bcb518ba457b93ea6850ede7f4f1cd8937454aa06972366cd19bcc"),
    Artifact(*BGE, "tokenizer.json", "bge-small-zh-v1.5/tokenizer.json",
             439125, "48cea5d44424912a6fd1ea647bf4fe50b55ab8b1e5879c3275f80e339e8fae26"),
    Artifact(*MMARCO, "onnx/model_quint8_avx2.onnx", "mmarco-mMiniLMv2/model_quint8_avx2.onnx",
             118620016, "6c2513767fb63d008a4377bef7a7a3555433d9436342bb53e35a3a72ffc52d4b"),
    Artifact(*MMARCO, "tokenizer.json", "mmarco-mMiniLMv2/tokenizer.json",
             17082660, "62c24cdc13d4c9952d63718d6c9fa4c287974249e16b7ade6d5a85e7bbb75626"),
)


def verify(path, artifact):
    if path.stat().st_size == artifact.size:
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() == artifact.sha256:
                return
    raise ValueError(f"{path} 的大小或 SHA-256 与固定版本不符")


def prepare_model(runtime, artifact, check_only):
    path = runtime / artifact.destination
    if path.is_file() or check_only:
        verify(path, artifact)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    # Each download gets its own sibling, including when two terminals start together.
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, suffix=".part") as tmp:
        staged = Path(tmp.name)
    try:
        print(f"下载 {artifact.destination}", flush=True)
        request = Request(artifact.url, headers={"User-Agent": "local-drive-finder/model-preparation"})
        with urlopen(request, timeout=90) as response, staged.open("wb") as output:
            shutil.copyfileobj(response, output, length=1024 * 1024)
        verify(staged, artifact)
        staged.replace(path)
    finally:
        staged.unlink(missing_ok=True)


def check_dependencies(runtime):
    # Older local setups can keep inference wheels in this directory.
    sys.path.insert(0, str(runtime / "packages"))
    problems = []
    for row in (HERE / "requirements.txt").read_text(encoding="utf-8").splitlines():
        if not row.strip() or row.startswith(("#", "-c ")):
            continue
        name, expected = row.strip().split("==")
        try:
            actual = metadata.version(name)
        except metadata.PackageNotFoundError:
            actual = "未安装"
        if actual != expected:
            problems.append(f"{name} 需要 {expected}，当前 {actual}")
    # Check the SQLite build feature required by the real search index.
    with sqlite3.connect(":memory:") as db:
        try:
            db.execute("create virtual table check_search using fts5(body)")
        except sqlite3.Error as exc:
            problems.append(f"SQLite FTS5 不可用（{exc}）")
    return problems


def main():
    parser = argparse.ArgumentParser(description="准备和校验本机 Drive Finder 的运行环境")
    parser.add_argument("--check", action="store_true", help="仅校验已有文件与 Python 依赖")
    parser.add_argument("--runtime", type=Path, default=DATA / "runtime", help="指定模型目录")
    args = parser.parse_args()
    issues = check_dependencies(args.runtime)
    for artifact in FILES:
        try:
            prepare_model(args.runtime, artifact, args.check)
            print(f"已校验 {artifact.destination}", flush=True)
        except (OSError, ValueError, HTTPException) as exc:
            issues.append(f"{artifact.destination} · {exc}")
    if issues:
        print("\n".join(issues), file=sys.stderr)
        return 1
    print(f"模型与 Python 依赖已就绪　{args.runtime.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
