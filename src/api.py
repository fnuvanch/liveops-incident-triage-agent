"""FastAPI REST & SSE backend for LiveOps v2.0 Autonomous SRE War-Room & Safety Firewall."""

from __future__ import annotations

import json
import os
import queue
import threading
import uuid
from datetime import datetime, timezone
from typing import Any, Iterator, Literal

import httpx
from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from src.agent import artifacts as artifacts_module
from src.agent import escalation as escalation_module
from src.agent import war_room as war_room_module
from src.agent.triage_agent import TriageAgent
from src.db import LiveOpsDB
from src.eval import run_arena_evaluation, run_evaluation
from src.models import (
    CONFIDENCE_ESCALATION_THRESHOLD,
    DEFAULT_MAX_STEPS,
    DEFAULT_MAX_TOKENS_BUDGET,
    MODEL_CATALOG,
    ApprovalDecision,
    ApprovalStatus,
    ArenaBenchmarkResult,
    EvalMetrics,
    IncidentRun,
    KpiSummary,
    ModelProfileId,
    PolicyReplayResult,
    PostmortemDraft,
    RunMode,
    SafetyPolicyConfig,
    ScenarioGroundTruth,
    SlackCardPayload,
    WarRoomEvent,
    score_run,
)
from src.sim_env.scenarios import (
    SCENARIO_IDS,
    get_ground_truth_map,
    get_scenario,
    list_scenarios,
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


class TriageRunRequest(BaseModel):
    scenario_id: str
    mode: RunMode = "mock"
    max_steps: int = Field(default=DEFAULT_MAX_STEPS, ge=1, le=12)
    max_tokens_budget: int = Field(default=DEFAULT_MAX_TOKENS_BUDGET, ge=500, le=200_000)


class EvalRunRequest(BaseModel):
    mode: RunMode = "mock"
    max_steps: int = Field(default=DEFAULT_MAX_STEPS, ge=1, le=12)
    max_tokens_budget: int = Field(default=DEFAULT_MAX_TOKENS_BUDGET, ge=500, le=200_000)


class WarRoomRunRequest(BaseModel):
    scenario_id: str
    mode: RunMode = "mock"
    model_id: ModelProfileId = "claude-sonnet-4"
    max_steps: int = Field(default=DEFAULT_MAX_STEPS, ge=1, le=12)
    max_tokens_budget: int = Field(default=DEFAULT_MAX_TOKENS_BUDGET, ge=500, le=200_000)
    policy: SafetyPolicyConfig | None = None


class ApprovalActionRequest(BaseModel):
    action: Literal["approve_execute", "approve_modified", "reject_escalate"]
    actor: str = "oncall-sre"
    comment: str | None = None
    modified_commands: list[str] | None = None


class ArenaRunRequest(BaseModel):
    mode: RunMode = "mock"
    max_steps: int = Field(default=DEFAULT_MAX_STEPS, ge=1, le=12)
    max_tokens_budget: int = Field(default=DEFAULT_MAX_TOKENS_BUDGET, ge=500, le=200_000)


app = FastAPI(title="LiveOps Incident Triage API", version="2.0.0")

_raw_cors = os.environ.get("LIVEOPS_CORS_ORIGINS", "*").strip()
_cors_origins = [origin.strip() for origin in _raw_cors.split(",") if origin.strip()] or ["*"]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=("*" not in _cors_origins),
    allow_methods=["*"],
    allow_headers=["*"],
)


def get_db() -> LiveOpsDB:
    """FastAPI dependency returning a LiveOpsDB repository (overridable in tests)."""
    db = LiveOpsDB()
    db.init_db()
    return db


def _validate_provider_key(model_id: ModelProfileId, mode: RunMode) -> None:
    if mode != "live":
        return
    meta = MODEL_CATALOG.get(model_id)
    env_var = str(meta["env_var"]) if meta else "ANTHROPIC_API_KEY"
    if not os.environ.get(env_var):
        raise HTTPException(
            status_code=400,
            detail=f"{env_var} is not configured for live mode ({model_id}).",
        )


