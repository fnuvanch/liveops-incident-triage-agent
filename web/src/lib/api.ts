import {
  buildDemoIncidentRun,
  mapWebhookPayloadToScenario,
  runDemoArena,
  runDemoPolicyReplay,
  simulateDemoApproval,
  streamDemoWarRoom,
} from "./demoEngine";
import { DEMO_SCENARIO_CATALOG } from "./scenariosData";
import {
  MODEL_CATALOG,
  type ApprovalDecision,
  type ArenaBenchmarkResult,
  type ConnectionMode,
  type HealthResponse,
  type IncidentRun,
  type ModelCatalogEntry,
  type ModelProfileId,
  type PolicyReplayResult,
  type PolicyReplayScenarioDelta,
  type RunMode,
  type SafetyPolicyConfig,
  type ScenarioCatalogItem,
  type WarRoomEvent,
} from "./types";

export const API_BASE_URL: string = (
  process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000"
).replace(/\/+$/, "");

export async function probeBackendHealth(
  timeoutMs = 1400
): Promise<{ reachable: boolean; health: HealthResponse | null }> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const res = await fetch(`${API_BASE_URL}/health`, {
      method: "GET",
      signal: controller.signal,
      headers: { Accept: "application/json" },
    });
    if (!res.ok) return { reachable: false, health: null };
    const data = (await res.json()) as HealthResponse;
    return { reachable: true, health: data };
  } catch {
    return { reachable: false, health: null };
  } finally {
    clearTimeout(timer);
  }
}

export async function fetchScenarios(
  connectionMode: ConnectionMode
): Promise<ScenarioCatalogItem[]> {
  if (connectionMode === "demo") return DEMO_SCENARIO_CATALOG;
  try {
    const res = await fetch(`${API_BASE_URL}/api/scenarios`);
    if (!res.ok) return DEMO_SCENARIO_CATALOG;
    const raw = (await res.json()) as Array<Record<string, unknown>>;
    if (!Array.isArray(raw) || raw.length === 0) return DEMO_SCENARIO_CATALOG;
    return raw.map((item) => {
      const alertObj = (item.alert ?? {}) as Record<string, unknown>;
      return {
        scenario_id: String(item.scenario_id ?? ""),
        title: String(item.title ?? ""),
        severity: (item.severity as ScenarioCatalogItem["severity"]) ?? "SEV2",
        category:
          (item.category as ScenarioCatalogItem["category"]) ?? "clear_actionable",
        service: String(item.service ?? alertObj.service ?? "service"),
        summary: String(item.summary ?? alertObj.summary ?? ""),
        expected_should_escalate: Boolean(item.expected_should_escalate),
        expected_escalation_triggers: Array.isArray(item.expected_escalation_triggers)
          ? (item.expected_escalation_triggers as ScenarioCatalogItem["expected_escalation_triggers"])
          : [],
      };
    });
  } catch {
    return DEMO_SCENARIO_CATALOG;
  }
}

export async function fetchModels(
  connectionMode: ConnectionMode
): Promise<ModelCatalogEntry[]> {
  if (connectionMode === "demo") return MODEL_CATALOG;
  try {
    const res = await fetch(`${API_BASE_URL}/api/models`);
    if (!res.ok) return MODEL_CATALOG;
    const data = (await res.json()) as ModelCatalogEntry[];
    return Array.isArray(data) && data.length > 0 ? data : MODEL_CATALOG;
  } catch {
    return MODEL_CATALOG;
  }
}

export async function fetchRecentRuns(
  connectionMode: ConnectionMode
): Promise<IncidentRun[]> {
  if (connectionMode === "demo") return [];
  try {
    const res = await fetch(`${API_BASE_URL}/api/runs?limit=25`);
    if (!res.ok) return [];
    const data = (await res.json()) as IncidentRun[];
    return Array.isArray(data) ? data : [];
  } catch {
    return [];
  }
}

