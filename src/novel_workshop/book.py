"""书目录：配置、路径约定、章文件读写。

一个书目录长这样::

    book.json          配置（书名、主角、字数下限、禁忌词、轮次上限……）
    state.json         章节状态（工具维护，不要手改）
    outline/           全书总纲与逐章大纲（chapters/001.md ……）
    ledger/            账本，十一本 Markdown
    chapters/          章文件（001.md ……），首行「第N章 标题」
    drafts/            攻防过程留痕（每章、每次、每轮的草稿与报告）
"""

from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from .checks.words import COUNT_METHODS
from .errors import BookError
from .outline import ChapterOutline, parse_outline

CONFIG_FILENAME = "book.json"
CHAPTERS_DIRNAME = "chapters"
DRAFTS_DIRNAME = "drafts"
OUTLINE_DIRNAME = "outline"
LEDGER_DIRNAME = "ledger"

SEVERITY_OPTIONS = ("off", "warning", "blocking")

#: 配置缺省值。``book.json`` 里没写的键用这里的；写了的以作者为准。
DEFAULT_CONFIG: Dict[str, Any] = {
    "title": "",
    "genre": None,
    "protagonist": "",
    "aliases": [],
    "chapter": {
        "min_chars": 2000,
        "count_method": "visible",
        "max_rounds": 2,
    },
    "context": {
        "ending_chars": 600,
        "excerpt_limit": 2400,
    },
    "checks": {
        "banned_words": [
            "不由得", "顿时", "瞬间", "竟然", "恍若", "仿佛", "似乎",
            "嘴角勾起", "眼中闪过", "一抹", "一丝", "难以言喻", "无法形容",
            "不知道过了多久", "空气中弥漫", "死一般的寂静",
        ],
        "banned_words_are_regex": False,
        "opening_window_chars": 120,
        "opening_strict": True,
        "max_paragraph_chars": 400,
        "number_check": "warning",
        "unregistered_place": "warning",
        "repeated_ngram_chars": 8,
        "repeated_ngram_max": 3,
    },
}


def _merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    merged = dict(base)
    for key, value in override.items():
        if key.startswith("_"):
            continue  # 说明性键，比如 "_notes"
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise BookError(f"book.json：{message}")


def _validate(config: Dict[str, Any]) -> None:
    chapter, checks = config["chapter"], config["checks"]
    _require(isinstance(chapter["min_chars"], int) and chapter["min_chars"] >= 0, "chapter.min_chars 应是不小于 0 的整数")
    _require(chapter["count_method"] in COUNT_METHODS, f"chapter.count_method 只能是 {' 或 '.join(COUNT_METHODS)}")
    rounds = chapter["max_rounds"]
    _require(isinstance(rounds, int) and 1 <= rounds <= 5, "chapter.max_rounds 应是 1 到 5 之间的整数（建议 2 到 3）")
    for key in ("number_check", "unregistered_place"):
        _require(checks[key] in SEVERITY_OPTIONS, f"checks.{key} 只能是 off、warning 或 blocking")
    _require(isinstance(checks["banned_words"], list) and all(isinstance(w, str) and w for w in checks["banned_words"]),
             "checks.banned_words 应是非空字符串组成的列表")
    _require(checks["repeated_ngram_chars"] >= 2, "checks.repeated_ngram_chars 应不小于 2")
    _require(checks["repeated_ngram_max"] >= 2, "checks.repeated_ngram_max 应不小于 2")
    _require(isinstance(config["aliases"], list), "aliases 应是列表")
    _require(bool(config["protagonist"]), "缺少 protagonist（主角姓名，开篇校验要用）")


def load_config(book_dir: Union[str, Path]) -> Dict[str, Any]:
    path = Path(book_dir) / CONFIG_FILENAME
    if not path.exists():
        raise BookError(f"书目录里没有 {CONFIG_FILENAME}：{path.parent}")
    try:
        authored = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise BookError(f"{CONFIG_FILENAME} 无法解析：{exc}") from None
    if not isinstance(authored, dict):
        raise BookError(f"{CONFIG_FILENAME} 的顶层应是一个对象")
    config = _merge(DEFAULT_CONFIG, authored)
    _validate(config)
    return config


@dataclass
class ChapterText:
    number: int
    title: str
    body: str

    @property
    def heading(self) -> str:
        return f"第{self.number}章 {self.title}".strip()


