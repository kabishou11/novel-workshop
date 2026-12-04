"""可选适配层：把 deepseek harness（dsh）的 headless 模式当作取文本的后端。

边界
----
核心库与命令行不需要 dsh，也不导入任何 dsh 的包。只有显式选择 ``--backend dsh`` 时，
``novel_workshop.agents.adapter_loader`` 才会装载本文件。防御方的账本核对、文风校验的
机械校验与裁决规则照常在本地执行；dsh 只承担「读型」的部分：起草、找问题、对照规范审读。

依据与未验证之处
----------------
调用方式按 deepseek harness 公开仓库里的命令行帮助与 headless 说明编写
（标签 dsh-v0.2.3-alpha.3）：``dsh --profile headless --json``，任务从标准输入读入，
标准输出是逐行的 JSON 事件，以 ``final`` 事件收束；退出码 0 表示任务完成。

该版本的 headless 事件完整字段表未见公开，所以这里对输出做了容错：
以 ``type == "final"`` 的事件为准，文本取其 ``text`` 字段，取不到时退回拼接全部 ``text`` 事件。
本适配层只用桩程序测试过，没有在真实安装的 dsh 上运行过。上游声明预发布阶段会有不兼容变更。
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Dict, List, Optional

from novel_workshop.errors import BackendError

ADAPTER_VERSION = "0.1.0"
TARGET_RELEASE = "dsh-v0.2.3-alpha.3"


class DshHeadlessClient:
    """实现 ``novel_workshop.agents.model.ModelClient`` 协议：``complete(system, user) -> str``。"""

    name = "dsh headless"

    def __init__(
        self,
        executable: str = "dsh",
        profile: str = "headless",
        timeout: float = 600.0,
        cwd: Optional[Path] = None,
        extra_args: Optional[List[str]] = None,
    ):
        path = shutil.which(executable)
        if path is None and Path(executable).is_file():
            path = str(Path(executable).resolve())
        if path is None:
            raise BackendError(
                f"没有找到 dsh 可执行文件（{executable}）。核心与命令行不需要它："
                "默认后端是 local；要用这个后端，请先按 deepseek harness 的公开说明安装并配置 dsh。"
            )
        self.executable = path
        self.profile = profile
        self.timeout = timeout
        self.cwd = cwd
        self.extra_args = list(extra_args or [])

    def _command(self) -> List[str]:
        return [self.executable, "--profile", self.profile, "--json"] + self.extra_args

    def complete(self, system: str, user: str) -> str:
        # headless 模式只接收一段任务输入：把系统提示与用户输入合成一段，中间用分隔线隔开。
        prompt = f"{system.strip()}\n\n---\n\n{user.strip()}\n"
        command = self._command()
        try:
            finished = subprocess.run(
                command, input=prompt, capture_output=True, text=True,
                timeout=self.timeout, cwd=str(self.cwd) if self.cwd else None,
            )
        except subprocess.TimeoutExpired:
            raise BackendError(f"dsh 在 {int(self.timeout)} 秒内没有返回") from None
        except OSError as exc:
            raise BackendError(f"无法启动 dsh：{exc}") from None
        if finished.returncode != 0:
            raise BackendError(
                f"dsh 以退出码 {finished.returncode} 结束：{_tail(finished.stderr or finished.stdout)}"
            )
        return self._extract(finished.stdout)

    @staticmethod
    def _parse_events(stdout: str) -> List[Dict]:
        events: List[Dict] = []
        for line in stdout.splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(event, dict):
                events.append(event)
        return events

    @classmethod
    def _extract(cls, stdout: str) -> str:
        events = cls._parse_events(stdout)
        final = next((event for event in reversed(events) if event.get("type") == "final"), None)
        if final is not None:
            reason = final.get("reason")
            if isinstance(reason, dict):
                kind = reason.get("kind")
                if kind and kind != "completed":
                    raise BackendError(f"dsh 的任务没有正常完成（final.reason.kind = {kind}）")
            text = str(final.get("text") or "").strip()
            if text:
                return text
        streamed = "".join(str(event.get("text") or "") for event in events if event.get("type") == "text").strip()
        if streamed:
            return streamed
        if not events:
            plain = stdout.strip()
            if plain:
                return plain  # 没有 --json 事件时，按纯文本输出处理
        raise BackendError("dsh 没有返回可用的文本：输出里既没有 final 事件，也没有 text 事件")


def _tail(text: str, limit: int = 400) -> str:
    text = " ".join(text.split())
    return text[-limit:] if len(text) > limit else text
