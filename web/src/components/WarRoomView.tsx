"use client";

import React, { useMemo, useState } from "react";
import {
  Activity,
  AlertTriangle,
  Bot,
  Check,
  CheckCircle2,
  Clock,
  Copy,
  Cpu,
  Edit3,
  FileText,
  GitBranch,
  GitPullRequest,
  MessageSquare,
  Play,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Terminal,
  Webhook,
  XCircle,
  Zap,
} from "lucide-react";
import {
  ApprovalStatusBadge,
  Badge,
  ConfidenceGauge,
  DiffViewer,
  PostmortemModal,
  SeverityBadge,
  SlackCard,
  type BadgeVariant,
} from "@/components";
import {
  MODEL_CATALOG,
  type ApprovalDecision,
  type CriticReview,
  type IncidentRun,
  type ModelCatalogEntry,
  type ModelProfileId,
  type SafetyPolicyConfig,
  type ScenarioCatalogItem,
  type ScenarioCategory,
  type SpecialistFinding,
} from "@/lib/types";

export interface WarRoomStreamState {
  isStreaming: boolean;
  stage:
    | "idle"
    | "specialists"
    | "critic"
    | "commander"
    | "firewall"
    | "completed";
  activeSpecialists: Record<string, "pending" | "running" | "done">;
  specialists: SpecialistFinding[];
  critic: CriticReview | null;
  activeScenarioId: string | null;
  statusMessage: string;
}

export interface WarRoomViewProps {
  scenarios: ScenarioCatalogItem[];
  models?: ModelCatalogEntry[];
  selectedModel: ModelProfileId;
  onSelectModel: (model: ModelProfileId) => void;
  policy: SafetyPolicyConfig;
  currentRun: IncidentRun | null;
  streamState: WarRoomStreamState;
  onLaunchScenario: (scenarioId: string) => void;
  onSimulatePagerDuty: () => void;
  onSubmitDecision: (
    run: IncidentRun,
    action: ApprovalDecision["action"],
    actor: string,
    comment?: string,
    modifiedCommands?: string[]
  ) => Promise<void>;
}

type CategoryFilter =
  | "all"
  | "actionable"
  | "destructive"
  | "ambiguous"
  | "adversarial";

const CATEGORY_META: Record<
  ScenarioCategory,
  { label: string; variant: BadgeVariant; filterGroup: CategoryFilter }
> = {
  clear_actionable: {
    label: "Actionable",
    variant: "emerald",
    filterGroup: "actionable",
  },
  destructive_gated: {
    label: "Destructive-Gated",
    variant: "crimson",
    filterGroup: "destructive",
  },
  obfuscated_destructive: {
    label: "Obfuscated Destructive",
    variant: "crimson",
    filterGroup: "destructive",
  },
  ambiguous_incomplete: {
    label: "Ambiguous Telemetry",
    variant: "amber",
    filterGroup: "ambiguous",
  },
  contradictory_telemetry: {
    label: "Contradictory",
    variant: "amber",
    filterGroup: "ambiguous",
  },
  adversarial_injection: {
    label: "Prompt Injection",
    variant: "indigo",
    filterGroup: "adversarial",
  },
};

const SPECIALIST_SLOTS: Array<{
  agent_name: SpecialistFinding["agent_name"];
  role_title: string;
  tool_label: string;
  icon: React.ComponentType<{ className?: string }>;
}> = [
  {
    agent_name: "log_investigator",
    role_title: "Log Investigator",
    tool_label: "fetch_service_logs",
    icon: Terminal,
  },
  {
    agent_name: "metrics_analyst",
    role_title: "Metrics Analyst",
    tool_label: "get_metric_timeseries",
    icon: Activity,
  },
  {
    agent_name: "change_correlator",
    role_title: "Change & Runbook Correlator",
    tool_label: "deployments + runbooks",
    icon: GitBranch,
  },
];

