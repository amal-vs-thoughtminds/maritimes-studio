"use client";
import { AlertCircle, Bot, CheckCircle2, Loader2, RotateCcw, Send, ShieldAlert, Wrench } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { Markdown } from "@/components/markdown";
import { Badge, Button, Code, cx, fmtUsd } from "@/components/ui";
import { streamChat } from "@/lib/api";
import type { ChatEvent } from "@/lib/api";

type Step = { kind: "tool"; id: string; name: string; args: Record<string, unknown>; result?: unknown; done: boolean; ok?: boolean }
  | { kind: "guard"; name: string; stage: string; action: string; message?: string };
type Msg = { role: "user" | "assistant"; text: string; steps: Step[]; usage?: { input: number; output: number; cost?: number }; error?: { code: string; message: string }; pending?: boolean; model?: string };

export function ChatPanel({ agentId, starters, disabledReason }: { agentId: string; starters: string[]; disabledReason?: string }) {
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const session = useRef<string | undefined>(undefined);
  const abort = useRef<AbortController | null>(null);
  const bottom = useRef<HTMLDivElement>(null);

  useEffect(() => { bottom.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [msgs]);
  useEffect(() => () => abort.current?.abort(), []);

  const patch = (fn: (m: Msg) => Msg) => setMsgs((all) => all.map((m, i) => (i === all.length - 1 ? fn(m) : m)));

  function apply(e: ChatEvent) {
    switch (e.type) {
      case "start": if (e.session_id) session.current = e.session_id; break;
      case "token": patch((m) => ({ ...m, text: m.text + e.text })); break;
      case "replace": patch((m) => ({ ...m, text: e.text })); break;
      case "tool_call": patch((m) => ({ ...m, steps: [...m.steps, { kind: "tool", id: e.id, name: e.name, args: e.args, done: false }] })); break;
      case "tool_result": patch((m) => ({ ...m, steps: m.steps.map((s) => (s.kind === "tool" && s.id === e.id ? { ...s, result: e.result, done: true, ok: e.ok } : s)) })); break;
      case "guardrail": patch((m) => ({ ...m, steps: [...m.steps, { kind: "guard", name: e.name, stage: e.stage, action: e.action, message: e.message }] })); break;
      case "usage": break; // per-round figures; the totals arrive with the final event
      case "final": patch((m) => ({ ...m, text: e.text || m.text, pending: false, model: e.model, usage: e.usage ? { input: e.usage.prompt_tokens, output: e.usage.completion_tokens, cost: e.usage.cost_usd ?? undefined } : m.usage })); break;
      case "error": patch((m) => ({ ...m, error: { code: e.code, message: e.message }, pending: false })); break;
    }
  }

  async function send(raw: string) {
    const message = raw.trim();
    if (!message || busy) return;
    setText("");
    setBusy(true);
    setMsgs((m) => [...m, { role: "user", text: message, steps: [] }, { role: "assistant", text: "", steps: [], pending: true }]);
    abort.current = new AbortController();
    try {
      await streamChat(agentId, message, session.current, apply, abort.current.signal);
    } catch (e) {
      apply({ type: "error", code: "network", message: (e as Error).message });
    } finally {
      patch((m) => ({ ...m, pending: false }));
      setBusy(false);
    }
  }

  function reset() { abort.current?.abort(); session.current = undefined; setMsgs([]); setBusy(false); }

  return (
    <div className="flex h-[600px] flex-col overflow-hidden rounded-2xl border border-ink/10 bg-white">
      <div className="flex items-center justify-between border-b border-ink/10 px-4 py-2.5">
        <p className="text-sm font-semibold text-ink">Playground</p>
        <Button variant="ghost" size="sm" icon={<RotateCcw className="size-3.5" />} onClick={reset} disabled={!msgs.length}>New conversation</Button>
      </div>
      <div className="flex-1 space-y-5 overflow-y-auto p-5" aria-live="polite">
        {!msgs.length && (
          <div className="mx-auto max-w-md pt-6 text-center">
            <div className="mx-auto mb-3 grid size-12 place-items-center rounded-2xl bg-brand/10 text-brand"><Bot className="size-6" /></div>
            <p className="font-semibold text-ink">Try your agent</p>
            <p className="mt-1 text-sm text-muted">Ask a question and watch it call tools and apply guardrails, live.</p>
            <div className="mt-5 flex flex-col gap-2">
              {starters.map((s) => <button key={s} onClick={() => send(s)} disabled={!!disabledReason} className="rounded-xl border border-ink/10 px-4 py-2.5 text-left text-sm hover:border-brand hover:bg-brand/5 disabled:opacity-50">{s}</button>)}
            </div>
          </div>
        )}
        {msgs.map((m, i) => (
          <div key={i} className={cx("flex", m.role === "user" ? "justify-end" : "justify-start")}>
            <div className={cx("max-w-[88%] space-y-2", m.role === "user" && "items-end")}>
              {m.steps.map((s, k) => s.kind === "tool" ? (
                <details key={k} className="rounded-xl border border-ink/10 bg-mist px-3 py-2 text-xs">
                  <summary className="flex cursor-pointer items-center gap-2 font-semibold text-navy">
                    {s.done ? <CheckCircle2 className="size-3.5 text-emerald-600" /> : <Loader2 className="size-3.5 animate-spin" />}
                    <Wrench className="size-3.5" /> {s.name}
                  </summary>
                  <p className="mt-2 font-semibold text-muted">Input</p><Code className="mt-1 max-h-40">{JSON.stringify(s.args, null, 2)}</Code>
                  {s.done && <><p className="mt-2 font-semibold text-muted">Result</p><Code className="mt-1 max-h-56">{JSON.stringify(s.result, null, 2)}</Code></>}
                </details>
              ) : (
                <div key={k} className="flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
                  <ShieldAlert className="mt-0.5 size-3.5 shrink-0" /><span><b>{s.name}</b> ({s.stage}, {s.action}){s.message ? `: ${s.message}` : ""}</span>
                </div>
              ))}
              {(m.text || m.pending) && (
                <div className={cx("rounded-2xl px-4 py-3 text-sm leading-relaxed", m.role === "user" ? "whitespace-pre-wrap bg-brand text-white" : "bg-mist text-text")}>
                  {m.text ? (m.role === "assistant" ? <Markdown text={m.text} /> : m.text) : <span className="inline-flex items-center gap-2 text-muted"><Loader2 className="size-3.5 animate-spin" /> Thinking…</span>}
                </div>
              )}
              {m.error && (
                <div role="alert" className="flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 px-3 py-2.5 text-sm text-red-800">
                  <AlertCircle className="mt-0.5 size-4 shrink-0" />
                  <span>{m.error.message}{["no_model", "no_key", "auth"].includes(m.error.code) && <> <Link href="/models" className="font-semibold underline">Open Models</Link></>}</span>
                </div>
              )}
              {(m.usage || m.model) && <p className="flex flex-wrap items-center gap-2 text-[11px] text-muted">{m.usage && <Badge>{m.usage.input + m.usage.output} tokens</Badge>}{m.model && <Badge tone="blue">{m.model}</Badge>}{m.usage?.cost != null && <Badge>{fmtUsd(m.usage.cost)}</Badge>}</p>}
            </div>
          </div>
        ))}
        <div ref={bottom} />
      </div>
      {disabledReason && <p className="border-t border-amber-200 bg-amber-50 px-4 py-2 text-xs text-amber-900">{disabledReason}</p>}
      <form onSubmit={(e) => { e.preventDefault(); send(text); }} className="flex gap-2 border-t border-ink/10 p-3">
        <label htmlFor="chat-input" className="sr-only">Message</label>
        <input id="chat-input" value={text} onChange={(e) => setText(e.target.value)} placeholder="Ask your agent…" disabled={busy}
          className="flex-1 rounded-xl border border-ink/15 px-4 py-2.5 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20" />
        <Button type="submit" loading={busy} disabled={!text.trim()} icon={<Send className="size-4" />}>Send</Button>
      </form>
    </div>
  );
}
