"use client";
import { Database } from "lucide-react";
import { useState } from "react";

import { Badge, Button, Card, ErrorBox, Input, Notice, PageHeader, Skeleton, cx, fmtNum } from "@/components/ui";
import { api } from "@/lib/api";
import { useAsync } from "@/lib/use-async";

const PAGE = 25;
const cell = (v: unknown) => (v == null ? "–" : typeof v === "object" ? JSON.stringify(v) : String(v));

export default function DataPage() {
  const tables = useAsync(api.dataTables, []);
  const [table, setTable] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const [page, setPage] = useState(0);
  const name = table ?? tables.data?.[0]?.name ?? null;
  const rows = useAsync(() => (name ? api.dataRows(name, { q, limit: PAGE, offset: page * PAGE }) : Promise.resolve(null)), [name, q, page]);

  return (
    <div>
      <PageHeader eyebrow="Operate" title="Data explorer" subtitle="Browse the operational register your agents read from: ports, berths, vessels, voyages, bookings, inspections, tariffs and more." />
      <div className="mb-6"><Notice icon={<Database className="mt-0.5 size-4 shrink-0" />}>This data lives in the studio&apos;s PostgreSQL database, next to your agents, runs and settings. Agent tools query it directly.</Notice></div>
      {tables.error && <ErrorBox message={tables.error} onRetry={tables.reload} />}
      <div className="grid gap-6 lg:grid-cols-[240px_1fr]">
        <nav aria-label="Tables" className="space-y-1.5">
          {tables.loading ? <Skeleton className="h-64" /> : tables.data?.map((t) => (
            <button key={t.name} onClick={() => { setTable(t.name); setPage(0); setQ(""); }} aria-pressed={t.name === name} className={cx("flex w-full items-center justify-between rounded-xl px-3.5 py-2.5 text-sm transition", t.name === name ? "bg-brand text-white" : "bg-white text-ink hover:bg-brand/5")}>
              <span className="font-medium">{t.name.replace(/_/g, " ")}</span><span className={cx("text-xs tabular-nums", t.name === name ? "text-white/80" : "text-muted")}>{fmtNum(t.rows)}</span>
            </button>
          ))}
        </nav>
        <Card className="min-w-0 overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-ink/5 p-4">
            <div className="flex items-center gap-2"><h2 className="font-bold text-ink">{name?.replace(/_/g, " ")}</h2>{rows.data && <Badge>{rows.data.total.toLocaleString()} rows</Badge>}</div>
            <Input aria-label="Filter rows" className="max-w-64" placeholder="Filter rows" value={q} onChange={(e) => { setQ(e.target.value); setPage(0); }} />
          </div>
          {rows.error && <div className="p-4"><ErrorBox message={rows.error} /></div>}
          {rows.loading && !rows.data ? <Skeleton className="m-4 h-72" /> : rows.data && (<>
            <div className="max-h-[560px] overflow-auto"><table className="w-full text-xs">
              <thead className="sticky top-0 bg-mist text-left uppercase tracking-wide text-muted"><tr>{rows.data.columns.map((c) => <th key={c} className="whitespace-nowrap px-3 py-2.5 font-semibold">{c.replace(/_/g, " ")}</th>)}</tr></thead>
              <tbody className="divide-y divide-ink/5">{rows.data.rows.map((r, i) => <tr key={i} className="hover:bg-brand/5">{rows.data!.columns.map((c) => <td key={c} className="max-w-56 truncate whitespace-nowrap px-3 py-2 text-text" title={cell(r[c])}>{cell(r[c])}</td>)}</tr>)}</tbody>
            </table></div>
            <div className="flex items-center justify-between border-t border-ink/5 px-4 py-3 text-sm text-muted">
              <span>{rows.data.total ? `${page * PAGE + 1}–${Math.min(rows.data.total, (page + 1) * PAGE)} of ${rows.data.total.toLocaleString()}` : "No rows"}</span>
              <div className="flex gap-2"><Button size="sm" variant="outline" disabled={page === 0} onClick={() => setPage(page - 1)}>Previous</Button><Button size="sm" variant="outline" disabled={(page + 1) * PAGE >= rows.data.total} onClick={() => setPage(page + 1)}>Next</Button></div>
            </div>
          </>)}
        </Card>
      </div>
    </div>
  );
}
