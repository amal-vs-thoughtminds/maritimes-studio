"""Export an agent as a small, self-contained app that runs in Docker anywhere.

The zip holds the agent's configuration (never its API keys), the studio's own runtime (the same code that
runs the Playground), a FastAPI service with a chat page, a Dockerfile and compose file, and the maritime
data and knowledge the agent's tools need.
"""
from __future__ import annotations

import io
import json
import re
import zipfile
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version as pkg_version
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

import app.runtime as runtime_pkg
from app.models import Agent, KnowledgeChunk, KnowledgeDoc
from app.runtime.agent_runtime import AgentConfig, ModelConfig, ToolSpec
from app.services import llm_config, providers, runs, toolbox
from app.services.dataset import get_dataset
from app.services.llm_config import ConfigError
from app.services.versions import get_version, snapshot

TEMPLATES = Path(__file__).resolve().parent.parent / "export_template"
SENSITIVE = toolbox.SENSITIVE_HEADER
PROVIDER_ENV = {
    "openai": ["OPENAI_API_KEY"], "gemini": ["GEMINI_API_KEY"], "anthropic": ["ANTHROPIC_API_KEY"], "mistral": ["MISTRAL_API_KEY"], "groq": ["GROQ_API_KEY"],
    "deepseek": ["DEEPSEEK_API_KEY"], "xai": ["XAI_API_KEY"], "openrouter": ["OPENROUTER_API_KEY"], "azure_openai": ["AZURE_API_KEY", "AZURE_API_BASE", "AZURE_API_VERSION"],
    "bedrock": ["AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_REGION_NAME"], "vertex_ai": ["GOOGLE_APPLICATION_CREDENTIALS"], "ollama": [], "openai_compatible": ["MODEL_API_KEY"],
}
COMPOSE_ENV = ["MODEL", "MODEL_API_KEY", "MODEL_API_BASE", "OPENAI_API_KEY", "GEMINI_API_KEY", "ANTHROPIC_API_KEY", "MISTRAL_API_KEY", "GROQ_API_KEY", "DEEPSEEK_API_KEY",
               "XAI_API_KEY", "OPENROUTER_API_KEY", "AZURE_API_KEY", "AZURE_API_BASE", "AZURE_API_VERSION", "AGENT_API_TOKEN", "ALLOW_PRIVATE_TOOL_HOSTS", "TEMPERATURE", "MAX_TOKENS"]
FALLBACK_MODEL = "gemini/gemini-2.5-flash"


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:48] or "agent"


def _scrub(t: ToolSpec, env: dict[str, str]) -> ToolSpec:
    """Replace stored credentials with environment variable references."""
    if t.kind != "http":
        return t
    cfg = json.loads(json.dumps(t.config))
    base = "TOOL_" + t.name.upper()
    auth = cfg.get("auth") or {}
    if auth.pop("token", None):
        auth["token_env"] = f"{base}_TOKEN"
        env[auth["token_env"]] = f"Access token for the “{t.label or t.name}” tool"
    if auth.pop("password", None):
        auth["password_env"] = f"{base}_PASSWORD"
        env[auth["password_env"]] = f"Password for the “{t.label or t.name}” tool"
    for slot in ("headers", "query"):
        for name, v in list((cfg.get(slot) or {}).items()):
            if isinstance(v, str) and SENSITIVE.search(name) and not toolbox.PLACEHOLDER.search(v if slot == "query" else ""):
                var = f"{base}_{slot[:1].upper()}_{re.sub(r'[^A-Z0-9]+', '_', name.upper())}"
                cfg[slot][name] = {"env": var}
                env[var] = f"{name} value for the “{t.label or t.name}” tool"
    cfg["auth"] = auth or {"type": "none"}
    return ToolSpec(name=t.name, description=t.description, parameters=t.parameters, kind=t.kind, config=cfg, label=t.label)


