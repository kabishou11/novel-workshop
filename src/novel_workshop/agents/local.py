"""本地角色：不调用任何外部服务，输出完全确定。

- 主笔：把章节大纲的「节拍」逐条接成段落的占位稿。它用来看清流程，不是小说；
  真正的正文来自作者，或来自可选后端里的模型主笔。
- 攻击方：几条固定规则（空话套话、结尾钩子）。
- 防御方：对照账本的机械核对，无论用哪个后端都会执行。
- 文风校验：机械校验，无论用哪个后端都会执行。
- 裁决：固定规则，任何后端都不换。
"""

from __future__ import annotations

import re
from typing import Dict, Iterable, List, Sequence

from ..audit import excerpt, plan_changes
from ..audit import audit_draft
from ..checks import (
    check_opening,
    count_chars,
    find_banned,
    find_duplicate_paragraphs,
    find_repeated_ngrams,
    long_paragraphs,
    paragraph_metrics,
)
from ..issues import BLOCKING, WARNING, Issue
from ..ledger import LedgerSet
from .base import ACCEPT, ESCALATE, REVISE, AgentTeam, AuditResult, DraftTask, RoundEvidence, StyleResult, Verdict

ATTACKER = "攻击方"
STYLIST = "文风校验"

#: 空话套话。与禁忌词表重复的条目会在运行时跳过，避免同一处被报两次。
FILLER_PATTERNS = (
    "不知道过了多久",
    "时间仿佛静止",
    "与此同时，在很远",
    "一切都在悄然",
    "说不清道不明",
    "有一种说不出的",
    "心中五味杂陈",
    "复杂的情绪",
)
HOOK_TAIL_CHARS = 200


class BeatStitchDrafter:
    """把节拍逐条接成段落。收到禁忌词问题时，按条删去该词后重交。"""

    name = "本地替身主笔（节拍拼接，占位稿）"

    def draft(self, task: DraftTask) -> str:
        paragraphs = [beat.strip() for beat in task.outline.beats if beat.strip()]
        removals = [
            issue.data.get("word")
            for issue in task.previous_issues
            if issue.category == "禁忌词" and issue.data.get("word") and not issue.data.get("regex")
        ]
        for word in dict.fromkeys(removals):  # type: ignore[call-overload]
            paragraphs = [p.replace(word, "") for p in paragraphs]
        return "\n\n".join(dict.fromkeys(p.strip() for p in paragraphs if p.strip()))


class ScriptedDrafter:
    """按轮次交出预先写好的稿子，用完以后重复最后一稿。供测试与演示。"""

    name = "脚本主笔"

    def __init__(self, drafts: Sequence[str]):
        if not drafts:
            raise ValueError("脚本主笔至少需要一稿")
        self.drafts = list(drafts)

    def draft(self, task: DraftTask) -> str:
        index = min(max(task.round_index, 1), len(self.drafts)) - 1
        return self.drafts[index]


class RuleAttacker:
    """固定规则的攻击方。

    只查两件事：空话套话；结尾是否落实了大纲登记的钩子。
    「角色是否说出了不该知道的话」这类问题，本地规则判断不了——
    关键词能对上的部分由防御方的受限知识表去拦，其余留给人工核对。
    """

    name = "本地规则攻击方"

    def __init__(self, fillers: Iterable[str] = FILLER_PATTERNS):
        self.fillers = tuple(fillers)

    def attack(self, draft: str, task: DraftTask) -> List[Issue]:
        issues: List[Issue] = []
        banned = {word for word in task.banned_words}
        for pattern in self.fillers:
            if pattern in banned:
                continue
            if pattern in draft:
                issues.append(
                    Issue("注水", WARNING, f"出现空话套话「{pattern}」", source=ATTACKER,
                          evidence=excerpt(draft, pattern), suggestion="换成具体的动作、对话或细节")
                )
        hook = task.outline.get("结尾钩子").strip()
        if hook:
            flat_hook = re.sub(r"\s+", "", hook)
            tail = re.sub(r"\s+", "", draft)[-HOOK_TAIL_CHARS:]
            grams = {flat_hook[i:i + 2] for i in range(len(flat_hook) - 1)}
            if grams and not any(gram in tail for gram in grams):
                issues.append(
                    Issue("破绽", WARNING, f"结尾没有落实大纲登记的钩子「{hook}」", source=ATTACKER,
                          evidence=tail[-40:], suggestion="让最后两段回应「结尾钩子」，或修订大纲")
                )
        return issues


