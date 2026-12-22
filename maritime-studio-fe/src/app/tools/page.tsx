"use client";
import { Globe, Library, Pencil, Play, Plus, Search, Terminal, Trash2, Wrench } from "lucide-react";
import { useMemo, useState } from "react";

import { Badge, Button, Card, Chip, Drawer, Empty, ErrorBox, Field, Input, Json, Modal, Notice, PageHeader, Select, Skeleton, Textarea, Toggle, cx, fmtMs, useUi } from "@/components/ui";
import { api } from "@/lib/api";
import type { HttpConfig, Schema, Tool } from "@/lib/api";
import { useAsync } from "@/lib/use-async";

const KIND = { builtin: { label: "Built-in", tone: "navy", icon: Library }, http: { label: "Custom API", tone: "blue", icon: Globe }, knowledge: { label: "Knowledge", tone: "lime", icon: Search } } as const;
const TYPES = ["string", "number", "integer", "boolean"];

export default function ToolsPage() {
  const { toast, confirm } = useUi();
  const tools = useAsync(api.tools, []);
  const [q, setQ] = useState("");
  const [kind, setKind] = useState<string>("all");
  const [editor, setEditor] = useState<Tool | "new" | null>(null);
  const [trying, setTrying] = useState<Tool | null>(null);

  const list = useMemo(() => (tools.data ?? []).filter((t) => (kind === "all" || t.kind === kind) && `${t.name} ${t.key} ${t.description} ${t.category}`.toLowerCase().includes(q.toLowerCase())), [tools.data, q, kind]);
  const groups = useMemo(() => Object.entries(list.reduce<Record<string, Tool[]>>((a, t) => ((a[t.category] ??= []).push(t), a), {})), [list]);

  async function remove(t: Tool) {
    if (!(await confirm({ title: `Delete ${t.name}?`, body: t.agents_using ? `${t.agents_using} agent(s) use this tool and will lose it.` : "This cannot be undone.", confirmLabel: "Delete", danger: true }))) return;
    try { await api.deleteTool(t.id); toast("Tool deleted."); tools.reload(); } catch (e) { toast((e as Error).message, "err"); }
  }
  async function toggle(t: Tool, enabled: boolean) {
    try { await api.updateTool(t.id, { enabled }); tools.reload(); } catch (e) { toast((e as Error).message, "err"); }
  }

  return (
    <div>
      <PageHeader eyebrow="Registry" title="Tools" subtitle="Everything an agent can do. Use the maritime tools that ship with the studio, or connect your own APIs and give them to any agent."
        actions={<Button icon={<Plus className="size-4" />} onClick={() => setEditor("new")}>Add tool</Button>} />
      <div className="mb-6"><Notice icon={<Wrench className="mt-0.5 size-4 shrink-0" />}>Connect any HTTP API as a tool: describe its inputs, point it at a URL, add authentication, and test it before an agent uses it. Paste a cURL command to fill the form for you.</Notice></div>

      <div className="mb-6 flex flex-wrap items-center gap-3">
        <div className="relative min-w-60 flex-1"><Search className="pointer-events-none absolute left-3.5 top-3 size-4 text-muted" /><Input aria-label="Search tools" className="pl-10" placeholder="Search tools" value={q} onChange={(e) => setQ(e.target.value)} /></div>
        <div className="flex gap-2">{[["all", "All"], ["builtin", "Built-in"], ["http", "Custom API"], ["knowledge", "Knowledge"]].map(([k, l]) => <Chip key={k} active={kind === k} onClick={() => setKind(k)}>{l}</Chip>)}</div>
      </div>

      {tools.error && <ErrorBox message={tools.error} onRetry={tools.reload} />}
      {tools.loading ? <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">{[0, 1, 2, 3, 4, 5].map((i) => <Skeleton key={i} className="h-44" />)}</div> : !list.length ? (
        <Empty icon={<Wrench className="size-6" />} title="No tools match" hint="Try a different search, or add your own tool." action={<Button icon={<Plus className="size-4" />} onClick={() => setEditor("new")}>Add tool</Button>} />
      ) : groups.map(([cat, items]) => (
        <section key={cat} className="mb-8">
          <h2 className="mb-3 text-sm font-bold uppercase tracking-wider text-muted">{cat}</h2>
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {items.map((t) => {
              const K = KIND[t.kind], Icon = K.icon;
              return (
                <Card key={t.id} className={cx("flex flex-col p-5", !t.enabled && "opacity-60")}>
                  <div className="flex items-start gap-3">
                    <span className="grid size-10 shrink-0 place-items-center rounded-xl bg-brand/10 text-brand"><Icon className="size-5" /></span>
                    <div className="min-w-0 flex-1"><h3 className="truncate font-bold text-ink">{t.name}</h3><p className="truncate font-mono text-xs text-muted">{t.key}</p></div>
                    {t.kind === "http" && <Toggle checked={t.enabled} onChange={(v) => toggle(t, v)} label={`Enable ${t.name}`} />}
                  </div>
                  <p className="mt-3 line-clamp-3 flex-1 text-sm text-muted">{t.description}</p>
                  <div className="mt-3 flex flex-wrap items-center gap-2"><Badge tone={K.tone as "navy"}>{K.label}</Badge><Badge>{Object.keys(t.parameters?.properties ?? {}).length} inputs</Badge><span className="text-xs text-muted">{t.agents_using} agent{t.agents_using === 1 ? "" : "s"}</span></div>
                  <div className="mt-4 flex gap-2 border-t border-ink/5 pt-4">
                    <Button size="sm" variant="outline" icon={<Play className="size-3.5" />} onClick={() => setTrying(t)}>Try</Button>
                    {t.kind === "http" && <><Button size="sm" variant="outline" icon={<Pencil className="size-3.5" />} onClick={() => setEditor(t)}>Edit</Button><Button size="sm" variant="danger" className="ml-auto" icon={<Trash2 className="size-3.5" />} onClick={() => remove(t)}>Delete</Button></>}
                  </div>
                </Card>
              );
            })}
          </div>
        </section>
      ))}

      {editor && <ToolEditor tool={editor === "new" ? null : editor} onClose={() => setEditor(null)} onDone={(name, created) => { setEditor(null); tools.reload(); toast(created ? `${name} added. Attach it to an agent from the agent's Capabilities tab.` : `${name} saved.`); }} />}
      <Drawer open={!!trying} onClose={() => setTrying(null)} title={trying?.name ?? ""} subtitle={trying && <span className="font-mono">{trying.key}</span>}>{trying && <TryTool tool={trying} />}</Drawer>
    </div>
  );
}

