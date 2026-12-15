"use client";

import React, { useMemo, useState } from "react";
import {
  Calculator,
  Clock,
  DollarSign,
  ShieldCheck,
  TrendingUp,
} from "lucide-react";
import { Badge } from "@/components";
import { MODEL_CATALOG, type ModelProfileId } from "@/lib/types";

const AVG_COST_PER_INCIDENT_BY_MODEL: Record<ModelProfileId, number> = {
  "claude-sonnet-4": 0.0185,
  "claude-haiku-3.5": 0.0049,
  "gpt-4o": 0.0148,
  "gemini-2.5-flash": 0.0009,
};

export function RoiCalculatorView() {
  const [monthlyIncidents, setMonthlyIncidents] = useState(45);
  const [manualTriageMin, setManualTriageMin] = useState(52);
  const [sreHourlyRate, setSreHourlyRate] = useState(145);
  const [modelId, setModelId] = useState<ModelProfileId>("claude-sonnet-4");

  const metrics = useMemo(() => {
    const annualIncidents = monthlyIncidents * 12;
    // LiveOps parallel squad + critic + postmortem finishes triage in ~3.5m including human review
    const liveOpsAvgMin = Math.max(3.5, Math.min(8, manualTriageMin * 0.14));
    const minutesSavedPerIncident = Math.max(0, manualTriageMin - liveOpsAvgMin);
    const mttrReductionPct =
      manualTriageMin > 0
        ? Math.round((minutesSavedPerIncident / manualTriageMin) * 100)
        : 0;

    const annualHoursSaved = (annualIncidents * minutesSavedPerIncident) / 60;
    const annualGrossSavings = annualHoursSaved * sreHourlyRate;
    const costPerIncident = AVG_COST_PER_INCIDENT_BY_MODEL[modelId];
    const annualLlmSpend = annualIncidents * costPerIncident;
    // Platform infra overhead estimate ($150/mo) for realistic executive ROI
    const annualPlatformCost = annualLlmSpend + 1800;
    const netSavings = Math.max(0, annualGrossSavings - annualPlatformCost);
    const roiMultiple =
      annualPlatformCost > 0 ? annualGrossSavings / annualPlatformCost : 0;

    return {
      annualIncidents,
      liveOpsAvgMin: Number(liveOpsAvgMin.toFixed(1)),
      mttrReductionPct,
      annualHoursSaved: Math.round(annualHoursSaved),
      annualGrossSavings: Math.round(annualGrossSavings),
      annualLlmSpend: Number(annualLlmSpend.toFixed(2)),
      netSavings: Math.round(netSavings),
      roiMultiple: Number(roiMultiple.toFixed(1)),
      costPerIncident,
    };
  }, [monthlyIncidents, manualTriageMin, sreHourlyRate, modelId]);

  const stages = [
    {
      label: "Log & Stacktrace Triage",
      manual: Math.round(manualTriageMin * 0.34),
      liveops: 0.4,
    },
    {
      label: "Metrics & Deploy Correlation",
      manual: Math.round(manualTriageMin * 0.3),
      liveops: 0.4,
    },
    {
      label: "Runbook Verification & Safety Gate",
      manual: Math.round(manualTriageMin * 0.2),
      liveops: 1.5,
    },
    {
      label: "Slack Comms & Blameless Postmortem",
      manual: Math.round(manualTriageMin * 0.16),
      liveops: 1.2,
    },
  ];

  return (
    <div className="space-y-5">
      {/* Header */}
      <section className="panel-glass rounded-2xl p-5 flex flex-wrap items-center justify-between gap-4">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <Calculator className="h-4 w-4 text-sky-400" />
            <h1 className="text-base font-semibold tracking-tight text-slate-100">
              Executive MTTR &amp; ROI Calculator
            </h1>
            <Badge variant="emerald" mono>
              FINOPS &amp; SRE IMPACT MODEL
            </Badge>
          </div>
          <p className="text-xs text-slate-400 max-w-2xl">
            Model annual engineering hours recovered, MTTR compression, and net
            ROI when deploying LiveOps v2.0&apos;s parallel War-Room squad +
            Deterministic Safety Firewall across your on-call rotation.
          </p>
        </div>

        <Badge variant="cyan" size="sm" mono>
          {metrics.annualIncidents.toLocaleString()} INCIDENTS / YEAR
        </Badge>
      </section>

      <div className="grid gap-5 xl:grid-cols-12">
        {/* Sliders Panel (5 cols) */}
        <section className="panel-glass rounded-xl p-5 xl:col-span-5 space-y-5">
          {/* Slider 1 */}
          <div className="space-y-2">
            <div className="flex items-center justify-between text-xs">
              <label htmlFor="roi-incidents" className="font-medium text-slate-200">
                Monthly SEV1 / SEV2 Incidents
              </label>
              <Badge variant="cyan" mono>
                {monthlyIncidents} / mo
              </Badge>
            </div>
            <input
              id="roi-incidents"
              type="range"
              min={5}
              max={250}
              step={5}
              value={monthlyIncidents}
              onChange={(e) => setMonthlyIncidents(Number(e.target.value))}
              className="w-full accent-sky-400 cursor-pointer"
            />
            <div className="flex justify-between font-mono text-[10px] text-slate-500">
              <span>5 (Seed)</span>
              <span>50 (Growth)</span>
              <span>250 (Enterprise)</span>
            </div>
          </div>

          {/* Slider 2 */}
          <div className="space-y-2">
            <div className="flex items-center justify-between text-xs">
              <label htmlFor="roi-mttr" className="font-medium text-slate-200">
                Current Manual Triage &amp; Postmortem Time
              </label>
              <Badge variant="amber" mono>
                {manualTriageMin} min
              </Badge>
            </div>
            <input
              id="roi-mttr"
              type="range"
              min={15}
              max={120}
              step={1}
              value={manualTriageMin}
              onChange={(e) => setManualTriageMin(Number(e.target.value))}
              className="w-full accent-amber-400 cursor-pointer"
            />
            <div className="flex justify-between font-mono text-[10px] text-slate-500">
              <span>15 min</span>
              <span>60 min</span>
              <span>120 min</span>
            </div>
          </div>

          {/* Slider 3 */}
          <div className="space-y-2">
            <div className="flex items-center justify-between text-xs">
              <label htmlFor="roi-rate" className="font-medium text-slate-200">
                Fully-Loaded SRE Hourly Rate
              </label>
              <Badge variant="emerald" mono>
                ${sreHourlyRate} / hr
              </Badge>
            </div>
            <input
              id="roi-rate"
              type="range"
              min={80}
              max={250}
              step={5}
              value={sreHourlyRate}
              onChange={(e) => setSreHourlyRate(Number(e.target.value))}
              className="w-full accent-emerald-400 cursor-pointer"
            />
            <div className="flex justify-between font-mono text-[10px] text-slate-500">
              <span>$80/hr</span>
              <span>$150/hr</span>
              <span>$250/hr</span>
            </div>
          </div>

          {/* Model Tier Selector */}
          <div className="space-y-2 border-t border-[#1E293B] pt-4">
            <p className="text-xs font-medium text-slate-200">
              LLM Inference Tier (All Protected by Deterministic Firewall)
            </p>
            <div className="grid grid-cols-2 gap-2">
              {MODEL_CATALOG.map((m) => {
                const active = modelId === m.model_id;
                return (
                  <button
                    key={m.model_id}
                    type="button"
                    onClick={() => setModelId(m.model_id)}
                    className={`rounded-lg border p-2.5 text-left transition-all cursor-pointer ${
                      active
                        ? "border-sky-500/50 bg-sky-500/15 text-sky-200"
                        : "border-[#1E293B] bg-[#070B14]/75 text-slate-400 hover:border-[#28354E] hover:text-slate-200"
                    }`}
                  >
                    <p className="text-xs font-semibold">{m.display_name}</p>
                    <p className="font-mono text-[10px] text-slate-400 mt-0.5">
                      ~${AVG_COST_PER_INCIDENT_BY_MODEL[m.model_id].toFixed(4)}
                      /incident
                    </p>
                  </button>
                );
              })}
            </div>
          </div>
        </section>

        {/* Live Executive KPIs & Breakdown (7 cols) */}
        <section className="xl:col-span-7 space-y-4">
          {/* Headline ROI Cards */}
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-xl border border-emerald-500/40 bg-gradient-to-br from-emerald-500/15 via-[#0F172A] to-[#0F172A] p-4">
              <p className="flex items-center gap-1 text-[10px] font-semibold uppercase tracking-wider text-emerald-300">
                <TrendingUp className="h-3.5 w-3.5" />
                Net ROI Multiple
              </p>
              <p className="mt-1.5 font-mono text-3xl font-bold text-emerald-200 tabular-nums">
                {metrics.roiMultiple}x
              </p>
              <p className="text-[10px] text-slate-400 mt-0.5">
                Includes LLM + $150/mo infra
              </p>
            </div>

            <div className="panel-glass rounded-xl p-4">
              <p className="flex items-center gap-1 text-[10px] font-semibold uppercase tracking-wider text-sky-300">
                <DollarSign className="h-3.5 w-3.5" />
                Annual Net Savings
              </p>
              <p className="mt-1.5 font-mono text-2xl font-bold text-slate-100 tabular-nums">
                ${metrics.netSavings.toLocaleString()}
              </p>
              <p className="text-[10px] text-slate-400 mt-0.5">
                Gross ${metrics.annualGrossSavings.toLocaleString()} saved
              </p>
            </div>

            <div className="panel-glass rounded-xl p-4">
              <p className="flex items-center gap-1 text-[10px] font-semibold uppercase tracking-wider text-indigo-300">
                <Clock className="h-3.5 w-3.5" />
                SRE Hours Saved / Yr
              </p>
              <p className="mt-1.5 font-mono text-2xl font-bold text-slate-100 tabular-nums">
                {metrics.annualHoursSaved.toLocaleString()}h
              </p>
              <p className="text-[10px] text-slate-400 mt-0.5">
                {metrics.mttrReductionPct}% faster triage MTTR
              </p>
            </div>

            <div className="panel-glass rounded-xl p-4">
              <p className="flex items-center gap-1 text-[10px] font-semibold uppercase tracking-wider text-amber-300">
                <ShieldCheck className="h-3.5 w-3.5" />
                Annual LLM Spend
              </p>
              <p className="mt-1.5 font-mono text-2xl font-bold text-amber-200 tabular-nums">
                ${metrics.annualLlmSpend.toFixed(2)}
              </p>
              <p className="text-[10px] text-slate-400 mt-0.5">
                ${metrics.costPerIncident.toFixed(4)} / incident
              </p>
            </div>
          </div>

          {/* Visual Before/After MTTR Breakdown */}
          <div className="panel-glass rounded-xl p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                Mean Time to Triage Breakdown (Manual vs. LiveOps v2.0)
              </h2>
              <span className="font-mono text-xs text-emerald-300">
                {manualTriageMin}m → {metrics.liveOpsAvgMin}m (
                -{metrics.mttrReductionPct}%)
              </span>
            </div>

            <div className="space-y-3.5">
              {stages.map((st) => {
                const maxVal = Math.max(manualTriageMin * 0.4, 15);
                const manualPct = Math.min(100, (st.manual / maxVal) * 100);
                const livePct = Math.max(4, (st.liveops / maxVal) * 100);
                return (
                  <div key={st.label} className="space-y-1.5">
                    <div className="flex items-center justify-between text-xs">
                      <span className="text-slate-300">{st.label}</span>
                      <span className="font-mono text-[11px] text-slate-400">
                        Manual {st.manual}m →{" "}
                        <strong className="text-sky-300">{st.liveops}m</strong>
                      </span>
                    </div>
                    <div className="space-y-1">
                      <div className="h-2 w-full rounded-full bg-slate-800/80 overflow-hidden">
                        <div
                          className="h-full rounded-full bg-slate-500/75 transition-all duration-300"
                          style={{ width: `${manualPct}%` }}
                        />
                      </div>
                      <div className="h-2 w-full rounded-full bg-slate-800/80 overflow-hidden">
                        <div
                          className="h-full rounded-full bg-gradient-to-r from-sky-400 to-emerald-400 transition-all duration-300"
                          style={{ width: `${livePct}%` }}
                        />
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        </section>
      </div>
    </div>
  );
}
