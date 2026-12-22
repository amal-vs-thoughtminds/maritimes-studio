"use client";
import { Anchor, Gauge, MapPin, Ship } from "lucide-react";
import { useMemo, useState } from "react";

import { FleetMap, STATUS_COLOR } from "@/components/fleet-map";
import { Badge, Card, Chip, ErrorBox, Input, PageHeader, Skeleton, Stat, cx } from "@/components/ui";
import { api } from "@/lib/api";
import type { PortPin, Vessel } from "@/lib/api";
import { useAsync } from "@/lib/use-async";

const label = (s: string) => s.replace("_", " ").replace(/^./, (c) => c.toUpperCase());
const when = (iso: string) => new Date(iso).toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });

export default function FleetPage() {
  const f = useAsync(api.fleet, []);
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("all");
  const [sel, setSel] = useState<Vessel | null>(null);
  const [port, setPort] = useState<PortPin | null>(null);

  const vessels = useMemo(() => (f.data?.vessels ?? []).filter((v) => (status === "all" || v.status === status) && `${v.name} ${v.imo} ${v.destination} ${v.origin} ${v.type}`.toLowerCase().includes(q.toLowerCase())), [f.data, q, status]);
  const counts = useMemo(() => (f.data?.vessels ?? []).reduce<Record<string, number>>((a, v) => ((a[v.status] = (a[v.status] ?? 0) + 1), a), {}), [f.data]);
  const busy = useMemo(() => [...(f.data?.ports ?? [])].sort((a, b) => b.occupied / (b.berths || 1) - a.occupied / (a.berths || 1)).slice(0, 6), [f.data]);

  if (f.error) return <ErrorBox message={f.error} onRetry={f.reload} />;
  return (
    <div>
      <PageHeader eyebrow="Overview" title="Fleet & ports" subtitle={f.data ? `Operational picture as of ${when(f.data.as_of)}. This is the data your maritime agents work with.` : "Loading the operational picture"} />
      <div className="mb-6 grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Stat label="Vessels" value={f.data?.vessels.length ?? "–"} sub={`${counts.underway ?? 0} underway`} />
        <Stat label="At berth" value={counts.at_berth ?? 0} />
        <Stat label="At anchor" value={(counts.at_anchor ?? 0) + (counts.anchored ?? 0)} sub="waiting for a berth" />
        <Stat label="Ports" value={f.data?.ports.length ?? "–"} />
      </div>

      {!f.data ? <Skeleton className="h-[520px]" /> : <FleetMap fleet={f.data} height={520} selected={sel?.imo} onSelectVessel={(v) => { setSel(v); setPort(null); }} onSelectPort={(p) => { setPort(p); setSel(null); }} />}

      <div className="mt-6 grid gap-6 lg:grid-cols-3">
        <Card className="p-5 lg:col-span-2">
          <div className="mb-4 flex flex-wrap items-center gap-3">
            <Input aria-label="Search vessels" className="max-w-xs" placeholder="Search vessel, IMO, port" value={q} onChange={(e) => setQ(e.target.value)} />
            <div className="flex flex-wrap gap-2">{[["all", "All"], ["underway", "Underway"], ["at_berth", "At berth"], ["at_anchor", "At anchor"]].map(([k, l]) => <Chip key={k} active={status === k} onClick={() => setStatus(k)}>{l}</Chip>)}</div>
          </div>
          <div className="max-h-[480px] overflow-auto"><table className="w-full text-sm">
            <thead className="sticky top-0 bg-white text-left text-xs uppercase tracking-wide text-muted"><tr><th className="pb-2 font-semibold">Vessel</th><th className="pb-2 font-semibold">Route</th><th className="pb-2 font-semibold">Progress</th><th className="pb-2 font-semibold">ETA</th></tr></thead>
            <tbody className="divide-y divide-ink/5">{vessels.map((v) => (
              <tr key={v.imo} tabIndex={0} onClick={() => { setSel(v); setPort(null); }} onKeyDown={(e) => e.key === "Enter" && setSel(v)} className={cx("cursor-pointer hover:bg-brand/5", sel?.imo === v.imo && "bg-brand/10")}>
                <td className="py-2.5 pr-3"><div className="flex items-center gap-2"><i className="size-2 shrink-0 rounded-full" style={{ background: STATUS_COLOR[v.status] }} /><div><p className="font-semibold text-ink">{v.name}</p><p className="text-xs text-muted">{v.type} · IMO {v.imo}</p></div></div></td>
                <td className="pr-3 text-xs">{v.origin} → {v.destination}</td>
                <td className="pr-3"><div className="h-1.5 w-24 overflow-hidden rounded-full bg-ink/10"><div className="h-full bg-brand" style={{ width: `${v.progress_pct}%` }} /></div></td>
                <td className="text-xs text-muted">{when(v.eta)}</td></tr>))}</tbody>
          </table></div>
        </Card>

        <div className="space-y-6">
          {sel && <Card className="p-5">
            <div className="flex items-start justify-between"><div><h3 className="flex items-center gap-2 text-lg font-bold text-ink"><Ship className="size-5 text-brand" /> {sel.name}</h3><p className="text-xs text-muted">IMO {sel.imo} · {sel.flag} · {sel.type}</p></div><Badge tone={sel.status === "underway" ? "blue" : sel.status === "at_berth" ? "lime" : "amber"}>{label(sel.status)}</Badge></div>
            <dl className="mt-4 grid grid-cols-2 gap-3 text-sm">{[["From", sel.origin], ["To", sel.destination], ["Speed", `${sel.speed_kn} kn`], ["Heading", `${sel.heading}°`], ["Remaining", `${sel.remaining_nm.toLocaleString()} nm`], ["Cargo", sel.cargo], ["Length", `${sel.loa_m} m`], ["Draft", `${sel.draft_m} m`], ["Departed", when(sel.departed)], ["ETA", when(sel.eta)]].map(([k, v]) => <div key={k}><dt className="text-xs text-muted">{k}</dt><dd className="font-semibold text-ink">{v}</dd></div>)}</dl>
          </Card>}
          {port && <Card className="p-5"><h3 className="flex items-center gap-2 text-lg font-bold text-ink"><MapPin className="size-5 text-brand" /> {port.name}</h3><p className="text-xs text-muted">{port.unlocode} · {port.country}</p>
            <dl className="mt-4 grid grid-cols-2 gap-3 text-sm"><div><dt className="text-xs text-muted">Berths in use</dt><dd className="font-semibold">{port.occupied} of {port.berths}</dd></div><div><dt className="text-xs text-muted">At anchor</dt><dd className="font-semibold">{port.at_anchor}</dd></div><div><dt className="text-xs text-muted">Arrivals, next 24 h</dt><dd className="font-semibold">{port.arrivals_24h}</dd></div></dl></Card>}
          <Card className="p-5"><h3 className="mb-4 flex items-center gap-2 text-lg font-bold text-ink"><Gauge className="size-5 text-brand" /> Busiest ports</h3>
            <ul className="space-y-3">{busy.map((p) => { const u = p.berths ? (p.occupied / p.berths) * 100 : 0; return (
              <li key={p.unlocode}><button className="w-full text-left" onClick={() => { setPort(p); setSel(null); }}><div className="mb-1 flex justify-between text-sm"><span className="flex items-center gap-1.5 font-medium text-ink"><Anchor className="size-3.5 text-muted" />{p.name}</span><span className="tabular-nums text-muted">{p.occupied}/{p.berths}</span></div><div className="h-2 overflow-hidden rounded-full bg-ink/5"><div className={cx("h-full rounded-full", u > 80 ? "bg-red-400" : u > 50 ? "bg-amber-400" : "bg-brand")} style={{ width: `${u}%` }} /></div></button></li>); })}</ul></Card>
        </div>
      </div>
    </div>
  );
}
