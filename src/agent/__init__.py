"""Agent core and deterministic escalation safety policy package."""

from src.agent.escalation import (
    DESTRUCTIVE_PATTERNS,
    apply_escalation_policy,
    detect_contradictory_signals,
    detect_destructive_actions,
    generate_handoff_brief,
)
from src.agent.triage_agent import (
    AgentBackend,
    AnthropicBackend,
    BackendTurnResponse,
    MockScriptedBackend,
    ToolCallRequest,
    TriageAgent,
)

__all__ = [
    "DESTRUCTIVE_PATTERNS",
    "detect_destructive_actions",
    "detect_contradictory_signals",
    "generate_handoff_brief",
    "apply_escalation_policy",
    "ToolCallRequest",
    "BackendTurnResponse",
    "AgentBackend",
    "AnthropicBackend",
    "MockScriptedBackend",
    "TriageAgent",
]