def _model_config(db: Session, spec: dict) -> tuple[ModelConfig, str, str | None]:
    """The agent's model without credentials. Falls back to a documented default when none is connected."""
    try:
        model, provider = llm_config.resolve(db, spec.get("model_id"), require_ready=False)
        cfg = providers.build_model_config(provider, model, spec.get("temperature"), spec.get("max_tokens"))
        return cfg, provider.type, None
    except ConfigError:
        return ModelConfig(model=FALLBACK_MODEL, temperature=spec.get("temperature"), max_tokens=spec.get("max_tokens"), provider="gemini"), "gemini", \
            "No model was connected in the studio, so the export defaults to Gemini 2.5 Flash. Set MODEL in .env to use another model."


def _knowledge_chunks(db: Session, kb_ids: list[str]) -> list[dict]:
    rows = db.execute(select(KnowledgeChunk.kb_id, KnowledgeChunk.text, KnowledgeDoc.title).join(KnowledgeDoc, KnowledgeDoc.id == KnowledgeChunk.doc_id)
                      .where(KnowledgeChunk.kb_id.in_(kb_ids)).order_by(KnowledgeChunk.id)).all()
    return [{"kb_id": r[0], "title": r[2], "text": r[1]} for r in rows]


def _pins() -> str:
    lines = []
    for pkg, extra in (("fastapi", ""), ("uvicorn", "[standard]"), ("pydantic", ""), ("httpx", ""), ("litellm", "")):
        try:
            lines.append(f"{pkg}{extra}=={pkg_version(pkg)}")
        except PackageNotFoundError:
            lines.append(f"{pkg}{extra}")
    return "\n".join(lines) + "\n"


def _render(name: str, **values: str) -> str:
    text = (TEMPLATES / name).read_text(encoding="utf-8")
    for k, v in values.items():
        text = text.replace("{{" + k + "}}", v)
    return text


def _env_example(provider_type: str, model: str, env: dict[str, str]) -> str:
    keys = PROVIDER_ENV.get(provider_type, [])
    lines = ["# Port the app is published on", "PORT=8080", "", "# --- Model " + "-" * 56,
             f"# This agent was built on {model}. Add the matching credential:"]
    lines += [f"{k}=" for k in keys] or ["# (no key needed for this provider)"]
    lines += ["", "# Switch to any other model by changing MODEL (any LiteLLM model string) and adding that provider's key:",
              "# MODEL=gemini/gemini-2.5-flash        # or anthropic/claude-sonnet-5-5, openai/gpt-5, mistral/mistral-large-latest ...",
              "# MODEL_API_KEY=                        # explicit key, overrides the provider variable",
              "# MODEL_API_BASE=                       # custom endpoint: Azure, vLLM, Ollama, a proxy",
              "# TEMPERATURE=0.2", "# MAX_TOKENS=2048"]
    if env:
        lines += ["", "# --- Tool credentials " + "-" * 48] + [f"# {why}\n{var}=" for var, why in env.items()]
    lines += ["", "# --- Access control " + "-" * 50, "# Require 'Authorization: Bearer <token>' on every call except /health",
              "# AGENT_API_TOKEN=change-me", "# Allow HTTP tools to reach private network addresses (off by default)", "# ALLOW_PRIVATE_TOOL_HOSTS=false"]
    return "\n".join(lines) + "\n"