// ----------------------------------------------------------------------------- try a tool
function ArgForm({ schema, values, onChange }: { schema: Schema; values: Record<string, string>; onChange: (k: string, v: string) => void }) {
  const props = Object.entries(schema?.properties ?? {});
  if (!props.length) return <p className="text-sm text-muted">This tool takes no inputs.</p>;
  return (
    <div className="space-y-4">
      {props.map(([name, p]) => (
        <Field key={name} label={name} required={schema.required?.includes(name)} hint={p.description}>
          {(id) => p.enum ? <Select id={id} value={values[name] ?? ""} onChange={(e) => onChange(name, e.target.value)}><option value="">Choose…</option>{p.enum!.map((o) => <option key={o}>{o}</option>)}</Select>
            : p.type === "boolean" ? <Select id={id} value={values[name] ?? ""} onChange={(e) => onChange(name, e.target.value)}><option value="">Not set</option><option value="true">Yes</option><option value="false">No</option></Select>
            : <Input id={id} type={p.type === "number" || p.type === "integer" ? "number" : "text"} step="any" value={values[name] ?? ""} onChange={(e) => onChange(name, e.target.value)} />}
        </Field>
      ))}
    </div>
  );
}
function toArgs(schema: Schema, v: Record<string, string>) {
  const out: Record<string, unknown> = {};
  for (const [k, p] of Object.entries(schema?.properties ?? {})) {
    const raw = v[k];
    if (raw === undefined || raw === "") continue;
    out[k] = p.type === "number" || p.type === "integer" ? Number(raw) : p.type === "boolean" ? raw === "true" : raw;
  }
  return out;
}

