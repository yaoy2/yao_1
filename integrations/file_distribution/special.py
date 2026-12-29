"""Local ordered name rules. Personal configuration is never bundled."""

from dataclasses import dataclass
import json
from pathlib import Path, PureWindowsPath
import re
import stat
import unicodedata

from .models import Decision

CONFIG = Path("98_系统/文件分发程序/专项规则.json")
KIND = "专项材料"
PROTECTED = {"98_系统", "员工信息登记表-2026-健康学院", "健康学院6-12月名单.xlsx"}


@dataclass(frozen=True)
class Rule:
    label: str
    target: str
    pattern: re.Pattern
    exclude: re.Pattern | None
    children: tuple["Rule", ...]

    def matches(self, name: str) -> bool:
        return bool(self.pattern.search(name) and not (self.exclude and self.exclude.search(name)))


def _text(row, key):
    value = row.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"“{key}”须为非空文字")
    return value


def _rule(row, parent="") -> Rule:
    if not isinstance(row, dict):
        raise ValueError("每条规则须为对象")
    label = _text(row, "名称")
    if parent:
        if any(c in label for c in "/\\") or "子目录" in row or "目标" in row:
            raise ValueError("子目录仅允许一层名称")
        target = f"{parent}/{label}"
    else:
        target = _text(row, "目标").replace("\\", "/")
    parts = target.split("/")
    if (len(parts) > 3 or parts[0] in PROTECTED or ".." in target
            or any(not p or p.startswith(".") or p.endswith((" ", ".")) or PureWindowsPath(p).is_reserved()
                   or re.search(r'[<>:"|?*\x00-\x1f]', p) for p in parts)):
        raise ValueError("目标含子目录须为根目录内最多三层的安全相对路径")
    children = row.get("子目录", [])
    if not isinstance(children, list):
        raise ValueError("“子目录”须为数组")
    pattern = re.compile(unicodedata.normalize("NFC", _text(row, "匹配")))
    exclude = re.compile(unicodedata.normalize("NFC", _text(row, "排除"))) if "排除" in row else None
    return Rule(label, target, pattern, exclude, tuple(_rule(child, target) for child in children))


def load(root: Path) -> tuple[tuple[Rule, ...], str]:
    from .engine import _normal_path

    try:
        config = _normal_path(root / CONFIG, root=root)
        data = json.loads(config.read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict) or not isinstance(data.get("专项"), list):
            raise ValueError("缺少“专项”数组")
        rules = tuple(_rule(row) for row in data["专项"])
        for rule in rules:
            for branch in (rule, *rule.children):
                _normal_path(root / branch.target, root=root)
        return rules, ""
    except FileNotFoundError:
        reason = "未找到规则文件"
    except (json.JSONDecodeError, UnicodeError):
        reason = "请检查 JSON 格式及 UTF-8 编码"
    except (re.error, OverflowError, RecursionError):
        reason = "正则表达式或嵌套层次无效"
    except OSError:
        reason = "无法读取，请检查权限和同步状态"
    except ValueError as exc:
        reason = str(exc)
    return (), f"专项材料已停用：{CONFIG.as_posix()}，{reason}。"


def match(name: str, rules: tuple[Rule, ...]) -> Decision | None:
    for rule in rules:
        if rule.matches(name):
            branch = next((child for child in rule.children if child.matches(name)), rule)
            return Decision("ready", KIND, relative_dir=branch.target, reason=f"命中专项：{rule.label}")
    return None


def program(path: Path) -> bool:
    return path.suffix.lower() == ".app" or (
        path.name.startswith("文件分发") and path.suffix.lower() in {".bat", ".exe"})


def excluded(path: Path) -> bool:
    name = path.name
    if name in PROTECTED or name.startswith((".", "~$")) or name.lower().endswith(".tmp"):
        return True
    try:
        info = path.lstat()
    except OSError:
        return True
    if (getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_HIDDEN
            or getattr(info, "st_flags", 0) & getattr(stat, "UF_HIDDEN", 0)):
        return True
    if stat.S_ISDIR(info.st_mode):
        return False
    return any((path.parent / (prefix + tail)).exists()
               for prefix in ("~$", ".~") for tail in (name, name[2:]) if tail)
