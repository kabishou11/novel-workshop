"""章节大纲：每一章的写作意图。

格式是受约束的 Markdown：

- 一级标题给章号与章名：``# 第3章 青溪渡``
- 标题之下用 ``- 键：值`` 登记字段（时间、地点、出场人物、数字事实、各类变动……）
- ``## 节拍`` 给按顺序发生的事，一行一件
- ``## 小结`` 给锁定后写进摘要目录的一段话

大纲是写作意图，不是事实。事实只来自已锁定正文与作者的明确决定；
锁定一章时，工具才把该章大纲里登记的变动写进账本。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .errors import OutlineError

FIELD_KEYS = (
    "时间", "地点", "视角人物", "出场人物", "本章目标", "结尾钩子", "数字事实",
    "物件变动", "伤病变动", "资源变动", "境界变动", "待埋伏笔", "待回收伏笔", "知识解锁", "留给下一章",
)
#: 多值字段的分隔方式：``names`` 同时按顿号与分号切，``items`` 只按分号切（条目内部可以含顿号）。
LIST_FIELDS = {
    "出场人物": "names",
    "数字事实": "names",
    "待回收伏笔": "names",
    "知识解锁": "names",
    "物件变动": "items",
    "伤病变动": "items",
    "资源变动": "items",
    "境界变动": "items",
    "待埋伏笔": "items",
    "留给下一章": "items",
}
EMPTY_VALUES = {"", "无", "（无）", "(无)", "暂无", "-", "—"}

HEADING_RE = re.compile(r"^\s*#\s+(.*?)\s*$")
SECTION_RE = re.compile(r"^\s*##\s+(.*?)\s*$")
FIELD_LINE_RE = re.compile(r"^\s*[-*]\s*([^：:]{1,12}?)\s*[：:]\s*(.*?)\s*$")
ITEM_LINE_RE = re.compile(r"^\s*(?:\d+[.、)]|[-*])\s*(.*?)\s*$")
CHAPTER_PREFIX_RE = re.compile(r"^第\s*([0-9零〇一二两三四五六七八九十百千]+)\s*[章回节]\s*")
CODE_RE = re.compile(r"^[A-Za-z]+-\d+$")
FORESHADOW_RE = re.compile(r"^(?P<code>[A-Za-z]+-\d+)\s*[：:]\s*(?P<content>.+)$")
KEY_VALUE_RE = re.compile(r"^(?P<key>.+?)\s*=\s*(?P<value>.+)$")
PERSON_INJURY_RE = re.compile(r"^(?P<person>[^=：:]+?)\s*[：:]\s*(?P<injury>[^=]+?)\s*=\s*(?P<state>.+)$")
RESOURCE_RE = re.compile(r"^(?P<name>[^+\-＝=]+?)\s*(?P<sign>[+\-＋－])\s*(?P<amount>\d+(?:\.\d+)?)\s*(?P<unit>\S*)$")

INJURY_STATES = ("受伤", "加重", "复发", "痊愈")

_CN_VALUES = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_CN_UNITS = {"十": 10, "拾": 10, "百": 100, "佰": 100, "千": 1000, "仟": 1000}


def cn_to_int(text: str) -> int:
    """阿拉伯数字或简易中文数字转整数；转换不了时抛 ValueError。"""
    text = text.strip()
    if text.isdigit():
        return int(text)
    total, number = 0, 0
    seen = False
    for char in text:
        if char in _CN_VALUES:
            number, seen = _CN_VALUES[char], True
        elif char in _CN_UNITS:
            total += (number or 1) * _CN_UNITS[char]
            number, seen = 0, True
        else:
            raise ValueError(f"不是数字：{text}")
    if not seen:
        raise ValueError(f"不是数字：{text}")
    return total + number


def split_heading(heading: str) -> Tuple[Optional[int], str]:
    """``第3章 青溪渡`` -> ``(3, "青溪渡")``；没有章号前缀时章号为 None。"""
    match = CHAPTER_PREFIX_RE.match(heading.strip())
    if not match:
        return None, heading.strip()
    try:
        number = cn_to_int(match.group(1))
    except ValueError:
        number = None
    return number, heading.strip()[match.end():].strip()


def _is_empty(value: str) -> bool:
    return value.strip() in EMPTY_VALUES


def split_items(value: str) -> List[str]:
    """按分号切；「无」表示没有。"""
    value = (value or "").strip()
    if _is_empty(value):
        return []
    return [item.strip() for item in re.split(r"[；;]", value) if item.strip()]


def split_names(value: str) -> List[str]:
    """按顿号、逗号、分号切；「无」表示没有。"""
    value = (value or "").strip()
    if _is_empty(value):
        return []
    return [item.strip() for item in re.split(r"[、，,；;]", value) if item.strip()]


# ---- 变动的类型化表示 -------------------------------------------------------


@dataclass(frozen=True)
class ForeshadowSeed:
    code: str
    content: str


@dataclass(frozen=True)
class ItemChange:
    name: str
    new_state: str


@dataclass(frozen=True)
class InjuryChange:
    person: str
    injury: str
    new_state: str


@dataclass(frozen=True)
class ResourceChange:
    name: str
    delta: float
    unit: str


@dataclass(frozen=True)
class RankChange:
    person: str
    rank: str


def _bad(field: str, item: str, expected: str) -> OutlineError:
    return OutlineError(f"字段「{field}」中的「{item}」无法解析；应为：{expected}")


def parse_foreshadow(item: str, field: str) -> ForeshadowSeed:
    match = FORESHADOW_RE.match(item)
    if not match:
        raise _bad(field, item, "编号：内容，例如 F-001：石碑背面的刻痕")
    return ForeshadowSeed(code=match.group("code"), content=match.group("content").strip())


def parse_code(item: str, field: str) -> str:
    code = item.strip().upper()
    if not CODE_RE.match(code):
        raise _bad(field, item, "已有的编号，例如 F-001")
    return code


def parse_key_value(item: str, field: str) -> Tuple[str, str]:
    match = KEY_VALUE_RE.match(item)
    if not match:
        raise _bad(field, item, "名称=新状态")
    key, value = match.group("key").strip(), match.group("value").strip()
    if not key or not value:
        raise _bad(field, item, "名称=新状态")
    return key, value


def parse_item_change(item: str, field: str) -> ItemChange:
    name, state = parse_key_value(item, field)
    return ItemChange(name=name, new_state=state)


def parse_rank_change(item: str, field: str) -> RankChange:
    person, rank = parse_key_value(item, field)
    return RankChange(person=person, rank=rank)


def parse_injury_change(item: str, field: str) -> InjuryChange:
    match = PERSON_INJURY_RE.match(item)
    if not match:
        raise _bad(field, item, "人物：伤情=受伤|加重|复发|痊愈")
    state = match.group("state").strip()
    if state not in INJURY_STATES:
        raise _bad(field, item, "状态取 " + "|".join(INJURY_STATES))
    return InjuryChange(person=match.group("person").strip(), injury=match.group("injury").strip(), new_state=state)


def parse_resource_change(item: str, field: str) -> ResourceChange:
    match = RESOURCE_RE.match(item)
    if not match:
        raise _bad(field, item, "项目+数量单位 或 项目-数量单位，例如 铜钱-3文")
    sign = -1 if match.group("sign") in "-－" else 1
    return ResourceChange(
        name=match.group("name").strip(),
        delta=sign * float(match.group("amount")),
        unit=match.group("unit"),
    )


# ---- 章节大纲 --------------------------------------------------------------


@dataclass
class ChapterOutline:
    number: int
    title: str
    fields: Dict[str, str]
    beats: List[str]
    summary: str
    raw: str
    path: Optional[Path] = None

    def get(self, key: str, default: str = "") -> str:
        value = self.fields.get(key, default)
        return "" if value is None else value

    def list_field(self, key: str) -> List[str]:
        return split_names(self.get(key)) if LIST_FIELDS.get(key) == "names" else split_items(self.get(key))

    @property
    def heading(self) -> str:
        return f"第{self.number}章 {self.title}".strip()

    @property
    def cast(self) -> List[str]:
        return self.list_field("出场人物")

    @property
    def pov(self) -> str:
        return self.get("视角人物")

    def foreshadows_to_plant(self) -> List[ForeshadowSeed]:
        return [parse_foreshadow(item, "待埋伏笔") for item in self.list_field("待埋伏笔")]

    def foreshadows_to_pay(self) -> List[str]:
        return [parse_code(item, "待回收伏笔") for item in self.list_field("待回收伏笔")]

    def knowledge_unlocks(self) -> List[str]:
        return [parse_code(item, "知识解锁") for item in self.list_field("知识解锁")]

    def item_changes(self) -> List[ItemChange]:
        return [parse_item_change(item, "物件变动") for item in self.list_field("物件变动")]

    def injury_changes(self) -> List[InjuryChange]:
        return [parse_injury_change(item, "伤病变动") for item in self.list_field("伤病变动")]

    def resource_changes(self) -> List[ResourceChange]:
        return [parse_resource_change(item, "资源变动") for item in self.list_field("资源变动")]

    def rank_changes(self) -> List[RankChange]:
        return [parse_rank_change(item, "境界变动") for item in self.list_field("境界变动")]

    def handoff_items(self) -> List[str]:
        return self.list_field("留给下一章")

    def registered_numbers(self) -> List[str]:
        """写前登记的数字事实；「时间」字段里的数量表达也算已登记。"""
        registered = list(self.list_field("数字事实"))
        when = self.get("时间")
        if when:
            registered.append(when)
        return registered

    def render(self) -> str:
        return self.raw.strip()


def parse_outline(text: str, path: Optional[Path] = None, fallback_number: Optional[int] = None) -> ChapterOutline:
    """把一份大纲文本解析成 :class:`ChapterOutline`。"""
    lines = text.split("\n")
    heading, body_start = "", None
    for index, line in enumerate(lines):
        match = HEADING_RE.match(line)
        if match:
            heading, body_start = match.group(1), index + 1
            break
    if body_start is None:
        raise OutlineError("大纲缺少一级标题，应形如「# 第3章 青溪渡」")

    number, title = split_heading(heading)
    if number is None:
        number = fallback_number
    if number is None:
        digits = re.search(r"(\d+)", path.name) if path else None
        number = int(digits.group(1)) if digits else None
    if number is None:
        raise OutlineError(f"无法从标题或文件名确定章号：{heading}")
    if fallback_number is not None and number != fallback_number:
        raise OutlineError(f"大纲标题的章号（第{number}章）与文件名对应的章号（第{fallback_number}章）不一致")

    fields: Dict[str, str] = {}
    sections: Dict[str, List[str]] = {}
    current: Optional[str] = None
    for line in lines[body_start:]:
        section = SECTION_RE.match(line)
        if section:
            current = section.group(1).strip()
            sections.setdefault(current, [])
            continue
        if current is None:
            field = FIELD_LINE_RE.match(line)
            if field and field.group(1) in FIELD_KEYS:
                fields[field.group(1)] = field.group(2)
        else:
            sections[current].append(line)

    beats: List[str] = []
    for line in sections.get("节拍", []):
        item = ITEM_LINE_RE.match(line)
        if item and item.group(1).strip():
            beats.append(item.group(1).strip())
    summary = "\n".join(sections.get("小结", [])).strip()
    if not beats:
        raise OutlineError(f"第 {number} 章大纲的「## 节拍」为空，主笔无从下笔")
    return ChapterOutline(
        number=number,
        title=title,
        fields=fields,
        beats=beats,
        summary=summary,
        raw=text,
        path=path,
    )
