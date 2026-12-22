"use client";
import { AlertCircle, Check, CheckCircle2, Copy, Info, Loader2, X } from "lucide-react";
import { createContext, useCallback, useContext, useEffect, useId, useRef, useState } from "react";
import type { ButtonHTMLAttributes, InputHTMLAttributes, ReactNode, SelectHTMLAttributes, TextareaHTMLAttributes } from "react";

// ----------------------------------------------------------------------------- formatting
export const fmtNum = (n: number | null | undefined) => (n == null ? "–" : n >= 1e6 ? `${(n / 1e6).toFixed(1)}M` : n >= 1e4 ? `${(n / 1e3).toFixed(1)}k` : n.toLocaleString());
export const fmtUsd = (n: number | null | undefined) => (n == null ? "–" : n < 0.01 && n > 0 ? "<$0.01" : `$${n.toFixed(n < 10 ? 3 : 2)}`);
export const fmtMs = (n: number | null | undefined) => (n == null ? "–" : n >= 1000 ? `${(n / 1000).toFixed(1)} s` : `${Math.round(n)} ms`);
export const fmtCtx = (n: number | null | undefined) => (n == null ? "–" : n >= 1e6 ? `${+(n / 1e6).toFixed(1)}M` : `${Math.round(n / 1000)}k`);
export function timeAgo(iso: string) {
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return `${Math.floor(s / 86400)} d ago`;
}
export const cx = (...a: (string | false | null | undefined)[]) => a.filter(Boolean).join(" ");

// ----------------------------------------------------------------------------- basics
type BtnProps = ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "lime" | "outline" | "ghost" | "danger"; size?: "sm" | "md"; loading?: boolean; icon?: ReactNode };
const BTN = {
  primary: "bg-brand text-white hover:bg-navy",
  lime: "bg-lime text-ink hover:brightness-95",
  outline: "border border-ink/15 bg-white text-text hover:border-brand hover:text-brand",
  ghost: "text-muted hover:bg-ink/5 hover:text-text",
  danger: "border border-red-200 bg-white text-red-700 hover:bg-red-50",
};
export function Button({ variant = "primary", size = "md", loading, icon, className, children, disabled, ...rest }: BtnProps) {
  return (
    <button {...rest} disabled={disabled || loading}
      className={cx("inline-flex shrink-0 items-center justify-center gap-2 rounded-xl font-semibold transition-colors disabled:cursor-not-allowed disabled:opacity-50", size === "sm" ? "px-3 py-1.5 text-xs" : "px-4 py-2.5 text-sm", BTN[variant], className)}>
      {loading ? <Loader2 className="size-4 animate-spin" aria-hidden /> : icon}
      {children}
    </button>
  );
}

export function Card({ className, children }: { className?: string; children: ReactNode }) {
  return <div className={cx("rounded-2xl border border-ink/10 bg-white shadow-[0_1px_2px_rgba(3,11,43,.04)]", className)}>{children}</div>;
}

const TONES = {
  gray: "bg-ink/5 text-muted", blue: "bg-brand/10 text-brand", green: "bg-emerald-50 text-emerald-700", amber: "bg-amber-50 text-amber-700",
  red: "bg-red-50 text-red-700", lime: "bg-lime text-ink", navy: "bg-navy text-white",
};
export function Badge({ tone = "gray", children, className }: { tone?: keyof typeof TONES; children: ReactNode; className?: string }) {
  return <span className={cx("inline-flex items-center gap-1 whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-semibold", TONES[tone], className)}>{children}</span>;
}

export function RunBadge({ status }: { status: string }) {
  return status === "success" ? <Badge tone="green">Completed</Badge> : status === "blocked" ? <Badge tone="amber">Blocked by guardrail</Badge> : <Badge tone="red">Error</Badge>;
}

