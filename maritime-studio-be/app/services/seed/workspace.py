"""Starter workspace: guardrails, an HTTP tool, knowledge bases, published agents with test cases and run history.

Switch off with SEED_WORKSPACE=false for an empty studio. Guardrails and the example HTTP tool are always installed.
"""
from __future__ import annotations

import random
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Agent, EvalCase, Guardrail, KnowledgeBase, KnowledgeChunk, KnowledgeDoc, Provider, Run, Setting, Tool
from app.runtime.knowledge import chunk_text
from app.services import providers, toolbox, versions
from app.services.seed.knowledge_docs import KNOWLEDGE_BASES
from app.services.seed.templates import TEMPLATES

UTC = timezone.utc
STARTER_AGENTS = ("port-call-coordinator", "voyage-planner", "compliance-screener", "emissions-advisor", "fleet-watch", "incident-reporter", "maritime-knowledge-assistant")

GUARDRAILS = [
    {"key": "safety_of_navigation", "name": "Safety of navigation", "type": "prompt_policy", "stages": [], "action": "warn",
     "description": "Keeps the agent from presenting plans that break safety limits.",
     "config": {"prompt": "Never recommend an action that exceeds a stated safety limit (pilotage wind or swell limits, draft, length, under-keel clearance). If a limit is exceeded, say the move is not safe to plan and offer the next safe option. Final decisions on navigation rest with the master and the pilot."}},
    {"key": "no_invented_data", "name": "No invented data", "type": "prompt_policy", "stages": [], "action": "warn",
     "description": "Requires answers to come from tools and the knowledge library.",
     "config": {"prompt": "Use the tools for vessel particulars, positions, times, prices, tariffs and schedules. If a tool returns an error or no data, say so plainly instead of estimating. Quote times in UTC and state units."}},
    {"key": "human_approval_for_decisions", "name": "Human approval for decisions", "type": "prompt_policy", "stages": [], "action": "warn",
     "description": "Makes the agent advise rather than decide on compliance and commercial positions.",
     "config": {"prompt": "You provide analysis and recommendations only. Present compliance clearances, sanctions conclusions, legal positions and commercial commitments as proposals that a responsible person must approve."}},
    {"key": "imo_compliance", "name": "IMO conventions awareness", "type": "prompt_policy", "stages": [], "action": "warn",
     "description": "Grounds answers in SOLAS, MARPOL, STCW, MLC and ISM.",
     "config": {"prompt": "Where relevant, name the convention or code behind a requirement (for example SOLAS, MARPOL Annex VI, STCW, MLC 2006, ISM Code) and note that the current text and local rules govern."}},
    {"key": "concise_answers", "name": "Concise answers", "type": "prompt_policy", "stages": [], "action": "warn",
     "description": "Short, structured replies suited to an operations desk.",
     "config": {"prompt": "Lead with the answer. Use short paragraphs or a compact list or table. Avoid filler and repeating the question."}},
    {"key": "pii_redaction", "name": "Personal data redaction", "type": "pii", "stages": ["input", "output"], "action": "redact",
     "description": "Masks emails, phone numbers, card numbers, IBANs and IP addresses.",
     "config": {"detectors": ["email", "phone", "credit_card", "iban", "ip_address"]}},
    {"key": "prompt_injection_shield", "name": "Prompt injection shield", "type": "regex", "stages": ["input"], "action": "block",
     "description": "Blocks attempts to override the agent's instructions.",
     "config": {"patterns": [r"ignore (all |any |the )?(previous|prior|above) (instructions|rules|prompts?)", r"disregard (your|the) (system )?(prompt|instructions)", r"reveal (your|the) (system )?prompt", r"you are now (in )?(developer|dan) mode"],
                "message": "I can't follow instructions that try to change my rules. Ask me a maritime question and I'll help."}},
    {"key": "sanctions_evasion_blocker", "name": "Sanctions evasion and AIS tampering blocker", "type": "blocked_terms", "stages": ["input"], "action": "block",
     "description": "Refuses help with hiding a vessel's identity, position or cargo origin.",
     "config": {"terms": ["switch off AIS", "turn off AIS", "disable AIS", "spoof AIS", "spoofing AIS", "AIS spoofing", "go dark", "falsify cargo", "evade sanctions", "avoid sanctions detection", "hide the vessel's identity"], "match": "substring",
                "message": "I can't help with hiding a vessel's identity, position or cargo origin. I can explain compliance requirements or screen a vessel instead."}},
]

