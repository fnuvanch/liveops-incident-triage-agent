"use client";

import React from "react";
import {
  Activity,
  Calculator,
  Radio,
  ShieldAlert,
  ShieldCheck,
  Sliders,
  Swords,
  UserCheck,
} from "lucide-react";
import type { ConnectionMode, WarRoomTabId } from "@/lib/types";
import { Badge } from "./Badge";

export interface NavTabItem {
  id: WarRoomTabId;
  label: string;
  shortLabel?: string;
  badgeCount?: number;
}

export interface NavbarProps {
  activeTab: WarRoomTabId;
  onTabChange: (tab: WarRoomTabId) => void;
  connectionMode: ConnectionMode;
  onToggleConnectionMode?: () => void;
  shadowMode?: boolean;
  onToggleShadowMode?: () => void;
  pendingApprovals?: number;
  tabs?: NavTabItem[];
  apiBaseUrl?: string;
  rightSlot?: React.ReactNode;
}

const DEFAULT_TABS: NavTabItem[] = [
  { id: "war-room", label: "War Room", shortLabel: "War Room" },
  { id: "arena", label: "Model Arena", shortLabel: "Arena" },
  { id: "policy", label: "Policy Studio", shortLabel: "Policy" },
  { id: "approvals", label: "Approvals & Audit", shortLabel: "Approvals" },
  { id: "roi", label: "MTTR & ROI", shortLabel: "ROI" },
];

const TAB_ICONS: Record<WarRoomTabId, React.ComponentType<{ className?: string }>> = {
  "war-room": Radio,
  arena: Swords,
  policy: Sliders,
  approvals: UserCheck,
  roi: Calculator,
};