export function PageHeader({ title, subtitle, actions, eyebrow }: { title: string; subtitle?: ReactNode; actions?: ReactNode; eyebrow?: string }) {
  return (
    <div className="mb-7 flex flex-wrap items-end justify-between gap-4">
      <div className="min-w-0">
        {eyebrow && <p className="mb-1 text-xs font-bold uppercase tracking-widest text-brand">{eyebrow}</p>}
        <h1 className="text-2xl font-bold text-ink md:text-3xl">{title}</h1>
        {subtitle && <p className="mt-1.5 max-w-3xl text-sm text-muted">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

export function Spinner({ label = "Loading" }: { label?: string }) {
  return <div role="status" className="flex items-center justify-center gap-2 py-16 text-sm text-muted"><Loader2 className="size-4 animate-spin" aria-hidden />{label}…</div>;
}
export function Skeleton({ className }: { className?: string }) {
  return <div className={cx("animate-pulse rounded-xl bg-ink/5", className)} />;
}
export function ErrorBox({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div role="alert" className="flex items-start gap-3 rounded-2xl border border-red-200 bg-red-50 p-4 text-sm text-red-800">
      <AlertCircle className="mt-0.5 size-4 shrink-0" aria-hidden />
      <div className="flex-1">{message}</div>
      {onRetry && <button onClick={onRetry} className="font-semibold underline">Retry</button>}
    </div>
  );
}
export function Notice({ tone = "blue", children, icon }: { tone?: "blue" | "amber" | "green"; children: ReactNode; icon?: ReactNode }) {
  const t = { blue: "border-brand/20 bg-brand/5 text-navy", amber: "border-amber-200 bg-amber-50 text-amber-900", green: "border-emerald-200 bg-emerald-50 text-emerald-900" }[tone];
  return <div className={cx("flex items-start gap-3 rounded-2xl border p-4 text-sm", t)}>{icon ?? <Info className="mt-0.5 size-4 shrink-0" aria-hidden />}<div className="flex-1">{children}</div></div>;
}
export function Empty({ icon, title, hint, action }: { icon?: ReactNode; title: string; hint?: string; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center rounded-2xl border border-dashed border-ink/15 bg-white/60 px-6 py-14 text-center">
      {icon && <div className="mb-3 grid size-12 place-items-center rounded-2xl bg-brand/10 text-brand">{icon}</div>}
      <p className="font-semibold text-ink">{title}</p>
      {hint && <p className="mt-1 max-w-md text-sm text-muted">{hint}</p>}
      {action && <div className="mt-5">{action}</div>}
    </div>
  );
}

export function Stat({ label, value, sub, tone }: { label: string; value: ReactNode; sub?: ReactNode; tone?: "good" | "bad" }) {
  return (
    <Card className="p-5">
      <p className="text-xs font-semibold uppercase tracking-wide text-muted">{label}</p>
      <p className={cx("mt-2 text-3xl font-bold tabular-nums", tone === "bad" ? "text-red-700" : "text-ink")}>{value}</p>
      {sub && <p className="mt-1 text-xs text-muted">{sub}</p>}
    </Card>
  );
}

export function CopyButton({ text, label = "Copy" }: { text: string; label?: string }) {
  const [done, setDone] = useState(false);
  return (
    <Button variant="ghost" size="sm" icon={done ? <Check className="size-3.5" /> : <Copy className="size-3.5" />}
      onClick={() => { navigator.clipboard?.writeText(text).then(() => { setDone(true); setTimeout(() => setDone(false), 1500); }); }}>
      {done ? "Copied" : label}
    </Button>
  );
}
export function Code({ children, className }: { children: ReactNode; className?: string }) {
  return <pre className={cx("overflow-x-auto rounded-xl bg-ink p-4 font-mono text-xs leading-relaxed text-sky-soft", className)}>{children}</pre>;
}
export function Json({ value, className }: { value: unknown; className?: string }) {
  return <Code className={className}>{typeof value === "string" ? value : JSON.stringify(value, null, 2)}</Code>;
}

// ----------------------------------------------------------------------------- form controls
const field = "w-full rounded-xl border border-ink/15 bg-white px-3.5 py-2.5 text-sm text-text placeholder:text-muted/60 focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 disabled:bg-ink/5";
export function Field({ label, hint, error, children, required }: { label: string; hint?: ReactNode; error?: string; children: (id: string) => ReactNode; required?: boolean }) {
  const id = useId();
  return (
    <div>
      <label htmlFor={id} className="mb-1.5 block text-sm font-semibold text-ink">{label}{required && <span className="text-red-600"> *</span>}</label>
      {children(id)}
      {error ? <p className="mt-1.5 text-xs text-red-700">{error}</p> : hint ? <p className="mt-1.5 text-xs text-muted">{hint}</p> : null}
    </div>
  );
}
export function Input({ className, ...p }: InputHTMLAttributes<HTMLInputElement>) { return <input {...p} className={cx(field, className)} />; }
export function Textarea({ className, ...p }: TextareaHTMLAttributes<HTMLTextAreaElement>) { return <textarea {...p} className={cx(field, "resize-y", className)} />; }
export function Select({ className, children, ...p }: SelectHTMLAttributes<HTMLSelectElement>) { return <select {...p} className={cx(field, "pr-8", className)}>{children}</select>; }
export function Toggle({ checked, onChange, label }: { checked: boolean; onChange: (v: boolean) => void; label: string }) {
  return (
    <button type="button" role="switch" aria-checked={checked} aria-label={label} onClick={() => onChange(!checked)}
      className={cx("relative h-6 w-11 shrink-0 rounded-full transition-colors", checked ? "bg-brand" : "bg-ink/20")}>
      <span className={cx("absolute top-0.5 size-5 rounded-full bg-white shadow transition-all", checked ? "left-[22px]" : "left-0.5")} />
    </button>
  );
}
export function Chip({ active, onClick, children, disabled }: { active: boolean; onClick: () => void; children: ReactNode; disabled?: boolean }) {
  return (
    <button type="button" onClick={onClick} disabled={disabled} aria-pressed={active}
      className={cx("rounded-full border px-3 py-1.5 text-xs font-semibold transition-colors disabled:opacity-40", active ? "border-brand bg-brand text-white" : "border-ink/15 bg-white text-muted hover:border-brand hover:text-brand")}>
      {children}
    </button>
  );
}

// ----------------------------------------------------------------------------- tabs
export function Tabs<T extends string>({ tabs, value, onChange }: { tabs: { id: T; label: string; badge?: ReactNode }[]; value: T; onChange: (t: T) => void }) {
  return (
    <div role="tablist" className="mb-6 flex gap-1 overflow-x-auto border-b border-ink/10">
      {tabs.map((t) => (
        <button key={t.id} role="tab" aria-selected={value === t.id} onClick={() => onChange(t.id)}
          className={cx("-mb-px flex items-center gap-2 whitespace-nowrap border-b-2 px-4 py-2.5 text-sm font-semibold transition-colors", value === t.id ? "border-brand text-brand" : "border-transparent text-muted hover:text-text")}>
          {t.label}{t.badge}
        </button>
      ))}
    </div>
  );
}

// ----------------------------------------------------------------------------- overlays
const overlays: symbol[] = [];
function useEscape(open: boolean, onClose: () => void) {
  useEffect(() => {
    if (!open) return;
    const me = Symbol("overlay");
    overlays.push(me);
    const h = (e: KeyboardEvent) => { if (e.key === "Escape" && overlays[overlays.length - 1] === me) onClose(); };
    document.addEventListener("keydown", h);
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => { document.removeEventListener("keydown", h); overlays.splice(overlays.indexOf(me), 1); document.body.style.overflow = prev; };
  }, [open, onClose]);
}

export function Modal({ open, onClose, title, subtitle, children, footer, wide }: { open: boolean; onClose: () => void; title: string; subtitle?: string; children: ReactNode; footer?: ReactNode; wide?: boolean }) {
  useEscape(open, onClose);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => { if (open) ref.current?.focus(); }, [open]);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 grid place-items-center p-4">
      <div className="absolute inset-0 bg-ink/60 backdrop-blur-sm" onClick={onClose} aria-hidden />
      <div ref={ref} tabIndex={-1} role="dialog" aria-modal="true" aria-label={title}
        className={cx("relative flex max-h-[90vh] w-full flex-col rounded-3xl bg-white shadow-2xl outline-none", wide ? "max-w-4xl" : "max-w-xl")}>
        <div className="flex items-start justify-between gap-4 border-b border-ink/10 px-6 py-5">
          <div><h2 className="text-lg font-bold text-ink">{title}</h2>{subtitle && <p className="mt-0.5 text-sm text-muted">{subtitle}</p>}</div>
          <button onClick={onClose} aria-label="Close" className="rounded-lg p-1.5 text-muted hover:bg-ink/5"><X className="size-5" /></button>
        </div>
        <div className="flex-1 overflow-y-auto px-6 py-5">{children}</div>
        {footer && <div className="flex flex-wrap items-center justify-end gap-2 border-t border-ink/10 px-6 py-4">{footer}</div>}
      </div>
    </div>
  );
}

export function Drawer({ open, onClose, title, subtitle, children }: { open: boolean; onClose: () => void; title: string; subtitle?: ReactNode; children: ReactNode }) {
  useEscape(open, onClose);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex justify-end">
      <div className="absolute inset-0 bg-ink/50" onClick={onClose} aria-hidden />
      <aside role="dialog" aria-modal="true" aria-label={title} className="relative flex h-full w-full max-w-2xl flex-col bg-mist shadow-2xl">
        <div className="flex items-start justify-between gap-4 border-b border-ink/10 bg-white px-6 py-5">
          <div className="min-w-0"><h2 className="truncate text-lg font-bold text-ink">{title}</h2>{subtitle && <div className="mt-1 text-sm text-muted">{subtitle}</div>}</div>
          <button onClick={onClose} aria-label="Close" className="rounded-lg p-1.5 text-muted hover:bg-ink/5"><X className="size-5" /></button>
        </div>
        <div className="flex-1 overflow-y-auto p-6">{children}</div>
      </aside>
    </div>
  );
}

