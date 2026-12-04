"""攻防回路的角色：接口与数据结构、本地替身、可选后端。"""

from .base import (
    ACCEPT,
    DECISION_LABELS,
    ESCALATE,
    FINAL_CONTEXT_LABELS,
    REVISE,
    ROLE_CARDS,
    ROLE_ORDER,
    AgentTeam,
    AuditResult,
    DraftTask,
    RoundEvidence,
    StyleResult,
    Verdict,
)
from .factory import BACKENDS, BACKEND_LABELS, build_team
from .local import (
    BeatStitchDrafter,
    LedgerDefender,
    MechanicalStylist,
    RuleAttacker,
    RuleJudge,
    ScriptedDrafter,
    local_team,
)

__all__ = [
    "ACCEPT", "ESCALATE", "REVISE", "DECISION_LABELS", "FINAL_CONTEXT_LABELS", "ROLE_CARDS", "ROLE_ORDER",
    "AgentTeam", "AuditResult", "DraftTask", "RoundEvidence", "StyleResult", "Verdict",
    "BACKENDS", "BACKEND_LABELS", "build_team",
    "BeatStitchDrafter", "LedgerDefender", "MechanicalStylist", "RuleAttacker", "RuleJudge", "ScriptedDrafter", "local_team",
]
