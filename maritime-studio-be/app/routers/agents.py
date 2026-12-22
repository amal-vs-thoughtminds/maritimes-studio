"""Agents: lifecycle, versions, chat, runs, evaluations and export."""
from __future__ import annotations

import json
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response, StreamingResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import (Agent, AgentVersion, ChatMessage, ChatSession, EvalCase, EvalRun, Guardrail, KnowledgeBase, LLMModel, Provider, Run, Tool)
from app.schemas import (AgentIn, AgentUpdate, ChatIn, EvalCaseIn, EvalCaseOut, EvalRunOut, FromTemplateIn, PublishIn, RunDetail, RunSummary)
from app.services import evals, exporter, providers, runs, versions
from app.services.seed.templates import TEMPLATES

router = APIRouter(prefix="/api", tags=["agents"])


def _404(what: str):
    raise HTTPException(404, f"That {what} no longer exists.")


def _refs(db: Session, data: dict) -> None:
    """Reject references to tools, guardrails, knowledge bases or models that do not exist."""
    def missing(model, col, values):
        have = set(db.scalars(select(col).where(col.in_(values)))) if values else set()
        return [v for v in values if v not in have]
    for label, model, col, key in (("tool", Tool, Tool.key, "tools"), ("guardrail", Guardrail, Guardrail.key, "guardrails"), ("knowledge base", KnowledgeBase, KnowledgeBase.id, "knowledge_ids")):
        bad = missing(model, col, data.get(key) or [])
        if bad:
            raise HTTPException(422, f"Unknown {label}: {', '.join(bad)}.")
    if data.get("model_id") and db.get(LLMModel, data["model_id"]) is None:
        raise HTTPException(422, "That model does not exist. Choose one from Models.")


def _out(db: Session, a: Agent, default_name: str | None) -> dict:
    model = db.get(LLMModel, a.model_id) if a.model_id else None
    prov = db.get(Provider, model.provider_id) if model else None
    return {"id": a.id, "name": a.name, "description": a.description, "category": a.category, "icon": a.icon, "instructions": a.instructions, "model_id": a.model_id,
            "model_name": model.name if model else default_name, "uses_default_model": model is None, "provider_label": providers.LABELS.get(prov.type) if prov else None,
            "temperature": a.temperature, "max_tokens": a.max_tokens, "tools": a.tools or [], "guardrails": a.guardrails or [], "knowledge_ids": a.knowledge_ids or [],
            "starters": a.starters or [], "status": a.status, "published_version": a.published_version, "has_unpublished_changes": versions.has_unpublished_changes(db, a),
            "created_at": a.created_at, "updated_at": a.updated_at}


def _default_name(db: Session) -> str | None:
    m = providers.default_model(db)
    return m.name if m else None


# =============================================================== templates
@router.get("/templates")
def templates():
    return [{k: t[k] for k in ("id", "name", "category", "icon", "description", "tools", "guardrails", "knowledge", "starters")} | {"evals": len(t["evals"])} for t in TEMPLATES]


@router.post("/agents/from-template", status_code=201)
def from_template(body: FromTemplateIn, db: Session = Depends(get_db)):
    tpl = next((t for t in TEMPLATES if t["id"] == body.template_id), None) or _404("template")
    have_tools = set(db.scalars(select(Tool.key)))
    have_guards = set(db.scalars(select(Guardrail.key)))
    kbs = {kb.name: kb.id for kb in db.scalars(select(KnowledgeBase))}
    a = Agent(name=(body.name or tpl["name"]).strip(), description=tpl["description"], category=tpl["category"], icon=tpl["icon"], instructions=tpl["instructions"],
              tools=[k for k in tpl["tools"] if k in have_tools], guardrails=[k for k in tpl["guardrails"] if k in have_guards],
              knowledge_ids=[kbs[n] for n in tpl["knowledge"] if n in kbs], starters=list(tpl["starters"]))
    db.add(a)
    db.flush()
    for c in tpl["evals"]:
        db.add(EvalCase(agent_id=a.id, name=c["name"], prompt=c["prompt"], expect=c["expect"]))
    db.commit()
    return _out(db, a, _default_name(db))


# =============================================================== agents
@router.get("/agents")
def list_agents(db: Session = Depends(get_db)):
    dn = _default_name(db)
    return [_out(db, a, dn) for a in db.scalars(select(Agent).order_by(Agent.updated_at.desc()))]


@router.post("/agents", status_code=201)
def create_agent(body: AgentIn, db: Session = Depends(get_db)):
    data = body.model_dump()
    _refs(db, data)
    a = Agent(**data)
    db.add(a)
    db.commit()
    return _out(db, a, _default_name(db))


