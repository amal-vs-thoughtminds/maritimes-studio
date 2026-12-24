"use client";
import { Activity, Search, ShieldAlert, Wrench } from "lucide-react";
import { useState } from "react";

import { Markdown } from "@/components/markdown";
import { Badge, Button, Card, Chip, Drawer, Empty, ErrorBox, Input, Json, PageHeader, RunBadge, Select, Skeleton, fmtMs, fmtNum, fmtUsd, timeAgo } from "@/components/ui";
import { api } from "@/lib/api";
import type { Run, TraceStep } from "@/lib/api";
import { useAsync } from "@/lib/use-async";

const PAGE = 25;

export default function RunsPage() {
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const [agent, setAgent] = useState("");
  const [page, setPage] = useState(0);
  const [open, setOpen] = useState<string | null>(null);
  const agents = useAsync(api.agents, []);
  const runs = useAsync(() => api.runs({ q, status, agent_id: agent, limit: PAGE, offset: page * PAGE }), [q, status, agent, page]);
  const total = runs.data?.total ?? 0;

  return (
    <div>
      <PageHeader eyebrow="Operate" title="Runs" subtitle="Every conversation turn, with the tools it called, the guardrails that fired, tokens, cost and latency." />
      <div className="mb-5 flex flex-wrap items-center gap-3">
        <div className="relative min-w-60 flex-1"><Search className="pointer-events-none absolute left-3.5 top-3 size-4 text-muted" /><Input aria-label="Search runs" className="pl-10" placeholder="Search questions and answers" value={q} onChange={(e) => { setQ(e.target.value); setPage(0); }} /></div>
        <Select aria-label="Agent" className="max-w-52" value={agent} onChange={(e) => { setAgent(e.target.value); setPage(0); }}><option value="">All agents</option>{agents.data?.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</Select>
        <div className="flex gap-2">{[["", "All"], ["success", "Completed"], ["blocked", "Blocked"], ["error", "Errors"]].map(([v, l]) => <Chip key={v} active={status === v} onClick={() => { setStatus(v); setPage(0); }}>{l}</Chip>)}</div>
      </div>
      {runs.error && <ErrorBox message={runs.error} onRetry={runs.reload} />}
      {runs.loading && !runs.data ? <Skeleton className="h-96" /> : !runs.data?.items.length ? <Empty icon={<Activity className="size-6" />} title="No runs match" hint="Chat with an agent in its Playground and the run appears here." /> : (
        <Card className="overflow-hidden">
          <div className="overflow-x-auto"><table className="w-full text-sm">
            <thead className="bg-mist text-left text-xs uppercase tracking-wide text-muted"><tr><th className="px-5 py-3 font-semibold">Question</th><th className="px-3 py-3 font-semibold">Agent</th><th className="px-3 py-3 font-semibold">Model</th><th className="px-3 py-3 text-right font-semibold">Tools</th><th className="px-3 py-3 text-right font-semibold">Tokens</th><th className="px-3 py-3 text-right font-semibold">Cost</th><th className="px-3 py-3 text-right font-semibold">Latency</th><th className="px-5 py-3 font-semibold">Status</th></tr></thead>
            <tbody className="divide-y divide-ink/5">{runs.data.items.map((r) => (
              <tr key={r.id} tabIndex={0} onClick={() => setOpen(r.id)} onKeyDown={(e) => e.key === "Enter" && setOpen(r.id)} className="cursor-pointer hover:bg-brand/5 focus-visible:bg-brand/5">
                <td className="max-w-xs px-5 py-3"><p className="truncate font-medium text-ink">{r.input}</p><p className="text-xs text-muted">{timeAgo(r.created_at)}</p></td>
                <td className="px-3 py-3">{r.agent_name}</td><td className="px-3 py-3 text-xs text-muted">{r.model_label}</td>
                <td className="px-3 py-3 text-right tabular-nums">{r.tool_count}</td><td className="px-3 py-3 text-right tabular-nums">{fmtNum(r.input_tokens + r.output_tokens)}</td>
                <td className="px-3 py-3 text-right tabular-nums">{fmtUsd(r.cost_usd)}</td><td className="px-3 py-3 text-right tabular-nums">{fmtMs(r.latency_ms)}</td><td className="px-5 py-3"><RunBadge status={r.status} /></td>
              </tr>))}</tbody>
          </table></div>
          <div className="flex items-center justify-between border-t border-ink/5 px-5 py-3 text-sm text-muted">
            <span>{page * PAGE + 1}–{Math.min(total, (page + 1) * PAGE)} of {total}</span>
            <div className="flex gap-2"><Button size="sm" variant="outline" disabled={page === 0} onClick={() => setPage(page - 1)}>Previous</Button><Button size="sm" variant="outline" disabled={(page + 1) * PAGE >= total} onClick={() => setPage(page + 1)}>Next</Button></div>
          </div>
        </Card>
      )}
      <Drawer open={!!open} onClose={() => setOpen(null)} title="Run details">{open && <RunDetail id={open} />}</Drawer>
    </div>
  );
}

function Step({ s }: { s: TraceStep }) {
  if (s.type === "tool_call" || s.type === "tool") return (
    <li className="rounded-xl border border-ink/10 bg-white p-4"><p className="flex items-center gap-2 text-sm font-semibold text-navy"><Wrench className="size-4" /> {s.name}</p>{s.args && <Json value={s.args} className="mt-2 max-h-40" />}{s.result !== undefined && <><p className="mt-3 text-xs font-semibold text-muted">Result</p><Json value={s.result} className="mt-1 max-h-48" /></>}</li>
  );
  if (s.type === "guardrail") return <li className="flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900"><ShieldAlert className="mt-0.5 size-4 shrink-0" /><span><b>{String(s.name)}</b> · {String(s.stage ?? "")} · {String(s.action ?? "")}</span></li>;
  return null;
}

function RunDetail({ id }: { id: string }) {
  const r = useAsync(() => api.run(id), [id]);
  if (r.error) return <ErrorBox message={r.error} />;
  if (!r.data) return <Skeleton className="h-64" />;
  const d: Run & { trace: TraceStep[] } = r.data;
  const results = new Map(d.trace.filter((s) => s.type === "tool_result").map((s) => [s.id, s.result]));
  const steps = d.trace.filter((s) => ["tool_call", "tool", "guardrail"].includes(s.type)).map((s) => (s.type === "tool_call" && results.has(s.id) ? { ...s, result: results.get(s.id) } : s));
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-2"><RunBadge status={d.status} /><Badge tone="blue">{d.model_label}</Badge><Badge>{fmtMs(d.latency_ms)}</Badge><Badge>{fmtNum(d.input_tokens)} in · {fmtNum(d.output_tokens)} out</Badge><Badge>{fmtUsd(d.cost_usd)}</Badge></div>
      <section><h3 className="mb-2 text-sm font-bold uppercase tracking-wide text-muted">Question</h3><div className="whitespace-pre-wrap rounded-2xl bg-brand p-4 text-sm text-white">{d.input}</div></section>
      {steps.length > 0 && <section><h3 className="mb-2 text-sm font-bold uppercase tracking-wide text-muted">What the agent did</h3><ol className="space-y-3">{steps.map((s, i) => <Step key={i} s={s} />)}</ol></section>}
      <section><h3 className="mb-2 text-sm font-bold uppercase tracking-wide text-muted">Answer</h3>{d.error ? <ErrorBox message={d.error} /> : <div className="rounded-2xl bg-white p-4 text-sm leading-relaxed"><Markdown text={d.output} /></div>}</section>
    </div>
  );
}
