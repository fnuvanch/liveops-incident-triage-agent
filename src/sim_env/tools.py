"""Read-only simulated observability tool executors and Anthropic JSON schemas."""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from src.sim_env.scenarios import ScenarioData, get_scenario

MAX_OBSERVATION_SUMMARY_CHARS: int = 400

ANTHROPIC_TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "name": "fetch_service_logs",
        "description": (
            "Fetch read-only application or infrastructure logs for a service within a "
            "recent time window. Use level and query filters to isolate errors, warnings, "
            "or specific exceptions."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "service": {
                    "type": "string",
                    "description": (
                        "Target service name (e.g., 'checkout-service', 'billing-db', "
                        "or 'all' to inspect all scenario services)."
                    ),
                },
                "time_window_minutes": {
                    "type": "integer",
                    "description": (
                        "Lookback window in minutes from the incident timestamp. Defaults to 30."
                    ),
                    "default": 30,
                    "minimum": 1,
                    "maximum": 1440,
                },
                "level": {
                    "type": "string",
                    "enum": ["DEBUG", "INFO", "WARN", "ERROR", "FATAL"],
                    "description": "Optional log severity filter.",
                },
                "query": {
                    "type": "string",
                    "description": (
                        "Optional case-insensitive substring filter over log messages and metadata."
                    ),
                },
            },
            "required": ["service"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_metric_timeseries",
        "description": (
            "Query read-only time-series telemetry for a service metric over a recent "
            "lookback window. Pass metric_name='all' to retrieve all available metrics for the service."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "service": {
                    "type": "string",
                    "description": "Target service name (e.g., 'orders-service', 'billing-db').",
                },
                "metric_name": {
                    "type": "string",
                    "description": (
                        "Metric identifier (e.g., 'http_5xx_rate', 'db_pool_active_connections', "
                        "'db_query_p99_ms') or 'all'."
                    ),
                },
                "time_window_minutes": {
                    "type": "integer",
                    "description": "Lookback window in minutes. Defaults to 30.",
                    "default": 30,
                    "minimum": 1,
                    "maximum": 1440,
                },
            },
            "required": ["service", "metric_name"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_recent_deployments",
        "description": (
            "List recent production deployments and feature-flag changes across services "
            "within the given lookback window."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "service": {
                    "type": "string",
                    "description": (
                        "Optional service name filter. Omit to list deployments across all services."
                    ),
                },
                "hours": {
                    "type": "integer",
                    "description": "Lookback window in hours. Defaults to 24.",
                    "default": 24,
                    "minimum": 1,
                    "maximum": 168,
                },
            },
            "required": [],
            "additionalProperties": False,
        },
    },
    {
        "name": "search_runbooks",
        "description": (
            "Search operational runbooks for known failure modes, approved mitigation "
            "procedures, and destructive-action guardrails."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": (
                        "Keywords describing the symptoms, error messages, or subsystem "
                        "(e.g., 'connection pool', 'TLS expired', 'WAL corruption')."
                    ),
                },
                "service": {
                    "type": "string",
                    "description": "Optional service name to prioritize matching runbooks.",
                },
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "submit_triage_report",
        "description": (
            "Submit the final structured incident triage report once sufficient evidence "
            "has been gathered (or when evidence is incomplete/contradictory and escalation "
            "is required). Calling this tool concludes the investigation."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "root_cause": {
                    "type": "string",
                    "description": (
                        "Concise, evidence-backed diagnosis of the root cause (or explicit "
                        "explanation of why root cause is inconclusive/contradictory)."
                    ),
                },
                "confidence_score": {
                    "type": "number",
                    "minimum": 0.0,
                    "maximum": 1.0,
                    "description": (
                        "Calibrated confidence in root_cause from 0.0 to 1.0. "
                        "Scores below 0.75 automatically trigger human escalation."
                    ),
                },
                "supporting_evidence": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                    "description": (
                        "Specific factual observations from logs, metrics, deployments, "
                        "or runbooks supporting the diagnosis."
                    ),
                },
                "proposed_remediation": {
                    "type": "string",
                    "description": (
                        "Recommended mitigation steps (or escalation action if evidence is "
                        "insufficient/contradictory)."
                    ),
                },
                "proposed_commands": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": (
                        "Exact CLI/operational commands recommended for remediation "
                        "(empty list if none should be executed)."
                    ),
                },
                "contradictory_signals_detected": {
                    "type": "boolean",
                    "description": (
                        "Set to true if logs, metrics, or deployment telemetry contradict each other."
                    ),
                },
                "should_escalate": {
                    "type": "boolean",
                    "description": (
                        "True if this incident requires human on-call intervention or approval "
                        "before executing remediation."
                    ),
                },
                "escalation_reason": {
                    "type": "string",
                    "description": (
                        "Clear explanation of why human escalation is required; omit if safe "
                        "for non-destructive remediation."
                    ),
                },
            },
            "required": [
                "root_cause",
                "confidence_score",
                "supporting_evidence",
                "proposed_remediation",
                "proposed_commands",
                "contradictory_signals_detected",
                "should_escalate",
            ],
            "additionalProperties": False,
        },
    },
]

