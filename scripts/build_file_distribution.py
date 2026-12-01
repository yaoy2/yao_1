"""Build a local portable Windows executable; no installation or publication."""

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from integrations.file_distribution.rules import ENTRY_FILENAME, RELEASE_DATE, USER_GUIDE, VERSION
from integrations.file_distribution.dingtalk_dispatch import TARGET_FILE, target_ids


def write_version_file(path: Path) -> None:
    from PyInstaller.utils.win32 import versioninfo

    major, minor, patch = map(int, VERSION.split("."))
    version = (major, minor, patch, 0)
    language, code_page = 0x0804, 1200
    strings = [
        versioninfo.StringStruct("FileDescription", "M20 文件分发"),
        versioninfo.StringStruct("FileVersion", VERSION),
        versioninfo.StringStruct("ProductName", "M20 文件分发"),
        versioninfo.StringStruct("ProductVersion", VERSION),
        versioninfo.StringStruct("OriginalFilename", ENTRY_FILENAME),
    ]
    resource = versioninfo.VSVersionInfo(
        ffi=versioninfo.FixedFileInfo(filevers=version, prodvers=version),
        kids=[
            versioninfo.StringFileInfo([versioninfo.StringTable(f"{language:04x}{code_page:04x}", strings)]),
            versioninfo.VarFileInfo([versioninfo.VarStruct("Translation", [language, code_page])]),
        ],
    )
    path.write_text(str(resource), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=ROOT / "outputs" / "m20-file-distribution")
    parser.add_argument("--ding-target", type=Path, help="本机钉钉数据表链接文本，只打包到个人 EXE")
    args = parser.parse_args()
    if os.name != "nt":
        raise SystemExit("Windows可执行程序必须在Windows上构建。")
    work = ROOT / ".tmp" / "m20-pyinstaller-可删"
    work.mkdir(parents=True, exist_ok=True)
    args.output.mkdir(parents=True, exist_ok=True)
    version_file = work / "windows-version-可删.txt"
    write_version_file(version_file)
    extra_files = []
    if args.ding_target:
        url = args.ding_target.read_text(encoding="utf-8-sig").strip()
        target_ids(url)
        binding = work / TARGET_FILE
        binding.write_text(url, encoding="utf-8")
        extra_files += ["--add-data", str(binding) + os.pathsep + "integrations/file_distribution"]
    subprocess.run([
        sys.executable, "-m", "PyInstaller", "--onefile", "--windowed", "--noupx",
        "--name", Path(ENTRY_FILENAME).stem, "--paths", str(ROOT),
        "--version-file", str(version_file),
        "--distpath", str(args.output), "--workpath", str(work / "work"), "--specpath", str(work),
        "--add-data", str(ROOT / "integrations" / "file_distribution" / "invoice_ocr.ps1") + os.pathsep + "integrations/file_distribution",
        *extra_files,
        str(ROOT / "scripts" / "file_distribution.py"),
    ], cwd=ROOT, check=True)
    executable = args.output / ENTRY_FILENAME
    sources = [*sorted(path for path in (ROOT / "integrations" / "file_distribution").iterdir()
                      if path.suffix in {".py", ".ps1", ".bat"}), ROOT / "scripts" / "file_distribution.py",
               ROOT / "scripts" / "build_file_distribution.py"]
    source_hashes = {str(path.relative_to(ROOT)).replace("\\", "/"): hashlib.sha256(path.read_bytes()).hexdigest() for path in sources}
    manifest = {
        "version": VERSION, "release_date": RELEASE_DATE, "entry": ENTRY_FILENAME,
        "built_at": datetime.now(timezone(timedelta(hours=8))).isoformat(),
        "sha256": hashlib.sha256(executable.read_bytes()).hexdigest(),
        "source_files": source_hashes,
    }
    (args.output / "build-manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (args.output / "使用说明.txt").write_text(f"M20 文件分发 {VERSION} · {RELEASE_DATE}\n\n{USER_GUIDE}", encoding="utf-8")
    # Keep the existing user-facing shortcut on the same implementation.
    legacy_entry = ROOT / "integrations" / "file_distribution" / "legacy_entry.bat"
    (args.output / "文件分发-纪要_考勤_新闻.bat").write_text(
        legacy_entry.read_text(encoding="utf-8").replace("__M20_ENTRY_FILENAME__", ENTRY_FILENAME),
        encoding="utf-8", newline="\r\n",
    )
    print(json.dumps({"executable": str(executable), "bytes": executable.stat().st_size, "sha256": manifest["sha256"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
