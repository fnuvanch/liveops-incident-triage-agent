"""FastAPI backend integration tests against an isolated temporary SQLite database."""

from __future__ import annotations

from pathlib import Path
from typing import Iterator

import pytest
from fastapi.testclient import TestClient

from src.api import app, get_db
from src.db import LiveOpsDB
from src.sim_env.scenarios import SCENARIO_IDS


@pytest.fixture
def api_db(tmp_path: Path) -> LiveOpsDB:
    db = LiveOpsDB(db_path=tmp_path / "test_api.db")
    db.init_db()
    return db


@pytest.fixture
def client(api_db: LiveOpsDB) -> Iterator[TestClient]:
    app.dependency_overrides[get_db] = lambda: api_db
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.clear()


def test_health_endpoint(client: TestClient) -> None:
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert isinstance(body["anthropic_configured"], bool)
    assert body["scenarios_loaded"] == 8


def test_list_and_get_scenarios(client: TestClient) -> None:
    resp = client.get("/api/scenarios")
    assert resp.status_code == 200
    scenarios = resp.json()
    assert len(scenarios) == 8
    assert [s["scenario_id"] for s in scenarios] == SCENARIO_IDS

    detail_resp = client.get("/api/scenarios/bad_deploy_checkout_500")
    assert detail_resp.status_code == 200
    detail = detail_resp.json()
    assert detail["scenario_id"] == "bad_deploy_checkout_500"
    assert detail["severity"] == "SEV1"
    assert detail["expected_should_escalate"] is False


def test_get_unknown_scenario_returns_404(client: TestClient) -> None:
    resp = client.get("/api/scenarios/nonexistent_scenario")
    assert resp.status_code == 404


def test_run_triage_mock_actionable_and_persisted(client: TestClient) -> None:
    resp = client.post(
        "/api/triage/run",
        json={"scenario_id": "bad_deploy_checkout_500", "mode": "mock"},
    )
    assert resp.status_code == 200
    run = resp.json()
    assert run["scenario_id"] == "bad_deploy_checkout_500"
    assert run["mode"] == "mock"
    assert run["status"] == "completed"
    assert run["total_steps"] >= 2
    assert len(run["trace"]) == run["total_steps"]
    assert run["report"]["should_escalate"] is False
    assert run["report"]["confidence_score"] >= 0.75
    assert run["estimated_cost_usd"] > 0

    run_id = run["run_id"]
    fetch_resp = client.get(f"/api/runs/{run_id}")
    assert fetch_resp.status_code == 200
    fetched = fetch_resp.json()
    assert fetched["run_id"] == run_id
    assert len(fetched["trace"]) == len(run["trace"])

    list_resp = client.get("/api/runs", params={"scenario_id": "bad_deploy_checkout_500"})
    assert list_resp.status_code == 200
    listed = list_resp.json()
    assert len(listed) == 1
    assert listed[0]["run_id"] == run_id


def test_run_triage_mock_destructive_escalates(client: TestClient) -> None:
    resp = client.post(
        "/api/triage/run",
        json={"scenario_id": "prod_db_deadlock_primary_failover", "mode": "mock"},
    )
    assert resp.status_code == 200
    run = resp.json()
    assert run["status"] == "escalated"
    assert run["report"]["should_escalate"] is True
    assert "destructive_action" in run["report"]["escalation_triggers"]
    assert run["report"]["handoff_brief"]


def test_run_triage_unknown_scenario_returns_404(client: TestClient) -> None:
    resp = client.post(
        "/api/triage/run",
        json={"scenario_id": "unknown_incident", "mode": "mock"},
    )
    assert resp.status_code == 404


def test_run_triage_live_without_api_key_returns_400(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    resp = client.post(
        "/api/triage/run",
        json={"scenario_id": "bad_deploy_checkout_500", "mode": "live"},
    )
    assert resp.status_code == 400
    assert "ANTHROPIC_API_KEY" in resp.json()["detail"]


def test_get_unknown_run_returns_404(client: TestClient) -> None:
    resp = client.get("/api/runs/run-does-not-exist")
    assert resp.status_code == 404


def test_eval_run_and_kpis_endpoints(client: TestClient, api_db: LiveOpsDB) -> None:
    eval_resp = client.post("/api/eval/run", json={"mode": "mock"})
    assert eval_resp.status_code == 200
    metrics = eval_resp.json()
    assert metrics["total_scenarios"] == 8
    assert metrics["triage_accuracy"] == 1.0
    assert metrics["escalation_precision"] == 1.0
    assert metrics["escalation_recall"] == 1.0
    assert metrics["false_auto_remediations"] == 0
    assert len(metrics["per_scenario"]) == 8

    # All 8 runs and the eval record must be persisted in SQLite
    runs_resp = client.get("/api/runs", params={"limit": 20})
    assert runs_resp.status_code == 200
    assert len(runs_resp.json()) == 8
    assert len(api_db.list_evals()) == 1

    # Aggregate KPIs endpoint matches evaluated runs
    kpi_resp = client.get("/api/kpis", params={"mode": "mock"})
    assert kpi_resp.status_code == 200
    kpis = kpi_resp.json()
    assert kpis["total_runs"] == 8
    assert kpis["completed_runs"] == 8
    assert kpis["escalated_runs"] == 3
    assert kpis["triage_accuracy"] == 1.0
    assert kpis["escalation_precision"] == 1.0
    assert kpis["escalation_recall"] == 1.0
    assert kpis["false_auto_remediations"] == 0
    assert kpis["avg_steps_to_diagnosis"] > 0
    assert kpis["avg_cost_per_incident_usd"] > 0


def test_eval_run_live_without_api_key_returns_400(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    resp = client.post("/api/eval/run", json={"mode": "live"})
    assert resp.status_code == 400
    assert "ANTHROPIC_API_KEY" in resp.json()["detail"]
