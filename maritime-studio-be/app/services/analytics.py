"""Dashboard numbers: usage, quality and spend across runs."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Agent, EvalRun, Guardrail, KnowledgeBase, LLMModel, Provider, Run, Tool
from app.services import providers


def _pct(values: list[int], q: float) -> int:
    if not values:
        return 0
    values = sorted(values)
    return values[min(len(values) - 1, int(q * len(values)))]


def dashboard(db: Session, days: int = 14) -> dict:
    now = datetime.now(timezone.utc)
    since = (now - timedelta(days=days)).replace(hour=0, minute=0, second=0, microsecond=0)
    runs = list(db.scalars(select(Run).where(Run.created_at >= since).order_by(Run.created_at)))
    total = len(runs)
    ok = sum(1 for r in runs if r.status in ("success", "blocked"))
    latencies = [r.latency_ms for r in runs if r.status == "success"]

    per_day: dict[str, dict] = {(since + timedelta(days=i)).strftime("%Y-%m-%d"): {"runs": 0, "errors": 0, "cost_usd": 0.0} for i in range(days + 1)}
    tools, agents, models = Counter(), defaultdict(lambda: {"runs": 0, "errors": 0, "cost_usd": 0.0, "latency": []}), defaultdict(lambda: {"runs": 0, "tokens": 0, "cost_usd": 0.0})
    guardrail_hits = Counter()
    for r in runs:
        d = per_day.get(r.created_at.strftime("%Y-%m-%d"))
        if d:
            d["runs"] += 1
            d["errors"] += r.status == "error"
            d["cost_usd"] += r.cost_usd
        a = agents[(r.agent_id or "", r.agent_name)]
        a["runs"] += 1
        a["errors"] += r.status == "error"
        a["cost_usd"] += r.cost_usd
        a["latency"].append(r.latency_ms)
        m = models[r.model_label or "unknown"]
        m["runs"] += 1
        m["tokens"] += r.input_tokens + r.output_tokens
        m["cost_usd"] += r.cost_usd
        for step in r.trace or []:
            if step.get("type") == "tool_call":
                tools[step.get("name", "?")] += 1
            elif step.get("type") == "guardrail":
                guardrail_hits[step.get("name") or step.get("guardrail") or "?"] += 1

    last_eval = db.scalar(select(EvalRun).where(EvalRun.status == "done").order_by(EvalRun.created_at.desc()).limit(1))
    models_count = db.scalar(select(func.count(LLMModel.id)).where(LLMModel.enabled.is_(True))) or 0
    connected = db.scalar(select(func.count(Provider.id)).where(Provider.status == "connected")) or 0
    providers_count = db.scalar(select(func.count(Provider.id))) or 0
    default = providers.default_model(db)
    agents_count = db.scalar(select(func.count(Agent.id))) or 0
    return {
        "totals": {"agents": agents_count, "published": db.scalar(select(func.count(Agent.id)).where(Agent.status == "published")) or 0,
                   "tools": db.scalar(select(func.count(Tool.id)).where(Tool.enabled.is_(True))) or 0, "models": models_count, "providers": providers_count,
                   "guardrails": db.scalar(select(func.count(Guardrail.id)).where(Guardrail.enabled.is_(True))) or 0, "knowledge_bases": db.scalar(select(func.count(KnowledgeBase.id))) or 0},
        "window_days": days,
        "runs": {"total": total, "success_rate": round(ok / total * 100, 1) if total else None, "avg_latency_ms": int(sum(latencies) / len(latencies)) if latencies else 0,
                 "p95_latency_ms": _pct(latencies, 0.95), "tokens": sum(r.input_tokens + r.output_tokens for r in runs), "cost_usd": round(sum(r.cost_usd for r in runs), 4),
                 "tool_calls": sum(tools.values()), "guardrail_interventions": sum(guardrail_hits.values()), "last_24h": sum(1 for r in runs if r.created_at >= now - timedelta(hours=24))},
        "per_day": [{"date": k, **{**v, "cost_usd": round(v["cost_usd"], 4)}} for k, v in per_day.items()],
        "top_tools": [{"name": k, "calls": n} for k, n in tools.most_common(8)],
        "top_guardrails": [{"name": k, "hits": n} for k, n in guardrail_hits.most_common(5)],
        "agents": sorted(({"agent_id": k[0], "name": k[1], "runs": v["runs"], "error_rate": round(v["errors"] / v["runs"] * 100, 1), "cost_usd": round(v["cost_usd"], 4),
                           "avg_latency_ms": int(sum(v["latency"]) / len(v["latency"]))} for k, v in agents.items()), key=lambda x: -x["runs"])[:6],
        "models": sorted(({"model": k, **{**v, "cost_usd": round(v["cost_usd"], 4)}} for k, v in models.items()), key=lambda x: -x["runs"])[:6],
        "last_eval": {"agent_id": last_eval.agent_id, "passed": last_eval.passed, "total": last_eval.total, "at": last_eval.created_at.isoformat()} if last_eval else None,
        "setup": [
            {"key": "provider", "label": "Connect a model provider", "done": providers_count > 0, "href": "/models", "hint": "OpenAI, Gemini, Claude, Mistral, Azure, Bedrock, Ollama or any compatible endpoint."},
            {"key": "tested", "label": "Test the connection", "done": connected > 0, "href": "/models", "hint": "Send a one-line request to confirm the key works."},
            {"key": "agent", "label": "Create or publish an agent", "done": agents_count > 0, "href": "/agents", "hint": "Start from a template or build one from scratch."},
            {"key": "run", "label": "Run your first conversation", "done": total > 0, "href": "/agents", "hint": "Open an agent and use the Playground."},
        ],
        "default_model": {"id": default.id, "name": default.name} if default else None,
    }
