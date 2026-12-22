"use client";
import { BookOpen, FileText, Plus, Search, Trash2, Upload } from "lucide-react";
import { useRef, useState } from "react";

import { Badge, Button, Card, Empty, ErrorBox, Field, Input, Modal, Notice, PageHeader, Skeleton, Textarea, timeAgo, useUi } from "@/components/ui";
import { api } from "@/lib/api";
import type { KB } from "@/lib/api";
import { useAsync } from "@/lib/use-async";

export default function KnowledgePage() {
  const { toast, confirm } = useUi();
  const kbs = useAsync(api.kbs, []);
  const [sel, setSel] = useState<string | null>(null);
  const [create, setCreate] = useState(false);
  const active = kbs.data?.find((k) => k.id === sel) ?? kbs.data?.[0];

  async function remove(k: KB) {
    if (!(await confirm({ title: `Delete ${k.name}?`, body: `${k.documents} document(s) will be removed${k.agents_using ? ` and ${k.agents_using} agent(s) will lose access` : ""}.`, confirmLabel: "Delete", danger: true }))) return;
    try { await api.deleteKb(k.id); setSel(null); toast("Knowledge base deleted."); kbs.reload(); } catch (e) { toast((e as Error).message, "err"); }
  }

  return (
    <div>
      <PageHeader eyebrow="Build" title="Knowledge" subtitle="Give agents your own documents: port handbooks, charter-party clauses, procedures. Agents search them and cite what they find."
        actions={<Button icon={<Plus className="size-4" />} onClick={() => setCreate(true)}>New knowledge base</Button>} />
      {kbs.error && <ErrorBox message={kbs.error} onRetry={kbs.reload} />}
      {kbs.loading ? <Skeleton className="h-64" /> : !kbs.data?.length ? (
        <Empty icon={<BookOpen className="size-6" />} title="No knowledge bases yet" hint="Create one, add documents, then attach it to an agent." action={<Button icon={<Plus className="size-4" />} onClick={() => setCreate(true)}>New knowledge base</Button>} />
      ) : (
        <div className="grid gap-6 lg:grid-cols-[300px_1fr]">
          <ul className="space-y-2">
            {kbs.data.map((k) => (
              <li key={k.id}><button onClick={() => setSel(k.id)} aria-pressed={active?.id === k.id} className={`w-full rounded-2xl border p-4 text-left transition ${active?.id === k.id ? "border-brand bg-brand/5" : "border-ink/10 bg-white hover:border-brand"}`}>
                <p className="font-bold text-ink">{k.name}</p><p className="mt-0.5 line-clamp-2 text-xs text-muted">{k.description}</p>
                <p className="mt-2 text-xs text-muted">{k.documents} documents · {k.passages} passages · {k.agents_using} agents</p>
              </button></li>
            ))}
          </ul>
          {active && <KbDetail key={active.id} kb={active} onChange={kbs.reload} onDelete={() => remove(active)} />}
        </div>
      )}
      {create && <CreateKb onClose={() => setCreate(false)} onDone={(k) => { setCreate(false); setSel(k.id); kbs.reload(); toast(`${k.name} created.`); }} />}
    </div>
  );
}

function CreateKb({ onClose, onDone }: { onClose: () => void; onDone: (k: KB) => void }) {
  const [name, setName] = useState(""), [desc, setDesc] = useState(""), [err, setErr] = useState(""), [busy, setBusy] = useState(false);
  async function go() { setBusy(true); setErr(""); try { onDone(await api.createKb({ name: name.trim(), description: desc.trim() })); } catch (e) { setErr((e as Error).message); setBusy(false); } }
  return (
    <Modal open onClose={onClose} title="New knowledge base" footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><Button loading={busy} disabled={!name.trim()} onClick={go}>Create</Button></>}>
      <div className="space-y-4">{err && <ErrorBox message={err} />}
        <Field label="Name" required>{(id) => <Input id={id} value={name} onChange={(e) => setName(e.target.value)} placeholder="Port procedures" />}</Field>
        <Field label="What is in it?">{(id) => <Textarea id={id} rows={3} value={desc} onChange={(e) => setDesc(e.target.value)} />}</Field></div>
    </Modal>
  );
}

