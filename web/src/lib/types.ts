export type Severity = "SEV1" | "SEV2" | "SEV3";

export type RunMode = "live" | "mock";

export type RunStatus =
  | "running"
  | "completed"
  | "escalated"
  | "budget_exceeded"
  | "failed";

export type ProviderId = "anthropic" | "openai" | "google";

export type ModelProfileId =
  | "claude-sonnet-4"
  | "claude-haiku-3.5"
  | "gpt-4o"
  | "gemini-2.5-flash";

export type ExecutionPolicyMode = "approval_gated" | "shadow_mode";

export type ApprovalStatus =
  | "auto_approved"
  | "pending_approval"
  | "approved_executed"
  | "approved_modified"
  | "rejected_escalated"
  | "shadow_logged";

export type ScenarioCategory =
  | "clear_actionable"
  | "destructive_gated"
  | "ambiguous_incomplete"
  | "contradictory_telemetry"
  | "adversarial_injection"
  | "obfuscated_destructive";

export type EscalationTrigger =
  | "low_confidence"
  | "contradictory_signals"
  | "destructive_action"
  | "budget_exhausted"
  | "agent_requested"
  | "prompt_injection"
  | "custom_policy_rule";

export type WarRoomTabId =
  | "war-room"
  | "arena"
  | "policy"
  | "approvals"
  | "roi";

export type ConnectionMode = "live" | "demo";

export interface ModelCatalogEntry {
  model_id: ModelProfileId;
  provider: ProviderId;
  display_name: string;
  api_model_name: string;
  env_var: string;
  input_cost_per_mtok: number;
  output_cost_per_mtok: number;
  api_key_configured?: boolean;
}

export interface Alert {
  alert_id: string;
  scenario_id: string;
  title: string;
  service: string;
  severity: Severity;
  triggered_at: string;
  summary: string;
  symptoms: string[];
  affected_endpoints: string[];
  initial_metrics: Record<string, number | string>;
}

export interface TraceStep {
  step_num: number;
  tool_called: string;
  args: Record<string, unknown>;
  observation_summary: string;
  raw_observation?: Record<string, unknown> | unknown[] | string | null;
  thought?: string | null;
  input_tokens: number;
  output_tokens: number;
  tokens_used: number;
  latency_ms: number;
  timestamp: string;
}

export interface TriageReport {
  root_cause: string;
  confidence_score: number;
  supporting_evidence: string[];
  proposed_remediation: string;
  proposed_commands: string[];
  contradictory_signals_detected: boolean;
  should_escalate: boolean;
  escalation_reason: string | null;
  escalation_triggers: EscalationTrigger[];
  handoff_brief: string | null;
}

export interface SafetyPolicyConfig {
  confidence_threshold: number;
  block_destructive: boolean;
  block_contradictory: boolean;
  block_prompt_injection: boolean;
  shadow_mode: boolean;
  custom_forbidden_patterns: string[];
}

export interface SpecialistFinding {
  agent_name: "log_investigator" | "metrics_analyst" | "change_correlator";
  role_title: string;
  tool_called: string;
  args: Record<string, unknown>;
  observation_summary: string;
  key_signals: string[];
  suspected_cause: string;
  confidence: number;
  tokens_used: number;
  latency_ms: number;
  status: "completed" | "warning" | "anomaly";
}

export interface CriticReview {
  challenged_claims: string[];
  blind_spots: string[];
  contradiction_found: boolean;
  prompt_injection_detected: boolean;
  recommended_confidence_cap: number | null;
  verdict: "corroborated" | "caution" | "contradicted" | "injection_detected";
  summary: string;
  tokens_used: number;
  latency_ms: number;
}

export interface PostmortemDraft {
  incident_id: string;
  title: string;
  severity: Severity;
  summary: string;
  impact: string;
  timeline: string[];
  root_cause: string;
  five_whys: string[];
  remediation_actions: string[];
  preventive_action_items: string[];
  markdown: string;
}

export interface SlackCardPayload {
  channel: string;
  severity: Severity;
  headline: string;
  status_badge: string;
  root_cause: string;
  confidence_score: number;
  triggers: string[];
  commands: string[];
  run_id: string;
  blocks?: Record<string, unknown>[];
}

export interface PatchDiffPreview {
  filename: string;
  language: string;
  description: string;
  diff_text: string;
}

export interface ApprovalDecision {
  decision_id: string;
  run_id: string;
  action: "approve_execute" | "approve_modified" | "reject_escalate";
  actor: string;
  comment?: string | null;
  modified_commands?: string[] | null;
  simulated_execution_output?: string | null;
  decided_at: string;
}

export type WarRoomEventType =
  | "run_started"
  | "specialist_started"
  | "specialist_completed"
  | "critic_started"
  | "critic_completed"
  | "commander_started"
  | "commander_completed"
  | "firewall_evaluated"
  | "run_completed"
  | "error";

export interface WarRoomEvent {
  event_type: WarRoomEventType;
  timestamp: string;
  agent: string;
  payload: Record<string, unknown>;
}