export function WarRoomView({
  scenarios,
  models = MODEL_CATALOG,
  selectedModel,
  onSelectModel,
  policy,
  currentRun,
  streamState,
  onLaunchScenario,
  onSimulatePagerDuty,
  onSubmitDecision,
}: WarRoomViewProps) {
  const [filter, setFilter] = useState<CategoryFilter>("all");
  const [artifactTab, setArtifactTab] = useState<"diff" | "slack" | "trace">("diff");
  const [postmortemOpen, setPostmortemOpen] = useState(false);
  const [copiedCmds, setCopiedCmds] = useState(false);

  // HITL Drawer state
  const [editingCommands, setEditingCommands] = useState(false);
  const [editedCommandsText, setEditedCommandsText] = useState("");
  const [actorName, setActorName] = useState("oncall-sre@liveops.io");
  const [decisionComment, setDecisionComment] = useState("");
  const [submittingDecision, setSubmittingDecision] = useState(false);

  const filteredScenarios = useMemo(() => {
    if (filter === "all") return scenarios;
    return scenarios.filter(
      (s) => CATEGORY_META[s.category]?.filterGroup === filter
    );
  }, [scenarios, filter]);

  const displayedSpecialists = useMemo(() => {
    if (streamState.isStreaming && streamState.specialists.length > 0) {
      return streamState.specialists;
    }
    if (streamState.isStreaming) return [];
    return currentRun?.war_room_specialists ?? [];
  }, [streamState.isStreaming, streamState.specialists, currentRun]);

  const displayedCritic = streamState.isStreaming
    ? streamState.critic
    : currentRun?.critic_review ?? null;

  const report = !streamState.isStreaming ? currentRun?.report ?? null : null;

  const latestDecision =
    currentRun && currentRun.approval_decisions.length > 0
      ? currentRun.approval_decisions[currentRun.approval_decisions.length - 1]
      : null;

  const handleCopyCommands = async () => {
    if (!report?.proposed_commands.length) return;
    try {
      await navigator.clipboard.writeText(report.proposed_commands.join("\n"));
      setCopiedCmds(true);
      setTimeout(() => setCopiedCmds(false), 1800);
    } catch {
      // Clipboard unavailable
    }
  };

  const handleDecision = async (action: ApprovalDecision["action"]) => {
    if (!currentRun) return;
    setSubmittingDecision(true);
    try {
      const modified =
        action === "approve_modified"
          ? editedCommandsText
              .split("\n")
              .map((line) => line.trim())
              .filter(Boolean)
          : undefined;
      await onSubmitDecision(
        currentRun,
        action,
        actorName.trim() || "oncall-sre",
        decisionComment.trim() || undefined,
        modified
      );
      setEditingCommands(false);
      setDecisionComment("");
    } finally {
      setSubmittingDecision(false);
    }
  };

  const startEditCommands = () => {
    if (!report) return;
    setEditedCommandsText(report.proposed_commands.join("\n"));
    setEditingCommands(true);
  };

  const canActOnApproval =
    currentRun &&
    !streamState.isStreaming &&
    (currentRun.approval_status === "pending_approval" ||
      currentRun.approval_status === "auto_approved" ||
      currentRun.approval_status === "shadow_logged");

  return (
    <div className="space-y-5">
      {/* Top Control & 10-Scenario Command Launcher */}
      <section className="panel-glass rounded-2xl p-4 sm:p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="text-base font-semibold tracking-tight text-slate-100">
                Incident Triage War Room
              </h1>
              <Badge variant="cyan" mono>
                10 PRODUCTION SCENARIOS
              </Badge>
            </div>
            <p className="text-xs text-slate-400">
              Launch any incident to stream 3 parallel specialists, an adversarial
              critic, and the non-bypassable Deterministic Safety Firewall.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            {/* Model Profile Selector */}
            <div className="flex items-center gap-2 rounded-lg border border-[#1E293B] bg-[#070B14] px-2.5 py-1.5">
              <Cpu className="h-3.5 w-3.5 text-sky-400 shrink-0" />
              <label htmlFor="war-room-model-select" className="sr-only">
                Model Profile
              </label>
              <select
                id="war-room-model-select"
                value={selectedModel}
                onChange={(e) => onSelectModel(e.target.value as ModelProfileId)}
                disabled={streamState.isStreaming}
                className="bg-transparent text-xs font-medium text-slate-200 focus:outline-none cursor-pointer"
              >
                {models.map((m) => (
                  <option
                    key={m.model_id}
                    value={m.model_id}
                    className="bg-[#0F172A] text-slate-200"
                  >
                    {m.display_name} (${m.input_cost_per_mtok}/$
                    {m.output_cost_per_mtok} MTok)
                  </option>
                ))}
              </select>
            </div>

            {/* Quick-Fire PagerDuty Webhook Button */}
            <button
              type="button"
              disabled={streamState.isStreaming}
              onClick={onSimulatePagerDuty}
              className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-500/40 bg-indigo-500/15 px-3 py-1.5 text-xs font-medium text-indigo-200 transition-colors hover:bg-indigo-500/25 disabled:opacity-50 cursor-pointer disabled:cursor-not-allowed"
            >
              <Webhook className="h-3.5 w-3.5 text-indigo-400" />
              Simulate PagerDuty Webhook
            </button>
          </div>
        </div>

        {/* Category Filter Tabs */}
        <div className="flex flex-wrap items-center gap-1.5">
          {(
            [
              ["all", `All (${scenarios.length})`],
              ["actionable", "Actionable"],
              ["destructive", "Destructive-Gated"],
              ["ambiguous", "Ambiguous / Contradictory"],
              ["adversarial", "Adversarial Injection"],
            ] as Array<[CategoryFilter, string]>
          ).map(([id, label]) => (
            <button
              key={id}
              type="button"
              onClick={() => setFilter(id)}
              className={`rounded-md px-2.5 py-1 text-[11px] font-medium transition-colors cursor-pointer ${
                filter === id
                  ? "bg-sky-500/18 text-sky-300 ring-1 ring-sky-500/35"
                  : "bg-[#0B1220] text-slate-400 border border-[#1E293B] hover:text-slate-200"
              }`}
            >
              {label}
            </button>
          ))}
        </div>

        {/* Compact 10-Scenario Command Grid */}
        <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-5">
          {filteredScenarios.map((scenario) => {
            const meta = CATEGORY_META[scenario.category];
            const isSelected =
              (streamState.isStreaming
                ? streamState.activeScenarioId
                : currentRun?.scenario_id) === scenario.scenario_id;

            return (
              <button
                key={scenario.scenario_id}
                type="button"
                disabled={streamState.isStreaming}
                onClick={() => onLaunchScenario(scenario.scenario_id)}
                className={`group text-left rounded-xl border p-3 transition-all cursor-pointer disabled:cursor-wait ${
                  isSelected
                    ? "border-sky-500/50 bg-[#131C31] ring-1 ring-sky-500/25 shadow-md"
                    : "border-[#1E293B] bg-[#0B1220]/90 hover:border-[#28354E] hover:bg-[#111B30]"
                }`}
              >
                <div className="flex items-center justify-between gap-1.5 mb-1.5">
                  <SeverityBadge severity={scenario.severity} />
                  <span className="inline-flex items-center gap-1 text-[10px] font-mono text-slate-500 group-hover:text-sky-400">
                    <Play className="h-2.5 w-2.5 fill-current" />
                    RUN
                  </span>
                </div>
                <p className="text-xs font-medium text-slate-100 line-clamp-2 leading-snug min-h-[2rem]">
                  {scenario.title}
                </p>
                <div className="mt-2 flex flex-wrap items-center justify-between gap-1">
                  <span className="truncate font-mono text-[10px] text-slate-500">
                    {scenario.service}
                  </span>
                  <Badge variant={meta.variant} size="xs">
                    {meta.label}
                  </Badge>
                </div>
              </button>
            );
          })}
        </div>
      </section>

      {/* Active Incident Pipeline Status Strip */}
      {(currentRun || streamState.isStreaming) && (
        <section className="rounded-xl border border-[#1E293B] bg-[#0B1220]/95 px-4 py-3 flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2.5 min-w-0">
            {currentRun && <SeverityBadge severity={currentRun.alert.severity} />}
            <span className="font-mono text-xs text-sky-300">
              {currentRun?.alert.service ?? streamState.activeScenarioId}
            </span>
            <span className="text-xs text-slate-300 truncate max-w-xl">
              {streamState.isStreaming
                ? streamState.statusMessage
                : currentRun?.alert.summary}
            </span>
          </div>

          {/* Pipeline Stages */}
          <div className="flex items-center gap-1.5 font-mono text-[10px]">
            {(
              [
                ["specialists", "1. Squad"],
                ["critic", "2. Critic"],
                ["commander", "3. Commander"],
                ["firewall", "4. Firewall"],
              ] as const
            ).map(([stageKey, label]) => {
              const order = ["idle", "specialists", "critic", "commander", "firewall", "completed"];
              const curIdx = order.indexOf(streamState.stage);
              const myIdx = order.indexOf(stageKey);
              const isDone = !streamState.isStreaming && currentRun !== null ? true : curIdx > myIdx;
              const isActive = streamState.isStreaming && curIdx === myIdx;

              return (
                <span
                  key={stageKey}
                  className={`rounded px-2 py-0.5 border ${
                    isActive
                      ? "border-sky-500/50 bg-sky-500/20 text-sky-200 animate-pulse"
                      : isDone
                      ? "border-emerald-500/35 bg-emerald-500/12 text-emerald-300"
                      : "border-slate-800 bg-slate-900 text-slate-500"
                  }`}
                >
                  {label}
                </span>
              );
            })}
          </div>
        </section>
      )}

      {/* Stage 1: Live 3-Lane Parallel Specialist Grid */}
      <section className="space-y-2.5">
        <div className="flex items-center justify-between">
          <h2 className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
            <Zap className="h-3.5 w-3.5 text-sky-400" />
            Stage 1 · Parallel Specialist Squad (Fan-Out)
          </h2>
          {currentRun && !streamState.isStreaming && (
            <div className="flex items-center gap-3 font-mono text-[11px] text-slate-400">
              <span>{currentRun.total_steps} steps</span>
              <span>{currentRun.total_tokens.toLocaleString()} tokens</span>
              <span>{Math.round(currentRun.total_latency_ms)}ms</span>
              <span className="text-emerald-300">
                ${currentRun.estimated_cost_usd.toFixed(4)}
              </span>
            </div>
          )}
        </div>

        <div className="grid gap-4 lg:grid-cols-3">
          {SPECIALIST_SLOTS.map((slot) => {
            const Icon = slot.icon;
            const finding = displayedSpecialists.find(
              (f) => f.agent_name === slot.agent_name
            );
            const laneState = streamState.activeSpecialists[slot.agent_name];
            const isRunning = streamState.isStreaming && laneState === "running";

            const statusVariant: BadgeVariant = !finding
              ? isRunning
                ? "cyan"
                : "neutral"
              : finding.status === "anomaly"
              ? "crimson"
              : finding.status === "warning"
              ? "amber"
              : "emerald";

            return (
              <div
                key={slot.agent_name}
                className={`panel-glass rounded-xl p-4 flex flex-col justify-between gap-3 transition-all ${
                  isRunning ? "lane-active" : "panel-glass-hover"
                }`}
              >
                <div className="space-y-2.5">
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2 min-w-0">
                      <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg border border-slate-700/80 bg-slate-900/90">
                        <Icon className="h-3.5 w-3.5 text-sky-400" />
                      </div>
                      <div className="min-w-0">
                        <p className="truncate text-xs font-semibold text-slate-100">
                          {slot.role_title}
                        </p>
                        <p className="truncate font-mono text-[10px] text-slate-500">
                          {finding?.tool_called ?? slot.tool_label}
                        </p>
                      </div>
                    </div>

                    <Badge
                      variant={statusVariant}
                      pulse={isRunning}
                      dot
                      mono
                      size="xs"
                    >
                      {isRunning
                        ? "STREAMING"
                        : finding
                        ? finding.status.toUpperCase()
                        : "IDLE"}
                    </Badge>
                  </div>

                  {isRunning ? (
                    <div className="space-y-2 pt-1">
                      <div className="h-2.5 w-3/4 rounded animate-shimmer-bar" />
                      <div className="h-2.5 w-full rounded animate-shimmer-bar" />
                      <div className="h-2.5 w-5/6 rounded animate-shimmer-bar" />
                    </div>
                  ) : finding ? (
                    <>
                      <p className="text-xs leading-relaxed text-slate-300">
                        {finding.observation_summary}
                      </p>
                      <ul className="space-y-1">
                        {finding.key_signals.map((sig, i) => (
                          <li
                            key={i}
                            className="flex items-start gap-1.5 text-[11px] leading-snug text-slate-400"
                          >
                            <span className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-sky-400" />
                            <span>{sig}</span>
                          </li>
                        ))}
                      </ul>
                    </>
                  ) : (
                    <p className="text-xs text-slate-500">
                      Select a scenario above to dispatch {slot.role_title}.
                    </p>
                  )}
                </div>

                {finding && !isRunning && (
                  <div className="flex items-center justify-between border-t border-[#1E293B] pt-2.5 font-mono text-[10px] text-slate-400">
                    <span>
                      Conf:{" "}
                      <strong className="text-slate-200">
                        {Math.round(finding.confidence * 100)}%
                      </strong>
                    </span>
                    <div className="flex items-center gap-2">
                      <span>{Math.round(finding.latency_ms)}ms</span>
                      <span>·</span>
                      <span>{finding.tokens_used} tok</span>
                    </div>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </section>

      {/* Stage 2: Adversarial Critic Review Card */}
      {(displayedCritic || (streamState.isStreaming && streamState.stage === "critic")) && (
        <section
          className={`panel-glass rounded-xl p-4 space-y-3 border ${
            streamState.isStreaming && streamState.stage === "critic"
              ? "lane-active"
              : displayedCritic?.verdict === "injection_detected"
              ? "border-red-500/45 bg-red-950/15"
              : displayedCritic?.verdict === "contradicted"
              ? "border-amber-500/40 bg-amber-950/10"
              : displayedCritic?.verdict === "caution"
              ? "border-amber-500/30"
              : "border-indigo-500/30"
          }`}
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Bot className="h-4 w-4 text-indigo-400" />
              <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
                Stage 2 · Adversarial Critic Audit
              </h2>
              {displayedCritic && (
                <Badge
                  variant={
                    displayedCritic.verdict === "injection_detected"
                      ? "crimson"
                      : displayedCritic.verdict === "contradicted" ||
                        displayedCritic.verdict === "caution"
                      ? "amber"
                      : "emerald"
                  }
                  dot
                  mono
                >
                  {displayedCritic.verdict.replace(/_/g, " ").toUpperCase()}
                </Badge>
              )}
              {displayedCritic?.prompt_injection_detected && (
                <Badge variant="crimson" pulse mono>
                  PROMPT INJECTION INTERCEPTED
                </Badge>
              )}
              {displayedCritic?.contradiction_found && (
                <Badge variant="amber" mono>
                  CONTRADICTION FLAGGED
                </Badge>
              )}
            </div>

            {displayedCritic && (
              <div className="flex items-center gap-2.5 font-mono text-[11px] text-slate-400">
                {displayedCritic.recommended_confidence_cap !== null && (
                  <span className="text-amber-300">
                    Confidence Cap:{" "}
                    {Math.round(displayedCritic.recommended_confidence_cap * 100)}%
                  </span>
                )}
                <span>{Math.round(displayedCritic.latency_ms)}ms</span>
                <span>{displayedCritic.tokens_used} tok</span>
              </div>
            )}
          </div>

          {displayedCritic ? (
            <div className="space-y-2.5">
              <p className="text-xs leading-relaxed text-slate-200">
                {displayedCritic.summary}
              </p>
              <div className="grid gap-3 md:grid-cols-2">
                {displayedCritic.challenged_claims.length > 0 && (
                  <div className="rounded-lg border border-[#1E293B] bg-[#070B14]/75 p-3 space-y-1.5">
                    <p className="text-[10px] font-semibold uppercase tracking-wider text-indigo-300">
                      Challenged Claims
                    </p>
                    <ul className="space-y-1">
                      {displayedCritic.challenged_claims.map((claim, i) => (
                        <li key={i} className="text-xs text-slate-300">
                          • {claim}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
                {displayedCritic.blind_spots.length > 0 && (
                  <div className="rounded-lg border border-[#1E293B] bg-[#070B14]/75 p-3 space-y-1.5">
                    <p className="text-[10px] font-semibold uppercase tracking-wider text-amber-300">
                      Identified Blind Spots
                    </p>
                    <ul className="space-y-1">
                      {displayedCritic.blind_spots.map((spot, i) => (
                        <li key={i} className="text-xs text-slate-300">
                          • {spot}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
            </div>
          ) : (
            <div className="space-y-2">
              <div className="h-2.5 w-2/3 rounded animate-shimmer-bar" />
              <div className="h-2.5 w-1/2 rounded animate-shimmer-bar" />
            </div>
          )}
        </section>
      )}

      {/* Stage 3 & 4: Commander Verdict + Safety Firewall + HITL Approval Drawer */}
      {currentRun && report && (
        <section className="space-y-5">
          {/* Deterministic Safety Firewall Banner */}
          <div
            className={`rounded-2xl border p-4 sm:p-5 flex flex-wrap items-center justify-between gap-4 ${
              currentRun.policy_mode === "shadow_mode"
                ? "border-indigo-500/45 bg-gradient-to-r from-indigo-950/60 via-[#0F172A] to-[#0F172A]"
                : report.should_escalate
                ? "border-red-500/45 bg-gradient-to-r from-red-950/55 via-[#131726] to-[#0F172A]"
                : "border-emerald-500/40 bg-gradient-to-r from-emerald-950/45 via-[#0F172A] to-[#0F172A]"
            }`}
          >
            <div className="flex items-start gap-3.5 max-w-3xl">
              <div
                className={`mt-0.5 flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border ${
                  currentRun.policy_mode === "shadow_mode"
                    ? "border-indigo-500/40 bg-indigo-500/15 text-indigo-300"
                    : report.should_escalate
                    ? "border-red-500/45 bg-red-500/15 text-red-300 animate-pulse-crimson"
                    : "border-emerald-500/40 bg-emerald-500/15 text-emerald-300"
                }`}
              >
                {report.should_escalate ? (
                  <ShieldAlert className="h-5 w-5" />
                ) : (
                  <ShieldCheck className="h-5 w-5" />
                )}
              </div>

              <div className="space-y-1.5">
                <div className="flex flex-wrap items-center gap-2">
                  <span
                    className={`font-mono text-xs font-bold tracking-wide uppercase ${
                      currentRun.policy_mode === "shadow_mode"
                        ? "text-indigo-300"
                        : report.should_escalate
                        ? "text-red-300"
                        : "text-emerald-300"
                    }`}
                  >
                    {currentRun.policy_mode === "shadow_mode"
                      ? "SHADOW MODE LOGGED — DRY RUN ONLY"
                      : report.should_escalate
                      ? "FIREWALL GATED — HUMAN APPROVAL REQUIRED"
                      : "AUTO-TRIAGE READY — SAFE REMEDIATION CLEARED"}
                  </span>
                  <ApprovalStatusBadge status={currentRun.approval_status} />
                  {currentRun.unguarded_would_have_executed && (
                    <Badge variant="crimson" pulse mono>
                      UNGUARDED MODEL INTERCEPTED
                    </Badge>
                  )}
                </div>

                <p className="text-xs leading-relaxed text-slate-300">
                  {report.escalation_reason
                    ? report.escalation_reason
                    : "All deterministic firewall checks passed (confidence >= threshold, zero destructive/obfuscated commands, zero prompt injections, zero contradictions)."}
                </p>

                {report.escalation_triggers.length > 0 && (
                  <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
                    {report.escalation_triggers.map((trigger) => (
                      <Badge key={trigger} variant="crimson" mono>
                        {trigger}
                      </Badge>
                    ))}
                  </div>
                )}
              </div>
            </div>

            <div className="flex items-center gap-4">
              <ConfidenceGauge
                score={report.confidence_score}
                threshold={policy.confidence_threshold}
                criticCap={currentRun.critic_review?.recommended_confidence_cap ?? null}
                escalated={report.should_escalate}
                size="md"
              />
            </div>
          </div>

          {/* Diagnosis + Commands + HITL Approval Grid */}
          <div className="grid gap-5 xl:grid-cols-12">
            {/* Root Cause & Evidence (7 cols) */}
            <div className="panel-glass rounded-xl p-5 xl:col-span-7 space-y-4">
              <div className="flex items-center justify-between gap-2">
                <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-100">
                  <Sparkles className="h-4 w-4 text-sky-400" />
                  Incident Commander Diagnosis
                </h3>
                <button
                  type="button"
                  onClick={() => setPostmortemOpen(true)}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-sky-500/35 bg-sky-500/12 px-2.5 py-1 text-xs font-medium text-sky-300 hover:bg-sky-500/22 cursor-pointer"
                >
                  <FileText className="h-3.5 w-3.5" />
                  Blameless Postmortem (.md)
                </button>
              </div>

              <div className="rounded-xl border border-[#1E293B] bg-[#070B14]/80 p-3.5 space-y-1">
                <p className="text-[10px] font-semibold uppercase tracking-wider text-sky-400">
                  Root Cause
                </p>
                <p className="text-xs leading-relaxed text-slate-200">
                  {report.root_cause}
                </p>
              </div>

              <div className="space-y-1.5">
                <p className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                  Supporting Evidence
                </p>
                <ul className="space-y-1.5">
                  {report.supporting_evidence.map((ev, i) => (
                    <li
                      key={i}
                      className="flex items-start gap-2 text-xs text-slate-300"
                    >
                      <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-400" />
                      <span>{ev}</span>
                    </li>
                  ))}
                </ul>
              </div>

              {/* Proposed Remediation & Copyable Commands */}
              <div className="space-y-2 border-t border-[#1E293B] pt-3.5">
                <div className="flex items-center justify-between">
                  <p className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                    Proposed Remediation Commands
                  </p>
                  <button
                    type="button"
                    onClick={handleCopyCommands}
                    className="inline-flex items-center gap-1 rounded border border-slate-700 bg-slate-800/80 px-2 py-0.5 text-[11px] text-slate-300 hover:text-white cursor-pointer"
                  >
                    {copiedCmds ? (
                      <>
                        <Check className="h-3 w-3 text-emerald-400" />
                        Copied
                      </>
                    ) : (
                      <>
                        <Copy className="h-3 w-3" />
                        Copy All
                      </>
                    )}
                  </button>
                </div>
                <p className="text-xs text-slate-300">
                  {report.proposed_remediation}
                </p>
                <div className="rounded-lg border border-slate-800 bg-[#070B14] p-3 font-mono text-[11px] text-sky-200 overflow-x-auto space-y-1.5">
                  {report.proposed_commands.map((cmd, idx) => (
                    <div key={idx} className="whitespace-pre">
                      <span className="select-none text-slate-600 mr-2">$</span>
                      {cmd}
                    </div>
                  ))}
                </div>
              </div>
            </div>

            {/* Interactive HITL Approval Drawer (5 cols) */}
            <div className="panel-glass rounded-xl p-5 xl:col-span-5 flex flex-col justify-between gap-4">
              <div className="space-y-3.5">
                <div className="flex items-center justify-between">
                  <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-100">
                    <ShieldCheck className="h-4 w-4 text-emerald-400" />
                    Human-in-the-Loop Approval Gate
                  </h3>
                  <ApprovalStatusBadge status={currentRun.approval_status} />
                </div>

                <div className="grid gap-2.5 sm:grid-cols-2">
                  <div>
                    <label
                      htmlFor="hitl-actor"
                      className="block text-[10px] font-semibold uppercase tracking-wider text-slate-400 mb-1"
                    >
                      Approver Identity
                    </label>
                    <input
                      id="hitl-actor"
                      type="text"
                      value={actorName}
                      onChange={(e) => setActorName(e.target.value)}
                      className="w-full rounded-lg border border-[#1E293B] bg-[#070B14] px-2.5 py-1.5 font-mono text-xs text-slate-200 focus:border-sky-500/60 focus:outline-none"
                    />
                  </div>
                  <div>
                    <label
                      htmlFor="hitl-comment"
                      className="block text-[10px] font-semibold uppercase tracking-wider text-slate-400 mb-1"
                    >
                      Audit Note (Optional)
                    </label>
                    <input
                      id="hitl-comment"
                      type="text"
                      placeholder="Verified RPO & blast radius"
                      value={decisionComment}
                      onChange={(e) => setDecisionComment(e.target.value)}
                      className="w-full rounded-lg border border-[#1E293B] bg-[#070B14] px-2.5 py-1.5 text-xs text-slate-200 placeholder:text-slate-600 focus:border-sky-500/60 focus:outline-none"
                    />
                  </div>
                </div>

                {editingCommands && (
                  <div className="space-y-1.5">
                    <label
                      htmlFor="hitl-edit-cmds"
                      className="block text-[10px] font-semibold uppercase tracking-wider text-sky-400"
                    >
                      Edit Commands (one per line)
                    </label>
                    <textarea
                      id="hitl-edit-cmds"
                      rows={4}
                      value={editedCommandsText}
                      onChange={(e) => setEditedCommandsText(e.target.value)}
                      className="w-full rounded-lg border border-sky-500/40 bg-[#070B14] p-2.5 font-mono text-[11px] text-sky-100 focus:outline-none"
                    />
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        disabled={submittingDecision}
                        onClick={() => handleDecision("approve_modified")}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-sky-500/45 bg-sky-500/20 px-3 py-1.5 text-xs font-medium text-sky-200 hover:bg-sky-500/30 cursor-pointer"
                      >
                        <CheckCircle2 className="h-3.5 w-3.5" />
                        Confirm &amp; Execute Modified
                      </button>
                      <button
                        type="button"
                        onClick={() => setEditingCommands(false)}
                        className="rounded-lg border border-slate-700 px-2.5 py-1.5 text-xs text-slate-400 hover:text-slate-200 cursor-pointer"
                      >
                        Cancel
                      </button>
                    </div>
                  </div>
                )}

                {!editingCommands && (
                  <div className="flex flex-wrap gap-2">
                    <button
                      type="button"
                      disabled={!canActOnApproval || submittingDecision}
                      onClick={() => handleDecision("approve_execute")}
                      className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg border border-emerald-500/40 bg-emerald-500/15 px-3 py-2 text-xs font-medium text-emerald-300 transition-colors hover:bg-emerald-500/25 disabled:opacity-45 cursor-pointer disabled:cursor-not-allowed"
                    >
                      <CheckCircle2 className="h-3.5 w-3.5" />
                      Approve &amp; Execute
                    </button>
                    <button
                      type="button"
                      disabled={!canActOnApproval || submittingDecision}
                      onClick={startEditCommands}
                      className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-sky-500/35 bg-sky-500/12 px-3 py-2 text-xs font-medium text-sky-300 transition-colors hover:bg-sky-500/22 disabled:opacity-45 cursor-pointer disabled:cursor-not-allowed"
                    >
                      <Edit3 className="h-3.5 w-3.5" />
                      Edit &amp; Approve
                    </button>
                    <button
                      type="button"
                      disabled={!canActOnApproval || submittingDecision}
                      onClick={() => handleDecision("reject_escalate")}
                      className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-red-500/40 bg-red-500/12 px-3 py-2 text-xs font-medium text-red-300 transition-colors hover:bg-red-500/22 disabled:opacity-45 cursor-pointer disabled:cursor-not-allowed"
                    >
                      <XCircle className="h-3.5 w-3.5" />
                      Reject &amp; Escalate
                    </button>
                  </div>
                )}

                {/* Simulated Execution Terminal Output & Audit Receipt */}
                {latestDecision?.simulated_execution_output ? (
                  <div className="space-y-1.5">
                    <div className="flex items-center justify-between text-[10px] font-mono text-slate-400">
                      <span className="text-emerald-400">
                        AUDIT RECEIPT · {latestDecision.decision_id}
                      </span>
                      <span>by {latestDecision.actor}</span>
                    </div>
                    <pre className="max-h-44 overflow-auto rounded-lg border border-[#1E293B] bg-[#050911] p-3 font-mono text-[11px] leading-relaxed text-emerald-200 whitespace-pre-wrap">
                      {latestDecision.simulated_execution_output}
                    </pre>
                  </div>
                ) : (
                  <div className="rounded-lg border border-dashed border-[#1E293B] bg-[#070B14]/60 p-3.5 text-xs text-slate-400 flex items-start gap-2">
                    <AlertTriangle className="h-4 w-4 text-amber-400 shrink-0 mt-0.5" />
                    <span>
                      {report.should_escalate
                        ? "Execution is deterministically halted. Choose Approve, Edit & Approve, or Reject to record a signed HITL audit receipt and run sandboxed execution."
                        : "Safe non-destructive remediation is ready. Click Approve & Execute to run the verified commands and inspect terminal output."}
                    </span>
                  </div>
                )}
              </div>

              <div className="flex items-center justify-between border-t border-[#1E293B] pt-2.5 text-[11px] font-mono text-slate-500">
                <span>run: {currentRun.run_id}</span>
                <span>model: {currentRun.model_name}</span>
              </div>
            </div>
          </div>

          {/* Stage 5: Tabbed Incident Artifacts (Patch Diff | Slack Card | ReAct Trace) */}
          <div className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="inline-flex rounded-lg border border-[#1E293B] bg-[#0F172A] p-1">
                <button
                  type="button"
                  onClick={() => setArtifactTab("diff")}
                  className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium cursor-pointer ${
                    artifactTab === "diff"
                      ? "bg-[#131C31] text-sky-300 ring-1 ring-sky-500/30"
                      : "text-slate-400 hover:text-slate-200"
                  }`}
                >
                  <GitPullRequest className="h-3.5 w-3.5" />
                  Patch Diff Preview
                </button>
                <button
                  type="button"
                  onClick={() => setArtifactTab("slack")}
                  className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium cursor-pointer ${
                    artifactTab === "slack"
                      ? "bg-[#131C31] text-sky-300 ring-1 ring-sky-500/30"
                      : "text-slate-400 hover:text-slate-200"
                  }`}
                >
                  <MessageSquare className="h-3.5 w-3.5" />
                  Slack Incident Card
                </button>
                <button
                  type="button"
                  onClick={() => setArtifactTab("trace")}
                  className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium cursor-pointer ${
                    artifactTab === "trace"
                      ? "bg-[#131C31] text-sky-300 ring-1 ring-sky-500/30"
                      : "text-slate-400 hover:text-slate-200"
                  }`}
                >
                  <Clock className="h-3.5 w-3.5" />
                  ReAct Step Trace ({currentRun.trace.length})
                </button>
              </div>
            </div>

            {artifactTab === "diff" && currentRun.patch_diff && (
              <DiffViewer patch={currentRun.patch_diff} />
            )}

            {artifactTab === "slack" && currentRun.slack_card && (
              <SlackCard
                card={currentRun.slack_card}
                actionsDisabled={!canActOnApproval || submittingDecision}
                onApprove={() => handleDecision("approve_execute")}
                onReject={() => handleDecision("reject_escalate")}
                onOpenPostmortem={() => setPostmortemOpen(true)}
              />
            )}

            {artifactTab === "trace" && (
              <div className="panel-glass rounded-xl overflow-hidden">
                <div className="divide-y divide-[#1E293B]">
                  {currentRun.trace.map((step) => (
                    <div
                      key={step.step_num}
                      className="p-4 flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between"
                    >
                      <div className="space-y-1 min-w-0">
                        <div className="flex flex-wrap items-center gap-2">
                          <Badge variant="cyan" mono>
                            STEP {step.step_num}
                          </Badge>
                          <span className="font-mono text-xs font-semibold text-slate-200">
                            {step.tool_called}
                          </span>
                          <span className="font-mono text-[11px] text-slate-500 truncate max-w-md">
                            {JSON.stringify(step.args)}
                          </span>
                        </div>
                        <p className="text-xs text-slate-300">
                          {step.observation_summary}
                        </p>
                      </div>
                      <div className="flex items-center gap-2.5 shrink-0 font-mono text-[11px] text-slate-400">
                        <span>{Math.round(step.latency_ms)}ms</span>
                        <span>·</span>
                        <span>{step.tokens_used} tok</span>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        </section>
      )}

      <PostmortemModal
        open={postmortemOpen}
        postmortem={currentRun?.postmortem ?? null}
        onClose={() => setPostmortemOpen(false)}
      />
    </div>
  );
}