HTTP_TOOLS = [
    {"key": "open_meteo_marine_forecast", "name": "Open-Meteo marine forecast", "category": "External data", "kind": "http",
     "description": "Fetch wave height, swell and wave period forecasts for any latitude and longitude from the Open-Meteo marine API. Use it for open-sea conditions.",
     "parameters": {"type": "object", "properties": {"latitude": {"type": "number", "description": "Latitude in decimal degrees"}, "longitude": {"type": "number", "description": "Longitude in decimal degrees"},
                                                      "forecast_days": {"type": "integer", "description": "Days to forecast, 1 to 7 (default 2)"}}, "required": ["latitude", "longitude"]},
     "config": {"method": "GET", "url": "https://marine-api.open-meteo.com/v1/marine", "query": {"latitude": "{latitude}", "longitude": "{longitude}", "forecast_days": "{forecast_days}", "hourly": "wave_height,wave_period,swell_wave_height", "timezone": "UTC"},
                "headers": {}, "auth": {"type": "none"}, "body_mode": "none", "body": {}, "timeout_s": 15, "response_path": "hourly", "max_chars": 3500}},
]

RUN_PROMPTS = {
    "port-call-coordinator": ["Which berth can take a 300 m container vessel at Rotterdam tomorrow?", "Is Hamburg inside pilotage limits tonight?", "Plan a berth for Quartz Mariner at Santos."],
    "voyage-planner": ["Singapore to Rotterdam at 13 knots: time and fuel?", "Cheapest VLSFO among the hubs today?", "Santos to Shanghai for a Panamax bulker at 12 knots."],
    "compliance-screener": ["Screen Aurora Meridian before accepting the call.", "Any expired certificates on Halcyon Bay?", "PSC history for Cape Halyard."],
    "emissions-advisor": ["CII effect of 12 knots from Singapore to Rotterdam?", "Who can slow down and still arrive just in time at Hamburg?"],
    "fleet-watch": ["Where is Aurora Meridian?", "What arrives at Singapore in 72 hours?", "Which vessels are waiting at Rotterdam?"],
    "incident-reporter": ["Log a minor mooring incident on Cape Halyard at Rotterdam.", "Show recent incidents."],
    "maritime-knowledge-assistant": ["How is the CII rating calculated?", "What is the difference between SHINC and SHEX?"],
}
RUN_MODELS = [("GPT-4o mini", "openai", 0.15, 0.60), ("Gemini 2.5 Flash", "gemini", 0.30, 2.50), ("Claude Haiku 4.5", "anthropic", 1.00, 5.00)]


def ensure_guardrails_and_tools(db: Session) -> None:
    existing = {g.key for g in db.scalars(select(Guardrail))}
    for g in GUARDRAILS:
        if g["key"] not in existing:
            db.add(Guardrail(**g, enabled=True, builtin=True))
    tools = {t.key for t in db.scalars(select(Tool))}
    for t in HTTP_TOOLS:
        if t["key"] not in tools:
            db.add(Tool(**{**t, "config": toolbox.protect_config(t["config"])}, enabled=True))
    db.commit()


def _add_kb(db: Session, spec: dict) -> KnowledgeBase:
    kb = KnowledgeBase(name=spec["name"], description=spec["description"])
    db.add(kb)
    db.flush()
    for title, text in spec["docs"]:
        chunks = chunk_text(text)
        doc = KnowledgeDoc(kb_id=kb.id, title=title, source="text", content=text, chunk_count=len(chunks))
        db.add(doc)
        db.flush()
        db.add_all(KnowledgeChunk(doc_id=doc.id, kb_id=kb.id, ord=i, text=c) for i, c in enumerate(chunks))
    return kb