class Book:
    def __init__(self, root: Union[str, Path]):
        self.root = Path(root).expanduser().resolve()
        if not self.root.is_dir():
            raise BookError(f"书目录不存在：{self.root}")
        self.config = load_config(self.root)

    # ---- 路径 -------------------------------------------------------------

    @property
    def state_path(self) -> Path:
        return self.root / "state.json"

    @property
    def chapters_dir(self) -> Path:
        return self.root / CHAPTERS_DIRNAME

    @property
    def drafts_dir(self) -> Path:
        return self.root / DRAFTS_DIRNAME

    @property
    def outline_dir(self) -> Path:
        return self.root / OUTLINE_DIRNAME

    @property
    def ledger_dir(self) -> Path:
        return self.root / LEDGER_DIRNAME

    def chapter_path(self, number: int) -> Path:
        return self.chapters_dir / f"{number:03d}.md"

    def outline_path(self, number: int) -> Path:
        return self.outline_dir / "chapters" / f"{number:03d}.md"

    def relative(self, path: Path) -> str:
        try:
            return str(path.relative_to(self.root))
        except ValueError:
            return str(path)

    # ---- 配置 -------------------------------------------------------------

    def get(self, dotted: str, default: Any = None) -> Any:
        node: Any = self.config
        for key in dotted.split("."):
            if not isinstance(node, dict) or key not in node:
                return default
            node = node[key]
        return node

    @property
    def title(self) -> str:
        return str(self.config["title"])

    @property
    def protagonist_names(self) -> List[str]:
        names = [str(self.config["protagonist"])] if self.config["protagonist"] else []
        return names + [str(a) for a in self.config["aliases"] if a]

    def severity_options(self) -> Dict[str, str]:
        return {
            "number_check": self.get("checks.number_check"),
            "unregistered_place": self.get("checks.unregistered_place"),
        }

    # ---- 大纲 -------------------------------------------------------------

    def outline_numbers(self) -> List[int]:
        directory = self.outline_dir / "chapters"
        if not directory.is_dir():
            return []
        numbers = []
        for path in directory.glob("*.md"):
            digits = re.match(r"(\d+)", path.name)
            if digits:
                numbers.append(int(digits.group(1)))
        return sorted(numbers)

    def read_outline(self, number: int) -> ChapterOutline:
        path = self.outline_path(number)
        if not path.exists():
            known = self.outline_numbers()
            hint = f"；现有大纲：{', '.join(f'第{n}章' for n in known) or '无'}" if known else "；outline/chapters/ 下还没有大纲"
            raise BookError(f"找不到第 {number} 章的大纲：{self.relative(path)}{hint}")
        return parse_outline(path.read_text(encoding="utf-8"), path=path, fallback_number=number)

    # ---- 章文件 -----------------------------------------------------------

    _TITLE_RE = re.compile(r"^第\s*(\d+)\s*章\s*(.*)$")

    def read_chapter(self, number: int) -> ChapterText:
        path = self.chapter_path(number)
        if not path.exists():
            raise BookError(f"找不到第 {number} 章的章文件：{self.relative(path)}")
        first, _, rest = path.read_text(encoding="utf-8").partition("\n")
        match = self._TITLE_RE.match(first.strip())
        if not match:
            raise BookError(f"{self.relative(path)} 的首行应形如「第{number}章 标题」")
        if int(match.group(1)) != number:
            raise BookError(f"{self.relative(path)} 的首行章号（第{match.group(1)}章）与文件名不一致")
        return ChapterText(number=number, title=match.group(2).strip(), body=rest.strip("\n"))

    def write_chapter(self, number: int, title: str, body: str) -> Path:
        self.chapters_dir.mkdir(parents=True, exist_ok=True)
        path = self.chapter_path(number)
        path.write_text(f"第{number}章 {title.strip()}\n\n{body.strip()}\n", encoding="utf-8")
        return path

    def chapter_sha256(self, number: int) -> str:
        import hashlib

        return hashlib.sha256(self.chapter_path(number).read_bytes()).hexdigest()

    # ---- 新建 -------------------------------------------------------------

    @classmethod
    def create(
        cls,
        root: Union[str, Path],
        *,
        template_dir: Union[str, Path],
        title: str,
        protagonist: str = "",
        genre: Optional[str] = None,
        min_chars: Optional[int] = None,
        overwrite: bool = False,
    ) -> "Book":
        root = Path(root)
        if root.exists() and any(root.iterdir()) and not overwrite:
            raise BookError(f"目录不是空的：{root}（确要并入，请加 --overwrite）")
        root.mkdir(parents=True, exist_ok=True)
        shutil.copytree(template_dir, root, dirs_exist_ok=True)
        (root / CHAPTERS_DIRNAME).mkdir(exist_ok=True)
        (root / DRAFTS_DIRNAME).mkdir(exist_ok=True)
        config_path = root / CONFIG_FILENAME
        config = json.loads(config_path.read_text(encoding="utf-8"))
        config["title"] = title.strip()
        config["protagonist"] = protagonist.strip() or config.get("protagonist", "")
        if genre:
            config["genre"] = genre
        if min_chars is not None:
            config.setdefault("chapter", {})["min_chars"] = min_chars
        config_path.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return cls(root)