def _readme(cfg: AgentConfig, slug: str, provider_label: str, env_keys: list[str], notes: list[str], agent_version: int | None, has_data: bool, has_kb: bool) -> str:
    tools = "\n".join(f"- **{t.label or t.name}** (`{t.name}`): {t.description}" for t in cfg.tools) or "- None"
    guards = "\n".join(f"- {g.get('name')} ({g['type'].replace('_', ' ')}, {', '.join(g.get('stages') or ['system prompt'])})" for g in cfg.guardrails) or "- None"
    key_line = f"Add your {provider_label} key to `.env` (`{env_keys[0]}=...`)." if env_keys else f"{provider_label} needs no API key; check `MODEL_API_BASE` in `.env`."
    extra = ("\n".join(f"> {n}" for n in notes) + "\n\n") if notes else ""
    return f"""# {cfg.name}

{cfg.description or 'A maritime agent.'}

Packaged by Acqua Forge (maritime agent studio) on {datetime.now(timezone.utc):%Y-%m-%d} (agent version {agent_version if agent_version else 'draft'}). Model: `{cfg.model.model}`.

{extra}## Run it

```bash
cp .env.example .env        # {key_line}
docker compose up --build   # then open http://localhost:8080
```

Without Docker: `pip install -r requirements.txt && python -m uvicorn app.main:app --port 8080`.

## API

| Method | Path | What it does |
| --- | --- | --- |
| GET | `/` | Chat page |
| GET | `/health` | Liveness, model and tool summary |
| GET | `/agent` | Instructions, tools and guardrails |
| POST | `/chat` | Send a message; set `"stream": true` for server-sent events |
| GET | `/tools` | Tool catalogue with JSON schemas |
| POST | `/tools/{{name}}` | Run one tool directly, no model needed |
| GET | `/docs` | Interactive API documentation |

```bash
curl -s localhost:8080/chat -H 'content-type: application/json' \\
  -d '{{"message": "What can you help me with?"}}'

curl -s localhost:8080/tools/{cfg.tools[0].name if cfg.tools else 'tool_name'} -H 'content-type: application/json' -d '{{}}'
```

Set `AGENT_API_TOKEN` in `.env` to require `Authorization: Bearer <token>` on every call except `/health`.

## What is inside

```
agent.json          the agent: instructions, model, tools, guardrails (no secrets)
app/main.py         FastAPI service
app/static/         chat page
runtime/            the agent loop, guardrails, tools and maritime engine (same code as the studio)
data/               {'maritime.json (ports, fleet, berths, tariffs), ' if has_data else ''}{'knowledge.json (reference passages), ' if has_kb else ''}incidents.jsonl (written by the agent)
tests/              smoke tests: python -m pytest tests
```

**Tools**

{tools}

**Guardrails**

{guards}

## Change the model

Set `MODEL` in `.env` to any [LiteLLM model string](https://docs.litellm.ai/docs/providers) and add that provider's key:
`openai/gpt-5`, `gemini/gemini-2.5-flash`, `anthropic/claude-sonnet-5-5`, `mistral/mistral-large-latest`, `ollama_chat/llama3.1` (with `MODEL_API_BASE`), or any OpenAI-compatible server.

## Use your own data

{'The maritime tools read `data/maritime.json`, a snapshot of the studio dataset whose timestamps are shifted to the moment the app starts. ' if has_data else ''}To run on live operations, replace the `Dataset` in `app/main.py` (`load_dataset`) with one loaded from your AIS, terminal-operating or ERP systems; `runtime/maritime_core.py` documents the table layout.

## Security

No API keys are included in this package. Credentials come from environment variables. HTTP tools refuse non-http(s) URLs, cloud-metadata and loopback addresses, and (by default) private network addresses.
"""


