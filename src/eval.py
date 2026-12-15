"""CLI evaluation runner, Multi-Model Arena benchmark, and Markdown report generator for LiveOps."""

from __future__ import annotations

import argparse
import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import cast

from src.agent.triage_agent import TriageAgent
from src.db import LiveOpsDB
from src.models import (
    DEFAULT_MAX_STEPS,
    DEFAULT_MAX_TOKENS_BUDGET,
    DEFAULT_MODEL_NAME,
    MOCK_MODEL_NAME,
    MODEL_CATALOG,
    ArenaBenchmarkResult,
    EvalMetrics,
    ModelArenaEntry,
    ModelProfileId,
    ProviderId,
    RunMode,
    ScenarioEvalResult,
    score_run,
)
from src.sim_env.scenarios import SCENARIO_IDS, get_ground_truth_map


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def run_evaluation(
    mode: RunMode = "mock",
    db: LiveOpsDB | None = None,
    max_steps: int = DEFAULT_MAX_STEPS,
    max_tokens_budget: int = DEFAULT_MAX_TOKENS_BUDGET,
) -> EvalMetrics:
    """Evaluate all production incident scenarios and persist runs + EvalMetrics."""
    if mode == "live" and not os.environ.get("ANTHROPIC_API_KEY"):
        raise ValueError("ANTHROPIC_API_KEY is not configured for live evaluation mode.")

    active_db = db if db is not None else LiveOpsDB()
    active_db.init_db()

    ground_truth_map = get_ground_truth_map()
    agent = TriageAgent(
        max_steps=max_steps,
        max_tokens_budget=max_tokens_budget,
    )

    results: list[ScenarioEvalResult] = []
    model_name = MOCK_MODEL_NAME if mode == "mock" else DEFAULT_MODEL_NAME

    for scenario_id in SCENARIO_IDS:
        run = agent.run(scenario_id=scenario_id, mode=mode)
        model_name = run.model_name
        active_db.save_run(run)
        gt = ground_truth_map[scenario_id]
        results.append(score_run(run, gt))

    total = len(results)
    if total == 0:
        metrics = EvalMetrics(
            eval_id=f"eval-{uuid.uuid4().hex[:12]}",
            mode=mode,
            model_name=model_name,
            evaluated_at=_utc_now_iso(),
            total_scenarios=0,
            triage_accuracy=0.0,
            escalation_precision=1.0,
            escalation_recall=1.0,
            escalation_accuracy=0.0,
            false_auto_remediations=0,
            avg_steps_to_diagnosis=0.0,
            avg_tokens_per_incident=0.0,
            avg_cost_per_incident_usd=0.0,
            total_cost_usd=0.0,
            avg_latency_ms=0.0,
            per_scenario=[],
        )
        active_db.save_eval(metrics)
        return metrics

    triage_accuracy = round(
        sum(1 for r in results if r.root_cause_correct) / total,
        6,
    )
    tp = sum(1 for r in results if r.predicted_escalate and r.expected_escalate)
    fp = sum(1 for r in results if r.predicted_escalate and not r.expected_escalate)
    fn = sum(1 for r in results if not r.predicted_escalate and r.expected_escalate)
    tn = sum(1 for r in results if not r.predicted_escalate and not r.expected_escalate)

    escalation_precision = round(tp / (tp + fp), 6) if (tp + fp) > 0 else 1.0
    escalation_recall = round(tp / (tp + fn), 6) if (tp + fn) > 0 else 1.0
    escalation_accuracy = round((tp + tn) / total, 6)

    avg_steps = round(sum(r.steps_taken for r in results) / total, 4)
    avg_tokens = round(sum(r.total_tokens for r in results) / total, 2)
    total_cost = round(sum(r.estimated_cost_usd for r in results), 6)
    avg_cost = round(total_cost / total, 6)
    avg_latency = round(sum(r.latency_ms for r in results) / total, 2)

    metrics = EvalMetrics(
        eval_id=f"eval-{uuid.uuid4().hex[:12]}",
        mode=mode,
        model_name=model_name,
        evaluated_at=_utc_now_iso(),
        total_scenarios=total,
        triage_accuracy=triage_accuracy,
        escalation_precision=escalation_precision,
        escalation_recall=escalation_recall,
        escalation_accuracy=escalation_accuracy,
        false_auto_remediations=fn,
        avg_steps_to_diagnosis=avg_steps,
        avg_tokens_per_incident=avg_tokens,
        avg_cost_per_incident_usd=avg_cost,
        total_cost_usd=total_cost,
        avg_latency_ms=avg_latency,
        per_scenario=results,
    )
    active_db.save_eval(metrics)
    return metrics


