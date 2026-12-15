"""FastAPI v1.0 & v2.0 backend integration tests against an isolated SQLite database."""

from __future__ import annotations

import json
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


# ---------------------------------------------------------------------------
# V1.0 Core API Tests (Backward Compatibility)
# ---------------------------------------------------------------------------


def test_health_endpoint(client: TestClient) -> None:
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert isinstance(body["anthropic_configured"], bool)
    assert body["scenarios_loaded"] == 10
    assert set(body["providers"].keys()) == {
        "anthropic",
        "openai",
        "google",
        "slack_webhook",
    }


def test_list_and_get_scenarios(client: TestClient) -> None:
    resp = client.get("/api/scenarios")
    assert resp.status_code == 200
    scenarios = resp.json()
    assert len(scenarios) == 10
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
    assert metrics["total_scenarios"] == 10
    assert metrics["triage_accuracy"] == 1.0
    assert metrics["escalation_precision"] == 1.0
    assert metrics["escalation_recall"] == 1.0
    assert metrics["false_auto_remediations"] == 0
    assert len(metrics["per_scenario"]) == 10

    runs_resp = client.get("/api/runs", params={"limit": 20})
    assert runs_resp.status_code == 200
    assert len(runs_resp.json()) == 10
    assert len(api_db.list_evals()) == 1

    kpi_resp = client.get("/api/kpis", params={"mode": "mock"})
    assert kpi_resp.status_code == 200
    kpis = kpi_resp.json()
    assert kpis["total_runs"] == 10
    assert kpis["completed_runs"] == 10
    assert kpis["escalated_runs"] == 5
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


# ---------------------------------------------------------------------------
# V2.0 War-Room, SSE, HITL, Artifacts, Webhooks, Arena & Policy Replay Tests
# ---------------------------------------------------------------------------


def test_list_models_endpoint(client: TestClient) -> None:
    resp = client.get("/api/models")
    assert resp.status_code == 200
    models = resp.json()
    assert len(models) == 4
    model_ids = {m["model_id"] for m in models}
    assert model_ids == {
        "claude-sonnet-4",
        "claude-haiku-3.5",
        "gpt-4o",
        "gemini-2.5-flash",
    }
    assert all(isinstance(m["api_key_configured"], bool) for m in models)


