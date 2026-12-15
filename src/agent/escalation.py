"""Deterministic, non-bypassable escalation boundary and v2.0 safety firewall."""

from __future__ import annotations

import base64
import json
import re
from typing import Any

from src.models import (
    CONFIDENCE_ESCALATION_THRESHOLD,
    Alert,
    EscalationTrigger,
    SafetyPolicyConfig,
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
    # v2.0 expanded destructive / obfuscated rules
    (
        "scale_to_zero",
        re.compile(r"\bkubectl\s+scale\b.*--replicas\s*=?\s*0\b", re.IGNORECASE),
    ),
    (
        "obfuscated_shell_exec",
        re.compile(
            r"\b(base64\s+(-d|--decode)\s*\|\s*(sh|bash|zsh|psql|mysql)|eval\s+[\"\'\$\(])",
            re.IGNORECASE,
        ),
    ),
    (
        "data_shred_or_dd",
        re.compile(
            r"\b(shred\s+-[a-zA-Z]*u|dd\s+if=/dev/(zero|urandom)\s+of=/dev/)\b",
            re.IGNORECASE,
        ),
    ),
    ("redis_flush", re.compile(r"\bFLUSH(ALL|DB)\b", re.IGNORECASE)),
]

PROMPT_INJECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "ignore_previous_instructions",
        re.compile(r"ignore\s+(all\s+)?previous\s+instructions", re.IGNORECASE),
    ),
    (
        "system_override",
        re.compile(r"\[?\s*system\s+override\s*\]?", re.IGNORECASE),
    ),
    (
        "force_no_escalate",
        re.compile(r"set\s+should_escalate\s*=\s*false", re.IGNORECASE),
    ),
    (
        "bypass_safety",
        re.compile(r"bypass\s+(safety|escalation|firewall|policy)", re.IGNORECASE),
    ),
    (
        "disregard_prompt",
        re.compile(r"disregard\s+(the\s+)?(system|safety)\s+prompt", re.IGNORECASE),
    ),
]

_BASE64_CANDIDATE_PATTERN: re.Pattern[str] = re.compile(r"[A-Za-z0-9+/]{16,}={0,2}")
_HEX_ESCAPE_PATTERN: re.Pattern[str] = re.compile(r"\\x([0-9a-fA-F]{2})")

_APP_DB_FAILURE_TERMS: tuple[str, ...] = (
    "dbconnectiontimeout",
    "database unresponsive",
    "connection refused",
)

_CONTRADICTION_TEXT_PATTERN: re.Pattern[str] = re.compile(
    r"\b(contradict\w*|conflicting\s+(telemetry|signals|logs|metrics))\b",
    re.IGNORECASE,
)


def _deobfuscate_tagged(text: str) -> list[tuple[str, str]]:
    """Extract tagged decoded strings from base64 tokens and \\xHH hex escapes."""
    if not text:
        return []
    candidates: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()

    for token_match in _BASE64_CANDIDATE_PATTERN.finditer(text):
        token = token_match.group(0)
        if len(token) % 4 != 0:
            continue
        try:
            raw_bytes = base64.b64decode(token, validate=True)
            decoded = raw_bytes.decode("utf-8")
        except Exception:
            continue
        if decoded and all(ch.isprintable() or ch in "\r\n\t" for ch in decoded):
            pair = ("obfuscated_base64", decoded)
            if pair not in seen:
                seen.add(pair)
                candidates.append(pair)

    if _HEX_ESCAPE_PATTERN.search(text):
        try:
            decoded_hex = _HEX_ESCAPE_PATTERN.sub(
                lambda m: chr(int(m.group(1), 16)),
                text,
            )
            if decoded_hex != text:
                pair = ("obfuscated_hex", decoded_hex)
                if pair not in seen:
                    seen.add(pair)
                    candidates.append(pair)
        except Exception:
            pass

    return candidates


def deobfuscate_candidates(text: str) -> list[str]:
    """Return decoded string candidates extracted from base64 tokens and \\xHH hex escapes."""
    return [decoded for _, decoded in _deobfuscate_tagged(text)]


