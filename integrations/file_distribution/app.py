"""Portable M20 entry: its containing folder is the default source folder."""

import argparse
import json
from pathlib import Path
import sys

from .engine import execute, scan
from .gui import run_gui
from .models import MODE_RULES
from .rules import ENTRY_FILENAME, MAC_FILENAME, RELEASE_DATE, VERSION
from .school_calendar import CALENDAR_PERIOD


def default_root() -> Path:
    if getattr(sys, "frozen", False):
        folder = Path(sys.executable).resolve().parent
        if sys.platform == "darwin" and folder.parts[-2:] == ("Contents", "MacOS"):
            return folder.parents[2]
        return folder
    return Path.cwd()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="M20 文件分发", allow_abbrev=False)
    parser.add_argument("--apply", action="store_true", help="仅专项材料可无界面执行")
    parser.add_argument("--check-window", type=Path, help="回读窗口控件至新报告并关闭，不执行分发")
    parser.add_argument("--root", type=Path, help="源文件夹；打包程序默认使用自身所在目录")
    parser.add_argument("--mode", choices=MODE_RULES, default="weekly")
    parser.add_argument("--preview-report", type=Path, help="仅预览并写入一个新的JSON报告；绝不分发")
    parser.add_argument("--no-calendar-context", action="store_true", help="缺少年份的月日或周次不套用本批校历")
    parser.add_argument("--start-date", default="", help="按本机创建日期，从 YYYY-MM-DD（含）检索至本次预览时刻；不填则不限日期")
    args = parser.parse_args(argv)
    if args.check_window and (args.apply or args.preview_report):
        parser.error("窗口检查不可与执行或报告预览同时使用")
    if args.apply and (args.mode != "special" or args.preview_report):
        parser.error("--apply 仅限 --mode special，不能与只读预览同时使用")
    root = args.root or default_root()
    if (args.root is None and sys.platform == "darwin" and getattr(sys, "frozen", False)
            and "AppTranslocation" in Path(sys.executable).resolve().parts):
        message = "系统已转移程序运行位置，请选择实际的 Ding2026 材料目录"
        if args.apply or args.preview_report:
            parser.error(message + "（--root）")
        from tkinter import filedialog, messagebox
        messagebox.showwarning("文件分发", message)
        selected = filedialog.askdirectory(title=message, mustexist=True)
        if not selected:
            return 1
        root = Path(selected)
    calendar_period = "" if args.no_calendar_context else CALENDAR_PERIOD
    try:
        if args.apply:
            plan = scan(root, "special", calendar_period=calendar_period, start_date=args.start_date)
            if plan.warnings:
                print(*plan.warnings, file=sys.stderr)
                return 1
            names = [item.name for item in plan.items if item.status == "ready" and item.rule == "special"]
            result = execute(plan, names) if names else None
            rows = result.items if result else plan.items
            moved = result.moved if result else 0
            duplicates = sum(item.status == "duplicate" for item in rows)
            locked = [item for item in rows if item.status == "locked"]
            problems = len(rows) - moved - duplicates - len(locked)
            print(f"专项材料共 {len(rows)} 项，已分发 {moved}，重复保留 {duplicates}，"
                  f"可能正开着，已跳过 {len(locked)}，待核对或失败 {problems}。")
            for item in locked:
                print(f"{item.name}：{item.reason}")
            if result:
                print(f"分发记录：{result.log_path}")
            return int(bool(problems))
        if args.preview_report:
            plan = scan(root, args.mode, calendar_period=calendar_period, start_date=args.start_date)
            if sys.stderr:
                for warning in plan.warnings:
                    print(warning, file=sys.stderr)
            with args.preview_report.open("x", encoding="utf-8") as output:
                json.dump({"version": VERSION, "release_date": RELEASE_DATE, "entry": MAC_FILENAME if sys.platform == "darwin" else ENTRY_FILENAME,
                           **plan.to_dict()}, output, ensure_ascii=False, indent=2)
            return 0
        options = {"check_window": args.check_window} if args.check_window else {}
        run_gui(str(root), args.mode, calendar_period=calendar_period, start_date=args.start_date, **options)
        return 0
    except Exception as exc:
        if args.preview_report or args.apply or args.check_window:
            if sys.stderr:
                print(str(exc), file=sys.stderr)
        else:
            from tkinter import messagebox
            messagebox.showerror("文件分发", f"无法打开文件分发：\n{exc}")
        return 1
