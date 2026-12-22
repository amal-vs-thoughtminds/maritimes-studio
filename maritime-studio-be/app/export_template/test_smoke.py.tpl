"""Smoke tests: the app starts, describes itself and runs its tools. No model key is needed.

    pip install -r requirements.txt pytest
    python -m pytest tests
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from app.main import AGENT, app  # noqa: E402

client = TestClient(app)


def test_health():
    body = client.get("/health").json()
    assert body["status"] == "ok" and body["agent"] == AGENT.name


def test_agent_card_lists_tools():
    card = client.get("/agent").json()
    assert card["name"] == AGENT.name
    assert {t["name"] for t in card["tools"]} == {t.name for t in AGENT.tools}


def test_chat_page_is_served():
    assert client.get("/").status_code == 200


def test_unknown_tool_is_a_404():
    assert client.post("/tools/does_not_exist", json={}).status_code == 404


def test_builtin_tools_run_without_a_model():
    for spec in AGENT.tools:
        if spec.kind == "builtin" and spec.name == "port_info":
            out = client.post("/tools/port_info", json={"port": "Rotterdam"}).json()
            assert out.get("port") == "Rotterdam"
            return