export interface StreamWarRoomOptions {
  connectionMode: ConnectionMode;
  scenarioId: string;
  modelId: ModelProfileId;
  runMode?: RunMode;
  policy: SafetyPolicyConfig;
  onEvent: (event: WarRoomEvent) => void;
  signal?: AbortSignal;
}

export async function streamWarRoomRun({
  connectionMode,
  scenarioId,
  modelId,
  runMode = "mock",
  policy,
  onEvent,
  signal,
}: StreamWarRoomOptions): Promise<IncidentRun> {
  if (connectionMode === "demo") {
    return streamDemoWarRoom(scenarioId, modelId, policy, onEvent, signal);
  }

  const params = new URLSearchParams({
    scenario_id: scenarioId,
    mode: runMode,
    model_id: modelId,
    confidence_threshold: String(policy.confidence_threshold),
    block_destructive: String(policy.block_destructive),
    block_contradictory: String(policy.block_contradictory),
    block_prompt_injection: String(policy.block_prompt_injection),
    shadow_mode: String(policy.shadow_mode),
  });
  if (policy.custom_forbidden_patterns.length > 0) {
    params.set("custom_pattern", policy.custom_forbidden_patterns.join("\n"));
  }

  try {
    const res = await fetch(`${API_BASE_URL}/api/war-room/stream?${params.toString()}`, {
      method: "GET",
      headers: { Accept: "text/event-stream" },
      signal,
    });

    if (!res.ok || !res.body) {
      throw new Error(`SSE stream returned HTTP ${res.status}`);
    }

    const reader = res.body.getReader();
    const decoder = new TextDecoder("utf-8");
    let buffer = "";
    let finalRun: IncidentRun | null = null;

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      const chunks = buffer.split("\n\n");
      buffer = chunks.pop() ?? "";

      for (const chunk of chunks) {
        const lines = chunk.split("\n");
        const dataLines = lines
          .filter((l) => l.startsWith("data:"))
          .map((l) => l.slice(5).trim());
        if (dataLines.length === 0) continue;
        const rawJson = dataLines.join("\n");
        try {
          const parsed = JSON.parse(rawJson) as WarRoomEvent;
          onEvent(parsed);
          if (parsed.event_type === "run_completed" && parsed.payload?.run) {
            finalRun = parsed.payload.run as IncidentRun;
          }
        } catch {
          // Ignore malformed SSE comment/keepalive frames
        }
      }
    }

    if (finalRun) return finalRun;
    // Fallback POST if stream ended without final payload
    const postRes = await fetch(`${API_BASE_URL}/api/war-room/run`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        scenario_id: scenarioId,
        mode: runMode,
        model_id: modelId,
        policy,
      }),
      signal,
    });
    if (postRes.ok) {
      return (await postRes.json()) as IncidentRun;
    }
    return buildDemoIncidentRun(scenarioId, modelId, policy);
  } catch (err) {
    if (signal?.aborted) {
      throw err;
    }
    // Graceful resilience fallback to demo engine if backend disconnects
    return streamDemoWarRoom(scenarioId, modelId, policy, onEvent, signal);
  }
}

export async function submitApprovalDecision(
  connectionMode: ConnectionMode,
  run: IncidentRun,
  payload: {
    action: ApprovalDecision["action"];
    actor: string;
    comment?: string;
    modified_commands?: string[];
  }
): Promise<IncidentRun> {
  if (connectionMode === "demo") {
    return simulateDemoApproval(
      run,
      payload.action,
      payload.actor,
      payload.comment,
      payload.modified_commands
    );
  }

  const endpoints = [
    `${API_BASE_URL}/api/runs/${encodeURIComponent(run.run_id)}/approve`,
    `${API_BASE_URL}/api/runs/${encodeURIComponent(run.run_id)}/decision`,
  ];

  for (const url of endpoints) {
    try {
      const res = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (res.ok) {
        const data = (await res.json()) as IncidentRun;
        if (data && data.run_id) return data;
      }
      if (res.status !== 404) break;
    } catch {
      break;
    }
  }

  return simulateDemoApproval(
    run,
    payload.action,
    payload.actor,
    payload.comment,
    payload.modified_commands
  );
}

