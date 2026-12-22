"""Agent runtime: the model <-> tools loop with guardrails, streaming and usage accounting.

The studio playground, scheduled evaluations and every exported agent app run this same code.
It needs `litellm` (one interface to every model provider) and `httpx` (HTTP tools);
everything else is the standard library.

Events yielded by `run_stream` (all plain dicts):
  token        {text, round}                       streamed answer text
  tool_call    {id, name, args, round}
  tool_result  {id, name, result, ms, ok}
  guardrail    {guardrail, name, type, stage, action, matches}
  usage        {round, prompt_tokens, completion_tokens, cost_usd}
  final        {text, blocked, usage, latency_ms, rounds, model}
  error        {code, message, detail}
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Iterator

from . import guardrails as gr
from . import http_tools, maritime_core
from .knowledge import KnowledgeIndex

UTC = timezone.utc
SECRET_PARAMS = {"api_key", "aws_access_key_id", "aws_secret_access_key", "aws_session_token", "vertex_credentials", "client_secret", "azure_ad_token"}
MODEL_RESULT_CHARS = 12_000
TRACE_RESULT_CHARS = 24_000


# --------------------------------------------------------------------------- configuration
@dataclass
class ModelConfig:
    model: str                                  # litellm model string, e.g. "gemini/gemini-2.5-flash"
    api_key: str | None = None
    api_base: str | None = None
    params: dict = field(default_factory=dict)  # provider kwargs for litellm: api_version, vertex_project, aws_region_name ...
    temperature: float | None = 0.2
    max_tokens: int | None = None
    top_p: float | None = None
    timeout_s: float = 120
    price_in: float | None = None               # USD per 1M input tokens (optional; litellm's price table is the fallback)
    price_out: float | None = None
    provider: str = ""
    label: str = ""

    def to_dict(self, with_secrets: bool = False) -> dict:
        d = asdict(self)
        if not with_secrets:
            d["api_key"] = None
            d["params"] = {k: v for k, v in d["params"].items() if k not in SECRET_PARAMS}
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "ModelConfig":
        known = {k: d[k] for k in cls.__dataclass_fields__ if k in d}
        return cls(**known)

    def secret_values(self) -> list[str]:
        vals = [self.api_key] + [v for k, v in self.params.items() if k in SECRET_PARAMS]
        return [str(v) for v in vals if v and len(str(v)) >= 6]


@dataclass
class ToolSpec:
    name: str                                   # function name shown to the model (unique key slug)
    description: str
    parameters: dict                            # JSON schema (type: object)
    kind: str = "builtin"                       # builtin | http | knowledge
    config: dict = field(default_factory=dict)
    label: str = ""

    def to_openai(self) -> dict:
        params = self.parameters if self.parameters.get("type") == "object" else {"type": "object", "properties": {}}
        return {"type": "function", "function": {"name": self.name, "description": self.description[:900], "parameters": params}}


@dataclass
class AgentConfig:
    name: str
    system_prompt: str
    model: ModelConfig
    tools: list[ToolSpec] = field(default_factory=list)
    guardrails: list[dict] = field(default_factory=list)
    max_rounds: int = 8
    description: str = ""
    meta: dict = field(default_factory=dict)

    def to_dict(self, with_secrets: bool = False) -> dict:
        return {
            "name": self.name, "description": self.description, "system_prompt": self.system_prompt, "max_rounds": self.max_rounds,
            "model": self.model.to_dict(with_secrets), "tools": [asdict(t) for t in self.tools], "guardrails": self.guardrails, "meta": self.meta,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "AgentConfig":
        return cls(name=d["name"], system_prompt=d["system_prompt"], model=ModelConfig.from_dict(d["model"]),
                   tools=[ToolSpec(**{k: t[k] for k in ToolSpec.__dataclass_fields__ if k in t}) for t in d.get("tools", [])],
                   guardrails=d.get("guardrails", []), max_rounds=int(d.get("max_rounds", 8)), description=d.get("description", ""), meta=d.get("meta", {}))


# --------------------------------------------------------------------------- tools
class ToolRunner:
    """Executes tool calls: built-in maritime tools, HTTP API tools and knowledge search."""

    def __init__(self, dataset: maritime_core.Dataset | None = None, kb: KnowledgeIndex | None = None,
                 allow_private: bool = False, env=os.environ):
        self.dataset, self.kb, self.allow_private, self.env = dataset, kb, allow_private, env

    def __call__(self, spec: ToolSpec, args: dict, now: datetime | None = None) -> dict:
        try:
            args = maritime_core.coerce_args(spec.parameters, args)
        except maritime_core.ToolError as e:
            return {"error": str(e)}
        if spec.kind == "builtin":
            if self.dataset is None:
                return {"error": "No maritime dataset is loaded."}
            return maritime_core.run_builtin(self.dataset, spec.name, args, now)
        if spec.kind == "http":
            return http_tools.execute(spec.config, args, self.allow_private, self.env)
        if spec.kind == "knowledge":
            if self.kb is None:
                return {"error": "No knowledge base is attached."}
            q = str(args.get("query", "")).strip()
            hits = self.kb.search(q, int(args.get("top_k") or 4), (spec.config or {}).get("kb_ids") or None)
            return {"query": q, "passages": hits} if hits else {"query": q, "passages": [], "note": "No matching passage found."}
        return {"error": f"Unsupported tool type '{spec.kind}'."}


def _clip(result: Any, limit: int) -> Any:
    s = json.dumps(result, default=str, ensure_ascii=False)
    if len(s) <= limit:
        return result
    return {"truncated": True, "preview": s[:limit]}


# --------------------------------------------------------------------------- errors
def friendly_error(exc: Exception, secrets: list[str] | None = None) -> dict:
    """Map provider exceptions to a short, actionable message. Secrets are scrubbed from every field."""
    name = type(exc).__name__
    raw = str(exc)
    for s in secrets or []:
        raw = raw.replace(s, "••••")
    raw = " ".join(raw.split())
    low = raw.lower()
    table = {
        "AuthenticationError": ("auth", "The provider rejected the API key. Check the key configured for this model."),
        "PermissionDeniedError": ("auth", "The provider denied access. Check that the key can use this model."),
        "RateLimitError": ("rate_limit", "The provider is rate limiting requests or the quota is used up. Try again shortly or check the plan."),
        "NotFoundError": ("model_not_found", "The provider doesn't recognise this model id. Check the model name and that the key has access to it."),
        "ContextWindowExceededError": ("context_length", "The conversation is longer than this model's context window. Start a new chat or pick a larger-context model."),
        "Timeout": ("timeout", "The model took too long to respond. Try again or pick a faster model."),
        "APITimeoutError": ("timeout", "The model took too long to respond. Try again or pick a faster model."),
        "APIConnectionError": ("connection", "Couldn't reach the provider endpoint. Check the base URL and the network."),
        "ServiceUnavailableError": ("provider_down", "The provider is temporarily unavailable. Try again in a moment."),
        "InternalServerError": ("provider_down", "The provider had an internal error. Try again in a moment."),
        "ContentPolicyViolationError": ("content_policy", "The provider's own safety filter blocked this request."),
    }
    if name in table:
        code, msg = table[name]
    elif name in ("BadRequestError", "UnsupportedParamsError", "UnprocessableEntityError", "APIError"):
        if "tool" in low and any(w in low for w in ("not support", "unsupported", "does not support", "not available")):
            code, msg = "no_tools", "This model doesn't support tool calling. Pick a model that does, or remove the agent's tools."
        elif "api key" in low or "api_key" in low or "credential" in low:
            code, msg = "auth", "The provider needs an API key. Add one for this model's provider."
        else:
            code, msg = "bad_request", f"The provider rejected the request: {raw[:240]}"
    elif "api key" in low or "api_key" in low:
        code, msg = "auth", "The provider needs an API key. Add one for this model's provider."
    else:
        code, msg = "error", f"Unexpected error ({name}): {raw[:240]}"
    return {"code": code, "message": msg, "detail": raw[:600]}


# --------------------------------------------------------------------------- LLM plumbing
_litellm = None


def load_litellm():
    """Import litellm lazily and configure it once (offline price table, drop unsupported params)."""
    global _litellm
    if _litellm is None:
        os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")
        import litellm
        litellm.drop_params = True
        litellm.suppress_debug_info = True
        litellm.telemetry = False
        _litellm = litellm
    return _litellm


def _kwargs(m: ModelConfig, convo: list[dict], tools: list[dict]) -> dict:
    kw: dict[str, Any] = {"model": m.model, "messages": convo, "stream": True, "stream_options": {"include_usage": True},
                          "timeout": m.timeout_s, "num_retries": 1}
    if m.api_key:
        kw["api_key"] = m.api_key
    if m.api_base:
        kw["api_base"] = m.api_base
    if m.temperature is not None:
        kw["temperature"] = m.temperature
    if m.max_tokens:
        kw["max_tokens"] = m.max_tokens
    if m.top_p is not None:
        kw["top_p"] = m.top_p
    kw.update({k: v for k, v in m.params.items() if v not in (None, "")})
    if tools:
        kw["tools"] = tools
        kw["tool_choice"] = "auto"
    return kw


def _cost(resp, m: ModelConfig, prompt: int, completion: int) -> float | None:
    if m.price_in is not None or m.price_out is not None:
        return round((prompt * (m.price_in or 0) + completion * (m.price_out or 0)) / 1_000_000, 6)
    try:
        c = load_litellm().completion_cost(completion_response=resp)
        return round(float(c), 6) if c is not None else None
    except Exception:
        return None


def build_system_prompt(cfg: AgentConfig, now: datetime) -> str:
    parts = [cfg.system_prompt.strip()]
    policies = gr.system_policies(cfg.guardrails)
    if policies:
        parts.append("Operating policies you must follow:\n" + "\n".join(f"- {p}" for p in policies))
    if any(t.kind == "knowledge" for t in cfg.tools):
        parts.append("Use search_knowledge for reference material (conventions, procedures, handbooks) and name the document titles you rely on.")
    parts.append(f"Current date and time (UTC): {now.strftime('%Y-%m-%d %H:%M')}.")
    return "\n\n".join(p for p in parts if p)


def _assistant_tool_message(msg) -> dict:
    return {"role": "assistant", "content": msg.content or None,
            "tool_calls": [{"id": tc.id, "type": "function", "function": {"name": tc.function.name, "arguments": tc.function.arguments or "{}"}} for tc in msg.tool_calls]}


# --------------------------------------------------------------------------- the loop
def run_stream(cfg: AgentConfig, messages: list[dict], runner: Callable[..., dict], now: datetime | None = None) -> Iterator[dict]:
    """Run one user turn. `messages` is the chat so far (user/assistant text); the last one is the new user message."""
    t0 = time.monotonic()
    now = now or datetime.now(UTC)
    msgs = [{"role": m["role"], "content": m["content"]} for m in messages if m.get("role") in ("user", "assistant") and m.get("content")]
    totals = {"prompt_tokens": 0, "completion_tokens": 0, "cost_usd": 0.0, "priced": False}

    def usage() -> dict:
        return {"prompt_tokens": totals["prompt_tokens"], "completion_tokens": totals["completion_tokens"],
                "total_tokens": totals["prompt_tokens"] + totals["completion_tokens"], "cost_usd": round(totals["cost_usd"], 6) if totals["priced"] else None}

    def final(text: str, rounds: int, blocked: bool = False) -> dict:
        return {"type": "final", "text": text, "blocked": blocked, "usage": usage(), "rounds": rounds, "model": cfg.model.model,
                "latency_ms": int((time.monotonic() - t0) * 1000)}

    if not msgs or msgs[-1]["role"] != "user":
        yield {"type": "error", "code": "bad_request", "message": "Send a user message to start.", "detail": ""}
        return

    gin = gr.apply(msgs[-1]["content"], cfg.guardrails, "input")
    for ev in gin.events:
        yield {"type": "guardrail", **ev}
    if gin.blocked:
        yield {"type": "token", "text": gin.message, "round": 0}
        yield final(gin.message or "", 0, blocked=True)
        return
    msgs[-1]["content"] = gin.text

    convo = [{"role": "system", "content": build_system_prompt(cfg, now)}, *msgs]
    tools_by_name = {t.name: t for t in cfg.tools}
    payload = [t.to_openai() for t in cfg.tools]
    hold_output = any(g.get("enabled", True) and g.get("type") != "prompt_policy" and "output" in (g.get("stages") or []) for g in cfg.guardrails)
    llm = None

    for rnd in range(1, max(cfg.max_rounds, 1) + 1):
        try:
            llm = llm or load_litellm()
            stream = llm.completion(**_kwargs(cfg.model, convo, payload))
            chunks = []
            for ch in stream:
                chunks.append(ch)
                if hold_output or not getattr(ch, "choices", None):
                    continue
                piece = getattr(ch.choices[0].delta, "content", None)
                if piece:
                    yield {"type": "token", "text": piece, "round": rnd}
            built = llm.stream_chunk_builder(chunks, messages=convo)
            if built is None or not built.choices:
                raise RuntimeError("The model returned an empty response.")
        except Exception as e:  # provider failures are reported as an event, never raised into the caller
            yield {"type": "error", **friendly_error(e, cfg.model.secret_values())}
            return

        msg = built.choices[0].message
        u = getattr(built, "usage", None)
        pt, ct = int(getattr(u, "prompt_tokens", 0) or 0), int(getattr(u, "completion_tokens", 0) or 0)
        cost = _cost(built, cfg.model, pt, ct)
        totals["prompt_tokens"] += pt
        totals["completion_tokens"] += ct
        if cost is not None:
            totals["cost_usd"] += cost
            totals["priced"] = True
        yield {"type": "usage", "round": rnd, "prompt_tokens": pt, "completion_tokens": ct, "cost_usd": cost}

        calls = getattr(msg, "tool_calls", None) or []
        if not calls:
            text = msg.content or ""
            gout = gr.apply(text, cfg.guardrails, "output")
            for ev in gout.events:
                yield {"type": "guardrail", **ev}
            text = gout.message if gout.blocked else gout.text
            if hold_output:
                yield {"type": "token", "text": text, "round": rnd}
            elif gout.blocked or gout.text != (msg.content or ""):
                yield {"type": "replace", "text": text}
            if not text.strip():
                text = "I wasn't able to produce an answer. Try rephrasing the request."
                yield {"type": "token", "text": text, "round": rnd}
            yield final(text, rnd, blocked=gout.blocked)
            return

        convo.append(_assistant_tool_message(msg))
        for tc in calls:
            name = tc.function.name
            try:
                args = json.loads(tc.function.arguments or "{}")
                if not isinstance(args, dict):
                    raise ValueError("arguments must be a JSON object")
            except ValueError:
                args = {}
                bad_args = True
            else:
                bad_args = False
            yield {"type": "tool_call", "id": tc.id, "name": name, "args": args, "round": rnd}
            t1 = time.monotonic()
            spec = tools_by_name.get(name)
            if bad_args:
                result = {"error": "The tool arguments were not valid JSON. Call the tool again with a JSON object."}
            elif spec is None:
                result = {"error": f"Tool '{name}' is not available. Available tools: {', '.join(tools_by_name) or 'none'}."}
            else:
                try:
                    result = runner(spec, args, now)
                except Exception as e:  # a faulty tool must not end the conversation
                    result = {"error": f"Tool '{name}' failed: {type(e).__name__}"}
            ms = int((time.monotonic() - t1) * 1000)
            yield {"type": "tool_result", "id": tc.id, "name": name, "result": _clip(result, TRACE_RESULT_CHARS), "ms": ms, "ok": "error" not in result}
            convo.append({"role": "tool", "tool_call_id": tc.id, "name": name, "content": json.dumps(_clip(result, MODEL_RESULT_CHARS), default=str, ensure_ascii=False)})

    yield {"type": "error", "code": "max_rounds", "message": f"Stopped after {cfg.max_rounds} tool rounds without a final answer. Raise the limit in the agent's settings or simplify the request.", "detail": ""}


def run_once(cfg: AgentConfig, messages: list[dict], runner: Callable[..., dict], now: datetime | None = None) -> dict:
    """Run a turn to completion and return {text, tool_calls, guardrails, usage, ...} (no streaming)."""
    out: dict[str, Any] = {"text": "", "tool_calls": [], "guardrails": [], "usage": None, "blocked": False, "error": None, "latency_ms": 0, "rounds": 0, "events": []}
    pending: dict[str, dict] = {}
    for ev in run_stream(cfg, messages, runner, now):
        t = ev["type"]
        if t == "token":
            continue
        if t == "tool_call":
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
        out["events"].append(ev)
    return out
