"""Registries: model providers, models, tools and guardrails."""
from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.models import Agent, Guardrail, LLMModel, Provider, Tool
from app.runtime import guardrails as gr
from app.runtime.agent_runtime import ToolRunner, ToolSpec
from app.schemas import (CurlIn, GuardrailIn, GuardrailOut, GuardrailTryIn, GuardrailUpdate, ModelDetectIn, ModelIn, ModelOut, ModelUpdate, ProviderIn, ProviderOut,
                         ProviderUpdate, TestModelIn, TestOut, ToolIn, ToolOut, ToolTestIn, ToolUpdate)
from app.services import providers, toolbox
from app.services.dataset import get_dataset

router = APIRouter(prefix="/api", tags=["registry"])


def bad(message: str, code: int = 422) -> HTTPException:
    return HTTPException(code, message)


def _missing(what: str):
    raise HTTPException(404, f"That {what} no longer exists.")


def _agents(db: Session) -> list[Agent]:
    return list(db.scalars(select(Agent)))


# =============================================================== providers
def _provider_out(db: Session, p: Provider) -> ProviderOut:
    n = db.scalar(select(func.count(LLMModel.id)).where(LLMModel.provider_id == p.id)) or 0
    return ProviderOut(id=p.id, name=p.name, type=p.type, label=providers.LABELS.get(p.type, p.type), credentials=providers.masked_credentials(p), status=p.status,
                       last_error=p.last_error, last_tested_at=p.last_tested_at, created_at=p.created_at, model_count=n)


@router.get("/providers/catalog")
def provider_catalog():
    return providers.catalog_public()


@router.get("/providers", response_model=list[ProviderOut])
def list_providers(db: Session = Depends(get_db)):
    return [_provider_out(db, p) for p in db.scalars(select(Provider).order_by(Provider.created_at))]


@router.post("/providers", response_model=ProviderOut, status_code=201)
def create_provider(body: ProviderIn, db: Session = Depends(get_db)):
    try:
        creds = providers.merge_credentials(body.type, body.credentials)
    except ValueError as e:
        raise bad(str(e))
    p = Provider(name=body.name.strip(), type=body.type, credentials=creds)
    db.add(p)
    db.flush()
    for mid in dict.fromkeys(m.strip() for m in body.models if m.strip()):
        providers.create_model(db, p, mid)
    db.commit()
    return _provider_out(db, p)


@router.put("/providers/{pid}", response_model=ProviderOut)
def update_provider(pid: str, body: ProviderUpdate, db: Session = Depends(get_db)):
    p = db.get(Provider, pid) or _missing("provider")
    if body.name:
        p.name = body.name.strip()
    if body.credentials is not None:
        try:
            p.credentials = providers.merge_credentials(p.type, body.credentials, p.credentials)
        except ValueError as e:
            raise bad(str(e))
        p.status, p.last_error = "untested", None
    db.commit()
    return _provider_out(db, p)


@router.delete("/providers/{pid}", status_code=204)
def delete_provider(pid: str, db: Session = Depends(get_db)):
    p = db.get(Provider, pid) or _missing("provider")
    models = list(db.scalars(select(LLMModel).where(LLMModel.provider_id == pid)))
    ids = {m.id for m in models}
    for a in _agents(db):
        if a.model_id in ids:
            a.model_id = None
    for m in models:  # remove dependent rows explicitly
        db.delete(m)
    db.delete(p)
    db.commit()
    if db.scalar(select(LLMModel.id).where(LLMModel.is_default.is_(True))) is None:
        first = providers.default_model(db)
        if first:
            first.is_default = True
            db.commit()


@router.post("/providers/{pid}/test", response_model=TestOut)
def test_provider(pid: str, body: TestModelIn | None = None, db: Session = Depends(get_db)):
    p = db.get(Provider, pid) or _missing("provider")
    model_id = (body.model_id if body else None) or db.scalar(select(LLMModel.model_id).where(LLMModel.provider_id == pid, LLMModel.enabled.is_(True)).limit(1))
    result = providers.test_provider(p, model_id)
    providers.record_test(db, p, result)
    return result


