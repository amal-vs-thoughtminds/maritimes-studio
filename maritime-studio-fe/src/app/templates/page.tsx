"use client";
import { BookOpen, FlaskConical, MessageSquare, ShieldCheck, Wrench } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { TemplateIcon } from "@/components/icons";
import { Badge, Button, Card, ErrorBox, PageHeader, Skeleton, useUi } from "@/components/ui";
import { api } from "@/lib/api";
import { useAsync } from "@/lib/use-async";

export default function TemplatesPage() {
  const router = useRouter();
  const { toast } = useUi();
  const t = useAsync(api.templates, []);
  const [busy, setBusy] = useState<string | null>(null);

  async function use(id: string) {
    setBusy(id);
    try { const a = await api.fromTemplate(id); toast(`${a.name} created.`); router.push(`/agents/${a.id}`); } catch (e) { toast((e as Error).message, "err"); setBusy(null); }
  }
  return (
    <div>
      <PageHeader eyebrow="Build" title="Templates" subtitle="Ready-made maritime agents. Each comes with instructions, the right tools, guardrails, knowledge and test cases. Create one, tweak it, and publish." />
      {t.error && <ErrorBox message={t.error} onRetry={t.reload} />}
      {t.loading ? <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-72" />)}</div> : (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {t.data?.map((x) => (
            <Card key={x.id} className="flex flex-col p-6">
              <div className="flex items-start gap-3">
                <span className="grid size-12 shrink-0 place-items-center rounded-2xl bg-brand text-white"><TemplateIcon name={x.icon} className="size-6" /></span>
                <div><h3 className="font-bold text-ink">{x.name}</h3><Badge tone="blue" className="mt-1">{x.category}</Badge></div>
              </div>
              <p className="mt-4 flex-1 text-sm text-muted">{x.description}</p>
              <ul className="mt-4 space-y-1.5 text-xs text-muted">
                {x.tools.length > 0 && <li className="flex items-center gap-2"><Wrench className="size-3.5 text-brand" /> {x.tools.length} tools</li>}
                {x.guardrails.length > 0 && <li className="flex items-center gap-2"><ShieldCheck className="size-3.5 text-brand" /> {x.guardrails.length} guardrails</li>}
                {x.knowledge.length > 0 && <li className="flex items-center gap-2"><BookOpen className="size-3.5 text-brand" /> Knowledge included</li>}
                {x.evals > 0 && <li className="flex items-center gap-2"><FlaskConical className="size-3.5 text-brand" /> {x.evals} test cases</li>}
              </ul>
              {x.starters[0] && <p className="mt-4 flex items-start gap-2 rounded-xl bg-mist p-3 text-xs italic text-muted"><MessageSquare className="mt-0.5 size-3.5 shrink-0" />&ldquo;{x.starters[0]}&rdquo;</p>}
              <Button className="mt-5" loading={busy === x.id} onClick={() => use(x.id)}>Use this template</Button>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