// ----------------------------------------------------------------------------- toasts + confirm
type Toast = { id: number; tone: "ok" | "err"; text: string };
type Ctx = { toast: (text: string, tone?: "ok" | "err") => void; confirm: (o: { title: string; body?: ReactNode; confirmLabel?: string; danger?: boolean }) => Promise<boolean> };
const UiCtx = createContext<Ctx>({ toast: () => {}, confirm: async () => false });
export const useUi = () => useContext(UiCtx);

export function UiProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [ask, setAsk] = useState<{ title: string; body?: ReactNode; confirmLabel?: string; danger?: boolean; resolve: (v: boolean) => void } | null>(null);
  const seq = useRef(0);
  const toast = useCallback((text: string, tone: "ok" | "err" = "ok") => {
    const id = ++seq.current;
    setToasts((t) => [...t, { id, tone, text }]);
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), tone === "err" ? 7000 : 3500);
  }, []);
  const confirm = useCallback<Ctx["confirm"]>((o) => new Promise((resolve) => setAsk({ ...o, resolve })), []);
  const close = (v: boolean) => { ask?.resolve(v); setAsk(null); };
  return (
    <UiCtx.Provider value={{ toast, confirm }}>
      {children}
      <div className="pointer-events-none fixed bottom-5 right-5 z-[60] flex w-80 flex-col gap-2" aria-live="polite">
        {toasts.map((t) => (
          <div key={t.id} className={cx("pointer-events-auto flex items-start gap-2.5 rounded-2xl px-4 py-3 text-sm shadow-xl", t.tone === "ok" ? "bg-ink text-white" : "bg-red-700 text-white")}>
            {t.tone === "ok" ? <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-lime" aria-hidden /> : <AlertCircle className="mt-0.5 size-4 shrink-0" aria-hidden />}
            <span>{t.text}</span>
          </div>
        ))}
      </div>
      <Modal open={!!ask} onClose={() => close(false)} title={ask?.title ?? ""}
        footer={<><Button variant="outline" onClick={() => close(false)}>Cancel</Button><Button variant={ask?.danger ? "danger" : "primary"} onClick={() => close(true)}>{ask?.confirmLabel ?? "Confirm"}</Button></>}>
        <div className="text-sm text-muted">{ask?.body}</div>
      </Modal>
    </UiCtx.Provider>
  );
}
