"""账本：一组带「机器表」的 Markdown 文件。

每本账首先是给作者读、给作者改的 Markdown。工具只读写其中的机器表——
某个二级标题下紧跟的那张表；表格外的一切说明文字，工具都不碰。

机器表的规矩：

- 第一行是表头，第二行是分隔行，之后每行一条记录；
- 单元格里不要出现竖线与换行（工具写入时会替换成「／」与空格）；
- 「无」「（无）」「-」表示空。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple, Union

from .clock import now_stamp
from .errors import BookError

#: 账本键 -> (文件名, 中文名)。顺序即作者读账的顺序。
LEDGERS: Dict[str, Tuple[str, str]] = {
    "world": ("01-世界观与势力.md", "世界观与势力"),
    "power": ("02-体系与战力账.md", "体系与战力账"),
    "characters": ("03-人物志.md", "人物志"),
    "timeline": ("04-时间线.md", "时间线"),
    "foreshadows": ("05-伏笔账.md", "伏笔账"),
    "knowledge": ("06-读者已知与角色知识.md", "读者已知与角色知识"),
    "props": ("07-物件经济伤病.md", "物件经济伤病"),
    "style": ("08-文风审稿规范.md", "文风审稿规范"),
    "handoff": ("09-续写交接包.md", "续写交接包"),
    "summaries": ("10-逐章摘要与正文目录.md", "逐章摘要与正文目录"),
    "decisions": ("11-作者决策日志.md", "作者决策日志"),
}

#: 账本键 -> {表键: 表标题}
TABLES: Dict[str, Dict[str, str]] = {
    "world": {"势力": "势力登记", "地名": "地名登记"},
    "power": {"阶梯": "体系阶梯", "战力": "战力账"},
    "characters": {"人物": "人物登记"},
    "timeline": {"时间线": "时间线条目"},
    "foreshadows": {"伏笔": "伏笔账"},
    "knowledge": {"受限知识": "受限知识"},
    "props": {"物件": "关键物件", "伤病": "伤病", "资源": "资源"},
    "handoff": {"交接": "交接条目"},
    "summaries": {"目录": "章节目录"},
    "decisions": {"决策": "决策记录"},
}

HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*$")


@dataclass
class Table:
    heading: str
    columns: List[str]
    rows: List[Dict[str, str]] = field(default_factory=list)
    start: int = 0  # 表格块起始行（含）
    end: int = 0  # 表格块结束行（不含）

    def find(self, **keys: str) -> Optional[Dict[str, str]]:
        for row in self.rows:
            if all(row.get(k, "").strip() == v for k, v in keys.items()):
                return row
        return None


def clean_cell(value: str) -> str:
    return str(value).replace("|", "／").replace("\n", " ").strip()


def _split_cells(line: str) -> List[str]:
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|"):
        line = line[:-1]
    return [cell.strip() for cell in line.split("|")]


def _is_separator(cells: Sequence[str]) -> bool:
    return bool(cells) and all(re.fullmatch(r":?-{1,}:?", cell) for cell in cells if cell)


def render_table(table: Table) -> List[str]:
    lines = ["| " + " | ".join(table.columns) + " |", "|" + "---|" * len(table.columns)]
    for row in table.rows:
        lines.append("| " + " | ".join(clean_cell(row.get(col, "")) for col in table.columns) + " |")
    return lines


def find_table(text: str, heading: str) -> Optional[Table]:
    """找标题为 ``heading`` 的那一张表。同名标题出现多次时（例如书名与表名相同），取第一张能找到的表。"""
    lines = text.split("\n")
    for index, line in enumerate(lines):
        match = HEADING_RE.match(line)
        if not match or match.group(2) != heading:
            continue
        probe = index + 1
        while probe < len(lines) and not lines[probe].strip():
            probe += 1
        if probe >= len(lines) or not lines[probe].lstrip().startswith("|"):
            continue
        start = probe
        while probe < len(lines) and lines[probe].lstrip().startswith("|"):
            probe += 1
        block = lines[start:probe]
        if len(block) < 2 or not _is_separator(_split_cells(block[1])):
            continue
        columns = _split_cells(block[0])
        rows: List[Dict[str, str]] = []
        for row_line in block[2:]:
            cells = _split_cells(row_line)
            if not any(cells):
                continue
            rows.append({col: (cells[pos] if pos < len(cells) else "") for pos, col in enumerate(columns)})
        return Table(heading=heading, columns=columns, rows=rows, start=start, end=probe)
    return None


def read_section(text: str, heading: str) -> str:
    """某个标题之下、下一个同级或更高级标题之前的自由文字（不含表格行）。"""
    lines = text.split("\n")
    index = 0
    while index < len(lines):
        match = HEADING_RE.match(lines[index])
        if match and match.group(2) == heading:
            level = len(match.group(1))
            collected: List[str] = []
            for line in lines[index + 1:]:
                following = HEADING_RE.match(line)
                if following and len(following.group(1)) <= level:
                    break
                if not line.lstrip().startswith("|"):
                    collected.append(line)
            return "\n".join(collected).strip()
        index += 1
    return ""


def _update_table(path: Path, heading: str, mutate: Callable[[Table], None]) -> Table:
    if not path.exists():
        raise BookError(f"账本文件不存在：{path.name}")
    text = path.read_text(encoding="utf-8")
    table = find_table(text, heading)
    if table is None:
        raise BookError(f"{path.name} 里找不到机器表「{heading}」：标题之下需要紧跟一张表（表头行 + 分隔行）")
    mutate(table)
    lines = text.split("\n")
    lines[table.start:table.end] = render_table(table)
    path.write_text("\n".join(lines), encoding="utf-8")
    return table


def _normalize(table: Table, rows: Iterable[Dict[str, str]]) -> List[Dict[str, str]]:
    normalized: List[Dict[str, str]] = []
    for row in rows:
        unknown = [key for key in row if key not in table.columns]
        if unknown:
            raise BookError(f"表「{table.heading}」没有这些列：{'、'.join(unknown)}；现有列为：{'、'.join(table.columns)}")
        normalized.append({key: clean_cell(value) for key, value in row.items()})
    return normalized


def append_rows(path: Path, heading: str, rows: Iterable[Dict[str, str]]) -> Table:
    """在表末追加若干行。"""
    def mutate(table: Table) -> None:
        table.rows.extend(_normalize(table, rows))
    return _update_table(path, heading, mutate)


def upsert_rows(path: Path, heading: str, keys: Sequence[str], rows: Iterable[Dict[str, str]]) -> Table:
    """按 ``keys`` 列匹配：已有则只更新给出的列，没有则追加。"""

    def mutate(table: Table) -> None:
        for row in _normalize(table, rows):
            target = table.find(**{key: row[key] for key in keys})
            if target is None:
                missing = {col: "" for col in table.columns}
                missing.update(row)
                table.rows.append(missing)
            else:
                target.update(row)
    return _update_table(path, heading, mutate)


class LedgerSet:
    """一个书目录下的全部账本。"""

    def __init__(self, directory: Union[str, Path]):
        self.directory = Path(directory)

    def path(self, key: str) -> Path:
        return self.directory / LEDGERS[key][0]

    def text(self, key: str) -> str:
        path = self.path(key)
        return path.read_text(encoding="utf-8") if path.exists() else ""

    def exists(self, key: str) -> bool:
        return self.path(key).exists()

    def rows(self, ledger: str, table: str) -> List[Dict[str, str]]:
        return self.table(ledger, table).rows

    def table(self, ledger: str, table: str) -> Table:
        path = self.path(ledger)
        if not path.exists():
            raise BookError(f"缺少账本文件：{path.name}")
        if table not in TABLES.get(ledger, {}):
            raise BookError(f"账本「{ledger}」里没有名为「{table}」的机器表")
        found = find_table(self.text(ledger), TABLES[ledger][table])
        if found is None:
            raise BookError(f"{path.name} 里找不到机器表「{TABLES[ledger][table]}」")
        return found

    def section(self, ledger: str, heading: str) -> str:
        return read_section(self.text(ledger), heading)

    def append(self, ledger: str, table: str, rows: Iterable[Dict[str, str]]) -> Table:
        return append_rows(self.path(ledger), TABLES[ledger][table], rows)

    def upsert(self, ledger: str, table: str, keys: Sequence[str], rows: Iterable[Dict[str, str]]) -> Table:
        return upsert_rows(self.path(ledger), TABLES[ledger][table], keys, rows)

    def record_decision(self, chapter: Optional[int], decision: str, note: str = "") -> Table:
        """在作者决策日志里追加一行。工具只记「做了什么」，不替作者写「已同意」。"""
        return self.append(
            "decisions",
            "决策",
            [{"时间": now_stamp(), "章": "" if chapter is None else str(chapter), "决策": decision, "说明": note}],
        )
