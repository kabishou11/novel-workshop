"""角色卡、攻防回路的数据结构与接口。

五个角色各有边界。每个角色只做自己的事、交出自己的产出就停；
决定「这一章能不能进入待审」的是裁决，决定「能不能成为正典」的只有作者。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Protocol, Tuple

from ..issues import Issue
from ..ledger import LedgerSet
from ..outline import ChapterOutline


# ---- 角色卡 ---------------------------------------------------------------


@dataclass(frozen=True)
class RoleCard:
    key: str
    name: str
    boundary: str  # 责任边界
    inputs: str  # 输入
    outputs: str  # 输出
    stop: str  # 停止条件
    must_not: str  # 不得做的事


ROLE_CARDS: Dict[str, RoleCard] = {
    "drafter": RoleCard(
        key="drafter",
        name="主笔",
        boundary="依据章节大纲、账本摘录、上一章结尾原文与文风范例，起草本章正文。只对交出的这一稿负责。",
        inputs="写作任务：章节大纲、账本摘录、出场人物上次出场、写前登记的数字事实、技能方法、"
               "续写交接包、上一轮问题清单、作者退回意见、文风范例、上一章结尾原文",
        outputs="一份完整的章正文，不含标题与解释",
        stop="交出完整的一稿即停止；被打回时带着问题清单重写。写几轮由裁决决定，主笔自己不续写",
        must_not="不评审自己的稿、不决定是否提交、不动账本与状态、不替作者确认、不在正文之外附解释",
    ),
    "attacker": RoleCard(
        key="attacker",
        name="攻击方",
        boundary="对草稿找问题：逻辑破绽、注水、设定矛盾、信息越权。只提问，不解答。",
        inputs="草稿正文、本章大纲、账本摘录",
        outputs="问题清单：每条带类别、严重程度、证据与修改建议",
        stop="输出清单即停止。找不到问题时输出空清单",
        must_not="不改写正文、不决定通过与否、不因为「读起来还行」就略过核对",
    ),
    "defender": RoleCard(
        key="defender",
        name="防御方",
        boundary="拿草稿与大纲去对账本：人物登记、时间线、物件与伤病、伏笔编号、体系阶梯、"
                 "谁知道什么。守住「只把登记过的事实当事实」这条线。",
        inputs="草稿正文、本章大纲、当前账本",
        outputs="核对问题清单，以及本章锁定后要写入账本的待落账事项",
        stop="逐项核对完即停止",
        must_not="不改账本（落账只在锁定之后由工具执行）、不放行没登记过的人物、地点与境界",
    ),
    "stylist": RoleCard(
        key="stylist",
        name="文风校验",
        boundary="机械校验始终执行：字数下限、禁忌词、开篇是否跟随主角、整段重复、短语反复、段落长度。"
                 "读型后端可用时，再对照文风审稿规范提节奏与用词的问题。",
        inputs="草稿正文、本书配置里的校验项、文风审稿规范",
        outputs="问题清单与段落指标（段数、平均段长、最长段、对话段占比）",
        stop="校验项跑完即停止",
        must_not="不替主笔润色、不因为指标好看就略过禁忌词与字数",
    ),
    "judge": RoleCard(
        key="judge",
        name="裁决",
        boundary="按固定规则汇合三方清单，给出裁决。规则是确定的，不凭印象。",
        inputs="本轮攻击方、防御方、文风校验的清单；当前轮次与轮次上限",
        outputs="三种裁决之一：ACCEPT（无阻断项，进入待审）、REVISE（有阻断项且还有轮次，打回重写）、"
                "ESCALATE（轮次已用完，带着未决问题进入待审，交作者裁决）",
        stop="每轮裁决一次。轮次到上限即 ESCALATE，绝不自行加轮、不无限循环",
        must_not="不越过作者确认去锁定章节、不开下一章、不修改正文与账本、不改写角色的清单",
    ),
}

ROLE_ORDER: Tuple[str, ...] = ("drafter", "attacker", "defender", "stylist", "judge")


# ---- 写作任务 -------------------------------------------------------------


@dataclass
class LastAppearance:
    name: str
    chapter: Optional[int]  # None 表示本章首次出场
    summary: str = ""
    title: str = ""

    def render(self) -> str:
        if self.chapter is None:
            return f"{self.name}：本章首次出场"
        text = f"{self.name}：上次出场在第 {self.chapter} 章"
        if self.title:
            text += f"「{self.title}」"
        if self.summary:
            text += f"——{self.summary}"
        return text


#: 动笔前最后读到的两项。表格与清单永远排在它们前面。
FINAL_CONTEXT_LABELS: Tuple[str, str] = ("文风范例", "上一章结尾原文")


@dataclass
class DraftTask:
    """交给主笔的一整个写作任务，也带着攻防各方要用的上下文。"""

    chapter: int
    outline: ChapterOutline
    round_index: int
    max_rounds: int
    min_chars: int
    count_method: str
    banned_words: List[str] = field(default_factory=list)
    protagonist: List[str] = field(default_factory=list)
    severity_options: Dict[str, str] = field(default_factory=dict)
    skill_text: str = ""
    ledger_digest: str = ""
    handoff_text: str = ""
    appearances: List[LastAppearance] = field(default_factory=list)
    registered_numbers: List[str] = field(default_factory=list)
    previous_issues: List[Issue] = field(default_factory=list)
    author_note: str = ""
    style_rules: str = ""
    style_sample: str = ""
    previous_ending: str = ""
    previous_locked: bool = True

    def requirements(self) -> str:
        method = {"visible": "非空白字符，标点计入", "cjk": "仅汉字"}.get(self.count_method, self.count_method)
        lines = [
            f"写第 {self.chapter} 章「{self.outline.title}」，不少于 {self.min_chars} 字（字数口径：{method}）。",
            "开篇跟随视角人物的行动，不要以环境或设定铺陈开头。",
            "只把已锁定正文与账本登记的事实当事实；发现冲突不要自行圆谎，问题留给裁决与作者。",
            "本章须回应上一章的钩子，并以大纲登记的「结尾钩子」收束。",
        ]
        if self.banned_words:
            lines.append("不得使用以下词语：" + "、".join(self.banned_words) + "。")
        return "\n".join(lines)

    def context_parts(self) -> List[Tuple[str, str]]:
        """有序的写作上下文：方法与表格在前，原文在后。"""
        outline = self.outline
        parts: List[Tuple[str, str]] = []
        if self.skill_text:
            parts.append(("技能方法与约束", self.skill_text))
        parts.append(("账本摘录", self.ledger_digest or "（账本尚无条目）"))
        parts.append(("本章大纲", outline.render()))
        if self.handoff_text:
            parts.append(("续写交接包", self.handoff_text))
        if self.appearances:
            parts.append(("出场人物上次出场", "\n".join(f"- {a.render()}" for a in self.appearances)))
        parts.append(("写前登记的数字事实", "、".join(self.registered_numbers) or "（本章没有登记数字事实）"))
        if self.author_note:
            parts.append(("作者意见", self.author_note))
        if self.previous_issues:
            parts.append(("上一轮问题清单（须逐条处理）", "\n".join(f"- {i.format()}" for i in self.previous_issues)))
        parts.append(("写作要求", self.requirements()))
        if not self.previous_locked:
            parts.append(("提醒", "上一章尚未锁定（非默认参数）。" + ("下面的结尾原文仅供参考，不是正典。" if self.previous_ending else "")))
        parts.append((FINAL_CONTEXT_LABELS[0], self.style_sample or "（作者尚未提供文风范例）"))
        previous = self.previous_ending or "（本章是全书第一章，没有上一章结尾）"
        parts.append((FINAL_CONTEXT_LABELS[1], previous))
        return parts

    def render_context(self) -> str:
        return "\n\n".join(f"## {label}\n{content}" for label, content in self.context_parts())


# ---- 每轮的证据与裁决 -------------------------------------------------------


ACCEPT = "ACCEPT"
REVISE = "REVISE"
ESCALATE = "ESCALATE"
DECISION_LABELS = {ACCEPT: "无阻断项，进入待审", REVISE: "打回重写", ESCALATE: "轮次用尽，带未决问题进入待审"}


@dataclass
class Verdict:
    decision: str
    reason: str
    blocking_issues: List[Issue] = field(default_factory=list)


@dataclass
class AuditResult:
    issues: List[Issue] = field(default_factory=list)
    facts: List[Any] = field(default_factory=list)  # audit.Fact；此处不导入，避免循环依赖


@dataclass
class StyleResult:
    issues: List[Issue] = field(default_factory=list)
    metrics: Dict[str, Any] = field(default_factory=dict)


@dataclass
class RoundEvidence:
    chapter: int
    round_index: int
    max_rounds: int
    attacker: List[Issue] = field(default_factory=list)
    defender: List[Issue] = field(default_factory=list)
    stylist: List[Issue] = field(default_factory=list)

    def all_issues(self) -> List[Issue]:
        return list(self.attacker) + list(self.defender) + list(self.stylist)


# ---- 接口 -----------------------------------------------------------------


class Drafter(Protocol):
    def draft(self, task: DraftTask) -> str: ...


class Attacker(Protocol):
    def attack(self, draft: str, task: DraftTask) -> List[Issue]: ...


class Defender(Protocol):
    def defend(self, draft: str, task: DraftTask, ledgers: LedgerSet) -> AuditResult: ...


class Stylist(Protocol):
    def review(self, draft: str, task: DraftTask) -> StyleResult: ...


class Judge(Protocol):
    def decide(self, evidence: RoundEvidence) -> Verdict: ...


@dataclass
class AgentTeam:
    backend: str
    drafter: Drafter
    attacker: Attacker
    defender: Defender
    stylist: Stylist
    judge: Judge

    def describe(self) -> Dict[str, str]:
        return {
            "backend": self.backend,
            "drafter": type(self.drafter).__name__,
            "attacker": type(self.attacker).__name__,
            "defender": type(self.defender).__name__,
            "stylist": type(self.stylist).__name__,
            "judge": type(self.judge).__name__,
        }
