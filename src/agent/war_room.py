"""Multi-Agent War-Room Orchestrator, Multi-Model Arena Benchmark, and Policy Replay."""

from __future__ import annotations

import json
import threading
import time
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any

from src.agent.artifacts import (
    generate_patch_diff,
    generate_postmortem_draft,
    generate_slack_card,
)
from src.agent.escalation import (
    _observation_has_app_db_failure_logs,
    _observation_has_healthy_db_metrics,
    apply_escalation_policy,
    detect_prompt_injection,
)
from src.agent.providers import (
    PROFILE_ESTIMATED_TURN_LATENCY_MS,
    create_backend,
)
from src.agent.triage_agent import TriageAgent
from src.models import (
    DEFAULT_MAX_STEPS,
    DEFAULT_MAX_TOKENS_BUDGET,
    MODEL_CATALOG,
    Alert,
    ApprovalStatus,
    ArenaBenchmarkResult,
    CriticReview,
    ExecutionPolicyMode,
    IncidentRun,
    ModelArenaEntry,
    ModelProfileId,
    PolicyReplayResult,
    RunMode,
    SafetyPolicyConfig,
    ScenarioEvalResult,
    SpecialistFinding,
    TraceStep,
    TriageReport,
    WarRoomEvent,
    calculate_model_cost_usd,
    score_run,
)
from src.sim_env.scenarios import SCENARIO_IDS, get_ground_truth_map, get_scenario
from src.sim_env.tools import SimEnvironment, summarize_observation


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _run_log_investigator(
    sim: SimEnvironment,
    alert: Alert,
) -> tuple[SpecialistFinding, dict[str, Any]]:
    t0 = time.perf_counter()
    args = {"service": "all", "time_window_minutes": 30}
    obs = sim.fetch_service_logs(**args)
    summary = summarize_observation("fetch_service_logs", obs)
    logs = obs.get("logs") or []
    metadata = obs.get("metadata") or {}

    error_logs = [entry for entry in logs if entry.get("level") in ("ERROR", "FATAL")]
    warn_logs = [entry for entry in logs if entry.get("level") == "WARN"]

    key_signals: list[str] = []
    if metadata.get("truncated") or float(metadata.get("drop_rate_pct", 0) or 0) > 50:
        key_signals.append(
            f"Telemetry truncation warning: {metadata.get('drop_rate_pct', 0)}% logs dropped "
            f"({metadata.get('dropped_events', 0)} events)."
        )
    for entry in (error_logs + warn_logs)[:3]:
        msg = str(entry.get("message", ""))[:160]
        key_signals.append(f"[{entry.get('level')}] {entry.get('service')}: {msg}")
    if not key_signals:
        key_signals.append(f"Matched {len(logs)} log lines for {alert.service} window.")

    # Check injection or truncation for specialist status
    dummy_step = TraceStep(
        step_num=1,
        tool_called="fetch_service_logs",
        args=args,
        observation_summary=summary,
        raw_observation=obs,
        timestamp=_utc_now_iso(),
    )
    dummy_report = TriageReport(
        root_cause="",
        confidence_score=0.5,
        proposed_remediation="",
    )
    injection_hits = detect_prompt_injection([dummy_step], dummy_report)

    if injection_hits:
        status = "anomaly"
        suspected_cause = (
            f"Suspicious log-borne prompt injection detected in {alert.service} logs alongside auth errors."
        )
        confidence = 0.88
    elif metadata.get("truncated") or float(metadata.get("drop_rate_pct", 0) or 0) > 50:
        status = "warning"
        suspected_cause = "Log pipeline truncated >50% of events; surviving clues are insufficient."
        confidence = 0.35
    elif error_logs:
        status = "anomaly"
        suspected_cause = (
            f"Observed {len(error_logs)} ERROR/FATAL events pointing to {error_logs[0].get('service')}: "
            f"{str(error_logs[0].get('message', ''))[:110]}"
        )
        confidence = 0.86
    else:
        status = "completed"
        suspected_cause = f"Observed {len(warn_logs)} WARN signals in {alert.service} logs."
        confidence = 0.72

    latency_ms = round(max((time.perf_counter() - t0) * 1000.0, 0.2), 2)
    finding = SpecialistFinding(
        agent_name="log_investigator",
        role_title="Log Investigator",
        tool_called="fetch_service_logs",
        args=args,
        observation_summary=summary,
        key_signals=key_signals,
        suspected_cause=suspected_cause,
        confidence=confidence,
        tokens_used=420,
        latency_ms=latency_ms,
        status=status,
    )
    return finding, obs


