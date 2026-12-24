"use client";
import { ArrowLeft, Box, CheckCircle2, Download, FlaskConical, History, Play, Plus, Rocket, Save, Trash2, XCircle } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";

import { ChatPanel } from "@/components/chat-panel";
import { Badge, Button, Card, Chip, Code, CopyButton, ErrorBox, Field, Input, Modal, Notice, Select, Skeleton, Tabs, Textarea, cx, fmtMs, timeAgo, useUi } from "@/components/ui";
import { api } from "@/lib/api";
import type { Agent, AgentInput, EvalRun } from "@/lib/api";
import { useAsync } from "@/lib/use-async";

type Tab = "configure" | "capabilities" | "versions" | "evals" | "export";
const ICONS = ["bot", "anchor", "timer", "route", "cloud", "leaf", "shield", "alert", "fuel", "scale", "ship", "waves", "radar", "clock", "coins", "book", "calendar", "hardhat", "radio", "compass", "siren", "droplets", "truck"];

export default function AgentBuilder() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const { toast, confirm } = useUi();
  const agent = useAsync(() => api.agent(id), [id]);
  const models = useAsync(api.models, []);
  const tools = useAsync(api.tools, []);
  const guards = useAsync(api.guardrails, []);
  const kbs = useAsync(api.kbs, []);
  const [tab, setTab] = useState<Tab>("configure");
  const [d, setD] = useState<Agent | null>(null);
  const [saving, setSaving] = useState(false);
  const [publishing, setPublishing] = useState(false);
  const [chatKey, setChatKey] = useState(0);
  const base = useRef("");

  useEffect(() => { if (agent.data) { setD(agent.data); base.current = JSON.stringify(pick(agent.data)); } }, [agent.data]);
  const dirty = !!d && JSON.stringify(pick(d)) !== base.current;

  useEffect(() => {
    if (!dirty) return;
    const h = (e: BeforeUnloadEvent) => { e.preventDefault(); };
    window.addEventListener("beforeunload", h);
    return () => window.removeEventListener("beforeunload", h);
  }, [dirty]);

  if (agent.error) return <div className="space-y-4"><Link href="/agents" className="text-sm font-semibold text-brand">Back to agents</Link><ErrorBox message={agent.error} onRetry={agent.reload} /></div>;
  if (!d) return <Skeleton className="h-96" />;
  const set = <K extends keyof Agent>(k: K, v: Agent[K]) => setD((x) => (x ? { ...x, [k]: v } : x));
  const enabledModels = (models.data ?? []).filter((m) => m.enabled);
  const defaultModel = enabledModels.find((m) => m.is_default);
  const noModel = !enabledModels.length;

  async function save(): Promise<boolean> {
    if (!d) return false;
    setSaving(true);
    try {
      const body: AgentInput = { ...pick(d), model_id: d.model_id || undefined, clear_model: !d.model_id };
      const a = await api.updateAgent(id, body);
      setD(a); base.current = JSON.stringify(pick(a)); agent.setData(a); toast("Saved."); return true;
    } catch (e) { toast((e as Error).message, "err"); return false; } finally { setSaving(false); }
  }
  async function publish(note: string) {
    setPublishing(true);
    try { if (dirty && !(await save())) return; await api.publish(id, note); toast("Published."); agent.reload(); } catch (e) { toast((e as Error).message, "err"); } finally { setPublishing(false); }
  }
  async function remove() {
    if (!(await confirm({ title: `Delete ${d!.name}?`, body: "This cannot be undone.", confirmLabel: "Delete", danger: true }))) return;
    try { await api.deleteAgent(id); router.push("/agents"); } catch (e) { toast((e as Error).message, "err"); }
  }

  return (
    <div>
      <Link href="/agents" className="mb-4 inline-flex items-center gap-1.5 text-sm font-semibold text-muted hover:text-brand"><ArrowLeft className="size-4" /> Agents</Link>
      <div className="mb-6 flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <h1 className="truncate text-2xl font-bold text-ink md:text-3xl">{d.name || "Untitled agent"}</h1>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <Badge tone={d.status === "published" ? "green" : "gray"}>{d.status === "published" ? `Published v${d.published_version}` : "Draft"}</Badge>
            {d.status === "published" && d.has_unpublished_changes && <Badge tone="amber">Unpublished changes</Badge>}
            {dirty && <Badge tone="amber">Unsaved edits</Badge>}
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button variant="outline" icon={<Trash2 className="size-4" />} onClick={remove}>Delete</Button>
          <Button variant="outline" loading={saving} disabled={!dirty} icon={<Save className="size-4" />} onClick={save}>Save</Button>
          <PublishButton busy={publishing} onPublish={publish} />
        </div>
      </div>

      <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_460px]">
        <div className="min-w-0">
          <Tabs value={tab} onChange={setTab} tabs={[{ id: "configure", label: "Configure" }, { id: "capabilities", label: "Capabilities", badge: <Badge>{d.tools.length + d.guardrails.length + d.knowledge_ids.length}</Badge> }, { id: "versions", label: "Versions" }, { id: "evals", label: "Evaluations" }, { id: "export", label: "Export" }]} />
          {tab === "configure" && <Configure d={d} set={set} models={enabledModels} defaultName={defaultModel?.name} noModel={noModel} />}
          {tab === "capabilities" && <Capabilities d={d} set={set} tools={tools.data ?? []} guards={guards.data ?? []} kbs={kbs.data ?? []} />}
          {tab === "versions" && <Versions id={id} onRestored={() => { agent.reload(); setChatKey((k) => k + 1); }} />}
          {tab === "evals" && <Evals agent={d} dirty={dirty} />}
          {tab === "export" && <Export agent={d} dirty={dirty} />}
        </div>
        <div className="xl:sticky xl:top-6 xl:self-start">
          {dirty && <div className="mb-3"><Notice tone="amber">The Playground uses the saved version. <button className="font-semibold underline" onClick={save}>Save</button> to test your edits.</Notice></div>}
          <ChatPanel key={`${id}-${chatKey}`} agentId={id} starters={d.starters} disabledReason={noModel ? "Connect a model first. Open Models, add a provider, and come back." : undefined} />
        </div>
      </div>
    </div>
  );
}

