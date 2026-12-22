"use client";
import { Bot, Copy, Plus, Search, Sparkles, Trash2, Wrench } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";

import { TemplateIcon } from "@/components/icons";
import { Badge, Button, Card, Chip, Empty, ErrorBox, Field, Input, Modal, PageHeader, Skeleton, Textarea, timeAgo, useUi } from "@/components/ui";
import { api } from "@/lib/api";
import type { Agent } from "@/lib/api";
import { useAsync } from "@/lib/use-async";

export default function AgentsPage() {
  const router = useRouter();
  const { toast, confirm } = useUi();
  const agents = useAsync(api.agents, []);
  const [q, setQ] = useState("");
  const [cat, setCat] = useState("All");
  const [creating, setCreating] = useState(false);

  const cats = useMemo(() => ["All", ...new Set((agents.data ?? []).map((a) => a.category))], [agents.data]);
  const list = (agents.data ?? []).filter((a) => (cat === "All" || a.category === cat) && `${a.name} ${a.description}`.toLowerCase().includes(q.toLowerCase()));

  async function dup(a: Agent) { try { const n = await api.duplicateAgent(a.id); toast(`Copied as ${n.name}.`); router.push(`/agents/${n.id}`); } catch (e) { toast((e as Error).message, "err"); } }
  async function del(a: Agent) {
    if (!(await confirm({ title: `Delete ${a.name}?`, body: "Its versions, evaluations and conversations are removed too. Past runs are kept for reporting.", confirmLabel: "Delete", danger: true }))) return;
    try { await api.deleteAgent(a.id); toast("Agent deleted."); agents.reload(); } catch (e) { toast((e as Error).message, "err"); }
  }

  return (
    <div>
      <PageHeader eyebrow="Build" title="Agents" subtitle="Each agent is a model, instructions, tools, guardrails and knowledge, packaged so you can test it, version it and export it."
        actions={<><Link href="/templates"><Button variant="outline" icon={<Sparkles className="size-4" />}>From a template</Button></Link><Button icon={<Plus className="size-4" />} onClick={() => setCreating(true)}>New agent</Button></>} />
      <div className="mb-6 flex flex-wrap items-center gap-3">
        <div className="relative min-w-60 flex-1"><Search className="pointer-events-none absolute left-3.5 top-3 size-4 text-muted" /><Input aria-label="Search agents" className="pl-10" placeholder="Search agents" value={q} onChange={(e) => setQ(e.target.value)} /></div>
        <div className="flex flex-wrap gap-2">{cats.map((c) => <Chip key={c} active={cat === c} onClick={() => setCat(c)}>{c}</Chip>)}</div>
      </div>
      {agents.error && <ErrorBox message={agents.error} onRetry={agents.reload} />}
      {agents.loading ? <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-52" />)}</div> : !list.length ? (
        <Empty icon={<Bot className="size-6" />} title={agents.data?.length ? "No agents match" : "No agents yet"} hint="Start from a template, or build one from scratch." action={<Button icon={<Plus className="size-4" />} onClick={() => setCreating(true)}>New agent</Button>} />
      ) : (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {list.map((a) => (
            <Card key={a.id} className="flex flex-col p-5 transition hover:shadow-md">
              <Link href={`/agents/${a.id}`} className="flex-1">
                <div className="flex items-start gap-3">
                  <span className="grid size-11 shrink-0 place-items-center rounded-xl bg-brand/10 text-brand"><TemplateIcon name={a.icon} className="size-5" /></span>
                  <div className="min-w-0"><h3 className="truncate font-bold text-ink">{a.name}</h3><p className="text-xs text-muted">{a.category}</p></div>
                </div>
                <p className="mt-3 line-clamp-3 text-sm text-muted">{a.description || "No description yet."}</p>
              </Link>
              <div className="mt-4 flex flex-wrap items-center gap-2">
                <Badge tone={a.status === "published" ? "green" : "gray"}>{a.status === "published" ? `Published v${a.published_version}` : "Draft"}</Badge>
                {a.has_unpublished_changes && a.status === "published" && <Badge tone="amber">Unpublished changes</Badge>}
                <Badge><Wrench className="size-3" /> {a.tools.length}</Badge>
              </div>
              <p className="mt-2 truncate text-xs text-muted">{a.model_name ? `${a.model_name}${a.provider_label ? ` · ${a.provider_label}` : ""}` : "Uses the default model"} · edited {timeAgo(a.updated_at)}</p>
              <div className="mt-4 flex gap-2 border-t border-ink/5 pt-4">
                <Link href={`/agents/${a.id}`} className="flex-1"><Button size="sm" className="w-full">Open</Button></Link>
                <Button size="sm" variant="outline" aria-label={`Duplicate ${a.name}`} onClick={() => dup(a)}><Copy className="size-3.5" /></Button>
                <Button size="sm" variant="danger" aria-label={`Delete ${a.name}`} onClick={() => del(a)}><Trash2 className="size-3.5" /></Button>
              </div>
            </Card>
          ))}
        </div>
      )}
      {creating && <NewAgent onClose={() => setCreating(false)} onDone={(a) => router.push(`/agents/${a.id}`)} />}
    </div>
  );
}

function NewAgent({ onClose, onDone }: { onClose: () => void; onDone: (a: Agent) => void }) {
  const [name, setName] = useState(""), [desc, setDesc] = useState(""), [err, setErr] = useState(""), [busy, setBusy] = useState(false);
  async function go() { setBusy(true); setErr(""); try { onDone(await api.createAgent({ name: name.trim(), description: desc.trim() })); } catch (e) { setErr((e as Error).message); setBusy(false); } }
  return (
    <Modal open onClose={onClose} title="New agent" subtitle="Give it a name. You will choose its model, tools and guardrails next." footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><Button loading={busy} disabled={!name.trim()} onClick={go}>Create agent</Button></>}>
      <div className="space-y-4">{err && <ErrorBox message={err} />}
        <Field label="Name" required>{(id) => <Input id={id} value={name} onChange={(e) => setName(e.target.value)} placeholder="Berth planning assistant" />}</Field>
        <Field label="What does it do?">{(id) => <Textarea id={id} rows={3} value={desc} onChange={(e) => setDesc(e.target.value)} />}</Field></div>
    </Modal>
  );
}
