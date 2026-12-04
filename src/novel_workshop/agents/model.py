"""可选后端：把「读型」的判断交给一个模型服务。

分工不变：防御方的账本核对、文风校验的机械校验、裁决的规则，仍然在本地逐轮执行；
模型只在它们之上补充需要读懂上下文才能提出的问题。

本模块只用标准库，不绑定任何具体厂商——服务接受常见的 chat/completions 请求格式即可。
它只在显式选择 ``--backend model`` 时才启用；默认的本地后端与全部默认测试都不需要网络或密钥。
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional, Protocol

from ..errors import BackendError
from ..issues import SEVERITIES, WARNING, Issue
from ..ledger import LedgerSet
from .base import ROLE_CARDS, AgentTeam, AuditResult, DraftTask, StyleResult
from .local import LedgerDefender, MechanicalStylist, RuleJudge, stylist_from_config

ENV_BASE_URL = "NOVEL_WORKSHOP_MODEL_BASE_URL"
ENV_API_KEY = "NOVEL_WORKSHOP_MODEL_API_KEY"
ENV_MODEL = "NOVEL_WORKSHOP_MODEL_NAME"

ATTACKER = "攻击方"
DEFENDER = "防御方"
STYLIST = "文风校验"


class ModelClient(Protocol):
    """最小接口：给一段系统提示与一段用户输入，返回一段文本。"""

    def complete(self, system: str, user: str) -> str: ...


class HttpChatClient:
    """通过 HTTP 调用兼容 chat/completions 请求格式的模型服务。"""

    def __init__(self, base_url: str, api_key: str, model: str, timeout: float = 120.0, temperature: float = 0.7):
        if not base_url.strip() or not model.strip():
            raise BackendError("模型后端需要服务地址与模型名")
        self.base_url = base_url.strip()
        self.api_key = api_key.strip()
        self.model = model.strip()
        self.timeout = timeout
        self.temperature = temperature

    @classmethod
    def from_env(cls) -> "HttpChatClient":
        base_url = os.environ.get(ENV_BASE_URL, "").strip()
        model = os.environ.get(ENV_MODEL, "").strip()
        missing = [name for name, value in ((ENV_BASE_URL, base_url), (ENV_MODEL, model)) if not value]
        if missing:
            raise BackendError(
                "未配置模型后端：缺少环境变量 " + "、".join(missing)
                + f"（另可用 {ENV_API_KEY} 提供密钥；不需要密钥的服务可以不设）"
            )
        return cls(base_url, os.environ.get(ENV_API_KEY, ""), model)

    def complete(self, system: str, user: str) -> str:
        url = self.base_url.rstrip("/") + "/chat/completions"
        payload = {
            "model": self.model,
            "stream": False,
            "temperature": self.temperature,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        request = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            raise BackendError(f"模型服务返回 HTTP {exc.code}（{exc.reason}）") from None
        except (urllib.error.URLError, OSError) as exc:
            raise BackendError(f"连不上模型服务：{getattr(exc, 'reason', exc)}") from None
        try:
            data = json.loads(raw)
            return str(data["choices"][0]["message"]["content"])
        except (ValueError, KeyError, IndexError, TypeError):
            raise BackendError("模型服务的响应不是预期的 chat/completions 结构（缺少 choices[0].message.content）") from None


# ---- 输出整理 ---------------------------------------------------------------

_FENCE_RE = re.compile(r"```[a-zA-Z0-9_-]*[ \t]*\r?\n(.*?)```", re.S)
_LEADING_TITLE_RE = re.compile(r"^\s*(?:#+\s*)?第\s*[0-9零一二两三四五六七八九十百千]+\s*章[^\n]*\n+", re.S)


def clean_prose(text: str) -> str:
    """去掉代码围栏、开头误带的章标题，以及多余的空行。"""
    text = text.strip()
    fenced = _FENCE_RE.findall(text)
    if fenced:
        text = "\n\n".join(part.strip() for part in fenced if part.strip())
    text = _LEADING_TITLE_RE.sub("", text.strip())
    return re.sub(r"\n{3,}", "\n\n", text).strip()


_JSON_OBJECT_RE = re.compile(r"\{.*\}", re.S)


def parse_issues(text: str, source: str) -> List[Issue]:
    """从 ``{"issues": [...]}`` 里读出问题清单；读不出就抛错，由调用方决定如何处置。"""
    stripped = _FENCE_RE.findall(text) or [text]
    match = _JSON_OBJECT_RE.search(stripped[0])
    if not match:
        raise BackendError(f"{source}的输出里没有 JSON 对象")
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError as exc:
        raise BackendError(f"{source}的输出不是合法的 JSON（{exc.msg}）") from None
    if not isinstance(data, dict) or not isinstance(data.get("issues"), list):
        raise BackendError(f"{source}的输出应为 {{\"issues\": [...]}}")
    issues: List[Issue] = []
    for item in data["issues"]:
        if not isinstance(item, dict):
            continue
        severity = item.get("severity", WARNING)
        issues.append(
            Issue(
                category=str(item.get("category", "其他"))[:20],
                severity=severity if severity in SEVERITIES else WARNING,
                message=(str(item.get("message", "")).strip() or "（未说明）")[:300],
                source=source,
                evidence=str(item.get("evidence", ""))[:200],
                suggestion=str(item.get("suggestion", ""))[:200],
            )
        )
    return issues


def _unparseable(source: str, exc: Exception) -> Issue:
    """读型判断没交出可解析的清单时，本轮按「没核对完」处理，不能悄悄算通过。"""
    return Issue("流程", "blocking", f"{source}没有交出可解析的问题清单：{exc}", source=source,
                 suggestion="下一轮重试；连续出现时请检查后端配置，或改用 --backend local")


_ISSUE_FORMAT = (
    "只输出一个 JSON 对象，不要输出别的："
    '{"issues": [{"category": "破绽|注水|设定矛盾|信息越权|节奏", '
    '"severity": "blocking|warning", "message": "问题是什么", "evidence": "原文片段", "suggestion": "怎么改"}]}。'
    "确有把握的硬伤才标 blocking；找不到问题时输出 {\"issues\": []}。不要改写正文。"
)


# ---- 读型角色 ---------------------------------------------------------------


class ModelDrafter:
    name = "模型主笔"

    def __init__(self, client: ModelClient):
        self.client = client

    def draft(self, task: DraftTask) -> str:
        card = ROLE_CARDS["drafter"]
        system = "\n".join(
            [
                f"你是「{card.name}」。{card.boundary}",
                "硬性要求：",
                "1. 只输出本章正文：不要章标题、不要解释、不要列表、不要代码围栏。",
                "2. 正文直接交给攻击方、防御方与文风校验审查；你无法看到他们的意见，除非随任务附上。",
                "3. 上下文里最后给出的「文风范例」与「上一章结尾原文」决定语感与衔接，动笔前最后读它们。",
            ]
        )
        return clean_prose(self.client.complete(system, task.render_context()))


class ModelAttacker:
    name = "模型攻击方"

    def __init__(self, client: ModelClient):
        self.client = client

    def attack(self, draft: str, task: DraftTask) -> List[Issue]:
        card = ROLE_CARDS["attacker"]
        system = f"你是「{card.name}」。{card.boundary}\n{_ISSUE_FORMAT}"
        user = f"{task.render_context()}\n\n## 待审的草稿\n{draft}"
        try:
            return parse_issues(self.client.complete(system, user), ATTACKER)
        except BackendError as exc:
            return [_unparseable(ATTACKER, exc)]


class ModelDefender:
    """账本的机械核对照常执行；模型只补充「谁凭什么知道」这类要读懂上下文的问题。"""

    name = "模型防御方（账本核对 + 阅读）"

    def __init__(self, client: ModelClient, mechanical: Optional[LedgerDefender] = None):
        self.client = client
        self.mechanical = mechanical or LedgerDefender()

    def defend(self, draft: str, task: DraftTask, ledgers: LedgerSet) -> AuditResult:
        result = self.mechanical.defend(draft, task, ledgers)
        card = ROLE_CARDS["defender"]
        system = f"你是「{card.name}」。{card.boundary}\n重点看：每个角色是否只按他已知、误信的事情行事；本章时间与上一章是否衔接；物件、伤病的状况是否与账本一致。\n{_ISSUE_FORMAT}"
        user = "\n\n".join(
            [
                ledgers.text("knowledge") or "（读者已知与角色知识账本为空）",
                ledgers.text("world"),
                task.outline.render(),
                f"## 待审的草稿\n{draft}",
            ]
        )
        try:
            result.issues.extend(parse_issues(self.client.complete(system, user), DEFENDER))
        except BackendError as exc:
            result.issues.append(_unparseable(DEFENDER, exc))
        return result


class ModelStylist:
    """机械校验照常执行；模型只对照文风审稿规范提节奏与用词的问题。"""

    name = "模型文风校验（机械校验 + 阅读）"

    def __init__(self, client: ModelClient, mechanical: MechanicalStylist):
        self.client = client
        self.mechanical = mechanical

    def review(self, draft: str, task: DraftTask) -> StyleResult:
        result = self.mechanical.review(draft, task)
        card = ROLE_CARDS["stylist"]
        system = f"你是「{card.name}」。在机械校验之外，对照文风审稿规范审读草稿，只就节奏、句子与用词提问题。\n{_ISSUE_FORMAT}"
        rules = task.style_rules or "（作者尚未写文风规范）"
        user = f"## 文风审稿规范\n{rules}\n\n## 待审的草稿\n{draft}"
        try:
            result.issues.extend(parse_issues(self.client.complete(system, user), STYLIST))
        except BackendError as exc:
            result.issues.append(_unparseable(STYLIST, exc))
        return result


def model_team(client: ModelClient, config: Dict[str, Any]) -> AgentTeam:
    return AgentTeam(
        backend="model",
        drafter=ModelDrafter(client),
        attacker=ModelAttacker(client),
        defender=ModelDefender(client),
        stylist=ModelStylist(client, stylist_from_config(config.get("checks", {}))),
        judge=RuleJudge(),
    )


def describe_client(client: Any) -> Dict[str, str]:
    return {"kind": type(client).__name__}
