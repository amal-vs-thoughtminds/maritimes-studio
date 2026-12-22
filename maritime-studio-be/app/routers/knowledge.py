"""Knowledge bases: documents, upload and search."""
from __future__ import annotations

import io

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Agent, KnowledgeBase, KnowledgeChunk, KnowledgeDoc
from app.runtime.knowledge import chunk_text
from app.schemas import DocIn, KnowledgeBaseIn, SearchIn
from app.services import toolbox

router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])
MAX_UPLOAD = 5 * 1024 * 1024
TEXT_TYPES = (".txt", ".md", ".markdown", ".csv", ".json", ".log")


def _kb(db: Session, kid: str) -> KnowledgeBase:
    kb = db.get(KnowledgeBase, kid)
    if kb is None:
        raise HTTPException(404, "That knowledge base no longer exists.")
    return kb


def _out(db: Session, kb: KnowledgeBase) -> dict:
    docs = db.scalar(select(func.count(KnowledgeDoc.id)).where(KnowledgeDoc.kb_id == kb.id)) or 0
    chunks = db.scalar(select(func.count(KnowledgeChunk.id)).where(KnowledgeChunk.kb_id == kb.id)) or 0
    used = sum(1 for a in db.scalars(select(Agent)) if kb.id in (a.knowledge_ids or []))
    return {"id": kb.id, "name": kb.name, "description": kb.description, "documents": docs, "passages": chunks, "agents_using": used, "created_at": kb.created_at}


def _add_doc(db: Session, kb: KnowledgeBase, title: str, text: str, source: str) -> KnowledgeDoc:
    chunks = chunk_text(text)
    if not chunks:
        raise HTTPException(422, "The document has no readable text.")
    doc = KnowledgeDoc(kb_id=kb.id, title=title.strip()[:240], source=source, content=text, chunk_count=len(chunks))
    db.add(doc)
    db.flush()
    db.add_all(KnowledgeChunk(doc_id=doc.id, kb_id=kb.id, ord=i, text=c) for i, c in enumerate(chunks))
    db.commit()
    return doc


def _doc_out(d: KnowledgeDoc) -> dict:
    return {"id": d.id, "kb_id": d.kb_id, "title": d.title, "source": d.source, "chunk_count": d.chunk_count, "characters": len(d.content), "preview": d.content[:240], "created_at": d.created_at}


@router.get("")
def list_kbs(db: Session = Depends(get_db)):
    return [_out(db, kb) for kb in db.scalars(select(KnowledgeBase).order_by(KnowledgeBase.name))]


@router.post("", status_code=201)
def create_kb(body: KnowledgeBaseIn, db: Session = Depends(get_db)):
    kb = KnowledgeBase(name=body.name.strip(), description=body.description)
    db.add(kb)
    db.commit()
    return _out(db, kb)


@router.put("/{kid}")
def update_kb(kid: str, body: KnowledgeBaseIn, db: Session = Depends(get_db)):
    kb = _kb(db, kid)
    kb.name, kb.description = body.name.strip(), body.description
    db.commit()
    return _out(db, kb)


@router.delete("/{kid}", status_code=204)
def delete_kb(kid: str, db: Session = Depends(get_db)):
    kb = _kb(db, kid)
    for a in db.scalars(select(Agent)):
        if kid in (a.knowledge_ids or []):
            a.knowledge_ids = [k for k in a.knowledge_ids if k != kid]
    for model in (KnowledgeChunk, KnowledgeDoc):
        for row in db.scalars(select(model).where(model.kb_id == kid)):
            db.delete(row)
    db.delete(kb)
    db.commit()


@router.get("/{kid}/documents")
def list_docs(kid: str, db: Session = Depends(get_db)):
    _kb(db, kid)
    return [_doc_out(d) for d in db.scalars(select(KnowledgeDoc).where(KnowledgeDoc.kb_id == kid).order_by(KnowledgeDoc.created_at))]


@router.get("/documents/{did}")
def get_doc(did: str, db: Session = Depends(get_db)):
    d = db.get(KnowledgeDoc, did)
    if d is None:
        raise HTTPException(404, "That document no longer exists.")
    return {**_doc_out(d), "content": d.content}


@router.post("/{kid}/documents", status_code=201)
def add_text_doc(kid: str, body: DocIn, db: Session = Depends(get_db)):
    return _doc_out(_add_doc(db, _kb(db, kid), body.title, body.content, "text"))


@router.post("/{kid}/upload", status_code=201)
async def upload_doc(kid: str, file: UploadFile = File(...), title: str | None = Form(default=None), db: Session = Depends(get_db)):
    kb = _kb(db, kid)
    raw = await file.read(MAX_UPLOAD + 1)
    if len(raw) > MAX_UPLOAD:
        raise HTTPException(413, "Files up to 5 MB are supported.")
    name = (file.filename or "document").strip()
    low = name.lower()
    if low.endswith(".pdf"):
        try:
            from pypdf import PdfReader
            text = "\n\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(raw)).pages)
        except Exception:
            raise HTTPException(422, "That PDF could not be read. It may be scanned or protected.")
    elif low.endswith(TEXT_TYPES):
        text = raw.decode("utf-8", "replace")
    else:
        raise HTTPException(415, "Upload a PDF, TXT, MD, CSV or JSON file, or paste the text instead.")
    return _doc_out(_add_doc(db, kb, title or name.rsplit(".", 1)[0], text, "file"))


@router.delete("/documents/{did}", status_code=204)
def delete_doc(did: str, db: Session = Depends(get_db)):
    d = db.get(KnowledgeDoc, did)
    if d is None:
        raise HTTPException(404, "That document no longer exists.")
    for c in db.scalars(select(KnowledgeChunk).where(KnowledgeChunk.doc_id == did)):
        db.delete(c)
    db.delete(d)
    db.commit()


@router.post("/{kid}/search")
def search(kid: str, body: SearchIn, db: Session = Depends(get_db)):
    _kb(db, kid)
    idx = toolbox.knowledge_index(db, [kid])
    return {"query": body.query, "passages": idx.search(body.query, body.top_k) if idx else []}
