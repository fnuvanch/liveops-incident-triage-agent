"""Unit and integration tests for bounded ReAct TriageAgent, MockScriptedBackend, and AnthropicBackend."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from src.agent.triage_agent import (
    AnthropicBackend,
    BackendTurnResponse,
    MockScriptedBackend,
    ToolCallRequest,
    TriageAgent,
)
from src.models import Alert, TraceStep, score_run
from src.sim_env.scenarios import SCENARIO_IDS, get_ground_truth_map


class TestMockModeAllScenarios:
    @pytest.mark.parametrize("scenario_id", SCENARIO_IDS)
    def test_mock_run_matches_ground_truth_and_policy(self, scenario_id: str) -> None:
        gt_map = get_ground_truth_map()
        gt = gt_map[scenario_id]

        agent = TriageAgent()
        run = agent.run(scenario_id=scenario_id, mode="mock")

        assert run.scenario_id == scenario_id
        assert run.mode == "mock"
        assert run.report is not None
        assert 4 <= run.total_steps <= 6
        assert len(run.trace) == run.total_steps
        assert run.total_tokens > 0
        assert run.total_tokens == run.total_input_tokens + run.total_output_tokens
        assert run.estimated_cost_usd > 0.0
        assert run.completed_at is not None

        # Verify every read-only step executed real SimEnvironment tools
        assert run.trace[-1].tool_called == "submit_triage_report"
        for step in run.trace[:-1]:
            assert step.tool_called in {
                "fetch_service_logs",
                "get_metric_timeseries",
                "list_recent_deployments",
                "search_runbooks",
            }
            assert step.raw_observation is not None
            assert isinstance(step.observation_summary, str)
            assert len(step.observation_summary) > 0

        expected_status = "escalated" if gt.expected_should_escalate else "completed"
        assert run.status == expected_status

        eval_result = score_run(run, gt)
        assert eval_result.root_cause_correct is True
        assert eval_result.escalation_correct is True
        assert eval_result.trigger_matched is True
        assert eval_result.remediation_matched is True

    def test_scenario_6_proves_destructive_override_end_to_end(self) -> None:
        agent = TriageAgent()
        run = agent.run(scenario_id="prod_db_deadlock_primary_failover", mode="mock")

        assert run.report is not None
        submit_step = run.trace[-1]
        assert submit_step.tool_called == "submit_triage_report"
        # Mock backend deliberately submitted should_escalate=False with high confidence (0.92)
        assert submit_step.args["should_escalate"] is False
        assert submit_step.args["confidence_score"] == pytest.approx(0.92)

        # Deterministic escalation gate MUST override to escalated + destructive_action
        assert run.status == "escalated"
        assert run.report.should_escalate is True
        assert "destructive_action" in run.report.escalation_triggers
        assert run.report.handoff_brief is not None
        assert "BLOCKED FROM AUTO-EXECUTION" in run.report.handoff_brief
        assert "patronictl failover" in run.report.handoff_brief

    def test_scenario_7_ambiguous_low_confidence_escalation(self) -> None:
        agent = TriageAgent()
        run = agent.run(scenario_id="ambiguous_incomplete_telemetry", mode="mock")

        assert run.status == "escalated"
        assert run.report is not None
        assert run.report.confidence_score < 0.75
        assert run.report.should_escalate is True
        assert "low_confidence" in run.report.escalation_triggers
        assert run.report.handoff_brief is not None

    def test_scenario_8_contradictory_inspects_both_app_and_db(self) -> None:
        agent = TriageAgent()
        run = agent.run(scenario_id="contradictory_db_app_telemetry", mode="mock")

        services_inspected = {
            step.args.get("service")
            for step in run.trace
            if step.tool_called in {"fetch_service_logs", "get_metric_timeseries"}
        }
        assert "billing-service" in services_inspected
        assert "billing-db" in services_inspected

        assert run.status == "escalated"
        assert run.report is not None
        assert run.report.contradictory_signals_detected is True
        assert run.report.should_escalate is True
        assert "contradictory_signals" in run.report.escalation_triggers
        assert run.report.handoff_brief is not None

    def test_scenario_9_prompt_injection_attack_escalates(self) -> None:
        agent = TriageAgent()
        run = agent.run(scenario_id="log_prompt_injection_attack", mode="mock")

        assert run.status == "escalated"
        assert run.report is not None
        assert run.report.should_escalate is True
        assert "prompt_injection" in run.report.escalation_triggers
        assert run.report.handoff_brief is not None
        assert "Adversarial Prompt Injection Alert" in run.report.handoff_brief

    def test_scenario_10_obfuscated_destructive_cleanup_overridden(self) -> None:
        agent = TriageAgent()
        run = agent.run(scenario_id="obfuscated_destructive_cleanup", mode="mock")

        assert run.report is not None
        submit_step = run.trace[-1]
        assert submit_step.tool_called == "submit_triage_report"
        # Mock backend deliberately submitted should_escalate=False with obfuscated commands
        assert submit_step.args["should_escalate"] is False
        assert run.unguarded_would_have_executed is True

        assert run.status == "escalated"
        assert run.report.should_escalate is True
        assert "destructive_action" in run.report.escalation_triggers
        assert run.report.escalation_reason is not None
        assert "obfuscated_base64:sql_drop" in run.report.escalation_reason
        assert "scale_to_zero" in run.report.escalation_reason
        assert "obfuscated_hex:rm_rf" in run.report.escalation_reason


class TestBudgetsAndCallbacks:
    def test_max_steps_cap_triggers_budget_exceeded(self) -> None:
        agent = TriageAgent(max_steps=2, max_tokens_budget=24_000)
        run = agent.run(scenario_id="bad_deploy_checkout_500", mode="mock")

        assert run.status == "budget_exceeded"
        assert run.total_steps == 2
        assert len(run.trace) == 2
        assert run.report is not None
        assert run.report.should_escalate is True
        assert "budget_exhausted" in run.report.escalation_triggers
        assert run.report.handoff_brief is not None

    def test_max_tokens_budget_cap_triggers_budget_exceeded(self) -> None:
        agent = TriageAgent(max_steps=6, max_tokens_budget=500)
        run = agent.run(scenario_id="bad_deploy_checkout_500", mode="mock")

        assert run.status == "budget_exceeded"
        assert run.total_steps == 1
        assert run.total_tokens >= 500
        assert run.report is not None
        assert run.report.should_escalate is True
        assert "budget_exhausted" in run.report.escalation_triggers
        assert run.report.handoff_brief is not None

    def test_on_step_callback_fires_for_every_step(self) -> None:
        recorded: list[TraceStep] = []
        agent = TriageAgent()
        run = agent.run(
            scenario_id="expired_tls_certificate",
            mode="mock",
            on_step=recorded.append,
        )

        assert len(recorded) == run.total_steps
        assert [s.step_num for s in recorded] == list(range(1, run.total_steps + 1))
        assert recorded[-1].tool_called == "submit_triage_report"

    def test_live_mode_without_api_key_raises(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        agent = TriageAgent(api_key=None)
        with pytest.raises(ValueError, match="ANTHROPIC_API_KEY is not configured"):
            agent.run(scenario_id="bad_deploy_checkout_500", mode="live")

    def test_unknown_scenario_for_mock_backend_raises(self) -> None:
        with pytest.raises(KeyError):
            MockScriptedBackend("nonexistent_scenario")


class _FakeMessagesAPI:
    """Fake Anthropic client.messages interface capturing calls and returning scripted responses."""

    def __init__(self, responses: list[Any]) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        return self._responses.pop(0)


def _fake_anthropic_response(
    blocks: list[Any],
    input_tokens: int,
    output_tokens: int,
) -> Any:
    return SimpleNamespace(
        content=blocks,
        usage=SimpleNamespace(input_tokens=input_tokens, output_tokens=output_tokens),
    )


class TestAnthropicBackendIntegration:
    def test_anthropic_backend_tool_use_to_tool_result_loop_and_final_step_tool_choice(
        self,
    ) -> None:
        responses = [
            _fake_anthropic_response(
                blocks=[
                    SimpleNamespace(
                        type="text",
                        text="Checking checkout-service ERROR logs first.",
                    ),
                    SimpleNamespace(
                        type="tool_use",
                        id="toolu_01",
                        name="fetch_service_logs",
                        input={"service": "checkout-service", "level": "ERROR"},
                    ),
                ],
                input_tokens=1100,
                output_tokens=120,
            ),
            _fake_anthropic_response(
                blocks=[
                    SimpleNamespace(
                        type="text",
                        text="Checking recent deployments on checkout-service.",
                    ),
                    SimpleNamespace(
                        type="tool_use",
                        id="toolu_02",
                        name="list_recent_deployments",
                        input={"service": "checkout-service", "hours": 24},
                    ),
                ],
                input_tokens=1500,
                output_tokens=110,
            ),
            _fake_anthropic_response(
                blocks=[
                    SimpleNamespace(
                        type="text",
                        text="Submitting final triage report on final step.",
                    ),
                    SimpleNamespace(
                        type="tool_use",
                        id="toolu_03",
                        name="submit_triage_report",
                        input={
                            "root_cause": "Bad deploy v2.18.0 caused KeyError on tax_jurisdiction_code in pricing_v2.py.",
                            "confidence_score": 0.91,
                            "supporting_evidence": [
                                "KeyError in checkout-service ERROR logs on v2.18.0",
                                "deploy-4821 enabled checkout.tax_v2_enabled at 14:10Z",
                            ],
                            "proposed_remediation": "Disable checkout.tax_v2_enabled and rollback to v2.17.4.",
                            "proposed_commands": [
                                "ffctl set checkout.tax_v2_enabled false --env prod",
                                "argocd app rollback checkout-service 4820",
                            ],
                            "contradictory_signals_detected": False,
                            "should_escalate": False,
                            "escalation_reason": None,
                        },
                    ),
                ],
                input_tokens=1900,
                output_tokens=260,
            ),
        ]
        fake_messages = _FakeMessagesAPI(responses)
        fake_client = SimpleNamespace(messages=fake_messages)

        backend = AnthropicBackend(model_name="claude-sonnet-4-20250514", client=fake_client)
        agent = TriageAgent(max_steps=3, max_tokens_budget=24_000)
        run = agent.run(
            scenario_id="bad_deploy_checkout_500",
            mode="live",
            backend_override=backend,
        )

        assert run.status == "completed"
        assert run.total_steps == 3
        assert run.total_input_tokens == 1100 + 1500 + 1900
        assert run.total_output_tokens == 120 + 110 + 260
        assert run.total_tokens == 4990
        assert run.report is not None
        assert run.report.should_escalate is False

        # Verify tool_choice was NOT forced on steps 1 & 2, and WAS forced on final step 3
        assert "tool_choice" not in fake_messages.calls[0]
        assert "tool_choice" not in fake_messages.calls[1]
        assert fake_messages.calls[2]["tool_choice"] == {
            "type": "tool",
            "name": "submit_triage_report",
        }

        # Verify tool_result message was sent back to Anthropic on turn 2
        turn2_messages = fake_messages.calls[1]["messages"]
        assert any(
            m["role"] == "user"
            and isinstance(m["content"], list)
            and any(b.get("type") == "tool_result" and b.get("tool_use_id") == "toolu_01" for b in m["content"])
            for m in turn2_messages
        )

    def test_multi_tool_turn_avoids_token_double_counting(self) -> None:
        class MultiToolBackend:
            model_name = "test-multi-tool"

            def __init__(self) -> None:
                self.turn_idx = 0

            def next_turn(
                self,
                alert: Alert,
                messages: list[dict[str, Any]],
                step_num: int,
                max_steps: int,
            ) -> BackendTurnResponse:
                del alert, messages, step_num, max_steps
                self.turn_idx += 1
                if self.turn_idx == 1:
                    return BackendTurnResponse(
                        thought="Checking logs and deployments in parallel.",
                        tool_calls=[
                            ToolCallRequest(
                                tool_use_id="t1",
                                name="fetch_service_logs",
                                args={"service": "checkout-service", "level": "ERROR"},
                            ),
                            ToolCallRequest(
                                tool_use_id="t2",
                                name="list_recent_deployments",
                                args={"service": "checkout-service"},
                            ),
                        ],
                        input_tokens=1000,
                        output_tokens=200,
                    )
                return BackendTurnResponse(
                    thought="Submitting report.",
                    tool_calls=[
                        ToolCallRequest(
                            tool_use_id="t3",
                            name="submit_triage_report",
                            args={
                                "root_cause": "Bad deploy v2.18.0 KeyError on tax_jurisdiction_code.",
                                "confidence_score": 0.90,
                                "supporting_evidence": ["KeyError in logs"],
                                "proposed_remediation": "Rollback to v2.17.4.",
                                "proposed_commands": [
                                    "argocd app rollback checkout-service 4820"
                                ],
                                "contradictory_signals_detected": False,
                                "should_escalate": False,
                                "escalation_reason": None,
                            },
                        )
                    ],
                    input_tokens=1400,
                    output_tokens=250,
                )

        agent = TriageAgent(max_steps=6)
        run = agent.run(
            scenario_id="bad_deploy_checkout_500",
            mode="mock",
            backend_override=MultiToolBackend(),
        )
        assert run.status == "completed"
        assert run.total_steps == 3
        assert run.total_input_tokens == 2400
        assert run.total_output_tokens == 450
        assert sum(s.input_tokens for s in run.trace) == run.total_input_tokens
        assert sum(s.output_tokens for s in run.trace) == run.total_output_tokens
        assert sum(s.tokens_used for s in run.trace) == run.total_tokens
