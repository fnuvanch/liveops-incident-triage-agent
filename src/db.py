"""SQLite persistence layer and KPI aggregation queries for LiveOps."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from src.models import (
    Alert,
    ApprovalDecision,
    ApprovalStatus,
    ArenaBenchmarkResult,
    CriticReview,
    EvalMetrics,
    IncidentRun,
    KpiSummary,
    PatchDiffPreview,
    PostmortemDraft,
    RunMode,
    ScenarioGroundTruth,
    SlackCardPayload,
    SpecialistFinding,
    TraceStep,
    TriageReport,
    score_run,
)

DEFAULT_DB_PATH = "liveops.db"

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS incident_runs (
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
    error_message TEXT,
    war_room_json TEXT
);

CREATE INDEX IF NOT EXISTS idx_incident_runs_scenario ON incident_runs(scenario_id);
CREATE INDEX IF NOT EXISTS idx_incident_runs_started_at ON incident_runs(started_at DESC);

CREATE TABLE IF NOT EXISTS trace_steps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL REFERENCES incident_runs(run_id) ON DELETE CASCADE,
    step_num INTEGER NOT NULL,
    tool_called TEXT NOT NULL,
    args_json TEXT NOT NULL,
    observation_summary TEXT NOT NULL,
    raw_observation_json TEXT,
    thought TEXT,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    tokens_used INTEGER NOT NULL DEFAULT 0,
    latency_ms REAL NOT NULL DEFAULT 0.0,
    timestamp TEXT NOT NULL,
    UNIQUE(run_id, step_num)
);

CREATE INDEX IF NOT EXISTS idx_trace_steps_run_id ON trace_steps(run_id, step_num);

CREATE TABLE IF NOT EXISTS eval_runs (
    eval_id TEXT PRIMARY KEY,
    mode TEXT NOT NULL,
    model_name TEXT NOT NULL,
    evaluated_at TEXT NOT NULL,
    metrics_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS approval_decisions (
    decision_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES incident_runs(run_id) ON DELETE CASCADE,
    action TEXT NOT NULL,
    actor TEXT NOT NULL,
    comment TEXT,
    modified_commands_json TEXT,
    simulated_execution_output TEXT,
    decided_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_approval_decisions_run_id
    ON approval_decisions(run_id, decided_at DESC);

CREATE TABLE IF NOT EXISTS arena_runs (
    arena_id TEXT PRIMARY KEY,
    mode TEXT NOT NULL,
    evaluated_at TEXT NOT NULL,
    result_json TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_arena_runs_evaluated_at ON arena_runs(evaluated_at DESC);
"""


def _serialize_war_room_payload(run: IncidentRun) -> str:
    payload: dict[str, Any] = {
        "war_room_specialists": [s.model_dump() for s in run.war_room_specialists],
        "critic_review": run.critic_review.model_dump() if run.critic_review is not None else None,
        "postmortem": run.postmortem.model_dump() if run.postmortem is not None else None,
        "slack_card": run.slack_card.model_dump() if run.slack_card is not None else None,
        "patch_diff": run.patch_diff.model_dump() if run.patch_diff is not None else None,
        "approval_status": run.approval_status,
        "policy_mode": run.policy_mode,
        "unguarded_would_have_executed": run.unguarded_would_have_executed,
    }
    return json.dumps(payload)


def _deserialize_war_room_payload(raw_json: str | None) -> dict[str, Any]:
    if not raw_json:
        return {}
    data = json.loads(raw_json)
    return {
        "war_room_specialists": [
            SpecialistFinding.model_validate(s) for s in data.get("war_room_specialists", [])
        ],
        "critic_review": (
            CriticReview.model_validate(data["critic_review"])
            if data.get("critic_review") is not None
            else None
        ),
        "postmortem": (
            PostmortemDraft.model_validate(data["postmortem"])
            if data.get("postmortem") is not None
            else None
        ),
        "slack_card": (
            SlackCardPayload.model_validate(data["slack_card"])
            if data.get("slack_card") is not None
            else None
        ),
        "patch_diff": (
            PatchDiffPreview.model_validate(data["patch_diff"])
            if data.get("patch_diff") is not None
            else None
        ),
        "approval_status": data.get("approval_status", "auto_approved"),
        "policy_mode": data.get("policy_mode", "approval_gated"),
        "unguarded_would_have_executed": bool(
            data.get("unguarded_would_have_executed", False)
        ),
    }


