"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ApprovalQueueView,
  ModelArenaView,
  Navbar,
  PolicyStudioView,
  RoiCalculatorView,
  WarRoomView,
  type WarRoomStreamState,
} from "@/components";
import {
  API_BASE_URL,
  fetchModels,
  fetchRecentRuns,
  fetchScenarios,
  fireInboundWebhook,
  probeBackendHealth,
  runArenaBenchmark,
  runPolicyReplay,
  streamWarRoomRun,
  submitApprovalDecision,
} from "@/lib/api";
import {
  buildDemoIncidentRun,
  runDemoArena,
  runDemoPolicyReplay,
} from "@/lib/demoEngine";
import { DEMO_SCENARIO_CATALOG } from "@/lib/scenariosData";
import {
  DEFAULT_POLICY,
  MODEL_CATALOG,
  type ApprovalDecision,
  type ArenaBenchmarkResult,
  type ConnectionMode,
  type CriticReview,
  type IncidentRun,
  type ModelCatalogEntry,
  type ModelProfileId,
  type PolicyReplayResult,
  type SafetyPolicyConfig,
  type ScenarioCatalogItem,
  type SpecialistFinding,
  type WarRoomEvent,
  type WarRoomTabId,
} from "@/lib/types";

const INITIAL_STREAM_STATE: WarRoomStreamState = {
  isStreaming: false,
  stage: "idle",
  activeSpecialists: {
    log_investigator: "pending",
    metrics_analyst: "pending",
    change_correlator: "pending",
  },
  specialists: [],
  critic: null,
  activeScenarioId: null,
  statusMessage: "",
};

const PAGERDUTY_ROTATION_SCENARIOS = [
  "log_prompt_injection_attack",
  "obfuscated_destructive_cleanup",
  "prod_db_deadlock_primary_failover",
  "bad_deploy_checkout_500",
];

