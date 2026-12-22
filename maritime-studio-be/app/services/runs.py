"""Running agents: build the runtime configuration from the database, stream events, and record every run."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Iterator

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.db import SessionLocal
from app.models import Agent, ChatMessage, ChatSession, Guardrail, Run
from app.runtime.agent_runtime import AgentConfig, run_stream
from app.services import llm_config, toolbox
from app.services.llm_config import ConfigError
from app.services.versions import snapshot

DEFAULT_INSTRUCTIONS = "You are a maritime operations assistant. Be precise, state your assumptions, and say when you do not know."
HISTORY_LIMIT = 20


def guardrail_dicts(db: Session, keys: list[str]) -> list[dict]:
    if not keys:
        return []
    rows = {g.key: g for g in db.scalars(select(Guardrail).where(Guardrail.key.in_(keys), Guardrail.enabled.is_(True)))}
    return [{"key": g.key, "name": g.name, "type": g.type, "stages": g.stages, "action": g.action, "config": g.config, "enabled": True} for k in keys if (g := rows.get(k))]


def build_config(db: Session, spec: dict) -> tuple[AgentConfig, dict]:
    """Resolve a stored agent (or a version snapshot) into the runtime's AgentConfig. Raises ConfigError when it cannot run yet."""
    model_cfg, model, provider = llm_config.model_config(db, spec.get("model_id"), spec.get("temperature"), spec.get("max_tokens"))
    tools = toolbox.agent_tool_specs(db, spec.get("tools") or [], spec.get("knowledge_ids") or [])
    if tools and not model.supports_tools:
        raise ConfigError("no_tools", f"{model.name} does not support tool calling. Choose a model that does, or remove the agent's tools.")
    cfg = AgentConfig(name=spec["name"], description=spec.get("description", ""), system_prompt=(spec.get("instructions") or "").strip() or DEFAULT_INSTRUCTIONS,
                      model=model_cfg, tools=tools, guardrails=guardrail_dicts(db, spec.get("guardrails") or []), max_rounds=settings.max_tool_rounds,
                      meta={"category": spec.get("category", ""), "starters": spec.get("starters") or []})
    return cfg, {"model": model, "provider": provider}


def _trace(ev: dict) -> dict:
    return {k: v for k, v in ev.items() if k != "type"} | {"type": ev["type"]}


def _history(db: Session, session_id: str) -> list[dict]:
    rows = list(db.scalars(select(ChatMessage).where(ChatMessage.session_id == session_id).order_by(ChatMessage.created_at.desc()).limit(HISTORY_LIMIT)))
    return [{"role": m.role, "content": m.content} for m in reversed(rows)]