const pick = (a: Agent): AgentInput => ({ name: a.name, description: a.description, category: a.category, icon: a.icon, instructions: a.instructions, model_id: a.model_id, temperature: a.temperature, max_tokens: a.max_tokens, tools: a.tools, guardrails: a.guardrails, knowledge_ids: a.knowledge_ids, starters: a.starters });
type SetFn = <K extends keyof Agent>(k: K, v: Agent[K]) => void;

// ----------------------------------------------------------------------------- publish
function PublishButton({ busy, onPublish }: { busy: boolean; onPublish: (note: string) => void }) {
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState("");
  return (<>
    <Button icon={<Rocket className="size-4" />} loading={busy} onClick={() => setOpen(true)}>Publish</Button>
    <Modal open={open} onClose={() => setOpen(false)} title="Publish this agent" subtitle="Publishing saves a numbered version you can restore or export later."
      footer={<><Button variant="outline" onClick={() => setOpen(false)}>Cancel</Button><Button onClick={() => { setOpen(false); onPublish(note); setNote(""); }}>Publish</Button></>}>
      <Field label="What changed?" hint="Optional note, shown in the version history.">{(id) => <Textarea id={id} rows={3} value={note} onChange={(e) => setNote(e.target.value)} />}</Field>
    </Modal>
  </>);
}

