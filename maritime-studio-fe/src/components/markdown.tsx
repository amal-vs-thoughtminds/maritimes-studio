import { Fragment, type ReactNode } from "react";

/** A small, safe Markdown renderer for agent answers: paragraphs, lists, tables, headings, bold, italics and
 * inline code. It builds React elements (no raw HTML), so text from a model can never inject markup. */
export function Markdown({ text, className = "" }: { text: string; className?: string }) {
  return <div className={`space-y-2 ${className}`}>{blocks(text)}</div>;
}

const TABLE_SEP = /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/;
const cells = (line: string) => line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());

function blocks(text: string): ReactNode[] {
  const lines = text.replace(/\r\n/g, "\n").split("\n");
  const out: ReactNode[] = [];
  let para: string[] = [];
  const flush = () => {
    if (para.length) out.push(<p key={`p${out.length}`}>{para.map((l, i) => <Fragment key={i}>{i > 0 && <br />}{inline(l)}</Fragment>)}</p>);
    para = [];
  };
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const t = line.trim();
    if (!t) { flush(); continue; }
    if (t.startsWith("|") && i + 1 < lines.length && TABLE_SEP.test(lines[i + 1])) {
      flush();
      const head = cells(t);
      const rows: string[][] = [];
      i += 2;
      while (i < lines.length && lines[i].trim().startsWith("|")) rows.push(cells(lines[i++]));
      i--;
      out.push(
        <div key={`t${out.length}`} className="overflow-x-auto">
          <table className="w-full border-collapse text-left text-xs">
            <thead><tr>{head.map((h, k) => <th key={k} className="border-b border-ink/15 px-2 py-1.5 font-semibold text-ink">{inline(h)}</th>)}</tr></thead>
            <tbody>{rows.map((r, k) => <tr key={k} className="border-b border-ink/5 last:border-0">{head.map((_, c) => <td key={c} className="px-2 py-1.5 align-top">{inline(r[c] ?? "")}</td>)}</tr>)}</tbody>
          </table>
        </div>,
      );
      continue;
    }
    const heading = /^(#{1,4})\s+(.*)$/.exec(t);
    if (heading) { flush(); out.push(<p key={`h${out.length}`} className="pt-1 font-semibold text-ink">{inline(heading[2])}</p>); continue; }
    const bullet = /^[-*•]\s+(.*)$/.exec(t);
    const numbered = /^(\d+)[.)]\s+(.*)$/.exec(t);
    if (bullet || numbered) {
      flush();
      const ordered = !!numbered;
      const items: string[] = [];
      while (i < lines.length) {
        const m = ordered ? /^\s*\d+[.)]\s+(.*)$/.exec(lines[i]) : /^\s*[-*•]\s+(.*)$/.exec(lines[i]);
        if (!m) break;
        items.push(m[1]);
        i++;
      }
      i--;
      const List = ordered ? "ol" : "ul";
      out.push(<List key={`l${out.length}`} className={`${ordered ? "list-decimal" : "list-disc"} space-y-1 pl-5`}>{items.map((it, k) => <li key={k}>{inline(it)}</li>)}</List>);
      continue;
    }
    para.push(line);
  }
  flush();
  return out;
}

const INLINE = /(\*\*[^*\n]+\*\*|__[^_\n]+__|`[^`\n]+`|\*[^*\s\n][^*\n]*\*)/g;

function inline(text: string): ReactNode[] {
  return text.split(INLINE).filter((s) => s !== "").map((s, i) => {
    if ((s.startsWith("**") && s.endsWith("**") && s.length > 4) || (s.startsWith("__") && s.endsWith("__") && s.length > 4)) return <strong key={i} className="font-semibold text-ink">{s.slice(2, -2)}</strong>;
    if (s.startsWith("`") && s.endsWith("`") && s.length > 2) return <code key={i} className="rounded bg-ink/5 px-1 py-0.5 font-mono text-[0.85em]">{s.slice(1, -1)}</code>;
    if (s.startsWith("*") && s.endsWith("*") && s.length > 2) return <em key={i}>{s.slice(1, -1)}</em>;
    return <Fragment key={i}>{s}</Fragment>;
  });
}
