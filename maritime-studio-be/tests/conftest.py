"""Shared fixtures: a PostgreSQL test database and a local OpenAI-compatible model server."""
from __future__ import annotations

import json
import os
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

_tmp = tempfile.mkdtemp(prefix="studio-tests-")
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL", "postgresql+psycopg://studio:studio_local_pw@localhost:5433/studio_test")
os.environ["SECRET_FILE"] = f"{_tmp}/secret.key"
for k in ("OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "ANTHROPIC_API_KEY", "MISTRAL_API_KEY",
          "GROQ_API_KEY", "DEEPSEEK_API_KEY", "XAI_API_KEY", "OPENROUTER_API_KEY"):
    os.environ[k] = ""  # blank, not removed: a blank value also overrides a developer's .env


def _chunk(delta: dict, finish=None) -> str:
    body = {"id": "c1", "object": "chat.completion.chunk", "created": 1, "model": "local-model",
            "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
    return "data: " + json.dumps(body) + "\n\n"


class FakeModel(BaseHTTPRequestHandler):
    """Speaks just enough of the chat-completions protocol, with tool calling."""
    requests: list[dict] = []

    def log_message(self, *a):  # keep test output quiet
        pass

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("content-length", 0)))
        req = json.loads(raw or b"{}")
        FakeModel.requests.append(req)
        msgs = req.get("messages", [])
        last = msgs[-1] if msgs else {}
        wants_tool = bool(req.get("tools")) and last.get("role") == "user" and "port" in str(last.get("content", "")).lower()
        if last.get("role") == "tool":
            msg = {"role": "assistant", "content": "Berth availability confirmed: " + str(last.get("content"))[:60]}
            calls = None
        elif wants_tool:
            name = req["tools"][0]["function"]["name"]
            calls = [{"id": "call_1", "type": "function", "function": {"name": name, "arguments": json.dumps({})}}]
            msg = {"role": "assistant", "content": None, "tool_calls": calls}
        else:
            msg = {"role": "assistant", "content": "Hello from the local model. Email me at ops@example.com."}
            calls = None
        usage = {"prompt_tokens": 20, "completion_tokens": 12, "total_tokens": 32}
        if req.get("stream"):
            self.send_response(200)
            self.send_header("content-type", "text/event-stream")
            self.end_headers()
            out = []
            if calls:
                out.append(_chunk({"role": "assistant", "tool_calls": [{"index": 0, **calls[0]}]}))
                out.append(_chunk({}, "tool_calls"))
            else:
                words = msg["content"].split(" ")
                for i, w in enumerate(words):
                    out.append(_chunk({"content": w + (" " if i < len(words) - 1 else "")}))
                out.append(_chunk({}, "stop"))
            final = {"id": "c1", "object": "chat.completion.chunk", "created": 1, "model": "local-model", "choices": [], "usage": usage}
            out.append("data: " + json.dumps(final) + "\n\n")
            out.append("data: [DONE]\n\n")
            self.wfile.write("".join(out).encode())
            return
        body = {"id": "c1", "object": "chat.completion", "created": 1, "model": "local-model",
                "choices": [{"index": 0, "message": msg, "finish_reason": "tool_calls" if calls else "stop"}], "usage": usage}
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


@pytest.fixture(scope="session")
def fake_model():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeModel)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}/v1"
    srv.shutdown()


@pytest.fixture(scope="session")
def client():
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="session")
def local_model(client, fake_model):
    """A custom OpenAI-compatible provider and model pointing at the local server."""
    r = client.post("/api/providers", json={
        "name": "Local endpoint", "type": "openai_compatible",
        "credentials": {"api_base": fake_model, "api_key": "sk-test-secret-1234"},
        "models": ["local-model"]})
    assert r.status_code == 201, r.text
    prov = r.json()
    m = next(x for x in client.get("/api/models").json() if x["provider_id"] == prov["id"])
    return {"provider": prov, "model": m}
