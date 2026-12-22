"""Knowledge retrieval: chunking and BM25 ranking. Standard library only."""
from __future__ import annotations

import math
import re

_TOKEN = re.compile(r"[a-z0-9]+")
_STOP = set("a an and are as at be by for from has have in is it its of on or that the this to was were will with what which who how when where do does can i you we they your our not no if then than so such into about over under per".split())


def tokenize(text: str) -> list[str]:
    return [t for t in _TOKEN.findall(text.lower()) if t not in _STOP and len(t) > 1]


def chunk_text(text: str, size: int = 900, overlap: int = 120) -> list[str]:
    """Split text into ~size-character chunks on paragraph/sentence boundaries, with a small overlap."""
    text = text.replace("\r\n", "\n").strip()
    if not text:
        return []
    units: list[str] = []
    for para in re.split(r"\n\s*\n", text):
        para = para.strip()
        if not para:
            continue
        if len(para) <= size:
            units.append(para)
            continue
        buf = ""
        for sent in re.split(r"(?<=[.!?])\s+", para):
            while len(sent) > size:
                if buf:
                    units.append(buf)
                    buf = ""
                units.append(sent[:size])
                sent = sent[size:]
            if len(buf) + len(sent) + 1 > size and buf:
                units.append(buf)
                buf = sent
            else:
                buf = f"{buf} {sent}".strip()
        if buf:
            units.append(buf)
    chunks: list[str] = []
    cur = ""
    for u in units:
        if cur and len(cur) + len(u) + 2 > size:
            chunks.append(cur)
            tail = cur[-overlap:].split(" ", 1)[-1] if overlap and len(cur) > overlap else ""
            cur = f"{tail} {u}".strip() if tail else u
        else:
            cur = f"{cur}\n\n{u}" if cur else u
    if cur:
        chunks.append(cur)
    return chunks


class KnowledgeIndex:
    """BM25 over chunks: [{'kb_id', 'title', 'text'}]."""

    def __init__(self, chunks: list[dict], k1: float = 1.5, b: float = 0.75):
        self.chunks = chunks
        self.k1, self.b = k1, b
        self.tf: list[dict[str, int]] = []
        self.df: dict[str, int] = {}
        for c in chunks:
            counts: dict[str, int] = {}
            for tok in tokenize(c["text"]) + tokenize(c.get("title", "")) * 2:
                counts[tok] = counts.get(tok, 0) + 1
            self.tf.append(counts)
            for tok in counts:
                self.df[tok] = self.df.get(tok, 0) + 1
        self.lens = [sum(t.values()) for t in self.tf]
        self.avg = (sum(self.lens) / len(self.lens)) if self.lens else 1.0

    def search(self, query: str, k: int = 4, kb_ids: list[str] | None = None) -> list[dict]:
        q = tokenize(query)
        if not q or not self.chunks:
            return []
        n = len(self.chunks)
        scored = []
        for i, c in enumerate(self.chunks):
            if kb_ids and c.get("kb_id") not in kb_ids:
                continue
            s = 0.0
            for tok in q:
                f = self.tf[i].get(tok, 0)
                if not f:
                    continue
                idf = math.log(1 + (n - self.df[tok] + 0.5) / (self.df[tok] + 0.5))
                s += idf * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * self.lens[i] / self.avg))
            if s > 0:
                scored.append((s, i))
        scored.sort(reverse=True)
        return [{"title": self.chunks[i].get("title", ""), "kb_id": self.chunks[i].get("kb_id"), "score": round(s, 2), "text": self.chunks[i]["text"][:900]} for s, i in scored[:k]]
