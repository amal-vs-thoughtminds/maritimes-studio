"""Model providers: the catalog of supported vendors, credential handling, model details and connection tests.

Any vendor LiteLLM can reach works here. The catalog below only controls which credential fields the
UI asks for and which model ids it suggests; a model id typed by hand is always accepted.
"""
from __future__ import annotations

import os
import time

import httpx
from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import security
from app.models import LLMModel, Provider
from app.runtime.agent_runtime import ModelConfig, friendly_error, load_litellm


def _f(key: str, label: str, *, secret: bool = False, required: bool = False, placeholder: str = "", help: str = "", default: str = "",
       multiline: bool = False) -> dict:
    maps = "api_key" if key == "api_key" else "api_base" if key == "api_base" else "param"
    return {"key": key, "label": label, "secret": secret, "required": required, "placeholder": placeholder, "help": help, "default": default, "multiline": multiline, "maps": maps}


_KEY = _f("api_key", "API key", secret=True, required=True)
_BASE = _f("api_base", "Base URL", placeholder="Leave empty for the default endpoint", help="Only needed for a proxy or a regional endpoint.")

CATALOG: dict[str, dict] = {
    "openai": {
        "label": "OpenAI", "tagline": "GPT and o-series models", "prefix": "openai/", "env": ["OPENAI_API_KEY"], "test_model": "gpt-4o-mini",
        "docs_url": "https://platform.openai.com/api-keys",
        "fields": [{**_KEY, "placeholder": "sk-..."}, _BASE, _f("organization", "Organization ID", placeholder="org-... (optional)")],
        "models": [("gpt-6-luna", "GPT-6 Luna"), ("gpt-5", "GPT-5"), ("gpt-5-mini", "GPT-5 mini"), ("gpt-5-nano", "GPT-5 nano"), ("gpt-4.1", "GPT-4.1"), ("gpt-4.1-mini", "GPT-4.1 mini"), ("gpt-4o", "GPT-4o"), ("gpt-4o-mini", "GPT-4o mini"), ("o4-mini", "o4-mini")],
    },
    "gemini": {
        "label": "Google Gemini", "tagline": "Gemini through Google AI Studio", "prefix": "gemini/", "env": ["GEMINI_API_KEY", "GOOGLE_API_KEY"], "test_model": "gemini-2.5-flash",
        "docs_url": "https://aistudio.google.com/apikey",
        "fields": [{**_KEY, "placeholder": "AIza..."}],
        "models": [("gemini-2.5-pro", "Gemini 2.5 Pro"), ("gemini-2.5-flash", "Gemini 2.5 Flash"), ("gemini-2.5-flash-lite", "Gemini 2.5 Flash-Lite"), ("gemini-flash-latest", "Gemini Flash (latest)"), ("gemini-3-flash-preview", "Gemini 3 Flash (preview)")],
    },
    "anthropic": {
        "label": "Anthropic Claude", "tagline": "Claude models", "prefix": "anthropic/", "env": ["ANTHROPIC_API_KEY"], "test_model": "claude-haiku-4-5",
        "docs_url": "https://console.anthropic.com/settings/keys",
        "fields": [{**_KEY, "placeholder": "sk-ant-..."}, _BASE],
        "models": [("claude-sonnet-5-5", "Claude Sonnet 5.5"), ("claude-opus-5-5", "Claude Opus 5.5"), ("claude-haiku-5-5", "Claude Haiku 5.5"), ("claude-fable-5-2", "Claude Fable 5.2"), ("claude-sonnet-4-5", "Claude Sonnet 4.5"), ("claude-haiku-4-5", "Claude Haiku 4.5")],
    },
    "azure_openai": {
        "label": "Azure OpenAI", "tagline": "OpenAI models in your Azure tenant", "prefix": "azure/", "env": [], "test_model": "",
        "docs_url": "https://learn.microsoft.com/azure/ai-services/openai/",
        "fields": [{**_KEY, "placeholder": "Azure OpenAI key"}, _f("api_base", "Endpoint", required=True, placeholder="https://your-resource.openai.azure.com"),
                   _f("api_version", "API version", required=True, default="2024-10-21", placeholder="2024-10-21")],
        "models": [], "model_hint": "Enter the name of your deployment, for example gpt-4o.",
    },
    "vertex_ai": {
        "label": "Google Vertex AI", "tagline": "Gemini and partner models on Google Cloud", "prefix": "vertex_ai/", "env": [], "test_model": "gemini-2.5-flash",
        "docs_url": "https://cloud.google.com/vertex-ai/docs/start/authentication",
        "fields": [_f("vertex_project", "Project ID", required=True, placeholder="my-gcp-project"), _f("vertex_location", "Region", required=True, default="us-central1", placeholder="us-central1"),
                   _f("vertex_credentials", "Service account JSON", secret=True, required=True, multiline=True, placeholder='{"type": "service_account", ...}')],
        "models": [("gemini-2.5-pro", "Gemini 2.5 Pro"), ("gemini-2.5-flash", "Gemini 2.5 Flash")],
    },
    "bedrock": {
        "label": "AWS Bedrock", "tagline": "Claude, Nova, Llama and more on AWS", "prefix": "bedrock/", "env": [], "test_model": "",
        "docs_url": "https://docs.aws.amazon.com/bedrock/latest/userguide/getting-started.html",
        "fields": [_f("aws_access_key_id", "Access key ID", secret=True, required=True, placeholder="AKIA..."), _f("aws_secret_access_key", "Secret access key", secret=True, required=True),
                   _f("aws_region_name", "Region", required=True, default="us-east-1", placeholder="us-east-1")],
        "models": [("anthropic.claude-haiku-4-5-20251001-v1:0", "Claude Haiku 4.5"), ("amazon.nova-pro-v1:0", "Amazon Nova Pro")],
    },
    "mistral": {
        "label": "Mistral AI", "tagline": "Mistral and Codestral models", "prefix": "mistral/", "env": ["MISTRAL_API_KEY"], "test_model": "mistral-small-latest",
        "docs_url": "https://console.mistral.ai/api-keys", "fields": [_KEY, _BASE],
        "models": [("mistral-large-latest", "Mistral Large"), ("mistral-small-latest", "Mistral Small")],
    },
    "groq": {
        "label": "Groq", "tagline": "Fast inference for open models", "prefix": "groq/", "env": ["GROQ_API_KEY"], "test_model": "llama-3.3-70b-versatile",
        "docs_url": "https://console.groq.com/keys", "fields": [_KEY],
        "models": [("llama-3.3-70b-versatile", "Llama 3.3 70B"), ("openai/gpt-oss-120b", "GPT-OSS 120B")],
    },
    "deepseek": {
        "label": "DeepSeek", "tagline": "DeepSeek chat and reasoning models", "prefix": "deepseek/", "env": ["DEEPSEEK_API_KEY"], "test_model": "deepseek-chat",
        "docs_url": "https://platform.deepseek.com/api_keys", "fields": [_KEY],
        "models": [("deepseek-chat", "DeepSeek Chat"), ("deepseek-reasoner", "DeepSeek Reasoner")],
    },
    "xai": {
        "label": "xAI", "tagline": "Grok models", "prefix": "xai/", "env": ["XAI_API_KEY"], "test_model": "grok-3-mini",
        "docs_url": "https://console.x.ai", "fields": [_KEY],
        "models": [("grok-4", "Grok 4"), ("grok-3-mini", "Grok 3 mini")],
    },
    "openrouter": {
        "label": "OpenRouter", "tagline": "One key for hundreds of hosted models", "prefix": "openrouter/", "env": ["OPENROUTER_API_KEY"], "test_model": "",
        "docs_url": "https://openrouter.ai/keys", "fields": [_KEY],
        "models": [("anthropic/claude-sonnet-4.5", "Claude Sonnet 4.5"), ("google/gemini-2.5-pro", "Gemini 2.5 Pro"), ("openai/gpt-5", "GPT-5")],
    },
    "ollama": {
        "label": "Ollama", "tagline": "Models running on your own machine", "prefix": "ollama_chat/", "env": [], "test_model": "",
        "docs_url": "https://ollama.com/library",
        "fields": [_f("api_base", "Server URL", required=True, default="http://localhost:11434", placeholder="http://localhost:11434",
                      help="From inside Docker use http://host.docker.internal:11434.")],
        "models": [("llama3.1", "Llama 3.1"), ("qwen3", "Qwen 3"), ("mistral", "Mistral 7B")],
    },
    "openai_compatible": {
        "label": "Any OpenAI-compatible endpoint", "tagline": "vLLM, LM Studio, LiteLLM proxy, Together, Fireworks, Azure AI and more", "prefix": "openai/", "env": [], "test_model": "",
        "docs_url": "https://docs.litellm.ai/docs/providers/openai_compatible",
        "fields": [_f("api_base", "Base URL", required=True, placeholder="https://your-endpoint/v1"), {**_KEY, "required": False, "help": "Leave empty if the server does not need a key."}],
        "models": [], "model_hint": "Enter the model name the server expects.",
    },
}
LABELS = {k: v["label"] for k, v in CATALOG.items()}


