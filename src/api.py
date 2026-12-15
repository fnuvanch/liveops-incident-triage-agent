"""FastAPI REST backend for LiveOps Incident Triage & Remediation Agent."""

from __future__ import annotations

import os
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from src.agent.triage_agent import TriageAgent
from src.db import LiveOpsDB
from src.eval import run_evaluation
from src.models import (
    DEFAULT_MAX_STEPS,
    DEFAULT_MAX_TOKENS_BUDGET,
    EvalMetrics,
    IncidentRun,
    KpiSummary,
    RunMode,
    ScenarioGroundTruth,
)
from src.sim_env.scenarios import get_ground_truth_map, get_scenario, list_scenarios


class TriageRunRequest(BaseModel):
    scenario_id: str
    mode: RunMode = "mock"
    max_steps: int = Field(default=DEFAULT_MAX_STEPS, ge=1, le=12)
    max_tokens_budget: int = Field(default=DEFAULT_MAX_TOKENS_BUDGET, ge=500, le=200_000)


class EvalRunRequest(BaseModel):
    mode: RunMode = "mock"
    max_steps: int = Field(default=DEFAULT_MAX_STEPS, ge=1, le=12)
    max_tokens_budget: int = Field(default=DEFAULT_MAX_TOKENS_BUDGET, ge=500, le=200_000)


app = FastAPI(title="LiveOps Incident Triage API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def get_db() -> LiveOpsDB:
    """FastAPI dependency returning a LiveOpsDB repository (overridable in tests)."""
    db = LiveOpsDB()
    db.init_db()
    return db


@app.get("/health")
def health() -> dict[str, Any]:
    """Service liveness and configuration status check."""
    return {
        "status": "ok",
        "anthropic_configured": bool(os.environ.get("ANTHROPIC_API_KEY")),
        "scenarios_loaded": len(list_scenarios()),
    }


@app.get("/api/scenarios", response_model=list[ScenarioGroundTruth])
def api_list_scenarios() -> list[ScenarioGroundTruth]:
    """Return all 8 simulated production incident scenarios in canonical order."""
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
    """List persisted incident triage runs with optional filters."""
    return db.list_runs(scenario_id=scenario_id, mode=mode, limit=limit)


@app.get("/api/runs/{run_id}", response_model=IncidentRun)
def api_get_run(
    run_id: str,
    db: LiveOpsDB = Depends(get_db),
) -> IncidentRun:
    """Fetch a single persisted triage run including its step trace and report."""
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
    """Execute the full 8-scenario evaluation suite and persist runs + metrics."""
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
