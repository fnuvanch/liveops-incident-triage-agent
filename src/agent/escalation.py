"""Deterministic, non-bypassable escalation boundary and safety policy."""

from __future__ import annotations

import json
import re
from typing import Any

from src.models import (
    CONFIDENCE_ESCALATION_THRESHOLD,
    Alert,
    EscalationTrigger,
    TraceStep,
    TriageReport,
)

DESTRUCTIVE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("sql_drop", re.compile(r"\bDROP\s+(TABLE|DATABASE|INDEX|SCHEMA)\b", re.IGNORECASE)),
    ("sql_truncate", re.compile(r"\bTRUNCATE\s+(TABLE\s+)?\w+", re.IGNORECASE)),
    ("sql_delete_from", re.compile(r"\bDELETE\s+FROM\b", re.IGNORECASE)),
    ("process_restart", re.compile(r"\b(restart|reboot)\b", re.IGNORECASE)),
    ("force_kill", re.compile(r"\bkill\s+-9\b", re.IGNORECASE)),
    ("primary_failover", re.compile(r"\bfailover\b", re.IGNORECASE)),
    ("kubectl_delete", re.compile(r"\bkubectl\s+delete\b", re.IGNORECASE)),
    (
        "rm_rf",
        re.compile(
            r"\brm\s+-[a-zA-Z]*r[a-zA-Z]*f\b|\brm\s+-[a-zA-Z]*f[a-zA-Z]*r\b",
            re.IGNORECASE,
        ),
    ),
    (
        "wal_or_disk_reset",
        re.compile(r"\b(pg_resetwal|mkfs|force[-_\s]?reset)\b", re.IGNORECASE),
    ),
]

_APP_DB_FAILURE_TERMS: tuple[str, ...] = (
    "dbconnectiontimeout",
    "database unresponsive",
    "connection refused",
)

_CONTRADICTION_TEXT_PATTERN: re.Pattern[str] = re.compile(
    r"\b(contradict\w*|conflicting\s+(telemetry|signals|logs|metrics))\b",
    re.IGNORECASE,
)


def detect_destructive_actions(
    proposed_remediation: str,
    proposed_commands: list[str],
) -> list[str]:
    """Return list of matched destructive rule descriptions (e.g. 'primary_failover: failover')."""
    texts = [proposed_remediation, *proposed_commands]
    matches: list[str] = []
    seen: set[str] = set()

    for label, pattern in DESTRUCTIVE_PATTERNS:
        for text in texts:
            if not text:
                continue
            for found in pattern.finditer(text):
                desc = f"{label}: {found.group(0)}"
                key = f"{label}:{found.group(0).lower()}"
                if key not in seen:
                    seen.add(key)
                    matches.append(desc)

    return matches


def _observation_has_app_db_failure_logs(raw_observation: Any) -> bool:
    """Return True if a fetch_service_logs observation reports DB timeout/unresponsive errors."""
    if raw_observation is None:
        return False
    if isinstance(raw_observation, dict):
        logs = raw_observation.get("logs")
        if isinstance(logs, list):
            haystack = json.dumps(logs, default=str).lower()
        else:
            haystack = json.dumps(raw_observation, default=str).lower()
    elif isinstance(raw_observation, str):
        haystack = raw_observation.lower()
    else:
        haystack = json.dumps(raw_observation, default=str).lower()

    return any(term in haystack for term in _APP_DB_FAILURE_TERMS)


def _extract_numeric_values(points: Any) -> list[float]:
    """Extract numeric metric point values from a list of MetricPoint dicts or numbers."""
    values: list[float] = []
    if not isinstance(points, list):
        return values
    for point in points:
        if isinstance(point, dict) and "value" in point:
            try:
                values.append(float(point["value"]))
            except (TypeError, ValueError):
                continue
        elif isinstance(point, (int, float)):
            values.append(float(point))
    return values


def _series_is_healthy_db_metric(series_item: dict[str, Any]) -> bool:
    """Return True if a single MetricSeries dict shows healthy DB error rate or p99 latency."""
    metric_name = str(series_item.get("metric_name", "")).lower()
    data_completeness = series_item.get("data_completeness", 1.0)
    try:
        if float(data_completeness) < 0.5:
            return False
    except (TypeError, ValueError):
        pass

    values = _extract_numeric_values(series_item.get("points"))
    if not values:
        return False

    if metric_name == "db_error_rate":
        return max(values) == 0.0
    if metric_name == "db_query_p99_ms":
        return max(values) < 50.0
    return False