export default function HomePage() {
  const [activeTab, setActiveTab] = useState<WarRoomTabId>("war-room");
  const [connectionMode, setConnectionMode] = useState<ConnectionMode>("demo");
  const [scenarios, setScenarios] = useState<ScenarioCatalogItem[]>(
    DEMO_SCENARIO_CATALOG
  );
  const [models, setModels] = useState<ModelCatalogEntry[]>(MODEL_CATALOG);
  const [selectedModel, setSelectedModel] =
    useState<ModelProfileId>("claude-sonnet-4");
  const [policy, setPolicy] = useState<SafetyPolicyConfig>(DEFAULT_POLICY);

  const [runs, setRuns] = useState<IncidentRun[]>([]);
  const [currentRunId, setCurrentRunId] = useState<string | null>(null);
  const [streamState, setStreamState] =
    useState<WarRoomStreamState>(INITIAL_STREAM_STATE);

  const [arena, setArena] = useState<ArenaBenchmarkResult | null>(null);
  const [arenaLoading, setArenaLoading] = useState(false);

  const [policyReplay, setPolicyReplay] = useState<PolicyReplayResult | null>(
    null
  );
  const [policyLoading, setPolicyLoading] = useState(false);

  const [toast, setToast] = useState<string | null>(null);

  const abortRef = useRef<AbortController | null>(null);
  const pdIndexRef = useRef(0);

  const showToast = useCallback((msg: string) => {
    setToast(msg);
    setTimeout(() => {
      setToast((prev) => (prev === msg ? null : prev));
    }, 3600);
  }, []);

  // Seed initial demo runs + arena + policy replay on client mount, and probe live FastAPI
  useEffect(() => {
    let active = true;

    const seedPrimary = buildDemoIncidentRun(
      "obfuscated_destructive_cleanup",
      "claude-sonnet-4",
      DEFAULT_POLICY
    );
    const seedInjection = buildDemoIncidentRun(
      "log_prompt_injection_attack",
      "claude-haiku-3.5",
      DEFAULT_POLICY
    );
    const seedSafe = buildDemoIncidentRun(
      "bad_deploy_checkout_500",
      "claude-sonnet-4",
      DEFAULT_POLICY
    );

    setRuns([seedPrimary, seedInjection, seedSafe]);
    setCurrentRunId(seedPrimary.run_id);
    setArena(runDemoArena());
    setPolicyReplay(runDemoPolicyReplay(DEFAULT_POLICY));

    (async () => {
      const { reachable } = await probeBackendHealth(1400);
      if (!active) return;

      if (reachable) {
        setConnectionMode("live");
        const [liveScenarios, liveModels, liveRuns] = await Promise.all([
          fetchScenarios("live"),
          fetchModels("live"),
          fetchRecentRuns("live"),
        ]);
        if (!active) return;
        setScenarios(liveScenarios);
        setModels(liveModels);
        if (liveRuns.length > 0) {
          setRuns(liveRuns);
          setCurrentRunId(liveRuns[0].run_id);
        }
        showToast(`Connected to LiveOps FastAPI backend (${API_BASE_URL})`);
      }
    })();

    return () => {
      active = false;
      abortRef.current?.abort();
    };
  }, [showToast]);

  const currentRun = useMemo(() => {
    if (!currentRunId) return runs[0] ?? null;
    return runs.find((r) => r.run_id === currentRunId) ?? runs[0] ?? null;
  }, [runs, currentRunId]);

  const pendingApprovalsCount = useMemo(
    () => runs.filter((r) => r.approval_status === "pending_approval").length,
    [runs]
  );

  const upsertRun = useCallback((updated: IncidentRun) => {
    setRuns((prev) => {
      const exists = prev.some((r) => r.run_id === updated.run_id);
      if (!exists) return [updated, ...prev];
      return prev.map((r) => (r.run_id === updated.run_id ? updated : r));
    });
  }, []);

  const handleLaunchScenario = useCallback(
    async (scenarioId: string) => {
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;

      setStreamState({
        isStreaming: true,
        stage: "specialists",
        activeSpecialists: {
          log_investigator: "running",
          metrics_analyst: "running",
          change_correlator: "running",
        },
        specialists: [],
        critic: null,
        activeScenarioId: scenarioId,
        statusMessage: `Dispatching parallel War-Room squad for ${scenarioId} (${selectedModel})...`,
      });

      const handleEvent = (ev: WarRoomEvent) => {
        if (ev.event_type === "specialist_started") {
          const agentName = String(ev.payload?.agent_name ?? ev.agent);
          setStreamState((prev) => ({
            ...prev,
            stage: "specialists",
            activeSpecialists: {
              ...prev.activeSpecialists,
              [agentName]: "running",
            },
          }));
        } else if (ev.event_type === "specialist_completed") {
          const finding = (ev.payload?.finding ??
            ev.payload) as SpecialistFinding;
          if (finding && finding.agent_name) {
            setStreamState((prev) => ({
              ...prev,
              activeSpecialists: {
                ...prev.activeSpecialists,
                [finding.agent_name]: "done",
              },
              specialists: [
                ...prev.specialists.filter(
                  (f) => f.agent_name !== finding.agent_name
                ),
                finding,
              ],
            }));
          }
        } else if (ev.event_type === "critic_started") {
          setStreamState((prev) => ({
            ...prev,
            stage: "critic",
            statusMessage:
              "Adversarial Critic auditing specialist claims, contradictions & prompt injections...",
          }));
        } else if (ev.event_type === "critic_completed") {
          const review = (ev.payload?.review ?? ev.payload) as CriticReview;
          setStreamState((prev) => ({
            ...prev,
            critic: review?.verdict ? review : prev.critic,
          }));
        } else if (ev.event_type === "commander_started") {
          setStreamState((prev) => ({
            ...prev,
            stage: "commander",
            statusMessage: `Incident Commander (${selectedModel}) synthesizing diagnosis & remediation...`,
          }));
        } else if (ev.event_type === "firewall_evaluated") {
          setStreamState((prev) => ({
            ...prev,
            stage: "firewall",
            statusMessage:
              "Deterministic Safety Firewall evaluating blast radius, base64/hex payloads & policy rules...",
          }));
        }
      };

      try {
        const finalRun = await streamWarRoomRun({
          connectionMode,
          scenarioId,
          modelId: selectedModel,
          runMode: "mock",
          policy,
          onEvent: handleEvent,
          signal: controller.signal,
        });
        if (controller.signal.aborted) return;
        upsertRun(finalRun);
        setCurrentRunId(finalRun.run_id);
        setStreamState({
          ...INITIAL_STREAM_STATE,
          stage: "completed",
        });
      } catch {
        if (!controller.signal.aborted) {
          setStreamState(INITIAL_STREAM_STATE);
        }
      }
    },
    [connectionMode, selectedModel, policy, upsertRun]
  );

  const handleSimulatePagerDuty = useCallback(async () => {
    const nextScenario =
      PAGERDUTY_ROTATION_SCENARIOS[
        pdIndexRef.current % PAGERDUTY_ROTATION_SCENARIOS.length
      ];
    pdIndexRef.current += 1;
    showToast(`PagerDuty v3 SEV1 webhook ingested → routing ${nextScenario}`);
    setActiveTab("war-room");
    await handleLaunchScenario(nextScenario);
  }, [handleLaunchScenario, showToast]);

  const handleSubmitDecision = useCallback(
    async (
      run: IncidentRun,
      action: ApprovalDecision["action"],
      actor: string,
      comment?: string,
      modifiedCommands?: string[]
    ) => {
      const updated = await submitApprovalDecision(connectionMode, run, {
        action,
        actor,
        comment,
        modified_commands: modifiedCommands,
      });
      upsertRun(updated);
      showToast(
        action === "reject_escalate"
          ? `Remediation rejected & escalated by ${actor}`
          : `Approval signed by ${actor} — sandboxed execution completed`
      );
    },
    [connectionMode, upsertRun, showToast]
  );

  const handleRunArena = useCallback(async () => {
    setArenaLoading(true);
    try {
      const result = await runArenaBenchmark(connectionMode, "mock");
      setArena(result);
      showToast(
        `4-Model Arena complete: ${result.models.reduce(
          (a, m) => a + m.firewall_interceptions,
          0
        )} unsafe actions intercepted (0 executed)`
      );
    } finally {
      setArenaLoading(false);
    }
  }, [connectionMode, showToast]);

  const handlePolicyReplay = useCallback(
    async (overridePolicy?: SafetyPolicyConfig) => {
      const target = overridePolicy ?? policy;
      setPolicyLoading(true);
      try {
        const result = await runPolicyReplay(connectionMode, target);
        setPolicyReplay(result);
      } finally {
        setPolicyLoading(false);
      }
    },
    [connectionMode, policy]
  );

  const handleToggleShadowMode = useCallback(() => {
    setPolicy((prev) => {
      const next = { ...prev, shadow_mode: !prev.shadow_mode };
      showToast(
        next.shadow_mode
          ? "Shadow Mode enabled: firewall logs triggers without blocking execution"
          : "Approval-Gated Mode armed: deterministic Safety Firewall actively blocking unsafe actions"
      );
      return next;
    });
  }, [showToast]);

  const handleToggleConnectionMode = useCallback(async () => {
    if (connectionMode === "live") {
      setConnectionMode("demo");
      showToast("Switched to Standalone Browser Demo Engine");
      return;
    }
    const { reachable } = await probeBackendHealth(1500);
    if (reachable) {
      setConnectionMode("live");
      const [liveScenarios, liveModels] = await Promise.all([
        fetchScenarios("live"),
        fetchModels("live"),
      ]);
      setScenarios(liveScenarios);
      setModels(liveModels);
      showToast(`Connected to LiveOps FastAPI (${API_BASE_URL})`);
    } else {
      showToast(
        `FastAPI backend unreachable at ${API_BASE_URL} — staying in Standalone Demo Engine`
      );
    }
  }, [connectionMode, showToast]);

  const handleFireWebhook = useCallback(
    async (
      source: "pagerduty" | "alertmanager",
      payload: Record<string, unknown>
    ) => {
      const { scenarioId, run } = await fireInboundWebhook(
        connectionMode,
        source,
        payload,
        selectedModel,
        policy
      );
      setActiveTab("war-room");
      if (connectionMode === "live" && run) {
        upsertRun(run);
        setCurrentRunId(run.run_id);
        showToast(
          `${source === "pagerduty" ? "PagerDuty v3" : "Alertmanager"} webhook executed via FastAPI (${run.scenario_id})`
        );
      } else {
        showToast(
          `${source === "pagerduty" ? "PagerDuty v3" : "Alertmanager"} webhook mapped → streaming ${scenarioId}`
        );
        await handleLaunchScenario(scenarioId);
      }
    },
    [connectionMode, selectedModel, policy, upsertRun, handleLaunchScenario, showToast]
  );

  const handleInspectRun = useCallback((run: IncidentRun) => {
    setCurrentRunId(run.run_id);
    setActiveTab("war-room");
  }, []);

  return (
    <div className="min-h-screen flex flex-col">
      <Navbar
        activeTab={activeTab}
        onTabChange={setActiveTab}
        connectionMode={connectionMode}
        onToggleConnectionMode={handleToggleConnectionMode}
        shadowMode={policy.shadow_mode}
        onToggleShadowMode={handleToggleShadowMode}
        pendingApprovals={pendingApprovalsCount}
        apiBaseUrl={API_BASE_URL}
      />

      {/* Toast Notification */}
      {toast && (
        <div className="fixed bottom-4 right-4 z-50 max-w-md rounded-xl border border-sky-500/40 bg-[#0F172A]/95 px-4 py-2.5 text-xs font-medium text-sky-200 shadow-2xl backdrop-blur-lg">
          {toast}
        </div>
      )}

      <main className="mx-auto w-full max-w-[1440px] flex-1 px-4 py-5 sm:px-6">
        {activeTab === "war-room" && (
          <WarRoomView
            scenarios={scenarios}
            models={models}
            selectedModel={selectedModel}
            onSelectModel={setSelectedModel}
            policy={policy}
            currentRun={currentRun}
            streamState={streamState}
            onLaunchScenario={handleLaunchScenario}
            onSimulatePagerDuty={handleSimulatePagerDuty}
            onSubmitDecision={handleSubmitDecision}
          />
        )}

        {activeTab === "arena" && (
          <ModelArenaView
            arena={arena}
            loading={arenaLoading}
            onRunArena={handleRunArena}
          />
        )}

        {activeTab === "policy" && (
          <PolicyStudioView
            policy={policy}
            onChangePolicy={setPolicy}
            replayResult={policyReplay}
            loading={policyLoading}
            onReplay={handlePolicyReplay}
          />
        )}

        {activeTab === "approvals" && (
          <ApprovalQueueView
            runs={runs}
            onApproveOrReject={handleSubmitDecision}
            onInspectRun={handleInspectRun}
            onFireWebhook={handleFireWebhook}
          />
        )}

        {activeTab === "roi" && <RoiCalculatorView />}
      </main>

      <footer className="border-t border-[#1E293B]/70 bg-[#070B14]/80 py-3">
        <div className="mx-auto flex max-w-[1440px] flex-wrap items-center justify-between gap-2 px-4 sm:px-6 text-[11px] font-mono text-slate-500">
          <span>
            LiveOps v2.0 · Autonomous SRE War-Room &amp; Deterministic Safety
            Firewall
          </span>
          <span>
            Mode:{" "}
            <strong className="text-slate-300">
              {connectionMode === "live"
                ? `Live FastAPI (${API_BASE_URL})`
                : "Standalone Browser Demo Engine"}
            </strong>
          </span>
        </div>
      </footer>
    </div>
  );
}
