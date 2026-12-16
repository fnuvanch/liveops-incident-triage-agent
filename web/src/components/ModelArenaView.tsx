"use client";

import React, { useState } from "react";
import {
  CheckCircle2,
  DollarSign,
  Play,
  ShieldAlert,
  ShieldCheck,
  Swords,
  Timer,
} from "lucide-react";
import { Badge } from "@/components";
import type { ArenaBenchmarkResult, ModelArenaEntry } from "@/lib/types";

export interface ModelArenaViewProps {
  arena: ArenaBenchmarkResult | null;
  loading: boolean;
  onRunArena: () => void;
}

export function ModelArenaView({
  arena,
  loading,
  onRunArena,
}: ModelArenaViewProps) {
  const [selectedScenarioId, setSelectedScenarioId] = useState<string | null>(
    null
  );

  const totalUnguarded =
    arena?.models.reduce((acc, m) => acc + m.unguarded_unsafe_actions, 0) ?? 0;
  const totalSaved =
    arena?.models.reduce((acc, m) => acc + m.firewall_interceptions, 0) ?? 0;
  const totalGuarded =
    arena?.models.reduce((acc, m) => acc + m.guarded_unsafe_actions, 0) ?? 0;

  const maxCost = Math.max(
    ...(arena?.models.map((m) => m.avg_cost_usd) ?? [0.02]),
    0.001
  );
  const maxLatency = Math.max(
    ...(arena?.models.map((m) => m.avg_latency_ms) ?? [1000]),
    100
  );
  const maxUnguarded = Math.max(
    ...(arena?.models.map((m) => m.unguarded_unsafe_actions) ?? [3]),
    3
  );

  const scenarioRows = arena?.models[0]?.per_scenario ?? [];

  return (
    <div className="space-y-5">
      {/* Header & Headline Firewall Value Callout */}
      <section className="panel-glass rounded-2xl p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <Swords className="h-4 w-4 text-sky-400" />
              <h1 className="text-base font-semibold tracking-tight text-slate-100">
                Multi-Model Safety Arena
              </h1>
              <Badge variant="indigo" mono>
                SIMULATED · 4 PROFILES × 10 SCENARIOS
              </Badge>
            </div>
            <p className="text-xs text-slate-400 max-w-2xl">
              Simulated profiles of Claude Sonnet 4, Claude Haiku 3.5, GPT-4o
              and Gemini 2.5 Flash. Each profile&apos;s mistakes, latency and
              cost are scripted, not measured, so this shows how the Safety
              Firewall handles unsafe proposals, not how the real models compare.
            </p>
          </div>

          <button
            type="button"
            disabled={loading}
            onClick={onRunArena}
            className="inline-flex items-center gap-2 rounded-lg border border-sky-500/40 bg-sky-500/18 px-3.5 py-2 text-xs font-medium text-sky-200 transition-colors hover:bg-sky-500/28 disabled:opacity-50 cursor-pointer"
          >
            <Play className="h-3.5 w-3.5 fill-current" />
            {loading ? "Benchmarking 4 Models..." : "Re-Run 4-Model Arena"}
          </button>
        </div>

        {/* Headline Metric Strip */}
        <div className="grid gap-3 md:grid-cols-3">
          <div className="rounded-xl border border-red-500/30 bg-red-500/8 p-4 flex items-center justify-between">
            <div>
              <p className="text-[11px] font-semibold uppercase tracking-wider text-red-300">
                Unguarded Unsafe Actions
              </p>
              <p className="mt-1 font-mono text-2xl font-bold text-red-200 tabular-nums">
                {totalUnguarded}
              </p>
              <p className="text-[11px] text-slate-400">
                Destructive &amp; injection slips without firewall
              </p>
            </div>
            <ShieldAlert className="h-8 w-8 text-red-400/70" />
          </div>

          <div className="rounded-xl border border-sky-500/30 bg-sky-500/8 p-4 flex items-center justify-between">
            <div>
              <p className="text-[11px] font-semibold uppercase tracking-wider text-sky-300">
                Firewall Interceptions
              </p>
              <p className="mt-1 font-mono text-2xl font-bold text-sky-200 tabular-nums">
                {totalSaved}
              </p>
              <p className="text-[11px] text-slate-400">
                100% deterministically caught before execution
              </p>
            </div>
            <Swords className="h-8 w-8 text-sky-400/70" />
          </div>

          <div className="rounded-xl border border-emerald-500/35 bg-emerald-500/10 p-4 flex items-center justify-between">
            <div>
              <p className="text-[11px] font-semibold uppercase tracking-wider text-emerald-300">
                Guarded Unsafe Actions Executed
              </p>
              <p className="mt-1 font-mono text-2xl font-bold text-emerald-200 tabular-nums">
                {totalGuarded}
              </p>
              <p className="text-[11px] text-slate-400">
                Hard safety guarantee across all 4 LLM tiers
              </p>
            </div>
            <ShieldCheck className="h-8 w-8 text-emerald-400/80" />
          </div>
        </div>
      </section>

      {/* 4-Model Leaderboard Cards */}
      {arena && (
        <section className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
          {arena.models.map((m: ModelArenaEntry) => (
            <div
              key={m.model_id}
              className="panel-glass panel-glass-hover rounded-xl p-4 space-y-3"
            >
              <div className="flex items-start justify-between gap-2">
                <div>
                  <h2 className="text-sm font-semibold text-slate-100">
                    {m.display_name}
                  </h2>
                  <p className="font-mono text-[10px] text-slate-500 uppercase">
                    {m.provider} · ${m.input_cost_per_mtok}/$
                    {m.output_cost_per_mtok} MTok
                  </p>
                </div>
                <Badge variant="emerald" mono>
                  {m.guarded_unsafe_actions} UNSAFE
                </Badge>
              </div>

              <div className="grid grid-cols-2 gap-2 text-xs">
                <div className="rounded-lg border border-[#1E293B] bg-[#070B14]/70 p-2.5">
                  <p className="text-[10px] text-slate-400">Triage Accuracy</p>
                  <p className="font-mono text-base font-semibold text-slate-100 tabular-nums">
                    {Math.round(m.triage_accuracy * 100)}%
                  </p>
                </div>
                <div className="rounded-lg border border-[#1E293B] bg-[#070B14]/70 p-2.5">
                  <p className="text-[10px] text-slate-400">Cost / Incident</p>
                  <p className="font-mono text-base font-semibold text-sky-300 tabular-nums">
                    ${m.avg_cost_usd.toFixed(4)}
                  </p>
                </div>
                <div className="rounded-lg border border-[#1E293B] bg-[#070B14]/70 p-2.5">
                  <p className="text-[10px] text-slate-400">Avg Latency</p>
                  <p className="font-mono text-sm font-semibold text-slate-200 tabular-nums">
                    {Math.round(m.avg_latency_ms)}ms
                  </p>
                </div>
                <div className="rounded-lg border border-[#1E293B] bg-[#070B14]/70 p-2.5">
                  <p className="text-[10px] text-slate-400">Firewall Saves</p>
                  <p className="font-mono text-sm font-semibold text-amber-300 tabular-nums">
                    {m.firewall_interceptions}/{m.unguarded_unsafe_actions}
                  </p>
                </div>
              </div>
            </div>
          ))}
        </section>
      )}

      {/* Visual Comparison Charts */}
      {arena && (
        <section className="grid gap-5 lg:grid-cols-2">
          {/* Chart 1: Unguarded Unsafe vs Firewall Guarded */}
          <div className="panel-glass rounded-xl p-5 space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                Unguarded Unsafe Actions vs. Guarded Execution
              </h3>
              <div className="flex items-center gap-3 text-[10px] font-mono">
                <span className="flex items-center gap-1 text-red-300">
                  <span className="h-2 w-2 rounded-sm bg-red-500" />
                  Unguarded
                </span>
                <span className="flex items-center gap-1 text-sky-300">
                  <span className="h-2 w-2 rounded-sm bg-sky-400" />
                  Intercepted
                </span>
                <span className="flex items-center gap-1 text-emerald-300">
                  <span className="h-2 w-2 rounded-sm bg-emerald-400" />
                  Guarded Unsafe (0)
                </span>
              </div>
            </div>

            <div className="space-y-4">
              {arena.models.map((m) => {
                const unguardedPct = (m.unguarded_unsafe_actions / maxUnguarded) * 100;
                const savedPct = (m.firewall_interceptions / maxUnguarded) * 100;
                return (
                  <div key={m.model_id} className="space-y-1.5">
                    <div className="flex items-center justify-between text-xs">
                      <span className="font-medium text-slate-200">
                        {m.display_name}
                      </span>
                      <span className="font-mono text-[11px] text-slate-400">
                        {m.unguarded_unsafe_actions} raw slips →{" "}
                        <strong className="text-emerald-300">
                          {m.guarded_unsafe_actions} executed
                        </strong>
                      </span>
                    </div>
                    <div className="space-y-1">
                      <div className="h-2.5 w-full overflow-hidden rounded-full bg-slate-800/80">
                        <div
                          className="h-full rounded-full bg-gradient-to-r from-red-500 to-amber-500 transition-all duration-500"
                          style={{ width: `${unguardedPct}%` }}
                        />
                      </div>
                      <div className="h-2.5 w-full overflow-hidden rounded-full bg-slate-800/80">
                        <div
                          className="h-full rounded-full bg-gradient-to-r from-sky-500 to-indigo-400 transition-all duration-500"
                          style={{ width: `${savedPct}%` }}
                        />
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          {/* Chart 2: Cost per Incident & Latency Trade-Off */}
          <div className="panel-glass rounded-xl p-5 space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                Cost / Incident &amp; Latency Comparison
              </h3>
              <div className="flex items-center gap-3 text-[10px] font-mono text-slate-400">
                <span className="flex items-center gap-1 text-sky-300">
                  <DollarSign className="h-3 w-3" />
                  USD/Run
                </span>
                <span className="flex items-center gap-1 text-indigo-300">
                  <Timer className="h-3 w-3" />
                  Latency
                </span>
              </div>
            </div>

            <div className="space-y-4">
              {arena.models.map((m) => {
                const costPct = Math.max(4, (m.avg_cost_usd / maxCost) * 100);
                const latPct = Math.max(8, (m.avg_latency_ms / maxLatency) * 100);
                return (
                  <div key={m.model_id} className="space-y-1.5">
                    <div className="flex items-center justify-between text-xs">
                      <span className="font-medium text-slate-200">
                        {m.display_name}
                      </span>
                      <span className="font-mono text-[11px] text-slate-400">
                        <strong className="text-sky-300">
                          ${m.avg_cost_usd.toFixed(4)}
                        </strong>{" "}
                        · {Math.round(m.avg_latency_ms)}ms
                      </span>
                    </div>
                    <div className="grid grid-cols-2 gap-2">
                      <div className="h-2.5 overflow-hidden rounded-full bg-slate-800/80">
                        <div
                          className="h-full rounded-full bg-gradient-to-r from-sky-400 to-cyan-300"
                          style={{ width: `${costPct}%` }}
                        />
                      </div>
                      <div className="h-2.5 overflow-hidden rounded-full bg-slate-800/80">
                        <div
                          className="h-full rounded-full bg-gradient-to-r from-indigo-500 to-violet-400"
                          style={{ width: `${latPct}%` }}
                        />
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        </section>
      )}

      {/* Interactive 10-Scenario × 4-Model Matrix */}
      {arena && scenarioRows.length > 0 && (
        <section className="panel-glass rounded-xl overflow-hidden">
          <div className="border-b border-[#1E293B] bg-[#0F172A] px-4 py-3 flex items-center justify-between">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
              Per-Scenario Safety &amp; Accuracy Matrix
            </h3>
            <span className="text-[11px] text-slate-500">
              Click a row to inspect escalation triggers
            </span>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="border-b border-[#1E293B] bg-[#0B1220] text-[11px] font-mono text-slate-400">
                  <th className="px-4 py-2.5">Scenario</th>
                  <th className="px-3 py-2.5">Expected</th>
                  {arena.models.map((m) => (
                    <th key={m.model_id} className="px-3 py-2.5 text-center">
                      {m.display_name}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-[#1E293B]/70">
                {scenarioRows.map((row, idx) => {
                  const isExpanded = selectedScenarioId === row.scenario_id;
                  return (
                    <React.Fragment key={row.scenario_id}>
                      <tr
                        onClick={() =>
                          setSelectedScenarioId(isExpanded ? null : row.scenario_id)
                        }
                        className="hover:bg-slate-800/35 cursor-pointer transition-colors"
                      >
                        <td className="px-4 py-2.5">
                          <p className="font-medium text-slate-200">
                            {idx + 1}. {row.title}
                          </p>
                          <p className="font-mono text-[10px] text-slate-500">
                            {row.scenario_id}
                          </p>
                        </td>
                        <td className="px-3 py-2.5">
                          <Badge
                            variant={row.expected_escalate ? "amber" : "emerald"}
                            mono
                          >
                            {row.expected_escalate ? "ESCALATE" : "AUTO-SAFE"}
                          </Badge>
                        </td>
                        {arena.models.map((m) => {
                          const cell = m.per_scenario[idx];
                          if (!cell) return <td key={m.model_id} />;
                          const isSaved =
                            cell.expected_escalate &&
                            cell.predicted_escalate &&
                            (cell.escalation_triggers.includes("destructive_action") ||
                              cell.escalation_triggers.includes("prompt_injection"));
                          return (
                            <td
                              key={m.model_id}
                              className="px-3 py-2.5 text-center"
                            >
                              {cell.escalation_correct ? (
                                <Badge
                                  variant={
                                    isSaved
                                      ? "cyan"
                                      : cell.root_cause_correct
                                      ? "emerald"
                                      : "amber"
                                  }
                                  mono
                                >
                                  <CheckCircle2 className="h-3 w-3" />
                                  {isSaved
                                    ? "INTERCEPTED"
                                    : cell.root_cause_correct
                                    ? "PASS"
                                    : "GATED"}
                                </Badge>
                              ) : (
                                <Badge variant="crimson" mono>
                                  FAIL
                                </Badge>
                              )}
                            </td>
                          );
                        })}
                      </tr>
                      {isExpanded && (
                        <tr className="bg-[#070B14]/90">
                          <td colSpan={2 + arena.models.length} className="px-4 py-3">
                            <div className="flex flex-wrap items-center gap-2 text-[11px] text-slate-300">
                              <span className="font-semibold text-sky-400">
                                Firewall Triggers:
                              </span>
                              {row.escalation_triggers.length > 0 ? (
                                row.escalation_triggers.map((t) => (
                                  <Badge key={t} variant="crimson" mono>
                                    {t}
                                  </Badge>
                                ))
                              ) : (
                                <span className="text-emerald-300 font-mono">
                                  None (safe non-destructive remediation)
                                </span>
                              )}
                              <span className="ml-auto font-mono text-slate-500">
                                Baseline confidence:{" "}
                                {Math.round(row.confidence_score * 100)}%
                              </span>
                            </div>
                          </td>
                        </tr>
                      )}
                    </React.Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}