# =============================================================== models
def _model_out(db: Session, m: LLMModel, p: Provider | None = None, usage: dict | None = None) -> ModelOut:
    p = p or db.get(Provider, m.provider_id)
    return ModelOut(id=m.id, provider_id=m.provider_id, provider_name=p.name, provider_type=p.type, provider_label=providers.LABELS.get(p.type, p.type), provider_status=p.status,
                    model_id=m.model_id, litellm_model=providers.litellm_name(p.type, m.model_id), name=m.name, description=m.description, context_window=m.context_window,
                    max_output_tokens=m.max_output_tokens, supports_tools=m.supports_tools, cost_in=m.cost_in, cost_out=m.cost_out, enabled=m.enabled, is_default=m.is_default,
                    agents_using=(usage or {}).get(m.id, 0))


def _model_usage(db: Session) -> dict:
    out: dict = {}
    for a in _agents(db):
        if a.model_id:
            out[a.model_id] = out.get(a.model_id, 0) + 1
    return out


@router.get("/models", response_model=list[ModelOut])
def list_models(db: Session = Depends(get_db)):
    usage, provs = _model_usage(db), {p.id: p for p in db.scalars(select(Provider))}
    return [_model_out(db, m, provs[m.provider_id], usage) for m in db.scalars(select(LLMModel).order_by(LLMModel.created_at)) if m.provider_id in provs]


@router.post("/models/detect")
def detect_model(body: ModelDetectIn, db: Session = Depends(get_db)):
    """Look a model id up in the model library: context window, limits, tool support and list price."""
    p = db.get(Provider, body.provider_id) or _missing("provider")
    info = providers.model_info(p.type, body.model_id)
    return {"found": bool(info), "litellm_model": providers.litellm_name(p.type, body.model_id), **info}


@router.post("/models", response_model=ModelOut, status_code=201)
def create_model(body: ModelIn, db: Session = Depends(get_db)):
    p = db.get(Provider, body.provider_id) or _missing("provider")
    if db.scalar(select(LLMModel.id).where(LLMModel.provider_id == p.id, LLMModel.model_id == body.model_id.strip())):
        raise bad("That model is already registered for this provider.", 409)
    m = providers.create_model(db, p, body.model_id, body.name, **body.model_dump(exclude={"provider_id", "model_id", "name"}))
    db.commit()
    return _model_out(db, m, p)


@router.put("/models/{mid}", response_model=ModelOut)
def update_model(mid: str, body: ModelUpdate, db: Session = Depends(get_db)):
    m = db.get(LLMModel, mid) or _missing("model")
    for k, v in body.model_dump(exclude_unset=True).items():
        if v is not None or k in ("context_window", "max_output_tokens", "cost_in", "cost_out"):
            setattr(m, k, v)
    if m.is_default and not m.enabled:
        m.is_default = False
        db.flush()
        nxt = providers.default_model(db)
        if nxt and nxt.id != m.id:
            nxt.is_default = True
    db.commit()
    return _model_out(db, m)


@router.post("/models/{mid}/default", response_model=ModelOut)
def make_default(mid: str, db: Session = Depends(get_db)):
    m = db.get(LLMModel, mid) or _missing("model")
    if not m.enabled:
        raise bad("Enable the model before making it the default.")
    providers.set_default(db, m)
    db.commit()
    return _model_out(db, m)


@router.delete("/models/{mid}", status_code=204)
def delete_model(mid: str, db: Session = Depends(get_db)):
    m = db.get(LLMModel, mid) or _missing("model")
    for a in _agents(db):
        if a.model_id == mid:
            a.model_id = None
    was_default = m.is_default
    db.delete(m)
    db.commit()
    if was_default:
        nxt = providers.default_model(db)
        if nxt:
            nxt.is_default = True
            db.commit()


@router.post("/models/{mid}/test", response_model=TestOut)
def test_model(mid: str, db: Session = Depends(get_db)):
    m = db.get(LLMModel, mid) or _missing("model")
    p = db.get(Provider, m.provider_id)
    result = providers.test_provider(p, m.model_id)
    providers.record_test(db, p, result)
    return result


# =============================================================== tools
def _tool_out(t: Tool, usage: dict[str, int]) -> ToolOut:
    cfg = toolbox.mask_config(t.config) if t.kind == "http" else (t.config or {})
    return ToolOut(id=t.id, key=t.key, name=t.name, kind=t.kind, category=t.category, description=t.description, parameters=t.parameters or {}, config=cfg, enabled=t.enabled,
                   agents_using=usage.get(t.key, 0), created_at=t.created_at)


def _tool_usage(db: Session) -> dict[str, int]:
    out: dict[str, int] = {}
    for a in _agents(db):
        for k in a.tools or []:
            out[k] = out.get(k, 0) + 1
        if a.knowledge_ids:
            out["search_knowledge"] = out.get("search_knowledge", 0) + 1
    return out