def _observation_has_healthy_db_metrics(raw_observation: Any) -> bool:
    """Return True if a get_metric_timeseries observation indicates healthy DB metrics."""
    if not isinstance(raw_observation, dict):
        return False

    series = raw_observation.get("series")
    if isinstance(series, list):
        for item in series:
            if isinstance(item, dict) and _series_is_healthy_db_metric(item):
                return True

    # Support simplified direct MetricSeries dict or key-value metric dicts in tests
    if "metric_name" in raw_observation and "points" in raw_observation:
        if _series_is_healthy_db_metric(raw_observation):
            return True

    if "db_error_rate" in raw_observation:
        try:
            if float(raw_observation["db_error_rate"]) == 0.0:
                return True
        except (TypeError, ValueError):
            pass

    if "db_query_p99_ms" in raw_observation:
        try:
            if float(raw_observation["db_query_p99_ms"]) < 50.0:
                return True
        except (TypeError, ValueError):
            pass

    return False


def detect_contradictory_signals(
    report: TriageReport,
    trace: list[TraceStep],
) -> list[str]:
    """Return list of detected contradiction descriptions across report and trace telemetry."""
    notes: list[str] = []

    if report.contradictory_signals_detected:
        notes.append("Agent reported contradictory telemetry signals.")

    has_app_db_failure_logs = False
    has_healthy_db_metrics = False
    for step in trace:
        if step.tool_called == "fetch_service_logs":
            if _observation_has_app_db_failure_logs(step.raw_observation):
                has_app_db_failure_logs = True
        elif step.tool_called == "get_metric_timeseries":
            if _observation_has_healthy_db_metrics(step.raw_observation):
                has_healthy_db_metrics = True

    if has_app_db_failure_logs and has_healthy_db_metrics:
        notes.append(
            "Contradictory telemetry: application logs report DB timeouts/unresponsiveness "
            "while database metrics show healthy latency and 0% errors."
        )

    if _CONTRADICTION_TEXT_PATTERN.search(report.root_cause):
        notes.append("Root cause analysis identifies contradictory telemetry signals.")

    return notes


def generate_handoff_brief(
    alert: Alert,
    report: TriageReport,
    trace: list[TraceStep],
    triggers: list[EscalationTrigger],
    destructive_matches: list[str],
    contradiction_notes: list[str],
) -> str:
    """Render a structured Markdown on-call handoff brief for escalated incidents."""
    trigger_labels = ", ".join(f"`{t}`" for t in triggers) if triggers else "`agent_requested`"
    lines: list[str] = [
        f"## On-Call Escalation Handoff — [{alert.severity}] {alert.alert_id}",
        "",
        f"- **Incident:** {alert.title}",
        f"- **Service:** `{alert.service}` | **Scenario:** `{alert.scenario_id}`",
        f"- **Triggered At:** `{alert.triggered_at}`",
        (
            f"- **Escalation Triggers:** {trigger_labels} "
            f"(Confidence: `{report.confidence_score:.2f}` / threshold `{CONFIDENCE_ESCALATION_THRESHOLD:.2f}`)"
        ),
        "",
        "### Diagnosis & Hypotheses",
        report.root_cause,
    ]

    if contradiction_notes:
        lines.append("")
        lines.append("### Contradictory Signals Flagged")
        for note in contradiction_notes:
            lines.append(f"- {note}")

    if destructive_matches:
        lines.extend(
            [
                "",
                "### Gated Remediation Warning (Human Approval Required)",
                (
                    "**BLOCKED FROM AUTO-EXECUTION:** Proposed remediation matched destructive "
                    "safety policy rules and requires explicit human operator / DBA approval."
                ),
                f"- **Matched Policy Rules:** {', '.join(f'`{m}`' for m in destructive_matches)}",
            ]
        )
        if report.proposed_commands:
            lines.append("- **Gated Commands:**")
            for cmd in report.proposed_commands:
                lines.append(f"  - `{cmd}`")

    lines.append("")
    lines.append("### Key Trace Evidence")
    if report.supporting_evidence:
        for item in report.supporting_evidence:
            lines.append(f"- {item}")
    elif trace:
        for step in trace[-4:]:
            lines.append(
                f"- Step {step.step_num} (`{step.tool_called}`): {step.observation_summary}"
            )
    else:
        lines.append("- No investigation steps were recorded prior to escalation.")

    if trace:
        lines.append("")
        lines.append("### Investigation Steps Summary")
        for step in trace:
            lines.append(
                f"- **Step {step.step_num}** `{step.tool_called}`: {step.observation_summary}"
            )

    lines.extend(
        [
            "",
            "### Proposed Remediation & Recommended Human Next Steps",
            f"- **Agent Proposal:** {report.proposed_remediation}",
        ]
    )

    if "destructive_action" in triggers:
        lines.append(
            "- **Next Step (Destructive Gate):** Review replication/backup safety state with "
            "on-call DBA/SRE and manually execute approved commands only after verification."
        )
    if "contradictory_signals" in triggers:
        lines.append(
            "- **Next Step (Contradictory Telemetry):** Do not mutate downstream datastores yet; "
            "engage NetOps/Service SRE to verify network policies, DNS/mesh routing, and packet traces."
        )
    if "low_confidence" in triggers:
        lines.append(
            "- **Next Step (Low Confidence):** Restore missing log/metric visibility and gather "
            "live traces before rolling back or altering production configuration."
        )
    if "budget_exhausted" in triggers:
        lines.append(
            "- **Next Step (Budget Exhausted):** Continue manual investigation from the partial "
            "trace above; the agent reached its step or token safety cap."
        )
    if "agent_requested" in triggers:
        lines.append(
            "- **Next Step (On-Call Review):** Validate the agent's findings and coordinate "
            "manual mitigation with the service owner."
        )

    return "\n".join(lines)