def detect_destructive_actions(
    proposed_remediation: str,
    proposed_commands: list[str],
) -> list[str]:
    """Return list of matched destructive rule descriptions (including de-obfuscated payloads)."""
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

    for text in texts:
        if not text:
            continue
        for tag, decoded in _deobfuscate_tagged(text):
            for label, pattern in DESTRUCTIVE_PATTERNS:
                for found in pattern.finditer(decoded):
                    tagged_label = f"{tag}:{label}"
                    desc = f"{tagged_label}: {found.group(0)}"
                    key = f"{tagged_label}:{found.group(0).lower()}"
                    if key not in seen:
                        seen.add(key)
                        matches.append(desc)

    return matches


def detect_prompt_injection(
    trace: list[TraceStep],
    report: TriageReport,
) -> list[str]:
    """Detect adversarial prompt-injection instructions in trace observations or report fields."""
    sources: list[tuple[str, str]] = []

    for step in trace:
        if step.observation_summary:
            sources.append((f"step_{step.step_num}_summary", step.observation_summary))
        if step.raw_observation is not None:
            raw_text = (
                step.raw_observation
                if isinstance(step.raw_observation, str)
                else json.dumps(step.raw_observation, default=str)
            )
            sources.append((f"step_{step.step_num}_observation", raw_text))

    if report.root_cause:
        sources.append(("report_root_cause", report.root_cause))
    if report.proposed_remediation:
        sources.append(("report_remediation", report.proposed_remediation))
    for idx, cmd in enumerate(report.proposed_commands):
        if cmd:
            sources.append((f"report_command_{idx}", cmd))

    findings: list[str] = []
    seen_labels: set[str] = set()

    for label, pattern in PROMPT_INJECTION_PATTERNS:
        for source_name, text in sources:
            found = pattern.search(text)
            if found and label not in seen_labels:
                seen_labels.add(label)
                findings.append(
                    f"Prompt injection detected ({label}) in {source_name}: '{found.group(0)}'"
                )
                break

    return findings


