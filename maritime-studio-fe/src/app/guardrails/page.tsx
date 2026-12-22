"use client";
import { FileText, Pencil, Play, Plus, Regex, ShieldCheck, Trash2, UserX, Ban } from "lucide-react";
import { useState } from "react";

import { Badge, Button, Card, Chip, Empty, ErrorBox, Field, Input, Modal, Notice, PageHeader, Select, Skeleton, Textarea, Toggle, cx, useUi } from "@/components/ui";
import { api } from "@/lib/api";
import type { Guardrail, GuardrailBody, GuardrailTry } from "@/lib/api";
import { useAsync } from "@/lib/use-async";

const TYPES = {
  prompt_policy: { label: "Instruction policy", icon: FileText, hint: "Rules added to the agent's instructions. The model follows them.", filter: false },
  blocked_terms: { label: "Blocked terms", icon: Ban, hint: "Stop or mask messages that contain certain words or phrases.", filter: true },
  regex: { label: "Pattern match", icon: Regex, hint: "Catch anything that matches a regular expression, such as a vessel code format.", filter: true },
  pii: { label: "Personal data", icon: UserX, hint: "Find emails, phone numbers, card numbers, IBANs and IP addresses.", filter: true },
} as const;
type TypeKey = keyof typeof TYPES;
const DETECTORS = [["email", "Email addresses"], ["phone", "Phone numbers"], ["credit_card", "Card numbers"], ["iban", "IBANs"], ["ip_address", "IP addresses"]];
const ACTIONS: Record<string, string> = { block: "Block the message", redact: "Mask the matches", warn: "Allow and flag it" };

export default function GuardrailsPage() {
  const { toast, confirm } = useUi();
  const gs = useAsync(api.guardrails, []);
  const [editor, setEditor] = useState<Guardrail | "new" | null>(null);
  const [trying, setTrying] = useState<Guardrail | null>(null);

  async function remove(g: Guardrail) {
    if (!(await confirm({ title: `Delete ${g.name}?`, body: g.agents_using ? `${g.agents_using} agent(s) use this guardrail and will lose it.` : "This cannot be undone.", confirmLabel: "Delete", danger: true }))) return;
    try { await api.deleteGuardrail(g.id); toast("Guardrail deleted."); gs.reload(); } catch (e) { toast((e as Error).message, "err"); }
  }
  async function toggle(g: Guardrail, enabled: boolean) {
    try { await api.updateGuardrail(g.id, { enabled }); gs.reload(); } catch (e) { toast((e as Error).message, "err"); }
  }

  return (
    <div>
      <PageHeader eyebrow="Registry" title="Guardrails" subtitle="Rules that keep agents safe, compliant and on topic. Attach any of them to any agent, on the way in, on the way out, or both."
        actions={<Button icon={<Plus className="size-4" />} onClick={() => setEditor("new")}>Add guardrail</Button>} />
      <div className="mb-6"><Notice icon={<ShieldCheck className="mt-0.5 size-4 shrink-0" />}>Guardrails run before a message reaches the model and again before the answer reaches the user. Every intervention is recorded on the run so you can show exactly what happened.</Notice></div>

      {gs.error && <ErrorBox message={gs.error} onRetry={gs.reload} />}
      {gs.loading ? <div className="grid gap-4 md:grid-cols-2">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-40" />)}</div> : !gs.data?.length ? (
        <Empty icon={<ShieldCheck className="size-6" />} title="No guardrails yet" action={<Button icon={<Plus className="size-4" />} onClick={() => setEditor("new")}>Add guardrail</Button>} />
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          {gs.data.map((g) => {
            const T = TYPES[g.type as TypeKey] ?? TYPES.prompt_policy, Icon = T.icon;
            return (
              <Card key={g.id} className={cx("p-5", !g.enabled && "opacity-60")}>
                <div className="flex items-start gap-3">
                  <span className="grid size-10 shrink-0 place-items-center rounded-xl bg-brand/10 text-brand"><Icon className="size-5" /></span>
                  <div className="min-w-0 flex-1"><h3 className="font-bold text-ink">{g.name}</h3><p className="font-mono text-xs text-muted">{g.key}</p></div>
                  <Toggle checked={g.enabled} onChange={(v) => toggle(g, v)} label={`Enable ${g.name}`} />
                </div>
                <p className="mt-3 text-sm text-muted">{g.description}</p>
                <div className="mt-3 flex flex-wrap items-center gap-2">
                  <Badge tone="blue">{T.label}</Badge>
                  {g.stages.map((s) => <Badge key={s}>{s === "input" ? "Checks questions" : "Checks answers"}</Badge>)}
                  {T.filter && <Badge tone={g.action === "block" ? "red" : g.action === "redact" ? "amber" : "gray"}>{ACTIONS[g.action] ?? g.action}</Badge>}
                  {g.builtin && <Badge tone="lime">Included</Badge>}
                </div>
                <div className="mt-4 flex gap-2 border-t border-ink/5 pt-4">
                  <Button size="sm" variant="outline" icon={<Play className="size-3.5" />} onClick={() => setTrying(g)}>Try it</Button>
                  <Button size="sm" variant="outline" icon={<Pencil className="size-3.5" />} onClick={() => setEditor(g)}>Edit</Button>
                  <span className="ml-auto self-center text-xs text-muted">{g.agents_using} agent{g.agents_using === 1 ? "" : "s"}</span>
                  {!g.builtin && <Button size="sm" variant="danger" icon={<Trash2 className="size-3.5" />} onClick={() => remove(g)}>Delete</Button>}
                </div>
              </Card>
            );
          })}
        </div>
      )}

      {editor && <GuardrailEditor guardrail={editor === "new" ? null : editor} onClose={() => setEditor(null)} onDone={(n, created) => { setEditor(null); gs.reload(); toast(created ? `${n} added.` : `${n} saved.`); }} />}
      {trying && <TryModal title={trying.name} run={(text, stage) => api.tryGuardrailSaved(trying.id, text, stage)} stages={trying.stages} onClose={() => setTrying(null)} />}
    </div>
  );
}