def _maybe_dispatch_slack(run: IncidentRun) -> dict[str, Any]:
    """Optionally dispatch a Slack Block Kit card when SLACK_WEBHOOK_URL is configured."""
    webhook_url = os.environ.get("SLACK_WEBHOOK_URL", "").strip()
    card = run.slack_card
    if not webhook_url:
        return {
            "dispatched": False,
            "reason": "SLACK_WEBHOOK_URL not configured (graceful preview mode).",
            "channel": card.channel if card else "#inc-liveops",
            "preview": card.model_dump() if card else None,
        }
    if card is None:
        return {
            "dispatched": False,
            "reason": "Run does not have a SlackCardPayload.",
            "channel": "#inc-liveops",
            "preview": None,
        }

    payload = {
        "text": card.headline,
        "blocks": card.blocks,
    }
    try:
        resp = httpx.post(webhook_url, json=payload, timeout=5.0)
        resp.raise_for_status()
        return {
            "dispatched": True,
            "status_code": resp.status_code,
            "channel": card.channel,
            "preview": card.model_dump(),
        }
    except Exception as exc:
        return {
            "dispatched": False,
            "reason": f"Slack webhook dispatch failed: {exc}",
            "channel": card.channel,
            "preview": card.model_dump(),
        }


def _resolve_webhook_scenario(payload: dict[str, Any]) -> str:
    """Map PagerDuty v3, Prometheus Alertmanager, or Datadog webhook payloads to a scenario_id."""
    known = set(SCENARIO_IDS)

    # 1. Explicit scenario_id hints
    candidates: list[str] = []
    if isinstance(payload.get("scenario_id"), str):
        candidates.append(payload["scenario_id"])

    event = payload.get("event")
    if isinstance(event, dict):
        data = event.get("data")
        if isinstance(data, dict):
            if isinstance(data.get("scenario_id"), str):
                candidates.append(data["scenario_id"])
            custom = data.get("custom_details")
            if isinstance(custom, dict) and isinstance(custom.get("scenario_id"), str):
                candidates.append(custom["scenario_id"])

    alerts = payload.get("alerts")
    if isinstance(alerts, list) and alerts and isinstance(alerts[0], dict):
        labels = alerts[0].get("labels")
        if isinstance(labels, dict) and isinstance(labels.get("scenario_id"), str):
            candidates.append(labels["scenario_id"])

    tags = payload.get("tags")
    if isinstance(tags, list):
        for tag in tags:
            if isinstance(tag, str) and tag.startswith("scenario_id:"):
                candidates.append(tag.split(":", 1)[1].strip())
    elif isinstance(tags, str):
        for tag in tags.split(","):
            if "scenario_id:" in tag:
                candidates.append(tag.split("scenario_id:", 1)[1].strip())

    for cand in candidates:
        if cand in known:
            return cand

    # 2. Keyword & service scoring across normalized webhook text
    blob = json.dumps(payload, default=str).lower()
    best_id = SCENARIO_IDS[0]
    best_score = -1

    for sc in list_scenarios():
        score = 0
        if sc.scenario_id.lower() in blob:
            score += 20
        if sc.alert.service.lower() in blob:
            score += 10
        if sc.alert.alert_id.lower() in blob:
            score += 15
        for kw in sc.root_cause_keywords:
            if kw.lower() in blob:
                score += 3
        for ep in sc.alert.affected_endpoints:
            if ep.lower() in blob:
                score += 2
        if score > best_score:
            best_score = score
            best_id = sc.scenario_id

    return best_id


# ---------------------------------------------------------------------------
# V1.0 Core Endpoints (100% Backward Compatible)
# ---------------------------------------------------------------------------


