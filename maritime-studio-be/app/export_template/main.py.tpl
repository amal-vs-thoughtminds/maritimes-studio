"""Maritime agent app, packaged by Maritime Agent Studio. Edit it freely.

  GET  /              chat page
  GET  /health        liveness and configuration summary
  GET  /agent         what this agent is: instructions, tools, guardrails
  POST /chat          {"message": "...", "history": [{"role": "user", "content": "..."}], "stream": false}
  GET  /tools         tool catalogue
  POST /tools/{name}  run one tool directly with JSON arguments (no model needed)
  GET  /docs          interactive API documentation
"""
from __future__ import annotations

import json
import os
import secrets
import threading
from datetime import datetime, timezone
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

from runtime import maritime_core
from runtime.agent_runtime import AgentConfig, ToolRunner, load_litellm, run_stream
from runtime.knowledge import KnowledgeIndex

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
STATIC = Path(__file__).resolve().parent / "static"
_write_lock = threading.Lock()


def load_agent() -> AgentConfig:
    cfg = AgentConfig.from_dict(json.loads((ROOT / "agent.json").read_text(encoding="utf-8")))
    m = cfg.model
    m.model = os.getenv("MODEL") or m.model  # any LiteLLM model string, e.g. gemini/gemini-2.5-flash
    m.api_base = os.getenv("MODEL_API_BASE") or m.api_base
    m.api_key = os.getenv("MODEL_API_KEY") or m.api_key  # otherwise LiteLLM reads the provider's own variable (OPENAI_API_KEY, GEMINI_API_KEY ...)
    if os.getenv("TEMPERATURE"):
        m.temperature = float(os.environ["TEMPERATURE"])
    if os.getenv("MAX_TOKENS"):
        m.max_tokens = int(os.environ["MAX_TOKENS"])
    return cfg


def _incident_sink(rec: dict) -> None:
    """Keep incidents logged by the agent across restarts."""
    try:
        DATA.mkdir(exist_ok=True)
        with _write_lock, open(DATA / "incidents.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({**rec, "reported_at": rec["reported_at"].isoformat()}, default=str) + "\n")
    except OSError:
        pass  # read-only volume: incidents stay in memory for this run


def load_dataset() -> maritime_core.Dataset | None:
    path = DATA / "maritime.json"
    if not path.exists():
        return None
    ds = maritime_core.Dataset.from_json(str(path), rebase=True, incident_sink=_incident_sink)  # timestamps are shifted so the data starts "now"
    log = DATA / "incidents.jsonl"
    if log.exists():
        for line in log.read_text(encoding="utf-8").splitlines():
            try:
                rec = json.loads(line)
                rec["reported_at"] = maritime_core.parse_dt(rec["reported_at"])
                ds.t["incidents"].append(rec)
            except (ValueError, KeyError):
                continue
    return ds


def load_knowledge() -> KnowledgeIndex | None:
    path = DATA / "knowledge.json"
    return KnowledgeIndex(json.loads(path.read_text(encoding="utf-8"))) if path.exists() else None


AGENT = load_agent()
RUNNER = ToolRunner(dataset=load_dataset(), kb=load_knowledge(), allow_private=os.getenv("ALLOW_PRIVATE_TOOL_HOSTS", "").lower() in ("1", "true", "yes"))
TOOLS = {t.name: t for t in AGENT.tools}

app = FastAPI(title=AGENT.name, description=AGENT.description or "Maritime agent", version="1.0.0")


def require_token(authorization: str | None = Header(default=None)) -> None:
    expected = os.getenv("AGENT_API_TOKEN")
    if expected and not secrets.compare_digest((authorization or "").removeprefix("Bearer ").strip(), expected):
        raise HTTPException(401, "Send the access token as 'Authorization: Bearer <token>'.")


class Msg(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(max_length=20000)


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=20000)
    history: list[Msg] = Field(default_factory=list, max_length=40)
    stream: bool = False


def _model_ready() -> bool:
    if AGENT.model.api_key or AGENT.model.provider == "ollama" or AGENT.model.model.startswith(("ollama", "ollama_chat")):
        return True
    try:
        return bool(load_litellm().validate_environment(AGENT.model.model).get("keys_in_environment"))
    except Exception:
        return False


@app.get("/", include_in_schema=False)
def home():
    return FileResponse(STATIC / "index.html")


@app.get("/health")
def health():
    return {"status": "ok", "agent": AGENT.name, "model": AGENT.model.model, "model_ready": _model_ready(), "tools": list(TOOLS), "auth_required": bool(os.getenv("AGENT_API_TOKEN")),
            "time_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")}


@app.get("/agent", dependencies=[Depends(require_token)])
def agent_card():
    return {"name": AGENT.name, "description": AGENT.description, "instructions": AGENT.system_prompt, "model": AGENT.model.model, "starters": AGENT.meta.get("starters", []),
            "tools": [{"name": t.name, "label": t.label or t.name, "kind": t.kind, "description": t.description} for t in AGENT.tools],
            "guardrails": [{"name": g.get("name"), "type": g["type"], "stages": g.get("stages", []), "action": g.get("action")} for g in AGENT.guardrails]}


@app.get("/tools", dependencies=[Depends(require_token)])
def tools():
    return [{"name": t.name, "label": t.label or t.name, "kind": t.kind, "description": t.description, "parameters": t.parameters} for t in AGENT.tools]


@app.post("/tools/{name}", dependencies=[Depends(require_token)])
def run_tool(name: str, args: dict | None = None):
    spec = TOOLS.get(name)
    if spec is None:
        raise HTTPException(404, f"No tool named '{name}'. See GET /tools.")
    return RUNNER(spec, args or {})


@app.post("/chat", dependencies=[Depends(require_token)])
def chat(body: ChatIn):
    messages = [*[m.model_dump() for m in body.history], {"role": "user", "content": body.message}]
    if body.stream:
        def sse():
            for ev in run_stream(AGENT, messages, RUNNER):
                yield f"data: {json.dumps(ev, default=str)}\n\n"
        return StreamingResponse(sse(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
    out: dict = {"text": "", "tool_calls": [], "guardrails": [], "usage": None, "blocked": False, "error": None}
    pending: dict[str, dict] = {}
    for ev in run_stream(AGENT, messages, RUNNER):
        t = ev["type"]
        if t == "tool_call":
            pending[ev["id"]] = {"name": ev["name"], "args": ev["args"], "result": None, "ms": 0}
            out["tool_calls"].append(pending[ev["id"]])
        elif t == "tool_result" and ev["id"] in pending:
            pending[ev["id"]].update(result=ev["result"], ms=ev["ms"])
        elif t == "guardrail":
            out["guardrails"].append(ev)
        elif t == "final":
            out.update(text=ev["text"], usage=ev["usage"], blocked=ev["blocked"], latency_ms=ev["latency_ms"])
        elif t == "error":
            out["error"] = {"code": ev["code"], "message": ev["message"]}
    if out["error"]:
        code = out["error"]["code"]
        raise HTTPException(401 if code == "auth" else 400 if code in ("no_tools", "bad_request", "context_length") else 502, out["error"]["message"])
    return out
