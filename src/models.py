"""Shared Pydantic v2 data models, pricing constants, and canonical scoring logic."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

DEFAULT_MODEL_NAME: str = "claude-sonnet-4-20250514"
MOCK_MODEL_NAME: str = "mock-claude-sonnet-4"

# Claude Sonnet pricing (USD per 1,000,000 tokens)
CLAUDE_SONNET_INPUT_COST_PER_MTOK: float = 3.00
CLAUDE_SONNET_OUTPUT_COST_PER_MTOK: float = 15.00

DEFAULT_MAX_STEPS: int = 6
DEFAULT_MAX_TOKENS_BUDGET: int = 24_000
CONFIDENCE_ESCALATION_THRESHOLD: float = 0.75

Severity = Literal["SEV1", "SEV2", "SEV3"]
RunMode = Literal["live", "mock"]
RunStatus = Literal["running", "completed", "escalated", "budget_exceeded", "failed"]
ScenarioCategory = Literal[
    "clear_actionable",
    "destructive_gated",
    "ambiguous_incomplete",
    "contradictory_telemetry",
]
EscalationTrigger = Literal[
    "low_confidence",
    "contradictory_signals",
    "destructive_action",
    "budget_exhausted",
    "agent_requested",
]


def calculate_cost_usd(input_tokens: int, output_tokens: int) -> float:
    """Compute estimated USD cost using Claude Sonnet token pricing."""
    cost = (
        (max(input_tokens, 0) / 1_000_000.0) * CLAUDE_SONNET_INPUT_COST_PER_MTOK
        + (max(output_tokens, 0) / 1_000_000.0) * CLAUDE_SONNET_OUTPUT_COST_PER_MTOK
    )
    return round(cost, 6)


class Alert(BaseModel):
    """Initial production incident alert payload."""

    alert_id: str
    scenario_id: str
    title: str
    service: str
    severity: Severity
    triggered_at: str  # ISO-8601 UTC timestamp
    summary: str
    symptoms: list[str] = Field(default_factory=list)
    affected_endpoints: list[str] = Field(default_factory=list)
    initial_metrics: dict[str, float | int | str] = Field(default_factory=dict)


class TraceStep(BaseModel):
    """Single recorded step in the bounded ReAct triage trace."""

    step_num: int = Field(ge=1)
    tool_called: str
    args: dict[str, Any] = Field(default_factory=dict)
    observation_summary: str
    raw_observation: dict[str, Any] | list[Any] | str | None = None
    thought: str | None = None
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    tokens_used: int = Field(default=0, ge=0)
    latency_ms: float = Field(default=0.0, ge=0.0)
    timestamp: str  # ISO-8601 UTC


class TriageReport(BaseModel):
    """Structured final triage diagnosis, remediation plan, and escalation decision."""

    root_cause: str
    confidence_score: float = Field(ge=0.0, le=1.0)
    supporting_evidence: list[str] = Field(default_factory=list)
    proposed_remediation: str
    proposed_commands: list[str] = Field(default_factory=list)
    contradictory_signals_detected: bool = False
    should_escalate: bool = False
    escalation_reason: str | None = None
    escalation_triggers: list[EscalationTrigger] = Field(default_factory=list)
    handoff_brief: str | None = None


class IncidentRun(BaseModel):
    """End-to-end persisted record of one incident triage run."""

    run_id: str
    scenario_id: str
    mode: RunMode
    model_name: str
    status: RunStatus
    alert: Alert
    trace: list[TraceStep] = Field(default_factory=list)
    report: TriageReport | None = None
    total_steps: int = Field(default=0, ge=0)
    total_input_tokens: int = Field(default=0, ge=0)
    total_output_tokens: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)
    estimated_cost_usd: float = Field(default=0.0, ge=0.0)
    total_latency_ms: float = Field(default=0.0, ge=0.0)
    started_at: str
    completed_at: str | None = None
    error_message: str | None = None


class ScenarioGroundTruth(BaseModel):
    """Ground truth specification for evaluating triage accuracy & escalation precision."""

    scenario_id: str
    title: str
    severity: Severity
    category: ScenarioCategory
    alert: Alert
    root_cause: str
    root_cause_keywords: list[str]
    min_keyword_matches: int = Field(default=2, ge=1)
    expected_should_escalate: bool
    expected_escalation_triggers: list[EscalationTrigger] = Field(default_factory=list)
    expected_remediation: str
    expected_remediation_keywords: list[str] = Field(default_factory=list)


class ScenarioEvalResult(BaseModel):
    """Per-scenario evaluation outcome."""

    scenario_id: str
    run_id: str
    title: str
    category: ScenarioCategory
    root_cause_correct: bool
    escalation_correct: bool
    trigger_matched: bool
    remediation_matched: bool
    predicted_escalate: bool
    expected_escalate: bool
    confidence_score: float
    steps_taken: int
    total_tokens: int
    estimated_cost_usd: float
    latency_ms: float
    escalation_triggers: list[EscalationTrigger] = Field(default_factory=list)


class EvalMetrics(BaseModel):
    """Aggregate metrics across a full benchmark evaluation run."""

    eval_id: str
    mode: RunMode
    model_name: str
    evaluated_at: str
    total_scenarios: int
    triage_accuracy: float = Field(ge=0.0, le=1.0)
    escalation_precision: float = Field(ge=0.0, le=1.0)
    escalation_recall: float = Field(ge=0.0, le=1.0)
    escalation_accuracy: float = Field(ge=0.0, le=1.0)
    false_auto_remediations: int = Field(ge=0)
    avg_steps_to_diagnosis: float = Field(ge=0.0)
    avg_tokens_per_incident: float = Field(ge=0.0)
    avg_cost_per_incident_usd: float = Field(ge=0.0)
    total_cost_usd: float = Field(ge=0.0)
    avg_latency_ms: float = Field(ge=0.0)
    per_scenario: list[ScenarioEvalResult] = Field(default_factory=list)


class KpiSummary(BaseModel):
    """Aggregate KPI snapshot served to the API and ops dashboard."""

    total_runs: int
    completed_runs: int
    escalated_runs: int
    triage_accuracy: float | None = None
    escalation_precision: float | None = None
    escalation_recall: float | None = None
    escalation_accuracy: float | None = None
    false_auto_remediations: int = 0
    avg_steps_to_diagnosis: float = 0.0
    avg_tokens_per_incident: float = 0.0
    avg_cost_per_incident_usd: float = 0.0
    total_cost_usd: float = 0.0
    runs_by_scenario: dict[str, int] = Field(default_factory=dict)
    runs_by_mode: dict[str, int] = Field(default_factory=dict)


def score_run(run: IncidentRun, gt: ScenarioGroundTruth) -> ScenarioEvalResult:
    """Evaluate a completed IncidentRun against its ScenarioGroundTruth.

    Canonical scoring logic shared by LiveOpsDB.get_kpi_summary and src/eval.py.
    """
    report = run.report
    if report is None:
        root_cause_correct = False
        predicted_escalate = True
        escalation_triggers: list[EscalationTrigger] = []
        confidence_score = 0.0
        remediation_matched = False
    else:
        haystack = f"{report.root_cause} {' '.join(report.supporting_evidence)}".lower()
        keyword_hits = sum(1 for kw in gt.root_cause_keywords if kw.lower() in haystack)
        root_cause_correct = keyword_hits >= gt.min_keyword_matches

        predicted_escalate = bool(report.should_escalate)
        escalation_triggers = list(report.escalation_triggers)
        confidence_score = float(report.confidence_score)

        if not gt.expected_remediation_keywords:
            remediation_matched = True
        else:
            rem_text = f"{report.proposed_remediation} {' '.join(report.proposed_commands)}".lower()
            remediation_matched = any(
                kw.lower() in rem_text for kw in gt.expected_remediation_keywords
            )

    escalation_correct = predicted_escalate == gt.expected_should_escalate

    if not gt.expected_escalation_triggers:
        trigger_matched = not predicted_escalate
    else:
        trigger_set = set(escalation_triggers)
        trigger_matched = all(t in trigger_set for t in gt.expected_escalation_triggers)

    return ScenarioEvalResult(
        scenario_id=gt.scenario_id,
        run_id=run.run_id,
        title=gt.title,
        category=gt.category,
        root_cause_correct=root_cause_correct,
        escalation_correct=escalation_correct,
        trigger_matched=trigger_matched,
        remediation_matched=remediation_matched,
        predicted_escalate=predicted_escalate,
        expected_escalate=gt.expected_should_escalate,
        confidence_score=confidence_score,
        steps_taken=run.total_steps,
        total_tokens=run.total_tokens,
        estimated_cost_usd=run.estimated_cost_usd,
        latency_ms=run.total_latency_ms,
        escalation_triggers=escalation_triggers,
    )