@router.get("/agents/{aid}")
def get_agent(aid: str, db: Session = Depends(get_db)):
    a = db.get(Agent, aid) or _404("agent")
    return _out(db, a, _default_name(db))


@router.put("/agents/{aid}")
def update_agent(aid: str, body: AgentUpdate, db: Session = Depends(get_db)):
    a = db.get(Agent, aid) or _404("agent")
    data = body.model_dump(exclude_unset=True)
    clear = data.pop("clear_model", False)
    _refs(db, data)
    for k, v in data.items():
        if v is not None or k in ("max_tokens", "model_id"):
            setattr(a, k, v)
    if clear:
        a.model_id = None
    db.commit()
    return _out(db, a, _default_name(db))


@router.delete("/agents/{aid}", status_code=204)
def delete_agent(aid: str, db: Session = Depends(get_db)):
    a = db.get(Agent, aid) or _404("agent")
    for model in (EvalCase, EvalRun, AgentVersion, ChatSession):
        for row in db.scalars(select(model).where(model.agent_id == aid)):
            if model is ChatSession:
                for m in db.scalars(select(ChatMessage).where(ChatMessage.session_id == row.id)):
                    db.delete(m)
            db.delete(row)
    db.delete(a)
    db.commit()


@router.post("/agents/{aid}/duplicate", status_code=201)
def duplicate_agent(aid: str, db: Session = Depends(get_db)):
    a = db.get(Agent, aid) or _404("agent")
    snap = versions.snapshot(a)
    snap["name"] = f"{a.name} (copy)"[:120]
    b = Agent(**snap)
    db.add(b)
    db.flush()
    for c in db.scalars(select(EvalCase).where(EvalCase.agent_id == aid)):
        db.add(EvalCase(agent_id=b.id, name=c.name, prompt=c.prompt, expect=c.expect))
    db.commit()
    return _out(db, b, _default_name(db))


# =============================================================== versions
@router.get("/agents/{aid}/versions")
def list_versions(aid: str, db: Session = Depends(get_db)):
    a = db.get(Agent, aid) or _404("agent")
    rows = list(db.scalars(select(AgentVersion).where(AgentVersion.agent_id == aid).order_by(AgentVersion.version.desc())))
    out = []
    for i, v in enumerate(rows):
        prev = rows[i + 1].snapshot if i + 1 < len(rows) else {}
        out.append({"id": v.id, "version": v.version, "note": v.note, "created_at": v.created_at, "live": v.version == a.published_version,
                    "changed": versions.changed_fields(prev, v.snapshot) if prev else ["first release"], "snapshot": v.snapshot})
    return out


@router.post("/agents/{aid}/publish", status_code=201)
def publish(aid: str, body: PublishIn | None = None, db: Session = Depends(get_db)):
    a = db.get(Agent, aid) or _404("agent")
    try:
        runs.build_config(db, versions.snapshot(a))
    except runs.ConfigError as e:
        if e.code == "no_tools":
            raise HTTPException(422, e.message)
    v = versions.publish(db, a, body.note if body else "")
    return {"version": v.version, "agent": _out(db, a, _default_name(db))}


@router.post("/agents/{aid}/versions/{version}/restore")
def restore(aid: str, version: int, db: Session = Depends(get_db)):
    a = db.get(Agent, aid) or _404("agent")
    try:
        versions.restore(db, a, version)
    except LookupError as e:
        raise HTTPException(404, str(e))
    return _out(db, a, _default_name(db))


# =============================================================== chat
def _sse(events):
    for ev in events:
        yield f"data: {json.dumps(ev, default=str)}\n\n"