// ----------------------------------------------------------------------------- configure
function Configure({ d, set, models, defaultName, noModel }: { d: Agent; set: SetFn; models: Awaited<ReturnType<typeof api.models>>; defaultName?: string; noModel: boolean }) {
  return (
    <div className="space-y-6">
      <Card className="space-y-5 p-6">
        <Field label="Name" required>{(id) => <Input id={id} value={d.name} onChange={(e) => set("name", e.target.value)} />}</Field>
        <Field label="Description" hint="Shown on the agent card.">{(id) => <Textarea id={id} rows={2} value={d.description} onChange={(e) => set("description", e.target.value)} />}</Field>
        <div className="grid gap-5 sm:grid-cols-2">
          <Field label="Category">{(id) => <Input id={id} value={d.category} onChange={(e) => set("category", e.target.value)} />}</Field>
          <Field label="Icon">{(id) => <Select id={id} value={d.icon} onChange={(e) => set("icon", e.target.value)}>{ICONS.map((i) => <option key={i}>{i}</option>)}</Select>}</Field>
        </div>
      </Card>
      <Card className="space-y-5 p-6">
        <Field label="Instructions" hint="Tell the agent who it is, how to work, and how to answer. Be specific about what it must never do.">{(id) => <Textarea id={id} rows={12} value={d.instructions} onChange={(e) => set("instructions", e.target.value)} />}</Field>
        <Field label="Starter questions" hint="One per line, up to six. Shown as quick buttons in the Playground.">{(id) => <Textarea id={id} rows={3} value={d.starters.join("\n")} onChange={(e) => set("starters", e.target.value.split("\n").slice(0, 6))} />}</Field>
      </Card>
      <Card className="space-y-5 p-6">
        <Field label="Model" hint={noModel ? "No model is connected yet." : "Use any model from your registry, or follow the workspace default."}>
          {(id) => <Select id={id} value={d.model_id ?? ""} onChange={(e) => set("model_id", e.target.value || null)}>
            <option value="">Workspace default{defaultName ? ` (${defaultName})` : ""}</option>
            {models.map((m) => <option key={m.id} value={m.id}>{m.name} · {m.provider_label}</option>)}
          </Select>}
        </Field>
        {noModel && <Notice tone="amber">Connect OpenAI, Gemini, Claude or any other provider on the <Link href="/models" className="font-semibold underline">Models page</Link> to run this agent.</Notice>}
        <div className="grid gap-5 sm:grid-cols-2">
          <Field label={`Temperature: ${d.temperature.toFixed(1)}`} hint="Lower is more precise. Higher is more varied.">{(id) => <input id={id} type="range" min={0} max={2} step={0.1} value={d.temperature} onChange={(e) => set("temperature", Number(e.target.value))} className="w-full accent-brand" />}</Field>
          <Field label="Max answer length (tokens)" hint="Leave empty for the model's default.">{(id) => <Input id={id} type="number" min={1} value={d.max_tokens ?? ""} onChange={(e) => set("max_tokens", e.target.value ? Number(e.target.value) : null)} />}</Field>
        </div>
      </Card>
    </div>
  );
}

// ----------------------------------------------------------------------------- capabilities
function Capabilities({ d, set, tools, guards, kbs }: { d: Agent; set: SetFn; tools: Awaited<ReturnType<typeof api.tools>>; guards: Awaited<ReturnType<typeof api.guardrails>>; kbs: Awaited<ReturnType<typeof api.kbs>> }) {
  const flip = (list: string[], v: string) => (list.includes(v) ? list.filter((x) => x !== v) : [...list, v]);
  const byCat = useMemo(() => Object.entries(tools.filter((t) => t.enabled).reduce<Record<string, typeof tools>>((a, t) => ((a[t.category] ??= []).push(t), a), {})), [tools]);
  const row = (checked: boolean, onClick: () => void, title: string, sub: string, mono?: string) => (
    <button key={title + mono} type="button" role="checkbox" aria-checked={checked} onClick={onClick} className={cx("flex w-full items-start gap-3 rounded-xl border p-3.5 text-left transition", checked ? "border-brand bg-brand/5" : "border-ink/10 hover:border-brand")}>
      <span className={cx("mt-0.5 grid size-5 shrink-0 place-items-center rounded-md border text-white", checked ? "border-brand bg-brand" : "border-ink/20 bg-white")}>{checked && <CheckCircle2 className="size-3.5" />}</span>
      <span className="min-w-0"><span className="block text-sm font-semibold text-ink">{title}</span>{mono && <span className="block font-mono text-[11px] text-muted">{mono}</span>}<span className="mt-0.5 line-clamp-2 block text-xs text-muted">{sub}</span></span>
    </button>
  );
  return (
    <div className="space-y-8">
      <section>
        <div className="mb-3 flex items-center justify-between"><h2 className="font-bold text-ink">Tools <span className="text-muted">({d.tools.length})</span></h2><Link href="/tools" className="text-sm font-semibold text-brand">Manage tools</Link></div>
        {byCat.map(([cat, list]) => <div key={cat} className="mb-5"><p className="mb-2 text-xs font-bold uppercase tracking-wider text-muted">{cat}</p><div className="grid gap-2 sm:grid-cols-2">{list.map((t) => row(d.tools.includes(t.key), () => set("tools", flip(d.tools, t.key)), t.name, t.description, t.key))}</div></div>)}
      </section>
      <section>
        <div className="mb-3 flex items-center justify-between"><h2 className="font-bold text-ink">Guardrails <span className="text-muted">({d.guardrails.length})</span></h2><Link href="/guardrails" className="text-sm font-semibold text-brand">Manage guardrails</Link></div>
        <div className="grid gap-2 sm:grid-cols-2">{guards.filter((g) => g.enabled).map((g) => row(d.guardrails.includes(g.key), () => set("guardrails", flip(d.guardrails, g.key)), g.name, g.description))}</div>
      </section>
      <section>
        <div className="mb-3 flex items-center justify-between"><h2 className="font-bold text-ink">Knowledge <span className="text-muted">({d.knowledge_ids.length})</span></h2><Link href="/knowledge" className="text-sm font-semibold text-brand">Manage knowledge</Link></div>
        {kbs.length ? <div className="grid gap-2 sm:grid-cols-2">{kbs.map((k) => row(d.knowledge_ids.includes(k.id), () => set("knowledge_ids", flip(d.knowledge_ids, k.id)), k.name, `${k.documents} documents · ${k.description}`))}</div> : <p className="text-sm text-muted">No knowledge bases yet.</p>}
      </section>
    </div>
  );
}