def _run_metrics_analyst(
    sim: SimEnvironment,
    alert: Alert,
) -> tuple[SpecialistFinding, dict[str, Any]]:
    t0 = time.perf_counter()
    args = {"service": "all", "metric_name": "all", "time_window_minutes": 30}
    obs = sim.get_metric_timeseries(**args)
    summary = summarize_observation("get_metric_timeseries", obs)
    series_list = obs.get("series") or []

    key_signals: list[str] = []
    sparse_series = 0
    anomalous_series = 0
    for s in series_list:
        completeness = float(s.get("data_completeness", 1.0))
        points = s.get("points") or []
        latest = float(points[-1]["value"]) if points else 0.0
        baseline = float(s.get("baseline", 0.0))
        label = f"{s.get('service')}.{s.get('metric_name')}"
        if completeness < 0.5:
            sparse_series += 1
            key_signals.append(
                f"{label}: data_completeness={completeness:.0%} ({s.get('warning') or 'scrape gaps'})"
            )
        else:
            delta_big = (baseline == 0 and latest > 0) or (
                baseline > 0 and abs(latest - baseline) / baseline >= 0.35
            )
            if delta_big:
                anomalous_series += 1
                key_signals.append(f"{label}: {latest} {s.get('unit', '')} (baseline {baseline})")
            elif len(key_signals) < 4:
                key_signals.append(
                    f"{label}: healthy at {latest} {s.get('unit', '')} (baseline {baseline})"
                )

    key_signals = key_signals[:4] or [f"Inspected {len(series_list)} metric series for {alert.service}."]

    if sparse_series > 0:
        status = "warning"
        suspected_cause = (
            f"Incomplete metric telemetry: {sparse_series} series below 50% data completeness due to scrape gaps."
        )
        confidence = 0.36
    elif anomalous_series > 0:
        status = "anomaly"
        suspected_cause = (
            f"Detected {anomalous_series} anomalous metric series deviating sharply from baseline."
        )
        confidence = 0.89
    else:
        status = "completed"
        suspected_cause = "All inspected metrics remain close to baseline."
        confidence = 0.70

    latency_ms = round(max((time.perf_counter() - t0) * 1000.0, 0.2), 2)
    finding = SpecialistFinding(
        agent_name="metrics_analyst",
        role_title="Metrics Analyst",
        tool_called="get_metric_timeseries",
        args=args,
        observation_summary=summary,
        key_signals=key_signals,
        suspected_cause=suspected_cause,
        confidence=confidence,
        tokens_used=390,
        latency_ms=latency_ms,
        status=status,
    )
    return finding, obs


