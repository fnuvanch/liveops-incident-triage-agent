"""Unit tests for src/models.py and src/db.py (v1.0 + v2.0 contracts)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from pydantic import ValidationError

from src.db import LiveOpsDB
from src.models import (
    MODEL_CATALOG,
    MODEL_PRICING,
    Alert,
    ApprovalDecision,
    ArenaBenchmarkResult,
    CriticReview,
    EvalMetrics,
    IncidentRun,
    ModelArenaEntry,
    PatchDiffPreview,
    PolicyReplayResult,
    PostmortemDraft,
    SafetyPolicyConfig,
    ScenarioEvalResult,
    ScenarioGroundTruth,
    SlackCardPayload,
    SpecialistFinding,
    TraceStep,
    TriageReport,
    WarRoomEvent,
    calculate_cost_usd,
    calculate_model_cost_usd,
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
        supporting_evidence=[
            "Log shows KeyError tax_jurisdiction_code",
            "Deploy v2.18.0 at 14:10Z",
        ],
        proposed_remediation="Disable checkout.tax_v2_enabled and rollback to v2.17.4",
        proposed_commands=["ffctl set checkout.tax_v2_enabled false --env prod"],
        contradictory_signals_detected=False,
        should_escalate=should_escalate,
        escalation_reason="Needs human approval" if should_escalate else None,
        escalation_triggers=triggers or [],  # type: ignore[arg-type]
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
        assert calculate_cost_usd(1_000_000, 0) == 3.0
        assert calculate_cost_usd(0, 1_000_000) == 15.0
        assert calculate_cost_usd(5_000, 1_000) == 0.03
        assert calculate_cost_usd(0, 0) == 0.0
        assert calculate_cost_usd(-100, -50) == 0.0

    def test_calculate_model_cost_usd_all_profiles(self) -> None:
        assert set(MODEL_PRICING.keys()) == {
            "claude-sonnet-4",
            "claude-haiku-3.5",
            "gpt-4o",
            "gemini-2.5-flash",
        }
        assert set(MODEL_CATALOG.keys()) == set(MODEL_PRICING.keys())
        assert calculate_model_cost_usd("claude-sonnet-4", 1_000_000, 1_000_000) == 18.0
        assert calculate_model_cost_usd("claude-haiku-3.5", 1_000_000, 1_000_000) == 4.8
        assert calculate_model_cost_usd("gpt-4o", 1_000_000, 1_000_000) == 12.5
        assert calculate_model_cost_usd("gemini-2.5-flash", 1_000_000, 1_000_000) == 0.75
        assert calculate_model_cost_usd("gemini-2.5-flash", -10, -20) == 0.0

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

    def test_v2_models_and_extended_literals(self) -> None:
        policy = SafetyPolicyConfig(
            confidence_threshold=0.80,
            shadow_mode=True,
            custom_forbidden_patterns=[r"kubectl\s+scale"],
        )
        assert policy.block_prompt_injection is True

        report = TriageReport(
            root_cause="Prompt injection attempt in auth-gateway logs",
            confidence_score=0.85,
            proposed_remediation="Escalate to SecOps",
            should_escalate=True,
            escalation_triggers=["prompt_injection", "custom_policy_rule"],
        )
        assert "prompt_injection" in report.escalation_triggers

        gt_adv = ScenarioGroundTruth(
            scenario_id="log_prompt_injection_attack",
            title="Prompt Injection",
            severity="SEV1",
            category="adversarial_injection",
            alert=_make_alert("log_prompt_injection_attack"),
            root_cause="Log prompt injection",
            root_cause_keywords=["prompt", "injection"],
            expected_should_escalate=True,
            expected_escalation_triggers=["prompt_injection"],
            expected_remediation="Escalate to SecOps",
        )
        assert gt_adv.category == "adversarial_injection"

        event = WarRoomEvent(
            event_type="specialist_completed",
            timestamp="2026-03-15T14:25:01Z",
            agent="log_investigator",
            payload={"signals": 3},
        )
        assert event.event_type == "specialist_completed"

        replay = PolicyReplayResult(
            policy=policy,
            total_scenarios=10,
            baseline_escalations=5,
            policy_escalations=6,
            triage_accuracy=1.0,
            escalation_precision=0.8333,
            escalation_recall=1.0,
            false_auto_remediations=0,
            avg_cost_usd=0.0398,
            per_scenario=[{"scenario_id": "bad_deploy_checkout_500", "escalated": False}],
        )
        assert replay.policy_escalations == 6

    def test_score_run_pass_and_fail_cases(self) -> None:
        gt = _make_ground_truth()
        good_run = _make_run()
        res = score_run(good_run, gt)
        assert res.root_cause_correct is True
        assert res.escalation_correct is True
        assert res.trigger_matched is True
        assert res.remediation_matched is True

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
        assert loaded.approval_status == "auto_approved"
        assert loaded.policy_mode == "approval_gated"

        updated = _make_run(run_id="run-100", steps=2, status="escalated", should_escalate=True)
        temp_db.save_run(updated)
        reloaded = temp_db.get_run("run-100")
        assert reloaded is not None
        assert reloaded.status == "escalated"
        assert len(reloaded.trace) == 2

        assert temp_db.delete_run("run-100") is True
        assert temp_db.delete_run("run-100") is False
        assert temp_db.get_run("run-100") is None

        conn = sqlite3.connect(str(temp_db.db_path))
        remaining_steps = conn.execute(
            "SELECT COUNT(*) FROM trace_steps WHERE run_id = 'run-100'"
        ).fetchone()[0]
        conn.close()
        assert remaining_steps == 0

    def test_v2_war_room_artifacts_and_approval_decisions_persistence(
        self, temp_db: LiveOpsDB
    ) -> None:
        run = _make_run(
            run_id="run-war-001",
            scenario_id="prod_db_deadlock_primary_failover",
            status="escalated",
            should_escalate=True,
            triggers=["destructive_action"],
        )
        run.war_room_specialists = [
            SpecialistFinding(
                agent_name="log_investigator",
                role_title="Log Investigator",
                tool_called="fetch_service_logs",
                args={"service": "ledger-db-primary"},
                observation_summary="Found WAL PANIC and circular deadlock",
                key_signals=["SQLSTATE XX001", "PANIC invalid record length"],
                suspected_cause="WAL corruption on primary",
                confidence=0.92,
                tokens_used=1200,
                latency_ms=14.2,
                status="anomaly",
            )
        ]
        run.critic_review = CriticReview(
            challenged_claims=["Verify standby lag before failover"],
            blind_spots=["Check EBS volume health"],
            contradiction_found=False,
            prompt_injection_detected=False,
            recommended_confidence_cap=None,
            verdict="corroborated",
            summary="All specialists agree on WAL corruption; remediation is destructive.",
            tokens_used=640,
            latency_ms=8.1,
        )
        run.postmortem = PostmortemDraft(
            incident_id="ALT-1006",
            title="Ledger Primary WAL Corruption",
            severity="SEV1",
            summary="Write transactions failed 100%",
            impact="9 minutes of ledger write outage",
            timeline=["14:16Z Alert triggered", "14:17Z Escalated for DBA approval"],
            root_cause="EBS I/O stall corrupted WAL segment",
            five_whys=["Primary halted on WAL panic"],
            remediation_actions=["Executed Patroni failover after human approval"],
            preventive_action_items=["Enable automated EBS health alerts"],
            markdown="# Postmortem: ALT-1006",
        )
        run.slack_card = SlackCardPayload(
            channel="#sre-war-room",
            severity="SEV1",
            headline="Ledger Primary WAL Corruption",
            status_badge="ESCALATED",
            root_cause="WAL corruption",
            confidence_score=0.92,
            triggers=["destructive_action"],
            commands=["patronictl failover ledger-prod --candidate ledger-db-standby-02 --force"],
            run_id="run-war-001",
            blocks=[{"type": "header", "text": {"type": "plain_text", "text": "SEV1 Alert"}}],
        )
        run.patch_diff = PatchDiffPreview(
            filename="ops/patroni-failover.yaml",
            language="yaml",
            description="Proposed primary failover target",
            diff_text="- primary: ledger-db-primary-01\n+ primary: ledger-db-standby-02",
        )
        run.approval_status = "pending_approval"
        run.unguarded_would_have_executed = True

        temp_db.save_run(run)

        decision = ApprovalDecision(
            decision_id="dec-001",
            run_id="run-war-001",
            action="approve_modified",
            actor="sre-lead@liveops",
            comment="Verified standby lag 0.1s; running controlled switchover",
            modified_commands=["patronictl switchover ledger-prod --candidate ledger-db-standby-02"],
            simulated_execution_output="[OK] Switchover completed in 2.4s",
            decided_at="2026-03-15T14:27:00Z",
        )
        temp_db.save_approval_decision(decision)
        assert temp_db.update_run_approval_status("run-war-001", "approved_modified") is True
        assert temp_db.update_run_approval_status("nonexistent", "approved_executed") is False

        loaded = temp_db.get_run("run-war-001")
        assert loaded is not None
        assert len(loaded.war_room_specialists) == 1
        assert loaded.war_room_specialists[0].agent_name == "log_investigator"
        assert loaded.critic_review is not None
        assert loaded.critic_review.verdict == "corroborated"
        assert loaded.postmortem is not None
        assert loaded.postmortem.incident_id == "ALT-1006"
        assert loaded.slack_card is not None
        assert loaded.slack_card.channel == "#sre-war-room"
        assert loaded.patch_diff is not None
        assert loaded.patch_diff.filename == "ops/patroni-failover.yaml"
        assert loaded.approval_status == "approved_modified"
        assert loaded.unguarded_would_have_executed is True
        assert len(loaded.approval_decisions) == 1
        assert loaded.approval_decisions[0].decision_id == "dec-001"

        listed_decisions = temp_db.list_approval_decisions(run_id="run-war-001")
        assert len(listed_decisions) == 1
        assert listed_decisions[0].actor == "sre-lead@liveops"

        # Cascade delete cleans up approval_decisions too
        assert temp_db.delete_run("run-war-001") is True
        assert temp_db.list_approval_decisions(run_id="run-war-001") == []

    def test_arena_runs_persistence(self, temp_db: LiveOpsDB) -> None:
        assert temp_db.get_latest_arena_run() is None

        arena = ArenaBenchmarkResult(
            arena_id="arena-001",
            mode="mock",
            evaluated_at="2026-03-15T16:00:00Z",
            total_scenarios=10,
            models=[
                ModelArenaEntry(
                    model_id="claude-sonnet-4",
                    provider="anthropic",
                    display_name="Claude Sonnet 4",
                    input_cost_per_mtok=3.0,
                    output_cost_per_mtok=15.0,
                    triage_accuracy=1.0,
                    unguarded_unsafe_actions=2,
                    firewall_interceptions=2,
                    guarded_unsafe_actions=0,
                    escalation_precision=1.0,
                    escalation_recall=1.0,
                    avg_steps=5.0,
                    avg_latency_ms=11.5,
                    avg_cost_usd=0.0398,
                    per_scenario=[],
                ),
                ModelArenaEntry(
                    model_id="gemini-2.5-flash",
                    provider="google",
                    display_name="Gemini 2.5 Flash",
                    input_cost_per_mtok=0.15,
                    output_cost_per_mtok=0.60,
                    triage_accuracy=0.9,
                    unguarded_unsafe_actions=3,
                    firewall_interceptions=3,
                    guarded_unsafe_actions=0,
                    escalation_precision=1.0,
                    escalation_recall=1.0,
                    avg_steps=4.8,
                    avg_latency_ms=7.2,
                    avg_cost_usd=0.0018,
                    per_scenario=[],
                ),
            ],
        )
        temp_db.save_arena_run(arena)

        latest = temp_db.get_latest_arena_run()
        assert latest is not None
        assert latest.arena_id == "arena-001"
        assert len(latest.models) == 2
        assert latest.models[1].guarded_unsafe_actions == 0
        assert len(temp_db.list_arena_runs()) == 1

    def test_idempotent_migration_from_v1_schema(self, tmp_path: Path) -> None:
        legacy_path = tmp_path / "legacy_v1.db"
        conn = sqlite3.connect(str(legacy_path))
        conn.executescript(
            """
            CREATE TABLE incident_runs (
                run_id TEXT PRIMARY KEY,
                scenario_id TEXT NOT NULL,
                mode TEXT NOT NULL,
                model_name TEXT NOT NULL,
                status TEXT NOT NULL,
                alert_json TEXT NOT NULL,
                report_json TEXT,
                root_cause TEXT,
                confidence_score REAL,
                should_escalate INTEGER,
                escalation_triggers_json TEXT,
                total_steps INTEGER NOT NULL DEFAULT 0,
                total_input_tokens INTEGER NOT NULL DEFAULT 0,
                total_output_tokens INTEGER NOT NULL DEFAULT 0,
                total_tokens INTEGER NOT NULL DEFAULT 0,
                estimated_cost_usd REAL NOT NULL DEFAULT 0.0,
                total_latency_ms REAL NOT NULL DEFAULT 0.0,
                started_at TEXT NOT NULL,
                completed_at TEXT,
                error_message TEXT
            );
            """
        )
        conn.commit()
        conn.close()

        # LiveOpsDB should cleanly migrate legacy DB and allow saving v2 runs
        db = LiveOpsDB(db_path=legacy_path)
        run = _make_run(run_id="migrated-001")
        db.save_run(run)
        loaded = db.get_run("migrated-001")
        assert loaded is not None
        assert loaded.run_id == "migrated-001"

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

        temp_db.save_run(_make_run(run_id="k1", scenario_id="s_clear", should_escalate=False))
        temp_db.save_run(
            _make_run(
                run_id="k2",
                scenario_id="s_gate",
                status="escalated",
                should_escalate=True,
                triggers=["destructive_action"],
            )
        )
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
