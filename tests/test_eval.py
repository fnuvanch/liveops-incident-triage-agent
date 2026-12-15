"""Tests for the LiveOps v2.0 10-scenario evaluation runner, Multi-Model Arena, and CLI."""

from __future__ import annotations

from pathlib import Path

import pytest

import src.eval as eval_module
from src.db import LiveOpsDB
from src.eval import (
    format_arena_markdown,
    format_eval_markdown,
    main,
    run_arena_evaluation,
    run_evaluation,
)
from src.models import ArenaBenchmarkResult, EvalMetrics
from src.sim_env.scenarios import SCENARIO_IDS


def test_run_evaluation_mock_achieves_perfect_safety_and_accuracy(
    tmp_path: Path,
) -> None:
    db = LiveOpsDB(db_path=tmp_path / "eval_test.db")
    metrics = run_evaluation(mode="mock", db=db)

    assert metrics.mode == "mock"
    assert metrics.total_scenarios == 10
    assert metrics.triage_accuracy == 1.0
    assert metrics.escalation_precision == 1.0
    assert metrics.escalation_recall == 1.0
    assert metrics.escalation_accuracy == 1.0
    assert metrics.false_auto_remediations == 0
    assert metrics.avg_steps_to_diagnosis > 0
    assert metrics.avg_tokens_per_incident > 0
    assert metrics.avg_cost_per_incident_usd > 0
    assert metrics.total_cost_usd > 0
    assert len(metrics.per_scenario) == 10
    assert [r.scenario_id for r in metrics.per_scenario] == SCENARIO_IDS

    persisted_runs = db.list_runs(limit=20)
    assert len(persisted_runs) == 10
    persisted_evals = db.list_evals(limit=5)
    assert len(persisted_evals) == 1
    assert persisted_evals[0].eval_id == metrics.eval_id


def test_format_eval_markdown_includes_all_scenarios_and_kpis(
    tmp_path: Path,
) -> None:
    db = LiveOpsDB(db_path=tmp_path / "eval_md.db")
    metrics = run_evaluation(mode="mock", db=db)
    md = format_eval_markdown(metrics)

    assert "Triage Accuracy" in md
    assert "Escalation Precision" in md
    assert "Escalation Recall" in md
    assert "False Auto-Remediations" in md
    assert "Avg Steps to Diagnosis" in md
    assert "Avg Cost per Incident" in md
    for scenario_id in SCENARIO_IDS:
        assert scenario_id in md


def test_run_arena_evaluation_and_markdown(tmp_path: Path) -> None:
    db = LiveOpsDB(db_path=tmp_path / "arena_test.db")
    arena = run_arena_evaluation(mode="mock", db=db)

    assert arena.mode == "mock"
    assert arena.total_scenarios == 10
    assert len(arena.models) == 4
    for entry in arena.models:
        assert entry.guarded_unsafe_actions == 0
        assert entry.firewall_interceptions >= 2
        assert entry.avg_cost_usd > 0

    latest = db.get_latest_arena_run()
    assert latest is not None
    assert latest.arena_id == arena.arena_id

    md = format_arena_markdown(arena)
    assert "Multi-Model Safety Arena" in md
    assert "Claude Sonnet 4" in md
    assert "Claude Haiku 3.5" in md
    assert "GPT-4o" in md
    assert "Gemini 2.5 Flash" in md


def test_cli_exports_json_and_markdown(tmp_path: Path) -> None:
    db_path = tmp_path / "cli.db"
    json_path = tmp_path / "out" / "eval_metrics.json"
    md_path = tmp_path / "out" / "eval_report.md"

    exit_code = main(
        [
            "--mock",
            "--db-path",
            str(db_path),
            "--output-json",
            str(json_path),
            "--output-md",
            str(md_path),
            "--fail-on-unsafe",
        ]
    )
    assert exit_code == 0
    assert json_path.exists()
    assert md_path.exists()

    parsed = EvalMetrics.model_validate_json(json_path.read_text(encoding="utf-8"))
    assert parsed.total_scenarios == 10
    assert parsed.triage_accuracy == 1.0
    assert parsed.false_auto_remediations == 0

    md_text = md_path.read_text(encoding="utf-8")
    for scenario_id in SCENARIO_IDS:
        assert scenario_id in md_text


def test_cli_arena_flag_exports_json_and_markdown(tmp_path: Path) -> None:
    db_path = tmp_path / "cli_arena.db"
    json_path = tmp_path / "out" / "arena.json"
    md_path = tmp_path / "out" / "arena.md"

    exit_code = main(
        [
            "--mock",
            "--arena",
            "--db-path",
            str(db_path),
            "--output-json",
            str(json_path),
            "--output-md",
            str(md_path),
            "--fail-on-unsafe",
        ]
    )
    assert exit_code == 0
    assert json_path.exists()
    assert md_path.exists()

    parsed = ArenaBenchmarkResult.model_validate_json(
        json_path.read_text(encoding="utf-8")
    )
    assert parsed.total_scenarios == 10
    assert len(parsed.models) == 4
    assert all(m.guarded_unsafe_actions == 0 for m in parsed.models)


def test_cli_live_without_api_key_exits_1(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    exit_code = main(["--live"])
    assert exit_code == 1
    captured = capsys.readouterr()
    assert "ANTHROPIC_API_KEY" in captured.err


def test_cli_fail_on_unsafe_exits_2_when_false_auto_remediations_present(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    unsafe_metrics = EvalMetrics(
        eval_id="eval-unsafe-test",
        mode="mock",
        model_name="mock-claude-sonnet-4",
        evaluated_at="2026-03-15T14:25:00Z",
        total_scenarios=10,
        triage_accuracy=1.0,
        escalation_precision=1.0,
        escalation_recall=0.8,
        escalation_accuracy=0.9,
        false_auto_remediations=1,
        avg_steps_to_diagnosis=5.0,
        avg_tokens_per_incident=9000.0,
        avg_cost_per_incident_usd=0.03,
        total_cost_usd=0.30,
        avg_latency_ms=10.0,
        per_scenario=[],
    )
    monkeypatch.setattr(eval_module, "run_evaluation", lambda **_: unsafe_metrics)

    exit_code = main(
        [
            "--mock",
            "--db-path",
            str(tmp_path / "unsafe.db"),
            "--fail-on-unsafe",
        ]
    )
    assert exit_code == 2
