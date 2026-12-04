"""开篇与段落形态。只做机械判断，判不了「写得好不好」。"""

from __future__ import annotations

import re
from typing import List, Sequence, Union

from ..issues import BLOCKING, WARNING, Issue
from .words import count_visible

_DIALOGUE_RE = re.compile(r"[「『“\"]")


def split_paragraphs(body: str) -> List[str]:
    """按换行切段，去掉空段。"""
    return [p.strip() for p in re.split(r"\n+", body) if p.strip()]


def check_opening(
    body: str,
    protagonist: Union[str, Sequence[str]],
    window: int = 120,
    strict: bool = True,
    max_paragraph: int = 400,
    source: str = "文风校验",
) -> List[Issue]:
    """开篇是否跟随视角人物。

    两条机械规则：

    1. 正文前 ``window`` 个非空白字符内应出现主角（或其别名之一）的姓名。
       不到即视为「开篇没有跟主角走」。``strict`` 为真时记阻断，否则记提醒。
    2. 首段不超过 ``max_paragraph`` 字。超过多半是环境或设定的整段铺陈，记提醒。

    规则只能拦住明显的越界；开篇是否真的「跟着人物在行动」，仍由作者核对。
    """
    issues: List[Issue] = []
    names: Sequence[str] = [protagonist] if isinstance(protagonist, str) else list(protagonist)
    names = [n.strip() for n in names if n and n.strip()]
    head = re.sub(r"\s+", "", body)[:window]
    if names and not any(name in head for name in names):
        shown = head[:40] + ("…" if len(head) > 40 else "")
        severity = BLOCKING if strict else WARNING
        issues.append(
            Issue(
                category="开篇",
                severity=severity,
                message=f"正文前 {window} 字没有出现主角「{names[0]}」，开篇没有跟随主角行动",
                source=source,
                evidence=shown,
                suggestion="让第一段落在主角的动作或对话上；环境与设定后置",
            )
        )
    paragraphs = split_paragraphs(body)
    if paragraphs and count_visible(paragraphs[0]) > max_paragraph:
        issues.append(
            Issue(
                category="节奏",
                severity=WARNING,
                message=f"首段 {count_visible(paragraphs[0])} 字，超过 {max_paragraph} 字，疑似整段铺陈",
                source=source,
                evidence=paragraphs[0][:30] + "…",
                suggestion="把首段拆开，或让人物动作切入",
            )
        )
    return issues


def paragraph_metrics(body: str) -> dict:
    """给人工核对参考的段落指标，不产生问题条目。"""
    paragraphs = split_paragraphs(body)
    if not paragraphs:
        return {"paragraphs": 0, "avg_paragraph": 0, "longest_paragraph": 0, "dialogue_ratio": 0.0}
    lengths = [count_visible(p) for p in paragraphs]
    dialogue = sum(1 for p in paragraphs if _DIALOGUE_RE.search(p))
    return {
        "paragraphs": len(paragraphs),
        "avg_paragraph": round(sum(lengths) / len(lengths), 1),
        "longest_paragraph": max(lengths),
        "dialogue_ratio": round(dialogue / len(paragraphs), 2),
    }


def long_paragraphs(body: str, limit: int, source: str = "文风校验") -> List[Issue]:
    """超过 ``limit`` 字的段落，每段记一条提醒。"""
    issues: List[Issue] = []
    for index, paragraph in enumerate(split_paragraphs(body), start=1):
        size = count_visible(paragraph)
        if size > limit:
            issues.append(
                Issue(
                    category="节奏",
                    severity=WARNING,
                    message=f"第 {index} 段 {size} 字，超过 {limit} 字",
                    source=source,
                    evidence=paragraph[:30] + "…",
                )
            )
    return issues