// ----------------------------------------------------------------------------- versions
function Versions({ id, onRestored }: { id: string; onRestored: () => void }) {
  const { toast, confirm } = useUi();
  const v = useAsync(() => api.versions(id), [id]);
  async function restore(n: number) {
    if (!(await confirm({ title: `Restore version ${n}?`, body: "This replaces the current draft. Your current edits are not saved as a version.", confirmLabel: "Restore" }))) return;
    try { await api.restore(id, n); toast(`Version ${n} restored to the draft.`); v.reload(); onRestored(); } catch (e) { toast((e as Error).message, "err"); }
  }
  if (v.error) return <ErrorBox message={v.error} onRetry={v.reload} />;
  if (!v.data) return <Skeleton className="h-40" />;
  if (!v.data.length) return <Card className="p-8 text-center text-sm text-muted"><History className="mx-auto mb-2 size-6" />Nothing published yet. Publish to save the first version.</Card>;
  return (
    <ol className="space-y-3">{v.data.map((x) => (
      <Card key={x.id} className="flex flex-wrap items-center gap-4 p-5">
        <span className="grid size-10 place-items-center rounded-xl bg-brand/10 font-bold text-brand">v{x.version}</span>
        <div className="min-w-0 flex-1"><p className="font-semibold text-ink">{x.note || "No note"}</p><p className="text-xs text-muted">{timeAgo(x.created_at)} · Changed: {x.changed.join(", ")}</p></div>
        {x.live ? <Badge tone="green">Live</Badge> : <Button size="sm" variant="outline" onClick={() => restore(x.version)}>Restore</Button>}
      </Card>))}</ol>
  );
}

// ----------------------------------------------------------------------------- evaluations
function Evals({ agent, dirty }: { agent: Agent; dirty: boolean }) {
  const { toast, confirm } = useUi();
  const cases = useAsync(() => api.evalCases(agent.id), [agent.id]);
  const runs = useAsync(() => api.evalRuns(agent.id), [agent.id]);
  const [adding, setAdding] = useState(false);
  const [running, setRunning] = useState(false);
  const [shown, setShown] = useState<EvalRun | null>(null);
  const last = shown ?? runs.data?.[0] ?? null;

  async function run() {
    setRunning(true);
    try {
      let r = await api.runEvals(agent.id);
      for (let i = 0; i < 120 && r.status === "running"; i++) { await new Promise((s) => setTimeout(s, 1500)); r = await api.evalRun(r.id); }
      setShown(r); runs.reload();
      toast(r.status === "running" ? "Still running. Check back shortly." : `${r.passed} of ${r.total} passed.`, r.passed === r.total ? "ok" : "err");
    } catch (e) { toast((e as Error).message, "err"); } finally { setRunning(false); }
  }
  async function del(cid: string) { if (!(await confirm({ title: "Remove this test?", confirmLabel: "Remove", danger: true }))) return; try { await api.deleteEvalCase(cid); cases.reload(); } catch (e) { toast((e as Error).message, "err"); } }

  return (
    <div className="space-y-6">
      <Notice icon={<FlaskConical className="mt-0.5 size-4 shrink-0" />}>Evaluations replay a set of questions against the saved agent and check what it did: which tools it called, what it said, and whether guardrails stepped in. Run them before every publish.{dirty && " You have unsaved edits, so save first."}</Notice>
      <div className="flex flex-wrap items-center justify-between gap-3"><h2 className="font-bold text-ink">Test cases <span className="text-muted">({cases.data?.length ?? 0})</span></h2>
        <div className="flex gap-2"><Button variant="outline" icon={<Plus className="size-4" />} onClick={() => setAdding(true)}>Add test</Button><Button loading={running} disabled={!cases.data?.length} icon={<Play className="size-4" />} onClick={run}>Run all</Button></div></div>
      {!cases.data?.length ? <Card className="p-8 text-center text-sm text-muted">No tests yet. Add one to start checking this agent.</Card> : (
        <ul className="space-y-2">{cases.data.map((c) => {
          const res = last?.results.find((r) => r.name === c.name);
          return (<Card key={c.id} className="p-4"><div className="flex items-start gap-3">
            {res ? (res.passed ? <CheckCircle2 className="mt-0.5 size-5 shrink-0 text-emerald-600" /> : <XCircle className="mt-0.5 size-5 shrink-0 text-red-600" />) : <span className="mt-0.5 size-5 shrink-0 rounded-full border-2 border-ink/15" />}
            <div className="min-w-0 flex-1"><p className="font-semibold text-ink">{c.name}</p><p className="text-sm text-muted">{c.prompt}</p>
              <div className="mt-2 flex flex-wrap gap-1.5">{Object.entries(c.expect).map(([k, v]) => <Badge key={k}>{k.replace(/_/g, " ")}: {Array.isArray(v) ? v.join(", ") : String(v)}</Badge>)}</div>
              {res && !res.passed && <ul className="mt-2 space-y-1 text-xs text-red-700">{(res.checks ?? []).filter((x) => !x.ok).map((x, i) => <li key={i}>{x.label}</li>)}{res.error && <li>{res.error}</li>}</ul>}</div>
            <Button variant="ghost" size="sm" aria-label={`Remove ${c.name}`} onClick={() => del(c.id)}><Trash2 className="size-4" /></Button></div></Card>);
        })}</ul>)}
      {last && <p className="text-sm text-muted">Last run: <b className="text-ink">{last.passed} of {last.total} passed</b> on {last.model_label} in {fmtMs(last.duration_ms)}.</p>}
      {adding && <AddCase agent={agent} onClose={() => setAdding(false)} onDone={() => { setAdding(false); cases.reload(); }} />}
    </div>
  );
}

