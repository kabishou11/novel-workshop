"""数字事实核对：正文里出现的数量表达，应当先在章节大纲里登记，再动笔。

这是提示性检查。中文数量表达千变万化，规则只能抓到「数词 + 单位」的形态，
也会漏掉不带动词的概数；所以默认只记提醒，是否改成阻断由作者在 ``book.json`` 里决定。
"""

from __future__ import annotations

import re
from typing import Iterable, List, Pattern, Sequence, Tuple

CN_DIGITS = "零〇一二两三四五六七八九十百千万亿壹贰叁肆伍陆柒捌玖拾佰仟"
#: 跟在数词后面、值得核对的数量单位。每个字是一个单位。
DEFAULT_UNITS = (
    "文钱两银枚颗粒里丈尺寸斤克吨年月日时辰岁人名个只头匹张把条艘座间层楼道次回遍"
    "招式剑刀斗升阵关重品阶级境代世辈甲乘倍成分秒刻旬周夜晚天"
)

#: 常见的非事实性数量说法，命中也不报。
DEFAULT_STOP_PHRASES = (
    "一时", "一刻", "一天", "一夜", "一晚", "一分", "一秒", "一个", "一道", "一名", "一人",
    "一代", "一世", "一招", "一式", "一剑", "一刀", "一成", "一行", "一张", "一条", "一把",
    "一头", "一只", "十分", "万分",
)

_PATTERN_CACHE: dict = {}


#: 序数：第、初、头之后的一串数字。序数不是数量事实，抽取前整体抹掉。
ORDINAL_RE = re.compile(rf"[第初头]\s*[{CN_DIGITS}0-9]+")
ORDINAL_MASK = "第□"


def build_pattern(units: str = DEFAULT_UNITS) -> Pattern[str]:
    """「数词 + 单位」的正则。"""
    if units not in _PATTERN_CACHE:
        _PATTERN_CACHE[units] = re.compile(rf"[{CN_DIGITS}0-9][{CN_DIGITS}0-9.]*[{units}]")
    return _PATTERN_CACHE[units]


def int_to_cn(value: int) -> str:
    """一万以内的整数转中文数词，用于把阿拉伯数字写法与登记的中文写法对上。"""
    digits = "零一二三四五六七八九"
    if value < 0:
        return "负" + int_to_cn(-value)
    if value < 10:
        return digits[value]
    if value < 20:
        return "十" + (digits[value % 10] if value % 10 else "")
    if value < 100:
        return digits[value // 10] + "十" + (digits[value % 10] if value % 10 else "")
    if value < 1000:
        hundreds, rest = divmod(value, 100)
        if rest == 0:
            return digits[hundreds] + "百"
        if rest < 10:
            return digits[hundreds] + "百零" + digits[rest]
        return digits[hundreds] + "百一" + int_to_cn(rest)
    if value < 10000:
        thousands, rest = divmod(value, 1000)
        if rest == 0:
            return digits[thousands] + "千"
        if rest < 10:
            return digits[thousands] + "千零" + digits[rest]
        if rest < 100:
            return digits[thousands] + "千零一" + int_to_cn(rest)
        return digits[thousands] + "千" + int_to_cn(rest)
    return str(value)


def normalize_number(expression: str, units: str = DEFAULT_UNITS) -> str:
    """把 ``12里`` 这样的写法归一成 ``十二里``；中文写法原样返回。"""
    match = re.fullmatch(rf"([0-9]+(?:\.[0-9]+)?)([{units}])", expression)
    if not match:
        return expression
    value = float(match.group(1))
    if not value.is_integer():
        return expression
    return int_to_cn(int(value)) + match.group(2)


def extract_number_expressions(
    text: str,
    units: str = DEFAULT_UNITS,
    stop: Sequence[str] = DEFAULT_STOP_PHRASES,
) -> List[str]:
    """按首次出现顺序去重，返回正文里的数量表达。"""
    found: List[str] = []
    masked = ORDINAL_RE.sub(ORDINAL_MASK, text)  # 第三日、第十二个、头七年都不算数量
    for match in build_pattern(units).finditer(masked):
        expression = normalize_number(match.group(0), units)
        if expression in stop:
            continue
        if expression not in found:
            found.append(expression)
    return found


def unregistered_numbers(
    text: str,
    registered: Iterable[str],
    units: str = DEFAULT_UNITS,
    stop: Sequence[str] = DEFAULT_STOP_PHRASES,
) -> Tuple[List[str], List[str]]:
    """返回 ``(已登记, 未登记)``。

    一个数量表达只要是某条登记事实的子串，就算已登记：
    正文写「三文」，大纲登记「三文钱」，对得上。
    """
    allowed = [normalize_number(str(item).strip(), units) for item in registered if str(item).strip()]
    known: List[str] = []
    unknown: List[str] = []
    for expression in extract_number_expressions(text, units, stop):
        if any(expression in item for item in allowed):
            if expression not in known:
                known.append(expression)
        elif expression not in unknown:
            unknown.append(expression)
    return known, unknown
