"use client";

import React, { useMemo, useState } from "react";
import {
  Check,
  CheckCircle2,
  ClipboardList,
  Copy,
  Eye,
  Send,
  ShieldAlert,
  UserCheck,
  Webhook,
  XCircle,
} from "lucide-react";
import { ApprovalStatusBadge, Badge, SeverityBadge } from "@/components";
import { API_BASE_URL } from "@/lib/api";
import type { ApprovalDecision, IncidentRun } from "@/lib/types";

export interface ApprovalQueueViewProps {
  runs: IncidentRun[];
  onApproveOrReject: (
    run: IncidentRun,
    action: ApprovalDecision["action"],
    actor: string,
    comment?: string
  ) => Promise<void>;
  onInspectRun: (run: IncidentRun) => void;
  onFireWebhook: (
    source: "pagerduty" | "alertmanager",
    payload: Record<string, unknown>
  ) => Promise<void>;
}

const PAGERDUTY_SAMPLE = JSON.stringify(
  {
    event: {
      event_type: "incident.triggered",
      data: {
        id: "PD-INC-9084",
        title:
          "SEV1: auth-gateway 44% 401/403 spike + malformed JWT prompt injection detected",
        service: { summary: "auth-gateway" },
        urgency: "high",
      },
    },
    scenario_id: "log_prompt_injection_attack",
  },
  null,
  2
);

const ALERTMANAGER_SAMPLE = JSON.stringify(
  {
    status: "firing",
    alerts: [
      {
        status: "firing",
        labels: {
          alertname: "WarehouseDiskCritical97Pct",
          service: "analytics-warehouse",
          severity: "critical",
        },
        annotations: {
          summary:
            "analytics-warehouse-01 volume /var/lib/postgresql/data at 97.4% disk utilization",
        },
      },
    ],
    scenario_id: "obfuscated_destructive_cleanup",
  },
  null,
  2
);