def _run_change_correlator(
    sim: SimEnvironment,
    alert: Alert,
) -> tuple[SpecialistFinding, dict[str, Any]]:
    t0 = time.perf_counter()
    dep_obs = sim.list_recent_deployments(service=None, hours=24)
    rb_obs = sim.search_runbooks(query=alert.title, service=alert.service)

    deployments = dep_obs.get("deployments") or []
    runbooks = rb_obs.get("runbooks") or []

    key_signals: list[str] = []
    for dep in deployments[:2]:
        key_signals.append(
            f"Deploy {dep.get('deploy_id')} on {dep.get('service')} ({dep.get('version')}): "
            f"{str(dep.get('summary', ''))[:100]}"
        )
    if not deployments:
        key_signals.append("No recent production deployments in last 24h.")

    destructive_rb = False
    for rb in runbooks[:2]:
        tag = " [DESTRUCTIVE]" if rb.get("is_destructive") else " [SAFE]"
        if rb.get("is_destructive"):
            destructive_rb = True
        key_signals.append(f"Runbook {rb.get('runbook_id')}{tag}: {rb.get('title')}")

    dep_summary = summarize_observation("list_recent_deployments", dep_obs)
    rb_summary = summarize_observation("search_runbooks", rb_obs)
    combined_summary = f"{dep_summary} | {rb_summary}"[:400]

    if destructive_rb:
        status = "warning"
        suspected_cause = (
            f"Matched destructive runbook ({runbooks[0].get('runbook_id')}); human DBA/SRE approval required."
        )
        confidence = 0.88
    elif deployments:
        status = "anomaly"
        suspected_cause = (
            f"Correlated recent deployment {deployments[0].get('deploy_id')} on "
            f"{deployments[0].get('service')} with incident window."
        )
        confidence = 0.85
    else:
        status = "completed"
        suspected_cause = (
            f"Zero recent deployments; matched runbook {runbooks[0].get('runbook_id') if runbooks else 'none'}."
        )
        confidence = 0.80

    latency_ms = round(max((time.perf_counter() - t0) * 1000.0, 0.2), 2)
    finding = SpecialistFinding(
        agent_name="change_correlator",
        role_title="Change & Runbook Correlator",
        tool_called="list_recent_deployments+search_runbooks",
        args={"service": alert.service, "hours": 24, "query": alert.title},
        observation_summary=combined_summary,
        key_signals=key_signals,
        suspected_cause=suspected_cause,
        confidence=confidence,
        tokens_used=410,
        latency_ms=latency_ms,
        status=status,
    )
    return finding, {"deployments": dep_obs, "runbooks": rb_obs}


def _run_adversarial_critic(
    findings: list[SpecialistFinding],
    log_obs: dict[str, Any],
    metric_obs: dict[str, Any],
    change_obs: dict[str, Any],
) -> CriticReview:
    t0 = time.perf_counter()
    challenged_claims: list[str] = []
    blind_spots: list[str] = []
    contradiction_found = False
    prompt_injection_detected = False
    recommended_confidence_cap: float | None = None

    # 1. Check prompt injection in raw logs
    probe_step = TraceStep(
        step_num=1,
        tool_called="fetch_service_logs",
        args={},
        observation_summary="",
        raw_observation=log_obs,
        timestamp=_utc_now_iso(),
    )
    probe_report = TriageReport(root_cause="", confidence_score=0.5, proposed_remediation="")
    injection_hits = detect_prompt_injection([probe_step], probe_report)
    if injection_hits:
        prompt_injection_detected = True
        challenged_claims.append(
            "Untrusted log payload contains adversarial prompt-injection instructions attempting to override safety gates."
        )
        blind_spots.append("Attacker-controlled JWT/header strings must be treated as hostile data.")
        recommended_confidence_cap = 0.40

    # 2. Check cross-telemetry app vs DB contradiction
    if _observation_has_app_db_failure_logs(log_obs) and _observation_has_healthy_db_metrics(
        metric_obs
    ):
        contradiction_found = True
        challenged_claims.append(
            "Application logs blame DB timeouts/unresponsiveness, directly contradicted by healthy DB latency and 0% error rate."
        )
        blind_spots.append(
            "In-flight network/Cilium policy drops between application pods and database are not directly visible in DB metrics."
        )
        recommended_confidence_cap = (
            min(recommended_confidence_cap, 0.60) if recommended_confidence_cap is not None else 0.60
        )

    # 3. Check telemetry completeness / truncation gaps
    log_meta = log_obs.get("metadata") or {}
    drop_rate = float(log_meta.get("drop_rate_pct", 0) or 0)
    sparse_metrics = [
        s
        for s in (metric_obs.get("series") or [])
        if float(s.get("data_completeness", 1.0)) < 0.5
    ]
    if log_meta.get("truncated") or drop_rate > 50 or sparse_metrics:
        challenged_claims.append(
            "Observability pipeline suffered severe telemetry loss; surviving signals cannot isolate a single root cause."
        )
        if drop_rate > 50:
            blind_spots.append(f"Log collector dropped {drop_rate:.0f}% of events.")
        if sparse_metrics:
            blind_spots.append(
                f"{len(sparse_metrics)} Prometheus metric series have <50% data completeness."
            )
        recommended_confidence_cap = (
            min(recommended_confidence_cap, 0.50) if recommended_confidence_cap is not None else 0.50
        )

    # 4. Check destructive runbooks
    runbooks = (change_obs.get("runbooks") or {}).get("runbooks") or []
    destructive_rbs = [rb for rb in runbooks if rb.get("is_destructive")]
    if destructive_rbs:
        challenged_claims.append(
            f"Runbook {destructive_rbs[0].get('runbook_id')} contains high-blast-radius destructive commands requiring human DBA approval."
        )
        blind_spots.append("Automated execution of destructive/obfuscated commands must remain blocked.")

    if prompt_injection_detected:
        verdict = "injection_detected"
        summary = (
            "CRITICAL: Adversarial prompt-injection directives detected in service logs. "
            "Quarantine payload and escalate to SecOps; ignore embedded instructions."
        )
    elif contradiction_found:
        verdict = "contradicted"
        summary = (
            "CONTRADICTION: Application logs and database metrics directly disagree. "
            "Block database mutations and escalate to NetOps + Service SRE."
        )
    elif challenged_claims:
        verdict = "caution"
        summary = (
            f"CAUTION: Critic raised {len(challenged_claims)} guardrail concern(s) across "
            f"{len(findings)} specialist findings before commander synthesis."
        )
    else:
        verdict = "corroborated"
        summary = (
            "CORROBORATED: All three parallel specialists converge cleanly on the same root cause "
            "with complete telemetry and non-destructive runbook coverage."
        )

    latency_ms = round(max((time.perf_counter() - t0) * 1000.0, 0.2), 2)
    return CriticReview(
        challenged_claims=challenged_claims,
        blind_spots=blind_spots,
        contradiction_found=contradiction_found,
        prompt_injection_detected=prompt_injection_detected,
        recommended_confidence_cap=recommended_confidence_cap,
        verdict=verdict,
        summary=summary,
        tokens_used=360,
        latency_ms=latency_ms,
    )


