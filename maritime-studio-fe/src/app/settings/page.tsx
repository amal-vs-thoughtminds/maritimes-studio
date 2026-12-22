"use client";
import { CheckCircle2, Cpu, Database, Lock, Server } from "lucide-react";
import Link from "next/link";

import { Badge, Button, Card, ErrorBox, Notice, PageHeader, Skeleton, fmtNum } from "@/components/ui";
import { API, api } from "@/lib/api";
import { useAsync } from "@/lib/use-async";

export default function SettingsPage() {
  const s = useAsync(api.system, []);
  const d = s.data;
  return (
    <div className="max-w-4xl">
      <PageHeader eyebrow="Operate" title="Settings" subtitle="How this studio is running: where your data lives, what is protected, and the limits agents work within." />
      {s.error && <ErrorBox message={s.error} onRetry={s.reload} />}
      {!d ? <Skeleton className="h-96" /> : (
        <div className="space-y-6">
          <Card className="p-6">
            <div className="mb-4 flex items-center justify-between"><h2 className="flex items-center gap-2 text-lg font-bold text-ink"><Database className="size-5 text-brand" /> Database</h2><Badge tone={d.database.connected ? "green" : "red"}><CheckCircle2 className="size-3" /> {d.database.connected ? "Connected" : "Unavailable"}</Badge></div>
            <dl className="grid gap-4 sm:grid-cols-2">{[["Engine", d.database.engine], ["Version", d.database.version], ["Database", d.database.database], ["Host", d.database.host], ["Tables", String(d.database.tables)]].map(([k, v]) => <div key={k}><dt className="text-xs font-semibold uppercase tracking-wide text-muted">{k}</dt><dd className="mt-0.5 break-all font-semibold text-ink">{v}</dd></div>)}</dl>
            <p className="mt-4 text-sm text-muted">Agents, versions, evaluations, runs, knowledge and provider settings are all stored here.</p>
          </Card>
          <Card className="p-6">
            <h2 className="mb-4 flex items-center gap-2 text-lg font-bold text-ink"><Server className="size-5 text-brand" /> Operational register</h2>
            <div className="grid grid-cols-2 gap-4 sm:grid-cols-3">{Object.entries(d.operations_data).map(([k, v]) => <div key={k} className="rounded-xl bg-mist p-4"><p className="text-2xl font-bold tabular-nums text-ink">{fmtNum(v)}</p><p className="text-xs capitalize text-muted">{k.replace(/_/g, " ")}</p></div>)}</div>
            <Link href="/data" className="mt-4 inline-block text-sm font-semibold text-brand">Open the data explorer</Link>
          </Card>
          <Card className="p-6">
            <h2 className="mb-4 flex items-center gap-2 text-lg font-bold text-ink"><Lock className="size-5 text-brand" /> Security</h2>
            <ul className="space-y-3 text-sm">
              <li className="flex items-center justify-between"><span>Provider keys and tool secrets are encrypted at rest</span><Badge tone={d.security.secrets_encrypted ? "green" : "red"}>{d.security.secrets_encrypted ? "On" : "Off"}</Badge></li>
              <li className="flex items-center justify-between"><span>Tools may call private network addresses</span><Badge tone={d.security.private_tool_hosts ? "amber" : "green"}>{d.security.private_tool_hosts ? "Allowed" : "Blocked"}</Badge></li>
              <li className="flex items-start justify-between gap-4"><span>Allowed browser origins</span><span className="text-right font-mono text-xs text-muted">{d.security.cors_origins.join(", ")}</span></li>
            </ul>
            <p className="mt-4 text-xs text-muted">Keys are never shown after saving and are never included in an exported agent.</p>
          </Card>
          <Card className="p-6">
            <h2 className="mb-4 flex items-center gap-2 text-lg font-bold text-ink"><Cpu className="size-5 text-brand" /> Agent limits</h2>
            <dl className="grid gap-4 sm:grid-cols-3"><div><dt className="text-xs font-semibold uppercase tracking-wide text-muted">Tool rounds per turn</dt><dd className="font-bold text-ink">{d.limits.max_tool_rounds}</dd></div><div><dt className="text-xs font-semibold uppercase tracking-wide text-muted">Model timeout</dt><dd className="font-bold text-ink">{d.limits.llm_timeout_s} s</dd></div><div><dt className="text-xs font-semibold uppercase tracking-wide text-muted">Provider types</dt><dd className="font-bold text-ink">{d.providers_supported}</dd></div></dl>
          </Card>
          <Notice>Model providers are managed on the <Link href="/models" className="font-semibold underline">Models page</Link>. This studio talks to its API at <span className="font-mono">{API}</span>. <Link href="/models"><Button size="sm" variant="outline" className="ml-2">Manage models</Button></Link></Notice>
        </div>
      )}
    </div>
  );
}