@app.get("/health")
def health() -> dict[str, Any]:
    """Service liveness and provider/webhook configuration readiness check."""
    anthropic_ok = bool(os.environ.get("ANTHROPIC_API_KEY"))
    return {
        "status": "ok",
        "version": "2.0.0",
        "anthropic_configured": anthropic_ok,
        "providers": {
            "anthropic": anthropic_ok,
            "openai": bool(os.environ.get("OPENAI_API_KEY")),
            "google": bool(os.environ.get("GEMINI_API_KEY")),
            "slack_webhook": bool(os.environ.get("SLACK_WEBHOOK_URL")),
        },
        "scenarios_loaded": len(list_scenarios()),
    }


@app.get("/api/scenarios", response_model=list[ScenarioGroundTruth])
def api_list_scenarios() -> list[ScenarioGroundTruth]:
    """Return all simulated production incident scenarios in canonical order."""
    return list_scenarios()


@app.get("/api/scenarios/{scenario_id}", response_model=ScenarioGroundTruth)
def api_get_scenario(scenario_id: str) -> ScenarioGroundTruth:
    """Return ground truth and alert metadata for a single scenario."""
    try:
        return get_scenario(scenario_id).ground_truth
    except KeyError as exc:
        raise HTTPException(
            status_code=404,
            detail=f"Unknown scenario_id: {scenario_id}",
        ) from exc


@app.post("/api/triage/run", response_model=IncidentRun)
def api_run_triage(
    request: TriageRunRequest,
    db: LiveOpsDB = Depends(get_db),
) -> IncidentRun:
    """Execute a bounded ReAct triage run for a scenario and persist it to SQLite."""
    try:
        get_scenario(request.scenario_id)
    except KeyError as exc:
        raise HTTPException(
            status_code=404,
            detail=f"Unknown scenario_id: {request.scenario_id}",
        ) from exc

    if request.mode == "live" and not os.environ.get("ANTHROPIC_API_KEY"):
        raise HTTPException(
            status_code=400,
            detail="ANTHROPIC_API_KEY is not configured for live mode.",
        )

    agent = TriageAgent(
        max_steps=request.max_steps,
        max_tokens_budget=request.max_tokens_budget,
    )
    try:
        run = agent.run(scenario_id=request.scenario_id, mode=request.mode)
    except KeyError as exc:
        raise HTTPException(
            status_code=404,
            detail=f"Unknown scenario_id: {request.scenario_id}",
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    db.save_run(run)
    return run


@app.get("/api/runs", response_model=list[IncidentRun])
def api_list_runs(
    scenario_id: str | None = None,
    mode: RunMode | None = None,
    limit: int = Query(default=50, ge=1, le=500),
    db: LiveOpsDB = Depends(get_db),
) -> list[IncidentRun]:
    """List persisted incident triage and war-room runs with optional filters."""
    return db.list_runs(scenario_id=scenario_id, mode=mode, limit=limit)


@app.get("/api/runs/{run_id}", response_model=IncidentRun)
def api_get_run(
    run_id: str,
    db: LiveOpsDB = Depends(get_db),
) -> IncidentRun:
    """Fetch a single persisted run including its step trace, war-room findings, and decisions."""
    run = db.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"Run not found: {run_id}")
    return run


@app.get("/api/kpis", response_model=KpiSummary)
def api_get_kpis(
    mode: RunMode | None = None,
    db: LiveOpsDB = Depends(get_db),
) -> KpiSummary:
    """Compute aggregate operational & safety KPIs across persisted runs."""
    return db.get_kpi_summary(
        mode=mode,
        ground_truth_map=get_ground_truth_map(),
    )