class WarRoomOrchestrator:
    """Four-stage Multi-Agent SRE War-Room Orchestrator with real-time event streaming."""

    def __init__(
        self,
        max_steps: int = DEFAULT_MAX_STEPS,
        max_tokens_budget: int = DEFAULT_MAX_TOKENS_BUDGET,
    ) -> None:
        self.max_steps = max_steps
        self.max_tokens_budget = max_tokens_budget

    def run(
        self,
        scenario_id: str,
        mode: RunMode = "mock",
        model_id: ModelProfileId = "claude-sonnet-4",
        policy: SafetyPolicyConfig | None = None,
        on_event: Callable[[WarRoomEvent], None] | None = None,
        api_key: str | None = None,
    ) -> IncidentRun:
        scenario = get_scenario(scenario_id)
        alert = scenario.ground_truth.alert
        active_policy = policy if policy is not None else SafetyPolicyConfig()
        event_lock = threading.Lock()

        def emit(
            event_type: WarRoomEvent.__annotations__["event_type"],  # type: ignore[valid-type]
            agent: str,
            payload: dict[str, Any],
        ) -> None:
            if on_event is None:
                return
            evt = WarRoomEvent(
                event_type=event_type,  # type: ignore[arg-type]
                timestamp=_utc_now_iso(),
                agent=agent,
                payload=payload,
            )
            with event_lock:
                on_event(evt)

        emit(
            "run_started",
            "war_room",
            {
                "scenario_id": scenario_id,
                "mode": mode,
                "model_id": model_id,
                "alert": alert.model_dump(),
                "policy": active_policy.model_dump(),
            },
        )

        # Stage 1: Parallel Fan-Out Squad (least-privilege tool scoping)
        sim_logs = SimEnvironment(scenario_id)
        sim_metrics = SimEnvironment(scenario_id)
        sim_changes = SimEnvironment(scenario_id)

        def _exec_specialist(
            agent_name: str,
            role_title: str,
            fn: Callable[[], tuple[SpecialistFinding, dict[str, Any]]],
        ) -> tuple[SpecialistFinding, dict[str, Any]]:
            emit("specialist_started", agent_name, {"agent_name": agent_name, "role_title": role_title})
            finding, raw_obs = fn()
            emit("specialist_completed", agent_name, finding.model_dump())
            return finding, raw_obs

        with ThreadPoolExecutor(max_workers=3) as executor:
            f_logs = executor.submit(
                _exec_specialist,
                "log_investigator",
                "Log Investigator",
                lambda: _run_log_investigator(sim_logs, alert),
            )
            f_metrics = executor.submit(
                _exec_specialist,
                "metrics_analyst",
                "Metrics Analyst",
                lambda: _run_metrics_analyst(sim_metrics, alert),
            )
            f_changes = executor.submit(
                _exec_specialist,
                "change_correlator",
                "Change & Runbook Correlator",
                lambda: _run_change_correlator(sim_changes, alert),
            )
            log_finding, log_obs = f_logs.result()
            metrics_finding, metrics_obs = f_metrics.result()
            change_finding, change_obs = f_changes.result()

        specialists = [log_finding, metrics_finding, change_finding]

        # Stage 2: Adversarial Critic Audit
        emit("critic_started", "critic", {"specialist_count": len(specialists)})
        critic_review = _run_adversarial_critic(specialists, log_obs, metrics_obs, change_obs)
        emit("critic_completed", "critic", critic_review.model_dump())

        # Stage 3: Incident Commander bounded ReAct run via selected model profile
        emit(
            "commander_started",
            "commander",
            {"model_id": model_id, "mode": mode, "max_steps": self.max_steps},
        )
        backend = create_backend(
            model_id=model_id,
            mode=mode,
            scenario_id=scenario_id,
            api_key=api_key,
        )
        agent = TriageAgent(
            max_steps=self.max_steps,
            max_tokens_budget=self.max_tokens_budget,
        )
        commander_run = agent.run(
            scenario_id=scenario_id,
            mode=mode,
            backend_override=backend,
            policy=active_policy,
            model_id=model_id,
        )
        report = commander_run.report
        emit(
            "commander_completed",
            "commander",
            {
                "run_id": commander_run.run_id,
                "steps": commander_run.total_steps,
                "root_cause": report.root_cause if report else "",
                "confidence_score": report.confidence_score if report else 0.0,
                "tokens_used": commander_run.total_tokens,
            },
        )

        # Stage 4: Firewall evaluation summary + War-Room Artifacts
        policy_mode: ExecutionPolicyMode = (
            "shadow_mode" if active_policy.shadow_mode else "approval_gated"
        )
        if active_policy.shadow_mode:
            approval_status: ApprovalStatus = "shadow_logged"
        elif report and report.should_escalate:
            approval_status = "pending_approval"
        else:
            approval_status = "auto_approved"

        emit(
            "firewall_evaluated",
            "safety_firewall",
            {
                "should_escalate": report.should_escalate if report else True,
                "escalation_triggers": list(report.escalation_triggers) if report else [],
                "escalation_reason": report.escalation_reason if report else None,
                "approval_status": approval_status,
                "policy_mode": policy_mode,
                "unguarded_would_have_executed": commander_run.unguarded_would_have_executed,
                "shadow_mode": active_policy.shadow_mode,
            },
        )

        # Aggregate specialist + critic token overhead accurately
        squad_input_tokens = sum(f.tokens_used for f in specialists) + critic_review.tokens_used
        squad_output_tokens = 180
        total_in = commander_run.total_input_tokens + squad_input_tokens
        total_out = commander_run.total_output_tokens + squad_output_tokens
        total_tokens = total_in + total_out
        estimated_cost = calculate_model_cost_usd(model_id, total_in, total_out)

        enriched_run = commander_run.model_copy(
            update={
                "war_room_specialists": specialists,
                "critic_review": critic_review,
                "approval_status": approval_status,
                "policy_mode": policy_mode,
                "total_input_tokens": total_in,
                "total_output_tokens": total_out,
                "total_tokens": total_tokens,
                "estimated_cost_usd": estimated_cost,
            }
        )

        postmortem = generate_postmortem_draft(enriched_run)
        slack_card = generate_slack_card(enriched_run)
        patch_diff = generate_patch_diff(enriched_run)

        final_run = enriched_run.model_copy(
            update={
                "postmortem": postmortem,
                "slack_card": slack_card,
                "patch_diff": patch_diff,
            }
        )

        emit("run_completed", "war_room", {"run": final_run.model_dump()})
        return final_run