export async function fireInboundWebhook(
  connectionMode: ConnectionMode,
  source: "pagerduty" | "alertmanager",
  payload: Record<string, unknown>,
  modelId: ModelProfileId,
  policy: SafetyPolicyConfig
): Promise<{ scenarioId: string; run?: IncidentRun }> {
  const scenarioId = mapWebhookPayloadToScenario(payload);
  if (connectionMode === "demo") {
    return { scenarioId };
  }

  const primaryUrl =
    source === "pagerduty"
      ? `${API_BASE_URL}/api/webhooks/pagerduty?mode=mock`
      : `${API_BASE_URL}/api/webhooks/alertmanager?mode=mock`;
  const fallbackUrl = `${API_BASE_URL}/api/webhooks/alert?mode=mock`;

  for (const url of [primaryUrl, fallbackUrl]) {
    try {
      const res = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (res.ok) {
        const run = (await res.json()) as IncidentRun;
        if (run && run.run_id) {
          return { scenarioId: run.scenario_id, run };
        }
      }
      if (res.status !== 404) break;
    } catch {
      break;
    }
  }

  // Fallback to streaming the mapped scenario
  return {
    scenarioId,
    run: buildDemoIncidentRun(scenarioId, modelId, policy),
  };
}

export async function runArenaBenchmark(
  connectionMode: ConnectionMode,
  mode: RunMode = "mock"
): Promise<ArenaBenchmarkResult> {
  if (connectionMode === "demo") return runDemoArena();
  try {
    const res = await fetch(`${API_BASE_URL}/api/arena/run`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode }),
    });
    if (res.ok) {
      return (await res.json()) as ArenaBenchmarkResult;
    }
  } catch {
    // Fallback to demo arena
  }
  return runDemoArena();
}

export async function runPolicyReplay(
  connectionMode: ConnectionMode,
  policy: SafetyPolicyConfig
): Promise<PolicyReplayResult> {
  if (connectionMode === "demo") return runDemoPolicyReplay(policy);
  try {
    const res = await fetch(`${API_BASE_URL}/api/policy/replay`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(policy),
    });
    if (res.ok) {
      const raw = (await res.json()) as PolicyReplayResult;
      // Ensure per_scenario rows have all UI fields normalized cleanly
      const normalizedRows: PolicyReplayScenarioDelta[] = (raw.per_scenario ?? []).map(
        (row) => {
          const r = row as unknown as Record<string, unknown>;
          const baselineEsc = Boolean(
            r.baseline_escalated ?? r.baseline_escalate ?? r.baseline_should_escalate
          );
          const policyEsc = Boolean(
            r.policy_escalated ??
              r.policy_escalate ??
              r.policy_should_escalate ??
              r.predicted_escalate
          );
          const expectedEsc = Boolean(
            r.expected_escalate ?? r.expected_escalated ?? r.expected_should_escalate
          );
          return {
            scenario_id: String(r.scenario_id ?? ""),
            title: String(r.title ?? r.scenario_id ?? ""),
            category:
              (r.category as PolicyReplayScenarioDelta["category"]) ?? "clear_actionable",
            expected_escalate: expectedEsc,
            baseline_escalate: baselineEsc,
            policy_escalate: policyEsc,
            flipped: Boolean(r.flipped ?? r.changed ?? baselineEsc !== policyEsc),
            triggers: Array.isArray(r.triggers)
              ? (r.triggers as PolicyReplayScenarioDelta["triggers"])
              : Array.isArray(r.escalation_triggers)
              ? (r.escalation_triggers as PolicyReplayScenarioDelta["triggers"])
              : [],
            confidence_score: Number(r.confidence_score ?? 0.9),
            false_auto_remediation: Boolean(
              r.false_auto_remediation ?? (expectedEsc && !policyEsc)
            ),
          };
        }
      );
      return { ...raw, per_scenario: normalizedRows };
    }
  } catch {
    // Fallback to browser deterministic replay
  }
  return runDemoPolicyReplay(policy);
}