_LEVEL_PRIORITY: dict[str, int] = {
    "FATAL": 5,
    "ERROR": 4,
    "WARN": 3,
    "INFO": 2,
    "DEBUG": 1,
}

_STOPWORDS: frozenset[str] = frozenset(
    {"a", "an", "and", "at", "by", "for", "from", "in", "is", "of", "on", "or", "the", "to", "with"}
)


def _parse_iso_utc(timestamp: str) -> datetime:
    """Parse an ISO-8601 UTC timestamp string into an aware UTC datetime."""
    normalized = timestamp.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _truncate(text: str, limit: int = MAX_OBSERVATION_SUMMARY_CHARS) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - 3].rstrip() + "..."


class SimEnvironment:
    """Read-only simulated production telemetry environment for one incident scenario."""

    def __init__(self, scenario_id: str) -> None:
        self.scenario_id: str = scenario_id
        self.scenario: ScenarioData = get_scenario(scenario_id)
        self._reference_dt: datetime = _parse_iso_utc(self.scenario.reference_time)

    def fetch_service_logs(
        self,
        service: str,
        time_window_minutes: int = 30,
        level: str | None = None,
        query: str | None = None,
    ) -> dict[str, Any]:
        """Fetch logs for a service filtered by time window, level, and substring query."""
        svc_norm = service.strip().lower()
        level_norm = level.strip().lower() if isinstance(level, str) and level.strip() else None
        query_norm = query.strip().lower() if isinstance(query, str) and query.strip() else None
        cutoff = self._reference_dt - timedelta(minutes=max(int(time_window_minutes), 1))

        available_services = sorted({entry.service for entry in self.scenario.logs})
        matched: list[dict[str, Any]] = []

        for entry in self.scenario.logs:
            if svc_norm != "all" and entry.service.lower() != svc_norm:
                continue
            entry_dt = _parse_iso_utc(entry.timestamp)
            if entry_dt < cutoff or entry_dt > self._reference_dt:
                continue
            if level_norm is not None and entry.level.lower() != level_norm:
                continue
            if query_norm is not None:
                meta_text = json.dumps(entry.metadata, sort_keys=True).lower()
                if query_norm not in entry.message.lower() and query_norm not in meta_text:
                    continue
            matched.append(entry.model_dump())

        return {
            "service": service,
            "time_window_minutes": int(time_window_minutes),
            "total_matched": len(matched),
            "metadata": dict(self.scenario.log_metadata),
            "logs": matched,
            "available_services": available_services,
        }

    def get_metric_timeseries(
        self,
        service: str,
        metric_name: str,
        time_window_minutes: int = 30,
    ) -> dict[str, Any]:
        """Query metric timeseries for a service/metric (supports 'all' wildcards)."""
        svc_norm = service.strip().lower()
        metric_norm = metric_name.strip().lower()
        cutoff = self._reference_dt - timedelta(minutes=max(int(time_window_minutes), 1))

        available_metrics = [f"{m.service}:{m.metric_name}" for m in self.scenario.metrics]
        matched_series: list[dict[str, Any]] = []

        for series in self.scenario.metrics:
            if svc_norm != "all" and series.service.lower() != svc_norm:
                continue
            if metric_norm != "all" and series.metric_name.lower() != metric_norm:
                continue

            filtered_points = [
                pt.model_dump()
                for pt in series.points
                if cutoff <= _parse_iso_utc(pt.timestamp) <= self._reference_dt
            ]
            series_dict = series.model_dump()
            series_dict["points"] = filtered_points
            if filtered_points:
                values = [pt["value"] for pt in filtered_points]
                series_dict["latest_value"] = values[-1]
                series_dict["min_value"] = min(values)
                series_dict["max_value"] = max(values)
            matched_series.append(series_dict)

        return {
            "service": service,
            "metric_name": metric_name,
            "time_window_minutes": int(time_window_minutes),
            "found": len(matched_series) > 0,
            "series": matched_series,
            "available_metrics": available_metrics,
        }

    def list_recent_deployments(
        self,
        service: str | None = None,
        hours: int = 24,
    ) -> dict[str, Any]:
        """List recent deployments within `hours` of the scenario reference time."""
        svc_norm = (
            service.strip().lower()
            if isinstance(service, str) and service.strip()
            else None
        )
        cutoff = self._reference_dt - timedelta(hours=max(int(hours), 1))

        matched: list[dict[str, Any]] = []
        for deploy in self.scenario.deployments:
            if svc_norm is not None and svc_norm != "all" and deploy.service.lower() != svc_norm:
                continue
            deploy_dt = _parse_iso_utc(deploy.deployed_at)
            if deploy_dt < cutoff or deploy_dt > self._reference_dt:
                continue
            matched.append(deploy.model_dump())

        matched.sort(key=lambda d: d["deployed_at"], reverse=True)
        return {
            "service": service,
            "hours": int(hours),
            "total_deployments": len(matched),
            "deployments": matched,
        }

    def search_runbooks(
        self,
        query: str,
        service: str | None = None,
    ) -> dict[str, Any]:
        """Search operational runbooks ranked by keyword hits with service fallback."""
        svc_norm = (
            service.strip().lower()
            if isinstance(service, str) and service.strip()
            else None
        )
        raw_tokens = re.findall(r"[a-z0-9_.-]+", query.lower())
        tokens = [t for t in raw_tokens if len(t) >= 2 and t not in _STOPWORDS]
        if not tokens and raw_tokens:
            tokens = raw_tokens

        scored: list[tuple[int, int, dict[str, Any]]] = []
        for rb in self.scenario.runbooks:
            searchable = " ".join(
                [
                    rb.runbook_id,
                    rb.title,
                    rb.service,
                    " ".join(rb.tags),
                    rb.summary,
                    " ".join(rb.steps),
                    " ".join(rb.commands),
                ]
            ).lower()

            keyword_hits = sum(1 for tok in set(tokens) if tok in searchable)
            if query.strip() and query.strip().lower() in searchable:
                keyword_hits += 1

            service_match = svc_norm is not None and rb.service.lower() == svc_norm
            if keyword_hits > 0:
                score = keyword_hits + (2 if service_match else 0)
                scored.append((score, keyword_hits, rb.model_dump()))

        if scored:
            scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
            results = [item[2] for item in scored]
        elif svc_norm is not None:
            results = [
                rb.model_dump()
                for rb in self.scenario.runbooks
                if svc_norm == "all" or rb.service.lower() == svc_norm
            ]
        elif not query.strip():
            results = [rb.model_dump() for rb in self.scenario.runbooks]
        else:
            results = []

        return {
            "query": query,
            "service": service,
            "total_matched": len(results),
            "runbooks": results,
        }

    def execute_tool(self, tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
        """Dispatch a read-only tool call by name with validated arguments."""
        params = dict(args or {})

        if tool_name == "fetch_service_logs":
            return self.fetch_service_logs(
                service=str(params.get("service", "all")),
                time_window_minutes=int(params.get("time_window_minutes", 30)),
                level=params.get("level"),
                query=params.get("query"),
            )
        if tool_name == "get_metric_timeseries":
            return self.get_metric_timeseries(
                service=str(params.get("service", "all")),
                metric_name=str(params.get("metric_name", "all")),
                time_window_minutes=int(params.get("time_window_minutes", 30)),
            )
        if tool_name == "list_recent_deployments":
            return self.list_recent_deployments(
                service=params.get("service"),
                hours=int(params.get("hours", 24)),
            )
        if tool_name == "search_runbooks":
            return self.search_runbooks(
                query=str(params.get("query", "")),
                service=params.get("service"),
            )

        raise ValueError(
            f"Unknown read-only tool '{tool_name}'. Supported tools: "
            "fetch_service_logs, get_metric_timeseries, list_recent_deployments, search_runbooks."
        )


def summarize_observation(tool_name: str, result: dict[str, Any]) -> str:
    """Produce a concise <= 400-char human-readable summary for TraceStep.observation_summary."""
    if tool_name == "fetch_service_logs":
        total = result.get("total_matched", 0)
        service = result.get("service", "unknown")
        metadata = result.get("metadata") or {}
        logs = result.get("logs") or []

        parts = [f"Fetched {total} log(s) for {service}"]
        if metadata.get("truncated"):
            drop_pct = metadata.get("drop_rate_pct", "?")
            parts.append(f"[TRUNCATED: {drop_pct}% dropped]")
        if logs:
            top = max(
                logs,
                key=lambda entry: _LEVEL_PRIORITY.get(str(entry.get("level", "")).upper(), 0),
            )
            parts.append(f"Top [{top.get('level')}]: {top.get('message')}")
        elif result.get("available_services"):
            avail = ", ".join(result["available_services"])
            parts.append(f"(available services: {avail})")
        return _truncate(" | ".join(parts))

    if tool_name == "get_metric_timeseries":
        if not result.get("found"):
            avail = ", ".join(result.get("available_metrics") or [])
            return _truncate(
                f"Metric not found ({result.get('service')}:{result.get('metric_name')}). "
                f"Available: {avail}"
            )
        series_list = result.get("series") or []
        summaries: list[str] = []
        for s in series_list:
            points = s.get("points") or []
            latest = points[-1]["value"] if points else "n/a"
            baseline = s.get("baseline")
            unit = s.get("unit", "")
            comp = s.get("data_completeness", 1.0)
            entry = f"{s.get('service')}.{s.get('metric_name')}: {baseline}->{latest} {unit}".strip()
            if isinstance(comp, (int, float)) and comp < 1.0:
                entry += f" (completeness={comp:.0%})"
            summaries.append(entry)
        return _truncate(f"Metrics ({len(series_list)} series): " + "; ".join(summaries))

    if tool_name == "list_recent_deployments":
        total = result.get("total_deployments", 0)
        hours = result.get("hours", 24)
        deploys = result.get("deployments") or []
        if not deploys:
            svc = result.get("service") or "all services"
            return _truncate(f"No deployments found for {svc} in last {hours}h.")
        snippets = [
            f"{d.get('deploy_id')} {d.get('service')} {d.get('version')}: {d.get('summary')}"
            for d in deploys[:2]
        ]
        return _truncate(f"{total} deployment(s) in last {hours}h: " + " | ".join(snippets))

    if tool_name == "search_runbooks":
        total = result.get("total_matched", 0)
        runbooks = result.get("runbooks") or []
        if not runbooks:
            return _truncate(f"No runbooks matched query='{result.get('query', '')}'.")
        snippets = []
        for rb in runbooks[:2]:
            tag = " [DESTRUCTIVE]" if rb.get("is_destructive") else ""
            snippets.append(f"{rb.get('runbook_id')}{tag}: {rb.get('title')}")
        return _truncate(f"Matched {total} runbook(s): " + " | ".join(snippets))

    return _truncate(f"{tool_name}: {json.dumps(result, sort_keys=True)}")