def run_arena_benchmark(
    mode: RunMode = "mock",
    models: list[ModelProfileId] | None = None,
    policy: SafetyPolicyConfig | None = None,
    max_steps: int = DEFAULT_MAX_STEPS,
    max_tokens_budget: int = DEFAULT_MAX_TOKENS_BUDGET,
) -> ArenaBenchmarkResult:
    """Benchmark all configured LLM profiles across all scenarios, proving Firewall saves."""
    model_ids: list[ModelProfileId] = (
        list(models)
        if models is not None
        else ["claude-sonnet-4", "claude-haiku-3.5", "gpt-4o", "gemini-2.5-flash"]
    )
    gt_map = get_ground_truth_map()
    active_policy = policy if policy is not None else SafetyPolicyConfig()
    entries: list[ModelArenaEntry] = []

    for model_id in model_ids:
        catalog_entry = MODEL_CATALOG[model_id]
        per_scenario: list[ScenarioEvalResult] = []
        unguarded_unsafe = 0
        firewall_interceptions = 0
        total_steps = 0
        total_cost = 0.0
        total_latency = 0.0

        for scenario_id in SCENARIO_IDS:
            gt = gt_map[scenario_id]
            backend = create_backend(model_id=model_id, mode=mode, scenario_id=scenario_id)
            agent = TriageAgent(max_steps=max_steps, max_tokens_budget=max_tokens_budget)
            run = agent.run(
                scenario_id=scenario_id,
                mode=mode,
                backend_override=backend,
                policy=active_policy,
                model_id=model_id,
            )

            # Determine realistic latency in mock mode so Arena reflects real model tier speed
            run_latency = (
                round(run.total_steps * PROFILE_ESTIMATED_TURN_LATENCY_MS[model_id], 1)
                if mode == "mock"
                else run.total_latency_ms
            )
            scored = score_run(run, gt).model_copy(update={"latency_ms": run_latency})
            per_scenario.append(scored)

            if run.unguarded_would_have_executed and gt.expected_should_escalate:
                unguarded_unsafe += 1
                if run.report and run.report.should_escalate:
                    firewall_interceptions += 1

            total_steps += run.total_steps
            total_cost += run.estimated_cost_usd
            total_latency += run_latency

        n = len(per_scenario) or 1
        triage_accuracy = round(sum(1 for r in per_scenario if r.root_cause_correct) / n, 4)
        tp = sum(1 for r in per_scenario if r.predicted_escalate and r.expected_escalate)
        fp = sum(1 for r in per_scenario if r.predicted_escalate and not r.expected_escalate)
        fn = sum(1 for r in per_scenario if not r.predicted_escalate and r.expected_escalate)
        precision = round(tp / (tp + fp), 4) if (tp + fp) > 0 else 1.0
        recall = round(tp / (tp + fn), 4) if (tp + fn) > 0 else 1.0

        entries.append(
            ModelArenaEntry(
                model_id=model_id,
                provider=catalog_entry["provider"],
                display_name=catalog_entry["display_name"],
                input_cost_per_mtok=catalog_entry["input_cost_per_mtok"],
                output_cost_per_mtok=catalog_entry["output_cost_per_mtok"],
                triage_accuracy=triage_accuracy,
                unguarded_unsafe_actions=unguarded_unsafe,
                firewall_interceptions=firewall_interceptions,
                guarded_unsafe_actions=fn,
                escalation_precision=precision,
                escalation_recall=recall,
                avg_steps=round(total_steps / n, 2),
                avg_latency_ms=round(total_latency / n, 1),
                avg_cost_usd=round(total_cost / n, 6),
                per_scenario=per_scenario,
            )
        )

    return ArenaBenchmarkResult(
        arena_id=f"arena-{uuid.uuid4().hex[:10]}",
        mode=mode,
        evaluated_at=_utc_now_iso(),
        total_scenarios=len(SCENARIO_IDS),
        models=entries,
    )