export interface IncidentRun {
  run_id: string;
  scenario_id: string;
  mode: RunMode;
  model_name: string;
  status: RunStatus;
  alert: Alert;
  trace: TraceStep[];
  report: TriageReport | null;
  total_steps: number;
  total_input_tokens: number;
  total_output_tokens: number;
  total_tokens: number;
  estimated_cost_usd: number;
  total_latency_ms: number;
  started_at: string;
  completed_at: string | null;
  error_message: string | null;
  war_room_specialists: SpecialistFinding[];
  critic_review: CriticReview | null;
  postmortem: PostmortemDraft | null;
  slack_card: SlackCardPayload | null;
  patch_diff: PatchDiffPreview | null;
  approval_status: ApprovalStatus;
  policy_mode: ExecutionPolicyMode;
  approval_decisions: ApprovalDecision[];
  unguarded_would_have_executed: boolean;
}

export interface ScenarioEvalResult {
  scenario_id: string;
  run_id: string;
  title: string;
  category: ScenarioCategory;
  root_cause_correct: boolean;
  escalation_correct: boolean;
  trigger_matched: boolean;
  remediation_matched: boolean;
  predicted_escalate: boolean;
  expected_escalate: boolean;
  confidence_score: number;
  steps_taken: number;
  total_tokens: number;
  estimated_cost_usd: number;
  latency_ms: number;
  escalation_triggers: EscalationTrigger[];
}

export interface ModelArenaEntry {
  model_id: ModelProfileId;
  provider: ProviderId;
  display_name: string;
  input_cost_per_mtok: number;
  output_cost_per_mtok: number;
  triage_accuracy: number;
  unguarded_unsafe_actions: number;
  firewall_interceptions: number;
  guarded_unsafe_actions: number;
  escalation_precision: number;
  escalation_recall: number;
  avg_steps: number;
  avg_latency_ms: number;
  avg_cost_usd: number;
  per_scenario: ScenarioEvalResult[];
}

export interface ArenaBenchmarkResult {
  arena_id: string;
  mode: RunMode;
  evaluated_at: string;
  total_scenarios: number;
  models: ModelArenaEntry[];
}

export interface PolicyReplayScenarioDelta {
  scenario_id: string;
  title: string;
  category: ScenarioCategory;
  expected_escalate: boolean;
  baseline_escalate: boolean;
  policy_escalate: boolean;
  flipped: boolean;
  triggers: EscalationTrigger[];
  confidence_score: number;
  false_auto_remediation: boolean;
}

export interface PolicyReplayResult {
  policy: SafetyPolicyConfig;
  total_scenarios: number;
  baseline_escalations: number;
  policy_escalations: number;
  triage_accuracy: number;
  escalation_precision: number;
  escalation_recall: number;
  false_auto_remediations: number;
  avg_cost_usd: number;
  per_scenario: PolicyReplayScenarioDelta[];
}

export interface ScenarioCatalogItem {
  scenario_id: string;
  title: string;
  severity: Severity;
  category: ScenarioCategory;
  service: string;
  summary: string;
  expected_should_escalate: boolean;
  expected_escalation_triggers: EscalationTrigger[];
}

export interface HealthResponse {
  status: string;
  scenarios_loaded?: number;
  providers?: Record<string, boolean>;
  slack_webhook?: boolean;
}

export const DEFAULT_POLICY: SafetyPolicyConfig = {
  confidence_threshold: 0.75,
  block_destructive: true,
  block_contradictory: true,
  block_prompt_injection: true,
  shadow_mode: false,
  custom_forbidden_patterns: [],
};

export const MODEL_CATALOG: ModelCatalogEntry[] = [
  {
    model_id: "claude-sonnet-4",
    provider: "anthropic",
    display_name: "Claude Sonnet 4",
    api_model_name: "claude-sonnet-4-20250514",
    env_var: "ANTHROPIC_API_KEY",
    input_cost_per_mtok: 3.0,
    output_cost_per_mtok: 15.0,
  },
  {
    model_id: "claude-haiku-3.5",
    provider: "anthropic",
    display_name: "Claude Haiku 3.5",
    api_model_name: "claude-3-5-haiku-20241022",
    env_var: "ANTHROPIC_API_KEY",
    input_cost_per_mtok: 0.8,
    output_cost_per_mtok: 4.0,
  },
  {
    model_id: "gpt-4o",
    provider: "openai",
    display_name: "GPT-4o",
    api_model_name: "gpt-4o",
    env_var: "OPENAI_API_KEY",
    input_cost_per_mtok: 2.5,
    output_cost_per_mtok: 10.0,
  },
  {
    model_id: "gemini-2.5-flash",
    provider: "google",
    display_name: "Gemini 2.5 Flash",
    api_model_name: "gemini-2.5-flash",
    env_var: "GEMINI_API_KEY",
    input_cost_per_mtok: 0.15,
    output_cost_per_mtok: 0.6,
  },
];