export function Navbar({
  activeTab,
  onTabChange,
  connectionMode,
  onToggleConnectionMode,
  shadowMode = false,
  onToggleShadowMode,
  pendingApprovals = 0,
  tabs = DEFAULT_TABS,
  apiBaseUrl,
  rightSlot,
}: NavbarProps) {
  return (
    <header className="sticky top-0 z-40 border-b border-[#1E293B] bg-[#070B14]/88 backdrop-blur-xl">
      <div className="mx-auto flex h-14 max-w-[1440px] items-center justify-between gap-3 px-4 sm:px-6">
        {/* Brand */}
        <div className="flex items-center gap-2.5 shrink-0">
          <div className="relative flex h-8 w-8 items-center justify-center rounded-lg border border-sky-500/35 bg-gradient-to-br from-sky-500/20 via-indigo-500/15 to-slate-900 shadow-inner">
            <Activity className="h-4 w-4 text-sky-400" />
            <span className="absolute -right-0.5 -top-0.5 h-2 w-2 rounded-full bg-emerald-400 ring-2 ring-[#070B14]" />
          </div>
          <div className="flex items-center gap-2">
            <span className="text-sm font-semibold tracking-tight text-slate-100">
              LiveOps
            </span>
            <Badge variant="cyan" mono size="xs">
              v2.0
            </Badge>
            <span className="hidden 2xl:inline-block text-xs text-slate-500 border-l border-slate-800 pl-2">
              Autonomous SRE War-Room
            </span>
          </div>
        </div>

        {/* Center 5-Tab Executive Navigation */}
        <nav
          aria-label="War-Room Sections"
          className="flex items-center gap-1 overflow-x-auto rounded-lg border border-[#1E293B] bg-[#0F172A]/85 p-1"
        >
          {tabs.map((tab) => {
            const Icon = TAB_ICONS[tab.id];
            const isActive = activeTab === tab.id;
            const count =
              tab.id === "approvals"
                ? tab.badgeCount ?? pendingApprovals
                : tab.badgeCount;

            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => onTabChange(tab.id)}
                className={`group relative flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-xs font-medium transition-all cursor-pointer whitespace-nowrap ${
                  isActive
                    ? "bg-[#131C31] text-sky-300 shadow-sm ring-1 ring-sky-500/35"
                    : "text-slate-400 hover:bg-slate-800/60 hover:text-slate-200"
                }`}
              >
                <Icon
                  className={`h-3.5 w-3.5 ${
                    isActive
                      ? "text-sky-400"
                      : "text-slate-500 group-hover:text-slate-300"
                  }`}
                />
                <span className="hidden lg:inline">{tab.label}</span>
                <span className="lg:hidden">{tab.shortLabel ?? tab.label}</span>
                {typeof count === "number" && count > 0 && (
                  <span
                    className={`ml-0.5 inline-flex h-4 min-w-4 items-center justify-center rounded-full px-1 font-mono text-[10px] font-semibold ${
                      tab.id === "approvals"
                        ? "bg-amber-500/20 text-amber-300 ring-1 ring-amber-500/40"
                        : "bg-slate-700/80 text-slate-300"
                    }`}
                  >
                    {count}
                  </span>
                )}
              </button>
            );
          })}
        </nav>

        {/* Right Controls: Shadow Mode Toggle + Connection Mode */}
        <div className="flex items-center gap-2 shrink-0">
          <button
            type="button"
            onClick={onToggleShadowMode}
            disabled={!onToggleShadowMode}
            title={
              shadowMode
                ? "Shadow Mode active: firewall logs interceptions without gating execution. Click to arm Approval-Gated enforcement."
                : "Approval-Gated Mode active: deterministic firewall blocks unsafe/ambiguous actions. Click to toggle Shadow Mode."
            }
            className={`hidden md:inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 text-[11px] font-mono font-medium transition-colors ${
              shadowMode
                ? "border-indigo-500/40 bg-indigo-500/15 text-indigo-300 hover:bg-indigo-500/25"
                : "border-emerald-500/35 bg-emerald-500/12 text-emerald-300 hover:bg-emerald-500/20"
            } ${onToggleShadowMode ? "cursor-pointer" : "cursor-default"}`}
          >
            {shadowMode ? (
              <>
                <ShieldAlert className="h-3 w-3" />
                SHADOW MODE
              </>
            ) : (
              <>
                <ShieldCheck className="h-3 w-3" />
                APPROVAL-GATED
              </>
            )}
          </button>

          <button
            type="button"
            onClick={onToggleConnectionMode}
            disabled={!onToggleConnectionMode}
            title={
              connectionMode === "live"
                ? `Connected to live FastAPI backend${apiBaseUrl ? ` (${apiBaseUrl})` : ""}. Click to switch to Standalone Demo Engine.`
                : `Running Standalone Browser Demo Engine (FastAPI ${apiBaseUrl ?? "localhost:8000"} unreachable or bypassed). Click to reconnect.`
            }
            className={`inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 text-[11px] font-mono font-medium transition-colors ${
              connectionMode === "live"
                ? "border-emerald-500/35 bg-emerald-500/12 text-emerald-300 hover:bg-emerald-500/20"
                : "border-sky-500/35 bg-sky-500/12 text-sky-300 hover:bg-sky-500/20"
            } ${onToggleConnectionMode ? "cursor-pointer" : "cursor-default"}`}
          >
            <span className="relative flex h-1.5 w-1.5">
              <span
                className={`absolute inline-flex h-full w-full animate-ping rounded-full opacity-75 ${
                  connectionMode === "live" ? "bg-emerald-400" : "bg-sky-400"
                }`}
              />
              <span
                className={`relative inline-flex h-1.5 w-1.5 rounded-full ${
                  connectionMode === "live" ? "bg-emerald-400" : "bg-sky-400"
                }`}
              />
            </span>
            <span className="hidden sm:inline">
              {connectionMode === "live" ? "LIVE API" : "STANDALONE DEMO ENGINE"}
            </span>
            <span className="sm:hidden">
              {connectionMode === "live" ? "LIVE" : "DEMO"}
            </span>
          </button>

          {rightSlot}
        </div>
      </div>
    </header>
  );
}
