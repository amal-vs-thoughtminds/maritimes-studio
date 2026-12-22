"use client";
import { useState } from "react";

import { cx } from "@/components/ui";

/** Stacked daily bars: completed runs with errors on top. */
export function DailyBars({ data }: { data: { date: string; runs: number; errors: number }[] }) {
  const [hover, setHover] = useState<number | null>(null);
  const max = Math.max(1, ...data.map((d) => d.runs));
  const W = 640, H = 180, pad = 24, bw = (W - pad) / Math.max(1, data.length);
  const h = hover != null ? data[hover] : null;
  const day = (s: string) => new Date(s).toLocaleDateString(undefined, { month: "short", day: "numeric" });
  return (
    <div>
      <div className="mb-2 flex h-5 items-center justify-between text-xs text-muted">
        <span>{h ? `${day(h.date)}: ${h.runs} runs${h.errors ? `, ${h.errors} with errors` : ""}` : "Runs per day"}</span>
        <span className="flex items-center gap-3"><i className="inline-block size-2 rounded-sm bg-brand" /> Completed <i className="inline-block size-2 rounded-sm bg-red-500" /> Errors</span>
      </div>
      <svg viewBox={`0 0 ${W} ${H + 18}`} className="w-full" role="img" aria-label="Runs per day">
        {[0.25, 0.5, 0.75, 1].map((f) => <line key={f} x1={pad} x2={W} y1={H - f * H} y2={H - f * H} stroke="#030b2b" strokeOpacity={0.06} />)}
        <text x={0} y={12} fontSize={10} fill="#4b494b">{max}</text>
        {data.map((d, i) => {
          const okH = ((d.runs - d.errors) / max) * (H - 14), erH = (d.errors / max) * (H - 14), x = pad + i * bw + 2;
          return (
            <g key={d.date} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}>
              <rect x={x - 2} y={0} width={bw} height={H} fill="transparent" />
              <rect x={x} y={H - okH} width={Math.max(2, bw - 4)} height={okH} rx={3} fill="#0b57d0" opacity={hover == null || hover === i ? 1 : 0.45} />
              <rect x={x} y={H - okH - erH} width={Math.max(2, bw - 4)} height={erH} rx={3} fill="#ef4444" />
              {i % Math.ceil(data.length / 7) === 0 && <text x={x + bw / 2 - 2} y={H + 13} fontSize={9} textAnchor="middle" fill="#4b494b">{day(d.date)}</text>}
            </g>
          );
        })}
      </svg>
    </div>
  );
}

/** Horizontal ranked bars. */
export function RankBars({ rows, unit = "", tone = "brand" }: { rows: { label: string; value: number }[]; unit?: string; tone?: "brand" | "lime" | "amber" }) {
  const max = Math.max(1, ...rows.map((r) => r.value));
  const fill = { brand: "bg-brand", lime: "bg-lime", amber: "bg-amber-400" }[tone];
  if (!rows.length) return <p className="py-6 text-center text-sm text-muted">Nothing to show yet.</p>;
  return (
    <ul className="space-y-3">
      {rows.map((r) => (
        <li key={r.label}>
          <div className="mb-1 flex justify-between gap-3 text-sm"><span className="truncate font-medium text-ink">{r.label}</span><span className="tabular-nums text-muted">{r.value.toLocaleString()}{unit}</span></div>
          <div className="h-2 overflow-hidden rounded-full bg-ink/5"><div className={cx("h-full rounded-full", fill)} style={{ width: `${(r.value / max) * 100}%` }} /></div>
        </li>
      ))}
    </ul>
  );
}

/** Ring showing a percentage. */
export function Ring({ value, label, size = 96 }: { value: number; label: string; size?: number }) {
  const r = size / 2 - 8, c = 2 * Math.PI * r, v = Math.max(0, Math.min(100, value));
  return (
    <div className="relative grid place-items-center" style={{ width: size, height: size }}>
      <svg width={size} height={size} role="img" aria-label={`${label}: ${v}%`}>
        <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="#030b2b" strokeOpacity={0.08} strokeWidth={8} />
        <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="#0b57d0" strokeWidth={8} strokeLinecap="round" strokeDasharray={c} strokeDashoffset={c * (1 - v / 100)} transform={`rotate(-90 ${size / 2} ${size / 2})`} />
      </svg>
      <span className="absolute text-lg font-bold text-ink tabular-nums">{Math.round(v)}%</span>
    </div>
  );
}
