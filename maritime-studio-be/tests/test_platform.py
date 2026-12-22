"""End-to-end checks for the studio API, driven against a local OpenAI-compatible model server."""
from __future__ import annotations

import io
import json
import zipfile

import pytest

SECRET = "sk-test-secret-1234"


def sse(resp) -> list[dict]:
    return [json.loads(l[6:]) for l in resp.text.splitlines() if l.startswith("data: ")]


@pytest.fixture(scope="module")
def agent(client, local_model):
    r = client.post("/api/agents", json={
        "name": "Test berth planner", "instructions": "You plan berths.", "model_id": local_model["model"]["id"],
        "tools": ["berth_availability"], "guardrails": ["pii_redaction"]})
    assert r.status_code == 201, r.text
    return r.json()


def test_boot_seeds_workspace(client):
    assert client.get("/api/health").json()["status"] == "ok"
    assert len(client.get("/api/agents").json()) >= 5
    assert any(t["kind"] == "builtin" for t in client.get("/api/tools").json())
    assert len(client.get("/api/fleet").json()["vessels"]) >= 50


def test_catalog_is_not_openai_only(client):
    types = {c["type"] for c in client.get("/api/providers/catalog").json()}
    assert {"openai", "gemini", "anthropic", "azure_openai", "ollama", "openai_compatible"} <= types


def test_provider_keys_are_masked_everywhere(client, local_model):
    for url in ("/api/providers", "/api/models", "/api/system"):
        assert SECRET not in client.get(url).text
    cred = local_model["provider"]["credentials"]["api_key"]
    assert cred.startswith("•") and cred.endswith("1234")


def test_provider_connection_test(client, local_model):
    r = client.post(f"/api/providers/{local_model['provider']['id']}/test")
    assert r.status_code == 200 and r.json()["ok"], r.text


def test_streamed_chat_with_tool_call_and_redaction(client, agent):
    r = client.post(f"/api/agents/{agent['id']}/chat", json={"message": "Is there a berth free at the port of Rotterdam?"})
    kinds = [e["type"] for e in sse(r)]
    assert "tool_call" in kinds and "tool_result" in kinds and kinds[-1] in ("final", "usage")
    r = client.post(f"/api/agents/{agent['id']}/chat", json={"message": "hello"})
    final = next(e for e in sse(r) if e["type"] == "final")
    assert "ops@example.com" not in json.dumps(final)  # output guardrail redacted the address


def test_runs_are_recorded(client, agent):
    runs = client.get("/api/runs", params={"agent_id": agent["id"]}).json()
    items = runs["items"] if isinstance(runs, dict) else runs
    assert items and client.get(f"/api/runs/{items[0]['id']}").status_code == 200


def test_http_tool_blocks_internal_addresses(client):
    r = client.post("/api/tools/test-draft", json={
        "args": {}, "config": {"kind": "http", "method": "GET", "url": "http://169.254.169.254/latest/meta-data"},
        "parameters": {"type": "object", "properties": {}}})
    assert r.status_code == 200
    assert "blocked" in json.dumps(r.json()).lower() or r.json().get("ok") is False


def test_tool_secrets_are_masked(client):
    r = client.post("/api/tools", json={
        "key": "vendor_lookup", "name": "Vendor lookup", "description": "Looks up a vendor record by id.",
        "parameters": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]},
        "config": {"kind": "http", "method": "GET", "url": "https://example.org/v/{id}", "auth": {"type": "bearer", "token": "tok-very-secret-9876"}}})
    assert r.status_code == 201, r.text
    assert "tok-very-secret-9876" not in r.text
    assert "tok-very-secret-9876" not in client.get("/api/tools").text


def test_guardrail_try_it(client):
    r = client.post("/api/guardrails/try", json={"text": "card 4111 1111 1111 1111", "stage": "input", "guardrail": {
        "key": "tmp_pii", "name": "tmp", "type": "pii", "stages": ["input"], "action": "redact", "config": {"detectors": ["credit_card"]}}})
    assert r.status_code == 200 and "4111 1111 1111 1111" not in json.dumps(r.json())


def test_versions_and_evals(client, agent):
    assert client.post(f"/api/agents/{agent['id']}/publish", json={"note": "first"}).status_code == 201
    assert len(client.get(f"/api/agents/{agent['id']}/versions").json()) >= 1
    c = client.post(f"/api/agents/{agent['id']}/evals/cases", json={
        "name": "greets", "prompt": "hello", "expect": {"tools_not_called": ["berth_availability"]}})
    assert c.status_code == 201
    assert client.post(f"/api/agents/{agent['id']}/evals/run").status_code == 202


def test_export_has_no_secrets_and_runtime_is_verbatim(client, agent):
    preview = client.get(f"/api/agents/{agent['id']}/export/preview")
    assert preview.status_code == 200
    r = client.get(f"/api/agents/{agent['id']}/export")
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    z = zipfile.ZipFile(io.BytesIO(r.content))
    names = z.namelist()
    assert any(n.endswith("Dockerfile") for n in names) and any(n.endswith("main.py") for n in names)
    for n in names:
        assert SECRET.encode() not in z.read(n), n
    rt = next(n for n in names if n.endswith("agent_runtime.py"))
    from pathlib import Path
    assert z.read(rt) == Path("app/runtime/agent_runtime.py").read_bytes()
