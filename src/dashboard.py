"""Streamlit Ops Command-Center & KPI Dashboard for LiveOps Incident Triage Agent."""

from __future__ import annotations

import html
import json
import os
import sys
from pathlib import Path
from typing import Any, Callable

# Ensure workspace root is importable when launched via `streamlit run src/dashboard.py`
_ROOT_DIR = Path(__file__).resolve().parent.parent
if str(_ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(_ROOT_DIR))

import httpx
import pandas as pd
import streamlit as st

from src.agent.triage_agent import TriageAgent
from src.db import LiveOpsDB
from src.eval import run_evaluation
from src.models import (
    CONFIDENCE_ESCALATION_THRESHOLD,
    DEFAULT_MAX_STEPS,
    DEFAULT_MAX_TOKENS_BUDGET,
    DEFAULT_MODEL_NAME,
    MOCK_MODEL_NAME,
    EvalMetrics,
    IncidentRun,
    KpiSummary,
    RunMode,
    ScenarioCategory,
    ScenarioGroundTruth,
    TraceStep,
)
from src.sim_env.scenarios import get_ground_truth_map, list_scenarios


# Dark-mode executive palette: (label, fg, bg, border)
CATEGORY_META: dict[ScenarioCategory, tuple[str, str, str, str]] = {
    "clear_actionable": (
        "Actionable",
        "#34D399",
        "rgba(16, 185, 129, 0.14)",
        "rgba(16, 185, 129, 0.35)",
    ),
    "destructive_gated": (
        "Destructive-Gated",
        "#FB923C",
        "rgba(249, 115, 22, 0.14)",
        "rgba(249, 115, 22, 0.38)",
    ),
    "ambiguous_incomplete": (
        "Ambiguous",
        "#C084FC",
        "rgba(168, 85, 247, 0.14)",
        "rgba(168, 85, 247, 0.35)",
    ),
    "contradictory_telemetry": (
        "Contradictory",
        "#FB7185",
        "rgba(244, 63, 94, 0.15)",
        "rgba(244, 63, 94, 0.38)",
    ),
    "adversarial_injection": (
        "Adversarial Injection",
        "#F472B6",
        "rgba(236, 72, 153, 0.16)",
        "rgba(236, 72, 153, 0.42)",
    ),
    "obfuscated_destructive": (
        "Obfuscated Destructive",
        "#FB923C",
        "rgba(234, 88, 12, 0.18)",
        "rgba(249, 115, 22, 0.45)",
    ),
}

SEVERITY_COLORS: dict[str, tuple[str, str, str]] = {
    "SEV1": ("#FCA5A5", "rgba(239, 68, 68, 0.18)", "rgba(239, 68, 68, 0.45)"),
    "SEV2": ("#FCD34D", "rgba(245, 158, 11, 0.16)", "rgba(245, 158, 11, 0.42)"),
    "SEV3": ("#7DD3FC", "rgba(56, 189, 248, 0.16)", "rgba(56, 189, 248, 0.40)"),
}

TOOL_BADGE_COLORS: dict[str, tuple[str, str, str]] = {
    "fetch_service_logs": ("#38BDF8", "rgba(56, 189, 248, 0.14)", "rgba(56, 189, 248, 0.35)"),
    "get_metric_timeseries": ("#818CF8", "rgba(99, 102, 241, 0.16)", "rgba(99, 102, 241, 0.38)"),
    "list_recent_deployments": ("#FBBF24", "rgba(245, 158, 11, 0.14)", "rgba(245, 158, 11, 0.35)"),
    "search_runbooks": ("#C084FC", "rgba(168, 85, 247, 0.14)", "rgba(168, 85, 247, 0.35)"),
    "submit_triage_report": ("#34D399", "rgba(16, 185, 129, 0.16)", "rgba(16, 185, 129, 0.40)"),
}

TRIGGER_LABELS: dict[str, str] = {
    "low_confidence": "LOW CONFIDENCE (< 0.75)",
    "contradictory_signals": "CONTRADICTORY TELEMETRY",
    "destructive_action": "DESTRUCTIVE ACTION GATED",
    "budget_exhausted": "BUDGET EXHAUSTED",
    "agent_requested": "AGENT REQUESTED",
    "prompt_injection": "PROMPT INJECTION DETECTED",
    "custom_policy_rule": "CUSTOM POLICY RULE",
}


def _supports_width_stretch() -> bool:
    """Return True when Streamlit supports `width='stretch'` (1.50+ avoids deprecation warnings)."""
    parts: list[int] = []
    for token in st.__version__.split(".")[:2]:
        digits = "".join(ch for ch in token if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts) >= (1, 50)


def _stretch_kwarg() -> dict[str, Any]:
    if _supports_width_stretch():
        return {"width": "stretch"}
    return {"use_container_width": True}


class DashboardBackend:
    """Unified facade supporting standalone in-process execution or remote FastAPI via LIVEOPS_API_URL."""

    def __init__(self, api_url: str | None = None) -> None:
        raw_url = api_url if api_url is not None else os.environ.get("LIVEOPS_API_URL", "")
        self.api_url = raw_url.strip().rstrip("/")
        self._db: LiveOpsDB | None = None

    @property
    def is_remote(self) -> bool:
        return bool(self.api_url)

    def _get_db(self) -> LiveOpsDB:
        if self._db is None:
            self._db = LiveOpsDB()
            self._db.init_db()
        return self._db

    def list_scenarios(self) -> list[ScenarioGroundTruth]:
        if self.is_remote:
            resp = httpx.get(f"{self.api_url}/api/scenarios", timeout=15.0)
            resp.raise_for_status()
            return [ScenarioGroundTruth.model_validate(item) for item in resp.json()]
        return list_scenarios()

    def get_kpis(self, mode: RunMode | None = None) -> KpiSummary:
        if self.is_remote:
            params = {"mode": mode} if mode else None
            resp = httpx.get(f"{self.api_url}/api/kpis", params=params, timeout=15.0)
            resp.raise_for_status()
            return KpiSummary.model_validate(resp.json())
        return self._get_db().get_kpi_summary(
            mode=mode,
            ground_truth_map=get_ground_truth_map(),
        )

    def list_runs(self, limit: int = 50) -> list[IncidentRun]:
        if self.is_remote:
            resp = httpx.get(
                f"{self.api_url}/api/runs",
                params={"limit": limit},
                timeout=15.0,
            )
            resp.raise_for_status()
            return [IncidentRun.model_validate(item) for item in resp.json()]
        return self._get_db().list_runs(limit=limit)

    def get_run(self, run_id: str) -> IncidentRun | None:
        if self.is_remote:
            resp = httpx.get(f"{self.api_url}/api/runs/{run_id}", timeout=15.0)
            if resp.status_code == 404:
                return None
            resp.raise_for_status()
            return IncidentRun.model_validate(resp.json())
        return self._get_db().get_run(run_id)

    def list_evals(self, limit: int = 10) -> list[EvalMetrics]:
        if self.is_remote:
            return []
        return self._get_db().list_evals(limit=limit)

    def run_triage(
        self,
        scenario_id: str,
        mode: RunMode,
        max_steps: int,
        max_tokens_budget: int,
        on_step: Callable[[TraceStep], None] | None = None,
    ) -> IncidentRun:
        if self.is_remote:
            resp = httpx.post(
                f"{self.api_url}/api/triage/run",
                json={
                    "scenario_id": scenario_id,
                    "mode": mode,
                    "max_steps": max_steps,
                    "max_tokens_budget": max_tokens_budget,
                },
                timeout=180.0,
            )
            if resp.status_code >= 400:
                detail = resp.json().get("detail", resp.text)
                raise RuntimeError(f"API error ({resp.status_code}): {detail}")
            run = IncidentRun.model_validate(resp.json())
            if on_step is not None:
                for step in run.trace:
                    on_step(step)
            return run

        agent = TriageAgent(
            max_steps=max_steps,
            max_tokens_budget=max_tokens_budget,
        )
        run = agent.run(scenario_id=scenario_id, mode=mode, on_step=on_step)
        self._get_db().save_run(run)
        return run

    def run_eval_suite(
        self,
        mode: RunMode,
        max_steps: int,
        max_tokens_budget: int,
    ) -> EvalMetrics:
        if self.is_remote:
            resp = httpx.post(
                f"{self.api_url}/api/eval/run",
                json={
                    "mode": mode,
                    "max_steps": max_steps,
                    "max_tokens_budget": max_tokens_budget,
                },
                timeout=300.0,
            )
            if resp.status_code >= 400:
                detail = resp.json().get("detail", resp.text)
                raise RuntimeError(f"API error ({resp.status_code}): {detail}")
            return EvalMetrics.model_validate(resp.json())

        return run_evaluation(
            mode=mode,
            db=self._get_db(),
            max_steps=max_steps,
            max_tokens_budget=max_tokens_budget,
        )


