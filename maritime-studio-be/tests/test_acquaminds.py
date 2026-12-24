"""The AcquaMinds agents' tools (the Port of Barcelona) and the seven agents in the workspace."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.runtime import acquaminds as acq
from app.runtime import maritime_core as mc

UTC = timezone.utc
NOW = datetime(2026, 12, 23, 11, 37, tzinfo=UTC)
DS = mc.Dataset({})
AGENTS = ("Nova", "Helm", "Echo", "Compass", "Beacon", "Tide", "Gateway")


def run(key: str, args: dict | None = None, now: datetime = NOW) -> dict:
    return mc.run_builtin(DS, key, args or {}, now)


def test_every_tool_is_in_the_catalog():
    keys = {c["key"] for c in mc.catalog()}
    assert set(acq.TOOLS) <= keys
    assert all(acq.TOOLS[k]["category"].startswith("AcquaMinds") for k in acq.TOOLS)


@pytest.mark.parametrize("hours", [-20, 0, 5, 30, 77])
def test_the_port_holds_together(hours):
    pic = acq.picture(NOW + timedelta(hours=hours))
    for b in acq.BERTHS:  # one ship at a berth at a time, with room to turn round
        calls = sorted((v for v in pic.plan.visits if v.berth is b), key=lambda v: v.berth_at)
        for x, y in zip(calls, calls[1:]):
            assert x.leaves_at + timedelta(minutes=15) <= y.berth_at, (b.code, x.ship.name, y.ship.name)
        assert all(not acq.fits(v.ship, b) for v in calls)
    by_crew: dict[str, list] = {}
    for j in pic.plan.jobs:
        for c in j.crew:
            by_crew.setdefault(c, []).append(j)
    for c, jobs in by_crew.items():  # one job at a time
        jobs.sort(key=lambda j: j.start)
        assert all(x.end <= y.start for x, y in zip(jobs, jobs[1:])), c


def test_the_same_moment_gives_the_same_picture():
    a, b = run("acq_port_overview"), run("acq_port_overview")
    assert a == b and a["berths"]["total"] == 9


@pytest.mark.parametrize("key", [k for k, t in acq.TOOLS.items() if not t["parameters"]["required"]])
def test_tools_without_inputs_run(key):
    out = run(key)
    assert "error" not in out, out


def test_ship_tools_run_for_the_ships_in_port():
    pic = acq.picture(NOW)
    for v in pic.visits[:8]:
        for key in ("acq_ship_status", "acq_berth_options", "acq_ship_crew_jobs", "acq_ship_conversation", "acq_emergency_berth"):
            out = run(key, {"ship": v.ship.name.lower()})
            assert "error" not in out, (key, v.ship.name, out)


def test_berth_options_respect_the_rules():
    pic = acq.picture(NOW)
    v = next(v for v in pic.visits if v.ship.type == acq.CONTAINER)
    out = run("acq_berth_options", {"ship": v.ship.name})
    assert {o["berth"] for o in out["options"]} <= {"BEST-T1-B4", "BEST-T2-B1"}
    assert any("not container" in x["why_not"] for x in out["berths_that_do_not_fit"])


def test_a_proposal_must_be_a_checked_option():
    out = run("acq_propose_berth_plan", {"ship": "EVER ONWARDS", "berth": "SOUTH-CARGO-B3"})
    assert "error" in out and "not an option" in out["error"]
    with acq.scratch_state():
        ok = run("acq_propose_berth_plan", {"ship": "EVER ONWARDS", "berth": "BEST-T2-B1", "reason": "the only berth deep enough"})
    assert ok["status"] == "Waiting for the Port Authority" and ok["proposal"].startswith("PRP-")


def test_trucks_wait_for_customs():
    held = next((ld for h in range(0, 96, 6) for ld in acq.plan_at(NOW + timedelta(hours=h)).loads if ld["customs"] == "Held" and ld["released_at"] is None), None)
    assert held is not None
    when = held["ready_at"] + timedelta(minutes=30)
    out = run("acq_assign_truck", {"container": held["container"]}, when)
    assert "error" in out and "customs" in out["error"]


def test_incidents_tell_the_right_people():
    with acq.scratch_state():
        out = run("acq_open_incident", {"category": "pollution", "severity": "serious", "description": "Oil sheen beside the ship during bunkering"})
        board = run("acq_incident_board")
    assert any("SASEMAR" in n for n in out["notify"]) and out["immediate_actions"][0].startswith("Stop")
    assert any(i["reference"] == out["reference"] for i in board["incidents"])


def test_times_are_port_local_time():
    assert acq.lt(datetime(2026, 12, 23, 11, 0, tzinfo=UTC)) == "2026-12-23 12:00"  # CET
    assert acq.lt(datetime(2026, 7, 1, 11, 0, tzinfo=UTC)) == "2026-07-01 13:00"  # CEST
    assert acq.parse_time("2026-12-23 12:00", NOW) == datetime(2026, 12, 23, 11, 0, tzinfo=UTC)


def test_the_seven_agents_are_in_the_workspace(client):
    agents = {a["name"]: a for a in client.get("/api/agents").json() if a["category"] == "AcquaMinds"}
    assert set(agents) == set(AGENTS)
    tools = {t["key"] for t in client.get("/api/tools").json()}
    guards = {g["key"] for g in client.get("/api/guardrails").json()}
    for name in AGENTS:
        a = agents[name]
        assert a["status"] == "published" and a["published_version"] >= 2 and not a["has_unpublished_changes"]
        assert set(a["tools"]) <= tools and set(a["guardrails"]) <= guards and a["knowledge_ids"]
        assert len(a["instructions"]) > 1500 and len(a["starters"]) >= 4
        assert len(client.get(f"/api/agents/{a['id']}/evals/cases").json()) >= 3
    runs = client.get("/api/runs", params={"agent_id": agents["Nova"]["id"], "limit": 5}).json()
    assert runs["total"] > 10
    detail = client.get(f"/api/runs/{runs['items'][0]['id']}").json()
    assert any(s["type"] == "tool_call" and s["name"].startswith("acq_") for s in detail["trace"])
    templates = [t["name"] for t in client.get("/api/templates").json()]
    assert templates[:7] == list(AGENTS)