class LedgerDefender:
    """对照账本的机械核对，并生成待落账事项。"""

    name = "本地防御方（账本核对）"

    def defend(self, draft: str, task: DraftTask, ledgers: LedgerSet) -> AuditResult:
        outline = task.outline
        issues = audit_draft(draft, outline, task.chapter, ledgers, task.severity_options)
        facts, plan_issues = plan_changes(outline, task.chapter, ledgers, task.severity_options)
        issues.extend(issue for issue in plan_issues if not issue.is_blocking)
        return AuditResult(issues=issues, facts=facts)


class MechanicalStylist:
    """机械校验。无论用哪个后端，这一组都会跑。"""

    name = "本地文风校验（机械校验）"

    def __init__(
        self,
        banned_are_regex: bool = False,
        opening_window: int = 120,
        opening_strict: bool = True,
        max_paragraph: int = 400,
        ngram_chars: int = 8,
        ngram_max: int = 3,
    ):
        self.banned_are_regex = banned_are_regex
        self.opening_window = opening_window
        self.opening_strict = opening_strict
        self.max_paragraph = max_paragraph
        self.ngram_chars = ngram_chars
        self.ngram_max = ngram_max

    def review(self, draft: str, task: DraftTask) -> StyleResult:
        issues: List[Issue] = []
        count = count_chars(draft, task.count_method)
        if count < task.min_chars:
            issues.append(
                Issue("字数", BLOCKING, f"正文 {count} 字，低于本书下限 {task.min_chars} 字", source=STYLIST,
                      suggestion="补的是情节与细节，不是水词")
            )
        for hit in find_banned(draft, task.banned_words, self.banned_are_regex):
            issues.append(
                Issue("禁忌词", BLOCKING, f"禁忌词「{hit.term}」出现 {hit.count} 次", source=STYLIST,
                      evidence=hit.excerpt, suggestion="删去，或换一种写法",
                      data={"word": hit.term, "regex": self.banned_are_regex})
            )
        issues.extend(
            check_opening(draft, task.protagonist, self.opening_window, self.opening_strict, self.max_paragraph, source=STYLIST)
        )
        issues.extend(find_duplicate_paragraphs(draft, source=STYLIST))
        issues.extend(find_repeated_ngrams(draft, self.ngram_chars, self.ngram_max, source=STYLIST))
        issues.extend(long_paragraphs(draft, self.max_paragraph, source=STYLIST))
        metrics = dict(paragraph_metrics(draft), chars=count, min_chars=task.min_chars, method=task.count_method)
        return StyleResult(issues=issues, metrics=metrics)


class RuleJudge:
    """固定规则的裁决。"""

    name = "本地裁决（固定规则）"

    def decide(self, evidence: RoundEvidence) -> Verdict:
        blocking = [issue for issue in evidence.all_issues() if issue.severity == BLOCKING]
        if not blocking:
            return Verdict(ACCEPT, "三方清单里没有阻断项", [])
        summary = "；".join(sorted({f"{issue.category}（{issue.source}）" for issue in blocking}))
        if evidence.round_index < evidence.max_rounds:
            return Verdict(
                REVISE,
                f"阻断项 {len(blocking)} 条：{summary}；进入第 {evidence.round_index + 1} 轮",
                blocking,
            )
        return Verdict(
            ESCALATE,
            f"轮次已达上限（{evidence.max_rounds} 轮），仍有阻断项 {len(blocking)} 条：{summary}；带着问题清单进入人工确认",
            blocking,
        )


def local_team() -> AgentTeam:
    return AgentTeam(
        backend="local",
        drafter=BeatStitchDrafter(),
        attacker=RuleAttacker(),
        defender=LedgerDefender(),
        stylist=MechanicalStylist(),
        judge=RuleJudge(),
    )


def stylist_from_config(checks: Dict) -> MechanicalStylist:
    return MechanicalStylist(
        banned_are_regex=bool(checks.get("banned_words_are_regex", False)),
        opening_window=int(checks.get("opening_window_chars", 120)),
        opening_strict=bool(checks.get("opening_strict", True)),
        max_paragraph=int(checks.get("max_paragraph_chars", 400)),
        ngram_chars=int(checks.get("repeated_ngram_chars", 8)),
        ngram_max=int(checks.get("repeated_ngram_max", 3)),
    )
