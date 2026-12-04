"""本包可预期的错误。命令行把它们转成退出码 2 与一段中文说明。"""

from __future__ import annotations

from typing import Iterable, List


class WorkshopError(Exception):
    """所有可预期错误的基类。"""


class BookError(WorkshopError):
    """书目录或配置有问题。"""


class OutlineError(BookError):
    """章节大纲缺失或无法解析。"""


class PreflightError(WorkshopError):
    """写前清单未通过：大纲或账本里有「换一稿也解决不了」的问题。"""

    def __init__(self, issues: Iterable):
        from .issues import Issue

        self.issues: List[Issue] = list(issues)
        lines = ["写前清单未通过，请先修订大纲或账本："]
        lines.extend(f"  - {issue.format()}" for issue in self.issues)
        super().__init__("\n".join(lines))


class IllegalTransition(WorkshopError):
    """状态机拒绝的跳转。"""


class ConfirmationError(WorkshopError):
    """缺少作者确认，或确认语与章节不符。"""


class BackendError(WorkshopError):
    """可选后端不可用，或返回了无法使用的结果。"""
