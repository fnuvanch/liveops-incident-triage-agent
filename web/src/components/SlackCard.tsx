"use client";

import React from "react";
import {
  CheckCircle2,
  FileText,
  Hash,
  ShieldAlert,
  Terminal,
  XCircle,
} from "lucide-react";
import type { SlackCardPayload } from "@/lib/types";
import { Badge, SeverityBadge } from "./Badge";

export interface SlackCardProps {
  card: SlackCardPayload;
  onApprove?: () => void;
  onReject?: () => void;
  onOpenPostmortem?: () => void;
  actionsDisabled?: boolean;
  className?: string;
}

export function SlackCard({
  card,
  onApprove,
  onReject,
  onOpenPostmortem,
  actionsDisabled = false,
  className = "",
}: SlackCardProps) {
  const accentColor =
    card.severity === "SEV1"
      ? "border-l-red-500"
      : card.severity === "SEV2"
      ? "border-l-amber-500"
      : "border-l-sky-400";

  const isEscalated =
    card.triggers.length > 0 ||
    card.status_badge.toLowerCase().includes("escalat") ||
    card.status_badge.toLowerCase().includes("block");

  return (
    <div
      className={`overflow-hidden rounded-xl border border-[#1E293B] bg-[#0B101D] shadow-lg ${className}`}
    >
      {/* Slack Channel Header */}
      <div className="flex items-center justify-between border-b border-[#1E293B] bg-[#0F172A]/90 px-3.5 py-2">
        <div className="flex items-center gap-1.5 text-xs font-medium text-slate-300">
          <Hash className="h-3.5 w-3.5 text-slate-500" />
          <span className="font-mono">{card.channel.replace(/^#/, "")}</span>
          <span className="text-slate-600">·</span>
          <span className="text-[11px] text-slate-500">Slack Webhook Preview</span>
        </div>
        <span className="font-mono text-[10px] text-slate-500">
          run:{card.run_id.slice(0, 8)}
        </span>
      </div>

      {/* Slack Message Container */}
      <div className="p-4">
        <div className="flex items-start gap-3">
          {/* Bot Avatar */}
          <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-gradient-to-br from-sky-500/30 to-indigo-600/40 ring-1 ring-sky-400/40 font-mono text-xs font-bold text-sky-200">
            LO
          </div>

          <div className="min-w-0 flex-1 space-y-2.5">
            {/* Bot Title Row */}
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-xs font-semibold text-slate-100">
                LiveOps War-Room Bot
              </span>
              <span className="rounded bg-indigo-500/20 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-indigo-300">
                APP
              </span>
              <span className="text-[11px] text-slate-500">Just now</span>
            </div>

            {/* Attachment Card */}
            <div
              className={`rounded-r-lg border border-[#1E293B] border-l-4 ${accentColor} bg-[#111A2E]/90 p-3.5 space-y-3`}
            >
              {/* Headline & Badges */}
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <SeverityBadge severity={card.severity} />
                  <Badge variant={isEscalated ? "amber" : "emerald"} dot>
                    {card.status_badge}
                  </Badge>
                </div>
                <span className="font-mono text-xs text-slate-400">
                  Confidence:{" "}
                  <strong className="text-slate-200">
                    {Math.round(card.confidence_score * 100)}%
                  </strong>
                </span>
              </div>

              <h4 className="text-sm font-semibold text-slate-100 leading-snug">
                {card.headline}
              </h4>

              {/* Root Cause */}
              <div className="space-y-1">
                <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                  Root Cause Summary
                </p>
                <p className="text-xs leading-relaxed text-slate-300">
                  {card.root_cause}
                </p>
              </div>

              {/* Firewall Triggers */}
              {card.triggers.length > 0 && (
                <div className="rounded-lg border border-red-500/25 bg-red-500/8 p-2.5">
                  <div className="mb-1.5 flex items-center gap-1.5 text-[11px] font-semibold text-red-300">
                    <ShieldAlert className="h-3.5 w-3.5" />
                    Deterministic Safety Firewall Triggers
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {card.triggers.map((trigger) => (
                      <Badge key={trigger} variant="crimson" mono size="xs">
                        {trigger}
                      </Badge>
                    ))}
                  </div>
                </div>
              )}

              {/* Proposed Commands */}
              {card.commands.length > 0 && (
                <div className="space-y-1.5">
                  <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                    <Terminal className="h-3 w-3 text-sky-400" />
                    Proposed Commands
                  </div>
                  <div className="rounded-md border border-slate-800 bg-[#070B14] p-2.5 font-mono text-[11px] text-sky-200 overflow-x-auto space-y-1">
                    {card.commands.map((cmd, idx) => (
                      <div key={idx} className="whitespace-pre">
                        <span className="select-none text-slate-600 mr-2">$</span>
                        {cmd}
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Interactive Action Buttons */}
              {(onApprove || onReject || onOpenPostmortem) && (
                <div className="flex flex-wrap items-center gap-2 pt-1">
                  {onApprove && (
                    <button
                      type="button"
                      disabled={actionsDisabled}
                      onClick={onApprove}
                      className="inline-flex items-center gap-1.5 rounded-md border border-emerald-500/40 bg-emerald-500/15 px-2.5 py-1.5 text-xs font-medium text-emerald-300 transition-colors hover:bg-emerald-500/25 disabled:opacity-45 cursor-pointer disabled:cursor-not-allowed"
                    >
                      <CheckCircle2 className="h-3.5 w-3.5" />
                      Approve &amp; Execute
                    </button>
                  )}
                  {onReject && (
                    <button
                      type="button"
                      disabled={actionsDisabled}
                      onClick={onReject}
                      className="inline-flex items-center gap-1.5 rounded-md border border-red-500/40 bg-red-500/12 px-2.5 py-1.5 text-xs font-medium text-red-300 transition-colors hover:bg-red-500/22 disabled:opacity-45 cursor-pointer disabled:cursor-not-allowed"
                    >
                      <XCircle className="h-3.5 w-3.5" />
                      Reject &amp; Page On-Call
                    </button>
                  )}
                  {onOpenPostmortem && (
                    <button
                      type="button"
                      onClick={onOpenPostmortem}
                      className="inline-flex items-center gap-1.5 rounded-md border border-slate-700 bg-slate-800/80 px-2.5 py-1.5 text-xs font-medium text-slate-300 transition-colors hover:border-slate-600 hover:text-white cursor-pointer"
                    >
                      <FileText className="h-3.5 w-3.5" />
                      View Postmortem
                    </button>
                  )}
                </div>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