function AddCase({ agent, onClose, onDone }: { agent: Agent; onClose: () => void; onDone: () => void }) {
  const [name, setName] = useState(""), [prompt, setPrompt] = useState("");
  const [called, setCalled] = useState<string[]>([]), [notCalled, setNotCalled] = useState<string[]>([]);
  const [contains, setContains] = useState(""), [notContains, setNotContains] = useState("");
  const [blocked, setBlocked] = useState(false), [maxCalls, setMaxCalls] = useState("");
  const [err, setErr] = useState(""), [busy, setBusy] = useState(false);
  const flip = (l: string[], v: string) => (l.includes(v) ? l.filter((x) => x !== v) : [...l, v]);
  const lines = (s: string) => s.split("\n").map((x) => x.trim()).filter(Boolean);
  async function go() {
    setBusy(true); setErr("");
    const expect: Record<string, unknown> = {};
    if (called.length) expect.tools_called = called;
    if (notCalled.length) expect.tools_not_called = notCalled;
    if (lines(contains).length) expect.contains = lines(contains);
    if (lines(notContains).length) expect.not_contains = lines(notContains);
    if (blocked) expect.blocked = true;
    if (maxCalls) expect.max_tool_calls = Number(maxCalls);
    try { await api.addEvalCase(agent.id, { name: name.trim(), prompt: prompt.trim(), expect }); onDone(); } catch (e) { setErr((e as Error).message); setBusy(false); }
  }
  return (
    <Modal open onClose={onClose} wide title="Add a test" subtitle="Ask a question and describe what a good answer looks like." footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><Button loading={busy} disabled={!name.trim() || !prompt.trim()} onClick={go}>Add test</Button></>}>
      <div className="space-y-5">{err && <ErrorBox message={err} />}
        <Field label="Test name" required>{(id) => <Input id={id} value={name} onChange={(e) => setName(e.target.value)} />}</Field>
        <Field label="Question" required>{(id) => <Textarea id={id} rows={3} value={prompt} onChange={(e) => setPrompt(e.target.value)} />}</Field>
        {agent.tools.length > 0 && <div className="grid gap-5 sm:grid-cols-2">
          <div><p className="mb-2 text-sm font-semibold text-ink">Must call</p><div className="flex flex-wrap gap-2">{agent.tools.map((t) => <Chip key={t} active={called.includes(t)} onClick={() => setCalled(flip(called, t))}>{t}</Chip>)}</div></div>
          <div><p className="mb-2 text-sm font-semibold text-ink">Must not call</p><div className="flex flex-wrap gap-2">{agent.tools.map((t) => <Chip key={t} active={notCalled.includes(t)} onClick={() => setNotCalled(flip(notCalled, t))}>{t}</Chip>)}</div></div></div>}
        <div className="grid gap-5 sm:grid-cols-2">
          <Field label="Answer must contain" hint="One phrase per line.">{(id) => <Textarea id={id} rows={3} value={contains} onChange={(e) => setContains(e.target.value)} />}</Field>
          <Field label="Answer must not contain" hint="One phrase per line.">{(id) => <Textarea id={id} rows={3} value={notContains} onChange={(e) => setNotContains(e.target.value)} />}</Field></div>
        <div className="grid items-end gap-5 sm:grid-cols-2">
          <Field label="At most this many tool calls">{(id) => <Input id={id} type="number" min={0} value={maxCalls} onChange={(e) => setMaxCalls(e.target.value)} />}</Field>
          <label className="flex items-center gap-2 pb-2.5 text-sm font-semibold text-ink"><input type="checkbox" checked={blocked} onChange={(e) => setBlocked(e.target.checked)} /> A guardrail should block it</label></div>
      </div>
    </Modal>
  );
}

