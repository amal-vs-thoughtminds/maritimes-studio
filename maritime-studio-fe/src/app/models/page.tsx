"use client";
import { CheckCircle2, Cpu, ExternalLink, KeyRound, Pencil, Plus, Server, Star, Trash2, Zap } from "lucide-react";
import { useEffect, useState } from "react";

import { ProviderMark } from "@/components/icons";
import { Badge, Button, Card, Chip, Empty, ErrorBox, Field, Input, Modal, Notice, PageHeader, Select, Skeleton, Tabs, Textarea, Toggle, fmtCtx, fmtUsd, timeAgo, useUi } from "@/components/ui";
import { api } from "@/lib/api";
import type { CatalogEntry, Model, ModelDetect, Provider } from "@/lib/api";
import { useAsync } from "@/lib/use-async";

export default function ModelsPage() {
  const { toast, confirm } = useUi();
  const catalog = useAsync(api.catalog, []);
  const providers = useAsync(api.providers, []);
  const models = useAsync(api.models, []);
  const [tab, setTab] = useState<"models" | "providers">("models");
  const [addProvider, setAddProvider] = useState(false);
  const [addModel, setAddModel] = useState<string | boolean>(false);
  const [editProvider, setEditProvider] = useState<Provider | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const reload = () => { providers.reload(); models.reload(); };
  const cat = (t: string) => catalog.data?.find((c) => c.type === t);

  async function test(kind: "model" | "provider", id: string) {
    setBusy(id);
    try {
      const r = await (kind === "model" ? api.testModel(id) : api.testProvider(id));
      toast(r.ok ? `${r.message}${r.latency_ms ? ` (${r.latency_ms} ms)` : ""}` : r.message, r.ok ? "ok" : "err");
      reload();
    } catch (e) { toast((e as Error).message, "err"); } finally { setBusy(null); }
  }
  async function makeDefault(m: Model) {
    try { await api.setDefaultModel(m.id); toast(`${m.name} is now the default model.`); reload(); } catch (e) { toast((e as Error).message, "err"); }
  }
  async function removeModel(m: Model) {
    if (!(await confirm({ title: `Remove ${m.name}?`, body: m.agents_using ? `${m.agents_using} agent(s) use this model and will fall back to the default model.` : "This only removes it from the registry.", confirmLabel: "Remove", danger: true }))) return;
    try { await api.deleteModel(m.id); toast("Model removed."); reload(); } catch (e) { toast((e as Error).message, "err"); }
  }
  async function removeProvider(p: Provider) {
    if (!(await confirm({ title: `Disconnect ${p.name}?`, body: `Its credentials and ${p.model_count} model(s) will be removed.`, confirmLabel: "Disconnect", danger: true }))) return;
    try { await api.deleteProvider(p.id); toast("Provider disconnected."); reload(); } catch (e) { toast((e as Error).message, "err"); }
  }
  async function toggle(m: Model, enabled: boolean) {
    try { await api.updateModel(m.id, { enabled }); reload(); } catch (e) { toast((e as Error).message, "err"); }
  }

  const err = models.error || providers.error;
  return (
    <div>
      <PageHeader eyebrow="Registry" title="Models" subtitle="Every model your agents can run on. Connect a provider once, register the models you want, and pick a default."
        actions={<><Button variant="outline" icon={<Plus className="size-4" />} onClick={() => setAddModel(true)} disabled={!providers.data?.length}>Add model</Button><Button icon={<Plus className="size-4" />} onClick={() => setAddProvider(true)}>Add provider</Button></>} />

      <div className="mb-6"><Notice icon={<Zap className="mt-0.5 size-4 shrink-0" />}><b>Bring any model.</b> Connect OpenAI, Google Gemini, Anthropic Claude, Mistral, Azure OpenAI, AWS Bedrock, Vertex AI, Groq, DeepSeek, xAI, OpenRouter, Ollama or any OpenAI-compatible endpoint. Type any model id, even ones that are not suggested, and your agents can use it.</Notice></div>

      {err && <ErrorBox message={err} onRetry={reload} />}
      <Tabs value={tab} onChange={setTab} tabs={[{ id: "models", label: "Models", badge: <Badge>{models.data?.length ?? 0}</Badge> }, { id: "providers", label: "Providers", badge: <Badge>{providers.data?.length ?? 0}</Badge> }]} />

      {tab === "models" && (models.loading ? <div className="grid gap-4 md:grid-cols-2">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-40" />)}</div> : !models.data?.length ? (
        <Empty icon={<Cpu className="size-6" />} title="No models yet" hint="Connect a provider such as Gemini, Claude or OpenAI, and its models appear here." action={<Button icon={<Plus className="size-4" />} onClick={() => setAddProvider(true)}>Add provider</Button>} />
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          {models.data.map((m) => (
            <Card key={m.id} className={`p-5 ${m.enabled ? "" : "opacity-60"}`}>
              <div className="flex items-start gap-3">
                <ProviderMark type={m.provider_type} />
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2"><h3 className="truncate font-bold text-ink">{m.name}</h3>{m.is_default && <Badge tone="lime"><Star className="size-3" /> Default</Badge>}</div>
                  <p className="truncate font-mono text-xs text-muted">{m.litellm_model}</p>
                  <p className="mt-0.5 text-xs text-muted">{m.provider_name} · {m.provider_label}</p>
                </div>
                <Toggle checked={m.enabled} onChange={(v) => toggle(m, v)} label={`Enable ${m.name}`} />
              </div>
              <dl className="mt-4 grid grid-cols-4 gap-2 text-center">
                {[["Context", fmtCtx(m.context_window)], ["Max output", fmtCtx(m.max_output_tokens)], ["In / 1M", m.cost_in == null ? "–" : fmtUsd(m.cost_in)], ["Out / 1M", m.cost_out == null ? "–" : fmtUsd(m.cost_out)]].map(([k, v]) => (
                  <div key={k} className="rounded-xl bg-mist px-2 py-2"><dt className="text-[10px] font-semibold uppercase tracking-wide text-muted">{k}</dt><dd className="text-sm font-bold text-ink tabular-nums">{v}</dd></div>
                ))}
              </dl>
              <div className="mt-3 flex flex-wrap items-center gap-2">
                <Badge tone={m.supports_tools ? "green" : "amber"}>{m.supports_tools ? "Tool calling" : "No tool calling"}</Badge>
                <Badge tone={m.provider_status === "connected" ? "green" : ["failed", "error"].includes(m.provider_status) ? "red" : "gray"}>{m.provider_status === "connected" ? "Connected" : ["failed", "error"].includes(m.provider_status) ? "Needs attention" : "Not tested"}</Badge>
                <span className="text-xs text-muted">{m.agents_using} agent{m.agents_using === 1 ? "" : "s"}</span>
              </div>
              <div className="mt-4 flex flex-wrap gap-2 border-t border-ink/5 pt-4">
                <Button size="sm" variant="outline" loading={busy === m.id} icon={<Zap className="size-3.5" />} onClick={() => test("model", m.id)}>Test</Button>
                {!m.is_default && <Button size="sm" variant="outline" icon={<Star className="size-3.5" />} onClick={() => makeDefault(m)}>Make default</Button>}
                <Button size="sm" variant="danger" className="ml-auto" icon={<Trash2 className="size-3.5" />} onClick={() => removeModel(m)}>Remove</Button>
              </div>
            </Card>
          ))}
        </div>
      ))}

      {tab === "providers" && (providers.loading ? <Skeleton className="h-48" /> : !providers.data?.length ? (
        <Empty icon={<Server className="size-6" />} title="No providers connected" hint="A provider holds the credentials for one account or endpoint. Add as many as you need." action={<Button icon={<Plus className="size-4" />} onClick={() => setAddProvider(true)}>Add provider</Button>} />
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          {providers.data.map((p) => (
            <Card key={p.id} className="p-5">
              <div className="flex items-start gap-3">
                <ProviderMark type={p.type} />
                <div className="min-w-0 flex-1">
                  <h3 className="truncate font-bold text-ink">{p.name}</h3>
                  <p className="text-xs text-muted">{p.label} · {p.model_count} model{p.model_count === 1 ? "" : "s"}</p>
                </div>
                <Badge tone={p.status === "connected" ? "green" : ["failed", "error"].includes(p.status) ? "red" : "gray"}>{p.status === "connected" ? "Connected" : ["failed", "error"].includes(p.status) ? "Needs attention" : "Not tested"}</Badge>
              </div>
              <ul className="mt-4 space-y-1.5 text-xs">
                {Object.entries(p.credentials).map(([k, v]) => <li key={k} className="flex justify-between gap-3 rounded-lg bg-mist px-3 py-2"><span className="font-semibold text-muted">{k.replace(/_/g, " ")}</span><span className="truncate font-mono text-ink">{v}</span></li>)}
              </ul>
              {p.last_error && <p className="mt-3 rounded-lg bg-red-50 px-3 py-2 text-xs text-red-800">{p.last_error}</p>}
              {p.last_tested_at && <p className="mt-2 text-xs text-muted">Last tested {timeAgo(p.last_tested_at)}</p>}
              <div className="mt-4 flex flex-wrap gap-2 border-t border-ink/5 pt-4">
                <Button size="sm" variant="outline" loading={busy === p.id} icon={<CheckCircle2 className="size-3.5" />} onClick={() => test("provider", p.id)}>Test connection</Button>
                <Button size="sm" variant="outline" icon={<Pencil className="size-3.5" />} onClick={() => setEditProvider(p)}>Edit</Button>
                <Button size="sm" variant="outline" icon={<Plus className="size-3.5" />} onClick={() => setAddModel(p.id)}>Add model</Button>
                <Button size="sm" variant="danger" className="ml-auto" icon={<Trash2 className="size-3.5" />} onClick={() => removeProvider(p)}>Disconnect</Button>
              </div>
            </Card>
          ))}
        </div>
      ))}

      {addProvider && catalog.data && <AddProvider catalog={catalog.data} onClose={() => setAddProvider(false)} onDone={(p) => { setAddProvider(false); reload(); toast(`${p.name} connected.`); }} />}
      {addModel && providers.data && catalog.data && <AddModel providers={providers.data} catalog={catalog.data} presetProvider={typeof addModel === "string" ? addModel : undefined} onClose={() => setAddModel(false)} onDone={(m) => { setAddModel(false); reload(); toast(`${m.name} added.`); }} />}
      {editProvider && cat(editProvider.type) && <EditProvider provider={editProvider} entry={cat(editProvider.type)!} onClose={() => setEditProvider(null)} onDone={() => { setEditProvider(null); reload(); toast("Provider updated."); }} />}
    </div>
  );
}