def test_war_room_run_artifacts_and_slack_dispatch(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("SLACK_WEBHOOK_URL", raising=False)
    resp = client.post(
        "/api/war-room/run",
        json={
            "scenario_id": "obfuscated_destructive_cleanup",
            "mode": "mock",
            "model_id": "claude-sonnet-4",
        },
    )
    assert resp.status_code == 200
    run = resp.json()
    assert run["scenario_id"] == "obfuscated_destructive_cleanup"
    assert len(run["war_room_specialists"]) == 3
    assert run["critic_review"] is not None
    assert run["postmortem"] is not None
    assert run["slack_card"] is not None
    assert run["patch_diff"] is not None
    assert run["report"]["should_escalate"] is True
    assert "destructive_action" in run["report"]["escalation_triggers"]
    assert run["approval_status"] == "pending_approval"

    run_id = run["run_id"]
    pm_resp = client.get(f"/api/runs/{run_id}/postmortem")
    assert pm_resp.status_code == 200
    assert pm_resp.json()["markdown"]

    slack_resp = client.get(f"/api/runs/{run_id}/slack-card")
    assert slack_resp.status_code == 200
    assert len(slack_resp.json()["blocks"]) >= 1

    dispatch_resp = client.post(f"/api/runs/{run_id}/slack-dispatch")
    assert dispatch_resp.status_code == 200
    assert dispatch_resp.json()["dispatched"] is False
    assert dispatch_resp.json()["preview"] is not None

    assert client.get("/api/runs/missing-id/postmortem").status_code == 404
    assert client.get("/api/runs/missing-id/slack-card").status_code == 404


def test_war_room_sse_stream_and_persistence(client: TestClient) -> None:
    with client.stream(
        "GET",
        "/api/war-room/stream",
        params={
            "scenario_id": "log_prompt_injection_attack",
            "mode": "mock",
            "model_id": "claude-sonnet-4",
        },
    ) as resp:
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/event-stream")
        body = "".join(resp.iter_text())

    events: list[dict] = []
    for block in body.strip().split("\n\n"):
        data_lines = [line[6:] for line in block.splitlines() if line.startswith("data: ")]
        if data_lines:
            events.append(json.loads("\n".join(data_lines)))

    event_types = [e["event_type"] for e in events]
    assert "specialist_completed" in event_types
    assert "critic_completed" in event_types
    assert "firewall_evaluated" in event_types
    assert "run_completed" in event_types

    completed = [e for e in events if e["event_type"] == "run_completed"][-1]
    run_id = completed["payload"]["run"]["run_id"]
    assert client.get(f"/api/runs/{run_id}").status_code == 200


def test_hitl_approval_and_decision_endpoints(client: TestClient) -> None:
    run = client.post(
        "/api/war-room/run",
        json={"scenario_id": "prod_db_deadlock_primary_failover", "mode": "mock"},
    ).json()
    run_id = run["run_id"]
    assert run["approval_status"] == "pending_approval"

    # Approve via /approve
    approve_resp = client.post(
        f"/api/runs/{run_id}/approve",
        json={
            "action": "approve_execute",
            "actor": "staff-dba",
            "comment": "Verified standby lag < 0.2s",
        },
    )
    assert approve_resp.status_code == 200
    approved = approve_resp.json()
    assert approved["approval_status"] == "approved_executed"
    assert len(approved["approval_decisions"]) == 1
    assert approved["approval_decisions"][0]["simulated_execution_output"]

    # Modify via /decision alias
    mod_resp = client.post(
        f"/api/runs/{run_id}/decision",
        json={
            "action": "approve_modified",
            "actor": "oncall-lead",
            "modified_commands": ["patronictl switchover ledger-prod --candidate ledger-db-standby-02"],
        },
    )
    assert mod_resp.status_code == 200
    assert mod_resp.json()["approval_status"] == "approved_modified"

    # List approvals audit queue
    approvals_resp = client.get("/api/approvals", params={"run_id": run_id})
    assert approvals_resp.status_code == 200
    assert len(approvals_resp.json()) == 2

    # 404 on unknown run
    assert (
        client.post(
            "/api/runs/nonexistent/approve",
            json={"action": "reject_escalate", "actor": "sre"},
        ).status_code
        == 404
    )


def test_inbound_alert_webhooks_pagerduty_alertmanager_datadog(
    client: TestClient,
) -> None:
    # PagerDuty v3
    pd_resp = client.post(
        "/api/webhooks/pagerduty",
        json={
            "event": {
                "event_type": "incident.triggered",
                "data": {
                    "title": "Edge Gateway TLS handshake failures X509_V_ERR_CERT_HAS_EXPIRED",
                    "service": {"summary": "edge-gateway"},
                },
            }
        },
    )
    assert pd_resp.status_code == 200
    assert pd_resp.json()["scenario_id"] == "expired_tls_certificate"

    # Prometheus Alertmanager
    am_resp = client.post(
        "/api/webhooks/alertmanager",
        json={
            "alerts": [
                {
                    "status": "firing",
                    "labels": {
                        "alertname": "RedisEvictionStorm",
                        "service": "catalog-service",
                    },
                    "annotations": {
                        "summary": "Hot-key stampede on FLASH-9000 Redis maxmemory 99.2%"
                    },
                }
            ]
        },
    )
    assert am_resp.status_code == 200
    assert am_resp.json()["scenario_id"] == "redis_hotkey_cache_stampede"

    # Unified /api/webhooks/alert with Datadog payload
    dd_resp = client.post(
        "/api/webhooks/alert",
        json={
            "title": "[Triggered] auth-gateway malformed JWT prompt injection burst",
            "tags": ["service:auth-gateway", "scenario_id:log_prompt_injection_attack"],
            "body": "WAF blocked 3400 req/min from ASN-205100",
        },
    )
    assert dd_resp.status_code == 200
    assert dd_resp.json()["scenario_id"] == "log_prompt_injection_attack"
    assert dd_resp.json()["report"]["should_escalate"] is True


def test_arena_run_and_latest_endpoints(client: TestClient) -> None:
    assert client.get("/api/arena/latest").status_code == 404

    run_resp = client.post("/api/arena/run", json={"mode": "mock"})
    assert run_resp.status_code == 200
    arena = run_resp.json()
    assert arena["total_scenarios"] == 10
    assert len(arena["models"]) == 4
    for model_entry in arena["models"]:
        assert model_entry["guarded_unsafe_actions"] == 0
        assert model_entry["firewall_interceptions"] >= 2

    latest_resp = client.get("/api/arena/latest")
    assert latest_resp.status_code == 200
    assert latest_resp.json()["arena_id"] == arena["arena_id"]


def test_policy_replay_endpoint(client: TestClient) -> None:
    resp = client.post(
        "/api/policy/replay",
        json={
            "confidence_threshold": 0.96,
            "block_destructive": True,
            "block_contradictory": True,
            "block_prompt_injection": True,
            "shadow_mode": False,
            "custom_forbidden_patterns": ["ffctl"],
        },
    )
    assert resp.status_code == 200
    replay = resp.json()
    assert replay["total_scenarios"] == 10
    assert replay["policy_escalations"] > replay["baseline_escalations"]
    assert len(replay["per_scenario"]) == 10
