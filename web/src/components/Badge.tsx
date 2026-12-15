"use client";

import React from "react";
import type { ApprovalStatus, Severity } from "@/lib/types";

export type BadgeVariant =
  | "neutral"
  | "cyan"
  | "indigo"
  | "emerald"
  | "amber"
  | "crimson";

export interface BadgeProps {
  children: React.ReactNode;
  variant?: BadgeVariant;
  pulse?: boolean;
  dot?: boolean;
  mono?: boolean;
  size?: "xs" | "sm";
  className?: string;
}

const VARIANT_CLASSES: Record<BadgeVariant, string> = {
  neutral:
    "bg-slate-800/80 text-slate-300 border-slate-700/80",
  cyan:
    "bg-sky-500/12 text-sky-300 border-sky-500/30",
  indigo:
    "bg-indigo-500/15 text-indigo-300 border-indigo-500/35",
  emerald:
    "bg-emerald-500/12 text-emerald-300 border-emerald-500/30",
  amber:
    "bg-amber-500/12 text-amber-300 border-amber-500/35",
  crimson:
    "bg-red-500/12 text-red-300 border-red-500/35",
};

const DOT_CLASSES: Record<BadgeVariant, string> = {
  neutral: "bg-slate-400",
  cyan: "bg-sky-400",
  indigo: "bg-indigo-400",
  emerald: "bg-emerald-400",
  amber: "bg-amber-400",
  crimson: "bg-red-400",
};

export function Badge({
  children,
  variant = "neutral",
  pulse = false,
  dot = false,
  mono = false,
  size = "xs",
  className = "",
}: BadgeProps) {
  const sizeClass =
    size === "sm"
      ? "px-2.5 py-1 text-xs gap-1.5"
      : "px-2 py-0.5 text-[11px] gap-1.5";

  return (
    <span
      className={`inline-flex items-center rounded-md border font-medium leading-none tracking-tight whitespace-nowrap ${
        VARIANT_CLASSES[variant]
      } ${sizeClass} ${mono ? "font-mono" : ""} ${className}`}
    >
      {(dot || pulse) && (
        <span className="relative flex h-1.5 w-1.5 shrink-0">
          {pulse && (
            <span
              className={`absolute inline-flex h-full w-full animate-ping rounded-full opacity-75 ${DOT_CLASSES[variant]}`}
            />
          )}
          <span
            className={`relative inline-flex h-1.5 w-1.5 rounded-full ${DOT_CLASSES[variant]}`}
          />
        </span>
      )}
      {children}
    </span>
  );
}

export function SeverityBadge({ severity }: { severity: Severity }) {
  const map: Record<Severity, { variant: BadgeVariant; pulse: boolean }> = {
    SEV1: { variant: "crimson", pulse: true },
    SEV2: { variant: "amber", pulse: false },
    SEV3: { variant: "cyan", pulse: false },
  };
  const cfg = map[severity];
  return (
    <Badge variant={cfg.variant} pulse={cfg.pulse} dot mono>
      {severity}
    </Badge>
  );
}

export function ApprovalStatusBadge({ status }: { status: ApprovalStatus }) {
  const map: Record<
    ApprovalStatus,
    { label: string; variant: BadgeVariant; pulse?: boolean }
  > = {
    auto_approved: { label: "Auto-Approved", variant: "emerald" },
    pending_approval: {
      label: "Awaiting Approval",
      variant: "amber",
      pulse: true,
    },
    approved_executed: { label: "Approved & Executed", variant: "emerald" },
    approved_modified: { label: "Approved (Modified)", variant: "cyan" },
    rejected_escalated: { label: "Rejected & Escalated", variant: "crimson" },
    shadow_logged: { label: "Shadow Logged", variant: "indigo" },
  };
  const cfg = map[status];
  return (
    <Badge variant={cfg.variant} dot pulse={cfg.pulse}>
      {cfg.label}
    </Badge>
  );
}
