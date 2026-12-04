"""可选适配层的装载入口：deepseek harness（dsh）的 headless 子进程后端。

适配层的代码不在核心包里，而在仓库的 ``adapters/deepseek_harness/`` 下。
只有显式选择 ``--backend dsh`` 时才会去装载它；装载失败只影响这一个后端，
本地后端与 ``--backend model`` 都不受影响。
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

from ..errors import BackendError
from ..resources import adapters_dir

ADAPTER_DIRNAME = "deepseek_harness"
ADAPTER_ENTRY = "dsh_client.py"
ADAPTER_CLASS = "DshHeadlessClient"


def adapter_path() -> Path:
    return adapters_dir() / ADAPTER_DIRNAME / ADAPTER_ENTRY


def load_dsh_client() -> Any:
    """装载并实例化适配层。找不到文件、文件有错，都只报这一处。"""
    path = adapter_path()
    if not path.is_file():
        raise BackendError(
            "本安装没有附带 dsh 适配层（adapters/deepseek_harness/dsh_client.py）。"
            "核心与命令行不需要它：默认后端是 local。"
        )
    spec = importlib.util.spec_from_file_location("novel_workshop_adapter_deepseek_harness", path)
    if spec is None or spec.loader is None:  # pragma: no cover - 取决于解释器
        raise BackendError(f"无法装载适配层：{path}")
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except Exception as exc:  # noqa: BLE001 - 适配层的任何导入错误都归为后端错误
        raise BackendError(f"dsh 适配层装载失败：{exc}") from None
    factory = getattr(module, ADAPTER_CLASS, None)
    if factory is None:
        raise BackendError(f"dsh 适配层里没有 {ADAPTER_CLASS}")
    try:
        return factory()
    except Exception as exc:  # noqa: BLE001
        raise BackendError(f"dsh 适配层初始化失败：{exc}") from None