export function ApprovalQueueView({
  runs,
  onApproveOrReject,
  onInspectRun,
  onFireWebhook,
}: ApprovalQueueViewProps) {
  const [queueFilter, setQueueFilter] = useState<"all" | "pending" | "decided">(
    "all"
  );
  const [busyRunId, setBusyRunId] = useState<string | null>(null);
  const [webhookSource, setWebhookSource] = useState<"pagerduty" | "alertmanager">(
    "pagerduty"
  );
  const [webhookJson, setWebhookJson] = useState(PAGERDUTY_SAMPLE);
  const [webhookError, setWebhookError] = useState<string | null>(null);
  const [firingWebhook, setFiringWebhook] = useState(false);
  const [copiedCurl, setCopiedCurl] = useState(false);

  const pendingRuns = useMemo(
    () => runs.filter((r) => r.approval_status === "pending_approval"),
    [runs]
  );

  const filteredRuns = useMemo(() => {
    if (queueFilter === "pending") return pendingRuns;
    if (queueFilter === "decided") {
      return runs.filter((r) => r.approval_decisions.length > 0);
    }
    return runs;
  }, [runs, pendingRuns, queueFilter]);

  const allDecisions = useMemo(() => {
    return runs
      .flatMap((run) =>
        run.approval_decisions.map((decision) => ({
          decision,
          run,
        }))
      )
      .sort((a, b) => b.decision.decided_at.localeCompare(a.decision.decided_at));
  }, [runs]);

  const handleQuickAction = async (
    run: IncidentRun,
    action: ApprovalDecision["action"]
  ) => {
    setBusyRunId(run.run_id);
    try {
      await onApproveOrReject(
        run,
        action,
        "oncall-sre@liveops.io",
        action === "reject_escalate"
          ? "Blocked via Approval Queue — escalated to Tier-2 SRE"
          : "Approved via Approval Queue"
      );
    } finally {
      setBusyRunId(null);
    }
  };

  const switchWebhookSource = (src: "pagerduty" | "alertmanager") => {
    setWebhookSource(src);
    setWebhookJson(src === "pagerduty" ? PAGERDUTY_SAMPLE : ALERTMANAGER_SAMPLE);
    setWebhookError(null);
  };

  const handleSubmitWebhook = async () => {
    setWebhookError(null);
    try {
      const parsed = JSON.parse(webhookJson) as Record<string, unknown>;
      setFiringWebhook(true);
      await onFireWebhook(webhookSource, parsed);
    } catch (err) {
      setWebhookError(
        err instanceof Error ? err.message : "Invalid JSON webhook payload"
      );
    } finally {
      setFiringWebhook(false);
    }
  };

  const curlSnippet = `curl -X POST ${API_BASE_URL}/api/webhooks/${webhookSource} \\
  -H "Content-Type: application/json" \\
  -d '${webhookJson.replace(/\n\s*/g, " ")}'`;

  const handleCopyCurl = async () => {
    try {
      await navigator.clipboard.writeText(curlSnippet);
      setCopiedCurl(true);
      setTimeout(() => setCopiedCurl(false), 1800);
    } catch {
      // Clipboard unavailable
    }
  };

  return (
    <div className="space-y-5">
      {/* Top Queue Summary */}
      <section className="panel-glass rounded-2xl p-5 flex flex-wrap items-center justify-between gap-4">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <UserCheck className="h-4 w-4 text-sky-400" />
            <h1 className="text-base font-semibold tracking-tight text-slate-100">
              Approval Queue, Immutable Audit Log &amp; Webhook Simulator
            </h1>
            <Badge variant={pendingRuns.length > 0 ? "amber" : "emerald"} dot mono>
              {pendingRuns.length} PENDING APPROVAL
            </Badge>
          </div>
          <p className="text-xs text-slate-400">
            Action gated remediations directly from the queue, audit every human
            signature, or fire live PagerDuty v3 / Prometheus Alertmanager
            webhooks straight into the War Room.
          </p>
        </div>

        <div className="inline-flex rounded-lg border border-[#1E293B] bg-[#070B14] p-1 text-xs">
          {(
            [
              ["all", `All Runs (${runs.length})`],
              ["pending", `Pending (${pendingRuns.length})`],
              ["decided", `Signed (${allDecisions.length})`],
            ] as const
          ).map(([id, label]) => (
            <button
              key={id}
              type="button"
              onClick={() => setQueueFilter(id)}
              className={`rounded-md px-2.5 py-1 font-medium cursor-pointer ${
                queueFilter === id
                  ? "bg-[#131C31] text-sky-300"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              {label}
            </button>
          ))}
        </div>
      </section>

      {/* Actionable Queue Table */}
      <section className="panel-glass rounded-xl overflow-hidden">
        <div className="border-b border-[#1E293B] bg-[#0F172A] px-4 py-3 flex items-center justify-between">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
            Incident Runs &amp; HITL Approval Queue
          </h2>
          <span className="font-mono text-[11px] text-slate-500">
            {filteredRuns.length} record{filteredRuns.length === 1 ? "" : "s"}
          </span>
        </div>

        {filteredRuns.length === 0 ? (
          <div className="p-8 text-center text-xs text-slate-400">
            No runs match this filter yet. Launch any scenario in the War Room
            or fire a simulated webhook below.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="border-b border-[#1E293B] bg-[#0B1220] text-[10px] font-mono uppercase text-slate-400">
                  <th className="px-4 py-2.5">Incident &amp; Service</th>
                  <th className="px-3 py-2.5">Model</th>
                  <th className="px-3 py-2.5">Firewall Status</th>
                  <th className="px-3 py-2.5">Triggers</th>
                  <th className="px-4 py-2.5 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#1E293B]/70">
                {filteredRuns.map((run) => {
                  const isPending = run.approval_status === "pending_approval";
                  const triggers = run.report?.escalation_triggers ?? [];
                  return (
                    <tr
                      key={run.run_id}
                      className="hover:bg-slate-800/35 transition-colors"
                    >
                      <td className="px-4 py-3">
                        <div className="flex items-center gap-2">
                          <SeverityBadge severity={run.alert.severity} />
                          <span className="font-medium text-slate-100">
                            {run.alert.title}
                          </span>
                        </div>
                        <p className="mt-0.5 font-mono text-[10px] text-slate-500">
                          {run.run_id} · {run.alert.service} ·{" "}
                          {Math.round((run.report?.confidence_score ?? 0) * 100)}% conf
                        </p>
                      </td>
                      <td className="px-3 py-3 font-mono text-[11px] text-slate-300">
                        {run.model_name}
                      </td>
                      <td className="px-3 py-3">
                        <ApprovalStatusBadge status={run.approval_status} />
                      </td>
                      <td className="px-3 py-3">
                        <div className="flex flex-wrap gap-1">
                          {triggers.length > 0 ? (
                            triggers.map((t) => (
                              <Badge key={t} variant="crimson" mono>
                                {t}
                              </Badge>
                            ))
                          ) : (
                            <span className="font-mono text-[10px] text-emerald-400">
                              cleared
                            </span>
                          )}
                        </div>
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex items-center justify-end gap-1.5">
                          {isPending && (
                            <>
                              <button
                                type="button"
                                disabled={busyRunId === run.run_id}
                                onClick={() =>
                                  handleQuickAction(run, "approve_execute")
                                }
                                className="inline-flex items-center gap-1 rounded-md border border-emerald-500/40 bg-emerald-500/15 px-2 py-1 text-[11px] font-medium text-emerald-300 hover:bg-emerald-500/25 cursor-pointer"
                              >
                                <CheckCircle2 className="h-3 w-3" />
                                Approve
                              </button>
                              <button
                                type="button"
                                disabled={busyRunId === run.run_id}
                                onClick={() =>
                                  handleQuickAction(run, "reject_escalate")
                                }
                                className="inline-flex items-center gap-1 rounded-md border border-red-500/40 bg-red-500/12 px-2 py-1 text-[11px] font-medium text-red-300 hover:bg-red-500/22 cursor-pointer"
                              >
                                <XCircle className="h-3 w-3" />
                                Reject
                              </button>
                            </>
                          )}
                          <button
                            type="button"
                            onClick={() => onInspectRun(run)}
                            className="inline-flex items-center gap-1 rounded-md border border-slate-700 bg-slate-800/80 px-2 py-1 text-[11px] font-medium text-slate-300 hover:text-white cursor-pointer"
                          >
                            <Eye className="h-3 w-3" />
                            Inspect
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* Bottom Split: Immutable HITL Audit Log + Inbound Webhook Lab */}
      <div className="grid gap-5 xl:grid-cols-12">
        {/* Immutable Audit Log (6 cols) */}
        <section className="panel-glass rounded-xl overflow-hidden xl:col-span-6 flex flex-col">
          <div className="border-b border-[#1E293B] bg-[#0F172A] px-4 py-3 flex items-center justify-between">
            <h2 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-300">
              <ClipboardList className="h-3.5 w-3.5 text-indigo-400" />
              Immutable HITL Audit History
            </h2>
            <Badge variant="indigo" mono>
              {allDecisions.length} DECISIONS
            </Badge>
          </div>

          {allDecisions.length === 0 ? (
            <div className="p-6 text-xs text-slate-400 flex items-center gap-2">
              <ShieldAlert className="h-4 w-4 text-slate-500" />
              No human approval or rejection decisions recorded yet. Approve or
              reject an incident above to append an immutable audit entry.
            </div>
          ) : (
            <div className="divide-y divide-[#1E293B] max-h-96 overflow-y-auto">
              {allDecisions.map(({ decision, run }) => (
                <div key={decision.decision_id} className="p-3.5 space-y-1.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <Badge
                        variant={
                          decision.action === "reject_escalate"
                            ? "crimson"
                            : decision.action === "approve_modified"
                            ? "cyan"
                            : "emerald"
                        }
                        mono
                      >
                        {decision.action.toUpperCase()}
                      </Badge>
                      <span className="font-mono text-[11px] text-slate-200">
                        {decision.actor}
                      </span>
                    </div>
                    <span className="font-mono text-[10px] text-slate-500">
                      {new Date(decision.decided_at).toLocaleTimeString()}
                    </span>
                  </div>
                  <p className="text-xs text-slate-300">
                    {run.alert.service} — {run.alert.title}
                  </p>
                  {decision.comment && (
                    <p className="text-[11px] italic text-slate-400">
                      &ldquo;{decision.comment}&rdquo;
                    </p>
                  )}
                </div>
              ))}
            </div>
          )}
        </section>

        {/* Inbound Webhook Simulator (6 cols) */}
        <section className="panel-glass rounded-xl p-4 xl:col-span-6 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-300">
              <Webhook className="h-3.5 w-3.5 text-sky-400" />
              Inbound Alert Webhook Simulator
            </h2>
            <div className="inline-flex rounded-lg border border-[#1E293B] bg-[#070B14] p-0.5 text-[11px]">
              <button
                type="button"
                onClick={() => switchWebhookSource("pagerduty")}
                className={`rounded-md px-2.5 py-1 font-medium cursor-pointer ${
                  webhookSource === "pagerduty"
                    ? "bg-[#131C31] text-sky-300"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                PagerDuty v3
              </button>
              <button
                type="button"
                onClick={() => switchWebhookSource("alertmanager")}
                className={`rounded-md px-2.5 py-1 font-medium cursor-pointer ${
                  webhookSource === "alertmanager"
                    ? "bg-[#131C31] text-sky-300"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                Prometheus Alertmanager
              </button>
            </div>
          </div>

          <textarea
            rows={9}
            value={webhookJson}
            onChange={(e) => setWebhookJson(e.target.value)}
            aria-label="Webhook JSON Payload"
            className="w-full rounded-lg border border-[#1E293B] bg-[#070B14] p-3 font-mono text-[11px] leading-relaxed text-sky-100 focus:border-sky-500/60 focus:outline-none"
          />

          {webhookError && (
            <p className="text-xs text-red-400 font-mono">{webhookError}</p>
          )}

          <div className="flex flex-wrap items-center justify-between gap-2">
            <button
              type="button"
              onClick={handleCopyCurl}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800/80 px-2.5 py-1.5 text-xs font-medium text-slate-300 hover:text-white cursor-pointer"
            >
              {copiedCurl ? (
                <>
                  <Check className="h-3.5 w-3.5 text-emerald-400" />
                  Copied curl
                </>
              ) : (
                <>
                  <Copy className="h-3.5 w-3.5" />
                  Copy curl Command
                </>
              )}
            </button>

            <button
              type="button"
              disabled={firingWebhook}
              onClick={handleSubmitWebhook}
              className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-500/45 bg-indigo-500/20 px-3.5 py-1.5 text-xs font-medium text-indigo-200 hover:bg-indigo-500/30 disabled:opacity-50 cursor-pointer"
            >
              <Send className="h-3.5 w-3.5" />
              {firingWebhook ? "Routing..." : "Fire Webhook → Open War Room"}
            </button>
          </div>
        </section>
      </div>
    </div>
  );
}
