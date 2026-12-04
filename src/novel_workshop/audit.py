"""对照账本的核对，以及「锁定之后才写入账本」的待落账事项。

这里全是确定性规则：给本地防御方用，也给可选后端兜底——无论谁来当防御方，
这些机械核对每轮都会执行，不会因为换了后端就跳过。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import ledger as ledger_mod
from .checks.numbers import unregistered_numbers
from .issues import BLOCKING, WARNING, Issue
from .ledger import LedgerSet
from .outline import ChapterOutline, cn_to_int, split_names

DEFENDER = "防御方"

#: 物件的「已不在手」状态。已是这些状态的物件，不能再失去一次。
LOST_STATES = {"失去", "遗失", "用尽", "耗尽", "交还", "损毁", "被夺", "转交"}
CLOSED_FORESHADOW_STATES = {"已回收", "作废"}
SUMMARY_PLACEHOLDER = "（待作者补写）"


@dataclass
class Fact:
    """一条待落账事项。``keys`` 非空表示落账时按这些列做更新或插入。"""

    ledger: str
    table: str
    kind: str
    row: Dict[str, str]
    description: str
    keys: Tuple[str, ...] = ()


def excerpt(text: str, needle: str, context: int = 10) -> str:
    position = text.find(needle)
    if position < 0:
        return ""
    start, end = max(0, position - context), min(len(text), position + len(needle) + context)
    return ("…" if start > 0 else "") + re.sub(r"\s+", " ", text[start:end]) + ("…" if end < len(text) else "")


def _blocking(category: str, message: str, **extra) -> Issue:
    return Issue(category=category, severity=BLOCKING, message=message, source=DEFENDER, **extra)


def find_character(people: Sequence[Dict[str, str]], name: str) -> Optional[Dict[str, str]]:
    name = name.strip()
    for row in people:
        if row.get("姓名", "").strip() == name or row.get("代号", "").strip() == name:
            return row
    return None


def _optional_int(text: str) -> Optional[int]:
    text = (text or "").strip()
    if not text:
        return None
    try:
        return cn_to_int(text)
    except ValueError:
        return None


def character_first_chapter(row: Dict[str, str]) -> Optional[int]:
    return _optional_int(row.get("首发章", ""))


def knowledge_is_restricted(row: Dict[str, str], chapter: int, unlocks: Sequence[str]) -> bool:
    """一条受限知识在本章是否仍然受限：未登记解锁章，或解锁章晚于本章，且本章没有声明解锁。"""
    if row.get("编号", "").strip().upper() in {code.upper() for code in unlocks}:
        return False
    unlock = _optional_int(row.get("解锁章", ""))
    return unlock is None or unlock > chapter


def ladder_names(rows: Sequence[Dict[str, str]]) -> List[str]:
    names: List[str] = []
    for row in rows:
        names.append(row.get("名称", "").strip())
        names.extend(split_names(row.get("别称", "")))
    return [name for name in names if name]


def last_appearance(ledgers: LedgerSet, name: str, chapter: int) -> Optional[Dict[str, str]]:
    """出场人物上一次出场：在摘要目录里往前找最近一章。"""
    best: Optional[Dict[str, str]] = None
    best_number = 0
    for row in ledgers.rows("summaries", "目录"):
        number = _optional_int(row.get("章", ""))
        if number is None or number >= chapter:
            continue
        if name not in split_names(row.get("出场人物", "")):
            continue
        if number > best_number:
            best, best_number = row, number
    return best


def plan_changes(
    outline: ChapterOutline,
    chapter: int,
    ledgers: LedgerSet,
    severity: Optional[Dict[str, str]] = None,
    posted: Optional[Dict[str, Any]] = None,
) -> Tuple[List[Fact], List[Issue]]:
    """读大纲里登记的变动，对照当前账本：生成待落账事项，并报告大纲层面的问题。

    这里的问题是「换一稿也解决不了」的（人物没登记、伏笔编号对不上、体系里没有这个境界），
    所以写前清单阶段就拦下，不进入攻防轮次。

    ``posted`` 是这一章上一次锁定时已经写入账本的资源增减（见状态文件的 ``posted``）。
    一章被解锁后重新提交时，同一章的落账必须幂等：资源增减只补差额，
    本章自己埋下的伏笔、自己回收的伏笔、自己宣告的痊愈都不算冲突。
    """
    severity = severity or {}
    posted = posted or {}
    facts: List[Fact] = []
    issues: List[Issue] = []
    when, where = outline.get("时间").strip(), outline.get("地点").strip()
    number = str(chapter)

    if not when:
        issues.append(_blocking("设定矛盾", "大纲缺少「时间」字段，时间线无从登记"))
    else:
        facts.append(
            Fact(
                "timeline", "时间线", "新增",
                {"章": number, "故事内时间": when, "地点": where, "备注": outline.get("本章目标")},
                f"时间线：第{chapter}章 {when}" + (f"／{where}" if where else ""),
                keys=("章",),
            )
        )

    people = ledgers.rows("characters", "人物")
    for name in dict.fromkeys(outline.cast + ([outline.pov] if outline.pov else [])):
        row = find_character(people, name)
        if row is None:
            issues.append(_blocking("设定矛盾", f"「{name}」没有登记在人物志；先登记，再动笔"))
            continue
        first = character_first_chapter(row)
        if first is not None and first > chapter:
            issues.append(_blocking("设定矛盾", f"「{name}」在人物志登记的首发章是第{first}章，晚于本章（第{chapter}章）"))
    if outline.pov and outline.pov not in outline.cast:
        issues.append(Issue("设定矛盾", WARNING, f"视角人物「{outline.pov}」不在出场人物一栏里", source=DEFENDER))

    place_level = severity.get("unregistered_place", WARNING)
    if place_level != "off" and where and not any(row.get("名称", "").strip() == where for row in ledgers.rows("world", "地名")):
        issues.append(
            Issue(
                "设定矛盾", place_level,
                f"地点「{where}」没有登记在地名登记表", source=DEFENDER,
                suggestion="先在「01-世界观与势力.md」登记，或改用已登记的地名",
            )
        )

    foreshadows = {row.get("编号", "").strip().upper(): row for row in ledgers.rows("foreshadows", "伏笔")}
    for code in outline.foreshadows_to_pay():
        row = foreshadows.get(code)
        paid_here = row is not None and row.get("状态", "").strip() == "已回收" and _optional_int(row.get("回收章", "")) == chapter
        if row is None:
            issues.append(_blocking("设定矛盾", f"待回收伏笔「{code}」不在伏笔账中"))
        elif row.get("状态", "").strip() in CLOSED_FORESHADOW_STATES and not paid_here:
            issues.append(_blocking("设定矛盾", f"待回收伏笔「{code}」已经是「{row['状态'].strip()}」，不能再回收"))
        else:
            facts.append(
                Fact("foreshadows", "伏笔", "回收", {"编号": code, "状态": "已回收", "回收章": number},
                     f"伏笔账：{code} 回收（第{chapter}章）", keys=("编号",))
            )
    for seed in outline.foreshadows_to_plant():
        existing = foreshadows.get(seed.code.upper())
        planted_here = existing is not None and _optional_int(existing.get("埋设章", "")) == chapter
        if existing is not None and not planted_here:
            issues.append(_blocking("设定矛盾", f"待埋伏笔的编号「{seed.code}」已存在；编号全局唯一，不复用"))
        else:
            facts.append(
                Fact("foreshadows", "伏笔", "埋设",
                     {"编号": seed.code.upper(), "埋设章": number, "内容": seed.content, "状态": "已埋设", "回收章": ""},
                     f"伏笔账：埋设 {seed.code}（第{chapter}章）", keys=("编号",))
            )

    knowledge = {row.get("编号", "").strip().upper(): row for row in ledgers.rows("knowledge", "受限知识")}
    for code in outline.knowledge_unlocks():
        row = knowledge.get(code)
        if row is None:
            issues.append(_blocking("设定矛盾", f"「知识解锁」里的「{code}」不在受限知识表中"))
        else:
            facts.append(
                Fact("knowledge", "受限知识", "解锁", {"编号": code, "解锁章": number, "读者已知": "是"},
                     f"读者已知：{row.get('事实', '').strip()}（第{chapter}章解锁）", keys=("编号",))
            )

    items = {row.get("名称", "").strip(): row for row in ledgers.rows("props", "物件")}
    for change in outline.item_changes():
        row = items.get(change.name)
        if row is None:
            issues.append(_blocking("设定矛盾", f"物件「{change.name}」没有登记在物件账"))
        elif (change.new_state in LOST_STATES and row.get("状态", "").strip() in LOST_STATES
              and _optional_int(row.get("变动章", "")) != chapter):
            issues.append(_blocking("设定矛盾", f"物件「{change.name}」已经是「{row['状态'].strip()}」，不能再变为「{change.new_state}」"))
        else:
            facts.append(
                Fact("props", "物件", "变动", {"名称": change.name, "状态": change.new_state, "变动章": number},
                     f"物件：{change.name} → {change.new_state}（第{chapter}章）", keys=("名称",))
            )

    injuries = ledgers.rows("props", "伤病")
    for change in outline.injury_changes():
        row = next((r for r in injuries if r.get("人物", "").strip() == change.person and r.get("伤情", "").strip() == change.injury), None)
        if change.new_state == "痊愈":
            if row is None:
                issues.append(_blocking("设定矛盾", f"「{change.person}」没有在册的「{change.injury}」，不能宣告痊愈"))
            elif row.get("状态", "").strip() == "痊愈" and _optional_int(row.get("变动章", "")) != chapter:
                issues.append(_blocking("设定矛盾", f"「{change.person}」的「{change.injury}」已经是痊愈状态"))
            else:
                facts.append(
                    Fact("props", "伤病", "痊愈", {"人物": change.person, "伤情": change.injury, "状态": "痊愈", "变动章": number},
                         f"伤病：{change.person}的{change.injury} 痊愈（第{chapter}章）", keys=("人物", "伤情"))
                )
        else:
            facts.append(
                Fact("props", "伤病", "新增" if row is None else "更新",
                     {"人物": change.person, "伤情": change.injury, "状态": change.new_state, "变动章": number},
                     f"伤病：{change.person}的{change.injury} → {change.new_state}（第{chapter}章）", keys=("人物", "伤情"))
            )

    resources = {row.get("项目", "").strip(): row for row in ledgers.rows("props", "资源")}
    for change in outline.resource_changes():
        row = resources.get(change.name)
        if row is None:
            issues.append(_blocking("设定矛盾", f"资源「{change.name}」没有登记在资源表"))
            continue
        try:
            current = float(row.get("数量", "").strip())
        except ValueError:
            issues.append(_blocking("设定矛盾", f"资源「{change.name}」现有的数量「{row.get('数量', '')}」不是数字"))
            continue
        already = float(posted.get("resources", {}).get(change.name, 0.0))
        effective = change.delta - already  # 本章上次入账过的部分不再重复入账，只补差额
        if effective == 0:
            continue
        balance = current + effective
        if balance < 0:
            issues.append(_blocking("设定矛盾", f"资源「{change.name}」现有 {current:g}，再减 {abs(effective):g} 会成负数"))
            continue
        unit = change.unit or row.get("单位", "")
        facts.append(
            Fact("props", "资源", "增减",
                 {"项目": change.name, "数量": format_amount(balance), "单位": unit, "变动章": number},
                 f"资源：{change.name} {current:g} → {balance:g} {unit}".rstrip(), keys=("项目",))
        )

    ladder = set(ladder_names(ledgers.rows("power", "阶梯")))
    for change in outline.rank_changes():
        if find_character(people, change.person) is None:
            issues.append(_blocking("设定矛盾", f"境界变动里的「{change.person}」没有登记在人物志"))
        elif change.rank not in ladder and not any(change.rank.startswith(name) for name in ladder):
            issues.append(_blocking("设定矛盾", f"境界「{change.rank}」不在体系阶梯中；体系先于奇遇，先登记阶梯，再写突破"))
        else:
            facts.append(
                Fact("power", "战力", "变动", {"人物": change.person, "境界或等级": change.rank, "变动章": number},
                     f"战力账：{change.person} → {change.rank}（第{chapter}章）", keys=("人物",))
            )

    facts.append(
        Fact("summaries", "目录", "登记",
             {"章": number, "标题": outline.title, "字数": "", "状态": "已锁定",
              "出场人物": "、".join(outline.cast), "摘要": outline.summary or SUMMARY_PLACEHOLDER},
             f"摘要目录：登记第{chapter}章", keys=("章",))
    )
    for item in outline.handoff_items():
        facts.append(
            Fact("handoff", "交接", "新增", {"来源章": number, "事项": item, "状态": "待处理"},
                 f"交接包：{item}", keys=("来源章", "事项"))
        )
    return facts, issues


def audit_draft(draft: str, outline: ChapterOutline, chapter: int, ledgers: LedgerSet, severity: Optional[Dict[str, str]] = None) -> List[Issue]:
    """拿草稿正文去对账本：人物提前登场、信息越权、未登记的数字。"""
    severity = severity or {}
    issues: List[Issue] = []

    for row in ledgers.rows("characters", "人物"):
        name = row.get("姓名", "").strip()
        first = character_first_chapter(row)
        if len(name) >= 2 and first is not None and first > chapter and name in draft:
            issues.append(_blocking(
                "设定矛盾", f"「{name}」登记的首发章是第{first}章，本章（第{chapter}章）正文里却出现了",
                evidence=excerpt(draft, name), suggestion="删去这个人物，或先在人物志改首发章并说明理由",
            ))

    unlocks = outline.knowledge_unlocks()
    for row in ledgers.rows("knowledge", "受限知识"):
        if not knowledge_is_restricted(row, chapter, unlocks):
            continue
        code = row.get("编号", "").strip().upper()
        unlock = row.get("解锁章", "").strip() or "未定"
        for keyword in split_names(row.get("关键词", "")):
            if keyword in draft:
                issues.append(_blocking(
                    "信息越权", f"受限知识「{code}」到第{unlock}章才解锁，正文却出现了关键词「{keyword}」",
                    evidence=excerpt(draft, keyword),
                    suggestion="视角人物此刻不该知道这件事：删去，或在大纲「知识解锁」里登记本章解锁",
                ))

    level = severity.get("number_check", WARNING)
    if level != "off":
        _, unknown = unregistered_numbers(draft, outline.registered_numbers())
        for expression in unknown:
            issues.append(Issue(
                "数字", level, f"正文出现没有登记过的数量「{expression}」", source=DEFENDER,
                evidence=excerpt(draft, expression), suggestion="在章节大纲的「数字事实」里登记，或改正文",
            ))
    return issues


def post_facts(ledgers: LedgerSet, facts: Sequence[Fact]) -> List[str]:
    """把待落账事项写进账本，返回逐条的中文回执。只在锁定之后调用。"""
    receipts: List[str] = []
    for fact in facts:
        if fact.ledger == "summaries" and fact.keys:
            existing = ledgers.table("summaries", "目录").find(**{key: fact.row[key] for key in fact.keys})
            if existing and existing.get("摘要", "").strip() not in ("", SUMMARY_PLACEHOLDER):
                fact.row["摘要"] = existing["摘要"]  # 作者改写过的摘要不覆盖
        if fact.keys:
            ledgers.upsert(fact.ledger, fact.table, fact.keys, [fact.row])
        else:
            ledgers.append(fact.ledger, fact.table, [fact.row])
        receipts.append(f"{fact.description}")
    return receipts


def format_amount(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else f"{value:.3f}".rstrip("0").rstrip(".")


def digest(
    ledgers: LedgerSet,
    cast: Sequence[str],
    chapter: int,
    unlocks: Sequence[str] = (),
    excerpt_limit: int = 2400,
) -> str:
    """给主笔的账本摘录：只取与本章有关的行，压缩成要点。"""
    out: List[str] = []
    people = ledgers.rows("characters", "人物")
    if not cast:
        out.append("【人物志】\n- （本章没有登记出场人物）")
    else:
        out.append("【人物志】")
        for name in dict.fromkeys(cast):
            row = find_character(people, name)
            if row is not None:
                out.append(f"- {name}｜首发章 {row.get('首发章', '')}｜状态 {row.get('状态', '')}｜备注 {row.get('备注', '')}")

    timeline = sorted(
        (row for row in ledgers.rows("timeline", "时间线") if _optional_int(row.get("章", "")) is not None),
        key=lambda row: _optional_int(row.get("章", "")) or 0,
    )
    out.append("【时间线·最近五条】" if timeline else "【时间线·尚无条目】")
    for row in timeline[-5:]:
        out.append(f"- 第{row.get('章', '')}章｜{row.get('故事内时间', '')}｜{row.get('地点', '')}")

    open_foreshadows = [row for row in ledgers.rows("foreshadows", "伏笔") if row.get("状态", "").strip() not in CLOSED_FORESHADOW_STATES]
    out.append("【伏笔账·未回收】" if open_foreshadows else "【伏笔账·没有未回收的伏笔】")
    for row in open_foreshadows:
        out.append(f"- {row.get('编号', '')}｜埋设章 {row.get('埋设章', '')}｜{row.get('内容', '')}")

    restricted = [row for row in ledgers.rows("knowledge", "受限知识") if knowledge_is_restricted(row, chapter, unlocks)]
    out.append("【受限知识·本章仍未解锁，正文不得出现其关键词】" if restricted else "【受限知识·本章没有受限条目】")
    for row in restricted:
        out.append(f"- {row.get('编号', '')}｜解锁章 {row.get('解锁章', '') or '未定'}｜关键词 {row.get('关键词', '')}")

    held = [row for row in ledgers.rows("props", "物件") if row.get("状态", "").strip() not in LOST_STATES]
    out.append("【物件·在册】" if held else "【物件·没有在册物件】")
    for row in held:
        out.append(f"- {row.get('名称', '')}｜持有人 {row.get('持有人', '')}｜状态 {row.get('状态', '')}")

    hurt = [row for row in ledgers.rows("props", "伤病") if row.get("状态", "").strip() != "痊愈"]
    out.append("【伤病·未愈】" if hurt else "【伤病·没有未愈伤病】")
    for row in hurt:
        out.append(f"- {row.get('人物', '')}｜{row.get('伤情', '')}｜{row.get('状态', '')}")

    resources = ledgers.rows("props", "资源")
    out.append("【资源】" if resources else "【资源·没有登记】")
    for row in resources:
        out.append(f"- {row.get('项目', '')}｜持有人 {row.get('持有人', '')}｜{row.get('数量', '')} {row.get('单位', '')}")

    ladder = [row.get("名称", "").strip() for row in ledgers.rows("power", "阶梯") if row.get("名称", "").strip()]
    out.append("【体系阶梯】" + (" → ".join(ladder) if ladder else "（尚未登记）"))
    ranks = ledgers.rows("power", "战力")
    out.append("【战力账】" if ranks else "【战力账·没有登记】")
    for row in ranks:
        out.append(f"- {row.get('人物', '')}｜{row.get('境界或等级', '')}")

    text = "\n".join(out)
    for key in ("knowledge", "world"):
        prose = ledgers.text(key).strip()
        if prose:
            trimmed = prose if len(prose) <= excerpt_limit else prose[:excerpt_limit] + "…（原文过长，已截断）"
            text += f"\n\n【{ledger_mod.LEDGERS[key][1]}·原文摘录】\n{trimmed}"
    return text