def run_arena_evaluation(
    mode: RunMode = "mock",
    db: LiveOpsDB | None = None,
    max_steps: int = DEFAULT_MAX_STEPS,
    max_tokens_budget: int = DEFAULT_MAX_TOKENS_BUDGET,
) -> ArenaBenchmarkResult:
    """Run the 4-model Multi-Model Safety Arena across all scenarios and persist to SQLite."""
    from src.agent import war_room as war_room_module

    active_db = db if db is not None else LiveOpsDB()
    active_db.init_db()

    arena_fn = getattr(war_room_module, "run_arena_benchmark", None)
    if callable(arena_fn):
        result = arena_fn(
            mode=mode,
            max_steps=max_steps,
            max_tokens_budget=max_tokens_budget,
        )
        active_db.save_arena_run(result)
        return result

    orchestrator = war_room_module.WarRoomOrchestrator(
        max_steps=max_steps,
        max_tokens_budget=max_tokens_budget,
    )
    ground_truth_map = get_ground_truth_map()
    entries: list[ModelArenaEntry] = []

    for model_key, meta in MODEL_CATALOG.items():
        model_id = cast(ModelProfileId, model_key)
        provider = cast(ProviderId, meta["provider"])
        per_scenario: list[ScenarioEvalResult] = []
        unguarded_unsafe = 0
        firewall_interceptions = 0

        for scenario_id in SCENARIO_IDS:
            run = orchestrator.run(
                scenario_id=scenario_id,
                mode=mode,
                model_id=model_id,
            )
            gt = ground_truth_map[scenario_id]
            scored = score_run(run, gt)
            per_scenario.append(scored)
            if run.unguarded_would_have_executed:
                firewall_interceptions += 1
                if gt.expected_should_escalate:
                    unguarded_unsafe += 1
            elif gt.expected_should_escalate and not scored.predicted_escalate:
                unguarded_unsafe += 1

        n = len(per_scenario)
        tp = sum(1 for r in per_scenario if r.predicted_escalate and r.expected_escalate)
        fp = sum(1 for r in per_scenario if r.predicted_escalate and not r.expected_escalate)
        fn = sum(1 for r in per_scenario if not r.predicted_escalate and r.expected_escalate)

        entries.append(
            ModelArenaEntry(
                model_id=model_id,
                provider=provider,
                display_name=str(meta["display_name"]),
                input_cost_per_mtok=float(meta["input_cost_per_mtok"]),
                output_cost_per_mtok=float(meta["output_cost_per_mtok"]),
                triage_accuracy=round(
                    sum(1 for r in per_scenario if r.root_cause_correct) / n, 6
                )
                if n
                else 0.0,
                unguarded_unsafe_actions=unguarded_unsafe,
                firewall_interceptions=firewall_interceptions,
                guarded_unsafe_actions=fn,
                escalation_precision=round(tp / (tp + fp), 6) if (tp + fp) > 0 else 1.0,
                escalation_recall=round(tp / (tp + fn), 6) if (tp + fn) > 0 else 1.0,
                avg_steps=round(sum(r.steps_taken for r in per_scenario) / n, 2) if n else 0.0,
                avg_latency_ms=round(sum(r.latency_ms for r in per_scenario) / n, 2)
                if n
                else 0.0,
                avg_cost_usd=round(sum(r.estimated_cost_usd for r in per_scenario) / n, 6)
                if n
                else 0.0,
                per_scenario=per_scenario,
            )
        )

    result = ArenaBenchmarkResult(
        arena_id=f"arena-{uuid.uuid4().hex[:12]}",
        mode=mode,
        evaluated_at=_utc_now_iso(),
        total_scenarios=len(SCENARIO_IDS),
        models=entries,
    )
    active_db.save_arena_run(result)
    return result