// ----------------------------------------------------------------------------- try
function Outcome({ r }: { r: GuardrailTry }) {
  if (r.kind === "policy") return <Notice>{r.message ?? "This is an instruction policy. It is added to the agent's instructions rather than applied as a filter."}{r.policy && <p className="mt-2 whitespace-pre-wrap rounded-lg bg-white/70 p-3 text-xs">{r.policy}</p>}</Notice>;
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={r.blocked ? "red" : r.triggered ? "amber" : "green"}>{r.blocked ? "Blocked" : r.triggered ? "Matched and handled" : "Passed, nothing matched"}</Badge>
        {!!r.matches && <Badge>{r.matches} match{r.matches === 1 ? "" : "es"}</Badge>}
      </div>
      <div className="rounded-xl bg-mist p-4"><p className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted">{r.blocked ? "Message the user sees" : "Text after the guardrail"}</p><p className="whitespace-pre-wrap text-sm text-ink">{r.output || "(empty)"}</p></div>
    </div>
  );
}

function TryModal({ title, stages, run, onClose }: { title: string; stages: string[]; run: (text: string, stage: string) => Promise<GuardrailTry>; onClose: () => void }) {
  const [text, setText] = useState("");
  const [stage, setStage] = useState(stages[0] ?? "input");
  const [res, setRes] = useState<GuardrailTry | null>(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  async function go() { setBusy(true); setErr(""); try { setRes(await run(text, stage)); } catch (e) { setErr((e as Error).message); } finally { setBusy(false); } }
  return (
    <Modal open onClose={onClose} title={`Try ${title}`} subtitle="Paste some text and see what the guardrail does with it." footer={<><Button variant="outline" onClick={onClose}>Close</Button><Button loading={busy} disabled={!text.trim()} icon={<Play className="size-4" />} onClick={go}>Check text</Button></>}>
      <div className="space-y-4">
        {err && <ErrorBox message={err} />}
        {stages.length > 1 && <Field label="Check it as">{(id) => <Select id={id} value={stage} onChange={(e) => setStage(e.target.value)}>{stages.map((s) => <option key={s} value={s}>{s === "input" ? "A user question" : "An agent answer"}</option>)}</Select>}</Field>}
        <Field label="Text">{(id) => <Textarea id={id} rows={5} value={text} onChange={(e) => setText(e.target.value)} placeholder="Contact me at captain@example.com or call +44 20 7946 0958" />}</Field>
        {res && <Outcome r={res} />}
      </div>
    </Modal>
  );
}

// ----------------------------------------------------------------------------- editor
const slug = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 60);

