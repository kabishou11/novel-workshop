"""禁忌词校验。词表可配置；每一项可以是普通词语，也可以是正则表达式。"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, List, Pattern


@dataclass
class Hit:
    """一次命中。``count`` 是全文出现次数，``excerpt`` 取第一次出现的上下文。"""

    term: str
    count: int
    excerpt: str


def compile_term(term: str, use_regex: bool) -> Pattern[str]:
    if use_regex:
        try:
            return re.compile(term)
        except re.error as exc:
            raise ValueError(f"禁忌词正则无法编译：{term}（{exc}）") from None
    return re.compile(re.escape(term))


def find_banned(text: str, terms: Iterable[str], use_regex: bool = False, context: int = 8) -> List[Hit]:
    """返回命中的禁忌词，按首次出现位置排序。空词表或空文本返回空列表。"""
    located = []
    for term in terms:
        if not term:
            continue
        matches = list(compile_term(term, use_regex).finditer(text))
        if not matches:
            continue
        first = matches[0]
        start = max(0, first.start() - context)
        end = min(len(text), first.end() + context)
        excerpt = ("…" if start > 0 else "") + re.sub(r"\s+", " ", text[start:end]) + ("…" if end < len(text) else "")
        located.append((first.start(), Hit(term=term, count=len(matches), excerpt=excerpt)))
    located.sort(key=lambda item: item[0])
    return [hit for _, hit in located]
