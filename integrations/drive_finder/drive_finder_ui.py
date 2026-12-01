"""Windows desktop search for the local Drive index."""

from __future__ import annotations

import ctypes
import argparse
from contextlib import closing
import os
from pathlib import Path
import queue
import sqlite3
import subprocess
import threading
import time
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    __package__ = "integrations.drive_finder"

from .paths import DB

import win32api
import win32clipboard
import win32con as C
import win32gui as gui


READY = C.WM_APP + 10
DOCS = set(".doc .docx .pdf .ppt .pptx .pps .ppsx .xls .xlsx .txt .md .rst .csv .tsv .rtf .odt .ods .odp .epub .mobi .png .jpg .jpeg .bmp .gif .tif .tiff .webp .heic".split())
ARCHIVES = {".zip", ".rar", ".7z", ".gz", ".tgz", ".tar"}
CONTROLS = ("query", "search", "results", "details", "open", "folder", "copy")


def original_path(root, result):
    """Return the on-disk source and a copyable path including archive members."""
    outer, sep, member = result.partition("!/")
    physical = (root / outer).resolve()
    if not physical.is_relative_to(root.resolve()):
        raise ValueError("结果路径超出当前资料目录")
    return physical, str(physical) + (sep + member if sep else "")


def index_root(database):
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as con:
        row = con.execute("SELECT value FROM info WHERE key='root'").fetchone()
    if not row:
        raise ValueError("索引未记录资料目录")
    return Path(row[0])


def composing(hwnd):
    """Let the Chinese input method consume Enter to confirm a candidate."""
    imm = ctypes.windll.imm32
    imm.ImmGetContext.restype = ctypes.c_void_p
    window = ctypes.c_void_p(hwnd)
    handle = ctypes.c_void_p(imm.ImmGetContext(window))
    if not handle:
        return False
    try:
        return imm.ImmGetCompositionStringW(handle, 8, None, 0) > 0
    finally:
        imm.ImmReleaseContext(window, handle)