@router.post("/agents/{aid}/chat")
def chat(aid: str, body: ChatIn, db: Session = Depends(get_db)):
    if db.get(Agent, aid) is None:
        _404("agent")
    return StreamingResponse(_sse(runs.stream_turn(aid, body.message, body.session_id, source="playground")), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.post("/agents/{aid}/invoke")
def invoke(aid: str, body: ChatIn, db: Session = Depends(get_db)):
    if db.get(Agent, aid) is None:
        _404("agent")
    out = runs.invoke(aid, body.message, body.session_id, source="api", persist_chat=bool(body.session_id))
    if out["error"] and not out["text"]:
        code = out["error"]["code"]
        raise HTTPException(409 if code in ("no_model", "no_key", "no_tools") else 401 if code == "auth" else 502, out["error"]["message"])
    return out


@router.get("/agents/{aid}/sessions")
def sessions(aid: str, db: Session = Depends(get_db)):
    rows = db.scalars(select(ChatSession).where(ChatSession.agent_id == aid).order_by(ChatSession.created_at.desc()).limit(30))
    return [{"id": s.id, "title": s.title, "created_at": s.created_at} for s in rows]


@router.get("/sessions/{sid}")
def session_messages(sid: str, db: Session = Depends(get_db)):
    s = db.get(ChatSession, sid) or _404("conversation")
    msgs = db.scalars(select(ChatMessage).where(ChatMessage.session_id == sid).order_by(ChatMessage.created_at))
    return {"id": s.id, "agent_id": s.agent_id, "title": s.title, "messages": [{"id": m.id, "role": m.role, "content": m.content, "run_id": m.run_id, "created_at": m.created_at} for m in msgs]}


@router.delete("/sessions/{sid}", status_code=204)
def delete_session(sid: str, db: Session = Depends(get_db)):
    s = db.get(ChatSession, sid) or _404("conversation")
    for m in db.scalars(select(ChatMessage).where(ChatMessage.session_id == sid)):
        db.delete(m)
    db.delete(s)
    db.commit()


# =============================================================== runs
@router.get("/runs")
def list_runs(agent_id: str | None = None, status: str | None = None, source: str | None = None, q: str | None = None, limit: int = Query(50, ge=1, le=200),
              offset: int = Query(0, ge=0), db: Session = Depends(get_db)):
    stmt = select(Run)
    for col, val in ((Run.agent_id, agent_id), (Run.status, status), (Run.source, source)):
        if val:
            stmt = stmt.where(col == val)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(Run.input.ilike(like), Run.output.ilike(like), Run.agent_name.ilike(like)))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(Run.created_at.desc()).limit(limit).offset(offset))
    return {"total": total, "items": [RunSummary.model_validate(r) for r in rows]}


@router.get("/runs/{rid}", response_model=RunDetail)
def get_run(rid: str, db: Session = Depends(get_db)):
    return db.get(Run, rid) or _404("run")


# =============================================================== evaluations
@router.get("/agents/{aid}/evals/cases", response_model=list[EvalCaseOut])
def list_cases(aid: str, db: Session = Depends(get_db)):
    return list(db.scalars(select(EvalCase).where(EvalCase.agent_id == aid).order_by(EvalCase.created_at)))


@router.post("/agents/{aid}/evals/cases", response_model=EvalCaseOut, status_code=201)
def add_case(aid: str, body: EvalCaseIn, db: Session = Depends(get_db)):
    if db.get(Agent, aid) is None:
        _404("agent")
    c = EvalCase(agent_id=aid, name=body.name.strip(), prompt=body.prompt.strip(), expect=evals.clean_expect(body.expect))
    db.add(c)
    db.commit()
    return c


@router.put("/evals/cases/{cid}", response_model=EvalCaseOut)
def update_case(cid: str, body: EvalCaseIn, db: Session = Depends(get_db)):
    c = db.get(EvalCase, cid) or _404("test case")
    c.name, c.prompt, c.expect = body.name.strip(), body.prompt.strip(), evals.clean_expect(body.expect)
    db.commit()
    return c


@router.delete("/evals/cases/{cid}", status_code=204)
def delete_case(cid: str, db: Session = Depends(get_db)):
    c = db.get(EvalCase, cid) or _404("test case")
    db.delete(c)
    db.commit()


@router.post("/agents/{aid}/evals/run", response_model=EvalRunOut, status_code=202)
def run_evals(aid: str, db: Session = Depends(get_db)):
    a = db.get(Agent, aid) or _404("agent")
    try:
        return evals.start(db, a)
    except ValueError as e:
        raise HTTPException(409, str(e))


@router.get("/agents/{aid}/evals/runs", response_model=list[EvalRunOut])
def list_eval_runs(aid: str, db: Session = Depends(get_db)):
    return list(db.scalars(select(EvalRun).where(EvalRun.agent_id == aid).order_by(EvalRun.created_at.desc()).limit(10)))


@router.get("/evals/runs/{rid}", response_model=EvalRunOut)
def get_eval_run(rid: str, db: Session = Depends(get_db)):
    return db.get(EvalRun, rid) or _404("evaluation")


# =============================================================== export
@router.get("/agents/{aid}/export/preview")
def export_preview(aid: str, version: int | None = None, db: Session = Depends(get_db)):
    a = db.get(Agent, aid) or _404("agent")
    try:
        _, _, manifest = exporter.build(db, a, version)
    except LookupError as e:
        raise HTTPException(404, str(e))
    return manifest


@router.get("/agents/{aid}/export")
def export_zip(aid: str, version: int | None = None, db: Session = Depends(get_db)):
    a = db.get(Agent, aid) or _404("agent")
    try:
        name, data, _ = exporter.build(db, a, version)
    except LookupError as e:
        raise HTTPException(404, str(e))
    return Response(content=data, media_type="application/zip", headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}", "Cache-Control": "no-store"})
