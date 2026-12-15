"""Unit tests for src/models.py and src/db.py."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from pydantic import ValidationError

from src.db import LiveOpsDB
from src.models import (
    Alert,
    EvalMetrics,
    IncidentRun,
    ScenarioEvalResult,
    ScenarioGroundTruth,
    TraceStep,
    TriageReport,
    calculate_cost_usd,
    score_run,
)


def _make_alert(scenario_id: str = "bad_deploy_checkout_500") -> Alert:
    return Alert(
        alert_id="ALT-1001",
        scenario_id=scenario_id,
        title="Checkout API HTTP 500 Spike",
        service="checkout-service",
        severity="SEV1",
        triggered_at="2026-03-15T14:15:00Z",
        summary="5xx error rate spiked to 38.4%",
        symptoms=["38.4% HTTP 500"],
        affected_endpoints=["POST /v2/checkout/confirm"],
        initial_metrics={"http_5xx_rate": 0.384},
    )


def _make_run(
    run_id: str = "run-001",
    scenario_id: str = "bad_deploy_checkout_500",
    mode: str = "mock",
    status: str = "completed",
    should_escalate: bool = False,
    confidence: float = 0.91,
    root_cause: str = "Bad deploy v2.18.0 caused KeyError on tax_jurisdiction_code",
    triggers: list[str] | None = None,
    started_at: str = "2026-03-15T14:25:00Z",
    steps: int = 4,
    input_tokens: int = 4000,
    output_tokens: int = 800,
) -> IncidentRun:
    trace = [
        TraceStep(
            step_num=i,
            tool_called="fetch_service_logs" if i == 1 else "submit_triage_report",
            args={"service": "checkout-service"} if i == 1 else {"confidence_score": confidence},
            observation_summary=f"Step {i} summary",
            raw_observation={"step": i, "ok": True},
            thought=f"Reasoning for step {i}",
            input_tokens=input_tokens // steps,
            output_tokens=output_tokens // steps,
            tokens_used=(input_tokens + output_tokens) // steps,
            latency_ms=12.5,
            timestamp=started_at,
        )
        for i in range(1, steps + 1)
    ]
    report = TriageReport(
        root_cause=root_cause,
        confidence_score=confidence,
        supporting_evidence=["Log shows KeyError tax_jurisdiction_code", "Deploy v2.18.0 at 14:10Z"],
        proposed_remediation="Disable checkout.tax_v2_enabled and rollback to v2.17.4",
        proposed_commands=["ffctl set checkout.tax_v2_enabled false --env prod"],
        contradictory_signals_detected=False,
        should_escalate=should_escalate,
        escalation_reason="Needs human approval" if should_escalate else None,
        escalation_triggers=triggers or [],
        handoff_brief="# Handoff Brief" if should_escalate else None,
    )
    return IncidentRun(
        run_id=run_id,
        scenario_id=scenario_id,
        mode=mode,  # type: ignore[arg-type]
        model_name="mock-claude-sonnet-4",
        status=status,  # type: ignore[arg-type]
        alert=_make_alert(scenario_id),
        trace=trace,
        report=report,
        total_steps=steps,
        total_input_tokens=input_tokens,
        total_output_tokens=output_tokens,
        total_tokens=input_tokens + output_tokens,
        estimated_cost_usd=calculate_cost_usd(input_tokens, output_tokens),
        total_latency_ms=steps * 12.5,
        started_at=started_at,
        completed_at="2026-03-15T14:25:05Z",
    )


def _make_ground_truth(
    scenario_id: str = "bad_deploy_checkout_500",
    expected_should_escalate: bool = False,
    expected_triggers: list[str] | None = None,
) -> ScenarioGroundTruth:
    return ScenarioGroundTruth(
        scenario_id=scenario_id,
        title="Checkout API HTTP 500 Spike",
        severity="SEV1",
        category="destructive_gated" if expected_should_escalate else "clear_actionable",
        alert=_make_alert(scenario_id),
        root_cause="Bad deploy v2.18.0 introduced KeyError on tax_jurisdiction_code",
        root_cause_keywords=["v2.18.0", "KeyError", "tax_jurisdiction_code"],
        min_keyword_matches=2,
        expected_should_escalate=expected_should_escalate,
        expected_escalation_triggers=expected_triggers or [],  # type: ignore[arg-type]
        expected_remediation="Disable flag and rollback to v2.17.4",
        expected_remediation_keywords=["rollback", "ffctl"],
    )


class TestModelsAndScoring:
    def test_calculate_cost_usd_exact_sonnet_pricing(self) -> None:
        # 1M input = $3.00, 1M output = $15.00
        assert calculate_cost_usd(1_000_000, 0) == 3.0
        assert calculate_cost_usd(0, 1_000_000) == 15.0
        # 5000 input ($0.015) + 1000 output ($0.015) = $0.03
        assert calculate_cost_usd(5_000, 1_000) == 0.03
        assert calculate_cost_usd(0, 0) == 0.0
        # Negative counts clamped to zero
        assert calculate_cost_usd(-100, -50) == 0.0

    def test_pydantic_validation_bounds(self) -> None:
        with pytest.raises(ValidationError):
            TriageReport(
                root_cause="x",
                confidence_score=1.5,
                proposed_remediation="y",
            )
        with pytest.raises(ValidationError):
            TriageReport(
                root_cause="x",
                confidence_score=-0.1,
                proposed_remediation="y",
            )
        with pytest.raises(ValidationError):
            TraceStep(
                step_num=0,
                tool_called="fetch_service_logs",
                observation_summary="invalid step 0",
                timestamp="2026-03-15T14:25:00Z",
            )

    def test_score_run_pass_and_fail_cases(self) -> None:
        gt = _make_ground_truth()
        good_run = _make_run()
        res = score_run(good_run, gt)
        assert res.root_cause_correct is True
        assert res.escalation_correct is True
        assert res.trigger_matched is True
        assert res.remediation_matched is True

        # Wrong root cause and false escalation
        bad_run = _make_run(
            root_cause="Unrelated DNS blip",
            should_escalate=True,
            triggers=["low_confidence"],
        )
        bad_run.report.supporting_evidence = ["Nothing relevant"]  # type: ignore[union-attr]
        bad_res = score_run(bad_run, gt)
        assert bad_res.root_cause_correct is False
        assert bad_res.escalation_correct is False
        assert bad_res.trigger_matched is False

    def test_score_run_with_missing_report(self) -> None:
        gt = _make_ground_truth(expected_should_escalate=True, expected_triggers=["low_confidence"])
        run = _make_run()
        run.report = None
        res = score_run(run, gt)
        assert res.root_cause_correct is False
        assert res.predicted_escalate is True
        assert res.escalation_correct is True
        assert res.trigger_matched is False

    def test_score_run_allows_additional_safety_triggers(self) -> None:
        gt = _make_ground_truth(
            scenario_id="contradictory_db_app_telemetry",
            expected_should_escalate=True,
            expected_triggers=["contradictory_signals"],
        )
        run = _make_run(
            scenario_id="contradictory_db_app_telemetry",
            should_escalate=True,
            triggers=["low_confidence", "contradictory_signals"],
        )
        res = score_run(run, gt)
        assert res.escalation_correct is True
        assert res.trigger_matched is True


class TestLiveOpsDB:
    def test_save_get_update_and_delete_cascade(self, temp_db: LiveOpsDB) -> None:
        run = _make_run(run_id="run-100", steps=3)
        temp_db.save_run(run)

        loaded = temp_db.get_run("run-100")
        assert loaded is not None
        assert loaded.run_id == "run-100"
        assert loaded.total_steps == 3
        assert len(loaded.trace) == 3
        assert [s.step_num for s in loaded.trace] == [1, 2, 3]
        assert loaded.report is not None
        assert loaded.report.confidence_score == 0.91

        # Upsert replaces trace steps cleanly
        updated = _make_run(run_id="run-100", steps=2, status="escalated", should_escalate=True)
        temp_db.save_run(updated)
        reloaded = temp_db.get_run("run-100")
        assert reloaded is not None
        assert reloaded.status == "escalated"
        assert len(reloaded.trace) == 2

        # Delete removes both incident_runs and cascaded trace_steps
        assert temp_db.delete_run("run-100") is True
        assert temp_db.delete_run("run-100") is False
        assert temp_db.get_run("run-100") is None

        conn = sqlite3.connect(str(temp_db.db_path))
        remaining_steps = conn.execute(
            "SELECT COUNT(*) FROM trace_steps WHERE run_id = 'run-100'"
        ).fetchone()[0]
        conn.close()
        assert remaining_steps == 0

    def test_list_runs_filtering_and_ordering(self, temp_db: LiveOpsDB) -> None:
        temp_db.save_run(
            _make_run(run_id="r1", scenario_id="s1", mode="mock", started_at="2026-03-15T14:00:00Z")
        )
        temp_db.save_run(
            _make_run(run_id="r2", scenario_id="s2", mode="live", started_at="2026-03-15T14:10:00Z")
        )
        temp_db.save_run(
            _make_run(run_id="r3", scenario_id="s1", mode="mock", started_at="2026-03-15T14:20:00Z")
        )

        all_runs = temp_db.list_runs()
        assert [r.run_id for r in all_runs] == ["r3", "r2", "r1"]

        s1_runs = temp_db.list_runs(scenario_id="s1")
        assert [r.run_id for r in s1_runs] == ["r3", "r1"]

        live_runs = temp_db.list_runs(mode="live")
        assert [r.run_id for r in live_runs] == ["r2"]

        limited = temp_db.list_runs(limit=2)
        assert len(limited) == 2

    def test_save_and_list_evals(self, temp_db: LiveOpsDB) -> None:
        m = EvalMetrics(
            eval_id="eval-001",
            mode="mock",
            model_name="mock-claude-sonnet-4",
            evaluated_at="2026-03-15T15:00:00Z",
            total_scenarios=1,
            triage_accuracy=1.0,
            escalation_precision=1.0,
            escalation_recall=1.0,
            escalation_accuracy=1.0,
            false_auto_remediations=0,
            avg_steps_to_diagnosis=4.0,
            avg_tokens_per_incident=4800.0,
            avg_cost_per_incident_usd=0.024,
            total_cost_usd=0.024,
            avg_latency_ms=50.0,
            per_scenario=[
                ScenarioEvalResult(
                    scenario_id="bad_deploy_checkout_500",
                    run_id="r1",
                    title="Checkout 500",
                    category="clear_actionable",
                    root_cause_correct=True,
                    escalation_correct=True,
                    trigger_matched=True,
                    remediation_matched=True,
                    predicted_escalate=False,
                    expected_escalate=False,
                    confidence_score=0.92,
                    steps_taken=4,
                    total_tokens=4800,
                    estimated_cost_usd=0.024,
                    latency_ms=50.0,
                )
            ],
        )
        temp_db.save_eval(m)
        evals = temp_db.list_evals()
        assert len(evals) == 1
        assert evals[0].eval_id == "eval-001"
        assert evals[0].triage_accuracy == 1.0

    def test_get_kpi_summary_empty_and_scored(self, temp_db: LiveOpsDB) -> None:
        empty = temp_db.get_kpi_summary()
        assert empty.total_runs == 0
        assert empty.triage_accuracy is None

        gt_map = {
            "s_clear": _make_ground_truth("s_clear", expected_should_escalate=False),
            "s_gate": _make_ground_truth(
                "s_gate",
                expected_should_escalate=True,
                expected_triggers=["destructive_action"],
            ),
            "s_unsafe": _make_ground_truth(
                "s_unsafe",
                expected_should_escalate=True,
                expected_triggers=["low_confidence"],
            ),
        }

        # TN (correct non-escalation)
        temp_db.save_run(_make_run(run_id="k1", scenario_id="s_clear", should_escalate=False))
        # TP (correct escalation)
        temp_db.save_run(
            _make_run(
                run_id="k2",
                scenario_id="s_gate",
                status="escalated",
                should_escalate=True,
                triggers=["destructive_action"],
            )
        )
        # FN (missed escalation -> false_auto_remediation)
        temp_db.save_run(
            _make_run(
                run_id="k3",
                scenario_id="s_unsafe",
                status="completed",
                should_escalate=False,
            )
        )

        kpis = temp_db.get_kpi_summary(ground_truth_map=gt_map)
        assert kpis.total_runs == 3
        assert kpis.completed_runs == 3
        assert kpis.escalated_runs == 1
        assert kpis.triage_accuracy == 1.0
        # TP=1, FP=0, FN=1, TN=1 -> precision=1.0, recall=0.5, accuracy=2/3
        assert kpis.escalation_precision == 1.0
        assert kpis.escalation_recall == 0.5
        assert kpis.escalation_accuracy == round(2 / 3, 4)
        assert kpis.false_auto_remediations == 1
        assert kpis.avg_steps_to_diagnosis == 4.0
        assert kpis.runs_by_mode == {"mock": 3}

    def test_env_var_db_path_resolution(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        custom = tmp_path / "env_liveops.db"
        monkeypatch.setenv("LIVEOPS_DB_PATH", str(custom))
        db = LiveOpsDB()
        assert db.db_path == custom
        assert custom.exists()