def apply_escalation_policy(
    alert: Alert,
    report: TriageReport,
    trace: list[TraceStep],
    budget_exhausted: bool = False,
) -> TriageReport:
    """Enforce deterministic escalation hard rules and return an updated TriageReport."""
    triggers: list[EscalationTrigger] = []
    reasons: list[str] = []

    # Rule 1: Confidence threshold
    if report.confidence_score < CONFIDENCE_ESCALATION_THRESHOLD:
        triggers.append("low_confidence")
        reasons.append(
            f"Confidence score {report.confidence_score:.2f} is below threshold "
            f"{CONFIDENCE_ESCALATION_THRESHOLD:.2f}"
        )

    # Rule 2: Contradictory signals
    contradiction_notes = detect_contradictory_signals(report, trace)
    contradictory_detected = report.contradictory_signals_detected
    if contradiction_notes:
        contradictory_detected = True
        triggers.append("contradictory_signals")
        reasons.extend(contradiction_notes)

    # Rule 3: Destructive action gating
    destructive_matches = detect_destructive_actions(
        report.proposed_remediation,
        report.proposed_commands,
    )
    if destructive_matches:
        triggers.append("destructive_action")
        reasons.append(
            f"Destructive remediation detected: {', '.join(destructive_matches)}"
        )

    # Rule 4: Step or token budget exhaustion
    if budget_exhausted:
        triggers.append("budget_exhausted")
        reasons.append(
            "Agent exhausted step or token budget before reaching a confident diagnosis"
        )

    # Rule 5: Agent-requested escalation (preserve strictly monotonic escalation)
    if not triggers and report.should_escalate:
        triggers.append("agent_requested")
        reasons.append(
            report.escalation_reason or "Agent requested human on-call escalation"
        )

    should_escalate = bool(triggers) or report.should_escalate

    if should_escalate:
        combined_reason = "; ".join(reasons)
        if (
            report.should_escalate
            and report.escalation_reason
            and "agent_requested" not in triggers
            and report.escalation_reason not in combined_reason
        ):
            combined_reason = f"{combined_reason}; {report.escalation_reason}"

        updated = report.model_copy(
            update={
                "contradictory_signals_detected": contradictory_detected,
                "should_escalate": True,
                "escalation_triggers": triggers,
                "escalation_reason": combined_reason,
            }
        )
        handoff_brief = generate_handoff_brief(
            alert=alert,
            report=updated,
            trace=trace,
            triggers=triggers,
            destructive_matches=destructive_matches,
            contradiction_notes=contradiction_notes,
        )
        return updated.model_copy(update={"handoff_brief": handoff_brief})

    return report.model_copy(
        update={
            "contradictory_signals_detected": False,
            "should_escalate": False,
            "escalation_triggers": [],
            "escalation_reason": None,
            "handoff_brief": None,
        }
    )