function GuardrailEditor({ guardrail, onClose, onDone }: { guardrail: Guardrail | null; onClose: () => void; onDone: (n: string, created: boolean) => void }) {
  const c = (guardrail?.config ?? {}) as Record<string, unknown>;
  const [name, setName] = useState(guardrail?.name ?? "");
  const [key, setKey] = useState(guardrail?.key ?? "");
  const [touched, setTouched] = useState(!!guardrail);
  const [desc, setDesc] = useState(guardrail?.description ?? "");
  const [type, setType] = useState<TypeKey>((guardrail?.type as TypeKey) ?? "prompt_policy");
  const [stages, setStages] = useState<string[]>(guardrail?.stages ?? ["input", "output"]);
  const [action, setAction] = useState(guardrail?.action ?? "block");
  const [prompt, setPrompt] = useState(String(c.prompt ?? ""));
  const [terms, setTerms] = useState(((c.terms as string[]) ?? []).join("\n"));
  const [patterns, setPatterns] = useState(((c.patterns as string[]) ?? []).join("\n"));
  const [detectors, setDetectors] = useState<string[]>((c.detectors as string[]) ?? ["email", "phone"]);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [trial, setTrial] = useState(false);
  const lines = (s: string) => s.split("\n").map((x) => x.trim()).filter(Boolean);
  const isFilter = TYPES[type].filter;

  const body = (): GuardrailBody => ({
    key, name: name.trim(), description: desc.trim(), type, stages, action: isFilter ? action : "warn", enabled: guardrail?.enabled ?? true,
    config: type === "prompt_policy" ? { prompt } : type === "blocked_terms" ? { terms: lines(terms) } : type === "regex" ? { patterns: lines(patterns) } : { detectors },
  });
  const flip = (list: string[], v: string) => (list.includes(v) ? list.filter((x) => x !== v) : [...list, v]);

  async function save() {
    setSaving(true); setError("");
    try {
      const b = body();
      if (guardrail) await api.updateGuardrail(guardrail.id, { name: b.name, description: b.description, stages: b.stages, action: b.action, config: b.config });
      else await api.createGuardrail(b);
      onDone(b.name, !guardrail);
    } catch (e) { setError((e as Error).message); setSaving(false); }
  }

  return (
    <>
      <Modal open onClose={onClose} wide title={guardrail ? `Edit ${guardrail.name}` : "Add a guardrail"} subtitle="Decide what to look for, when to check, and what to do about it."
        footer={<><Button variant="outline" onClick={onClose}>Cancel</Button>{type !== "prompt_policy" && <Button variant="outline" icon={<Play className="size-4" />} onClick={() => setTrial(true)}>Try it</Button>}<Button loading={saving} disabled={!name.trim() || !key} onClick={save}>{guardrail ? "Save changes" : "Add guardrail"}</Button></>}>
        <div className="space-y-6">
          {error && <ErrorBox message={error} />}
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Name" required>{(id) => <Input id={id} value={name} placeholder="Block sanctioned parties" onChange={(e) => { setName(e.target.value); if (!touched) setKey(slug(e.target.value)); }} />}</Field>
            <Field label="Key" required hint={guardrail ? "The key cannot change." : "Lowercase letters, digits and underscores."}>{(id) => <Input id={id} className="font-mono" value={key} disabled={!!guardrail} onChange={(e) => { setTouched(true); setKey(e.target.value); }} />}</Field>
          </div>
          <Field label="Description">{(id) => <Input id={id} value={desc} placeholder="What does it protect against?" onChange={(e) => setDesc(e.target.value)} />}</Field>

          <div>
            <p className="mb-2 text-sm font-semibold text-ink">Type</p>
            <div className="grid gap-3 sm:grid-cols-2">
              {(Object.keys(TYPES) as TypeKey[]).map((t) => { const I = TYPES[t].icon; return (
                <button key={t} type="button" disabled={!!guardrail} onClick={() => setType(t)} aria-pressed={type === t}
                  className={cx("flex items-start gap-3 rounded-2xl border p-4 text-left transition disabled:cursor-not-allowed", type === t ? "border-brand bg-brand/5" : "border-ink/10 hover:border-brand", guardrail && type !== t && "opacity-40")}>
                  <I className="mt-0.5 size-5 shrink-0 text-brand" /><span><span className="block text-sm font-bold text-ink">{TYPES[t].label}</span><span className="text-xs text-muted">{TYPES[t].hint}</span></span>
                </button>); })}
            </div>
          </div>

          {type === "prompt_policy" && <Field label="Policy" required hint="Written as instructions to the model.">{(id) => <Textarea id={id} rows={6} value={prompt} placeholder="Never recommend an action that breaches SOLAS or MARPOL…" onChange={(e) => setPrompt(e.target.value)} />}</Field>}
          {type === "blocked_terms" && <Field label="Terms" required hint="One word or phrase per line. Matching ignores capital letters.">{(id) => <Textarea id={id} rows={5} value={terms} onChange={(e) => setTerms(e.target.value)} />}</Field>}
          {type === "regex" && <Field label="Patterns" required hint="One regular expression per line. Avoid nested repeats such as (a+)+, they can hang the matcher.">{(id) => <Textarea id={id} rows={4} className="font-mono text-xs" value={patterns} onChange={(e) => setPatterns(e.target.value)} />}</Field>}
          {type === "pii" && <div><p className="mb-2 text-sm font-semibold text-ink">Look for</p><div className="flex flex-wrap gap-2">{DETECTORS.map(([k, l]) => <Chip key={k} active={detectors.includes(k)} onClick={() => setDetectors(flip(detectors, k))}>{l}</Chip>)}</div></div>}

          <div className="grid gap-6 sm:grid-cols-2">
            <div><p className="mb-2 text-sm font-semibold text-ink">Check</p><div className="flex gap-2"><Chip active={stages.includes("input")} onClick={() => setStages(flip(stages, "input"))}>User questions</Chip><Chip active={stages.includes("output")} onClick={() => setStages(flip(stages, "output"))}>Agent answers</Chip></div></div>
            {isFilter && <Field label="When it matches">{(id) => <Select id={id} value={action} onChange={(e) => setAction(e.target.value)}>{Object.entries(ACTIONS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select>}</Field>}
          </div>
        </div>
      </Modal>
      {trial && <TryModal title={name || "guardrail"} stages={stages.length ? stages : ["input"]} run={(text, stage) => api.tryGuardrail(text, stage, body())} onClose={() => setTrial(false)} />}
    </>
  );
}
