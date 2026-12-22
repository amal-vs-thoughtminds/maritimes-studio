"use client";
import { Minus, Plus, RotateCcw } from "lucide-react";
import { useRef, useState } from "react";

import { WORLD, WORLD_PATH } from "@/lib/world-path";
import type { Fleet, PortPin, Vessel } from "@/lib/api";

const px = (lon: number) => ((lon + 180) / 360) * WORLD.width;
const py = (lat: number) => ((WORLD.latMax - Math.max(WORLD.latMin, Math.min(WORLD.latMax, lat))) / (WORLD.latMax - WORLD.latMin)) * WORLD.height;
export const STATUS_COLOR: Record<string, string> = { underway: "#4c8df6", at_berth: "#e3ff67", at_anchor: "#fbbf24", anchored: "#fbbf24" };

type View = { x: number; y: number; w: number };
const FULL: View = { x: 0, y: 0, w: WORLD.width };

export function FleetMap({ fleet, selected, onSelectVessel, onSelectPort, height = 420, interactive = true }: {
  fleet: Fleet; selected?: string | null; onSelectVessel?: (v: Vessel) => void; onSelectPort?: (p: PortPin) => void; height?: number; interactive?: boolean;
}) {
  const [view, setView] = useState<View>(FULL);
  const drag = useRef<{ x: number; y: number; v: View } | null>(null);
  const svg = useRef<SVGSVGElement>(null);
  const h = (view.w * WORLD.height) / WORLD.width;
  const k = view.w / WORLD.width; // marker scale so symbols stay readable when zoomed

  const zoom = (f: number) => setView((v) => {
    const w = Math.max(120, Math.min(WORLD.width, v.w * f)), nh = (w * WORLD.height) / WORLD.width;
    const cx = v.x + v.w / 2, cy = v.y + ((v.w * WORLD.height) / WORLD.width) / 2;
    return { w, x: Math.max(0, Math.min(WORLD.width - w, cx - w / 2)), y: Math.max(0, Math.min(WORLD.height - nh, cy - nh / 2)) };
  });
  const onDown = (e: React.PointerEvent) => { if (!interactive) return; drag.current = { x: e.clientX, y: e.clientY, v: view }; (e.currentTarget as Element).setPointerCapture(e.pointerId); };
  const onMove = (e: React.PointerEvent) => {
    const d = drag.current, el = svg.current;
    if (!d || !el) return;
    const scale = d.v.w / el.getBoundingClientRect().width, nh = (d.v.w * WORLD.height) / WORLD.width;
    setView({ w: d.v.w, x: Math.max(0, Math.min(WORLD.width - d.v.w, d.v.x - (e.clientX - d.x) * scale)), y: Math.max(0, Math.min(WORLD.height - nh, d.v.y - (e.clientY - d.y) * scale)) });
  };

  return (
    <div className="relative overflow-hidden rounded-2xl bg-ink" style={{ height }}>
      <svg ref={svg} viewBox={`${view.x} ${view.y} ${view.w} ${h}`} preserveAspectRatio="xMidYMid slice" className={`size-full ${interactive ? "cursor-grab active:cursor-grabbing" : ""}`}
        role="img" aria-label="World map of vessels and ports" onPointerDown={onDown} onPointerMove={onMove} onPointerUp={() => { drag.current = null; }}>
        <rect x={0} y={0} width={WORLD.width} height={WORLD.height} fill="#030b2b" />
        <path d={WORLD_PATH} fill="#10235f" stroke="#1d3a8a" strokeWidth={0.4 * k + 0.1} />
        {fleet.vessels.filter((v) => v.status === "underway" && selected === v.imo).map((v) => {
          const o = fleet.ports.find((p) => p.unlocode === v.destination_unlocode);
          return o ? <line key="route" x1={px(v.lon)} y1={py(v.lat)} x2={px(o.lon)} y2={py(o.lat)} stroke="#e3ff67" strokeOpacity={0.7} strokeDasharray={`${4 * k} ${4 * k}`} strokeWidth={1.2 * k + 0.2} /> : null;
        })}
        {fleet.ports.map((p) => {
          const util = p.berths ? p.occupied / p.berths : 0;
          return (
            <g key={p.unlocode} transform={`translate(${px(p.lon)} ${py(p.lat)})`} className={onSelectPort ? "cursor-pointer" : ""} onClick={(e) => { e.stopPropagation(); onSelectPort?.(p); }}>
              <circle r={(3.4 + util * 3) * Math.max(k, 0.35)} fill={util > 0.8 ? "#f87171" : util > 0.5 ? "#fbbf24" : "#9cc0fb"} fillOpacity={0.9} stroke="#030b2b" strokeWidth={0.6 * Math.max(k, 0.35)} />
              <title>{`${p.name} (${p.unlocode}): ${p.occupied}/${p.berths} berths in use`}</title>
            </g>
          );
        })}
        {fleet.vessels.map((v) => {
          const s = (selected === v.imo ? 5.5 : 3.6) * Math.max(k, 0.35);
          return (
            <g key={v.imo} transform={`translate(${px(v.lon)} ${py(v.lat)}) rotate(${v.heading})`} className={onSelectVessel ? "cursor-pointer" : ""}
              onClick={(e) => { e.stopPropagation(); onSelectVessel?.(v); }}>
              <path d={`M0 ${-s} L${s * 0.7} ${s * 0.8} L0 ${s * 0.35} L${-s * 0.7} ${s * 0.8}Z`} fill={STATUS_COLOR[v.status] ?? "#9cc0fb"} stroke={selected === v.imo ? "#fff" : "#030b2b"} strokeWidth={0.5 * Math.max(k, 0.35)} />
              <title>{`${v.name} · ${v.type} · ${v.status.replace("_", " ")} → ${v.destination}`}</title>
            </g>
          );
        })}
      </svg>
      <div className="pointer-events-none absolute left-3 top-3 flex flex-wrap gap-3 rounded-xl bg-ink/80 px-3 py-2 text-[11px] text-muted-dark backdrop-blur">
        <span className="flex items-center gap-1.5"><i className="size-2 rounded-full bg-sky" /> Underway</span>
        <span className="flex items-center gap-1.5"><i className="size-2 rounded-full bg-lime" /> At berth</span>
        <span className="flex items-center gap-1.5"><i className="size-2 rounded-full bg-amber-400" /> At anchor</span>
        <span className="flex items-center gap-1.5"><i className="size-2 rounded-full bg-sky-soft" /> Port</span>
      </div>
      {interactive && (
        <div className="absolute bottom-3 right-3 flex flex-col overflow-hidden rounded-xl bg-white/10 text-white backdrop-blur">
          <button aria-label="Zoom in" onClick={() => zoom(0.6)} className="p-2 hover:bg-white/10"><Plus className="size-4" /></button>
          <button aria-label="Zoom out" onClick={() => zoom(1.6)} className="p-2 hover:bg-white/10"><Minus className="size-4" /></button>
          <button aria-label="Reset view" onClick={() => setView(FULL)} className="p-2 hover:bg-white/10"><RotateCcw className="size-4" /></button>
        </div>
      )}
    </div>
  );
}
