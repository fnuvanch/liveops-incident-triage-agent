"use client";

import React, { useEffect, useState } from "react";
import {
  Check,
  Clock,
  Code2,
  Copy,
  Download,
  FileText,
  HelpCircle,
  ListChecks,
  ShieldCheck,
  Wrench,
  X,
} from "lucide-react";
import type { PostmortemDraft } from "@/lib/types";
import { Badge, SeverityBadge } from "./Badge";

export interface PostmortemModalProps {
  open: boolean;
  postmortem: PostmortemDraft | null;
  onClose: () => void;
}

export function PostmortemModal({
  open,
  postmortem,
  onClose,
}: PostmortemModalProps) {
  const [viewMode, setViewMode] = useState<"structured" | "markdown">("structured");
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onClose]);

  if (!open || !postmortem) return null;

  const handleCopyMarkdown = async () => {
    try {
      await navigator.clipboard.writeText(postmortem.markdown);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      // Clipboard API unavailable
    }
  };

  const handleDownload = () => {
    const blob = new Blob([postmortem.markdown], {
      type: "text/markdown;charset=utf-8",
    });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `postmortem-${postmortem.incident_id}.md`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm"
      role="dialog"
      aria-modal="true"
      aria-labelledby="postmortem-modal-title"
      onClick={onClose}
    >
      <div
        className="flex max-h-[88vh] w-full max-w-4xl flex-col overflow-hidden rounded-2xl border border-[#28354E] bg-[#0B1220] shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Modal Header */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#1E293B] bg-[#0F172A] px-5 py-4">
          <div className="space-y-1 min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <SeverityBadge severity={postmortem.severity} />
              <Badge variant="indigo" mono>
                {postmortem.incident_id}
              </Badge>
              <Badge variant="cyan">Blameless Postmortem Draft</Badge>
            </div>
            <h2
              id="postmortem-modal-title"
              className="truncate text-base font-semibold text-slate-100"
            >
              {postmortem.title}
            </h2>
          </div>

          <div className="flex items-center gap-2">
            {/* View Toggle */}
            <div className="inline-flex rounded-lg border border-[#1E293B] bg-[#070B14] p-0.5 text-xs">
              <button
                type="button"
                onClick={() => setViewMode("structured")}
                className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 font-medium transition-colors cursor-pointer ${
                  viewMode === "structured"
                    ? "bg-[#131C31] text-sky-300"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                <FileText className="h-3.5 w-3.5" />
                Executive
              </button>
              <button
                type="button"
                onClick={() => setViewMode("markdown")}
                className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 font-medium transition-colors cursor-pointer ${
                  viewMode === "markdown"
                    ? "bg-[#131C31] text-sky-300"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                <Code2 className="h-3.5 w-3.5" />
                Markdown
              </button>
            </div>

            <button
              type="button"
              onClick={handleCopyMarkdown}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800/80 px-2.5 py-1.5 text-xs font-medium text-slate-200 hover:border-slate-600 hover:bg-slate-800 cursor-pointer"
            >
              {copied ? (
                <>
                  <Check className="h-3.5 w-3.5 text-emerald-400" />
                  Copied
                </>
              ) : (
                <>
                  <Copy className="h-3.5 w-3.5" />
                  Copy MD
                </>
              )}
            </button>

            <button
              type="button"
              onClick={handleDownload}
              className="inline-flex items-center gap-1.5 rounded-lg border border-sky-500/35 bg-sky-500/15 px-2.5 py-1.5 text-xs font-medium text-sky-300 hover:bg-sky-500/25 cursor-pointer"
            >
              <Download className="h-3.5 w-3.5" />
              Export .md
            </button>

            <button
              type="button"
              onClick={onClose}
              aria-label="Close postmortem modal"
              className="rounded-lg border border-transparent p-1.5 text-slate-400 hover:border-slate-700 hover:bg-slate-800 hover:text-slate-100 cursor-pointer"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* Modal Body */}
        <div className="flex-1 overflow-y-auto p-5">
          {viewMode === "markdown" ? (
            <pre className="whitespace-pre-wrap rounded-xl border border-[#1E293B] bg-[#070B14] p-4 font-mono text-xs leading-relaxed text-slate-300">
              {postmortem.markdown}
            </pre>
          ) : (
            <div className="space-y-5">
              {/* Executive Summary & Customer Impact */}
              <div className="grid gap-4 md:grid-cols-2">
                <section className="rounded-xl border border-[#1E293B] bg-[#0F172A]/75 p-4 space-y-1.5">
                  <h3 className="text-xs font-semibold uppercase tracking-wider text-sky-400">
                    Executive Summary
                  </h3>
                  <p className="text-xs leading-relaxed text-slate-300">
                    {postmortem.summary}
                  </p>
                </section>
                <section className="rounded-xl border border-[#1E293B] bg-[#0F172A]/75 p-4 space-y-1.5">
                  <h3 className="text-xs font-semibold uppercase tracking-wider text-amber-400">
                    Blast Radius &amp; Impact
                  </h3>
                  <p className="text-xs leading-relaxed text-slate-300">
                    {postmortem.impact}
                  </p>
                </section>
              </div>

              {/* Root Cause */}
              <section className="rounded-xl border border-indigo-500/25 bg-indigo-500/8 p-4 space-y-1.5">
                <h3 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-indigo-300">
                  <ShieldCheck className="h-3.5 w-3.5" />
                  Root Cause Analysis
                </h3>
                <p className="text-xs leading-relaxed text-slate-200">
                  {postmortem.root_cause}
                </p>
              </section>

              {/* Timeline & Five Whys */}
              <div className="grid gap-4 md:grid-cols-2">
                <section className="rounded-xl border border-[#1E293B] bg-[#0F172A]/75 p-4 space-y-2.5">
                  <h3 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-300">
                    <Clock className="h-3.5 w-3.5 text-sky-400" />
                    Incident Timeline
                  </h3>
                  <ol className="space-y-2 border-l border-slate-700/80 pl-3.5">
                    {postmortem.timeline.map((item, idx) => (
                      <li
                        key={idx}
                        className="relative text-xs leading-relaxed text-slate-300"
                      >
                        <span className="absolute -left-[18px] top-1.5 h-2 w-2 rounded-full bg-sky-400 ring-2 ring-[#0F172A]" />
                        {item}
                      </li>
                    ))}
                  </ol>
                </section>

                <section className="rounded-xl border border-[#1E293B] bg-[#0F172A]/75 p-4 space-y-2.5">
                  <h3 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-300">
                    <HelpCircle className="h-3.5 w-3.5 text-indigo-400" />
                    Five Whys
                  </h3>
                  <ol className="space-y-2">
                    {postmortem.five_whys.map((why, idx) => (
                      <li
                        key={idx}
                        className="flex items-start gap-2 text-xs leading-relaxed text-slate-300"
                      >
                        <span className="mt-0.5 inline-flex h-4 w-4 shrink-0 items-center justify-center rounded bg-indigo-500/20 font-mono text-[10px] font-semibold text-indigo-300">
                          {idx + 1}
                        </span>
                        <span>{why}</span>
                      </li>
                    ))}
                  </ol>
                </section>
              </div>

              {/* Remediation & Preventive Actions */}
              <div className="grid gap-4 md:grid-cols-2">
                <section className="rounded-xl border border-[#1E293B] bg-[#0F172A]/75 p-4 space-y-2">
                  <h3 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-emerald-400">
                    <Wrench className="h-3.5 w-3.5" />
                    Immediate Remediation
                  </h3>
                  <ul className="space-y-1.5">
                    {postmortem.remediation_actions.map((action, idx) => (
                      <li
                        key={idx}
                        className="flex items-start gap-2 text-xs text-slate-300"
                      >
                        <span className="mt-1 h-1.5 w-1.5 shrink-0 rounded-full bg-emerald-400" />
                        <span>{action}</span>
                      </li>
                    ))}
                  </ul>
                </section>

                <section className="rounded-xl border border-[#1E293B] bg-[#0F172A]/75 p-4 space-y-2">
                  <h3 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-amber-300">
                    <ListChecks className="h-3.5 w-3.5" />
                    Preventive Follow-Ups
                  </h3>
                  <ul className="space-y-1.5">
                    {postmortem.preventive_action_items.map((item, idx) => (
                      <li
                        key={idx}
                        className="flex items-start gap-2 text-xs text-slate-300"
                      >
                        <span className="mt-1 h-1.5 w-1.5 shrink-0 rounded-full bg-amber-400" />
                        <span>{item}</span>
                      </li>
                    ))}
                  </ul>
                </section>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
