"use client";
import { Activity, Anchor, BookOpen, Bot, Cpu, Database, LayoutDashboard, Map, Settings, ShieldCheck, Sparkles, Wrench } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";

import { UiProvider, cx } from "@/components/ui";

const groups = [
  { title: "Overview", items: [{ href: "/", label: "Dashboard", icon: LayoutDashboard }, { href: "/fleet", label: "Fleet & ports", icon: Map }] },
  { title: "Build", items: [{ href: "/agents", label: "Agents", icon: Bot }, { href: "/templates", label: "Templates", icon: Sparkles }, { href: "/knowledge", label: "Knowledge", icon: BookOpen }] },
  { title: "Registry", items: [{ href: "/models", label: "Models", icon: Cpu }, { href: "/tools", label: "Tools", icon: Wrench }, { href: "/guardrails", label: "Guardrails", icon: ShieldCheck }] },
  { title: "Operate", items: [{ href: "/runs", label: "Runs", icon: Activity }, { href: "/data", label: "Data explorer", icon: Database }, { href: "/settings", label: "Settings", icon: Settings }] },
];
const flat = groups.flatMap((g) => g.items);

export function Shell({ children }: { children: React.ReactNode }) {
  const path = usePathname();
  const active = (href: string) => (href === "/" ? path === "/" : path.startsWith(href));
  return (
    <UiProvider>
      <div className="flex min-h-screen">
        <aside className="grid-sea sticky top-0 hidden h-screen w-64 shrink-0 flex-col overflow-y-auto text-white md:flex">
          <Link href="/" className="flex items-center gap-2.5 px-6 py-6">
            <span className="grid size-9 place-items-center rounded-xl bg-lime text-ink"><Anchor className="size-5" aria-hidden /></span>
            <span className="leading-tight"><span className="block text-base font-bold">Maritime</span><span className="block text-xs text-muted-dark">Agent Studio</span></span>
          </Link>
          <nav className="flex flex-1 flex-col gap-4 px-3" aria-label="Main">
            {groups.map((g) => (
              <div key={g.title}>
                <p className="px-3 pb-1.5 text-[11px] font-bold uppercase tracking-widest text-muted-dark/70">{g.title}</p>
                {g.items.map(({ href, label, icon: Icon }) => (
                  <Link key={href} href={href} aria-current={active(href) ? "page" : undefined}
                    className={cx("flex items-center gap-3 rounded-xl px-3 py-2 text-sm font-medium transition-colors", active(href) ? "bg-white/10 text-lime" : "text-muted-dark hover:bg-white/5 hover:text-white")}>
                    <Icon className="size-4" aria-hidden />{label}
                  </Link>
                ))}
              </div>
            ))}
          </nav>
          <div className="m-3 rounded-2xl bg-white/5 p-4 text-xs leading-relaxed text-muted-dark">
            <p className="font-semibold text-white">Bring any model</p>
            OpenAI, Google Gemini, Anthropic Claude, Mistral, Azure, Bedrock, Groq, Ollama or any compatible endpoint.
          </div>
        </aside>
        <div className="flex min-w-0 flex-1 flex-col">
          <header className="grid-sea flex items-center justify-between gap-3 px-5 py-3 text-white md:hidden">
            <span className="shrink-0 font-bold">Maritime Agent Studio</span>
            <nav className="flex gap-3 overflow-x-auto text-xs" aria-label="Mobile">{flat.map((n) => <Link key={n.href} href={n.href} className={cx("whitespace-nowrap", active(n.href) ? "text-lime" : "text-muted-dark")}>{n.label}</Link>)}</nav>
          </header>
          <main className="mx-auto w-full max-w-7xl flex-1 px-5 py-8 md:px-10 md:py-10">{children}</main>
        </div>
      </div>
    </UiProvider>
  );
}