function TryTool({ tool }: { tool: Tool }) {
  const [vals, setVals] = useState<Record<string, string>>({});
  const [res, setRes] = useState<{ ok: boolean; result: unknown; latency_ms: number } | null>(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  async function run() {
    setBusy(true); setErr(""); setRes(null);
    try { setRes(await api.testTool(tool.id, toArgs(tool.parameters, vals))); } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  }
  return (
    <div className="space-y-6">
      <p className="text-sm text-muted">{tool.description}</p>
      <Card className="space-y-5 p-5"><ArgForm schema={tool.parameters} values={vals} onChange={(k, v) => setVals((x) => ({ ...x, [k]: v }))} /><Button loading={busy} icon={<Play className="size-4" />} onClick={run}>Run tool</Button></Card>
      {err && <ErrorBox message={err} />}
      {res && <div><div className="mb-2 flex items-center gap-2"><Badge tone={res.ok ? "green" : "red"}>{res.ok ? "Succeeded" : "Failed"}</Badge><span className="text-xs text-muted">{fmtMs(res.latency_ms)}</span></div><Json value={res.result} className="max-h-[420px]" /></div>}
    </div>
  );
}

// ----------------------------------------------------------------------------- editor
type KV = { k: string; v: string };
type PRow = { name: string; type: string; description: string; required: boolean };
type Draft = {
  key: string; name: string; category: string; description: string; params: PRow[];
  method: string; url: string; query: KV[]; headers: KV[]; body_mode: string; body: string;
  auth: { type: string; token: string; token_env: string; header: string; username: string; password: string }; timeout_s: string; response_path: string;
};
const blank: Draft = { key: "", name: "", category: "Custom", description: "", params: [], method: "GET", url: "https://", query: [], headers: [], body_mode: "none", body: "", auth: { type: "none", token: "", token_env: "", header: "", username: "", password: "" }, timeout_s: "15", response_path: "" };
const slug = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").replace(/^(\d)/, "t_$1").slice(0, 60);
const toKV = (o: Record<string, unknown> | undefined): KV[] => Object.entries(o ?? {}).map(([k, v]) => ({ k, v: typeof v === "object" && v && "env" in v ? `env:${(v as { env: string }).env}` : String(v) }));
const fromKV = (rows: KV[]) => Object.fromEntries(rows.filter((r) => r.k.trim()).map((r) => [r.k.trim(), r.v.startsWith("env:") ? { env: r.v.slice(4).trim() } : r.v]));

function fromTool(t: Tool): Draft {
  const c = t.config as unknown as HttpConfig;
  const a = c.auth ?? { type: "none" };
  return {
    key: t.key, name: t.name, category: t.category, description: t.description,
    params: Object.entries(t.parameters.properties ?? {}).map(([name, p]) => ({ name, type: p.type, description: p.description ?? "", required: t.parameters.required?.includes(name) ?? false })),
    method: c.method ?? "GET", url: c.url ?? "", query: toKV(c.query), headers: toKV(c.headers), body_mode: c.body_mode ?? "none", body: c.body && Object.keys(c.body as object).length ? JSON.stringify(c.body, null, 2) : "",
    auth: { type: a.type ?? "none", token: a.token ?? "", token_env: a.token_env ?? "", header: a.header ?? "", username: a.username ?? "", password: a.password ?? "" }, timeout_s: String(c.timeout_s ?? 15), response_path: c.response_path ?? "",
  };
}
function build(d: Draft): { schema: Schema; config: Record<string, unknown> } {
  const schema: Schema = { type: "object", properties: {}, required: d.params.filter((p) => p.required && p.name.trim()).map((p) => p.name.trim()) };
  d.params.filter((p) => p.name.trim()).forEach((p) => { schema.properties[p.name.trim()] = { type: p.type, ...(p.description.trim() && { description: p.description.trim() }) }; });
  let body: unknown = {};
  if (d.body_mode === "template") { try { body = JSON.parse(d.body || "{}"); } catch { throw new Error("The request body template is not valid JSON."); } }
  const auth: Record<string, string> = { type: d.auth.type };
  if (d.auth.type === "bearer" || d.auth.type === "header") { if (d.auth.token) auth.token = d.auth.token; if (d.auth.token_env) auth.token_env = d.auth.token_env; if (d.auth.type === "header" && d.auth.header) auth.header = d.auth.header; }
  if (d.auth.type === "basic") { auth.username = d.auth.username; if (d.auth.password) auth.password = d.auth.password; }
  return { schema, config: { method: d.method, url: d.url.trim(), query: fromKV(d.query), headers: fromKV(d.headers), body_mode: d.body_mode, body, auth, timeout_s: Number(d.timeout_s) || 15, response_path: d.response_path } };
}

function Rows({ rows, onChange, kLabel, vLabel, kPlaceholder, vPlaceholder }: { rows: KV[]; onChange: (r: KV[]) => void; kLabel: string; vLabel: string; kPlaceholder?: string; vPlaceholder?: string }) {
  return (
    <div className="space-y-2">
      {rows.map((r, i) => (
        <div key={i} className="flex gap-2">
          <Input aria-label={kLabel} placeholder={kPlaceholder ?? kLabel} value={r.k} onChange={(e) => onChange(rows.map((x, j) => (j === i ? { ...x, k: e.target.value } : x)))} />
          <Input aria-label={vLabel} placeholder={vPlaceholder ?? vLabel} value={r.v} onChange={(e) => onChange(rows.map((x, j) => (j === i ? { ...x, v: e.target.value } : x)))} />
          <Button variant="ghost" aria-label="Remove row" onClick={() => onChange(rows.filter((_, j) => j !== i))}><Trash2 className="size-4" /></Button>
        </div>
      ))}
      <Button variant="outline" size="sm" icon={<Plus className="size-3.5" />} onClick={() => onChange([...rows, { k: "", v: "" }])}>Add {kLabel.toLowerCase()}</Button>
    </div>
  );
}

function ToolEditor({ tool, onClose, onDone }: { tool: Tool | null; onClose: () => void; onDone: (name: string, created: boolean) => void }) {
  const [d, setD] = useState<Draft>(tool ? fromTool(tool) : blank);
  const [keyTouched, setKeyTouched] = useState(!!tool);
  const [curl, setCurl] = useState("");
  const [showCurl, setShowCurl] = useState(false);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [vals, setVals] = useState<Record<string, string>>({});
  const [res, setRes] = useState<{ ok: boolean; result: unknown; latency_ms: number } | null>(null);
  const [testing, setTesting] = useState(false);
  const set = <K extends keyof Draft>(k: K, v: Draft[K]) => setD((x) => ({ ...x, [k]: v }));
  const schema = useMemo(() => { try { return build(d).schema; } catch { return { type: "object", properties: {}, required: [] } as Schema; } }, [d]);

  async function importCurl() {
    setError("");
    try {
      const r = await api.importCurl(curl);
      const c = r.config;
      const known = new Set(d.params.map((p) => p.name));
      const extra = r.placeholders.filter((p) => !known.has(p)).map((name) => ({ name, type: "string", description: "", required: true }));
      setD((x) => ({ ...x, method: c.method ?? "GET", url: c.url ?? x.url, query: toKV(c.query), headers: toKV(c.headers), body_mode: c.body_mode ?? "none", body: c.body && Object.keys(c.body as object).length ? JSON.stringify(c.body, null, 2) : "", auth: { ...x.auth, type: c.auth?.type ?? "none", token: c.auth?.token ?? "", header: c.auth?.header ?? "" }, params: [...x.params, ...extra] }));
      setShowCurl(false); setCurl("");
    } catch (e) { setError((e as Error).message); }
  }
  async function test() {
    setTesting(true); setError(""); setRes(null);
    try { const b = build(d); setRes(await api.testDraftTool(toArgs(b.schema, vals), b.config, b.schema)); } catch (e) { setError((e as Error).message); } finally { setTesting(false); }
  }
  async function save() {
    setSaving(true); setError("");
    try {
      const b = build(d);
      if (tool) { await api.updateTool(tool.id, { name: d.name.trim(), category: d.category.trim(), description: d.description.trim(), parameters: b.schema, config: b.config }); onDone(d.name, false); }
      else { await api.createTool({ key: d.key, name: d.name.trim(), category: d.category.trim(), description: d.description.trim(), parameters: b.schema, config: b.config }); onDone(d.name, true); }
    } catch (e) { setError((e as Error).message); setSaving(false); }
  }

  return (
    <Modal open onClose={onClose} wide title={tool ? `Edit ${tool.name}` : "Add a tool"} subtitle="Connect an HTTP API so your agents can call it."
      footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><Button loading={saving} disabled={!d.name.trim() || !d.key.trim() || d.description.trim().length < 10} onClick={save}>{tool ? "Save changes" : "Add tool"}</Button></>}>
      <div className="space-y-7">
        {error && <ErrorBox message={error} />}
        {!tool && <div className="rounded-2xl border border-dashed border-ink/20 p-4">
          <div className="flex items-center justify-between"><p className="flex items-center gap-2 text-sm font-semibold text-ink"><Terminal className="size-4 text-brand" /> Have a cURL command?</p><Button size="sm" variant="outline" onClick={() => setShowCurl(!showCurl)}>{showCurl ? "Hide" : "Import from cURL"}</Button></div>
          {showCurl && <div className="mt-3 space-y-3"><Textarea rows={4} className="font-mono text-xs" placeholder={'curl -H "Authorization: Bearer $TOKEN" "https://api.example.com/v1/items?id=123"'} value={curl} onChange={(e) => setCurl(e.target.value)} /><Button size="sm" disabled={curl.trim().length < 8} onClick={importCurl}>Fill the form</Button></div>}
        </div>}

        <section className="space-y-4">
          <h3 className="font-bold text-ink">1. What it does</h3>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Name" required>{(id) => <Input id={id} value={d.name} placeholder="Weather forecast" onChange={(e) => { set("name", e.target.value); if (!keyTouched) set("key", slug(e.target.value)); }} />}</Field>
            <Field label="Key" required hint={tool ? "The key cannot change after the tool is created." : "Lowercase letters, digits and underscores. The agent calls the tool by this name."}>{(id) => <Input id={id} value={d.key} disabled={!!tool} className="font-mono" onChange={(e) => { setKeyTouched(true); set("key", e.target.value); }} />}</Field>
          </div>
          <Field label="Description" required hint="Tell the model when to use this tool and what it returns. At least 10 characters.">{(id) => <Textarea id={id} rows={2} value={d.description} onChange={(e) => set("description", e.target.value)} />}</Field>
          <Field label="Category">{(id) => <Input id={id} value={d.category} onChange={(e) => set("category", e.target.value)} />}</Field>
        </section>

        <section className="space-y-3">
          <h3 className="font-bold text-ink">2. Inputs</h3>
          <p className="text-xs text-muted">The values the agent fills in. Use them in the URL, query, headers or body as <code className="rounded bg-ink/5 px-1">{"{name}"}</code>.</p>
          {d.params.map((p, i) => (
            <div key={i} className="grid items-center gap-2 sm:grid-cols-[1.2fr_1fr_2fr_auto_auto]">
              <Input aria-label="Input name" placeholder="name" value={p.name} onChange={(e) => set("params", d.params.map((x, j) => (j === i ? { ...x, name: e.target.value } : x)))} />
              <Select aria-label="Type" value={p.type} onChange={(e) => set("params", d.params.map((x, j) => (j === i ? { ...x, type: e.target.value } : x)))}>{TYPES.map((t) => <option key={t}>{t}</option>)}</Select>
              <Input aria-label="Description" placeholder="What is it?" value={p.description} onChange={(e) => set("params", d.params.map((x, j) => (j === i ? { ...x, description: e.target.value } : x)))} />
              <label className="flex items-center gap-1.5 text-xs font-semibold text-muted"><input type="checkbox" checked={p.required} onChange={(e) => set("params", d.params.map((x, j) => (j === i ? { ...x, required: e.target.checked } : x)))} /> Required</label>
              <Button variant="ghost" aria-label="Remove input" onClick={() => set("params", d.params.filter((_, j) => j !== i))}><Trash2 className="size-4" /></Button>
            </div>
          ))}
          <Button variant="outline" size="sm" icon={<Plus className="size-3.5" />} onClick={() => set("params", [...d.params, { name: "", type: "string", description: "", required: true }])}>Add input</Button>
        </section>

        <section className="space-y-4">
          <h3 className="font-bold text-ink">3. Request</h3>
          <div className="grid gap-4 sm:grid-cols-[140px_1fr]">
            <Field label="Method">{(id) => <Select id={id} value={d.method} onChange={(e) => set("method", e.target.value)}>{["GET", "POST", "PUT", "PATCH", "DELETE"].map((m) => <option key={m}>{m}</option>)}</Select>}</Field>
            <Field label="URL" required>{(id) => <Input id={id} className="font-mono" value={d.url} placeholder="https://api.example.com/v1/items/{id}" onChange={(e) => set("url", e.target.value)} />}</Field>
          </div>
          <div><p className="mb-2 text-sm font-semibold text-ink">Query parameters</p><Rows rows={d.query} onChange={(r) => set("query", r)} kLabel="Parameter" vLabel="Value" vPlaceholder="Value or {input}" /></div>
          <div><p className="mb-1 text-sm font-semibold text-ink">Headers</p><p className="mb-2 text-xs text-muted">Write <code className="rounded bg-ink/5 px-1">env:NAME</code> to read a value from an environment variable at run time.</p><Rows rows={d.headers} onChange={(r) => set("headers", r)} kLabel="Header" vLabel="Value" /></div>
          {d.method !== "GET" && <div className="space-y-3">
            <Field label="Request body">{(id) => <Select id={id} value={d.body_mode} onChange={(e) => set("body_mode", e.target.value)}><option value="none">No body</option><option value="args">Send the inputs as JSON</option><option value="template">Custom JSON template</option></Select>}</Field>
            {d.body_mode === "template" && <Textarea aria-label="Body template" rows={5} className="font-mono text-xs" placeholder={'{"query": "{text}"}'} value={d.body} onChange={(e) => set("body", e.target.value)} />}
          </div>}
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Authentication">{(id) => <Select id={id} value={d.auth.type} onChange={(e) => set("auth", { ...d.auth, type: e.target.value })}><option value="none">None</option><option value="bearer">Bearer token</option><option value="header">API key in a header</option><option value="basic">Username and password</option></Select>}</Field>
            {d.auth.type === "header" && <Field label="Header name">{(id) => <Input id={id} placeholder="X-API-Key" value={d.auth.header} onChange={(e) => set("auth", { ...d.auth, header: e.target.value })} />}</Field>}
            {d.auth.type === "basic" && <Field label="Username">{(id) => <Input id={id} value={d.auth.username} onChange={(e) => set("auth", { ...d.auth, username: e.target.value })} />}</Field>}
          </div>
          {(d.auth.type === "bearer" || d.auth.type === "header") && <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Token" hint="Stored encrypted. Never shown again after saving.">{(id) => <Input id={id} type="password" autoComplete="off" value={d.auth.token} onChange={(e) => set("auth", { ...d.auth, token: e.target.value })} />}</Field>
            <Field label="Or read it from an environment variable" hint="Recommended for exported agents.">{(id) => <Input id={id} className="font-mono" placeholder="PORT_API_TOKEN" value={d.auth.token_env} onChange={(e) => set("auth", { ...d.auth, token_env: e.target.value })} />}</Field>
          </div>}
          {d.auth.type === "basic" && <Field label="Password" hint="Stored encrypted.">{(id) => <Input id={id} type="password" autoComplete="off" value={d.auth.password} onChange={(e) => set("auth", { ...d.auth, password: e.target.value })} />}</Field>}
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Only return this part of the response" hint="Optional path such as data.items.0">{(id) => <Input id={id} className="font-mono" value={d.response_path} onChange={(e) => set("response_path", e.target.value)} />}</Field>
            <Field label="Timeout (seconds)">{(id) => <Input id={id} type="number" min={1} max={60} value={d.timeout_s} onChange={(e) => set("timeout_s", e.target.value)} />}</Field>
          </div>
        </section>

        <section className="space-y-4 rounded-2xl bg-mist p-5">
          <h3 className="font-bold text-ink">4. Test it</h3>
          <ArgForm schema={schema} values={vals} onChange={(k, v) => setVals((x) => ({ ...x, [k]: v }))} />
          <Button variant="outline" loading={testing} icon={<Play className="size-4" />} onClick={test}>Run a test request</Button>
          {res && <div><div className="mb-2 flex items-center gap-2"><Badge tone={res.ok ? "green" : "red"}>{res.ok ? "Succeeded" : "Failed"}</Badge><span className="text-xs text-muted">{fmtMs(res.latency_ms)}</span></div><Json value={res.result} className="max-h-72" /></div>}
        </section>
      </div>
    </Modal>
  );
}