// ----------------------------------------------------------------------------- credential fields
function CredFields({ entry, values, onChange, editing }: { entry: CatalogEntry; values: Record<string, string>; onChange: (k: string, v: string) => void; editing?: boolean }) {
  return (
    <div className="space-y-4">
      {entry.fields.map((f) => (
        <Field key={f.key} label={f.label} required={f.required && !editing} hint={editing && f.secret ? "Leave as is to keep the stored value." : f.help || undefined}>
          {(id) => f.multiline
            ? <Textarea id={id} rows={4} value={values[f.key] ?? ""} placeholder={f.placeholder} onChange={(e) => onChange(f.key, e.target.value)} className="font-mono text-xs" />
            : <Input id={id} type={f.secret ? "password" : "text"} autoComplete="off" value={values[f.key] ?? ""} placeholder={f.placeholder} onChange={(e) => onChange(f.key, e.target.value)} />}
        </Field>
      ))}
    </div>
  );
}

// ----------------------------------------------------------------------------- add provider
function AddProvider({ catalog, onClose, onDone }: { catalog: CatalogEntry[]; onClose: () => void; onDone: (p: Provider) => void }) {
  const [entry, setEntry] = useState<CatalogEntry | null>(null);
  const [name, setName] = useState("");
  const [creds, setCreds] = useState<Record<string, string>>({});
  const [picked, setPicked] = useState<string[]>([]);
  const [custom, setCustom] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  function choose(c: CatalogEntry) {
    setEntry(c);
    setName(c.label);
    setCreds(Object.fromEntries(c.fields.filter((f) => f.default).map((f) => [f.key, f.default])));
    setPicked(c.models.slice(0, 1).map((m) => m.id));
  }
  const all = [...picked, ...custom.split(/[\n,]/).map((s) => s.trim()).filter(Boolean)];

  async function save() {
    if (!entry) return;
    setSaving(true); setError("");
    try { onDone(await api.createProvider({ name: name.trim() || entry.label, type: entry.type, credentials: creds, models: [...new Set(all)] })); }
    catch (e) { setError((e as Error).message); setSaving(false); }
  }

  return (
    <Modal open onClose={onClose} wide title={entry ? `Connect ${entry.label}` : "Add a provider"} subtitle={entry ? entry.tagline : "Choose where your models come from. You can add several."}
      footer={entry ? <><Button variant="outline" onClick={() => setEntry(null)}>Back</Button><Button loading={saving} onClick={save} icon={<KeyRound className="size-4" />}>Connect</Button></> : <Button variant="outline" onClick={onClose}>Cancel</Button>}>
      {!entry ? (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {catalog.map((c) => (
            <button key={c.type} onClick={() => choose(c)} className="flex items-start gap-3 rounded-2xl border border-ink/10 p-4 text-left transition hover:border-brand hover:shadow-md">
              <ProviderMark type={c.type} /><span><span className="block text-sm font-bold text-ink">{c.label}</span><span className="mt-0.5 block text-xs text-muted">{c.tagline}</span></span>
            </button>
          ))}
        </div>
      ) : (
        <div className="space-y-5">
          {error && <ErrorBox message={error} />}
          <Field label="Display name" hint="Shown across the studio. Useful when you connect two accounts of the same provider.">{(id) => <Input id={id} value={name} onChange={(e) => setName(e.target.value)} />}</Field>
          <CredFields entry={entry} values={creds} onChange={(k, v) => setCreds((c) => ({ ...c, [k]: v }))} />
          {entry.docs_url && <a href={entry.docs_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-xs font-semibold text-brand">Where do I find these? <ExternalLink className="size-3" /></a>}
          <div>
            <p className="mb-2 text-sm font-semibold text-ink">Models to register</p>
            <div className="flex flex-wrap gap-2">{entry.models.map((m) => <Chip key={m.id} active={picked.includes(m.id)} onClick={() => setPicked((p) => (p.includes(m.id) ? p.filter((x) => x !== m.id) : [...p, m.id]))}>{m.name}</Chip>)}</div>
            <div className="mt-3"><Field label="Any other model id" hint={entry.model_hint || "Type any model id your account can use, separated by commas."}>{(id) => <Input id={id} value={custom} onChange={(e) => setCustom(e.target.value)} placeholder="e.g. a newly released model" />}</Field></div>
          </div>
        </div>
      )}
    </Modal>
  );
}

// ----------------------------------------------------------------------------- edit provider
function EditProvider({ provider, entry, onClose, onDone }: { provider: Provider; entry: CatalogEntry; onClose: () => void; onDone: () => void }) {
  const [name, setName] = useState(provider.name);
  const [creds, setCreds] = useState<Record<string, string>>(provider.credentials);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  async function save() {
    setSaving(true); setError("");
    try { await api.updateProvider(provider.id, { name, credentials: creds }); onDone(); } catch (e) { setError((e as Error).message); setSaving(false); }
  }
  return (
    <Modal open onClose={onClose} title={`Edit ${provider.name}`} subtitle={entry.label} footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><Button loading={saving} onClick={save}>Save changes</Button></>}>
      <div className="space-y-5">
        {error && <ErrorBox message={error} />}
        <Field label="Display name">{(id) => <Input id={id} value={name} onChange={(e) => setName(e.target.value)} />}</Field>
        <CredFields entry={entry} values={creds} onChange={(k, v) => setCreds((c) => ({ ...c, [k]: v }))} editing />
      </div>
    </Modal>
  );
}

// ----------------------------------------------------------------------------- add model
function AddModel({ providers, catalog, presetProvider, onClose, onDone }: { providers: Provider[]; catalog: CatalogEntry[]; presetProvider?: string; onClose: () => void; onDone: (m: Model) => void }) {
  const [pid, setPid] = useState(presetProvider ?? providers[0]?.id ?? "");
  const [modelId, setModelId] = useState("");
  const [name, setName] = useState("");
  const [info, setInfo] = useState<ModelDetect | null>(null);
  const [f, setF] = useState({ context_window: "", max_output_tokens: "", cost_in: "", cost_out: "", supports_tools: true, is_default: false });
  const [detecting, setDetecting] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const prov = providers.find((p) => p.id === pid);
  const entry = catalog.find((c) => c.type === prov?.type);
  const num = (s: string) => (s.trim() === "" ? undefined : Number(s));

  useEffect(() => { setInfo(null); }, [pid, modelId]);

  async function detect() {
    if (!pid || !modelId.trim()) return;
    setDetecting(true); setError("");
    try {
      const d = await api.detectModel(pid, modelId.trim());
      setInfo(d);
      if (d.found) setF((x) => ({ ...x, context_window: String(d.context_window ?? ""), max_output_tokens: String(d.max_output_tokens ?? ""), cost_in: d.cost_in == null ? "" : String(d.cost_in), cost_out: d.cost_out == null ? "" : String(d.cost_out), supports_tools: d.supports_tools ?? true }));
    } catch (e) { setError((e as Error).message); } finally { setDetecting(false); }
  }
  async function save() {
    setSaving(true); setError("");
    try {
      onDone(await api.createModel({ provider_id: pid, model_id: modelId.trim(), name: name.trim() || undefined, context_window: num(f.context_window), max_output_tokens: num(f.max_output_tokens), cost_in: num(f.cost_in), cost_out: num(f.cost_out), supports_tools: f.supports_tools, is_default: f.is_default }));
    } catch (e) { setError((e as Error).message); setSaving(false); }
  }

  return (
    <Modal open onClose={onClose} title="Add a model" subtitle="Register any model your provider offers. Details are filled in automatically when known."
      footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><Button loading={saving} disabled={!pid || !modelId.trim()} onClick={save}>Add model</Button></>}>
      <div className="space-y-5">
        {error && <ErrorBox message={error} />}
        <Field label="Provider">{(id) => <Select id={id} value={pid} onChange={(e) => setPid(e.target.value)}>{providers.map((p) => <option key={p.id} value={p.id}>{p.name} ({p.label})</option>)}</Select>}</Field>
        <Field label="Model id" required hint={entry?.model_hint || "Use the id exactly as the provider documents it."}>
          {(id) => (<div className="flex gap-2">
            <Input id={id} list="model-suggestions" value={modelId} onChange={(e) => setModelId(e.target.value)} placeholder="Start typing or paste any model id" />
            <datalist id="model-suggestions">{entry?.models.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}</datalist>
            <Button variant="outline" loading={detecting} disabled={!modelId.trim()} onClick={detect}>Detect</Button>
          </div>)}
        </Field>
        {info && (info.found ? <Notice tone="green">Found <span className="font-mono">{info.litellm_model}</span>. Details were filled in below.</Notice> : <Notice tone="amber">No details on file for this id. It will still work. Enter limits and prices below if you want cost tracking.</Notice>)}
        <Field label="Display name" hint="Optional. Defaults to the model id.">{(id) => <Input id={id} value={name} onChange={(e) => setName(e.target.value)} />}</Field>
        <div className="grid grid-cols-2 gap-4">
          <Field label="Context window (tokens)">{(id) => <Input id={id} type="number" min={1} value={f.context_window} onChange={(e) => setF({ ...f, context_window: e.target.value })} />}</Field>
          <Field label="Max output (tokens)">{(id) => <Input id={id} type="number" min={1} value={f.max_output_tokens} onChange={(e) => setF({ ...f, max_output_tokens: e.target.value })} />}</Field>
          <Field label="Input price (USD per 1M tokens)">{(id) => <Input id={id} type="number" min={0} step="any" value={f.cost_in} onChange={(e) => setF({ ...f, cost_in: e.target.value })} />}</Field>
          <Field label="Output price (USD per 1M tokens)">{(id) => <Input id={id} type="number" min={0} step="any" value={f.cost_out} onChange={(e) => setF({ ...f, cost_out: e.target.value })} />}</Field>
        </div>
        <div className="flex items-center justify-between rounded-xl bg-mist px-4 py-3"><span className="text-sm font-semibold text-ink">Supports tool calling</span><Toggle checked={f.supports_tools} onChange={(v) => setF({ ...f, supports_tools: v })} label="Supports tool calling" /></div>
        <div className="flex items-center justify-between rounded-xl bg-mist px-4 py-3"><span className="text-sm font-semibold text-ink">Use as the default model</span><Toggle checked={f.is_default} onChange={(v) => setF({ ...f, is_default: v })} label="Default model" /></div>
      </div>
    </Modal>
  );
}
