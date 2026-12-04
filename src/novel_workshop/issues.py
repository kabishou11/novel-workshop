"""问题条目：攻防回路里各角色对草稿提出的发现。"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, Iterable, List

BLOCKING = "blocking"
WARNING = "warning"
INFO = "info"
SEVERITIES = (BLOCKING, WARNING, INFO)
SEVERITY_LABELS = {BLOCKING: "阻断", WARNING: "提醒", INFO: "备注"}


@dataclass
class Issue:
    """一条问题。

    ``severity`` 取 ``blocking``（阻断：裁决必须打回或带去人工确认）、
    ``warning``（提醒：随稿进入待审，由作者决定）、``info``（备注）。
    ``data`` 放给程序用的载荷，例如禁忌词本身，便于主笔按条修订。
    """

    category: str
    severity: str
    message: str
    source: str = ""
    evidence: str = ""
    suggestion: str = ""
    data: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.severity not in SEVERITIES:
            raise ValueError(f"未知严重度：{self.severity}")

    @property
    def is_blocking(self) -> bool:
        return self.severity == BLOCKING

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Issue":
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in data.items() if k in known})

    def format(self) -> str:
        head = f"[{SEVERITY_LABELS[self.severity]}] {self.category}"
        if self.source:
            head += f"（{self.source}）"
        text = f"{head}：{self.message}"
        if self.evidence:
            text += f"｜证据：{self.evidence}"
        if self.suggestion:
            text += f"｜建议：{self.suggestion}"
        return text


def blocking(issues: Iterable[Issue]) -> List[Issue]:
    return [i for i in issues if i.severity == BLOCKING]


def non_blocking(issues: Iterable[Issue]) -> List[Issue]:
    return [i for i in issues if i.severity != BLOCKING]


def format_all(issues: Iterable[Issue], indent: str = "  ") -> List[str]:
    return [f"{indent}- {i.format()}" for i in issues]