def catalog_public() -> list[dict]:
    return [{"type": k, "label": v["label"], "tagline": v["tagline"], "docs_url": v["docs_url"], "fields": v["fields"], "test_model": v["test_model"],
             "models": [{"id": i, "name": n} for i, n in v["models"]], "model_hint": v.get("model_hint", ""), "from_env": bool(v["env"])} for k, v in CATALOG.items()]


def spec(ptype: str) -> dict:
    if ptype not in CATALOG:
        raise ValueError(f"Unknown provider type '{ptype}'.")
    return CATALOG[ptype]


# --------------------------------------------------------------------------- model naming and details
def litellm_name(ptype: str, model_id: str) -> str:
    prefix = spec(ptype)["prefix"]
    mid = model_id.strip()
    return mid if mid.startswith(prefix) else prefix + mid


def model_info(ptype: str, model_id: str) -> dict:
    """Context window, output limit, tool support and list price from LiteLLM's model library (empty when unknown)."""
    table = load_litellm().model_cost
    name = litellm_name(ptype, model_id)
    entry = next((table[k] for k in (name, model_id, name.split("/", 1)[-1]) if k in table), None)
    if not entry:
        return {}
    cin, cout = entry.get("input_cost_per_token"), entry.get("output_cost_per_token")
    return {"context_window": entry.get("max_input_tokens") or entry.get("max_tokens"), "max_output_tokens": entry.get("max_output_tokens"),
            "supports_tools": bool(entry.get("supports_function_calling")), "cost_in": round(cin * 1e6, 4) if cin is not None else None,
            "cost_out": round(cout * 1e6, 4) if cout is not None else None}