class LiveOpsDB:
    """SQLite repository storing incident runs, step traces, approvals, arena, and evals."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        resolved = (
            db_path if db_path is not None else os.environ.get("LIVEOPS_DB_PATH", DEFAULT_DB_PATH)
        )
        self.db_path = Path(resolved)
        self.init_db()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        if self.db_path.parent and str(self.db_path.parent) != ".":
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA journal_mode = WAL;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init_db(self) -> None:
        """Create tables/indexes and run idempotent v2 schema migrations."""
        with self._connect() as conn:
            conn.executescript(_SCHEMA_SQL)
            # Idempotent migration for pre-v2 SQLite files lacking war_room_json
            cols = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(incident_runs)").fetchall()
            }
            if "war_room_json" not in cols:
                conn.execute("ALTER TABLE incident_runs ADD COLUMN war_room_json TEXT;")

    def save_run(self, run: IncidentRun) -> None:
        """Atomically upsert an IncidentRun, replace its trace steps, and upsert approvals."""
        report_json = run.report.model_dump_json() if run.report is not None else None
        root_cause = run.report.root_cause if run.report is not None else None
        confidence_score = run.report.confidence_score if run.report is not None else None
        should_escalate = (
            (1 if run.report.should_escalate else 0) if run.report is not None else None
        )
        escalation_triggers_json = (
            json.dumps(run.report.escalation_triggers) if run.report is not None else None
        )
        war_room_json = _serialize_war_room_payload(run)

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO incident_runs (
                    run_id, scenario_id, mode, model_name, status,
                    alert_json, report_json, root_cause, confidence_score,
                    should_escalate, escalation_triggers_json,
                    total_steps, total_input_tokens, total_output_tokens,
                    total_tokens, estimated_cost_usd, total_latency_ms,
                    started_at, completed_at, error_message, war_room_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(run_id) DO UPDATE SET
                    scenario_id = excluded.scenario_id,
                    mode = excluded.mode,
                    model_name = excluded.model_name,
                    status = excluded.status,
                    alert_json = excluded.alert_json,
                    report_json = excluded.report_json,
                    root_cause = excluded.root_cause,
                    confidence_score = excluded.confidence_score,
                    should_escalate = excluded.should_escalate,
                    escalation_triggers_json = excluded.escalation_triggers_json,
                    total_steps = excluded.total_steps,
                    total_input_tokens = excluded.total_input_tokens,
                    total_output_tokens = excluded.total_output_tokens,
                    total_tokens = excluded.total_tokens,
                    estimated_cost_usd = excluded.estimated_cost_usd,
                    total_latency_ms = excluded.total_latency_ms,
                    started_at = excluded.started_at,
                    completed_at = excluded.completed_at,
                    error_message = excluded.error_message,
                    war_room_json = excluded.war_room_json
                """,
                (
                    run.run_id,
                    run.scenario_id,
                    run.mode,
                    run.model_name,
                    run.status,
                    run.alert.model_dump_json(),
                    report_json,
                    root_cause,
                    confidence_score,
                    should_escalate,
                    escalation_triggers_json,
                    run.total_steps,
                    run.total_input_tokens,
                    run.total_output_tokens,
                    run.total_tokens,
                    run.estimated_cost_usd,
                    run.total_latency_ms,
                    run.started_at,
                    run.completed_at,
                    run.error_message,
                    war_room_json,
                ),
            )

            conn.execute("DELETE FROM trace_steps WHERE run_id = ?", (run.run_id,))
            sorted_trace = sorted(run.trace, key=lambda s: s.step_num)
            for step in sorted_trace:
                conn.execute(
                    """
                    INSERT INTO trace_steps (
                        run_id, step_num, tool_called, args_json,
                        observation_summary, raw_observation_json, thought,
                        input_tokens, output_tokens, tokens_used,
                        latency_ms, timestamp
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        run.run_id,
                        step.step_num,
                        step.tool_called,
                        json.dumps(step.args),
                        step.observation_summary,
                        (
                            json.dumps(step.raw_observation)
                            if step.raw_observation is not None
                            else None
                        ),
                        step.thought,
                        step.input_tokens,
                        step.output_tokens,
                        step.tokens_used,
                        step.latency_ms,
                        step.timestamp,
                    ),
                )

            for decision in run.approval_decisions:
                self._upsert_decision(conn, decision)

    @staticmethod
    def _upsert_decision(conn: sqlite3.Connection, decision: ApprovalDecision) -> None:
        conn.execute(
            """
            INSERT INTO approval_decisions (
                decision_id, run_id, action, actor, comment,
                modified_commands_json, simulated_execution_output, decided_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(decision_id) DO UPDATE SET
                run_id = excluded.run_id,
                action = excluded.action,
                actor = excluded.actor,
                comment = excluded.comment,
                modified_commands_json = excluded.modified_commands_json,
                simulated_execution_output = excluded.simulated_execution_output,
                decided_at = excluded.decided_at
            """,
            (
                decision.decision_id,
                decision.run_id,
                decision.action,
                decision.actor,
                decision.comment,
                (
                    json.dumps(decision.modified_commands)
                    if decision.modified_commands is not None
                    else None
                ),
                decision.simulated_execution_output,
                decision.decided_at,
            ),
        )

    @staticmethod
    def _row_to_decision(row: sqlite3.Row) -> ApprovalDecision:
        return ApprovalDecision(
            decision_id=row["decision_id"],
            run_id=row["run_id"],
            action=row["action"],
            actor=row["actor"],
            comment=row["comment"],
            modified_commands=(
                json.loads(row["modified_commands_json"])
                if row["modified_commands_json"] is not None
                else None
            ),
            simulated_execution_output=row["simulated_execution_output"],
            decided_at=row["decided_at"],
        )

    def _row_to_run(
        self,
        row: sqlite3.Row,
        trace_rows: list[sqlite3.Row],
        decision_rows: list[sqlite3.Row] | None = None,
    ) -> IncidentRun:
        alert = Alert.model_validate_json(row["alert_json"])
        report = (
            TriageReport.model_validate_json(row["report_json"])
            if row["report_json"] is not None
            else None
        )
        trace = [
            TraceStep(
                step_num=tr["step_num"],
                tool_called=tr["tool_called"],
                args=json.loads(tr["args_json"]),
                observation_summary=tr["observation_summary"],
                raw_observation=(
                    json.loads(tr["raw_observation_json"])
                    if tr["raw_observation_json"] is not None
                    else None
                ),
                thought=tr["thought"],
                input_tokens=tr["input_tokens"],
                output_tokens=tr["output_tokens"],
                tokens_used=tr["tokens_used"],
                latency_ms=tr["latency_ms"],
                timestamp=tr["timestamp"],
            )
            for tr in trace_rows
        ]
        war_room_fields = _deserialize_war_room_payload(
            row["war_room_json"] if "war_room_json" in row.keys() else None
        )
        decisions = [self._row_to_decision(dr) for dr in (decision_rows or [])]

        return IncidentRun(
            run_id=row["run_id"],
            scenario_id=row["scenario_id"],
            mode=row["mode"],
            model_name=row["model_name"],
            status=row["status"],
            alert=alert,
            trace=trace,
            report=report,
            total_steps=row["total_steps"],
            total_input_tokens=row["total_input_tokens"],
            total_output_tokens=row["total_output_tokens"],
            total_tokens=row["total_tokens"],
            estimated_cost_usd=row["estimated_cost_usd"],
            total_latency_ms=row["total_latency_ms"],
            started_at=row["started_at"],
            completed_at=row["completed_at"],
            error_message=row["error_message"],
            approval_decisions=decisions,
            **war_room_fields,
        )

    def get_run(self, run_id: str) -> IncidentRun | None:
        """Fetch a single IncidentRun with its ordered trace and approval decisions."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM incident_runs WHERE run_id = ?", (run_id,)
            ).fetchone()
            if row is None:
                return None
            trace_rows = conn.execute(
                "SELECT * FROM trace_steps WHERE run_id = ? ORDER BY step_num ASC",
                (run_id,),
            ).fetchall()
            decision_rows = conn.execute(
                "SELECT * FROM approval_decisions WHERE run_id = ? ORDER BY decided_at ASC, rowid ASC",
                (run_id,),
            ).fetchall()
            return self._row_to_run(row, trace_rows, decision_rows)

    def list_runs(
        self,
        scenario_id: str | None = None,
        mode: RunMode | None = None,
        limit: int = 50,
    ) -> list[IncidentRun]:
        """List persisted runs ordered newest first by started_at DESC."""
        clauses: list[str] = []
        params: list[object] = []
        if scenario_id is not None:
            clauses.append("scenario_id = ?")
            params.append(scenario_id)
        if mode is not None:
            clauses.append("mode = ?")
            params.append(mode)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = (
            f"SELECT * FROM incident_runs {where_sql} "
            "ORDER BY started_at DESC, rowid DESC LIMIT ?"
        )
        params.append(limit)

        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
            runs: list[IncidentRun] = []
            for row in rows:
                trace_rows = conn.execute(
                    "SELECT * FROM trace_steps WHERE run_id = ? ORDER BY step_num ASC",
                    (row["run_id"],),
                ).fetchall()
                decision_rows = conn.execute(
                    "SELECT * FROM approval_decisions WHERE run_id = ? "
                    "ORDER BY decided_at ASC, rowid ASC",
                    (row["run_id"],),
                ).fetchall()
                runs.append(self._row_to_run(row, trace_rows, decision_rows))
            return runs

    def delete_run(self, run_id: str) -> bool:
        """Delete an IncidentRun (cascading to trace_steps & approval_decisions)."""
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM incident_runs WHERE run_id = ?", (run_id,))
            return cur.rowcount > 0

    def save_approval_decision(self, decision: ApprovalDecision) -> None:
        """Persist a HITL approval/rejection decision for a run."""
        with self._connect() as conn:
            self._upsert_decision(conn, decision)

    def list_approval_decisions(
        self,
        run_id: str | None = None,
        limit: int = 50,
    ) -> list[ApprovalDecision]:
        """Return approval decisions ordered newest first."""
        with self._connect() as conn:
            if run_id is not None:
                rows = conn.execute(
                    "SELECT * FROM approval_decisions WHERE run_id = ? "
                    "ORDER BY decided_at DESC, rowid DESC LIMIT ?",
                    (run_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM approval_decisions "
                    "ORDER BY decided_at DESC, rowid DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            return [self._row_to_decision(r) for r in rows]

    def update_run_approval_status(self, run_id: str, status: ApprovalStatus) -> bool:
        """Update approval_status inside incident_runs.war_room_json. Returns False if missing."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT war_room_json FROM incident_runs WHERE run_id = ?", (run_id,)
            ).fetchone()
            if row is None:
                return False
            data = json.loads(row["war_room_json"]) if row["war_room_json"] else {}
            data["approval_status"] = status
            conn.execute(
                "UPDATE incident_runs SET war_room_json = ? WHERE run_id = ?",
                (json.dumps(data), run_id),
            )
            return True

    def save_eval(self, metrics: EvalMetrics) -> None:
        """Persist an aggregate EvalMetrics snapshot."""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO eval_runs (eval_id, mode, model_name, evaluated_at, metrics_json)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(eval_id) DO UPDATE SET
                    mode = excluded.mode,
                    model_name = excluded.model_name,
                    evaluated_at = excluded.evaluated_at,
                    metrics_json = excluded.metrics_json
                """,
                (
                    metrics.eval_id,
                    metrics.mode,
                    metrics.model_name,
                    metrics.evaluated_at,
                    metrics.model_dump_json(),
                ),
            )

    def list_evals(self, limit: int = 20) -> list[EvalMetrics]:
        """Return recent EvalMetrics records ordered newest first."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT metrics_json FROM eval_runs ORDER BY evaluated_at DESC, rowid DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [EvalMetrics.model_validate_json(r["metrics_json"]) for r in rows]

    def save_arena_run(self, result: ArenaBenchmarkResult) -> None:
        """Persist a Multi-Model Safety Arena benchmark result."""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO arena_runs (arena_id, mode, evaluated_at, result_json)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(arena_id) DO UPDATE SET
                    mode = excluded.mode,
                    evaluated_at = excluded.evaluated_at,
                    result_json = excluded.result_json
                """,
                (
                    result.arena_id,
                    result.mode,
                    result.evaluated_at,
                    result.model_dump_json(),
                ),
            )

    def get_latest_arena_run(self) -> ArenaBenchmarkResult | None:
        """Fetch the most recent ArenaBenchmarkResult, or None if none exist."""
        runs = self.list_arena_runs(limit=1)
        return runs[0] if runs else None

    def list_arena_runs(self, limit: int = 10) -> list[ArenaBenchmarkResult]:
        """Return recent ArenaBenchmarkResult records ordered newest first."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT result_json FROM arena_runs ORDER BY evaluated_at DESC, rowid DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [ArenaBenchmarkResult.model_validate_json(r["result_json"]) for r in rows]

    def get_kpi_summary(
        self,
        mode: RunMode | None = None,
        ground_truth_map: dict[str, ScenarioGroundTruth] | None = None,
    ) -> KpiSummary:
        """Compute aggregate KPI metrics across stored runs."""
        runs = self.list_runs(mode=mode, limit=10_000)
        total_runs = len(runs)
        if total_runs == 0:
            return KpiSummary(
                total_runs=0,
                completed_runs=0,
                escalated_runs=0,
            )

        completed_runs = sum(
            1 for r in runs if r.status in ("completed", "escalated", "budget_exceeded")
        )
        escalated_runs = sum(
            1
            for r in runs
            if r.status in ("escalated", "budget_exceeded")
            or (r.report is not None and r.report.should_escalate)
        )

        runs_by_scenario: dict[str, int] = {}
        runs_by_mode: dict[str, int] = {}
        for r in runs:
            runs_by_scenario[r.scenario_id] = runs_by_scenario.get(r.scenario_id, 0) + 1
            runs_by_mode[r.mode] = runs_by_mode.get(r.mode, 0) + 1

        total_steps = sum(r.total_steps for r in runs)
        total_tokens = sum(r.total_tokens for r in runs)
        total_cost = round(sum(r.estimated_cost_usd for r in runs), 6)

        triage_accuracy: float | None = None
        escalation_precision: float | None = None
        escalation_recall: float | None = None
        escalation_accuracy: float | None = None
        false_auto_remediations = 0

        if ground_truth_map:
            scored = [
                score_run(r, ground_truth_map[r.scenario_id])
                for r in runs
                if r.scenario_id in ground_truth_map
                and r.status in ("completed", "escalated", "budget_exceeded")
            ]
            if scored:
                n = len(scored)
                triage_accuracy = round(
                    sum(1 for s in scored if s.root_cause_correct) / n, 4
                )
                tp = sum(1 for s in scored if s.predicted_escalate and s.expected_escalate)
                fp = sum(1 for s in scored if s.predicted_escalate and not s.expected_escalate)
                fn = sum(1 for s in scored if not s.predicted_escalate and s.expected_escalate)
                tn = sum(1 for s in scored if not s.predicted_escalate and not s.expected_escalate)

                false_auto_remediations = fn
                escalation_precision = round(tp / (tp + fp), 4) if (tp + fp) > 0 else 1.0
                escalation_recall = round(tp / (tp + fn), 4) if (tp + fn) > 0 else 1.0
                escalation_accuracy = round((tp + tn) / n, 4)

        return KpiSummary(
            total_runs=total_runs,
            completed_runs=completed_runs,
            escalated_runs=escalated_runs,
            triage_accuracy=triage_accuracy,
            escalation_precision=escalation_precision,
            escalation_recall=escalation_recall,
            escalation_accuracy=escalation_accuracy,
            false_auto_remediations=false_auto_remediations,
            avg_steps_to_diagnosis=round(total_steps / total_runs, 2),
            avg_tokens_per_incident=round(total_tokens / total_runs, 1),
            avg_cost_per_incident_usd=round(total_cost / total_runs, 6),
            total_cost_usd=total_cost,
            runs_by_scenario=runs_by_scenario,
            runs_by_mode=runs_by_mode,
        )
