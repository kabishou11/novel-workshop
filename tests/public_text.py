"""公开文本自查：禁词、本机路径、密钥样式、示例标注、玩具级字数下限的提醒。

`tests/test_public_text.py` 与 `scripts/selftest.py` 共用这一份规则。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Iterator, List, Pattern, Tuple

REPO = Path(__file__).resolve().parents[1]

SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", "build", "dist", ".venv", "venv", ".idea", ".vscode", "node_modules"}
TEXT_SUFFIXES = {".md", ".py", ".toml", ".json", ".txt", ".yml", ".yaml", ".cfg", ".ini"}
TEXT_NAMES = {"LICENSE", "NOTICE", ".gitignore"}


def _joined(*parts: str) -> str:
    """把一个词拆开写，免得这份清单本身命中它要拦的东西。"""
    return "".join(parts)


#: 公开文本里不许出现的工具名与宣传性词汇（含大小写变体）。
FORBIDDEN_TERMS = [
    _joined("A", "I"),
    _joined("Cur", "sor"),
    _joined("Clau", "de"),
    _joined("Cop", "ilot"),
    _joined("L", "LM"),
    _joined("autom", "ation"),
    _joined("zc", "ode"),
]

#: 另一部未发表作品的专属词，以及私有项目的标识。
PRIVATE_TERMS = [
    _joined("明", "日", "无", "神"),
    _joined("super", "aid", "c"),
    _joined("a", "idc"),
]

SECRET_PATTERNS = [
    r"gh[pousr]_[A-Za-z0-9]{20,}",
    r"github_pat_[A-Za-z0-9_]{20,}",
    r"\bsk-[A-Za-z0-9]{20,}",
    r"AKIA[0-9A-Z]{16}",
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    r"Bearer [A-Za-z0-9._-]{24,}",
]

#: 本机绝对路径与本机账号名。命令输出里的路径一律写成占位符。
LOCAL_PATH_PATTERNS = [
    _joined("/", "Users/"),
    _joined("kabishou", "11_mini"),
    _joined("/var/", "folders"),
    _joined("/priv", "ate/", "var"),
]


def _token(term: str) -> Pattern[str]:
    """整词匹配：两侧不能是字母、数字或下划线；汉字相邻也算整词。"""
    return re.compile(r"(?<![0-9A-Za-z_])" + re.escape(term) + r"(?![0-9A-Za-z_])", re.IGNORECASE)


def _private(term: str) -> Pattern[str]:
    return re.compile(re.escape(term), re.IGNORECASE)


def patterns() -> List[Tuple[str, Pattern[str]]]:
    rules = [(f"禁词「{term}」", _token(term)) for term in FORBIDDEN_TERMS]
    rules += [(f"专属或私有标识「{term}」", _private(term)) for term in PRIVATE_TERMS]
    rules += [("疑似密钥", re.compile(pattern)) for pattern in SECRET_PATTERNS]
    rules += [("本机路径或账号", re.compile(re.escape(pattern))) for pattern in LOCAL_PATH_PATTERNS]
    return rules


def iter_text_files(root: Path = REPO) -> Iterator[Path]:
    for path in sorted(root.rglob("*")):
        if any(part in SKIP_DIRS or part.endswith(".egg-info") for part in path.parts):
            continue
        if path.is_file() and (path.suffix in TEXT_SUFFIXES or path.name in TEXT_NAMES):
            yield path


def scan(root: Path = REPO) -> List[str]:
    """返回违规说明；空列表表示干净。"""
    violations: List[str] = []
    rules = patterns()
    for path in iter_text_files(root):
        relative = path.relative_to(root)
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            violations.append(f"{relative}: 不是 UTF-8 文本")
            continue
        for number, line in enumerate(text.split("\n"), start=1):
            for label, pattern in rules:
                if pattern.search(line):
                    violations.append(f"{relative}:{number}: {label}")
    return violations


def example_label_violations(root: Path = REPO) -> List[str]:
    """examples/ 下的每一个文本文件都要标明「示例，非正典」。"""
    violations: List[str] = []
    for path in sorted((root / "examples").rglob("*")):
        if not path.is_file() or path.suffix not in {".md", ".json"}:
            continue
        text = path.read_text(encoding="utf-8")
        if "示例" not in text or "非正典" not in text:
            violations.append(f"{path.relative_to(root)}: 没有标明「示例，非正典」")
    return violations


def toy_limit_violations(root: Path = REPO) -> List[str]:
    """凡是提到示例书 150 字下限的地方，都要同时提醒正式书不要沿用。"""
    violations: List[str] = []
    candidates = [path for path in (root / "examples").rglob("*") if path.is_file() and path.suffix in {".md", ".json"}]
    candidates += list((root / "docs").glob("*.md")) + [root / "README.md"]
    for path in candidates:
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        if re.search(r"min_chars\"\s*:\s*150|150\s*字", text) and "请勿沿用" not in text:
            violations.append(f"{path.relative_to(root)}: 提到 150 字下限，却没有提醒正式书不要沿用")
    return violations