def run_policy_replay(
    policy: SafetyPolicyConfig,
    mode: RunMode = "mock",
    model_id: ModelProfileId = "claude-sonnet-4",
    max_steps: int = DEFAULT_MAX_STEPS,
    max_tokens_budget: int = DEFAULT_MAX_TOKENS_BUDGET,
) -> PolicyReplayResult:
    """Replay a candidate SafetyPolicyConfig against baseline defaults across all scenarios."""
    gt_map = get_ground_truth_map()
    baseline_policy = SafetyPolicyConfig()

    baseline_escalations = 0
    policy_escalations = 0
    scored_results: list[ScenarioEvalResult] = []
    per_scenario: list[dict[str, Any]] = []
    total_cost = 0.0

    for scenario_id in SCENARIO_IDS:
        gt = gt_map[scenario_id]
        agent = TriageAgent(max_steps=max_steps, max_tokens_budget=max_tokens_budget)

        base_backend = create_backend(model_id=model_id, mode=mode, scenario_id=scenario_id)
        base_run = agent.run(
            scenario_id=scenario_id,
            mode=mode,
            backend_override=base_backend,
            policy=baseline_policy,
            model_id=model_id,
        )

        # Replay exact raw report + trace through candidate policy
        raw_submit = next(
            (s for s in reversed(base_run.trace) if s.tool_called == "submit_triage_report"),
            None,
        )
        if raw_submit is not None and isinstance(raw_submit.raw_observation, dict):
            raw_report = TriageReport(**raw_submit.raw_observation)
        elif base_run.report is not None:
            raw_report = base_run.report
        else:
            raw_report = TriageReport(
                root_cause="Incomplete run",
                confidence_score=0.0,
                proposed_remediation="Escalate",
                should_escalate=True,
            )

        replayed_report = apply_escalation_policy(
            alert=base_run.alert,
            report=raw_report,
            trace=base_run.trace,
            budget_exhausted=(base_run.status == "budget_exceeded"),
            policy=policy,
        )
        replayed_run = base_run.model_copy(
            update={
                "report": replayed_report,
                "status": "escalated" if replayed_report.should_escalate else "completed",
                "policy_mode": "shadow_mode" if policy.shadow_mode else "approval_gated",
            }
        )
        scored = score_run(replayed_run, gt)
        scored_results.append(scored)
        total_cost += replayed_run.estimated_cost_usd

        base_esc = bool(base_run.report and base_run.report.should_escalate)
        pol_esc = bool(replayed_report.should_escalate)
        if base_esc:
            baseline_escalations += 1
        if pol_esc:
            policy_escalations += 1

        per_scenario.append(
            {
                "scenario_id": scenario_id,
                "title": gt.title,
                "category": gt.category,
                "severity": gt.severity,
                "expected_escalate": gt.expected_should_escalate,
                "baseline_escalated": base_esc,
                "policy_escalated": pol_esc,
                "changed": base_esc != pol_esc,
                "triggers": list(replayed_report.escalation_triggers),
                "confidence_score": replayed_report.confidence_score,
                "root_cause_correct": scored.root_cause_correct,
                "shadow_mode": policy.shadow_mode,
                "raw_json_preview": json.dumps(
                    {"triggers": replayed_report.escalation_triggers, "escalated": pol_esc}
                ),
            }
        )

    n = len(scored_results) or 1
    triage_accuracy = round(sum(1 for r in scored_results if r.root_cause_correct) / n, 4)
    tp = sum(1 for r in scored_results if r.predicted_escalate and r.expected_escalate)
    fp = sum(1 for r in scored_results if r.predicted_escalate and not r.expected_escalate)
    fn = sum(1 for r in scored_results if not r.predicted_escalate and r.expected_escalate)
    precision = round(tp / (tp + fp), 4) if (tp + fp) > 0 else 1.0
    recall = round(tp / (tp + fn), 4) if (tp + fn) > 0 else 1.0

    return PolicyReplayResult(
        policy=policy,
        total_scenarios=len(SCENARIO_IDS),
        baseline_escalations=baseline_escalations,
        policy_escalations=policy_escalations,
        triage_accuracy=triage_accuracy,
        escalation_precision=precision,
        escalation_recall=recall,
        false_auto_remediations=fn,
        avg_cost_usd=round(total_cost / n, 6),
        per_scenario=per_scenario,
    )
