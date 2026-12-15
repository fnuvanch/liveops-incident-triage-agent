"use client";

import React, { useMemo, useState } from "react";
import { Check, Copy, FileCode2, GitPullRequest } from "lucide-react";
import type { PatchDiffPreview } from "@/lib/types";
import { Badge } from "./Badge";

export interface DiffViewerProps {
  patch: PatchDiffPreview;
  className?: string;
}

interface ParsedDiffLine {
  type: "hunk" | "add" | "del" | "context" | "meta";
  oldLine: number | null;
  newLine: number | null;
  content: string;
}

function parseUnifiedDiff(diffText: string): {
  lines: ParsedDiffLine[];
  additions: number;
  deletions: number;
} {
  const rawLines = diffText.replace(/\r\n/g, "\n").split("\n");
  const lines: ParsedDiffLine[] = [];
  let oldNum = 1;
  let newNum = 1;
  let additions = 0;
  let deletions = 0;

  for (const raw of rawLines) {
    if (raw.startsWith("@@")) {
      const match = /@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@/.exec(raw);
      if (match) {
        oldNum = Number.parseInt(match[1], 10);
        newNum = Number.parseInt(match[2], 10);
      }
      lines.push({ type: "hunk", oldLine: null, newLine: null, content: raw });
    } else if (raw.startsWith("---") || raw.startsWith("+++")) {
      lines.push({ type: "meta", oldLine: null, newLine: null, content: raw });
    } else if (raw.startsWith("+")) {
      additions += 1;
      lines.push({
        type: "add",
        oldLine: null,
        newLine: newNum++,
        content: raw.slice(1),
      });
    } else if (raw.startsWith("-")) {
      deletions += 1;
      lines.push({
        type: "del",
        oldLine: oldNum++,
        newLine: null,
        content: raw.slice(1),
      });
    } else {
      const text = raw.startsWith(" ") ? raw.slice(1) : raw;
      lines.push({
        type: "context",
        oldLine: oldNum++,
        newLine: newNum++,
        content: text,
      });
    }
  }

  return { lines, additions, deletions };
}

export function DiffViewer({ patch, className = "" }: DiffViewerProps) {
  const [copied, setCopied] = useState(false);

  const { lines, additions, deletions } = useMemo(
    () => parseUnifiedDiff(patch.diff_text),
    [patch.diff_text]
  );

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(patch.diff_text);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      // Clipboard API unavailable in restricted contexts
    }
  };

  return (
    <div
      className={`overflow-hidden rounded-xl border border-[#1E293B] bg-[#0B1220] shadow-lg ${className}`}
    >
      {/* Header Bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#1E293B] bg-[#0F172A] px-3.5 py-2.5">
        <div className="flex items-center gap-2 min-w-0">
          <GitPullRequest className="h-4 w-4 shrink-0 text-indigo-400" />
          <span className="truncate font-mono text-xs font-medium text-slate-200">
            {patch.filename}
          </span>
          <Badge variant="neutral" mono size="xs">
            <FileCode2 className="h-3 w-3" />
            {patch.language}
          </Badge>
        </div>

        <div className="flex items-center gap-2">
          <div className="flex items-center gap-1.5 font-mono text-[11px]">
            <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 text-emerald-300">
              +{additions}
            </span>
            <span className="rounded bg-red-500/15 px-1.5 py-0.5 text-red-300">
              -{deletions}
            </span>
          </div>

          <button
            type="button"
            onClick={handleCopy}
            className="inline-flex items-center gap-1 rounded-md border border-slate-700/80 bg-slate-800/70 px-2 py-1 text-[11px] font-medium text-slate-300 transition-colors hover:border-slate-600 hover:text-white cursor-pointer"
          >
            {copied ? (
              <>
                <Check className="h-3 w-3 text-emerald-400" />
                Copied
              </>
            ) : (
              <>
                <Copy className="h-3 w-3" />
                Copy Diff
              </>
            )}
          </button>
        </div>
      </div>

      {/* Description Subheader */}
      {patch.description && (
        <div className="border-b border-[#1E293B]/80 bg-[#0D1526] px-3.5 py-2 text-xs text-slate-400">
          {patch.description}
        </div>
      )}

      {/* Diff Body */}
      <div className="overflow-x-auto font-mono text-[12px] leading-5">
        <table className="w-full border-collapse">
          <tbody>
            {lines.map((line, idx) => {
              if (line.type === "hunk") {
                return (
                  <tr key={idx} className="bg-indigo-500/10 text-indigo-300">
                    <td
                      colSpan={3}
                      className="select-none px-3 py-1 text-[11px] border-y border-indigo-500/20"
                    >
                      {line.content}
                    </td>
                  </tr>
                );
              }
              if (line.type === "meta") {
                return (
                  <tr key={idx} className="bg-slate-900/70 text-slate-500">
                    <td colSpan={3} className="select-none px-3 py-0.5 text-[11px]">
                      {line.content}
                    </td>
                  </tr>
                );
              }

              const rowBg =
                line.type === "add"
                  ? "bg-emerald-500/12"
                  : line.type === "del"
                  ? "bg-red-500/12"
                  : "hover:bg-slate-800/35";

              const gutterBg =
                line.type === "add"
                  ? "bg-emerald-500/15 text-emerald-400/80"
                  : line.type === "del"
                  ? "bg-red-500/15 text-red-400/80"
                  : "text-slate-600";

              const sign =
                line.type === "add" ? "+" : line.type === "del" ? "-" : " ";

              const textColor =
                line.type === "add"
                  ? "text-emerald-200"
                  : line.type === "del"
                  ? "text-red-200"
                  : "text-slate-300";

              return (
                <tr key={idx} className={rowBg}>
                  <td
                    className={`w-10 select-none border-r border-slate-800/70 px-2 text-right tabular-nums ${gutterBg}`}
                  >
                    {line.oldLine ?? ""}
                  </td>
                  <td
                    className={`w-10 select-none border-r border-slate-800/70 px-2 text-right tabular-nums ${gutterBg}`}
                  >
                    {line.newLine ?? ""}
                  </td>
                  <td className={`whitespace-pre px-3 py-0.5 ${textColor}`}>
                    <span className="mr-2 inline-block w-3 select-none opacity-80">
                      {sign}
                    </span>
                    {line.content}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
