"""定位随仓库分发的数据目录：templates/、skills/、examples/。

从源码运行时，它们在仓库根目录；安装为包之后，它们被打进包内的 ``data/``。
两处都会找，找不到时可以用环境变量 ``NOVEL_WORKSHOP_DATA_HOME`` 指定。
"""

from __future__ import annotations

import os
from pathlib import Path

from .errors import WorkshopError

_ENV = "NOVEL_WORKSHOP_DATA_HOME"

#: 命令行程序名（安装后的入口）。
PROGRAM_NAME = "novel-workshop"


def data_home() -> Path:
    candidates = []
    if os.environ.get(_ENV):
        candidates.append(Path(os.environ[_ENV]))
    package_dir = Path(__file__).resolve().parent
    candidates.append(package_dir / "data")
    candidates.extend(package_dir.parents)
    for candidate in candidates:
        if (candidate / "templates" / "book" / "book.json").is_file() and (candidate / "skills").is_dir():
            return candidate
    raise WorkshopError(
        "找不到模板与技能目录（templates/、skills/）。\n"
        f"如果是从别处导入的本包，请设置环境变量 {_ENV} 指向包含这两个目录的位置。"
    )


def template_dir() -> Path:
    return data_home() / "templates" / "book"


def skills_dir() -> Path:
    return data_home() / "skills"


def examples_dir() -> Path:
    return data_home() / "examples"


def adapters_dir() -> Path:
    return data_home() / "adapters"
