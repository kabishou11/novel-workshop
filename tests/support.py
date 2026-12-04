"""测试与自检共用的小工具。"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

SAMPLE_BOOK = REPO / "examples" / "sample-book"

from novel_workshop.book import Book  # noqa: E402
from novel_workshop.ledger import LedgerSet  # noqa: E402
from novel_workshop.state_machine import BookState  # noqa: E402


def copy_sample(target: Path) -> Path:
    """把示例书复制到 ``target``，返回书目录。"""
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(SAMPLE_BOOK, target)
    return target


def open_sample(target: Path):
    """返回 ``(book, state, ledgers)``。"""
    book_dir = copy_sample(target)
    return Book(book_dir), BookState.load(book_dir), LedgerSet(book_dir / "ledger")


OUTLINE_TEMPLATE = """# 第{number}章 {title}

- 时间：{when}
- 地点：{place}
- 视角人物：{pov}
- 出场人物：{cast}
- 本章目标：{goal}
- 结尾钩子：{hook}
{extras}
## 节拍
{beats}

## 小结
（测试用，非正典）{goal}
"""


def outline_text(number=1, title="测试章", when="第一日", place="青溪渡", pov="陆青禾", cast="陆青禾、渡伯",
                 goal="陆青禾走到渡口", hook="石碑的刻痕亮了", extras="", beats=None) -> str:
    beats = beats or ["陆青禾走到了渡口。", "渡伯看了看她，没有说话。", "石碑的刻痕亮了一下。"]
    body = "\n".join(f"{index}. {beat}" for index, beat in enumerate(beats, 1))
    return OUTLINE_TEMPLATE.format(number=number, title=title, when=when, place=place, pov=pov, cast=cast,
                                   goal=goal, hook=hook, extras=extras, beats=body)


def write_outline(book_dir: Path, number: int, text: str) -> Path:
    path = book_dir / "outline" / "chapters" / f"{number:03d}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path
