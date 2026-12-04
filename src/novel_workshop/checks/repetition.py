"""重复检测：注水的两种常见形态。

- 整段重复：两段完全相同，记阻断。
- 同一短语反复：某个 ``n`` 字串出现次数达到 ``max_count``，记提醒。

提醒级的判断误报难免（口头禅、刻意的复沓），所以只提醒、不打回。
"""

from __future__ import annotations

import re
from collections import Counter
from typing import List

from ..issues import BLOCKING, WARNING, Issue


def find_duplicate_paragraphs(body: str, source: str = "文风校验") -> List[Issue]:
    """完全相同的段落（去掉首尾空白后比较）。"""
    paragraphs = [p.strip() for p in re.split(r"\n+", body) if p.strip()]
    counts = Counter(paragraphs)
    issues: List[Issue] = []
    for text, count in counts.items():
        if count > 1:
            issues.append(
                Issue(
                    category="注水",
                    severity=BLOCKING,
                    message=f"同一段落出现了 {count} 次",
                    source=source,
                    evidence=text[:40] + ("…" if len(text) > 40 else ""),
                    suggestion="删去重复段，或改写成有新信息的段落",
                )
            )
    return issues


def find_repeated_ngrams(body: str, n: int = 8, max_count: int = 3, source: str = "文风校验") -> List[Issue]:
    """反复出现的 ``n`` 字短语。相邻位置的命中会合并成一个短语再报告。"""
    flat = re.sub(r"\s+", "", body)
    if len(flat) < n:
        return []
    counts = Counter(flat[i : i + n] for i in range(len(flat) - n + 1))
    candidates = sorted((flat.find(gram), count) for gram, count in counts.items() if count >= max_count)
    merged: List[List[int]] = []  # [起点, 终点, 次数]
    for start, count in candidates:
        if merged and merged[-1][2] == count and start <= merged[-1][1]:
            merged[-1][1] = start + n
        else:
            merged.append([start, start + n, count])
    issues: List[Issue] = []
    for start, end, count in merged:
        phrase = flat[start:end]
        shown = phrase if len(phrase) <= 30 else phrase[:30] + "…"
        issues.append(
            Issue(
                category="注水",
                severity=WARNING,
                message=f"同一短语出现了 {count} 次",
                source=source,
                evidence=shown,
                suggestion="除非是刻意的复沓，否则换一种写法或删减",
            )
        )
    return issues