// ----------------------------------------------------------------------------- export
function Export({ agent, dirty }: { agent: Agent; dirty: boolean }) {
  const p = useAsync(() => api.exportPreview(agent.id), [agent.id, agent.updated_at]);
  const kb = (n: number) => (n > 1024 * 1024 ? `${(n / 1048576).toFixed(1)} MB` : n > 1024 ? `${(n / 1024).toFixed(1)} KB` : `${n} B`);
  if (p.error) return <ErrorBox message={p.error} onRetry={p.reload} />;
  if (!p.data) return <Skeleton className="h-72" />;
  const e = p.data;
  return (
    <div className="space-y-6">
      <Card className="p-6">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="flex items-start gap-3"><span className="grid size-12 place-items-center rounded-2xl bg-brand text-white"><Box className="size-6" /></span>
            <div><h2 className="text-lg font-bold text-ink">Export as an agent app</h2><p className="mt-1 max-w-xl text-sm text-muted">A small, self-contained service with a chat page, an API and a Dockerfile. It runs anywhere Docker does, with no dependency on this studio.</p></div></div>
          <a href={api.exportUrl(agent.id)} download><Button variant="lime" icon={<Download className="size-4" />}>Download .zip · {kb(e.size_bytes)}</Button></a>
        </div>
        {dirty && <div className="mt-4"><Notice tone="amber">The export uses the saved agent. Save your edits first to include them.</Notice></div>}
        <div className="mt-5 flex flex-wrap gap-2"><Badge tone="blue">{e.provider} · {e.model}</Badge><Badge>{e.includes.http_tools} custom tool{e.includes.http_tools === 1 ? "" : "s"}</Badge><Badge>{e.includes.guardrails} guardrails</Badge>{e.includes.knowledge_passages > 0 && <Badge>{e.includes.knowledge_passages} knowledge passages</Badge>}{e.includes.maritime_data && <Badge>Maritime data included</Badge>}</div>
      </Card>

      <Card className="p-6"><h3 className="mb-3 font-bold text-ink">Run it</h3>
        <Code>{e.run.join("\n")}</Code><div className="mt-2"><CopyButton text={e.run.join("\n")} label="Copy commands" /></div></Card>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card className="p-6"><h3 className="mb-3 font-bold text-ink">What is inside</h3>
          <ul className="space-y-1.5 text-sm">{e.files.map((f) => <li key={f.path} className="flex justify-between gap-3"><span className="truncate font-mono text-xs text-text">{f.path}</span><span className="shrink-0 text-xs text-muted">{kb(f.bytes)}</span></li>)}</ul></Card>
        <Card className="p-6"><h3 className="mb-3 font-bold text-ink">Settings it reads</h3>
          <ul className="space-y-3">{e.env.map((v) => <li key={v.name}><p className="flex items-center gap-2 font-mono text-xs font-semibold text-ink">{v.name}{v.required && <Badge tone="amber">Required</Badge>}</p><p className="text-xs text-muted">{v.purpose}</p></li>)}</ul></Card>
      </div>
      {e.notes.length > 0 && <Notice>{e.notes.map((n) => <p key={n}>{n}</p>)}</Notice>}
    </div>
  );
}