def build(db: Session, agent: Agent, version: int | None = None) -> tuple[str, bytes, dict]:
    """Return (zip file name, zip bytes, manifest) for an agent's current draft or a published version."""
    spec = snapshot(agent)
    agent_version = agent.published_version if not version else version
    if version:
        v = get_version(db, agent.id, version)
        if v is None:
            raise LookupError(f"Version {version} does not exist.")
        spec = {**spec, **v.snapshot}
    else:
        agent_version = None

    model_cfg, provider_type, model_note = _model_config(db, spec)
    env: dict[str, str] = {}
    tools = [_scrub(t, env) for t in toolbox.agent_tool_specs(db, spec.get("tools") or [], spec.get("knowledge_ids") or [])]
    cfg = AgentConfig(name=spec["name"], description=spec.get("description", ""), system_prompt=(spec.get("instructions") or "").strip() or runs.DEFAULT_INSTRUCTIONS, model=model_cfg,
                      tools=tools, guardrails=runs.guardrail_dicts(db, spec.get("guardrails") or []),
                      meta={"category": spec.get("category", ""), "starters": spec.get("starters") or [], "agent_version": agent_version, "exported_from": "Maritime Agent Studio",
                            "exported_at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    slug = slugify(cfg.name)
    root = f"{slug}-agent"
    provider_label = providers.LABELS.get(provider_type, provider_type)
    env_keys = PROVIDER_ENV.get(provider_type, [])
    has_data = any(t.kind == "builtin" for t in tools)
    kb_ids = spec.get("knowledge_ids") or []
    chunks = _knowledge_chunks(db, kb_ids) if kb_ids else []
    notes = [model_note] if model_note else []

    files: dict[str, tuple[str, str | bytes]] = {}  # path -> (kind, content)
    files["agent.json"] = ("config", json.dumps(cfg.to_dict(with_secrets=False), indent=2, ensure_ascii=False) + "\n")
    if has_data:
        files["data/maritime.json"] = ("data", json.dumps(get_dataset().to_json(), ensure_ascii=False, separators=(",", ":")))
    if chunks:
        files["data/knowledge.json"] = ("data", json.dumps(chunks, ensure_ascii=False, separators=(",", ":")))
    for p in sorted(Path(runtime_pkg.__file__).parent.glob("*.py")):
        files[f"runtime/{p.name}"] = ("code", p.read_bytes())  # verbatim: the same bytes the studio runs
    files["app/__init__.py"] = ("code", "")
    files["app/main.py"] = ("code", (TEMPLATES / "main.py.tpl").read_text(encoding="utf-8"))
    files["app/static/index.html"] = ("code", (TEMPLATES / "index.html.tpl").read_text(encoding="utf-8"))
    files["tests/test_smoke.py"] = ("code", (TEMPLATES / "test_smoke.py.tpl").read_text(encoding="utf-8"))
    files["Dockerfile"] = ("deploy", (TEMPLATES / "Dockerfile.tpl").read_text(encoding="utf-8"))
    env_names = [*COMPOSE_ENV, *env]
    files["docker-compose.yml"] = ("deploy", _render("docker-compose.yml.tpl", IMAGE=f"maritime-agent/{slug}:1.0", ENVIRONMENT="\n".join(f"      {n}: ${{{n}:-}}" for n in env_names)))
    files[".dockerignore"] = ("deploy", (TEMPLATES / "dockerignore.tpl").read_text(encoding="utf-8"))
    files[".gitignore"] = ("deploy", ".env\n__pycache__/\n*.pyc\n.pytest_cache/\ndata/incidents.jsonl\n")
    files[".env.example"] = ("deploy", _env_example(provider_type, cfg.model.model, env))
    files["requirements.txt"] = ("deploy", _pins())
    files["README.md"] = ("docs", _readme(cfg, slug, provider_label, env_keys, notes, agent_version, has_data, bool(chunks)))

    buf = io.BytesIO()
    stamp = datetime.now(timezone.utc).timetuple()[:6]
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for path, (_, content) in files.items():
            info = zipfile.ZipInfo(f"{root}/{path}", date_time=stamp)
            info.external_attr = 0o644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, content if isinstance(content, bytes) else content.encode("utf-8"))
    data = buf.getvalue()

    manifest = {
        "filename": f"{root}.zip", "folder": root, "agent": cfg.name, "version": agent_version, "model": cfg.model.model, "provider": provider_label, "size_bytes": len(data),
        "files": [{"path": p, "bytes": len(c if isinstance(c, bytes) else c.encode("utf-8")), "kind": k} for p, (k, c) in files.items()],
        "env": [{"name": n, "purpose": f"{provider_label} API key" if i == 0 else "Provider setting", "required": provider_type not in ("ollama",)} for i, n in enumerate(env_keys)]
               + [{"name": n, "purpose": why, "required": True} for n, why in env.items()],
        "includes": {"maritime_data": has_data, "knowledge_passages": len(chunks), "http_tools": sum(1 for t in tools if t.kind == "http"), "guardrails": len(cfg.guardrails)},
        "notes": ["No API keys or secrets are included. Credentials are read from environment variables.", *notes],
        "run": ["unzip " + f"{root}.zip && cd {root}", "cp .env.example .env   # add your key", "docker compose up --build", "open http://localhost:8080"],
    }
    return f"{root}.zip", data, manifest
