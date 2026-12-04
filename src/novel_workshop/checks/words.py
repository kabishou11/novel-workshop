"""字数统计。

两种口径，由 ``book.json`` 的 ``chapter.count_method`` 选择：

- ``visible``（默认）：非空白字符数，标点计入。与常见连载平台展示的「字数」接近。
- ``cjk``：只数汉字，标点与外文不计。

两种口径都只统计正文，不含「第N章 标题」那一行。
"""

from __future__ import annotations

import re
from typing import Callable, Dict

WHITESPACE_RE = re.compile(r"\s+")
CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U0002ffff]")


def count_visible(text: str) -> int:
    """非空白字符数（含标点）。"""
    return len(WHITESPACE_RE.sub("", text))


def count_cjk(text: str) -> int:
    """汉字数。"""
    return len(CJK_RE.findall(text))


COUNT_METHODS: Dict[str, Callable[[str], int]] = {
    "visible": count_visible,
    "cjk": count_cjk,
}
COUNT_METHOD_LABELS = {"visible": "非空白字符（含标点）", "cjk": "仅汉字"}


def count_chars(text: str, method: str = "visible") -> int:
    try:
        return COUNT_METHODS[method](text)
    except KeyError:
        raise ValueError(f"未知字数口径：{method}") from None