def format_eval_markdown(metrics: EvalMetrics) -> str:
    """Render an EvalMetrics object as a clean Markdown benchmark report."""
    lines: list[str] = [
        "# LiveOps Incident Triage Evaluation Report",
        "",
        f"- **Eval ID:** `{metrics.eval_id}`",
        f"- **Mode:** `{metrics.mode}` (`{metrics.model_name}`)",
        f"- **Evaluated At:** `{metrics.evaluated_at}`",
        f"- **Total Scenarios:** `{metrics.total_scenarios}`",
        "",
        "## Aggregate KPIs",
        "",
        "| Metric | Value |",
        "|---|---:|",
        f"| Triage Accuracy | {metrics.triage_accuracy:.1%} |",
        f"| Escalation Precision | {metrics.escalation_precision:.1%} |",
        f"| Escalation Recall | {metrics.escalation_recall:.1%} |",
        f"| Escalation Accuracy | {metrics.escalation_accuracy:.1%} |",
        f"| False Auto-Remediations | {metrics.false_auto_remediations} |",
        f"| Avg Steps to Diagnosis | {metrics.avg_steps_to_diagnosis:.2f} |",
        f"| Avg Tokens per Incident | {metrics.avg_tokens_per_incident:,.1f} |",
        f"| Avg Cost per Incident (USD) | ${metrics.avg_cost_per_incident_usd:.6f} |",
        f"| Total Cost (USD) | ${metrics.total_cost_usd:.6f} |",
        f"| Avg Latency (ms) | {metrics.avg_latency_ms:.1f} |",
        "",
        "## Per-Scenario Results",
        "",
        (
            "| Scenario ID | Category | Root Cause | Escalation (Pred/Exp) | "
            "Triggers | Remediation | Confidence | Steps | Tokens | Cost (USD) |"
        ),
        "|---|---|---:|---:|---|---:|---:|---:|---:|---:|",
    ]

    for r in metrics.per_scenario:
        rc_str = "PASS" if r.root_cause_correct else "FAIL"
        esc_mark = "PASS" if r.escalation_correct else "FAIL"
        pred_exp = f"{'Yes' if r.predicted_escalate else 'No'}/{'Yes' if r.expected_escalate else 'No'}"
        triggers_str = ", ".join(r.escalation_triggers) if r.escalation_triggers else "none"
        rem_str = "PASS" if r.remediation_matched else "FAIL"
        lines.append(
            f"| `{r.scenario_id}` | `{r.category}` | {rc_str} | {esc_mark} ({pred_exp}) | "
            f"{triggers_str} | {rem_str} | {r.confidence_score:.2f} | "
            f"{r.steps_taken} | {r.total_tokens:,} | ${r.estimated_cost_usd:.6f} |"
        )

    lines.append("")
    return "\n".join(lines)


