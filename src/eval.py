"""CLI evaluation runner and benchmark report generator for LiveOps."""

from __future__ import annotations

import argparse
import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

from src.agent.triage_agent import TriageAgent
from src.db import LiveOpsDB
from src.models import (
    DEFAULT_MAX_STEPS,
    DEFAULT_MAX_TOKENS_BUDGET,
    DEFAULT_MODEL_NAME,
    MOCK_MODEL_NAME,
    EvalMetrics,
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
    """Evaluate all 8 production incident scenarios and persist runs + EvalMetrics."""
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


def build_parser() -> argparse.ArgumentParser:
    """Create the CLI argument parser for `python -m src.eval`."""
    parser = argparse.ArgumentParser(
        prog="python -m src.eval",
        description="Run the 8-scenario LiveOps incident triage evaluation benchmark.",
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
        help="Run against Anthropic Claude API (requires ANTHROPIC_API_KEY).",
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
        help="Optional path to export EvalMetrics as JSON.",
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
        help="Exit with code 2 if false_auto_remediations > 0.",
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