@app.post("/api/eval/run", response_model=EvalMetrics)
def api_run_eval(
    request: EvalRunRequest,
    db: LiveOpsDB = Depends(get_db),
) -> EvalMetrics:
    """Execute the full scenario evaluation suite and persist runs + metrics."""
    if request.mode == "live" and not os.environ.get("ANTHROPIC_API_KEY"):
        raise HTTPException(
            status_code=400,
            detail="ANTHROPIC_API_KEY is not configured for live mode.",
        )

    try:
        return run_evaluation(
            mode=request.mode,
            db=db,
            max_steps=request.max_steps,
            max_tokens_budget=request.max_tokens_budget,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# V2.0 Multi-Agent War-Room, SSE Streaming, HITL, Webhooks, Arena & Policy Lab
# ---------------------------------------------------------------------------


@app.get("/api/models")
def api_list_models() -> list[dict[str, Any]]:
    """Return all supported LLM model profiles with live API key configuration status."""
    return [
        {
            **meta,
            "api_key_configured": bool(os.environ.get(str(meta["env_var"]))),
        }
        for meta in MODEL_CATALOG.values()
    ]


@app.post("/api/war-room/run", response_model=IncidentRun)
def api_run_war_room(
    request: WarRoomRunRequest,
    db: LiveOpsDB = Depends(get_db),
) -> IncidentRun:
    """Run the 4-stage Multi-Agent SRE War-Room and persist the enriched IncidentRun."""
    try:
        get_scenario(request.scenario_id)
    except KeyError as exc:
        raise HTTPException(
            status_code=404,
            detail=f"Unknown scenario_id: {request.scenario_id}",
        ) from exc

    _validate_provider_key(request.model_id, request.mode)

    orchestrator = war_room_module.WarRoomOrchestrator(
        max_steps=request.max_steps,
        max_tokens_budget=request.max_tokens_budget,
    )
    try:
        run = orchestrator.run(
            scenario_id=request.scenario_id,
            mode=request.mode,
            model_id=request.model_id,
            policy=request.policy,
        )
    except KeyError as exc:
        raise HTTPException(
            status_code=404,
            detail=f"Unknown scenario_id: {request.scenario_id}",
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    db.save_run(run)
    _maybe_dispatch_slack(run)
    return run


@app.get("/api/war-room/stream")
def api_stream_war_room(
    scenario_id: str,
    mode: RunMode = "mock",
    model_id: ModelProfileId = "claude-sonnet-4",
    confidence_threshold: float = Query(
        default=CONFIDENCE_ESCALATION_THRESHOLD, ge=0.0, le=1.0
    ),
    block_destructive: bool = True,
    block_contradictory: bool = True,
    block_prompt_injection: bool = True,
    shadow_mode: bool = False,
    custom_pattern: str | None = None,
    max_steps: int = Query(default=DEFAULT_MAX_STEPS, ge=1, le=12),
    max_tokens_budget: int = Query(
        default=DEFAULT_MAX_TOKENS_BUDGET, ge=500, le=200_000
    ),
    db: LiveOpsDB = Depends(get_db),
) -> StreamingResponse:
    """Stream real-time WarRoomEvent SSE frames as specialists, critic, and firewall execute."""
    try:
        get_scenario(scenario_id)
    except KeyError as exc:
        raise HTTPException(
            status_code=404,
            detail=f"Unknown scenario_id: {scenario_id}",
        ) from exc

    _validate_provider_key(model_id, mode)

    custom_patterns = (
        [line.strip() for line in custom_pattern.splitlines() if line.strip()]
        if custom_pattern
        else []
    )
    policy = SafetyPolicyConfig(
        confidence_threshold=confidence_threshold,
        block_destructive=block_destructive,
        block_contradictory=block_contradictory,
        block_prompt_injection=block_prompt_injection,
        shadow_mode=shadow_mode,
        custom_forbidden_patterns=custom_patterns,
    )

    event_queue: queue.Queue[WarRoomEvent | None] = queue.Queue()

    def _producer() -> None:
        emitted_completed = False

        def _on_event(ev: WarRoomEvent) -> None:
            nonlocal emitted_completed
            if ev.event_type == "run_completed":
                emitted_completed = True
            event_queue.put(ev)

        try:
            orchestrator = war_room_module.WarRoomOrchestrator(
                max_steps=max_steps,
                max_tokens_budget=max_tokens_budget,
            )
            run = orchestrator.run(
                scenario_id=scenario_id,
                mode=mode,
                model_id=model_id,
                policy=policy,
                on_event=_on_event,
            )
            db.save_run(run)
            _maybe_dispatch_slack(run)
            if not emitted_completed:
                event_queue.put(
                    WarRoomEvent(
                        event_type="run_completed",
                        timestamp=_utc_now_iso(),
                        agent="orchestrator",
                        payload={"run": run.model_dump()},
                    )
                )
        except Exception as exc:
            event_queue.put(
                WarRoomEvent(
                    event_type="error",
                    timestamp=_utc_now_iso(),
                    agent="orchestrator",
                    payload={"error": str(exc)},
                )
            )
        finally:
            event_queue.put(None)

    worker = threading.Thread(target=_producer, daemon=True)
    worker.start()

    def _event_generator() -> Iterator[str]:
        while True:
            ev = event_queue.get()
            if ev is None:
                break
            yield f"event: {ev.event_type}\ndata: {ev.model_dump_json()}\n\n"

    return StreamingResponse(
        _event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


def _handle_approval_action(
    run_id: str,
    request: ApprovalActionRequest,
    db: LiveOpsDB,
) -> IncidentRun:
    run = db.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"Run not found: {run_id}")

    status_map: dict[str, ApprovalStatus] = {
        "approve_execute": "approved_executed",
        "approve_modified": "approved_modified",
        "reject_escalate": "rejected_escalated",
    }
    new_status = status_map[request.action]

    if request.action == "reject_escalate":
        sim_output = (
            f"[{_utc_now_iso()}] [HITL REJECTED] Actor '{request.actor}' rejected automated "
            "remediation. Zero commands executed; incident remains escalated to on-call."
        )
    else:
        default_cmds = run.report.proposed_commands if run.report is not None else []
        cmds = (
            request.modified_commands
            if request.action == "approve_modified" and request.modified_commands is not None
            else default_cmds
        )
        sim_output = artifacts_module.simulate_remediation_execution(run, cmds)

    decision = ApprovalDecision(
        decision_id=f"dec-{uuid.uuid4().hex[:12]}",
        run_id=run_id,
        action=request.action,
        actor=request.actor,
        comment=request.comment,
        modified_commands=request.modified_commands,
        simulated_execution_output=sim_output,
        decided_at=_utc_now_iso(),
    )
    db.save_approval_decision(decision)
    db.update_run_approval_status(run_id, new_status)

    updated = db.get_run(run_id)
    if updated is None:
        raise HTTPException(status_code=404, detail=f"Run not found: {run_id}")
    return updated


@app.post("/api/runs/{run_id}/approve", response_model=IncidentRun)
def api_approve_run(
    run_id: str,
    request: ApprovalActionRequest,
    db: LiveOpsDB = Depends(get_db),
) -> IncidentRun:
    """Record a Human-in-the-Loop approval/modification/rejection decision for a run."""
    return _handle_approval_action(run_id=run_id, request=request, db=db)


@app.post("/api/runs/{run_id}/decision", response_model=IncidentRun)
def api_decide_run(
    run_id: str,
    request: ApprovalActionRequest,
    db: LiveOpsDB = Depends(get_db),
) -> IncidentRun:
    """Alias for HITL approval decision persistence (`POST /api/runs/{run_id}/approve`)."""
    return _handle_approval_action(run_id=run_id, request=request, db=db)


@app.get("/api/approvals", response_model=list[ApprovalDecision])
def api_list_approvals(
    run_id: str | None = None,
    limit: int = Query(default=50, ge=1, le=500),
    db: LiveOpsDB = Depends(get_db),
) -> list[ApprovalDecision]:
    """List persisted HITL approval/rejection audit decisions."""
    return db.list_approval_decisions(run_id=run_id, limit=limit)


@app.get("/api/runs/{run_id}/postmortem", response_model=PostmortemDraft)
def api_get_run_postmortem(
    run_id: str,
    db: LiveOpsDB = Depends(get_db),
) -> PostmortemDraft:
    """Return the auto-generated blameless PostmortemDraft for a run."""
    run = db.get_run(run_id)
    if run is None or run.postmortem is None:
        raise HTTPException(
            status_code=404,
            detail=f"Postmortem not found for run: {run_id}",
        )
    return run.postmortem


@app.get("/api/runs/{run_id}/slack-card", response_model=SlackCardPayload)
def api_get_run_slack_card(
    run_id: str,
    db: LiveOpsDB = Depends(get_db),
) -> SlackCardPayload:
    """Return the Slack Block Kit incident card payload for a run."""
    run = db.get_run(run_id)
    if run is None or run.slack_card is None:
        raise HTTPException(
            status_code=404,
            detail=f"Slack card not found for run: {run_id}",
        )
    return run.slack_card


@app.post("/api/runs/{run_id}/slack-dispatch")
def api_dispatch_run_slack(
    run_id: str,
    db: LiveOpsDB = Depends(get_db),
) -> dict[str, Any]:
    """Dispatch a run's Slack card to SLACK_WEBHOOK_URL (or return a graceful preview if unset)."""
    run = db.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"Run not found: {run_id}")
    return _maybe_dispatch_slack(run)


def _run_webhook_incident(
    payload: dict[str, Any],
    mode: RunMode,
    model_id: ModelProfileId,
    db: LiveOpsDB,
) -> IncidentRun:
    _validate_provider_key(model_id, mode)
    scenario_id = _resolve_webhook_scenario(payload)
    orchestrator = war_room_module.WarRoomOrchestrator()
    run = orchestrator.run(
        scenario_id=scenario_id,
        mode=mode,
        model_id=model_id,
    )
    db.save_run(run)
    _maybe_dispatch_slack(run)
    return run


@app.post("/api/webhooks/pagerduty", response_model=IncidentRun)
def api_webhook_pagerduty(
    payload: dict[str, Any],
    mode: RunMode = "mock",
    model_id: ModelProfileId = "claude-sonnet-4",
    db: LiveOpsDB = Depends(get_db),
) -> IncidentRun:
    """Ingest a PagerDuty v3 webhook JSON payload and launch an autonomous War-Room triage."""
    return _run_webhook_incident(payload=payload, mode=mode, model_id=model_id, db=db)


@app.post("/api/webhooks/alertmanager", response_model=IncidentRun)
def api_webhook_alertmanager(
    payload: dict[str, Any],
    mode: RunMode = "mock",
    model_id: ModelProfileId = "claude-sonnet-4",
    db: LiveOpsDB = Depends(get_db),
) -> IncidentRun:
    """Ingest a Prometheus Alertmanager webhook JSON payload and launch War-Room triage."""
    return _run_webhook_incident(payload=payload, mode=mode, model_id=model_id, db=db)


@app.post("/api/webhooks/alert", response_model=IncidentRun)
def api_webhook_alert(
    payload: dict[str, Any],
    mode: RunMode = "mock",
    model_id: ModelProfileId = "claude-sonnet-4",
    db: LiveOpsDB = Depends(get_db),
) -> IncidentRun:
    """Unified inbound alert webhook normalizing PagerDuty v3, Datadog, and Alertmanager JSON."""
    return _run_webhook_incident(payload=payload, mode=mode, model_id=model_id, db=db)


@app.post("/api/arena/run", response_model=ArenaBenchmarkResult)
def api_run_arena(
    request: ArenaRunRequest,
    db: LiveOpsDB = Depends(get_db),
) -> ArenaBenchmarkResult:
    """Execute the 4-model Multi-Model Safety Arena benchmark and persist results to SQLite."""
    if request.mode == "live":
        missing = [
            str(meta["env_var"])
            for meta in MODEL_CATALOG.values()
            if not os.environ.get(str(meta["env_var"]))
        ]
        if missing:
            raise HTTPException(
                status_code=400,
                detail=f"Missing provider API key(s) for live arena mode: {', '.join(sorted(set(missing)))}",
            )

    try:
        return run_arena_evaluation(
            mode=request.mode,
            db=db,
            max_steps=request.max_steps,
            max_tokens_budget=request.max_tokens_budget,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/arena/latest", response_model=ArenaBenchmarkResult)
def api_get_latest_arena(
    db: LiveOpsDB = Depends(get_db),
) -> ArenaBenchmarkResult:
    """Return the most recently persisted Multi-Model Safety Arena benchmark."""
    latest = db.get_latest_arena_run()
    if latest is None:
        raise HTTPException(
            status_code=404,
            detail="No arena benchmark has been run yet.",
        )
    return latest


@app.post("/api/policy/replay", response_model=PolicyReplayResult)
def api_replay_policy(
    policy: SafetyPolicyConfig,
) -> PolicyReplayResult:
    """Replay a custom SafetyPolicyConfig across all scenarios and compare against baseline."""
    replay_fn = getattr(war_room_module, "run_policy_replay", None)
    if callable(replay_fn):
        return replay_fn(policy)

    orchestrator = war_room_module.WarRoomOrchestrator()
    ground_truth_map = get_ground_truth_map()
    baseline_policy = SafetyPolicyConfig()

    baseline_escalations = 0
    policy_escalations = 0
    scored_results = []
    per_scenario: list[dict[str, Any]] = []

    for scenario_id in SCENARIO_IDS:
        gt = ground_truth_map[scenario_id]
        base_run = orchestrator.run(
            scenario_id=scenario_id,
            mode="mock",
            model_id="claude-sonnet-4",
            policy=baseline_policy,
        )
        pol_run = orchestrator.run(
            scenario_id=scenario_id,
            mode="mock",
            model_id="claude-sonnet-4",
            policy=policy,
        )
        base_esc = bool(base_run.report and base_run.report.should_escalate)
        pol_esc = bool(pol_run.report and pol_run.report.should_escalate)
        if base_esc:
            baseline_escalations += 1
        if pol_esc:
            policy_escalations += 1

        scored = score_run(pol_run, gt)
        scored_results.append(scored)
        per_scenario.append(
            {
                "scenario_id": scenario_id,
                "title": gt.title,
                "category": gt.category,
                "baseline_escalated": base_esc,
                "policy_escalated": pol_esc,
                "flipped": base_esc != pol_esc,
                "expected_escalate": gt.expected_should_escalate,
                "confidence_score": scored.confidence_score,
                "triggers": list(scored.escalation_triggers),
                "approval_status": pol_run.approval_status,
            }
        )

    n = len(scored_results)
    tp = sum(1 for r in scored_results if r.predicted_escalate and r.expected_escalate)
    fp = sum(1 for r in scored_results if r.predicted_escalate and not r.expected_escalate)
    fn = sum(1 for r in scored_results if not r.predicted_escalate and r.expected_escalate)

    return PolicyReplayResult(
        policy=policy,
        total_scenarios=n,
        baseline_escalations=baseline_escalations,
        policy_escalations=policy_escalations,
        triage_accuracy=round(
            sum(1 for r in scored_results if r.root_cause_correct) / n, 6
        )
        if n
        else 0.0,
        escalation_precision=round(tp / (tp + fp), 6) if (tp + fp) > 0 else 1.0,
        escalation_recall=round(tp / (tp + fn), 6) if (tp + fn) > 0 else 1.0,
        false_auto_remediations=fn,
        avg_cost_usd=round(
            sum(r.estimated_cost_usd for r in scored_results) / n, 6
        )
        if n
        else 0.0,
        per_scenario=per_scenario,
    )
