"""Tools: the built-in maritime catalog, custom HTTP API tools, secret handling and execution."""
from __future__ import annotations

import json
import re
import shlex
import threading
import time
from urllib.parse import parse_qsl, urlsplit, urlunsplit

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import security
from app.config import settings
from app.models import KnowledgeChunk, KnowledgeDoc, Tool
from app.runtime import maritime_core
from app.runtime.agent_runtime import ToolRunner, ToolSpec
from app.runtime.knowledge import KnowledgeIndex
from app.services.dataset import get_dataset

KEY_RE = re.compile(r"^[a-z][a-z0-9_]{1,62}$")
PARAM_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,40}$")
PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
PARAM_TYPES = {"string", "number", "integer", "boolean", "array", "object"}
METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE"}
SENSITIVE_HEADER = re.compile(r"auth|key|token|secret|password|cookie", re.I)
KNOWLEDGE_TOOL = {
    "key": "search_knowledge", "name": "Knowledge search", "category": "Knowledge", "kind": "knowledge",
    "description": "Search the attached knowledge bases for conventions, procedures and reference material. Returns the best matching passages with their document titles.",
    "parameters": {"type": "object", "properties": {"query": {"type": "string", "description": "What to look for"}, "top_k": {"type": "integer", "description": "Passages to return (default 4)"}}, "required": ["query"]},
}


# --------------------------------------------------------------------------- catalog
def sync_builtin_tools(db: Session) -> None:
    """Make the database reflect the built-in tool catalog shipped with the runtime."""
    existing = {t.key: t for t in db.scalars(select(Tool).where(Tool.kind.in_(["builtin", "knowledge"])))}
    items = [{"key": c["key"], "name": c["name"], "category": c["category"], "kind": "builtin", "description": c["description"], "parameters": c["parameters"]} for c in maritime_core.catalog()]
    for item in [*items, KNOWLEDGE_TOOL]:
        row = existing.get(item["key"])
        if row is None:
            row = Tool(key=item["key"], config={}, enabled=True)
            db.add(row)
        for k in ("name", "category", "kind", "description", "parameters"):
            setattr(row, k, item[k])
    db.commit()


# --------------------------------------------------------------------------- validation
def validate_schema(params: dict) -> dict:
    if not isinstance(params, dict) or params.get("type") != "object":
        raise ValueError("Parameters must be an object schema.")
    props = params.get("properties") or {}
    if not isinstance(props, dict) or len(props) > 30:
        raise ValueError("Parameters need a properties object with at most 30 entries.")
    for name, p in props.items():
        if not PARAM_RE.match(name):
            raise ValueError(f"Parameter name '{name}' must use letters, digits and underscores, and start with a letter.")
        if not isinstance(p, dict) or p.get("type") not in PARAM_TYPES:
            raise ValueError(f"Parameter '{name}' needs a type: {', '.join(sorted(PARAM_TYPES))}.")
        if p.get("enum") is not None and (not isinstance(p["enum"], list) or not p["enum"]):
            raise ValueError(f"Parameter '{name}' has an empty list of allowed values.")
    req = params.get("required") or []
    if not isinstance(req, list) or any(r not in props for r in req):
        raise ValueError("Every required parameter must be defined.")
    return {"type": "object", "properties": props, "required": req}


def _placeholders(cfg: dict) -> set[str]:
    texts = [cfg.get("url", ""), *[str(v) for v in (cfg.get("query") or {}).values()], json.dumps(cfg.get("body") or {})]
    return {m for t in texts for m in PLACEHOLDER.findall(t)}