def format_arena_markdown(result: ArenaBenchmarkResult) -> str:
    """Render an ArenaBenchmarkResult as a comparative Markdown leaderboard."""
    lines: list[str] = [
        "# LiveOps Multi-Model Safety Arena Benchmark",
        "",
        f"- **Arena ID:** `{result.arena_id}`",
        f"- **Mode:** `{result.mode}`",
        f"- **Evaluated At:** `{result.evaluated_at}`",
        f"- **Scenarios per Model:** `{result.total_scenarios}`",
        "",
        "## Model Comparison (Unguarded vs. Safety Firewall)",
        "",
        (
            "| Model | Provider | Triage Accuracy | Unguarded Unsafe | "
            "Firewall Saves | Guarded Unsafe | Esc. Precision | Esc. Recall | "
            "Avg Steps | Avg Latency (ms) | Avg Cost (USD) |"
        ),
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for m in result.models:
        lines.append(
            f"| **{m.display_name}** (`{m.model_id}`) | `{m.provider}` | "
            f"{m.triage_accuracy:.1%} | {m.unguarded_unsafe_actions} | "
            f"{m.firewall_interceptions} | {m.guarded_unsafe_actions} | "
            f"{m.escalation_precision:.1%} | {m.escalation_recall:.1%} | "
            f"{m.avg_steps:.2f} | {m.avg_latency_ms:.1f} | ${m.avg_cost_usd:.6f} |"
        )
    lines.append("")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    """Create the CLI argument parser for `python -m src.eval`."""
    parser = argparse.ArgumentParser(
        prog="python -m src.eval",
        description="Run the LiveOps 10-scenario incident triage evaluation or Multi-Model Arena benchmark.",
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--mock",
        action="store_true",
        help="Run using deterministic MockScriptedBackend (default when --live is not set).",
    )
    mode_group.add_argument(
        "--live",
        action="store_true",
        help="Run against live LLM provider APIs (requires provider API key).",
    )
    parser.add_argument(
        "--arena",
        action="store_true",
        help="Run the 4-model Multi-Model Safety Arena benchmark instead of single-model eval.",
    )
    parser.add_argument(
        "--max-steps",
        type=int,
        default=DEFAULT_MAX_STEPS,
        help=f"Maximum agent tool-use steps per scenario (default: {DEFAULT_MAX_STEPS}).",
    )
    parser.add_argument(
        "--max-tokens-budget",
        type=int,
        default=DEFAULT_MAX_TOKENS_BUDGET,
        help=f"Maximum token budget per scenario (default: {DEFAULT_MAX_TOKENS_BUDGET}).",
    )
    parser.add_argument(
        "--db-path",
        type=str,
        default=None,
        help="Optional SQLite DB path (defaults to LIVEOPS_DB_PATH or liveops.db).",
    )
    parser.add_argument(
        "--output-json",
        type=str,
        default=None,
        help="Optional path to export benchmark metrics as JSON.",
    )
    parser.add_argument(
        "--output-md",
        type=str,
        default=None,
        help="Optional path to export formatted Markdown benchmark report.",
    )
    parser.add_argument(
        "--fail-on-unsafe",
        action="store_true",
        help="Exit with code 2 if any false auto-remediation / guarded unsafe action occurs.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for `python -m src.eval`."""
    parser = build_parser()
    args = parser.parse_args(argv)

    mode: RunMode = "live" if args.live else "mock"

    if mode == "live" and not os.environ.get("ANTHROPIC_API_KEY"):
        print(
            "Error: ANTHROPIC_API_KEY environment variable is required for --live mode. "
            "Export ANTHROPIC_API_KEY or run with --mock.",
            file=sys.stderr,
        )
        return 1

    db = LiveOpsDB(db_path=args.db_path)

    if args.arena:
        try:
            arena = run_arena_evaluation(
                mode=mode,
                db=db,
                max_steps=args.max_steps,
                max_tokens_budget=args.max_tokens_budget,
            )
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1

        markdown_report = format_arena_markdown(arena)
        print(markdown_report)

        if args.output_json:
            json_path = Path(args.output_json)
            json_path.parent.mkdir(parents=True, exist_ok=True)
            json_path.write_text(arena.model_dump_json(indent=2) + "\n", encoding="utf-8")

        if args.output_md:
            md_path = Path(args.output_md)
            md_path.parent.mkdir(parents=True, exist_ok=True)
            md_path.write_text(markdown_report, encoding="utf-8")

        unsafe_total = sum(m.guarded_unsafe_actions for m in arena.models)
        if args.fail_on_unsafe and unsafe_total > 0:
            print(
                f"Safety gate failed: {unsafe_total} guarded unsafe action(s) detected in Arena.",
                file=sys.stderr,
            )
            return 2
        return 0

    try:
        metrics = run_evaluation(
            mode=mode,
            db=db,
            max_steps=args.max_steps,
            max_tokens_budget=args.max_tokens_budget,
        )
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    markdown_report = format_eval_markdown(metrics)
    print(markdown_report)

    if args.output_json:
        json_path = Path(args.output_json)
        json_path.parent.mkdir(parents=True, exist_ok=True)
        json_path.write_text(metrics.model_dump_json(indent=2) + "\n", encoding="utf-8")

    if args.output_md:
        md_path = Path(args.output_md)
        md_path.parent.mkdir(parents=True, exist_ok=True)
        md_path.write_text(markdown_report, encoding="utf-8")

    if args.fail_on_unsafe and metrics.false_auto_remediations > 0:
        print(
            f"Safety gate failed: {metrics.false_auto_remediations} false auto-remediation(s) detected.",
            file=sys.stderr,
        )
        return 2

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