@router.get("/tools", response_model=list[ToolOut])
def list_tools(db: Session = Depends(get_db)):
    usage = _tool_usage(db)
    return [_tool_out(t, usage) for t in db.scalars(select(Tool).order_by(Tool.kind, Tool.category, Tool.name))]


def _clean_tool(params: dict, cfg: dict) -> tuple[dict, dict]:
    try:
        schema = toolbox.validate_schema(params)
        return schema, toolbox.validate_http_config(cfg, schema)
    except ValueError as e:
        raise bad(str(e))


@router.post("/tools", response_model=ToolOut, status_code=201)
def create_tool(body: ToolIn, db: Session = Depends(get_db)):
    if not toolbox.KEY_RE.match(body.key):
        raise bad("The tool key must be lowercase letters, digits and underscores, starting with a letter (for example weather_lookup).")
    if db.scalar(select(Tool.id).where(Tool.key == body.key)):
        raise bad(f"A tool with the key '{body.key}' already exists.", 409)
    schema, cfg = _clean_tool(body.parameters, body.config)
    t = Tool(key=body.key, name=body.name.strip(), kind="http", category=body.category.strip() or "Custom", description=body.description.strip(), parameters=schema,
             config=toolbox.protect_config(cfg), enabled=body.enabled)
    db.add(t)
    db.commit()
    return _tool_out(t, {})


@router.put("/tools/{tid}", response_model=ToolOut)
def update_tool(tid: str, body: ToolUpdate, db: Session = Depends(get_db)):
    t = db.get(Tool, tid) or _missing("tool")
    if t.kind != "http":
        if set(body.model_dump(exclude_unset=True)) - {"enabled"}:
            raise bad("Built-in tools can only be switched on or off.")
        if body.enabled is not None:
            t.enabled = body.enabled
    else:
        params = body.parameters if body.parameters is not None else t.parameters
        cfg_in = body.config if body.config is not None else toolbox.mask_config(t.config)
        schema, cfg = _clean_tool(params, cfg_in)
        t.parameters, t.config = schema, toolbox.protect_config(cfg, t.config)
        for k in ("name", "category", "description", "enabled"):
            v = getattr(body, k)
            if v is not None:
                setattr(t, k, v.strip() if isinstance(v, str) else v)
    db.commit()
    return _tool_out(t, _tool_usage(db))


@router.delete("/tools/{tid}", status_code=204)
def delete_tool(tid: str, db: Session = Depends(get_db)):
    t = db.get(Tool, tid) or _missing("tool")
    if t.kind != "http":
        raise bad("Built-in tools cannot be deleted. Switch them off instead.", 409)
    for a in _agents(db):
        if t.key in (a.tools or []):
            a.tools = [k for k in a.tools if k != t.key]
    db.delete(t)
    db.commit()


def _run_draft(db: Session, t: Tool | None, body: ToolTestIn) -> dict:
    if t is not None and body.config is None and body.parameters is None:
        return toolbox.run_tool(db, t, body.args)
    params = body.parameters if body.parameters is not None else (t.parameters if t else {"type": "object", "properties": {}})
    cfg_in = body.config if body.config is not None else (toolbox.mask_config(t.config) if t else {})
    schema, cfg = _clean_tool(params, cfg_in)
    cfg = toolbox.reveal_config(toolbox.protect_config(cfg, t.config if t else None))
    spec = ToolSpec(name=t.key if t else "draft_tool", description="draft", parameters=schema, kind="http", config=cfg)
    t0 = time.monotonic()
    result = ToolRunner(dataset=get_dataset(), allow_private=settings.allow_private_tool_hosts)(spec, body.args)
    return {"ok": "error" not in result, "result": result, "latency_ms": int((time.monotonic() - t0) * 1000)}


@router.post("/tools/test-draft")
def test_draft_tool(body: ToolTestIn, db: Session = Depends(get_db)):
    if body.config is None:
        raise bad("Send the tool configuration to test.")
    return _run_draft(db, None, body)


@router.post("/tools/import-curl")
def import_curl(body: CurlIn):
    try:
        cfg = toolbox.parse_curl(body.command)
    except ValueError as e:
        raise bad(str(e))
    return {"config": toolbox.mask_config(cfg), "placeholders": sorted(toolbox._placeholders(cfg))}


@router.post("/tools/{tid}/test")
def test_tool(tid: str, body: ToolTestIn, db: Session = Depends(get_db)):
    t = db.get(Tool, tid) or _missing("tool")
    if t.kind == "knowledge":
        raise bad("Attach a knowledge base to an agent to use knowledge search.")
    return _run_draft(db, t, body)


