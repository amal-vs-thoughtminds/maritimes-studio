"use client";
import { Activity, ArrowRight, Bot, CheckCircle2, Circle, Cpu, Gauge, Plus, ShieldCheck, Sparkles, Wrench } from "lucide-react";
import Link from "next/link";

import { DailyBars, RankBars } from "@/components/charts";
import { FleetMap } from "@/components/fleet-map";
import { Badge, Button, Card, ErrorBox, RunBadge, Skeleton, Stat, fmtMs, fmtNum, fmtUsd, timeAgo } from "@/components/ui";
import { api } from "@/lib/api";
import { useAsync } from "@/lib/use-async";

export default function Dashboard() {
  const d = useAsync(api.dashboard, []);
  const fleet = useAsync(api.fleet, []);
  const runs = useAsync(() => api.runs({ limit: 6 }), []);

  if (d.error) return <ErrorBox message={d.error} onRetry={d.reload} />;
  const s = d.data;
  const pending = s?.setup.filter((x) => !x.done) ?? [];

  return (
    <div className="space-y-8">
      <section className="grid-sea relative overflow-hidden rounded-3xl p-8 text-white md:p-10">
        <div className="relative z-10 max-w-2xl">
          <Badge tone="lime">Acqua Forge · Maritime agent studio</Badge>
          <h1 className="mt-4 text-3xl font-bold leading-tight md:text-4xl">Agents for ports, vessels and voyages, <span className="text-lime">on any model.</span></h1>
          <p className="mt-3 text-muted-dark">Design an agent, give it maritime tools and guardrails, test it live, then export it as a container that runs anywhere. Connect OpenAI, Gemini, Claude or your own endpoint.</p>
          <div className="mt-6 flex flex-wrap gap-3">
            <Link href="/templates"><Button variant="lime" icon={<Sparkles className="size-4" />}>Start from a template</Button></Link>
            <Link href="/agents"><Button variant="outline" className="border-white/30! bg-transparent! text-white! hover:bg-white/10!" icon={<Plus className="size-4" />}>New agent</Button></Link>
            <Link href="/models"><Button variant="outline" className="border-white/30! bg-transparent! text-white! hover:bg-white/10!" icon={<Cpu className="size-4" />}>Connect a model</Button></Link>
          </div>
        </div>
      </section>

      {pending.length > 0 && (
        <Card className="p-6">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-lg font-bold text-ink">Get set up</h2>
            <Badge tone="amber">{s!.setup.length - pending.length} of {s!.setup.length} done</Badge>
          </div>
          <ul className="mt-4 grid gap-3 md:grid-cols-2">
            {s!.setup.map((x) => (
              <li key={x.key}>
                <Link href={x.href} className="flex items-start gap-3 rounded-xl border border-ink/10 p-3.5 hover:border-brand">
                  {x.done ? <CheckCircle2 className="mt-0.5 size-5 shrink-0 text-emerald-600" /> : <Circle className="mt-0.5 size-5 shrink-0 text-muted" />}
                  <span><span className={`block text-sm font-semibold ${x.done ? "text-muted line-through" : "text-ink"}`}>{x.label}</span><span className="text-xs text-muted">{x.hint}</span></span>
                </Link>
              </li>
            ))}
          </ul>
        </Card>
      )}

      <section className="grid grid-cols-2 gap-4 lg:grid-cols-4 xl:grid-cols-6">
        {!s ? Array.from({ length: 6 }).map((_, i) => <Skeleton key={i} className="h-28" />) : (<>
          <Stat label="Agents" value={s.totals.agents} sub={`${s.totals.published} published`} />
          <Stat label={`Runs · ${s.window_days} days`} value={fmtNum(s.runs.total)} sub={`${s.runs.last_24h} in the last 24 h`} />
          <Stat label="Success rate" value={`${s.runs.success_rate}%`} tone={s.runs.success_rate < 90 ? "bad" : undefined} sub={`${s.runs.guardrail_interventions} guardrail actions`} />
          <Stat label="p95 latency" value={fmtMs(s.runs.p95_latency_ms)} sub={`avg ${fmtMs(s.runs.avg_latency_ms)}`} />
          <Stat label="Tokens" value={fmtNum(s.runs.tokens)} sub={`${fmtNum(s.runs.tool_calls)} tool calls`} />
          <Stat label="Model spend" value={fmtUsd(s.runs.cost_usd)} sub={s.default_model ? `Default: ${s.default_model.name}` : "No default model yet"} />
        </>)}
      </section>

      <section className="grid gap-6 lg:grid-cols-3">
        <Card className="p-6 lg:col-span-2">
          <h2 className="mb-4 flex items-center gap-2 text-lg font-bold text-ink"><Activity className="size-5 text-brand" /> Activity</h2>
          {s ? <DailyBars data={s.per_day} /> : <Skeleton className="h-48" />}
        </Card>
        <Card className="p-6">
          <h2 className="mb-4 flex items-center gap-2 text-lg font-bold text-ink"><Wrench className="size-5 text-brand" /> Most used tools</h2>
          {s ? <RankBars rows={s.top_tools.slice(0, 6).map((t) => ({ label: t.name, value: t.calls }))} /> : <Skeleton className="h-48" />}
        </Card>
      </section>

      <Card className="overflow-hidden">
        <div className="flex items-center justify-between p-6 pb-4">
          <div><h2 className="text-lg font-bold text-ink">Live fleet</h2><p className="text-sm text-muted">{fleet.data ? `${fleet.data.vessels.length} vessels across ${fleet.data.ports.length} ports` : "Loading the operational picture"}</p></div>
          <Link href="/fleet" className="flex items-center gap-1 text-sm font-semibold text-brand">Open fleet view <ArrowRight className="size-4" /></Link>
        </div>
        <div className="px-3 pb-3">{fleet.data ? <FleetMap fleet={fleet.data} height={360} interactive={false} /> : <Skeleton className="h-[360px]" />}</div>
      </Card>

      <section className="grid gap-6 lg:grid-cols-3">
        <Card className="p-6 lg:col-span-2">
          <div className="mb-4 flex items-center justify-between"><h2 className="flex items-center gap-2 text-lg font-bold text-ink"><Bot className="size-5 text-brand" /> Agent performance</h2><Link href="/agents" className="text-sm font-semibold text-brand">All agents</Link></div>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead><tr className="text-left text-xs uppercase tracking-wide text-muted"><th className="pb-2 font-semibold">Agent</th><th className="pb-2 text-right font-semibold">Runs</th><th className="pb-2 text-right font-semibold">Errors</th><th className="pb-2 text-right font-semibold">Avg latency</th><th className="pb-2 text-right font-semibold">Spend</th></tr></thead>
              <tbody className="divide-y divide-ink/5">
                {(s?.agents ?? []).slice(0, 8).map((a) => (
                  <tr key={a.agent_id}><td className="py-2.5 font-medium"><Link href={`/agents/${a.agent_id}`} className="hover:text-brand">{a.name}</Link></td><td className="text-right tabular-nums">{a.runs}</td><td className="text-right tabular-nums">{a.error_rate}%</td><td className="text-right tabular-nums">{fmtMs(a.avg_latency_ms)}</td><td className="text-right tabular-nums">{fmtUsd(a.cost_usd)}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
        <div className="space-y-6">
          <Card className="p-6">
            <h2 className="mb-4 flex items-center gap-2 text-lg font-bold text-ink"><Cpu className="size-5 text-brand" /> Models in use</h2>
            <RankBars rows={(s?.models ?? []).map((m) => ({ label: m.model, value: m.runs }))} tone="lime" />
          </Card>
          <Card className="p-6">
            <h2 className="mb-4 flex items-center gap-2 text-lg font-bold text-ink"><ShieldCheck className="size-5 text-brand" /> Guardrail activity</h2>
            <RankBars rows={(s?.top_guardrails ?? []).slice(0, 5).map((g) => ({ label: g.name, value: g.hits }))} tone="amber" />
          </Card>
        </div>
      </section>

      <Card className="p-6">
        <div className="mb-4 flex items-center justify-between"><h2 className="flex items-center gap-2 text-lg font-bold text-ink"><Gauge className="size-5 text-brand" /> Recent runs</h2><Link href="/runs" className="text-sm font-semibold text-brand">All runs</Link></div>
        <ul className="divide-y divide-ink/5">
          {(runs.data?.items ?? []).map((r) => (
            <li key={r.id} className="flex items-center gap-4 py-3">
              <RunBadge status={r.status} />
              <div className="min-w-0 flex-1"><p className="truncate text-sm font-medium text-ink">{r.input}</p><p className="truncate text-xs text-muted">{r.agent_name} · {r.model_label}</p></div>
              <span className="hidden text-xs tabular-nums text-muted sm:block">{fmtMs(r.latency_ms)}</span>
              <span className="text-xs text-muted">{timeAgo(r.created_at)}</span>
            </li>
          ))}
        </ul>
      </Card>
    </div>
  );
}
