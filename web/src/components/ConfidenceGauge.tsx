"use client";

import React from "react";

export interface ConfidenceGaugeProps {
  /** Confidence score from 0.0 to 1.0 */
  score: number;
  /** Safety firewall threshold (0.0 to 1.0), default 0.75 */
  threshold?: number;
  /** Optional confidence cap recommended by the adversarial critic */
  criticCap?: number | null;
  /** Force crimson warning state if firewall escalated */
  escalated?: boolean;
  /** Size variant */
  size?: "sm" | "md" | "lg";
  label?: string;
}

const SIZE_CONFIG = {
  sm: { box: 84, stroke: 7, text: "text-base", sub: "text-[10px]" },
  md: { box: 116, stroke: 8, text: "text-xl", sub: "text-[11px]" },
  lg: { box: 144, stroke: 10, text: "text-2xl", sub: "text-xs" },
};

export function ConfidenceGauge({
  score,
  threshold = 0.75,
  criticCap = null,
  escalated = false,
  size = "md",
  label = "Confidence",
}: ConfidenceGaugeProps) {
  const clamped = Math.max(0, Math.min(1, score));
  const clampedThreshold = Math.max(0, Math.min(1, threshold));
  const pct = Math.round(clamped * 100);
  const thresholdPct = Math.round(clampedThreshold * 100);

  const cfg = SIZE_CONFIG[size];
  const center = cfg.box / 2;
  const radius = center - cfg.stroke - 4;
  // 240-degree sweep arc (from 150deg to 390deg)
  const sweepDeg = 240;
  const startDeg = 150;
  const circumference = 2 * Math.PI * radius;
  const arcLength = (sweepDeg / 360) * circumference;
  const filledLength = clamped * arcLength;

  // Determine semantic color
  let strokeColor = "#10B981"; // emerald
  let glowColor = "rgba(16, 185, 129, 0.35)";
  let textColor = "text-emerald-300";

  if (escalated && clamped < clampedThreshold) {
    strokeColor = "#EF4444";
    glowColor = "rgba(239, 68, 68, 0.35)";
    textColor = "text-red-300";
  } else if (clamped < clampedThreshold) {
    strokeColor = "#F59E0B";
    glowColor = "rgba(245, 158, 11, 0.35)";
    textColor = "text-amber-300";
  } else if (escalated) {
    strokeColor = "#38BDF8";
    glowColor = "rgba(56, 189, 248, 0.35)";
    textColor = "text-sky-300";
  }

  // Compute threshold tick coordinates on the arc
  const polarToCartesian = (deg: number, r: number) => {
    const rad = ((deg - 90) * Math.PI) / 180;
    return {
      x: center + r * Math.cos(rad),
      y: center + r * Math.sin(rad),
    };
  };

  // Since SVG rotate(startDeg) starts at 3 o'clock (0 deg = east), offset by +90 for polarToCartesian
  const thresholdAngle = startDeg + 90 + clampedThreshold * sweepDeg;
  const tickInner = polarToCartesian(thresholdAngle, radius - cfg.stroke / 2 - 2);
  const tickOuter = polarToCartesian(thresholdAngle, radius + cfg.stroke / 2 + 2);

  const criticAngle =
    criticCap !== null
      ? startDeg + 90 + Math.max(0, Math.min(1, criticCap)) * sweepDeg
      : null;
  const criticDot =
    criticAngle !== null ? polarToCartesian(criticAngle, radius) : null;

  return (
    <div className="inline-flex flex-col items-center">
      <div
        className="relative flex items-center justify-center"
        style={{ width: cfg.box, height: cfg.box }}
      >
        <svg
          width={cfg.box}
          height={cfg.box}
          viewBox={`0 0 ${cfg.box} ${cfg.box}`}
          className="overflow-visible"
          role="img"
          aria-label={`${label}: ${pct}% (threshold ${thresholdPct}%)`}
        >
          {/* Track Arc */}
          <circle
            cx={center}
            cy={center}
            r={radius}
            fill="none"
            stroke="#1E293B"
            strokeWidth={cfg.stroke}
            strokeLinecap="round"
            strokeDasharray={`${arcLength} ${circumference}`}
            transform={`rotate(${startDeg} ${center} ${center})`}
          />

          {/* Filled Value Arc */}
          <circle
            cx={center}
            cy={center}
            r={radius}
            fill="none"
            stroke={strokeColor}
            strokeWidth={cfg.stroke}
            strokeLinecap="round"
            strokeDasharray={`${filledLength} ${circumference}`}
            transform={`rotate(${startDeg} ${center} ${center})`}
            style={{
              filter: `drop-shadow(0 0 6px ${glowColor})`,
              transition: "stroke-dasharray 550ms cubic-bezier(0.22, 1, 0.36, 1), stroke 300ms ease",
            }}
          />

          {/* Firewall Threshold Tick */}
          <line
            x1={tickInner.x}
            y1={tickInner.y}
            x2={tickOuter.x}
            y2={tickOuter.y}
            stroke="#E2E8F0"
            strokeWidth={2}
            strokeLinecap="round"
          />

          {/* Optional Critic Cap Marker */}
          {criticDot && (
            <circle
              cx={criticDot.x}
              cy={criticDot.y}
              r={3.5}
              fill="#F59E0B"
              stroke="#070B14"
              strokeWidth={1.5}
            />
          )}
        </svg>

        {/* Center Readout */}
        <div className="absolute inset-0 flex flex-col items-center justify-center pt-1">
          <span
            className={`font-mono font-semibold tabular-nums tracking-tight ${cfg.text} ${textColor}`}
          >
            {pct}%
          </span>
          <span className={`text-slate-400 uppercase tracking-wider ${cfg.sub}`}>
            {label}
          </span>
        </div>
      </div>

      {/* Legend footer */}
      <div className=" -mt-2 flex items-center gap-2 text-[10px] font-mono text-slate-400">
        <span>Gate ≥ {thresholdPct}%</span>
        {criticCap !== null && (
          <span className="text-amber-400">
            · Cap {Math.round(criticCap * 100)}%
          </span>
        )}
      </div>
    </div>
  );
}