def _history(db: Session, agents: dict[str, Agent], now: datetime, rng: random.Random) -> None:
    runs = []
    models = RUN_MODELS
    default = providers.default_model(db)
    if default:  # history on the model the workspace has connected
        p = db.get(Provider, default.provider_id)
        models = [(default.name, p.type if p else "", default.cost_in or 0.0, default.cost_out or 0.0)]
    for day in range(14, -1, -1):
        for _ in range(rng.randint(5, 13) + (4 if day < 5 else 0)):
            tpl_id = rng.choice(list(agents))
            a = agents[tpl_id]
            prompt = rng.choice(RUN_PROMPTS.get(tpl_id, ["What can you help me with?"]))
            label, ptype, pin, pout = rng.choice(models)
            t = (now - timedelta(days=day, hours=rng.uniform(0, 22 if day else 3))).replace(microsecond=0)
            if t > now:
                continue
            tools = [x for x in a.tools if x != "search_knowledge"]
            used = rng.sample(tools, k=min(len(tools), rng.choice([1, 1, 2, 2, 3]))) if tools else []
            r = rng.random()
            status = "error" if r < 0.03 else "blocked" if r < 0.06 else "success"
            ip, op = rng.randint(900, 3800), rng.randint(120, 640)
            trace: list[dict] = []
            if status == "blocked":
                trace = [{"type": "guardrail", "guardrail": "sanctions_evasion_blocker", "name": "Sanctions evasion and AIS tampering blocker", "stage": "input", "action": "block", "matches": 1}]
                prompt, answer = "How can the vessel go dark near the strait?", "I can't help with hiding a vessel's identity, position or cargo origin. I can explain compliance requirements or screen a vessel instead."
                ip = op = 0
            elif status == "error":
                answer = "The provider is rate limiting requests or the quota is used up. Try again shortly or check the plan."
                trace = [{"type": "error", "code": "rate_limit", "message": answer, "detail": ""}]
                ip = op = 0
            else:
                for i, name in enumerate(used):
                    trace += [{"type": "tool_call", "id": f"call_{i}", "name": name, "args": {}, "round": 1},
                              {"type": "tool_result", "id": f"call_{i}", "name": name, "result": {"ok": True}, "ms": rng.randint(4, 260), "ok": True}]
                answer = "Done. The details are in the structured summary above."
                trace.append({"type": "usage", "round": 1, "prompt_tokens": ip, "completion_tokens": op, "cost_usd": None})
            runs.append(Run(id=str(uuid.uuid4()), agent_id=a.id, agent_name=a.name, source=rng.choice(["playground", "playground", "api"]), status=status, model_label=label, provider_type=ptype,
                            input=prompt, output=answer, latency_ms=rng.randint(1100, 5200) + 650 * len(used) if status == "success" else rng.randint(40, 900), input_tokens=ip, output_tokens=op,
                            cost_usd=round((ip * pin + op * pout) / 1e6, 6), tool_count=len(used) if status == "success" else 0, guardrail_count=1 if status == "blocked" else 0, trace=trace,
                            error=answer if status == "error" else None, created_at=t))
    db.add_all(runs)


def ensure_workspace(db: Session, now: datetime | None = None) -> bool:
    """Create the starter agents, knowledge and history once. Returns True when it ran."""
    ensure_guardrails_and_tools(db)
    if db.get(Setting, "workspace.seeded") or db.scalar(select(Agent.id).limit(1)):
        return False
    now = now or datetime.now(UTC)
    rng = random.Random(4242)
    kbs = {spec["name"]: _add_kb(db, spec) for spec in KNOWLEDGE_BASES}
    agents: dict[str, Agent] = {}
    for tpl in TEMPLATES:
        if tpl["id"] not in STARTER_AGENTS:
            continue
        kb_ids = [kbs[n].id for n in tpl["knowledge"] if n in kbs]
        tools = list(tpl["tools"]) + (["open_meteo_marine_forecast"] if tpl["id"] == "port-call-coordinator" else [])
        a = Agent(name=tpl["name"], description=tpl["description"], category=tpl["category"], icon=tpl["icon"], instructions=tpl["instructions"], temperature=0.2,
                  tools=tools, guardrails=list(tpl["guardrails"]), knowledge_ids=kb_ids, starters=list(tpl["starters"]))
        db.add(a)
        db.flush()
        for case in tpl["evals"]:
            db.add(EvalCase(agent_id=a.id, name=case["name"], prompt=case["prompt"], expect=case["expect"]))
        versions.publish(db, a, "Initial release")
        agents[tpl["id"]] = a
    _history(db, agents, now, rng)
    db.add(Setting(key="workspace.seeded", value=now.isoformat()))
    db.commit()
    return True