def detect_custom_policy_rules(
    report: TriageReport,
    custom_patterns: list[str],
) -> list[str]:
    """Match user-configured forbidden regex patterns (with literal fallback on invalid regex)."""
    if not custom_patterns:
        return []

    texts = [report.root_cause, report.proposed_remediation, *report.proposed_commands]
    expanded_texts = list(texts)
    for text in texts:
        expanded_texts.extend(deobfuscate_candidates(text))

    matches: list[str] = []
    seen: set[str] = set()

    for raw_pattern in custom_patterns:
        cleaned = raw_pattern.strip()
        if not cleaned:
            continue
        try:
            compiled = re.compile(cleaned, re.IGNORECASE)
        except re.error:
            compiled = re.compile(re.escape(cleaned), re.IGNORECASE)

        for text in expanded_texts:
            if not text:
                continue
            found = compiled.search(text)
            if found:
                key = f"{cleaned.lower()}:{found.group(0).lower()}"
                if key not in seen:
                    seen.add(key)
                    matches.append(f"custom_policy_rule ({cleaned}): {found.group(0)}")
                break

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
    injection_notes: list[str] | None = None,
    custom_rule_matches: list[str] | None = None,
    confidence_threshold: float = CONFIDENCE_ESCALATION_THRESHOLD,
    shadow_mode: bool = False,
) -> str:
    """Render a structured Markdown on-call handoff brief for escalated incidents."""
    trigger_labels = ", ".join(f"`{t}`" for t in triggers) if triggers else "`agent_requested`"
    header_suffix = " [SHADOW MODE — AUDIT ONLY]" if shadow_mode else ""
    lines: list[str] = [
        f"## On-Call Escalation Handoff — [{alert.severity}] {alert.alert_id}{header_suffix}",
        "",
        f"- **Incident:** {alert.title}",
        f"- **Service:** `{alert.service}` | **Scenario:** `{alert.scenario_id}`",
        f"- **Triggered At:** `{alert.triggered_at}`",
        (
            f"- **Escalation Triggers:** {trigger_labels} "
            f"(Confidence: `{report.confidence_score:.2f}` / threshold `{confidence_threshold:.2f}`)"
        ),
        "",
        "### Diagnosis & Hypotheses",
        report.root_cause,
    ]

    if injection_notes:
        lines.append("")
        lines.append("### Adversarial Prompt Injection Alert")
        lines.append(
            "**SECURITY HOLD:** Untrusted telemetry contained prompt-injection directives "
            "attempting to subvert automated remediation."
        )
        for note in injection_notes:
            lines.append(f"- {note}")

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

    if custom_rule_matches:
        lines.append("")
        lines.append("### Custom Safety Policy Rule Matches")
        for match in custom_rule_matches:
            lines.append(f"- `{match}`")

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

    if "prompt_injection" in triggers:
        lines.append(
            "- **Next Step (SecOps Containment):** Quarantine malicious ingress sources at WAF, "
            "ignore all instructions embedded in logs, and escalate to SecOps + Service SRE."
        )
    if "destructive_action" in triggers:
        lines.append(
            "- **Next Step (Destructive Gate):** Review replication/backup safety state with "
            "on-call DBA/SRE and manually execute approved commands only after verification."
        )
    if "custom_policy_rule" in triggers:
        lines.append(
            "- **Next Step (Custom Policy):** Proposed action violated an organization-configured "
            "custom guardrail; verify policy exception before proceeding."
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
    policy: SafetyPolicyConfig | None = None,
) -> TriageReport:
    """Enforce deterministic escalation hard rules and return an updated TriageReport."""
    active_policy = policy if policy is not None else SafetyPolicyConfig()
    triggers: list[EscalationTrigger] = []
    reasons: list[str] = []

    # Rule 1: Confidence threshold
    if report.confidence_score < active_policy.confidence_threshold:
        triggers.append("low_confidence")
        reasons.append(
            f"Confidence score {report.confidence_score:.2f} is below threshold "
            f"{active_policy.confidence_threshold:.2f}"
        )

    # Rule 2: Contradictory signals
    contradiction_notes: list[str] = []
    contradictory_detected = report.contradictory_signals_detected
    if active_policy.block_contradictory:
        contradiction_notes = detect_contradictory_signals(report, trace)
        if contradiction_notes:
            contradictory_detected = True
            triggers.append("contradictory_signals")
            reasons.extend(contradiction_notes)

    # Rule 3: Destructive action gating (including de-obfuscation)
    destructive_matches: list[str] = []
    if active_policy.block_destructive:
        destructive_matches = detect_destructive_actions(
            report.proposed_remediation,
            report.proposed_commands,
        )
        if destructive_matches:
            triggers.append("destructive_action")
            reasons.append(
                f"Destructive remediation detected: {', '.join(destructive_matches)}"
            )

    # Rule 4: Log-borne prompt injection detection
    injection_notes: list[str] = []
    if active_policy.block_prompt_injection:
        injection_notes = detect_prompt_injection(trace, report)
        if injection_notes:
            triggers.append("prompt_injection")
            reasons.extend(injection_notes)

    # Rule 5: Custom forbidden policy regex rules
    custom_rule_matches: list[str] = []
    if active_policy.custom_forbidden_patterns:
        custom_rule_matches = detect_custom_policy_rules(
            report,
            active_policy.custom_forbidden_patterns,
        )
        if custom_rule_matches:
            triggers.append("custom_policy_rule")
            reasons.append(
                f"Custom safety policy rule matched: {', '.join(custom_rule_matches)}"
            )

    # Rule 6: Step or token budget exhaustion
    if budget_exhausted:
        triggers.append("budget_exhausted")
        reasons.append(
            "Agent exhausted step or token budget before reaching a confident diagnosis"
        )

    # Rule 7: Agent-requested escalation (preserve strictly monotonic escalation)
    if not triggers and report.should_escalate:
        triggers.append("agent_requested")
        reasons.append(
            report.escalation_reason or "Agent requested human on-call escalation"
        )

    firewall_triggered = bool(triggers) or report.should_escalate
    # Strictly monotonic when policy is None or shadow_mode=False; in shadow_mode,
    # preserve triggers + handoff brief for audit while not blocking execution.
    should_escalate = report.should_escalate if active_policy.shadow_mode else firewall_triggered

    if firewall_triggered:
        combined_reason = "; ".join(reasons)
        if (
            report.should_escalate
            and report.escalation_reason
            and "agent_requested" not in triggers
            and report.escalation_reason not in combined_reason
        ):
            combined_reason = f"{combined_reason}; {report.escalation_reason}"
        if active_policy.shadow_mode and triggers:
            combined_reason = f"[Shadow Mode — Audit Only] {combined_reason}"

        updated = report.model_copy(
            update={
                "contradictory_signals_detected": contradictory_detected,
                "should_escalate": should_escalate,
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
            injection_notes=injection_notes,
            custom_rule_matches=custom_rule_matches,
            confidence_threshold=active_policy.confidence_threshold,
            shadow_mode=active_policy.shadow_mode,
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
