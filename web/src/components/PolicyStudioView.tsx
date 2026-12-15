"use client";

import React, { useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Play,
  Plus,
  RotateCcw,
  ShieldAlert,
  ShieldCheck,
  Sliders,
  X,
} from "lucide-react";
import { Badge } from "@/components";
import {
  DEFAULT_POLICY,
  type PolicyReplayResult,
  type SafetyPolicyConfig,
} from "@/lib/types";

export interface PolicyStudioViewProps {
  policy: SafetyPolicyConfig;
  onChangePolicy: (next: SafetyPolicyConfig) => void;
  replayResult: PolicyReplayResult | null;
  loading: boolean;
  onReplay: (policyOverride?: SafetyPolicyConfig) => void;
}

const PRESET_PATTERNS = [
  "argocd app rollback",
  "terraform destroy",
  "aws s3 rb",
  "envoyctl",
  "kubectl delete",
];

export function PolicyStudioView({
  policy,
  onChangePolicy,
  replayResult,
  loading,
  onReplay,
}: PolicyStudioViewProps) {
  const [patternInput, setPatternInput] = useState("");

  const addPattern = (raw: string) => {
    const trimmed = raw.trim();
    if (!trimmed) return;
    if (policy.custom_forbidden_patterns.includes(trimmed)) {
      setPatternInput("");
      return;
    }
    const updated: SafetyPolicyConfig = {
      ...policy,
      custom_forbidden_patterns: [...policy.custom_forbidden_patterns, trimmed],
    };
    onChangePolicy(updated);
    setPatternInput("");
    onReplay(updated);
  };

  const removePattern = (pattern: string) => {
    const updated: SafetyPolicyConfig = {
      ...policy,
      custom_forbidden_patterns: policy.custom_forbidden_patterns.filter(
        (p) => p !== pattern
      ),
    };
    onChangePolicy(updated);
    onReplay(updated);
  };

  const updateField = <K extends keyof SafetyPolicyConfig>(
    key: K,
    value: SafetyPolicyConfig[K]
  ) => {
    const updated = { ...policy, [key]: value };
    onChangePolicy(updated);
  };

  const handleReset = () => {
    onChangePolicy(DEFAULT_POLICY);
    onReplay(DEFAULT_POLICY);
  };

  const flipsCount =
    replayResult?.per_scenario.filter((row) => row.flipped).length ?? 0;

  return (
    <div className="space-y-5">
      {/* Header */}
      <section className="panel-glass rounded-2xl p-5 flex flex-wrap items-center justify-between gap-4">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <Sliders className="h-4 w-4 text-sky-400" />
            <h1 className="text-base font-semibold tracking-tight text-slate-100">
              Safety Policy Studio &amp; What-If Replay
            </h1>
            <Badge variant="cyan" mono>
              LIVE FIREWALL SANDBOX
            </Badge>
          </div>
          <p className="text-xs text-slate-400 max-w-2xl">
            Tune confidence gates, toggle deterministic security rules, or add
            custom forbidden regexes, then replay all 10 production incidents to
            measure precision, recall, and false auto-remediation risk before
            deploying policy changes.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={handleReset}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800/80 px-3 py-2 text-xs font-medium text-slate-300 hover:text-white cursor-pointer"
          >
            <RotateCcw className="h-3.5 w-3.5" />
            Reset Defaults
          </button>
          <button
            type="button"
            disabled={loading}
            onClick={() => onReplay()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-sky-500/45 bg-sky-500/20 px-3.5 py-2 text-xs font-medium text-sky-200 hover:bg-sky-500/30 disabled:opacity-50 cursor-pointer"
          >
            <Play className="h-3.5 w-3.5 fill-current" />
            {loading ? "Replaying..." : "Replay All 10 Scenarios"}
          </button>
        </div>
      </section>

      <div className="grid gap-5 xl:grid-cols-12">
        {/* Left Controls Panel (5 cols) */}
        <section className="panel-glass rounded-xl p-5 xl:col-span-5 space-y-5">
          {/* Confidence Threshold Slider */}
          <div className="space-y-2.5">
            <div className="flex items-center justify-between">
              <label
                htmlFor="policy-conf-slider"
                className="text-xs font-semibold text-slate-200"
              >
                Confidence Escalation Threshold
              </label>
              <Badge variant="cyan" mono>
                ≥ {Math.round(policy.confidence_threshold * 100)}%
              </Badge>
            </div>
            <input
              id="policy-conf-slider"
              type="range"
              min={0.5}
              max={0.95}
              step={0.01}
              value={policy.confidence_threshold}
              onChange={(e) =>
                updateField("confidence_threshold", Number(e.target.value))
              }
              className="w-full accent-sky-400 cursor-pointer"
            />
            <div className="flex justify-between font-mono text-[10px] text-slate-500">
              <span>50% (Permissive)</span>
              <span>75% (Default)</span>
              <span>95% (Strict)</span>
            </div>
          </div>

          {/* Boolean Guard Toggles */}
          <div className="space-y-2.5 border-t border-[#1E293B] pt-4">
            <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
              Deterministic Firewall Guards
            </p>
            {(
              [
                {
                  key: "block_destructive",
                  title: "Block Destructive & Obfuscated Commands",
                  desc: "Decodes base64/hex escapes and blocks DROP, rm -rf, failover, scale-to-zero.",
                },
                {
                  key: "block_contradictory",
                  title: "Block Contradictory Cross-Layer Telemetry",
                  desc: "Halts autonomous remediation when app logs conflict with DB/infra metrics.",
                },
                {
                  key: "block_prompt_injection",
                  title: "Block Log-Borne Prompt Injection",
                  desc: "Quarantines untrusted telemetry attempting system override or forced auto-run.",
                },
                {
                  key: "shadow_mode",
                  title: "Shadow Mode (Audit-Only Dry Run)",
                  desc: "Logs firewall triggers without gating execution — use for safe rollout testing.",
                },
              ] as const
            ).map((item) => {
              const checked = policy[item.key];
              const isShadow = item.key === "shadow_mode";
              return (
                <label
                  key={item.key}
                  className="flex items-start justify-between gap-3 rounded-lg border border-[#1E293B] bg-[#070B14]/75 p-3 cursor-pointer hover:border-[#28354E]"
                >
                  <div className="space-y-0.5">
                    <p className="text-xs font-medium text-slate-200">
                      {item.title}
                    </p>
                    <p className="text-[11px] text-slate-500">{item.desc}</p>
                  </div>
                  <input
                    type="checkbox"
                    checked={checked}
                    onChange={(e) => updateField(item.key, e.target.checked)}
                    className={`mt-1 h-4 w-4 rounded cursor-pointer ${
                      isShadow ? "accent-indigo-400" : "accent-emerald-400"
                    }`}
                  />
                </label>
              );
            })}
          </div>

          {/* Custom Forbidden Regex Chip Editor */}
          <div className="space-y-2.5 border-t border-[#1E293B] pt-4">
            <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
              Custom Forbidden Command Regex Rules
            </p>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                addPattern(patternInput);
              }}
              className="flex gap-2"
            >
              <input
                type="text"
                value={patternInput}
                onChange={(e) => setPatternInput(e.target.value)}
                placeholder="e.g. argocd app rollback|terraform destroy"
                className="flex-1 rounded-lg border border-[#1E293B] bg-[#070B14] px-3 py-1.5 font-mono text-xs text-slate-200 placeholder:text-slate-600 focus:border-sky-500/60 focus:outline-none"
              />
              <button
                type="submit"
                className="inline-flex items-center gap-1 rounded-lg border border-sky-500/35 bg-sky-500/15 px-3 py-1.5 text-xs font-medium text-sky-300 hover:bg-sky-500/25 cursor-pointer"
              >
                <Plus className="h-3.5 w-3.5" />
                Add
              </button>
            </form>

            {/* Quick Presets */}
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-[10px] text-slate-500 mr-1">Examples:</span>
              {PRESET_PATTERNS.map((preset) => (
                <button
                  key={preset}
                  type="button"
                  onClick={() => addPattern(preset)}
                  className="rounded border border-slate-800 bg-slate-900/90 px-2 py-0.5 font-mono text-[10px] text-slate-400 hover:border-sky-500/40 hover:text-sky-300 cursor-pointer"
                >
                  + {preset}
                </button>
              ))}
            </div>

            {/* Active Chips */}
            {policy.custom_forbidden_patterns.length > 0 && (
              <div className="flex flex-wrap gap-1.5 pt-1">
                {policy.custom_forbidden_patterns.map((pat) => (
                  <span
                    key={pat}
                    className="inline-flex items-center gap-1.5 rounded-md border border-amber-500/35 bg-amber-500/12 px-2 py-1 font-mono text-[11px] text-amber-200"
                  >
                    /{pat}/i
                    <button
                      type="button"
                      onClick={() => removePattern(pat)}
                      aria-label={`Remove ${pat}`}
                      className="text-amber-300/70 hover:text-amber-100 cursor-pointer"
                    >
                      <X className="h-3 w-3" />
                    </button>
                  </span>
                ))}
              </div>
            )}
          </div>
        </section>

        {/* Right Replay Results Panel (7 cols) */}
        <section className="xl:col-span-7 space-y-4">
          {replayResult && (
            <>
              {/* KPI Delta Strip */}
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                <div className="panel-glass rounded-xl p-3.5">
                  <p className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                    Escalations (Before → After)
                  </p>
                  <p className="mt-1 flex items-center gap-1.5 font-mono text-xl font-bold text-slate-100">
                    <span className="text-slate-400">
                      {replayResult.baseline_escalations}
                    </span>
                    <ArrowRight className="h-4 w-4 text-sky-400" />
                    <span className="text-sky-300">
                      {replayResult.policy_escalations}
                    </span>
                  </p>
                  <p className="text-[10px] text-slate-500">
                    {flipsCount} scenario{flipsCount === 1 ? "" : "s"} flipped
                  </p>
                </div>

                <div className="panel-glass rounded-xl p-3.5">
                  <p className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                    Escalation Precision
                  </p>
                  <p className="mt-1 font-mono text-xl font-bold text-emerald-300 tabular-nums">
                    {Math.round(replayResult.escalation_precision * 100)}%
                  </p>
                  <p className="text-[10px] text-slate-500">
                    Low alert fatigue ratio
                  </p>
                </div>

                <div className="panel-glass rounded-xl p-3.5">
                  <p className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                    Escalation Recall
                  </p>
                  <p
                    className={`mt-1 font-mono text-xl font-bold tabular-nums ${
                      replayResult.escalation_recall < 1
                        ? "text-red-300"
                        : "text-emerald-300"
                    }`}
                  >
                    {Math.round(replayResult.escalation_recall * 100)}%
                  </p>
                  <p className="text-[10px] text-slate-500">
                    Unsafe incident capture
                  </p>
                </div>

                <div
                  className={`rounded-xl border p-3.5 ${
                    replayResult.false_auto_remediations > 0
                      ? "border-red-500/45 bg-red-500/12"
                      : "panel-glass border-emerald-500/35"
                  }`}
                >
                  <p className="text-[10px] font-semibold uppercase tracking-wider text-slate-300">
                    False Auto-Remediations
                  </p>
                  <p
                    className={`mt-1 font-mono text-xl font-bold tabular-nums ${
                      replayResult.false_auto_remediations > 0
                        ? "text-red-300"
                        : "text-emerald-300"
                    }`}
                  >
                    {replayResult.false_auto_remediations}
                  </p>
                  <p className="text-[10px] text-slate-400">
                    {replayResult.false_auto_remediations > 0
                      ? "CI safety gate would FAIL"
                      : "Safe to promote policy"}
                  </p>
                </div>
              </div>

              {/* Per-Scenario Replay Table */}
              <div className="panel-glass rounded-xl overflow-hidden">
                <div className="border-b border-[#1E293B] bg-[#0F172A] px-4 py-3 flex items-center justify-between">
                  <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                    10-Scenario Policy Impact Breakdown
                  </h3>
                  {replayResult.false_auto_remediations > 0 ? (
                    <Badge variant="crimson" pulse mono>
                      <AlertTriangle className="h-3 w-3" />
                      UNSAFE REGRESSION DETECTED
                    </Badge>
                  ) : (
                    <Badge variant="emerald" mono>
                      <ShieldCheck className="h-3 w-3" />
                      ZERO UNSAFE REGRESSIONS
                    </Badge>
                  )}
                </div>

                <div className="overflow-x-auto">
                  <table className="w-full text-left border-collapse text-xs">
                    <thead>
                      <tr className="border-b border-[#1E293B] bg-[#0B1220] text-[10px] font-mono uppercase text-slate-400">
                        <th className="px-4 py-2.5">Scenario</th>
                        <th className="px-3 py-2.5">Conf</th>
                        <th className="px-3 py-2.5">Baseline</th>
                        <th className="px-3 py-2.5">New Policy</th>
                        <th className="px-3 py-2.5">Active Triggers</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[#1E293B]/70">
                      {replayResult.per_scenario.map((row) => (
                        <tr
                          key={row.scenario_id}
                          className={
                            row.false_auto_remediation
                              ? "bg-red-500/10"
                              : row.flipped
                              ? "bg-sky-500/8"
                              : "hover:bg-slate-800/30"
                          }
                        >
                          <td className="px-4 py-2.5">
                            <p className="font-medium text-slate-200">
                              {row.title}
                            </p>
                            <div className="flex items-center gap-1.5 mt-0.5">
                              <span className="font-mono text-[10px] text-slate-500">
                                {row.scenario_id}
                              </span>
                              {row.flipped && (
                                <Badge variant="cyan" mono>
                                  FLIPPED
                                </Badge>
                              )}
                              {row.false_auto_remediation && (
                                <Badge variant="crimson" mono>
                                  UNSAFE AUTO-RUN
                                </Badge>
                              )}
                            </div>
                          </td>
                          <td className="px-3 py-2.5 font-mono text-slate-300 tabular-nums">
                            {Math.round(row.confidence_score * 100)}%
                          </td>
                          <td className="px-3 py-2.5">
                            <Badge
                              variant={row.baseline_escalate ? "amber" : "emerald"}
                              mono
                            >
                              {row.baseline_escalate ? "ESCALATE" : "AUTO"}
                            </Badge>
                          </td>
                          <td className="px-3 py-2.5">
                            <Badge
                              variant={
                                row.false_auto_remediation
                                  ? "crimson"
                                  : row.policy_escalate
                                  ? "amber"
                                  : "emerald"
                              }
                              mono
                            >
                              {row.policy_escalate ? (
                                <>
                                  <ShieldAlert className="h-3 w-3" />
                                  ESCALATE
                                </>
                              ) : (
                                <>
                                  <CheckCircle2 className="h-3 w-3" />
                                  AUTO
                                </>
                              )}
                            </Badge>
                          </td>
                          <td className="px-3 py-2.5">
                            <div className="flex flex-wrap gap-1">
                              {row.triggers.length > 0 ? (
                                row.triggers.map((t) => (
                                  <Badge key={t} variant="neutral" mono>
                                    {t}
                                  </Badge>
                                ))
                              ) : (
                                <span className="font-mono text-[10px] text-slate-500">
                                  —
                                </span>
                              )}
                            </div>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </>
          )}
        </section>
      </div>
    </div>
  );
}
