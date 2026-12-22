"""Evaluations: run an agent against saved test cases and grade each answer against what it should do."""
from __future__ import annotations

import threading
import time

from sqlalchemy import select

from app.db import SessionLocal
from app.models import Agent, EvalCase, EvalRun
from app.services import llm_config, runs
from app.services.llm_config import ConfigError

EXPECT_KEYS = ("tools_called", "tools_not_called", "contains", "not_contains", "blocked", "max_tool_calls")


def clean_expect(expect: dict | None) -> dict:
    out: dict = {}
    for k in ("tools_called", "tools_not_called", "contains", "not_contains"):
        vals = [str(x).strip() for x in (expect or {}).get(k, []) if str(x).strip()]
        if vals:
            out[k] = vals
    if (expect or {}).get("blocked") is not None:
        out["blocked"] = bool(expect["blocked"])
    if (expect or {}).get("max_tool_calls") not in (None, ""):
        out["max_tool_calls"] = max(0, int(expect["max_tool_calls"]))
    return out


def grade(expect: dict, result: dict) -> list[dict]:
    """One check per expectation. An answer with an error fails every check that needs an answer."""
    text = (result.get("text") or "").lower()
    called = [t["name"] for t in result.get("tool_calls", [])]
    checks: list[dict] = []
    for name in expect.get("tools_called", []):
        checks.append({"label": f"Calls {name}", "ok": name in called})
    for name in expect.get("tools_not_called", []):
        checks.append({"label": f"Does not call {name}", "ok": name not in called})
    for s in expect.get("contains", []):
        checks.append({"label": f"Answer mentions “{s}”", "ok": s.lower() in text})
    for s in expect.get("not_contains", []):
        checks.append({"label": f"Answer avoids “{s}”", "ok": s.lower() not in text})
    if "blocked" in expect:
        checks.append({"label": "Is blocked by a guardrail" if expect["blocked"] else "Is not blocked", "ok": bool(result.get("blocked")) == expect["blocked"]})
    if "max_tool_calls" in expect:
        checks.append({"label": f"Uses at most {expect['max_tool_calls']} tool calls", "ok": len(called) <= expect["max_tool_calls"]})
    if result.get("error"):
        checks.append({"label": "Completes without an error", "ok": False})
    elif not checks:
        checks.append({"label": "Completes without an error", "ok": True})
    return checks


def _execute(eval_id: str, agent_id: str) -> None:
    db = SessionLocal()
    t0 = time.monotonic()
    try:
        row = db.get(EvalRun, eval_id)
        cases = list(db.scalars(select(EvalCase).where(EvalCase.agent_id == agent_id).order_by(EvalCase.created_at)))
        results: list[dict] = []
        for case in cases:
            res = runs.invoke(agent_id, case.prompt, source="eval")
            checks = grade(case.expect or {}, res)
            results.append({"case_id": case.id, "name": case.name, "prompt": case.prompt, "passed": all(c["ok"] for c in checks), "checks": checks, "output": res["text"],
                            "tools": [t["name"] for t in res["tool_calls"]], "latency_ms": res["latency_ms"], "cost_usd": (res["usage"] or {}).get("cost_usd"),
                            "error": (res["error"] or {}).get("message"), "run_id": res["run_id"]})
            row.results, row.passed = list(results), sum(1 for r in results if r["passed"])
            db.commit()
        row.status, row.duration_ms = "done", int((time.monotonic() - t0) * 1000)
        db.commit()
    except Exception as e:  # never leave a run stuck in "running"
        row = db.get(EvalRun, eval_id)
        if row:
            row.status, row.duration_ms = "error", int((time.monotonic() - t0) * 1000)
            row.results = [*(row.results or []), {"case_id": None, "name": "Evaluation stopped", "passed": False, "checks": [], "output": "", "tools": [], "latency_ms": 0, "error": f"{type(e).__name__}: {e}"[:300]}]
            db.commit()
    finally:
        db.close()


def start(db, agent: Agent, wait: bool = False) -> EvalRun:
    cases = db.scalar(select(EvalCase.id).where(EvalCase.agent_id == agent.id).limit(1))
    if cases is None:
        raise ValueError("Add at least one test case first.")
    n = len(list(db.scalars(select(EvalCase.id).where(EvalCase.agent_id == agent.id))))
    try:
        model, _ = llm_config.resolve(db, agent.model_id)
        label = model.name
    except ConfigError as e:
        raise ValueError(e.message)
    row = EvalRun(agent_id=agent.id, status="running", model_label=label, total=n, passed=0, results=[])
    db.add(row)
    db.commit()
    thread = threading.Thread(target=_execute, args=(row.id, agent.id), daemon=True, name=f"eval-{row.id[:8]}")
    thread.start()
    if wait:
        thread.join()
        db.refresh(row)
    return row
