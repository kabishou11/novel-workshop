"""章节状态机：pending / in_progress / pending_review / locked。

对外只有这四个状态。校验结果不是状态，记在章记录里。任何跳转都必须经过这里：

- ``start``：待写 -> 写作中。默认要求上一章已锁定，且没有别的章在写作中或待审。
- ``submit``：写作中 -> 待审。由编排层在攻防结束后调用，附上被审阅的那一稿的摘要值。
- ``lock``：待审 -> 已锁定。只允许作者执行，必须带与章号逐一对应的确认语。
- ``send_back`` / ``withdraw`` / ``unlock``：作者的退回、撤回、解锁，都要留下书面理由。

编排层拿不到「构造确认」的入口，所以它最多把一章送到待审。
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

from .clock import now_stamp
from .errors import BookError, ConfirmationError, IllegalTransition
from .issues import BLOCKING, Issue

STATE_FILENAME = "state.json"
STATE_FILE_VERSION = 1


class ChapterState(str, Enum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    PENDING_REVIEW = "pending_review"
    LOCKED = "locked"


STATE_LABELS = {
    ChapterState.PENDING: "待写",
    ChapterState.IN_PROGRESS: "写作中",
    ChapterState.PENDING_REVIEW: "待审",
    ChapterState.LOCKED: "已锁定",
}

#: 合法跳转：当前状态 -> {目标状态: 动作名}。其余跳转一律拒绝。
ALLOWED_TRANSITIONS = {
    ChapterState.PENDING: {ChapterState.IN_PROGRESS: "start"},
    ChapterState.IN_PROGRESS: {
        ChapterState.PENDING_REVIEW: "submit",
        ChapterState.PENDING: "withdraw",
    },
    ChapterState.PENDING_REVIEW: {
        ChapterState.LOCKED: "lock",
        ChapterState.IN_PROGRESS: "send_back",
    },
    ChapterState.LOCKED: {ChapterState.IN_PROGRESS: "unlock"},
}

#: 需要作者确认语的动作，以及确认语里的动词。
CONFIRMED_ACTIONS = {"lock": "锁定", "unlock": "解锁"}

#: 只允许作者执行的动作（命令行必须拿到书面理由或确认语）。
AUTHOR_ONLY_ACTIONS = {"lock", "send_back", "withdraw", "unlock"}


def confirmation_phrase(action: str, chapter: int) -> str:
    """与某一章逐一对应的确认语，例如「锁定第3章」。"""
    return f"{CONFIRMED_ACTIONS[action]}第{chapter}章"


@dataclass(frozen=True)
class AuthorConfirmation:
    """作者的显式确认。只应由命令行根据作者的原样输入构造。

    ``statement`` 必须与 :func:`confirmation_phrase` 完全一致。一章一语，
    所以不存在能一次确认多章的确认语。
    """

    chapter: int
    statement: str

    def matches(self, action: str, chapter: int) -> bool:
        return self.chapter == chapter and self.statement == confirmation_phrase(action, chapter)


@dataclass
class ChapterRecord:
    state: ChapterState = ChapterState.PENDING
    title: str = ""
    rounds: int = 0  # 最近一次攻防用掉的轮次
    runs: int = 0  # 累计攻防次数（每次 run/submit 加一）
    reviewed_sha256: str = ""  # 进入待审时那一稿的摘要值
    reviewed_round: int = 0
    open_issues: List[Dict[str, Any]] = field(default_factory=list)
    accepted_issues: List[Dict[str, Any]] = field(default_factory=list)
    send_back_reason: str = ""
    updated_at: str = ""
    posted: Dict[str, Any] = field(default_factory=dict)  # 该章锁定时已写入账本、需要防重复的部分


class BookState:
    """一本书的章节状态，持久化在书目录下的 ``state.json``。"""

    def __init__(self, path: Path, chapters: Dict[int, ChapterRecord], history: List[Dict[str, Any]]):
        self.path = path
        self.chapters = chapters
        self.history = history

    # ---- 读写 -------------------------------------------------------------

    @classmethod
    def load(cls, book_dir: Union[str, Path]) -> "BookState":
        path = Path(book_dir) / STATE_FILENAME
        if not path.exists():
            return cls(path, {}, [])
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise BookError(f"状态文件无法解析：{path.name}（{exc}）") from None
        chapters: Dict[int, ChapterRecord] = {}
        for key, raw in data.get("chapters", {}).items():
            try:
                state = ChapterState(raw.get("state"))
            except ValueError:
                raise BookError(f"状态文件里有未知状态：{raw.get('state')!r}") from None
            chapters[int(key)] = ChapterRecord(
                state=state,
                title=raw.get("title", ""),
                rounds=raw.get("rounds", 0),
                runs=raw.get("runs", 0),
                reviewed_sha256=raw.get("reviewed_sha256", ""),
                reviewed_round=raw.get("reviewed_round", 0),
                open_issues=raw.get("open_issues", []),
                accepted_issues=raw.get("accepted_issues", []),
                send_back_reason=raw.get("send_back_reason", ""),
                updated_at=raw.get("updated_at", ""),
                posted=raw.get("posted", {}),
            )
        return cls(path, chapters, list(data.get("history", [])))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "version": STATE_FILE_VERSION,
            "chapters": {
                str(number): dict(asdict(record), state=record.state.value)
                for number, record in sorted(self.chapters.items())
            },
            "history": self.history,
        }

    def save(self) -> None:
        self.path.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # ---- 查询 -------------------------------------------------------------

    def record(self, chapter: int) -> ChapterRecord:
        return self.chapters.get(chapter) or ChapterRecord()

    def state_of(self, chapter: int) -> ChapterState:
        return self.record(chapter).state

    def locked_chapters(self) -> List[int]:
        return sorted(n for n, r in self.chapters.items() if r.state == ChapterState.LOCKED)

    def in_flight(self) -> List[int]:
        """写作中或待审的章。默认同一时间最多一章。"""
        return sorted(n for n, r in self.chapters.items() if r.state in (ChapterState.IN_PROGRESS, ChapterState.PENDING_REVIEW))

    def can_start(self, chapter: int, allow_unlocked_previous: bool = False) -> Tuple[bool, str]:
        """能不能开工。返回 ``(是否可以, 被拒原因)``。"""
        if chapter < 1:
            return False, "章号从 1 开始"
        current = self.state_of(chapter)
        if current != ChapterState.PENDING:
            return False, f"第 {chapter} 章当前为「{STATE_LABELS[current]}」，不能作为新章开工"
        if chapter > 1 and self.state_of(chapter - 1) != ChapterState.LOCKED:
            previous = self.state_of(chapter - 1)
            if not allow_unlocked_previous:
                return False, (
                    f"上一章（第 {chapter - 1} 章）尚未锁定（当前「{STATE_LABELS[previous]}」）。"
                    "默认逐章串行：上一章锁定之后才能开下一章。确属有意为之，请加 "
                    "--allow-previous-unlocked（非默认参数，会记入作者决策日志）"
                )
        busy = [n for n in self.in_flight() if n != chapter]
        if busy:
            other = busy[0]
            return False, (
                f"第 {other} 章仍在「{STATE_LABELS[self.state_of(other)]}」；默认同一时间只写一章，"
                "先锁定或退回它"
            )
        return True, ""

    def send_back_reason(self, chapter: int) -> str:
        return self.record(chapter).send_back_reason

    # ---- 跳转 -------------------------------------------------------------

    def _store(self, chapter: int, record: ChapterRecord) -> None:
        self.chapters[chapter] = record

    def _require_state(self, chapter: int, action: str) -> ChapterRecord:
        record = self.record(chapter)
        targets = [target for target, name in ALLOWED_TRANSITIONS[record.state].items() if name == action]
        if not targets:
            allowed = "、".join(ALLOWED_TRANSITIONS[record.state].values()) or "无"
            return self._reject(record, chapter, action, allowed)
        return record

    def _reject(self, record: ChapterRecord, chapter: int, action: str, allowed: str):
        raise IllegalTransition(
            f"拒绝：第 {chapter} 章当前为「{STATE_LABELS[record.state]}」，不能执行 {action}"
            f"（此状态下允许的动作：{allowed}）"
        )

    def _transition(self, chapter: int, target: ChapterState, *, action: str, actor: str, note: str = "", **updates: Any) -> ChapterRecord:
        record = self._require_state(chapter, action)
        if ALLOWED_TRANSITIONS[record.state].get(target) != action:
            self._reject(record, chapter, action, "、".join(ALLOWED_TRANSITIONS[record.state].values()) or "无")
        if action in AUTHOR_ONLY_ACTIONS and actor != "author":
            raise IllegalTransition(f"{action} 只允许作者执行，编排层不得调用")
        for key, value in updates.items():
            if key not in ChapterRecord.__dataclass_fields__:
                raise ValueError(f"章记录没有字段 {key}")
            setattr(record, key, value)
        previous = record.state
        record.state = target
        record.updated_at = now_stamp()
        self._store(chapter, record)
        self.history.append(
            {"at": record.updated_at, "chapter": chapter, "from": previous.value, "to": target.value,
             "action": action, "actor": actor, "note": note}
        )
        self.save()
        return record

    def _require_confirmation(self, confirmation: Optional[AuthorConfirmation], action: str, chapter: int) -> None:
        phrase = confirmation_phrase(action, chapter)
        if confirmation is None:
            raise ConfirmationError(f"{phrase}需要作者的显式确认：请提供 --confirm {phrase}")
        if not confirmation.matches(action, chapter):
            raise ConfirmationError(f"确认语与章节不符：应原样输入「{phrase}」，收到的是「{confirmation.statement}」")

    def start(self, chapter: int, *, title: str = "", allow_unlocked_previous: bool = False, actor: str = "workshop") -> ChapterRecord:
        """待写 -> 写作中。上一章未锁定时拒绝，除非显式放开。"""
        ok, reason = self.can_start(chapter, allow_unlocked_previous)
        if not ok:
            raise IllegalTransition(reason)
        record = self.record(chapter)
        note = ""
        if chapter > 1 and self.state_of(chapter - 1) != ChapterState.LOCKED:
            note = "非默认参数：上一章尚未锁定即开工（--allow-previous-unlocked）"
        return self._transition(
            chapter, ChapterState.IN_PROGRESS, action="start", actor=actor, note=note,
            title=title or record.title, send_back_reason="",
        )

    def note_resume(self, chapter: int, actor: str = "workshop") -> None:
        """对写作中的章再次开工：状态不变，只记一笔「继续」。"""
        record = self.record(chapter)
        if record.state != ChapterState.IN_PROGRESS:
            self._reject(record, chapter, "resume", "、".join(ALLOWED_TRANSITIONS[record.state].values()) or "无")
        stamp = now_stamp()
        record.updated_at = stamp
        self._store(chapter, record)
        self.history.append({"at": stamp, "chapter": chapter, "from": record.state.value, "to": record.state.value,
                             "action": "resume", "actor": actor, "note": ""})
        self.save()

    def set_title(self, chapter: int, title: str) -> None:
        """补登记章标题（不改状态）。"""
        record = self.record(chapter)
        record.title = title.strip()
        self._store(chapter, record)
        self.save()

    def begin_run(self, chapter: int) -> int:
        """登记一次攻防，返回累计次数（用来给过程留痕分目录）。"""
        record = self.record(chapter)
        record.runs += 1
        record.updated_at = now_stamp()
        self._store(chapter, record)
        self.save()
        return record.runs

    def submit_for_review(
        self, chapter: int, *, sha256: str, round_index: int, issues: Optional[List[Issue]] = None, actor: str = "workshop"
    ) -> ChapterRecord:
        """写作中 -> 待审。记下被审阅那一稿的摘要值，锁定时以此核对。"""
        issues = issues or []
        blocking_count = sum(1 for i in issues if i.severity == BLOCKING)
        note = f"第 {round_index} 轮后提交待审：未决阻断 {blocking_count} 条、提醒 {len(issues) - blocking_count} 条"
        return self._transition(
            chapter, ChapterState.PENDING_REVIEW, action="submit", actor=actor, note=note,
            reviewed_sha256=sha256, reviewed_round=round_index, rounds=round_index,
            open_issues=[i.to_dict() for i in issues], send_back_reason="",
        )

    def lock(
        self,
        chapter: int,
        confirmation: Optional[AuthorConfirmation],
        *,
        current_sha256: str,
        accept_edits: bool = False,
        accept_issues: bool = False,
        actor: str = "author",
        posted: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """待审 -> 已锁定。只允许作者，且必须逐章确认。

        - 确认语必须与章号一致；
        - 正文与被审阅那一稿的摘要值不一致时，需要 ``accept_edits`` 明确以当前文件为准；
        - 还有未决的阻断项时，需要 ``accept_issues`` 明确接受。
        以上每一种例外都会写进流转历史。
        """
        self._require_state(chapter, "lock")
        self._require_confirmation(confirmation, "lock", chapter)
        record = self.record(chapter)
        notes = [f"作者确认语：{confirmation_phrase('lock', chapter)}"]
        edited = bool(record.reviewed_sha256) and current_sha256 != record.reviewed_sha256
        if edited:
            if not accept_edits:
                raise ConfirmationError(
                    "正文在进入待审之后被改动过，与接受攻防的那一稿不一致。\n"
                    "以当前文件为准，请加 --accept-edits；否则先重新提交攻防（submit）。"
                )
            notes.append("正文在待审后有改动，作者确认以当前文件为准")
        unresolved = [i for i in record.open_issues if i.get("severity") == BLOCKING]
        if unresolved and not accept_issues:
            lines = "\n".join(f"  - [{Issue.from_dict(i).category}] {i.get('message', '')}" for i in unresolved)
            raise ConfirmationError(
                f"第 {chapter} 章还有 {len(unresolved)} 条未决的阻断项，不能直接锁定：\n{lines}\n"
                "先退回修订（send-back）；确认接受这些问题时，加 --accept-issues（会记入流转历史与作者决策日志）。"
            )
        if unresolved:
            notes.append(f"作者接受 {len(unresolved)} 条未决阻断项")
        self._transition(
            chapter, ChapterState.LOCKED, action="lock", actor=actor, note="；".join(notes),
            reviewed_sha256=current_sha256, accepted_issues=unresolved or record.accepted_issues,
            open_issues=[i for i in record.open_issues if i.get("severity") != BLOCKING],
            posted=posted if posted is not None else record.posted,
        )
        return {"chapter": chapter, "edited_after_review": edited, "accepted_issues": len(unresolved)}

    def send_back(self, chapter: int, reason: str, actor: str = "author") -> ChapterRecord:
        """待审 -> 写作中。作者要改，理由会进入下一轮的写作上下文。"""
        self._require_state(chapter, "send_back")
        reason = reason.strip()
        if not reason:
            raise ConfirmationError("退回重写必须写明理由（--reason）")
        return self._transition(chapter, ChapterState.IN_PROGRESS, action="send_back", actor=actor, note=reason, send_back_reason=reason)

    def withdraw(self, chapter: int, reason: str, actor: str = "author") -> ChapterRecord:
        """写作中 -> 待写。放弃当前稿，理由留痕。"""
        self._require_state(chapter, "withdraw")
        reason = reason.strip()
        if not reason:
            raise ConfirmationError("撤回必须写明理由（--reason）")
        return self._transition(
            chapter, ChapterState.PENDING, action="withdraw", actor=actor, note=reason,
            send_back_reason="", open_issues=[], reviewed_sha256="", reviewed_round=0,
        )

    def unlock(self, chapter: int, confirmation: Optional[AuthorConfirmation], reason: str, actor: str = "author") -> ChapterRecord:
        """已锁定 -> 写作中。改锁定章：必须逐章确认并写明原因。"""
        self._require_state(chapter, "unlock")
        self._require_confirmation(confirmation, "unlock", chapter)
        reason = reason.strip()
        if not reason:
            raise ConfirmationError("解锁已锁定的章必须写明原因（--reason）")
        return self._transition(
            chapter, ChapterState.IN_PROGRESS, action="unlock", actor=actor,
            note=f"{confirmation_phrase('unlock', chapter)}；原因：{reason}", send_back_reason=f"解锁原因：{reason}",
        )