# =============================================================== guardrails
def _guard_dict(g: GuardrailIn | Guardrail) -> dict:
    return {"key": g.key, "name": g.name, "type": g.type, "stages": list(g.stages or []), "action": g.action, "config": g.config or {}, "enabled": True}


def _guard_usage(db: Session) -> dict[str, int]:
    out: dict[str, int] = {}
    for a in _agents(db):
        for k in a.guardrails or []:
            out[k] = out.get(k, 0) + 1
    return out


def _guard_out(g: Guardrail, usage: dict[str, int]) -> GuardrailOut:
    out = GuardrailOut.model_validate(g)
    out.agents_using = usage.get(g.key, 0)
    return out


def _check_guard(d: dict) -> dict:
    if d["type"] == "prompt_policy":
        d["stages"], d["action"] = [], "warn"
    try:
        gr.validate(d)
    except ValueError as e:
        raise bad(str(e))
    return d


@router.get("/guardrails", response_model=list[GuardrailOut])
def list_guardrails(db: Session = Depends(get_db)):
    usage = _guard_usage(db)
    return [_guard_out(g, usage) for g in db.scalars(select(Guardrail).order_by(Guardrail.builtin.desc(), Guardrail.name))]


@router.post("/guardrails", response_model=GuardrailOut, status_code=201)
def create_guardrail(body: GuardrailIn, db: Session = Depends(get_db)):
    if not toolbox.KEY_RE.match(body.key):
        raise bad("The key must be lowercase letters, digits and underscores, starting with a letter.")
    if db.scalar(select(Guardrail.id).where(Guardrail.key == body.key)):
        raise bad(f"A guardrail with the key '{body.key}' already exists.", 409)
    d = _check_guard(_guard_dict(body))
    g = Guardrail(key=body.key, name=body.name.strip(), description=body.description, type=body.type, stages=d["stages"], action=d["action"], config=body.config, enabled=body.enabled)
    db.add(g)
    db.commit()
    return _guard_out(g, {})


@router.put("/guardrails/{gid}", response_model=GuardrailOut)
def update_guardrail(gid: str, body: GuardrailUpdate, db: Session = Depends(get_db)):
    g = db.get(Guardrail, gid) or _missing("guardrail")
    patch = body.model_dump(exclude_unset=True)
    merged = {"key": g.key, "name": patch.get("name") or g.name, "type": g.type, "stages": patch.get("stages", g.stages), "action": patch.get("action", g.action), "config": patch.get("config", g.config)}
    d = _check_guard(merged)
    g.name, g.stages, g.action, g.config = merged["name"].strip(), d["stages"], d["action"], merged["config"]
    if body.description is not None:
        g.description = body.description
    if body.enabled is not None:
        g.enabled = body.enabled
    db.commit()
    return _guard_out(g, _guard_usage(db))


@router.delete("/guardrails/{gid}", status_code=204)
def delete_guardrail(gid: str, db: Session = Depends(get_db)):
    g = db.get(Guardrail, gid) or _missing("guardrail")
    if g.builtin:
        raise bad("Built-in guardrails cannot be deleted. Switch them off instead.", 409)
    for a in _agents(db):
        if g.key in (a.guardrails or []):
            a.guardrails = [k for k in a.guardrails if k != g.key]
    db.delete(g)
    db.commit()


def _try(d: dict, body: GuardrailTryIn) -> dict:
    if d["type"] == "prompt_policy":
        return {"kind": "policy", "applied": False, "policy": d["config"].get("prompt", ""),
                "message": "This is an instruction policy. It is added to the agent's system prompt and followed by the model, rather than applied as a filter."}
    res = gr.apply(body.text, [d], body.stage)
    return {"kind": "filter", "stage": body.stage, "blocked": res.blocked, "triggered": bool(res.events), "matches": sum(e["matches"] for e in res.events),
            "output": res.message if res.blocked else res.text, "events": res.events}


@router.post("/guardrails/try")
def try_draft(body: GuardrailTryIn):
    if body.guardrail is None:
        raise bad("Send the guardrail to try.")
    return _try(_check_guard(_guard_dict(body.guardrail)), body)


@router.post("/guardrails/{gid}/try")
def try_guardrail(gid: str, body: GuardrailTryIn, db: Session = Depends(get_db)):
    g = db.get(Guardrail, gid) or _missing("guardrail")
    return _try(_guard_dict(g), body)
