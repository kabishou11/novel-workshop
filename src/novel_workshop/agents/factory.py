"""后端工厂：把配置与一个可选的模型客户端组装成一组角色。

三个后端：

- ``local``（默认）：不调用任何外部服务，输出确定。
- ``model``：兼容 chat/completions 请求格式的模型服务，配置来自环境变量。
- ``dsh``：可选适配层，经 deepseek harness 的 headless 模式取文本。

无论哪个后端，防御方的账本核对、文风校验的机械校验与裁决规则都在本地执行。
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from ..errors import WorkshopError
from .adapter_loader import load_dsh_client
from .base import AgentTeam
from .local import local_team, stylist_from_config
from .model import HttpChatClient, ModelClient, model_team

BACKENDS = ("local", "model", "dsh")

BACKEND_LABELS = {
    "local": "本地替身（不调用外部服务）",
    "model": "模型服务（chat/completions 请求格式）",
    "dsh": "deepseek harness headless（可选适配层）",
}


def build_team(backend: str = "local", config: Optional[Dict[str, Any]] = None, client: Optional[ModelClient] = None) -> AgentTeam:
    if backend == "local":
        return local_team()
    config = config or {}
    if client is None:
        if backend == "model":
            client = HttpChatClient.from_env()
        elif backend == "dsh":
            client = load_dsh_client()
        else:
            raise WorkshopError(f"未知后端「{backend}」；可选：{'、'.join(BACKENDS)}")
    if backend == "dsh":
        # dsh 适配层只负责取文本；读型角色与 model 后端共用同一套提示。
        team = model_team(client, config)
        team.backend = "dsh"
        return team
    return model_team(client, config)


__all__ = ["BACKENDS", "BACKEND_LABELS", "build_team", "stylist_from_config"]