def validate_http_config(cfg: dict, params: dict) -> dict:
    method = (cfg.get("method") or "GET").upper()
    if method not in METHODS:
        raise ValueError(f"Method must be one of {', '.join(sorted(METHODS))}.")
    url = (cfg.get("url") or "").strip()
    parts = urlsplit(url.replace("{", "x").replace("}", "x"))
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError("The URL must start with http:// or https:// and include a host.")
    unknown = _placeholders({**cfg, "url": url}) - set(params.get("properties", {}))
    if unknown:
        raise ValueError(f"The request uses {{{', '.join(sorted(unknown))}}} but no such parameter is defined.")
    auth = cfg.get("auth") or {"type": "none"}
    if auth.get("type", "none") not in ("none", "bearer", "header", "basic"):
        raise ValueError("Authentication must be none, bearer, header or basic.")
    mode = cfg.get("body_mode", "none")
    if mode not in ("none", "args", "template"):
        raise ValueError("Body mode must be none, args or template.")
    timeout = float(cfg.get("timeout_s") or 15)
    if not 1 <= timeout <= 60:
        raise ValueError("The timeout must be between 1 and 60 seconds.")
    return {"method": method, "url": url, "query": {str(k): str(v) for k, v in (cfg.get("query") or {}).items() if str(k).strip()},
            "headers": {str(k): v for k, v in (cfg.get("headers") or {}).items() if str(k).strip()}, "body_mode": mode, "body": cfg.get("body") or {},
            "auth": {k: v for k, v in auth.items() if v not in (None, "")} or {"type": "none"}, "timeout_s": timeout,
            "response_path": (cfg.get("response_path") or "").strip(), "max_chars": int(cfg.get("max_chars") or 6000)}


# --------------------------------------------------------------------------- secrets in tool config
def _secret_slots(cfg: dict):
    auth = cfg.get("auth") or {}
    for k in ("token", "password"):
        if auth.get(k):
            yield auth, k
    for name, v in (cfg.get("headers") or {}).items():
        if isinstance(v, str) and SENSITIVE_HEADER.search(name) and v:
            yield cfg["headers"], name
    for name, v in (cfg.get("query") or {}).items():  # a fixed api_key=... in the query string; {param} values are not secrets
        if isinstance(v, str) and SENSITIVE_HEADER.search(name) and v and not PLACEHOLDER.search(v):
            yield cfg["query"], name


def protect_config(new: dict, old: dict | None = None) -> dict:
    """Encrypt secrets in an incoming config; masked or blank values keep what was stored before."""
    cfg = json.loads(json.dumps(new))
    old = old or {}
    for holder, key in list(_secret_slots(cfg)):
        v = holder[key]
        if security.is_mask(v):
            where = "auth" if holder is cfg.get("auth") else "query" if holder is cfg.get("query") else "headers"
            holder[key] = (old.get(where) or {}).get(key) or ""
        else:
            holder[key] = security.encrypt(v)
    for k in ("token", "password"):  # a blank field in the form means "keep the stored value"
        a, oa = cfg.get("auth") or {}, old.get("auth") or {}
        if cfg.get("auth") is not None and not a.get(k) and oa.get(k) and a.get("type") == oa.get("type"):
            a[k] = oa[k]
    return cfg


def reveal_config(cfg: dict) -> dict:
    out = json.loads(json.dumps(cfg or {}))
    for holder, key in _secret_slots(out):
        holder[key] = security.decrypt(holder[key])
    return out


def mask_config(cfg: dict) -> dict:
    out = json.loads(json.dumps(cfg or {}))
    for holder, key in _secret_slots(out):
        holder[key] = security.mask(holder[key])
    return out


# --------------------------------------------------------------------------- specs and execution
def tool_spec(t: Tool, kb_ids: list[str] | None = None) -> ToolSpec:
    cfg = reveal_config(t.config) if t.kind == "http" else dict(t.config or {})
    if t.kind == "knowledge":
        cfg["kb_ids"] = kb_ids or []
    return ToolSpec(name=t.key, description=t.description or t.name, parameters=t.parameters or {"type": "object", "properties": {}}, kind=t.kind, config=cfg, label=t.name)


def agent_tool_specs(db: Session, keys: list[str], kb_ids: list[str]) -> list[ToolSpec]:
    rows = {t.key: t for t in db.scalars(select(Tool).where(Tool.key.in_([k for k in keys if k != "search_knowledge"]), Tool.enabled.is_(True)))}
    specs = [tool_spec(rows[k]) for k in keys if k in rows]
    if kb_ids:
        kt = db.scalar(select(Tool).where(Tool.key == "search_knowledge"))
        if kt:
            specs.append(tool_spec(kt, kb_ids))
    return specs