# --------------------------------------------------------------------------- credentials
def _field(ptype: str, key: str) -> dict | None:
    return next((f for f in spec(ptype)["fields"] if f["key"] == key), None)


def merge_credentials(ptype: str, incoming: dict, existing: dict | None = None) -> dict:
    """Validate and store credentials: secrets are encrypted; a blank or masked value keeps the stored one."""
    existing = existing or {}
    out: dict[str, str] = {}
    for f in spec(ptype)["fields"]:
        k, new = f["key"], (incoming or {}).get(f["key"])
        new = new.strip() if isinstance(new, str) else new
        if not new or (f["secret"] and security.is_mask(new)):
            val = existing.get(k, "")
        else:
            val = security.encrypt(new) if f["secret"] else new
        if val:
            out[k] = val
        elif f["default"] and not f["secret"]:
            out[k] = f["default"]
        if f["required"] and not out.get(k):
            raise ValueError(f"{f['label']} is required.")
    return out


def decrypt_credentials(p: Provider) -> dict:
    return {k: security.decrypt(v) if isinstance(v, str) else v for k, v in (p.credentials or {}).items()}


def masked_credentials(p: Provider) -> dict:
    out = {}
    for k, v in (p.credentials or {}).items():
        f = _field(p.type, k)
        out[k] = security.mask(v) if f and f["secret"] else v
    return out


def readiness(p: Provider) -> tuple[bool, str]:
    try:
        creds = decrypt_credentials(p)
    except ValueError as e:
        return False, str(e)
    for f in spec(p.type)["fields"]:
        if f["required"] and not creds.get(f["key"]):
            return False, f"{LABELS[p.type]} is missing its {f['label'].lower()}. Update the provider under Models."
    return True, ""


def build_model_config(p: Provider, m: LLMModel, temperature: float | None = 0.2, max_tokens: int | None = None, timeout_s: float = 120) -> ModelConfig:
    creds = decrypt_credentials(p)
    api_key = api_base = None
    params: dict = {}
    for f in spec(p.type)["fields"]:
        v = (creds.get(f["key"]) or f["default"] or "").strip()
        if not v:
            continue
        if f["maps"] == "api_key":
            api_key = v
        elif f["maps"] == "api_base":
            api_base = v
        else:
            params[f["key"]] = v
    if p.type == "openai_compatible" and not api_key:
        api_key = "not-needed"
    return ModelConfig(model=litellm_name(p.type, m.model_id), api_key=api_key, api_base=api_base, params=params, temperature=temperature,
                       max_tokens=max_tokens or None, timeout_s=timeout_s, price_in=m.cost_in, price_out=m.cost_out, provider=p.type, label=m.name)


