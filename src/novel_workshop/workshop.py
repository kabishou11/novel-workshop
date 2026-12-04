"""一章攻防的编排。

    写前清单 -> 起草 -> 攻击 / 防御 / 文风校验 -> 裁决 -> （至多 N 轮）-> 待审 -> 停下

编排层绝不锁定章节，也不开下一章。它最多把一章送到 ``pending_review``，
把未决问题与待落账事项打成清单，等作者说话。轮次有上限：用完之后带着
未决的阻断项进入待审，交作者裁决，不会无限循环。
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from .audit import Fact, digest, last_appearance, plan_changes, post_facts
from .book import Book
from .checklist import COHERENCE_ITEMS, KNOWLEDGE_ITEMS, PREFLIGHT_LEDGERS, numbered
from .checks import count_chars
from .errors import BackendError, ConfirmationError, IllegalTransition, PreflightError
from .issues import Issue, non_blocking
from .ledger import LedgerSet
from .outline import ChapterOutline, cn_to_int
from .resources import PROGRAM_NAME
from .skills import load_skill
from .state_machine import ALLOWED_TRANSITIONS, STATE_LABELS, AuthorConfirmation, BookState, ChapterState
from .agents.base import DECISION_LABELS, REVISE, DraftTask, LastAppearance, RoundEvidence, Verdict
from .agents.factory import AgentTeam

ROLE_LABELS = {"attacker": "攻击方", "defender": "防御方", "stylist": "文风校验"}


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ---- 报告 -----------------------------------------------------------------


@dataclass
class RoundRecord:
    index: int
    draft_sha256: str
    chars: int
    issues: Dict[str, List[Issue]]
    metrics: Dict[str, Any]
    verdict: Verdict
    open_issues: List[Issue] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "index": self.index,
            "draft_sha256": self.draft_sha256,
            "chars": self.chars,
            "verdict": self.verdict.decision,
            "reason": self.verdict.reason,
            "issues": {key: [i.to_dict() for i in items] for key, items in self.issues.items()},
            "metrics": self.metrics,
        }


@dataclass
class Prepared:
    outline: ChapterOutline
    facts: List[Fact]
    warnings: List[Issue]
    appearances: List[LastAppearance]
    previous_ending: str
    previous_locked: bool
    skill_name: str
    skill_text: str
    style_sample: str
    style_rules: str
    handoff_text: str
    ledger_digest: str
    checklist: List[str]


@dataclass
class RunReport:
    chapter: int
    title: str
    run_number: int
    rounds: List[RoundRecord]
    final: RoundRecord
    draft: str
    sha256: str
    state: str
    facts: List[Fact]
    preflight: List[str]
    checklist: List[str]
    backend: str

    @property
    def verdict(self) -> Verdict:
        return self.final.verdict

    @property
    def open_issues(self) -> List[Issue]:
        return list(self.final.open_issues)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "chapter": self.chapter,
            "title": self.title,
            "state": self.state,
            "backend": self.backend,
            "run_number": self.run_number,
            "rounds_used": len(self.rounds),
            "verdict": self.final.verdict.decision,
            "verdict_label": DECISION_LABELS[self.final.verdict.decision],
            "reason": self.final.verdict.reason,
            "chapter_file": f"chapters/{self.chapter:03d}.md",
            "chars": self.final.chars,
            "sha256": self.sha256,
            "rounds": [r.to_dict() for r in self.rounds],
            "open_issues": [i.to_dict() for i in self.final.open_issues],
            "pending_facts": [f.description for f in self.facts],
            "preflight": self.preflight,
            "checklist": self.checklist,
        }


@dataclass
class LockResult:
    chapter: int
    title: str
    chars: int
    sha256: str
    edited_after_review: bool
    accepted_issues: int
    rechecked: List[Issue]
    receipts: List[str]


# ---- 编排 -----------------------------------------------------------------


class Workshop:
    def __init__(self, book: Book, team: AgentTeam, ledgers: Optional[LedgerSet] = None, state: Optional[BookState] = None):
        self.book = book
        self.team = team
        self.ledgers = ledgers or LedgerSet(book.ledger_dir)
        self.state = state or BookState.load(book.root)

    # ---- 准备 ----

    def _round_cap(self, override: Optional[int] = None) -> int:
        cap = int(override if override is not None else self.book.get("chapter.max_rounds", 2))
        if not 1 <= cap <= 5:
            raise IllegalTransition("单章攻防轮次上限应在 1 到 5 之间（建议 2 到 3）")
        return cap

    def _previous_ending(self, chapter: int) -> str:
        if chapter <= 1 or not self.book.chapter_path(chapter - 1).exists():
            return ""
        body = self.book.read_chapter(chapter - 1).body
        return body[-int(self.book.get("context.ending_chars", 600)):]

    def prepare(self, chapter: int) -> Prepared:
        """写前清单：读大纲与账本，备齐上下文。大纲或账本有硬伤时在此拦下，不动状态。"""
        outline = self.book.read_outline(chapter)
        severity = self.book.severity_options()
        facts, plan_issues = plan_changes(outline, chapter, self.ledgers, severity, self.state.record(chapter).posted)
        fatal = [i for i in plan_issues if i.is_blocking]
        if fatal:
            raise PreflightError(fatal)
        warnings = [i for i in plan_issues if not i.is_blocking]

        previous_locked = chapter <= 1 or self.state.state_of(chapter - 1) == ChapterState.LOCKED
        appearances: List[LastAppearance] = []
        for name in dict.fromkeys(outline.cast):
            row = last_appearance(self.ledgers, name, chapter)
            if row is None:
                appearances.append(LastAppearance(name, None))
            else:
                appearances.append(
                    LastAppearance(name, cn_to_int(row.get("章", "0")), row.get("摘要", ""), row.get("标题", ""))
                )

        genre = self.book.get("genre")
        skill = load_skill(genre) if genre else None
        style_sample = self.ledgers.section("style", "文风范例")
        handoff_text = self.ledgers.text("handoff").strip()
        excerpt_limit = int(self.book.get("context.excerpt_limit", 2400))
        ledger_digest = digest(self.ledgers, outline.cast, chapter, outline.knowledge_unlocks(), excerpt_limit)
        previous_ending = self._previous_ending(chapter)
        checklist = self._preflight_checklist(
            outline, facts, warnings, appearances, previous_locked, previous_ending, style_sample, skill.key if skill else ""
        )
        return Prepared(
            outline=outline, facts=facts, warnings=warnings, appearances=appearances,
            previous_ending=previous_ending, previous_locked=previous_locked,
            skill_name=skill.key if skill else "", skill_text=skill.render() if skill else "",
            style_sample=style_sample, style_rules=self.ledgers.text("style").strip(),
            handoff_text=handoff_text, ledger_digest=ledger_digest, checklist=checklist,
        )

    def _preflight_checklist(
        self, outline, facts, warnings, appearances, previous_locked, previous_ending, style_sample, skill_name,
    ) -> List[str]:
        chapter = outline.number
        rel = self.book.relative
        lines = [f"【写前清单】第 {chapter} 章「{outline.title}」"]
        if chapter == 1:
            lines.append("  [x] 1. 状态：本章是全书第一章")
        elif previous_locked:
            lines.append(f"  [x] 1. 状态：上一章（第 {chapter - 1} 章）已锁定")
        else:
            lines.append(f"  [!] 1. 状态：上一章（第 {chapter - 1} 章）尚未锁定——非默认参数，仅在你明确要求时成立")
        lines.append(f"  [x] 2. 已读章节大纲：{rel(outline.path) if outline.path else 'outline/chapters/%03d.md' % chapter}")
        handoff = self.ledgers.path("handoff")
        handoff_chars = len(self.ledgers.text("handoff").strip())
        lines.append(f"  [x] 3. 已读续写交接包：{rel(handoff)}" + (f"（{handoff_chars} 字）" if handoff_chars else "（尚无内容）"))
        lines.append(f"  [x] 4. 已读账本：{'、'.join(PREFLIGHT_LEDGERS)}")
        lines.append("  [x] 5. 出场人物上次出场：")
        for item in appearances:
            lines.append(f"         - {item.render()}")
        numbers = outline.registered_numbers()
        lines.append(f"  [x] 6. 数字事实已登记：{'、'.join(numbers) or '（本章没有登记数字）'}；正文出现未登记的数量会按配置记为提醒或阻断")
        lines.append(f"  [x] 7. 待落账事项（锁定之后才写入账本）：{len(facts)} 条")
        for fact in facts:
            lines.append(f"         - {fact.description}")
        lines.append(f"  [x] 8. 技能方法与约束：{skill_name or '（本书未指定体裁技能）'}")
        ending_chars = len(previous_ending)
        sample_chars = len(style_sample)
        lines.append(
            f"  [x] 9. 动笔前最后上下文：文风范例（{sample_chars} 字）→ 上一章结尾原文（{ending_chars} 字）；"
            "读完即动笔，其间不再插入表格与清单"
        )
        for warning in warnings:
            lines.append(f"  [!] 提醒：{warning.format()}")
        return lines

    def task_for(self, prepared: Prepared, round_index: int, max_rounds: int, previous_issues: List[Issue], author_note: str = "") -> DraftTask:
        outline = prepared.outline
        return DraftTask(
            chapter=outline.number,
            outline=outline,
            round_index=round_index,
            max_rounds=max_rounds,
            min_chars=int(self.book.get("chapter.min_chars", 0)),
            count_method=str(self.book.get("chapter.count_method", "visible")),
            banned_words=[str(w) for w in self.book.get("checks.banned_words", [])],
            protagonist=self.book.protagonist_names,
            severity_options=self.book.severity_options(),
            skill_text=prepared.skill_text,
            ledger_digest=prepared.ledger_digest,
            handoff_text=prepared.handoff_text,
            appearances=prepared.appearances,
            registered_numbers=outline.registered_numbers(),
            previous_issues=list(previous_issues),
            author_note=author_note,
            style_rules=prepared.style_rules,
            style_sample=prepared.style_sample,
            previous_ending=prepared.previous_ending,
            previous_locked=prepared.previous_locked,
        )

    # ---- 一章攻防 ----

    def _enter(self, chapter: int, *, allow_previous_unlocked: bool, fresh: bool, title: str = "") -> None:
        """让一章进入「写作中」。"""
        current = self.state.state_of(chapter)
        if current == ChapterState.PENDING:
            ok, reason = self.state.can_start(chapter, allow_previous_unlocked)
            if not ok:
                raise IllegalTransition(reason)
            non_default = chapter > 1 and self.state.state_of(chapter - 1) != ChapterState.LOCKED
            self.state.start(chapter, title=title, allow_unlocked_previous=allow_previous_unlocked)
            if non_default:
                self.ledgers.record_decision(chapter, "使用非默认参数开工", "非默认参数：上一章尚未锁定即开工（--allow-previous-unlocked）")
            return
        if current == ChapterState.IN_PROGRESS:
            if title and not self.state.record(chapter).title:
                self.state.set_title(chapter, title)
            if fresh:
                self.state.note_resume(chapter)
            return
        allowed = "、".join(ALLOWED_TRANSITIONS[current].values())
        raise IllegalTransition(
            f"第 {chapter} 章当前为「{STATE_LABELS[current]}」，不能重新起草或提交；此状态下可用：{allowed}"
            "（待审的章请先 lock 或 send-back；已锁定的章请先 unlock）"
        )

    def run(self, chapter: int, *, allow_previous_unlocked: bool = False, max_rounds: Optional[int] = None) -> RunReport:
        """对一章走完整的攻防：起草、攻击、防御、文风校验、裁决，至多 ``max_rounds`` 轮，然后停在待审。"""
        cap = self._round_cap(max_rounds)
        prepared = self.prepare(chapter)
        self._enter(chapter, allow_previous_unlocked=allow_previous_unlocked, fresh=True, title=prepared.outline.title)
        author_note = self.state.send_back_reason(chapter)
        run_number = self.state.begin_run(chapter)
        rounds: List[RoundRecord] = []
        previous_issues: List[Issue] = []
        draft = ""
        for index in range(1, cap + 1):
            task = self.task_for(prepared, index, cap, previous_issues, author_note)
            draft = self.team.drafter.draft(task)
            if not draft.strip():
                raise BackendError(f"主笔在第 {index} 轮交出了空稿；本章停在「写作中」，可修正大纲后重跑")
            record = self.review(task, draft, index, cap, run_number)
            rounds.append(record)
            if record.verdict.decision != REVISE:
                break
            previous_issues = record.verdict.blocking_issues
        return self._submit(prepared, rounds, draft, run_number)

    def submit_existing(self, chapter: int, *, allow_previous_unlocked: bool = False) -> RunReport:
        """不重新起草：对 ``chapters/NNN.md`` 里现有的正文跑一轮攻防，然后提交待审。

        用于作者亲手写过或改过的章。一轮里仍有阻断项时，带清单进入待审。
        """
        prepared = self.prepare(chapter)
        text = self.book.read_chapter(chapter)
        self._enter(chapter, allow_previous_unlocked=allow_previous_unlocked, fresh=False, title=text.title)
        run_number = self.state.begin_run(chapter)
        task = self.task_for(prepared, 1, 1, [], self.state.send_back_reason(chapter))
        record = self.review(task, text.body, 1, 1, run_number)
        return self._submit(prepared, [record], text.body, run_number, title=text.title)

    def review(self, task: DraftTask, draft: str, index: int, cap: int, run_number: int) -> RoundRecord:
        """一轮攻防：攻击 -> 防御 -> 文风校验 -> 裁决，并把全部证据留痕。"""
        attack = self.team.attacker.attack(draft, task)
        defense = self.team.defender.defend(draft, task, self.ledgers)
        style = self.team.stylist.review(draft, task)
        verdict = self.team.judge.decide(RoundEvidence(task.chapter, index, cap, attack, defense.issues, style.issues))
        digest_value = sha256_text(draft)
        issues = {"attacker": attack, "defender": defense.issues, "stylist": style.issues}
        open_issues = list(verdict.blocking_issues) + non_blocking(attack + defense.issues + style.issues)
        record = RoundRecord(
            index=index, draft_sha256=digest_value, chars=style.metrics.get("chars", 0),
            issues=issues, metrics=style.metrics, verdict=verdict, open_issues=open_issues,
        )
        folder = self.book.drafts_dir / f"{task.chapter:03d}" / f"run-{run_number}" / f"round-{index:02d}"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "draft.md").write_text(draft.strip() + "\n", encoding="utf-8")
        (folder / "report.json").write_text(
            json.dumps(record.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        return record

    def _submit(self, prepared: Prepared, rounds: List[RoundRecord], draft: str, run_number: int, title: str = "") -> RunReport:
        chapter = prepared.outline.number
        final = rounds[-1]
        self.book.write_chapter(chapter, title or prepared.outline.title, draft)
        sha = self.book.chapter_sha256(chapter)
        self.state.submit_for_review(chapter, sha256=sha, round_index=final.index, issues=final.open_issues)
        checklist = self.human_checklist(chapter, final.chars, final.open_issues, prepared.facts)
        return RunReport(
            chapter=chapter, title=title or prepared.outline.title, run_number=run_number, rounds=rounds,
            final=final, draft=draft, sha256=sha, state=ChapterState.PENDING_REVIEW.value,
            facts=prepared.facts, preflight=prepared.checklist, checklist=checklist, backend=self.team.backend,
        )

    def human_checklist(self, chapter: int, chars: int, open_issues: List[Issue], facts: List[Fact]) -> List[str]:
        """交付时必须打印、必须由人逐条核对的清单。"""
        program = PROGRAM_NAME
        lines = [f"【人工核对清单】第 {chapter} 章（待审，尚未锁定）"]
        lines.append("一、通读正文")
        lines.append(f"  1. 打开 chapters/{chapter:03d}.md，从头到尾读一遍（当前 {chars} 字，本书下限 {self.book.get('chapter.min_chars', 0)} 字）")
        lines.append("二、连贯性：脚本判不了，请对照账本逐条核对")
        lines.extend(numbered(COHERENCE_ITEMS))
        lines.append("三、信息层次")
        lines.extend(numbered(KNOWLEDGE_ITEMS, 1))
        lines.append("四、攻防未决问题" + ("（无）" if not open_issues else ""))
        lines.extend(f"  - {issue.format()}" for issue in open_issues)
        lines.append("五、锁定后将写入账本的事项：请核对它们与正文一致")
        lines.extend(f"  - {fact.description}" for fact in facts)
        lines.append("六、你的决定（工具不会替你做）")
        lines.append(f"  · 锁定：{program} --book <书目录> lock --chapter {chapter} --confirm 锁定第{chapter}章")
        lines.append(f'  · 退回：{program} --book <书目录> send-back --chapter {chapter} --reason "……"')
        return lines

    # ---- 作者的动作 ----

    def review_view(self, chapter: int) -> Dict[str, Any]:
        """待审视图：状态、字数、未决问题、待落账事项与人工核对清单。"""
        record = self.state.record(chapter)
        if record.state != ChapterState.PENDING_REVIEW:
            raise IllegalTransition(f"第 {chapter} 章不在待审（当前「{STATE_LABELS[record.state]}」），没有可审阅的稿")
        text = self.book.read_chapter(chapter)
        chars = count_chars(text.body, str(self.book.get("chapter.count_method", "visible")))
        open_issues = [Issue.from_dict(i) for i in record.open_issues]
        sha = self.book.chapter_sha256(chapter)
        edited = bool(record.reviewed_sha256) and sha != record.reviewed_sha256
        facts, _ = plan_changes(self.book.read_outline(chapter), chapter, self.ledgers, self.book.severity_options(),
                                self.state.record(chapter).posted)
        return {
            "chapter": chapter, "title": text.title, "state": record.state.value,
            "chars": chars, "sha256": sha, "edited_after_review": edited,
            "rounds": record.reviewed_round, "open_issues": [i.to_dict() for i in open_issues],
            "pending_facts": [f.description for f in facts],
            "checklist": self.human_checklist(chapter, chars, open_issues, facts),
            "history": [h for h in self.state.history if h.get("chapter") == chapter],
        }

    def lock(
        self,
        chapter: int,
        confirmation: Optional[AuthorConfirmation],
        *,
        accept_edits: bool = False,
        accept_issues: bool = False,
    ) -> LockResult:
        """作者锁定：状态机核对确认语与被审阅稿，然后才把待落账事项写进账本。"""
        if self.state.state_of(chapter) != ChapterState.PENDING_REVIEW:
            self.state.lock(chapter, confirmation, current_sha256="")  # 由状态机给出准确的拒绝原因
        prepared = self.prepare(chapter)
        text = self.book.read_chapter(chapter)
        sha = self.book.chapter_sha256(chapter)
        record = self.state.record(chapter)
        rechecked: List[Issue] = []
        edited = bool(record.reviewed_sha256) and sha != record.reviewed_sha256
        if edited and accept_edits:
            task = self.task_for(prepared, 1, 1, [], "")
            rechecked = self.team.stylist.review(text.body, task).issues
            hard = [i for i in rechecked if i.is_blocking]
            if hard and not accept_issues:
                lines = "\n".join(f"  - {i.format()}" for i in hard)
                raise ConfirmationError(
                    f"第 {chapter} 章的正文在待审后被改动，改动后的稿没有通过机械校验：\n{lines}\n"
                    "改好再锁定，或加 --accept-issues 明确接受（会记入作者决策日志）。"
                )
        outcome = self.state.lock(
            chapter, confirmation, current_sha256=sha, accept_edits=accept_edits, accept_issues=accept_issues,
            posted={"resources": {change.name: change.delta for change in prepared.outline.resource_changes()}},
        )
        method = str(self.book.get("chapter.count_method", "visible"))
        chars = count_chars(text.body, method)
        for fact in prepared.facts:
            if fact.ledger == "summaries":
                fact.row["字数"] = str(chars)
        receipts = post_facts(self.ledgers, prepared.facts)
        hard_rechecked = [i for i in rechecked if i.is_blocking]
        notes = [f"正文 {chars} 字"]
        if outcome["edited_after_review"]:
            notes.append("正文在待审后有改动，作者确认以当前文件为准")
            notes.append(f"改动后机械复核：阻断 {len(hard_rechecked)} 条、提醒 {len(non_blocking(rechecked))} 条")
            if hard_rechecked:
                notes.append("复核未过的阻断项由作者明确接受")
        if outcome["accepted_issues"]:
            notes.append(f"作者接受 {outcome['accepted_issues']} 条未决阻断项")
        self.ledgers.record_decision(chapter, "锁定本章", "；".join(notes))
        return LockResult(
            chapter=chapter, title=text.title, chars=chars, sha256=sha,
            edited_after_review=outcome["edited_after_review"],
            accepted_issues=outcome["accepted_issues"] + len(hard_rechecked), rechecked=rechecked, receipts=receipts,
        )

    def send_back(self, chapter: int, reason: str) -> None:
        self.state.send_back(chapter, reason)
        self.ledgers.record_decision(chapter, "退回重写", reason)

    def withdraw(self, chapter: int, reason: str) -> None:
        self.state.withdraw(chapter, reason)
        self.ledgers.record_decision(chapter, "撤回本章当前稿", reason)

    def unlock(self, chapter: int, confirmation: Optional[AuthorConfirmation], reason: str) -> List[int]:
        """解锁一章。返回其后仍处于锁定状态的章号——它们可能受牵连，需要作者逐章复核。"""
        self.state.unlock(chapter, confirmation, reason)
        later = [n for n in self.state.locked_chapters() if n > chapter]
        note = reason
        if later:
            note += f"；其后第 {', '.join(str(n) for n in later)} 章仍是锁定状态，请逐章复核是否受牵连"
        self.ledgers.record_decision(chapter, "解锁已锁定的章", note)
        return later

    # ---- 汇总 ----

    def next_hint(self) -> str:
        busy = self.state.in_flight()
        program = PROGRAM_NAME
        if busy:
            number = busy[0]
            if self.state.state_of(number) == ChapterState.PENDING_REVIEW:
                return f"第 {number} 章待审：通读后 {program} --book <书目录> lock --chapter {number} --confirm 锁定第{number}章，或 send-back 退回"
            return f"第 {number} 章写作中：{program} --book <书目录> run --chapter {number} 重新走攻防，或 withdraw 撤回"
        for number in self.book.outline_numbers():
            if self.state.state_of(number) == ChapterState.PENDING:
                return f"下一章：第 {number} 章（{program} --book <书目录> run --chapter {number}）"
        return "大纲里的章节都已处理；要继续写，请先在 outline/chapters/ 新增下一章的大纲"

    def export_locked(self) -> str:
        """把已锁定的章按顺序合成一份正文；遇到断档即停。"""
        pieces: List[str] = []
        number = 1
        while self.state.state_of(number) == ChapterState.LOCKED and self.book.chapter_path(number).exists():
            text = self.book.read_chapter(number)
            pieces.append(f"第{number}章 {text.title}\n\n{text.body}")
            number += 1
        return "\n\n\n".join(pieces) + ("\n" if pieces else "")