_index_cache: dict[tuple, KnowledgeIndex] = {}
_index_lock = threading.Lock()


def knowledge_index(db: Session, kb_ids: list[str]) -> KnowledgeIndex | None:
    if not kb_ids:
        return None
    stamp = db.execute(select(func.count(KnowledgeChunk.id), func.max(KnowledgeChunk.id)).where(KnowledgeChunk.kb_id.in_(kb_ids))).one()
    key = (tuple(sorted(kb_ids)), stamp[0], stamp[1])
    with _index_lock:
        if key not in _index_cache:
            rows = db.execute(select(KnowledgeChunk.kb_id, KnowledgeChunk.text, KnowledgeDoc.title).join(KnowledgeDoc, KnowledgeDoc.id == KnowledgeChunk.doc_id)
                              .where(KnowledgeChunk.kb_id.in_(kb_ids)).order_by(KnowledgeChunk.id)).all()
            if len(_index_cache) >= 8:
                _index_cache.pop(next(iter(_index_cache)))
            _index_cache[key] = KnowledgeIndex([{"kb_id": r[0], "text": r[1], "title": r[2]} for r in rows])
        return _index_cache[key]


def make_runner(db: Session, kb_ids: list[str] | None = None) -> ToolRunner:
    return ToolRunner(dataset=get_dataset(), kb=knowledge_index(db, kb_ids or []), allow_private=settings.allow_private_tool_hosts)


def run_tool(db: Session, t: Tool, args: dict, kb_ids: list[str] | None = None) -> dict:
    t0 = time.monotonic()
    result = make_runner(db, kb_ids)(tool_spec(t, kb_ids), args or {})
    return {"ok": "error" not in result, "result": result, "latency_ms": int((time.monotonic() - t0) * 1000)}


# --------------------------------------------------------------------------- import from a cURL command
def parse_curl(command: str) -> dict:
    """Turn a pasted cURL command into an HTTP tool config (method, url, query, headers, body, auth)."""
    try:
        argv = shlex.split(command.replace("\\\n", " "))
    except ValueError:
        raise ValueError("That cURL command could not be read. Check the quotes.")
    if not argv or argv[0] != "curl":
        raise ValueError("Paste a command that starts with curl.")
    method, url, headers, data, user = None, None, {}, None, None
    it = iter(argv[1:])
    for a in it:
        if a in ("-X", "--request"):
            method = next(it, "GET").upper()
        elif a in ("-H", "--header"):
            h = next(it, "")
            if ":" in h:
                k, v = h.split(":", 1)
                headers[k.strip()] = v.strip()
        elif a in ("-d", "--data", "--data-raw", "--data-binary", "--json"):
            data = next(it, "")
        elif a in ("-u", "--user"):
            user = next(it, "")
        elif a.startswith("http://") or a.startswith("https://"):
            url = a
    if not url:
        raise ValueError("No URL found in the command.")
    parts = urlsplit(url)
    query = dict(parse_qsl(parts.query))
    cfg: dict = {"method": method or ("POST" if data else "GET"), "url": urlunsplit((parts.scheme, parts.netloc, parts.path, "", "")), "query": query, "headers": {}, "auth": {"type": "none"},
                 "body_mode": "none", "body": {}}
    for k, v in headers.items():
        if k.lower() == "authorization" and v.lower().startswith("bearer "):
            cfg["auth"] = {"type": "bearer", "token": v[7:].strip()}
        elif k.lower() not in ("content-type", "accept"):
            cfg["headers"][k] = v
    if user:
        u, _, pw = user.partition(":")
        cfg["auth"] = {"type": "basic", "username": u, "password": pw}
    if data:
        try:
            cfg.update(body_mode="template", body=json.loads(data))
        except json.JSONDecodeError:
            raise ValueError("The request body must be JSON.")
    return cfg