# --------------------------------------------------------------------------- connection test
def test_provider(p: Provider, model_id: str | None = None) -> dict:
    ready, why = readiness(p)
    if not ready:
        return {"ok": False, "message": why, "code": "auth", "detail": ""}
    mid = model_id or spec(p.type)["test_model"]
    if not mid:
        return {"ok": False, "message": "Add a model first, or pick one to test with.", "code": "no_model", "detail": ""}
    cfg = build_model_config(p, LLMModel(model_id=mid, name=mid), temperature=None, max_tokens=24, timeout_s=30)
    kw = {"model": cfg.model, "messages": [{"role": "user", "content": "Reply with the single word: ready"}], "max_tokens": 24, "timeout": 30, **cfg.params}
    if cfg.api_key:
        kw["api_key"] = cfg.api_key
    if cfg.api_base:
        kw["api_base"] = cfg.api_base
    t0 = time.monotonic()
    try:
        load_litellm().completion(**kw)
    except Exception as e:
        err = friendly_error(e, cfg.secret_values())
        return {"ok": False, "message": err["message"], "code": err["code"], "detail": err["detail"]}
    return {"ok": True, "message": f"Connected. {cfg.model} answered in {int((time.monotonic() - t0) * 1000)} ms.", "code": "ok", "detail": "", "latency_ms": int((time.monotonic() - t0) * 1000)}


def record_test(db: Session, p: Provider, result: dict) -> None:
    p.status = "connected" if result["ok"] else "failed"
    p.last_error = None if result["ok"] else result["message"]
    p.last_tested_at = datetime.now(timezone.utc)
    db.commit()


# --------------------------------------------------------------------------- models
def create_model(db: Session, p: Provider, model_id: str, name: str | None = None, **over) -> LLMModel:
    model_id = model_id.strip()
    known = dict(spec(p.type)["models"])
    info = model_info(p.type, model_id)
    row = LLMModel(provider_id=p.id, model_id=model_id, name=(name or known.get(model_id) or model_id).strip(),
                   context_window=over.get("context_window") or info.get("context_window"), max_output_tokens=over.get("max_output_tokens") or info.get("max_output_tokens"),
                   supports_tools=over["supports_tools"] if over.get("supports_tools") is not None else info.get("supports_tools", True),
                   cost_in=over["cost_in"] if over.get("cost_in") is not None else info.get("cost_in"), cost_out=over["cost_out"] if over.get("cost_out") is not None else info.get("cost_out"),
                   description=over.get("description", ""), enabled=over.get("enabled", True))
    db.add(row)
    db.flush()
    if over.get("is_default") or not db.scalar(select(LLMModel.id).where(LLMModel.is_default.is_(True))):
        set_default(db, row)
    return row


def set_default(db: Session, m: LLMModel) -> None:
    db.execute(update(LLMModel).values(is_default=False))
    m.is_default = True


def default_model(db: Session) -> LLMModel | None:
    return (db.scalar(select(LLMModel).where(LLMModel.is_default.is_(True), LLMModel.enabled.is_(True)))
            or db.scalar(select(LLMModel).where(LLMModel.enabled.is_(True)).order_by(LLMModel.created_at)))


def available_models(ptype: str, key: str) -> list[str] | None:
    """The model ids the key's account can use, for providers that list them (OpenAI). None when unknown."""
    if ptype != "openai":
        return None
    try:
        r = httpx.get("https://api.openai.com/v1/models", headers={"Authorization": f"Bearer {key}"}, timeout=10)
        r.raise_for_status()
        return [m["id"] for m in r.json().get("data", []) if isinstance(m, dict) and m.get("id")]
    except Exception:
        return None


def bootstrap_from_env(db: Session, env=os.environ) -> list[str]:
    """Register a provider for every API key found in the environment (once per provider type), with the
    catalog models the key can use, and test the connection."""
    created = []
    for ptype, s in CATALOG.items():
        key = next((env[k] for k in s["env"] if env.get(k)), None)
        if not key or db.scalar(select(Provider.id).where(Provider.type == ptype)):
            continue
        p = Provider(name=f"{s['label']} (from environment)", type=ptype, credentials=merge_credentials(ptype, {"api_key": key}), status="untested")
        db.add(p)
        db.flush()
        usable = available_models(ptype, key)
        ids = [mid for mid, _ in s["models"] if usable is None or mid in usable][:3] or [mid for mid, _ in s["models"][:3]]
        for mid in ids:
            create_model(db, p, mid)
        db.commit()
        if usable is not None:  # the key answered: confirm a model replies
            record_test(db, p, test_provider(p, ids[0]))
        created.append(ptype)
    db.commit()
    return created