function KbDetail({ kb, onChange, onDelete }: { kb: KB; onChange: () => void; onDelete: () => void }) {
  const { toast, confirm } = useUi();
  const docs = useAsync(() => api.kbDocs(kb.id), [kb.id]);
  const file = useRef<HTMLInputElement>(null);
  const [adding, setAdding] = useState(false);
  const [title, setTitle] = useState(""), [content, setContent] = useState("");
  const [q, setQ] = useState(""), [hits, setHits] = useState<Record<string, unknown>[] | null>(null);
  const [busy, setBusy] = useState(false);
  const refresh = () => { docs.reload(); onChange(); };

  async function add() { setBusy(true); try { await api.addDoc(kb.id, { title: title.trim(), content }); setAdding(false); setTitle(""); setContent(""); toast("Document added."); refresh(); } catch (e) { toast((e as Error).message, "err"); } finally { setBusy(false); } }
  async function upload(f: File | undefined) { if (!f) return; setBusy(true); try { await api.uploadDoc(kb.id, f); toast(`${f.name} uploaded.`); refresh(); } catch (e) { toast((e as Error).message, "err"); } finally { setBusy(false); if (file.current) file.current.value = ""; } }
  async function removeDoc(id: string, t: string) { if (!(await confirm({ title: `Remove ${t}?`, confirmLabel: "Remove", danger: true }))) return; try { await api.deleteDoc(id); refresh(); } catch (e) { toast((e as Error).message, "err"); } }
  async function search() { try { setHits((await api.searchKb(kb.id, q)).passages); } catch (e) { toast((e as Error).message, "err"); } }

  return (
    <div className="space-y-6">
      <Card className="p-6">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div><h2 className="text-xl font-bold text-ink">{kb.name}</h2><p className="mt-1 text-sm text-muted">{kb.description || "No description."}</p></div>
          <div className="flex gap-2">
            <input ref={file} type="file" accept=".pdf,.txt,.md,.csv,.json" hidden aria-label="Upload a document" onChange={(e) => upload(e.target.files?.[0])} />
            <Button variant="outline" loading={busy} icon={<Upload className="size-4" />} onClick={() => file.current?.click()}>Upload file</Button>
            <Button icon={<Plus className="size-4" />} onClick={() => setAdding(true)}>Add text</Button>
            <Button variant="danger" aria-label="Delete knowledge base" icon={<Trash2 className="size-4" />} onClick={onDelete} />
          </div>
        </div>
        <p className="mt-3 text-xs text-muted">PDF, text, Markdown, CSV and JSON up to 5 MB.</p>
      </Card>

      <Card className="p-6">
        <h3 className="mb-3 font-bold text-ink">Documents</h3>
        {docs.loading ? <Skeleton className="h-24" /> : !docs.data?.length ? <p className="py-6 text-center text-sm text-muted">No documents yet. Upload a file or paste some text.</p> : (
          <ul className="divide-y divide-ink/5">{docs.data.map((d) => (
            <li key={d.id} className="flex items-center gap-3 py-3"><FileText className="size-4 shrink-0 text-brand" /><div className="min-w-0 flex-1"><p className="truncate text-sm font-semibold text-ink">{d.title}</p><p className="text-xs text-muted">{d.passages ?? "?"} passages · added {timeAgo(d.created_at)}</p></div>
              <Button variant="ghost" size="sm" aria-label={`Remove ${d.title}`} onClick={() => removeDoc(d.id, d.title)}><Trash2 className="size-4" /></Button></li>
          ))}</ul>
        )}
      </Card>

      <Card className="p-6">
        <h3 className="mb-3 font-bold text-ink">Try a search</h3>
        <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); search(); }}>
          <Input aria-label="Search query" value={q} onChange={(e) => setQ(e.target.value)} placeholder="What does the handbook say about pilotage?" />
          <Button type="submit" variant="outline" disabled={!q.trim()} icon={<Search className="size-4" />}>Search</Button>
        </form>
        {hits && (hits.length ? <ul className="mt-4 space-y-3">{hits.map((h, i) => <li key={i} className="rounded-xl bg-mist p-4"><div className="mb-1 flex items-center gap-2"><Badge tone="blue">{String(h.title ?? h.doc ?? "Passage")}</Badge>{typeof h.score === "number" && <span className="text-xs text-muted">score {h.score.toFixed(2)}</span>}</div><p className="text-sm text-text">{String(h.text ?? "")}</p></li>)}</ul> : <div className="mt-4"><Notice tone="amber">Nothing relevant found.</Notice></div>)}
      </Card>

      {adding && <Modal open onClose={() => setAdding(false)} title="Add a document" footer={<><Button variant="outline" onClick={() => setAdding(false)}>Cancel</Button><Button loading={busy} disabled={!title.trim() || !content.trim()} onClick={add}>Add document</Button></>}>
        <div className="space-y-4"><Field label="Title" required>{(id) => <Input id={id} value={title} onChange={(e) => setTitle(e.target.value)} />}</Field><Field label="Content" required>{(id) => <Textarea id={id} rows={10} value={content} onChange={(e) => setContent(e.target.value)} />}</Field></div>
      </Modal>}
    </div>
  );
}
