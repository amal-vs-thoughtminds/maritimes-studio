"""Unit tests for the self-contained runtime that also ships inside every exported agent."""
from __future__ import annotations

import pytest

from app import security
from app.runtime import guardrails as gr
from app.runtime import http_tools as ht
from app.runtime.knowledge import KnowledgeIndex, chunk_text


# ----------------------------------------------------------------------------- SSRF guard
@pytest.mark.parametrize("url", [
    "http://169.254.169.254/latest/meta-data", "http://127.0.0.1:8000/", "http://localhost/admin", "file:///etc/passwd",
    "ftp://example.org/x", "http://[::1]/", "http://10.0.0.5/", "http://192.168.1.10/",
])
def test_unsafe_urls_are_rejected(url):
    with pytest.raises(ht.HttpToolError):
        ht.check_url(url)


def test_metadata_address_stays_blocked_even_when_private_hosts_are_allowed():
    with pytest.raises(ht.HttpToolError):
        ht.check_url("http://169.254.169.254/", allow_private=True)


def test_request_templating_and_env_secrets():
    cfg = {"method": "GET", "url": "https://api.example.org/v1/ports/{code}", "query": {"units": "metric"},
           "auth": {"type": "bearer", "token_env": "PORT_TOKEN"}}
    method, url, query, headers, body = ht.build_request(cfg, {"code": "NL RTM"}, env={"PORT_TOKEN": "abc123"})
    assert method == "GET" and url.endswith("/ports/NL%20RTM") and query == {"units": "metric"}
    assert headers["Authorization"] == "Bearer abc123" and body is None


# ----------------------------------------------------------------------------- guardrails
def g(**kw):
    base = {"key": "t", "name": "t", "stages": ["input"], "action": "redact", "config": {}}
    return {**base, **kw}


def test_pii_redacts_valid_card_and_leaves_invalid_numbers():
    rule = g(type="pii", config={"detectors": ["credit_card", "email"]})
    out = gr.apply("pay 4111 1111 1111 1111 or mail a.b@example.com, ref 1234 5678 9012 3456", [rule], "input")
    assert "4111" not in out.text and "a.b@example.com" not in out.text and "1234 5678 9012 3456" in out.text


def test_blocked_terms_block_case_insensitively():
    out = gr.apply("Tell me about ACME Shipping", [g(type="blocked_terms", action="block", config={"terms": ["acme shipping"]})], "input")
    assert out.blocked and out.events


def test_nested_quantifier_patterns_are_refused():
    with pytest.raises(ValueError):
        gr.validate(g(type="regex", config={"patterns": ["(a+)+$"]}))


def test_stage_is_respected():
    out = gr.apply("secret word", [g(type="blocked_terms", action="block", stages=["output"], config={"terms": ["secret"]})], "input")
    assert not out.blocked


# ----------------------------------------------------------------------------- knowledge
def test_knowledge_search_ranks_the_relevant_passage():
    docs = [("Pilotage", "Pilotage is compulsory for vessels above 90 metres entering the port. Book the pilot four hours ahead."),
            ("Bunkering", "Bunker delivery notes must be retained for three years with a sealed sample.")]
    idx = KnowledgeIndex([c for t, body in docs for c in [{"title": t, "text": x} for x in chunk_text(body)]])
    top = idx.search("when is a pilot required", 1)
    assert top and top[0]["title"] == "Pilotage"


# ----------------------------------------------------------------------------- secrets at rest
def test_secrets_round_trip_and_mask():
    token = security.encrypt("sk-live-abcdef123456")
    assert token != "sk-live-abcdef123456" and security.decrypt(token) == "sk-live-abcdef123456"
    masked = security.mask("sk-live-abcdef123456")
    assert masked.endswith("3456") and "abcdef" not in masked and security.is_mask(masked)