def stream_turn(agent_id: str, text: str, session_id: str | None = None, source: str = "playground", persist_chat: bool = True,
                spec_override: dict | None = None) -> Iterator[dict]:
    """Run one user turn and yield runtime events. A Run row is written however the turn ends."""
    db = SessionLocal()
    run_id, started = str(uuid.uuid4()), datetime.now(timezone.utc)
    trace: list[dict] = []
    final = error = None
    model_label = provider_type = ""
    session: ChatSession | None = None
    agent_name = ""
    cancelled = True
    try:
        agent = db.get(Agent, agent_id)
        if agent is None:
            yield {"type": "error", "code": "not_found", "message": "That agent no longer exists.", "detail": ""}
            cancelled = False
            return
        agent_name = agent.name
        history: list[dict] = []
        if persist_chat:
            session = db.get(ChatSession, session_id) if session_id else None
            if session is None or session.agent_id != agent.id:
                session = ChatSession(agent_id=agent.id, title=text.strip()[:60] or "New chat")
                db.add(session)
                db.commit()
            history = _history(db, session.id)
        yield {"type": "start", "run_id": run_id, "session_id": session.id if session else None, "agent": agent.name}
        try:
            cfg, ctx = build_config(db, spec_override or snapshot(agent))
        except ConfigError as e:
            error = {"type": "error", "code": e.code, "message": e.message, "detail": ""}
            trace.append(_trace(error))
            yield error
            cancelled = False
            return
        model_label, provider_type = ctx["model"].name, ctx["provider"].type
        runner = toolbox.make_runner(db, (spec_override or snapshot(agent)).get("knowledge_ids") or [])
        for ev in run_stream(cfg, [*history, {"role": "user", "content": text}], runner):
            if ev["type"] != "token":
                trace.append(_trace(ev))
            if ev["type"] == "final":
                final = ev
            elif ev["type"] == "error":
                error = ev
            yield ev
        cancelled = False
    finally:
        try:
            status = "cancelled" if cancelled else "error" if error else "blocked" if final and final.get("blocked") else "success"
            usage = (final or {}).get("usage") or {}
            if not usage:  # failed turns still carry the tokens of the rounds that completed
                pt = sum(t.get("prompt_tokens", 0) for t in trace if t["type"] == "usage")
                ct = sum(t.get("completion_tokens", 0) for t in trace if t["type"] == "usage")
                usage = {"prompt_tokens": pt, "completion_tokens": ct, "cost_usd": sum(t.get("cost_usd") or 0 for t in trace if t["type"] == "usage")}
            out_text = (final or {}).get("text") or (error or {}).get("message", "")
            db.add(Run(id=run_id, agent_id=agent_id, agent_name=agent_name, session_id=session.id if session else None, source=source, status=status, model_label=model_label,
                       provider_type=provider_type, input=text, output=out_text, latency_ms=(final or {}).get("latency_ms") or int((datetime.now(timezone.utc) - started).total_seconds() * 1000),
                       input_tokens=usage.get("prompt_tokens") or 0, output_tokens=usage.get("completion_tokens") or 0, cost_usd=usage.get("cost_usd") or 0.0,
                       tool_count=sum(1 for t in trace if t["type"] == "tool_call"), guardrail_count=sum(1 for t in trace if t["type"] == "guardrail"), trace=trace,
                       error=(error or {}).get("message") if error else None, created_at=started))
            if session is not None:
                db.add(ChatMessage(session_id=session.id, role="user", content=text, run_id=run_id, created_at=started))
                if final and final.get("text"):
                    db.add(ChatMessage(session_id=session.id, role="assistant", content=final["text"], run_id=run_id))
            db.commit()
        finally:
            db.close()


def invoke(agent_id: str, text: str, session_id: str | None = None, source: str = "api", persist_chat: bool = False, spec_override: dict | None = None) -> dict:
    """Run a turn to completion and return a single result (used by the API, evaluations and exports' parity checks)."""
    out: dict = {"run_id": None, "session_id": None, "text": "", "tool_calls": [], "guardrails": [], "usage": None, "blocked": False, "error": None, "latency_ms": 0, "rounds": 0}
    pending: dict[str, dict] = {}
    for ev in stream_turn(agent_id, text, session_id, source, persist_chat, spec_override):
        t = ev["type"]
        if t == "start":
            out.update(run_id=ev["run_id"], session_id=ev["session_id"])
        elif t == "tool_call":
            pending[ev["id"]] = {"name": ev["name"], "args": ev["args"], "result": None, "ms": 0, "ok": None}
            out["tool_calls"].append(pending[ev["id"]])
        elif t == "tool_result" and ev["id"] in pending:
            pending[ev["id"]].update(result=ev["result"], ms=ev["ms"], ok=ev["ok"])
        elif t == "guardrail":
            out["guardrails"].append(ev)
        elif t == "final":
            out.update(text=ev["text"], usage=ev["usage"], blocked=ev["blocked"], latency_ms=ev["latency_ms"], rounds=ev["rounds"])
        elif t == "error":
            out["error"] = {"code": ev["code"], "message": ev["message"]}
    return out