class Finder:
    def __init__(self, database=DB):
        self.db = database
        self.root = index_root(database)
        self.items = []
        self.generation = 0
        self.requests = queue.Queue()
        self.answers = queue.Queue()
        self.controls = {}
        self.fonts = []
        self.closed = False
        self.instance = win32api.GetModuleHandle(None)
        registration = gui.WNDCLASS()
        registration.hInstance = self.instance
        registration.lpszClassName = f"LocalDriveFinder-{os.getpid()}-{id(self)}"
        registration.lpfnWndProc = self._message
        registration.hCursor = gui.LoadCursor(0, C.IDC_ARROW)
        registration.hbrBackground = C.COLOR_BTNFACE + 1
        registration.hIcon = gui.LoadIcon(0, C.IDI_APPLICATION)
        self.class_name = gui.RegisterClass(registration)
        self.hwnd = gui.CreateWindowEx(C.WS_EX_CONTROLPARENT, self.class_name,
                                       "本地文档查找", C.WS_OVERLAPPEDWINDOW | C.WS_CLIPCHILDREN,
                                       C.CW_USEDEFAULT, C.CW_USEDEFAULT, 960, 650,
                                       0, 0, self.instance, None)
        dpi = ctypes.windll.user32.GetDpiForWindow(self.hwnd) or 96
        self.scale = dpi / 96
        for points, weight in [(10, 400), (11, 400)]:
            font = gui.LOGFONT()
            font.lfFaceName = "Microsoft YaHei UI"
            font.lfHeight = -round(points * dpi / 72)
            font.lfWeight = weight
            self.fonts.append(gui.CreateFontIndirect(font))
        tab, edge = C.WS_TABSTOP, C.WS_EX_CLIENTEDGE
        self._control("query", "EDIT", "", tab | C.ES_AUTOHSCROLL, edge)
        ctypes.windll.user32.SendMessageW(self.controls["query"], 0x1501, 1,
                                          "描述文件的用途、你记得的内容或当时要解决的问题")
        self._control("search", "BUTTON", "查找", tab | C.BS_DEFPUSHBUTTON)
        self._control("status", "STATIC", "输入你记得的内容，按 Enter 查找。")
        self._control("results", "LISTBOX", "", tab | C.LBS_NOTIFY | C.LBS_NOINTEGRALHEIGHT | C.WS_VSCROLL, edge)
        self._control("details", "EDIT", "", tab | C.ES_MULTILINE | C.ES_AUTOVSCROLL |
                      C.ES_READONLY | C.WS_VSCROLL, edge)
        for key, title in [("open", "打开原件"), ("folder", "打开所在目录"), ("copy", "复制完整路径")]:
            self._control(key, "BUTTON", title, tab)
        self._select(-1)
        screen_w, screen_h = win32api.GetSystemMetrics(0), win32api.GetSystemMetrics(1)
        width = min(round(1010 * self.scale), int(screen_w * .95))
        height = min(round(670 * self.scale), int(screen_h * .88))
        gui.MoveWindow(self.hwnd, (screen_w - width) // 2, (screen_h - height) // 2, width, height, True)
        self._layout()
        threading.Thread(target=self._work, daemon=True, name="DriveSearch").start()

    def _control(self, key, kind, title, style=0, ex=0):
        handle = gui.CreateWindowEx(ex, kind, title, style | C.WS_CHILD | C.WS_VISIBLE,
                                    0, 0, 10, 10, self.hwnd, len(self.controls) + 10, self.instance, None)
        self.controls[key] = handle
        gui.SendMessage(handle, C.WM_SETFONT, int(self.fonts[int(key == "query")]), 1)

    def _layout(self):
        if "copy" not in self.controls:
            return
        _, _, w, h = gui.GetClientRect(self.hwnd)
        unit = lambda n: round(n * self.scale)
        m, gap, row = unit(14), unit(7), unit(32)
        space = max(40, w - 2*m)

        def move(key, x, y, width, height):
            gui.MoveWindow(self.controls[key], x, y, max(1, width), max(1, height), True)

        move("query", m, m, space - unit(76) - gap, row)
        move("search", w-m-unit(76), m, unit(76), row)
        move("status", m, m+row+gap, space, unit(21))
        top = m + row + gap + unit(25)
        actions = h - row - m
        body = max(50, actions - top - 2*gap)
        details_h = min(unit(185), max(unit(88), int(body * .34)))
        move("results", m, top, space, body - details_h)
        move("details", m, actions - gap - details_h, space, details_h)
        x = m
        for key, length in [("open", 106), ("folder", 118), ("copy", 120)]:
            move(key, x, actions, unit(length), row)
            x += unit(length) + gap

    def _message(self, hwnd, msg, wparam, lparam):
        if msg == C.WM_SIZE:
            self._layout()
            return 0
        if msg == C.WM_COMMAND:
            code = win32api.HIWORD(wparam)
            if lparam == self.controls.get("results"):
                if code == C.LBN_SELCHANGE:
                    self._select(gui.SendMessage(lparam, C.LB_GETCURSEL))
                elif code == C.LBN_DBLCLK:
                    self._action("open")
            elif code == C.BN_CLICKED:
                for key in ("search", "open", "copy", "folder"):
                    if lparam == self.controls.get(key):
                        self._action(key)
                        break
            return 0
        if msg == READY:
            self._receive()
            return 0
        if msg == C.WM_DESTROY:
            self.closed = True
            self.requests.put(None)
            gui.PostQuitMessage(0)
            return 0
        return gui.DefWindowProc(hwnd, msg, wparam, lparam)

    def _work(self):
        while (item := self.requests.get()) is not None:
            # Coalesce queued keystroke submissions while an earlier search finishes.
            while not self.requests.empty():
                item = self.requests.get()
                if item is None:
                    return
            generation, query = item
            start = time.perf_counter()
            try:
                from .drive_finder_search import search
                result = search(self.db, query, 16)
                error = ""
            except Exception as exc:
                result, error = [], f"{type(exc).__name__} · {exc}"
            self.answers.put((generation, result, error, time.perf_counter() - start))
            if not self.closed and gui.IsWindow(self.hwnd):
                gui.PostMessage(self.hwnd, READY, 0, 0)

    def _receive(self):
        while not self.answers.empty():
            generation, rows, error, elapsed = self.answers.get()
            if generation != self.generation:
                continue
            self.items = rows
            box = self.controls["results"]
            gui.SendMessage(box, C.LB_RESETCONTENT)
            for idx, item in enumerate(rows, 1):
                filename = Path(item["path"].replace("!/", "/")).name
                hint = " ".join(item["snippet"].split())
                label = f"{idx:02d}    {filename}    ·    {item['loc']}    ·    {hint[:100]}"
                gui.SendMessage(box, C.LB_ADDSTRING, 0, label)
            if rows:
                gui.SendMessage(box, C.LB_SETCURSEL, 0)
            self._select(0 if rows else -1)
            if error:
                msg = "查询未完成　" + error
            elif not rows:
                msg = "没有找到匹配材料，试试加入用途、事件或一句内容描述。"
            else:
                msg = f"找到 {len(rows)} 个候选　·　{elapsed:.2f} 秒　·　双击结果打开"
            gui.SetWindowText(self.controls["status"], msg)

    def _select(self, idx):
        item = self.items[idx] if 0 <= idx < len(self.items) else None
        for key in ("open", "folder", "copy"):
            gui.EnableWindow(self.controls[key], bool(item))
        body = ""
        title = "打开原件"
        if item:
            _, full = original_path(self.root, item["path"])
            location = item["loc"]
            if item.get("status") == "partial":
                location += "　·　已索引部分正文"
            lines = [location, item["snippet"], "", full]
            for alias in item.get("same_content_at", item.get("aliases", [])):
                lines.append("同内容位置　" + original_path(self.root, alias)[1])
            for candidate in item.get("related_versions", []):
                lines.append("可能的其他版本　" + original_path(self.root, candidate["path"])[1])
            body = "\n".join(lines).replace("\r\n", "\n").replace("\n", "\r\n")
            if "!/" in item["path"] or Path(item["path"]).suffix.lower() in ARCHIVES:
                title = "打开压缩包"
            elif Path(item["path"]).suffix.lower() not in DOCS:
                title = "定位文件"
        gui.SetWindowText(self.controls["open"], title)
        gui.SetWindowText(self.controls["details"], body)

    def _action(self, key):
        if key == "search":
            query = gui.GetWindowText(self.controls["query"]).strip()
            if not query:
                gui.SetFocus(self.controls["query"])
                return
            self.generation += 1
            self.requests.put((self.generation, query))
            self.items = []
            gui.SendMessage(self.controls["results"], C.LB_RESETCONTENT)
            self._select(-1)
            gui.SetWindowText(self.controls["status"], "正在查找…")
            return
        idx = gui.SendMessage(self.controls["results"], C.LB_GETCURSEL)
        if idx < 0 or idx >= len(self.items):
            return
        try:
            source, full = original_path(self.root, self.items[idx]["path"])
            if key == "copy":
                win32clipboard.OpenClipboard(self.hwnd)
                try:
                    win32clipboard.EmptyClipboard()
                    win32clipboard.SetClipboardText(full, C.CF_UNICODETEXT)
                finally:
                    win32clipboard.CloseClipboard()
                gui.SetWindowText(self.controls["status"], "已复制完整路径")
            elif not source.is_file():
                gui.SetWindowText(self.controls["status"], "原件路径当前不可访问　" + str(source))
            elif key == "open" and source.suffix.lower() in DOCS | ARCHIVES:
                os.startfile(source)
            else:
                subprocess.Popen(["explorer.exe", "/select,", str(source)])
        except (OSError, ValueError, RuntimeError, win32api.error) as exc:
            gui.SetWindowText(self.controls["status"], "操作未完成　" + str(exc))

    def run(self):
        gui.ShowWindow(self.hwnd, C.SW_SHOWNORMAL)
        gui.UpdateWindow(self.hwnd)
        gui.SetFocus(self.controls["query"])
        while True:
            ok, msg = gui.GetMessage(0, 0, 0)
            if not ok:
                break
            hwnd, kind, key = msg[:3]
            if kind == C.WM_KEYDOWN:
                if key == C.VK_RETURN and hwnd in (self.controls["query"], self.controls["results"]):
                    if hwnd != self.controls["query"] or not composing(hwnd):
                        self._action("search" if hwnd == self.controls["query"] else "open")
                        continue
                if key == C.VK_TAB:
                    order = [self.controls[k] for k in CONTROLS if gui.IsWindowEnabled(self.controls[k])]
                    if hwnd in order:
                        step = -1 if win32api.GetKeyState(C.VK_SHIFT) < 0 else 1
                        gui.SetFocus(order[(order.index(hwnd) + step) % len(order)])
                        continue
            gui.TranslateMessage(msg)
            gui.DispatchMessage(msg)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="本地文档查找")
    parser.add_argument("--db", type=Path, default=DB)
    args = parser.parse_args()
    try:
        ctypes.windll.user32.SetProcessDPIAware()
        Finder(args.db.expanduser().resolve()).run()
    except Exception as exc:
        gui.MessageBox(0, str(exc), "本地文档查找", C.MB_ICONERROR)
