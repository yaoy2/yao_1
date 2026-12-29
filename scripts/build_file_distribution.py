"""Build paired portable Windows and macOS executables; no installation or publication."""

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
import plistlib
import shutil
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from integrations.file_distribution.rules import ENTRY_FILENAME, MAC_FILENAME, RELEASE_DATE, USER_GUIDE, VERSION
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


MODULE = ROOT / "integrations/file_distribution"
LAUNCHER = "文件分发-纪要_考勤_新闻.bat"


def source_info():
    sources = [path for path in MODULE.iterdir() if path.suffix in {".py", ".ps1", ".bat", ".swift"}
               or path.name == "build-requirements.txt"]
    sources += [ROOT / "scripts" / name for name in (
        "file_distribution.py", "build_file_distribution.py", "verify_file_distribution.py")]
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    hashes = {}
    for path in sorted(sources):
        key = path.relative_to(ROOT).as_posix()
        data = path.read_bytes().replace(b"\r\n", b"\n")
        if data != subprocess.check_output(["git", "show", f"{commit}:{key}"], cwd=ROOT).replace(b"\r\n", b"\n"):
            raise ValueError(f"未提交或版本不一致：{key}")
        hashes[key] = hashlib.sha256(data).hexdigest()
    return {"source_commit": commit, "source_files": hashes}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=ROOT / "outputs" / "m20-file-distribution")
    parser.add_argument("--ding-target", type=Path, help="本机钉钉数据表链接文本，只打包到个人程序")
    args = parser.parse_args()
    mac = sys.platform == "darwin"
    if not mac and os.name != "nt":
        raise SystemExit("请在对应的 Mac 或 Windows 上构建。")
    sources = source_info()
    entry = MAC_FILENAME if mac else ENTRY_FILENAME
    work = ROOT / ".tmp" / "m20-pyinstaller"
    work.mkdir(parents=True, exist_ok=True)
    args.output = args.output.resolve()
    args.output.mkdir(parents=True, exist_ok=True)
    if (args.output / entry).exists():
        raise SystemExit("请指定新的输出目录")
    options = []
    if mac:
        options += ["--onedir", "--osx-bundle-identifier", "local.m20.distribution"]
        if shutil.which("swiftc"):
            helper = work / "invoice_ocr"
            subprocess.run(["swiftc", str(MODULE / "invoice_ocr.swift"), "-o", str(helper)], check=True)
            options += ["--add-binary", str(helper) + os.pathsep + "integrations/file_distribution"]
    else:
        version_file = work / "windows-version.txt"
        write_version_file(version_file)
        options += ["--onefile", "--version-file", str(version_file),
                    "--add-data", str(MODULE / "invoice_ocr.ps1") + os.pathsep + "integrations/file_distribution"]
    extra_files = []
    if args.ding_target:
        url = args.ding_target.read_text(encoding="utf-8-sig").strip()
        target_ids(url)
        binding = work / TARGET_FILE
        binding.write_text(url, encoding="utf-8")
        extra_files += ["--add-data", str(binding) + os.pathsep + "integrations/file_distribution"]
    subprocess.run([
        sys.executable, "-m", "PyInstaller", *options, "--windowed", "--noupx",
        "--name", Path(entry).stem, "--paths", str(ROOT),
        "--distpath", str(args.output), "--workpath", str(work / "work"), "--specpath", str(work),
        *extra_files,
        str(ROOT / "scripts" / "file_distribution.py"),
    ], cwd=ROOT, check=True)
    executable = args.output / entry
    if mac:
        plist = executable / "Contents/Info.plist"
        info = plistlib.loads(plist.read_bytes())
        info.update(CFBundleShortVersionString=VERSION, CFBundleVersion=VERSION, NSHighResolutionCapable=True)
        plist.write_bytes(plistlib.dumps(info))
        subprocess.run(["codesign", "--force", "--deep", "--sign", "-", str(executable)], check=True)
        subprocess.run(["codesign", "--verify", "--deep", "--strict", str(executable)], check=True)
        executable = executable / "Contents/MacOS" / info["CFBundleExecutable"]
    manifest = {
        "version": VERSION, "release_date": RELEASE_DATE, "entry": entry, **sources,
        "platform": "Mac" if mac else "Win",
        "binary": executable.relative_to(args.output).as_posix(),
        "built_at": datetime.now(timezone(timedelta(hours=8))).isoformat(),
        "sha256": hashlib.sha256(executable.read_bytes()).hexdigest(),
    }
    (args.output / "build-manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (args.output / "使用说明.txt").write_text(f"M20 文件分发 {VERSION} · {RELEASE_DATE}\n\n{USER_GUIDE}", encoding="utf-8")
    if not mac:
        (args.output / LAUNCHER).write_text(
            (MODULE / "legacy_entry.bat").read_text(encoding="utf-8").replace("__M20_ENTRY_FILENAME__", entry),
            encoding="utf-8", newline="\r\n",
        )
    print(json.dumps({"executable": str(executable), "bytes": executable.stat().st_size, "sha256": manifest["sha256"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