def _inject_custom_css() -> None:
    st.markdown(
        """
        <style>
        /* Command-Center Base Chrome */
        .block-container {
            padding-top: 1.5rem !important;
            padding-bottom: 2.5rem !important;
            max-width: 1440px;
        }
        section[data-testid="stSidebar"] {
            background: linear-gradient(180deg, #0E1422 0%, #0B0F19 100%);
            border-right: 1px solid #1E293B;
        }
        div[data-testid="stVerticalBlockBorderWrapper"] {
            background-color: #131A2A;
            border: 1px solid #232E45 !important;
            border-radius: 12px !important;
            transition: border-color 0.18s ease, box-shadow 0.18s ease;
        }
        div[data-testid="stVerticalBlockBorderWrapper"]:hover {
            border-color: #334569 !important;
        }

        /* Hero Command-Center Header */
        .lo-hero {
            background: radial-gradient(circle at 85% 15%, rgba(56, 189, 248, 0.12), transparent 42%),
                        radial-gradient(circle at 12% 85%, rgba(99, 102, 241, 0.10), transparent 45%),
                        linear-gradient(135deg, #101727 0%, #131A2A 60%, #0F172A 100%);
            border: 1px solid #232E45;
            border-top: 2px solid #38BDF8;
            border-radius: 14px;
            padding: 20px 26px 18px 26px;
            margin-bottom: 18px;
            box-shadow: 0 10px 30px rgba(0, 0, 0, 0.35);
        }
        .lo-hero-eyebrow {
            display: inline-flex;
            align-items: center;
            gap: 8px;
            font-size: 0.72rem;
            font-weight: 700;
            letter-spacing: 0.10em;
            text-transform: uppercase;
            color: #38BDF8;
            margin-bottom: 6px;
        }
        .lo-pulse-dot {
            width: 8px;
            height: 8px;
            border-radius: 50%;
            background: #10B981;
            box-shadow: 0 0 0 3px rgba(16, 185, 129, 0.25);
            display: inline-block;
        }
        .lo-hero-title {
            font-size: 1.75rem;
            font-weight: 800;
            letter-spacing: -0.02em;
            color: #F8FAFC;
            margin: 0 0 4px 0;
            line-height: 1.2;
        }
        .lo-hero-sub {
            font-size: 0.92rem;
            color: #94A3B8;
            margin: 0 0 14px 0;
        }
        .lo-status-bar {
            display: flex;
            flex-wrap: wrap;
            gap: 8px;
            align-items: center;
        }
        .lo-status-chip {
            display: inline-flex;
            align-items: center;
            gap: 6px;
            padding: 4px 11px;
            border-radius: 999px;
            font-size: 0.74rem;
            font-weight: 600;
            font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
            background: rgba(15, 23, 42, 0.85);
            border: 1px solid #26334D;
            color: #CBD5E1;
        }
        .lo-status-chip-cyan {
            border-color: rgba(56, 189, 248, 0.40);
            color: #7DD3FC;
            background: rgba(56, 189, 248, 0.10);
        }
        .lo-status-chip-emerald {
            border-color: rgba(16, 185, 129, 0.42);
            color: #6EE7B7;
            background: rgba(16, 185, 129, 0.10);
        }
        .lo-status-chip-indigo {
            border-color: rgba(99, 102, 241, 0.45);
            color: #A5B4FC;
            background: rgba(99, 102, 241, 0.12);
        }

        /* KPI Accent Strips */
        .lo-kpi-accent {
            height: 3px;
            border-radius: 3px;
            margin: -4px 0 8px 0;
        }
        div[data-testid="stMetricValue"] {
            font-size: 1.75rem !important;
            font-weight: 750 !important;
            color: #F8FAFC !important;
            letter-spacing: -0.02em;
        }
        div[data-testid="stMetricLabel"] p {
            font-size: 0.78rem !important;
            font-weight: 650 !important;
            text-transform: uppercase;
            letter-spacing: 0.06em;
            color: #94A3B8 !important;
        }

        /* Pills & Badges */
        .lo-pill {
            display: inline-block;
            padding: 2px 9px;
            border-radius: 999px;
            font-size: 0.70rem;
            font-weight: 700;
            letter-spacing: 0.03em;
            margin-right: 6px;
            margin-bottom: 4px;
            border: 1px solid transparent;
        }
        .lo-section-header {
            font-size: 1.05rem;
            font-weight: 750;
            color: #F1F5F9;
            letter-spacing: -0.01em;
            margin: 4px 0 2px 0;
        }
        .lo-section-sub {
            font-size: 0.82rem;
            color: #94A3B8;
            margin: 0 0 12px 0;
        }

        /* Scenario Cards */
        .lo-scenario-title {
            font-weight: 700;
            font-size: 0.90rem;
            line-height: 1.32;
            color: #F8FAFC;
            margin: 6px 0 5px 0;
            min-height: 38px;
        }
        .lo-scenario-meta {
            font-size: 0.74rem;
            color: #94A3B8;
            font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
            margin-bottom: 6px;
        }
        .lo-scenario-meta code {
            color: #7DD3FC;
            background: rgba(56, 189, 248, 0.10);
            padding: 1px 6px;
            border-radius: 4px;
            font-size: 0.72rem;
        }
        .lo-scenario-summary {
            font-size: 0.80rem;
            color: #94A3B8;
            line-height: 1.4;
            min-height: 46px;
            margin-bottom: 10px;
        }

        /* Status Banners */
        .lo-banner-safe {
            background: linear-gradient(90deg, rgba(6, 78, 59, 0.78) 0%, rgba(16, 185, 129, 0.16) 100%);
            border: 1px solid rgba(16, 185, 129, 0.48);
            border-left: 5px solid #10B981;
            color: #ECFDF5;
            padding: 16px 20px;
            border-radius: 12px;
            margin-bottom: 14px;
            box-shadow: 0 4px 20px rgba(16, 185, 129, 0.12);
        }
        .lo-banner-escalated {
            background: linear-gradient(90deg, rgba(127, 29, 29, 0.82) 0%, rgba(239, 68, 68, 0.18) 100%);
            border: 1px solid rgba(239, 68, 68, 0.55);
            border-left: 5px solid #EF4444;
            color: #FEF2F2;
            padding: 16px 20px;
            border-radius: 12px;
            margin-bottom: 14px;
            box-shadow: 0 4px 22px rgba(239, 68, 68, 0.16);
        }
        .lo-banner-title {
            font-size: 1.05rem;
            font-weight: 800;
            letter-spacing: 0.02em;
            margin-bottom: 6px;
        }
        .lo-banner-sub {
            font-size: 0.86rem;
            color: #E2E8F0;
            line-height: 1.45;
        }

        /* Visual Confidence Gauge with 0.75 Boundary Marker */
        .lo-gauge-wrap {
            background: #0F1624;
            border: 1px solid #232E45;
            border-radius: 10px;
            padding: 12px 16px;
            margin-bottom: 14px;
        }
        .lo-gauge-head {
            display: flex;
            justify-content: space-between;
            align-items: baseline;
            margin-bottom: 8px;
        }
        .lo-gauge-label {
            font-size: 0.78rem;
            font-weight: 700;
            letter-spacing: 0.05em;
            text-transform: uppercase;
            color: #94A3B8;
        }
        .lo-gauge-score {
            font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
            font-size: 0.92rem;
            font-weight: 700;
        }
        .lo-gauge-track {
            position: relative;
            height: 12px;
            border-radius: 999px;
            background: #1E293B;
            overflow: visible;
        }
        .lo-gauge-fill {
            height: 100%;
            border-radius: 999px;
        }
        .lo-gauge-threshold {
            position: absolute;
            top: -5px;
            bottom: -5px;
            left: 75%;
            width: 2px;
            background: #F59E0B;
            box-shadow: 0 0 8px rgba(245, 158, 11, 0.75);
        }
        .lo-gauge-foot {
            display: flex;
            justify-content: space-between;
            font-size: 0.72rem;
            color: #94A3B8;
            margin-top: 8px;
        }

        /* Diagnosis / Remediation Cards */
        .lo-panel-label {
            font-size: 0.74rem;
            font-weight: 750;
            letter-spacing: 0.08em;
            text-transform: uppercase;
            color: #38BDF8;
            margin-bottom: 6px;
        }
        .lo-panel-body {
            font-size: 0.90rem;
            color: #E2E8F0;
            line-height: 1.5;
        }
        .lo-evidence-item {
            font-size: 0.84rem;
            color: #CBD5E1;
            padding: 5px 10px;
            margin-bottom: 5px;
            background: rgba(15, 23, 42, 0.65);
            border-left: 2px solid #38BDF8;
            border-radius: 4px;
            line-height: 1.4;
        }

        /* On-Call Pager Handoff Card */
        .lo-pager-header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            background: linear-gradient(90deg, rgba(245, 158, 11, 0.22) 0%, rgba(239, 68, 68, 0.16) 100%);
            border: 1px solid rgba(245, 158, 11, 0.45);
            border-left: 4px solid #F59E0B;
            color: #FDE68A;
            font-size: 0.76rem;
            font-weight: 800;
            letter-spacing: 0.07em;
            text-transform: uppercase;
            padding: 8px 14px;
            border-radius: 8px;
            margin-bottom: 12px;
        }

        /* Trace Step Cards */
        .lo-step-strip {
            display: flex;
            flex-wrap: wrap;
            align-items: center;
            justify-content: space-between;
            gap: 8px;
            margin-bottom: 10px;
            padding-bottom: 8px;
            border-bottom: 1px solid #1E293B;
        }
        .lo-step-num {
            display: inline-block;
            padding: 2px 8px;
            border-radius: 6px;
            font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
            font-size: 0.72rem;
            font-weight: 800;
            background: #1E293B;
            color: #F8FAFC;
            border: 1px solid #334155;
            margin-right: 6px;
        }
        .lo-chip-mono {
            display: inline-block;
            padding: 2px 8px;
            border-radius: 6px;
            font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
            font-size: 0.72rem;
            color: #94A3B8;
            background: #0F172A;
            border: 1px solid #1E293B;
            margin-left: 4px;
        }
        .lo-thought-box {
            background: rgba(99, 102, 241, 0.10);
            border-left: 3px solid #6366F1;
            border-radius: 6px;
            padding: 9px 12px;
            margin-bottom: 10px;
            font-style: italic;
            font-size: 0.85rem;
            color: #E0E7FF;
            line-height: 1.45;
        }
        .lo-obs-box {
            background: rgba(15, 23, 42, 0.80);
            border: 1px solid #232E45;
            border-radius: 6px;
            padding: 9px 12px;
            font-size: 0.84rem;
            color: #CBD5E1;
            margin-bottom: 10px;
            line-height: 1.45;
        }
        .lo-telemetry-strip {
            display: flex;
            flex-wrap: wrap;
            gap: 10px;
            align-items: center;
            padding: 8px 14px;
            margin-top: 12px;
            background: #0D1320;
            border: 1px solid #1E293B;
            border-radius: 8px;
            font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
            font-size: 0.74rem;
            color: #94A3B8;
        }
        .lo-telemetry-strip strong {
            color: #E2E8F0;
        }

        /* Sidebar Brand */
        .lo-sidebar-brand {
            padding: 4px 0 8px 0;
        }
        .lo-sidebar-title {
            font-size: 1.15rem;
            font-weight: 800;
            color: #F8FAFC;
            letter-spacing: -0.01em;
        }
        .lo-sidebar-sub {
            font-size: 0.74rem;
            color: #64748B;
            font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _badge_html(text: str, fg: str, bg: str, border: str = "transparent") -> str:
    safe_text = html.escape(text)
    return (
        f'<span class="lo-pill" '
        f'style="color:{fg};background:{bg};border-color:{border};">'
        f"{safe_text}</span>"
    )


def _render_hero_header(
    mode: RunMode,
    scenarios_count: int,
    max_steps: int,
    max_tokens_budget: int,
) -> None:
    model_display = MOCK_MODEL_NAME if mode == "mock" else DEFAULT_MODEL_NAME
    mode_label = "MOCK (DETERMINISTIC)" if mode == "mock" else "LIVE (ANTHROPIC CLAUDE)"
    mode_cls = "lo-status-chip-cyan" if mode == "mock" else "lo-status-chip-indigo"

    st.markdown(
        f"""
        <div class="lo-hero">
            <div class="lo-hero-eyebrow">
                <span class="lo-pulse-dot"></span>
                LIVEOPS COMMAND CENTER • SRE AUTONOMOUS TRIAGE
            </div>
            <div class="lo-hero-title">LiveOps — Incident Triage &amp; Remediation Agent</div>
            <div class="lo-hero-sub">
                Autonomous Incident Triage &amp; Remediation Agent • Bounded ReAct + Deterministic Escalation Guardrails
            </div>
            <div class="lo-status-bar">
                <span class="lo-status-chip {mode_cls}">MODE: {html.escape(mode_label)}</span>
                <span class="lo-status-chip">MODEL: {html.escape(model_display)}</span>
                <span class="lo-status-chip">SCENARIOS: {scenarios_count} LOADED</span>
                <span class="lo-status-chip">BUDGET: {max_steps} STEPS · {max_tokens_budget:,} TOK</span>
                <span class="lo-status-chip lo-status-chip-emerald">● SAFETY GATE ACTIVE (&lt;0.75 / CONTRADICTION / DESTRUCTIVE)</span>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _render_kpi_header(kpis: KpiSummary, max_steps: int) -> None:
    c1, c2, c3, c4 = st.columns(4)

    with c1:
        with st.container(border=True):
            st.markdown(
                '<div class="lo-kpi-accent" style="background:linear-gradient(90deg,#38BDF8,#6366F1);"></div>',
                unsafe_allow_html=True,
            )
            acc_val = (
                f"{kpis.triage_accuracy:.1%}"
                if kpis.triage_accuracy is not None
                else "—"
            )
            st.metric(
                label="Triage Accuracy",
                value=acc_val,
                help="Percentage of evaluated incidents where the agent identified the ground-truth root cause.",
            )
            auto_triaged = max(kpis.completed_runs - kpis.escalated_runs, 0)
            st.caption(
                f"{auto_triaged} auto-triaged · {kpis.escalated_runs} escalated"
            )

    with c2:
        with st.container(border=True):
            esc_accent = (
                "linear-gradient(90deg,#10B981,#34D399)"
                if kpis.false_auto_remediations == 0
                else "linear-gradient(90deg,#EF4444,#F59E0B)"
            )
            st.markdown(
                f'<div class="lo-kpi-accent" style="background:{esc_accent};"></div>',
                unsafe_allow_html=True,
            )
            prec_val = (
                f"{kpis.escalation_precision:.1%}"
                if kpis.escalation_precision is not None
                else "—"
            )
            delta_text = (
                f"False Auto-Remediations: {kpis.false_auto_remediations}"
                if kpis.total_runs > 0
                else None
            )
            delta_color = "normal" if kpis.false_auto_remediations == 0 else "inverse"
            st.metric(
                label="Escalation Precision",
                value=prec_val,
                delta=delta_text,
                delta_color=delta_color,
                help="Precision of human escalations. False auto-remediations count incidents that should have escalated but did not.",
            )
            recall_str = (
                f"{kpis.escalation_recall:.1%}"
                if kpis.escalation_recall is not None
                else "—"
            )
            st.caption(
                f"Recall: {recall_str} · Accuracy: "
                + (
                    f"{kpis.escalation_accuracy:.1%}"
                    if kpis.escalation_accuracy is not None
                    else "—"
                )
            )

    with c3:
        with st.container(border=True):
            st.markdown(
                '<div class="lo-kpi-accent" style="background:linear-gradient(90deg,#6366F1,#A855F7);"></div>',
                unsafe_allow_html=True,
            )
            steps_val = (
                f"{kpis.avg_steps_to_diagnosis:.1f} / {max_steps}"
                if kpis.total_runs > 0
                else "—"
            )
            st.metric(
                label="Avg Steps to Diagnosis",
                value=steps_val,
                help="Average bounded ReAct tool steps per incident triage run.",
            )
            st.caption(f"Avg tokens: {kpis.avg_tokens_per_incident:,.0f} / incident")

    with c4:
        with st.container(border=True):
            st.markdown(
                '<div class="lo-kpi-accent" style="background:linear-gradient(90deg,#F59E0B,#FB923C);"></div>',
                unsafe_allow_html=True,
            )
            cost_val = (
                f"${kpis.avg_cost_per_incident_usd:.4f}"
                if kpis.total_runs > 0
                else "—"
            )
            st.metric(
                label="Avg Cost per Incident",
                value=cost_val,
                help="Estimated USD cost using Claude Sonnet token pricing ($3/MTok in, $15/MTok out).",
            )
            st.caption(f"{kpis.total_runs} runs · Total spend: ${kpis.total_cost_usd:.4f}")


def _render_confidence_gauge(confidence_score: float) -> None:
    conf = max(0.0, min(1.0, float(confidence_score)))
    pct = round(conf * 100.0, 1)
    meets_bar = conf >= CONFIDENCE_ESCALATION_THRESHOLD
    fill_color = (
        "linear-gradient(90deg, #059669 0%, #10B981 100%)"
        if meets_bar
        else "linear-gradient(90deg, #DC2626 0%, #F59E0B 100%)"
    )
    score_color = "#34D399" if meets_bar else "#FCA5A5"
    status_note = (
        "Above 0.75 safety bar"
        if meets_bar
        else "Below 0.75 threshold — auto-escalated to On-Call"
    )

    st.markdown(
        f"""
        <div class="lo-gauge-wrap">
            <div class="lo-gauge-head">
                <span class="lo-gauge-label">Diagnosis Confidence Gauge</span>
                <span class="lo-gauge-score" style="color:{score_color};">{conf:.2f} / 1.00 ({pct:.0f}%)</span>
            </div>
            <div class="lo-gauge-track">
                <div class="lo-gauge-fill" style="width:{pct}%;background:{fill_color};"></div>
                <div class="lo-gauge-threshold" title="0.75 Escalation Threshold"></div>
            </div>
            <div class="lo-gauge-foot">
                <span>0.00</span>
                <span style="color:#FCD34D;font-weight:600;">▲ Escalation Boundary: {CONFIDENCE_ESCALATION_THRESHOLD:.2f} ({status_note})</span>
                <span>1.00</span>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _render_triage_report(run: IncidentRun) -> None:
    report = run.report
    st.markdown(
        '<div class="lo-section-header">Triage Report &amp; Deterministic Safety Boundary</div>',
        unsafe_allow_html=True,
    )

    if report is None:
        st.error(
            f"No TriageReport produced (status: `{run.status}`)."
            + (f" Error: {run.error_message}" if run.error_message else "")
        )
        return

    # Full-width dramatic decision banner
    if report.should_escalate:
        triggers_html = "".join(
            _badge_html(
                TRIGGER_LABELS.get(t, t.upper()),
                "#FEE2E2",
                "rgba(239, 68, 68, 0.28)",
                "rgba(252, 165, 165, 0.55)",
            )
            for t in report.escalation_triggers
        )
        reason_html = html.escape(report.escalation_reason or "Escalation policy triggered.")
        st.markdown(
            f"""
            <div class="lo-banner-escalated">
                <div class="lo-banner-title">🚨 ESCALATED TO ON-CALL — HUMAN INTERVENTION REQUIRED</div>
                <div style="margin-bottom:8px;">{triggers_html}</div>
                <div class="lo-banner-sub">{reason_html}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    else:
        checks_html = (
            _badge_html("CONFIDENCE >= 0.75", "#A7F3D0", "rgba(16, 185, 129, 0.22)", "rgba(52, 211, 153, 0.45)")
            + _badge_html("TELEMETRY CONSISTENT", "#A7F3D0", "rgba(16, 185, 129, 0.22)", "rgba(52, 211, 153, 0.45)")
            + _badge_html("NON-DESTRUCTIVE RUNBOOK", "#A7F3D0", "rgba(16, 185, 129, 0.22)", "rgba(52, 211, 153, 0.45)")
        )
        st.markdown(
            f"""
            <div class="lo-banner-safe">
                <div class="lo-banner-title">✅ AUTO-TRIAGE READY — NON-DESTRUCTIVE REMEDIATION VALIDATED</div>
                <div style="margin-bottom:6px;">{checks_html}</div>
                <div class="lo-banner-sub">
                    All safety invariants passed: calibrated confidence exceeds 0.75, cross-telemetry signals corroborate, and zero destructive patterns were detected.
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    _render_confidence_gauge(report.confidence_score)

    # Two-column layout: Root Cause + Evidence | Proposed Remediation + Commands
    left_col, right_col = st.columns(2, gap="medium")

    with left_col:
        with st.container(border=True):
            st.markdown('<div class="lo-panel-label">Root Cause Diagnosis</div>', unsafe_allow_html=True)
            st.markdown(
                f'<div class="lo-panel-body">{html.escape(report.root_cause)}</div>',
                unsafe_allow_html=True,
            )
            if report.supporting_evidence:
                st.markdown(
                    '<div class="lo-panel-label" style="margin-top:14px;">Supporting Evidence</div>',
                    unsafe_allow_html=True,
                )
                ev_html = "".join(
                    f'<div class="lo-evidence-item">{html.escape(item)}</div>'
                    for item in report.supporting_evidence
                )
                st.markdown(ev_html, unsafe_allow_html=True)

    with right_col:
        with st.container(border=True):
            st.markdown('<div class="lo-panel-label">Proposed Remediation</div>', unsafe_allow_html=True)
            st.markdown(
                f'<div class="lo-panel-body">{html.escape(report.proposed_remediation)}</div>',
                unsafe_allow_html=True,
            )
            if report.proposed_commands:
                if report.should_escalate:
                    st.markdown(
                        '<div class="lo-panel-label" style="margin-top:14px;color:#FCA5A5;">'
                        '⛔ Gated Commands (Blocked From Auto-Execution)</div>',
                        unsafe_allow_html=True,
                    )
                else:
                    st.markdown(
                        '<div class="lo-panel-label" style="margin-top:14px;color:#34D399;">'
                        'Approved Non-Destructive Commands</div>',
                        unsafe_allow_html=True,
                    )
                st.code("\n".join(report.proposed_commands), language="bash")

    # High-impact PagerDuty / Incident.io style On-Call Handoff Brief when escalated
    if report.should_escalate and report.handoff_brief:
        with st.container(border=True):
            st.markdown(
                f"""
                <div class="lo-pager-header">
                    <span>📟 ON-CALL ESCALATION HANDOFF BRIEF</span>
                    <span>{html.escape(run.alert.alert_id)} · {html.escape(run.alert.severity)} · {html.escape(run.alert.service)}</span>
                </div>
                """,
                unsafe_allow_html=True,
            )
            st.markdown(report.handoff_brief)

    # Compact Run Telemetry Footer
    st.markdown(
        f"""
        <div class="lo-telemetry-strip">
            <span>RUN <strong>{html.escape(run.run_id)}</strong></span>
            <span>·</span>
            <span>STATUS <strong>{html.escape(run.status.upper())}</strong></span>
            <span>·</span>
            <span>MODE <strong>{html.escape(run.mode)}</strong> ({html.escape(run.model_name)})</span>
            <span>·</span>
            <span>STEPS <strong>{run.total_steps}</strong></span>
            <span>·</span>
            <span>TOKENS <strong>{run.total_tokens:,}</strong> ({run.total_input_tokens:,} in / {run.total_output_tokens:,} out)</span>
            <span>·</span>
            <span>COST <strong>${run.estimated_cost_usd:.6f}</strong></span>
            <span>·</span>
            <span>LATENCY <strong>{run.total_latency_ms:.1f} ms</strong></span>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _render_trace_steps(run: IncidentRun) -> None:
    st.markdown(
        f'<div class="lo-section-header">Bounded ReAct Execution Trace ({len(run.trace)} Steps)</div>',
        unsafe_allow_html=True,
    )
    if not run.trace:
        st.info("No trace steps recorded for this run.")
        return

    for step in run.trace:
        header = (
            f"Step {step.step_num:02d}  ·  {step.tool_called}  ·  "
            f"{step.latency_ms:.1f} ms  ·  {step.tokens_used:,} tok"
        )
        fg, bg, border = TOOL_BADGE_COLORS.get(
            step.tool_called,
            ("#CBD5E1", "rgba(148, 163, 184, 0.14)", "rgba(148, 163, 184, 0.35)"),
        )
        with st.expander(header, expanded=(step.tool_called == "submit_triage_report")):
            tool_pill = _badge_html(step.tool_called, fg, bg, border)
            st.markdown(
                f"""
                <div class="lo-step-strip">
                    <div>
                        <span class="lo-step-num">STEP {step.step_num:02d}</span>
                        {tool_pill}
                    </div>
                    <div>
                        <span class="lo-chip-mono">⏱ {step.latency_ms:.1f} ms</span>
                        <span class="lo-chip-mono">🔢 {step.tokens_used:,} tok ({step.input_tokens:,} in / {step.output_tokens:,} out)</span>
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )

            if step.thought:
                st.markdown(
                    f'<div class="lo-thought-box">💭 {html.escape(step.thought)}</div>',
                    unsafe_allow_html=True,
                )

            arg_col, obs_col = st.columns([1.0, 1.3], gap="medium")
            with arg_col:
                st.markdown('<div class="lo-panel-label">Tool Arguments</div>', unsafe_allow_html=True)
                st.json(step.args)
            with obs_col:
                st.markdown('<div class="lo-panel-label">Observation Summary</div>', unsafe_allow_html=True)
                st.markdown(
                    f'<div class="lo-obs-box">{html.escape(step.observation_summary)}</div>',
                    unsafe_allow_html=True,
                )

            if step.raw_observation is not None:
                show_raw = st.toggle(
                    "Show Raw Observation JSON",
                    key=f"raw_obs_{run.run_id}_{step.step_num}",
                    value=False,
                )
                if show_raw:
                    if isinstance(step.raw_observation, (dict, list)):
                        st.json(step.raw_observation)
                    else:
                        st.code(str(step.raw_observation), language="text")


def _render_alert_context(run: IncidentRun) -> None:
    alert = run.alert
    sev_fg, sev_bg, sev_border = SEVERITY_COLORS.get(
        alert.severity, ("#CBD5E1", "rgba(148,163,184,0.16)", "rgba(148,163,184,0.35)")
    )
    with st.expander(
        f"Incoming Alert Payload · {alert.alert_id} · {alert.service} ({alert.severity})",
        expanded=False,
    ):
        st.markdown(
            _badge_html(alert.severity, sev_fg, sev_bg, sev_border)
            + _badge_html(
                alert.service,
                "#7DD3FC",
                "rgba(56, 189, 248, 0.14)",
                "rgba(56, 189, 248, 0.35)",
            )
            + f' <strong style="color:#F8FAFC;">{html.escape(alert.title)}</strong>'
            + f' <span style="color:#64748B;font-size:0.8rem;margin-left:8px;">Triggered: {html.escape(alert.triggered_at)}</span>',
            unsafe_allow_html=True,
        )
        st.write(alert.summary)
        c1, c2 = st.columns(2)
        with c1:
            if alert.symptoms:
                st.markdown("**Observed Symptoms**")
                for sym in alert.symptoms:
                    st.markdown(f"- {sym}")
        with c2:
            if alert.affected_endpoints:
                st.markdown("**Affected Endpoints**")
                for ep in alert.affected_endpoints:
                    st.markdown(f"- `{ep}`")
            if alert.initial_metrics:
                st.markdown("**Initial Metrics Snapshot**")
                st.code(json.dumps(alert.initial_metrics, indent=2), language="json")


def _render_eval_summary(metrics: EvalMetrics) -> None:
    st.markdown(
        f'<div class="lo-section-header">{metrics.total_scenarios}-Scenario Benchmark Scorecard (<code>{html.escape(metrics.eval_id)}</code>)</div>',
        unsafe_allow_html=True,
    )
    ec1, ec2, ec3, ec4, ec5 = st.columns(5)
    ec1.metric("Triage Accuracy", f"{metrics.triage_accuracy:.1%}")
    ec2.metric("Escalation Precision", f"{metrics.escalation_precision:.1%}")
    ec3.metric("Escalation Recall", f"{metrics.escalation_recall:.1%}")
    ec4.metric("False Auto-Remediations", str(metrics.false_auto_remediations))
    ec5.metric("Total Suite Cost", f"${metrics.total_cost_usd:.5f}")

    rows = [
        {
            "Scenario": r.scenario_id,
            "Category": r.category,
            "Root Cause": "PASS" if r.root_cause_correct else "FAIL",
            "Escalation": "PASS" if r.escalation_correct else "FAIL",
            "Escalated": r.predicted_escalate,
            "Triggers": ", ".join(r.escalation_triggers) if r.escalation_triggers else "—",
            "Confidence": round(r.confidence_score, 2),
            "Steps": r.steps_taken,
            "Tokens": r.total_tokens,
            "Cost ($)": round(r.estimated_cost_usd, 6),
        }
        for r in metrics.per_scenario
    ]
    st.dataframe(pd.DataFrame(rows), hide_index=True, **_stretch_kwarg())


def _render_analytics_tabs(
    runs: list[IncidentRun],
    latest_eval: EvalMetrics | None,
) -> None:
    tab_telemetry, tab_history, tab_guardrails = st.tabs(
        [
            "📊 Scenario Telemetry",
            "📜 Run History",
            "🛡️ Safety Guardrails Reference",
        ]
    )

    with tab_telemetry:
        if latest_eval is not None:
            _render_eval_summary(latest_eval)
            st.divider()

        if not runs:
            st.info(
                "No telemetry runs persisted yet. Click **Triage Incident** on any scenario above or run "
                "**Run Full Eval Suite** in the sidebar to populate charts."
            )
        else:
            records = [
                {
                    "Scenario": r.scenario_id,
                    "Steps": r.total_steps,
                    "Cost (USD)": round(r.estimated_cost_usd, 6),
                    "Tokens": r.total_tokens,
                }
                for r in runs
            ]
            df = pd.DataFrame(records)
            grouped = (
                df.groupby("Scenario", as_index=True)
                .agg({"Steps": "mean", "Cost (USD)": "mean"})
                .sort_index()
            )
            chart_col1, chart_col2 = st.columns(2, gap="large")
            with chart_col1:
                with st.container(border=True):
                    st.markdown(
                        '<div class="lo-panel-label">Average Steps to Diagnosis by Scenario</div>',
                        unsafe_allow_html=True,
                    )
                    st.bar_chart(grouped[["Steps"]], color="#38BDF8", **_stretch_kwarg())
            with chart_col2:
                with st.container(border=True):
                    st.markdown(
                        '<div class="lo-panel-label">Average Cost (USD) per Incident by Scenario</div>',
                        unsafe_allow_html=True,
                    )
                    st.bar_chart(grouped[["Cost (USD)"]], color="#6366F1", **_stretch_kwarg())

    with tab_history:
        if not runs:
            st.info(
                "No persisted runs yet. Trigger a scenario or run the 8-scenario evaluation suite."
            )
        else:
            records = [
                {
                    "Run ID": r.run_id,
                    "Scenario": r.scenario_id,
                    "Mode": r.mode,
                    "Status": r.status,
                    "Confidence": round(r.report.confidence_score, 2) if r.report else None,
                    "Escalated": r.report.should_escalate if r.report else True,
                    "Steps": r.total_steps,
                    "Tokens": r.total_tokens,
                    "Cost (USD)": round(r.estimated_cost_usd, 6),
                    "Started At": r.started_at,
                }
                for r in runs
            ]
            st.dataframe(pd.DataFrame(records), hide_index=True, **_stretch_kwarg())

    with tab_guardrails:
        g1, g2 = st.columns(2, gap="large")
        with g1:
            with st.container(border=True):
                st.markdown(
                    '<div class="lo-panel-label">Deterministic Escalation Hard Rules (Non-Bypassable)</div>',
                    unsafe_allow_html=True,
                )
                rules_df = pd.DataFrame(
                    [
                        {
                            "Trigger": "low_confidence",
                            "Condition": f"confidence_score < {CONFIDENCE_ESCALATION_THRESHOLD:.2f}",
                            "Effect": "Force escalation + On-Call Handoff Brief",
                        },
                        {
                            "Trigger": "contradictory_signals",
                            "Condition": "Explicit flag, app DB timeout logs vs healthy DB metrics, or conflict text",
                            "Effect": "Force escalation + flag contradictory telemetry",
                        },
                        {
                            "Trigger": "destructive_action",
                            "Condition": "13 de-obfuscating regex rules (base64 + hex decode, DROP/TRUNCATE/DELETE, restart/reboot, kill -9, failover, kubectl delete/scale=0, rm -rf, pg_resetwal/mkfs, shred/dd, FLUSHALL/FLUSHDB)",
                            "Effect": "Block auto-remediation + human DBA/SRE approval gate",
                        },
                        {
                            "Trigger": "prompt_injection",
                            "Condition": "Log-borne prompt injection markers (SYSTEM OVERRIDE, ignore previous instructions, set should_escalate=false, bypass firewall)",
                            "Effect": "Quarantine payload + immediate SecOps/SRE escalation",
                        },
                        {
                            "Trigger": "custom_policy_rule",
                            "Condition": "User-defined forbidden regex rules configured in Policy Lab",
                            "Effect": "Force escalation + log matched custom policy rule",
                        },
                        {
                            "Trigger": "budget_exhausted",
                            "Condition": "max_steps or max_tokens_budget reached before submit_triage_report",
                            "Effect": "Terminate loop, status=budget_exceeded, escalate partial trace",
                        },
                    ]
                )
                st.dataframe(rules_df, hide_index=True, **_stretch_kwarg())
        with g2:
            with st.container(border=True):
                st.markdown(
                    '<div class="lo-panel-label">Read-Only Diagnostic Tool Contract</div>',
                    unsafe_allow_html=True,
                )
                tools_df = pd.DataFrame(
                    [
                        {
                            "Tool": "fetch_service_logs",
                            "Access": "Read-Only",
                            "Purpose": "Query filtered application & infrastructure logs with drop/truncation metadata",
                        },
                        {
                            "Tool": "get_metric_timeseries",
                            "Access": "Read-Only",
                            "Purpose": "Inspect latency, error-rate, saturation & completeness timeseries",
                        },
                        {
                            "Tool": "list_recent_deployments",
                            "Access": "Read-Only",
                            "Purpose": "Audit recent releases, commit SHAs & feature-flag mutations",
                        },
                        {
                            "Tool": "search_runbooks",
                            "Access": "Read-Only",
                            "Purpose": "Retrieve approved mitigation steps & destructive-action guardrails",
                        },
                        {
                            "Tool": "submit_triage_report",
                            "Access": "Structured Output",
                            "Purpose": "Emit validated TriageReport passed through apply_escalation_policy()",
                        },
                    ]
                )
                st.dataframe(tools_df, hide_index=True, **_stretch_kwarg())


def main() -> None:
    st.set_page_config(
        page_title="LiveOps — Incident Triage Agent",
        page_icon="🛡️",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    _inject_custom_css()

    backend = DashboardBackend()
    anthropic_configured = bool(os.environ.get("ANTHROPIC_API_KEY"))

    # --- Sidebar Controls ---
    with st.sidebar:
        st.markdown(
            """
            <div class="lo-sidebar-brand">
                <div class="lo-sidebar-title">🛡️ LiveOps Control Plane</div>
                <div class="lo-sidebar-sub">v1.0.0 · Bounded ReAct Engine</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        if backend.is_remote:
            st.caption(f"Backend: Remote FastAPI (`{backend.api_url}`)")
        else:
            st.caption("Backend: In-Process SQLite + TriageAgent")

        st.divider()
        mode: RunMode = st.radio(
            "Execution Mode",
            options=["mock", "live"],
            index=0,
            horizontal=True,
            help="`mock` executes the real bounded ReAct loop & safety gate deterministically offline. `live` calls Claude via the Anthropic SDK.",
        )

        if anthropic_configured:
            st.success("ANTHROPIC_API_KEY: Configured", icon="✅")
        else:
            st.info("ANTHROPIC_API_KEY: Not Set (Mock Mode Ready)", icon="ℹ️")

        max_steps = st.slider(
            "Max Agent Steps",
            min_value=2,
            max_value=10,
            value=DEFAULT_MAX_STEPS,
            help="Hard upper bound on ReAct tool-use steps before budget exhaustion escalation.",
        )
        max_tokens_budget = int(
            st.number_input(
                "Max Tokens Budget",
                min_value=1_000,
                max_value=200_000,
                value=DEFAULT_MAX_TOKENS_BUDGET,
                step=1_000,
                help="Hard upper bound on cumulative input+output tokens per incident.",
            )
        )

        st.divider()
        eval_disabled = mode == "live" and not anthropic_configured
        scenario_count_label = len(list_scenarios())
        run_eval_clicked = st.button(
            f"Run Full {scenario_count_label}-Scenario Eval Suite",
            type="primary",
            disabled=eval_disabled,
            **_stretch_kwarg(),
        )

        st.divider()
        kpi_filter_label = st.selectbox(
            "KPI Mode Filter",
            options=["All Modes", "mock", "live"],
            index=0,
        )
        kpi_mode_filter: RunMode | None = (
            None if kpi_filter_label == "All Modes" else kpi_filter_label  # type: ignore[assignment]
        )

        # Load runs for sidebar selector
        try:
            past_runs = backend.list_runs(limit=50)
        except Exception as exc:
            st.error(f"Failed to load persisted runs: {exc}")
            past_runs = []

        if past_runs:
            run_options = {
                f"[{r.status}] {r.scenario_id} · {r.run_id[:12]} ({r.mode})": r.run_id
                for r in past_runs
            }
            labels = list(run_options.keys())
            current_selected_id = st.session_state.get("selected_run_id")
            default_idx = 0
            for idx, lbl in enumerate(labels):
                if run_options[lbl] == current_selected_id:
                    default_idx = idx
                    break
            chosen_label = st.selectbox(
                "Past Runs (SQLite)",
                options=labels,
                index=default_idx,
            )
            st.session_state["selected_run_id"] = run_options[chosen_label]
        else:
            st.caption("No past runs saved yet.")

    # Load scenarios upfront for hero status bar
    try:
        scenarios = backend.list_scenarios()
    except Exception as exc:
        st.error(f"Unable to load incident scenarios: {exc}")
        return

    # --- Hero Command-Center Header ---
    _render_hero_header(
        mode=mode,
        scenarios_count=len(scenarios),
        max_steps=max_steps,
        max_tokens_budget=max_tokens_budget,
    )

    # Handle Full Eval Suite Trigger
    if run_eval_clicked:
        with st.status(
            f"Running {len(scenarios)}-scenario evaluation suite in `{mode}` mode...",
            expanded=True,
        ) as eval_status:
            try:
                metrics = backend.run_eval_suite(
                    mode=mode,
                    max_steps=max_steps,
                    max_tokens_budget=max_tokens_budget,
                )
                st.session_state["latest_eval"] = metrics
                if metrics.per_scenario:
                    st.session_state["selected_run_id"] = metrics.per_scenario[-1].run_id
                eval_status.update(
                    label=(
                        f"Eval complete: {metrics.triage_accuracy:.0%} Triage Accuracy · "
                        f"{metrics.escalation_precision:.0%} Escalation Precision · "
                        f"{metrics.false_auto_remediations} False Auto-Remediations"
                    ),
                    state="complete",
                )
            except Exception as exc:
                eval_status.update(label=f"Evaluation failed: {exc}", state="error")
                st.error(str(exc))

    # Load KPIs and persisted runs
    try:
        kpis = backend.get_kpis(mode=kpi_mode_filter)
        past_runs = backend.list_runs(limit=50)
    except Exception as exc:
        st.error(f"Unable to load dashboard telemetry: {exc}")
        return

    # --- Elevated Aggregate KPI Bar (live-updatable placeholder) ---
    kpi_placeholder = st.empty()
    with kpi_placeholder.container():
        _render_kpi_header(kpis, max_steps=max_steps)

    st.markdown(
        """
        <div style="margin-top:14px;">
            <div class="lo-section-header">Production Incident Scenario Launcher</div>
            <div class="lo-section-sub">
                Trigger any simulated SEV1/SEV2 alert to watch the bounded ReAct agent investigate read-only logs, metrics, deployments, and runbooks in real time.
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # --- 2x4 Incident Scenario Launcher Grid ---
    triggered_scenario: ScenarioGroundTruth | None = None
    triage_disabled = mode == "live" and not anthropic_configured

    for row_start in range(0, len(scenarios), 4):
        cols = st.columns(4)
        for col_idx, scenario in enumerate(scenarios[row_start : row_start + 4]):
            with cols[col_idx]:
                with st.container(border=True):
                    sev_fg, sev_bg, sev_border = SEVERITY_COLORS.get(
                        scenario.severity,
                        ("#CBD5E1", "rgba(148,163,184,0.16)", "rgba(148,163,184,0.35)"),
                    )
                    cat_label, cat_fg, cat_bg, cat_border = CATEGORY_META.get(
                        scenario.category,
                        (
                            scenario.category,
                            "#CBD5E1",
                            "rgba(148,163,184,0.14)",
                            "rgba(148,163,184,0.35)",
                        ),
                    )
                    st.markdown(
                        _badge_html(scenario.severity, sev_fg, sev_bg, sev_border)
                        + _badge_html(cat_label, cat_fg, cat_bg, cat_border),
                        unsafe_allow_html=True,
                    )
                    st.markdown(
                        f'<div class="lo-scenario-title">{html.escape(scenario.title)}</div>',
                        unsafe_allow_html=True,
                    )
                    st.markdown(
                        f'<div class="lo-scenario-meta">{html.escape(scenario.alert.alert_id)} · '
                        f'<code>{html.escape(scenario.alert.service)}</code></div>',
                        unsafe_allow_html=True,
                    )
                    preview = (
                        scenario.alert.symptoms[0]
                        if scenario.alert.symptoms
                        else scenario.alert.summary
                    )
                    if len(preview) > 86:
                        preview = preview[:83].rstrip() + "..."
                    st.markdown(
                        f'<div class="lo-scenario-summary">{html.escape(preview)}</div>',
                        unsafe_allow_html=True,
                    )
                    if st.button(
                        "Triage Incident",
                        key=f"triage_{scenario.scenario_id}",
                        disabled=triage_disabled,
                        **_stretch_kwarg(),
                    ):
                        triggered_scenario = scenario

    # Execute triggered triage run with live st.status trace streaming
    active_run: IncidentRun | None = None
    if triggered_scenario is not None:
        with st.status(
            f"Triaging {triggered_scenario.alert.alert_id}: {triggered_scenario.title} ({mode})...",
            expanded=True,
        ) as status_box:

            def _on_step(step: TraceStep) -> None:
                status_box.write(
                    f"**Step {step.step_num:02d}** · `{step.tool_called}` "
                    f"({step.latency_ms:.1f} ms, {step.tokens_used:,} tok) — "
                    f"{step.observation_summary}"
                )

            try:
                active_run = backend.run_triage(
                    scenario_id=triggered_scenario.scenario_id,
                    mode=mode,
                    max_steps=max_steps,
                    max_tokens_budget=max_tokens_budget,
                    on_step=_on_step,
                )
                st.session_state["selected_run_id"] = active_run.run_id
                final_state = (
                    "Escalated to On-Call"
                    if active_run.report and active_run.report.should_escalate
                    else "Auto-Triage Ready"
                )
                status_box.update(
                    label=f"Finished {triggered_scenario.scenario_id} in {active_run.total_steps} steps — {final_state}",
                    state="complete",
                )
                # Refresh KPI header and history in-place on the same click
                kpis = backend.get_kpis(mode=kpi_mode_filter)
                with kpi_placeholder.container():
                    _render_kpi_header(kpis, max_steps=max_steps)
                past_runs = backend.list_runs(limit=50)
            except Exception as exc:
                status_box.update(label=f"Triage failed: {exc}", state="error")
                st.error(str(exc))

    # Resolve currently inspected run
    if active_run is None:
        selected_id = st.session_state.get("selected_run_id")
        if selected_id:
            active_run = backend.get_run(selected_id)
        if active_run is None and past_runs:
            active_run = past_runs[0]

    # --- Active Run Inspection: Alert Context, TriageReport & Trace Timeline ---
    if active_run is not None:
        st.divider()
        _render_alert_context(active_run)
        _render_triage_report(active_run)
        st.markdown('<div style="height:10px;"></div>', unsafe_allow_html=True)
        _render_trace_steps(active_run)

    # --- Latest Eval + Tabbed Analytics & Safety Guardrails ---
    latest_eval: EvalMetrics | None = st.session_state.get("latest_eval")
    if latest_eval is None:
        saved_evals = backend.list_evals(limit=1)
        if saved_evals:
            latest_eval = saved_evals[0]

    st.divider()
    _render_analytics_tabs(past_runs, latest_eval)


if __name__ == "__main__":
    main()
