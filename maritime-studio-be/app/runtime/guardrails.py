"""Guardrail engine. Standard library only; shared by the studio and exported agents.

A guardrail is a dict: {key, name, type, stages, action, config, enabled}.
  type     prompt_policy | blocked_terms | regex | pii
  stages   ["input"], ["output"] or both (prompt_policy applies to the system prompt)
  action   block | redact | warn
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

TYPES = ("prompt_policy", "blocked_terms", "regex", "pii")
ACTIONS = ("block", "redact", "warn")
DEFAULT_BLOCK_MESSAGE = "I can't help with that request."
MAX_PATTERN_LEN = 300
MAX_SCAN_CHARS = 60_000
_NESTED_QUANTIFIER = re.compile(r"\((?:[^()\\]|\\.)*[+*](?:[^()\\]|\\.)*\)[+*{]")


def _luhn_ok(digits: str) -> bool:
    if not 13 <= len(digits) <= 19:
        return False
    total = 0
    for i, ch in enumerate(reversed(digits)):
        n = int(ch)
        if i % 2:
            n = n * 2 - 9 if n * 2 > 9 else n * 2
        total += n
    return total % 10 == 0


def _iban_ok(s: str) -> bool:
    s = s.replace(" ", "").upper()
    if not 15 <= len(s) <= 34:
        return False
    rearranged = s[4:] + s[:4]
    try:
        return int("".join(str(int(c, 36)) for c in rearranged)) % 97 == 1
    except ValueError:
        return False


_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_PHONE = re.compile(r"(?<![\w+])(?:\+\d{1,3}[\s.\-]?\(?\d{1,4}\)?(?:[\s.\-]?\d{2,4}){2,4}|\(?\b\d{3}\)?[\s.\-]\d{3}[\s.\-]\d{4}\b)(?!\w)")
_CARD = re.compile(r"\b(?:\d[ \-]?){13,19}\b")
_IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,4})?\b")
_IPV4 = re.compile(r"\b(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)\b")

PII_DETECTORS = {
    "email": ("EMAIL", _EMAIL, None),
    "phone": ("PHONE", _PHONE, None),
    "credit_card": ("CARD", _CARD, lambda m: _luhn_ok(re.sub(r"\D", "", m))),
    "iban": ("IBAN", _IBAN, _iban_ok),
    "ip_address": ("IP", _IPV4, None),
}


@dataclass
class Result:
    text: str
    events: list[dict] = field(default_factory=list)
    blocked: bool = False
    message: str | None = None


def validate(g: dict) -> None:
    """Raise ValueError when a guardrail definition is unusable."""
    t, a, cfg = g.get("type"), g.get("action", "block"), g.get("config") or {}
    if t not in TYPES:
        raise ValueError(f"type must be one of {', '.join(TYPES)}")
    if t == "prompt_policy":
        if not str(cfg.get("prompt", "")).strip():
            raise ValueError("An instruction policy needs a prompt.")
        return
    if a not in ACTIONS:
        raise ValueError(f"action must be one of {', '.join(ACTIONS)}")
    if not set(g.get("stages") or []) <= {"input", "output"} or not g.get("stages"):
        raise ValueError("Choose at least one stage: input, output or both.")
    if t == "blocked_terms" and not [x for x in cfg.get("terms", []) if str(x).strip()]:
        raise ValueError("Add at least one blocked term.")
    if t == "pii":
        det = cfg.get("detectors") or []
        if not det or any(d not in PII_DETECTORS for d in det):
            raise ValueError(f"Choose detectors from: {', '.join(PII_DETECTORS)}")
    if t == "regex":
        pats = [p for p in cfg.get("patterns", []) if str(p).strip()]
        if not pats:
            raise ValueError("Add at least one pattern.")
        for p in pats:
            if len(p) > MAX_PATTERN_LEN:
                raise ValueError(f"Pattern too long (max {MAX_PATTERN_LEN} characters).")
            if _NESTED_QUANTIFIER.search(p):
                raise ValueError(f"Pattern '{p[:40]}' has nested quantifiers that can hang the matcher. Simplify it.")
            try:
                re.compile(p, re.I)
            except re.error as e:
                raise ValueError(f"Invalid pattern '{p[:40]}': {e}")


def system_policies(guardrails: list[dict]) -> list[str]:
    return [str(g["config"]["prompt"]).strip() for g in guardrails if g.get("enabled", True) and g.get("type") == "prompt_policy" and (g.get("config") or {}).get("prompt")]


def _find(g: dict, text: str) -> list[tuple[int, int, str]]:
    cfg, t = g.get("config") or {}, g["type"]
    scan = text[:MAX_SCAN_CHARS]
    spans: list[tuple[int, int, str]] = []
    if t == "blocked_terms":
        for term in cfg.get("terms", []):
            term = str(term).strip()
            if not term:
                continue
            pat = re.escape(term) if cfg.get("match") == "substring" else rf"(?<!\w){re.escape(term)}(?!\w)"
            spans += [(m.start(), m.end(), "TERM") for m in re.finditer(pat, scan, re.I)]
    elif t == "regex":
        for p in cfg.get("patterns", []):
            if str(p).strip():
                spans += [(m.start(), m.end(), "MATCH") for m in re.finditer(p, scan, re.I) if m.end() > m.start()]
    elif t == "pii":
        for d in cfg.get("detectors", []):
            label, rx, check = PII_DETECTORS[d]
            for m in rx.finditer(scan):
                if check is None or check(m.group(0)):
                    spans.append((m.start(), m.end(), label))
    return spans


def _redact(text: str, spans: list[tuple[int, int, str]], g: dict) -> str:
    repl = (g.get("config") or {}).get("replacement")
    out, last = [], 0
    for s, e, label in sorted(spans):
        if s < last:
            continue
        out.append(text[last:s])
        out.append(repl if repl else f"[REDACTED:{label}]")
        last = e
    out.append(text[last:])
    return "".join(out)


def apply(text: str, guardrails: list[dict], stage: str) -> Result:
    """Run every enabled guardrail for a stage ('input' or 'output') over the text."""
    res = Result(text=text)
    for g in guardrails:
        if not g.get("enabled", True) or g.get("type") == "prompt_policy" or stage not in (g.get("stages") or []):
            continue
        spans = _find(g, res.text)
        if not spans:
            continue
        action = g.get("action", "block")
        res.events.append({"guardrail": g.get("key"), "name": g.get("name"), "type": g["type"], "stage": stage, "action": action, "matches": len(spans)})
        if action == "block":
            res.blocked = True
            res.message = (g.get("config") or {}).get("message") or DEFAULT_BLOCK_MESSAGE
            return res
        if action == "redact":
            res.text = _redact(res.text, spans, g)
    return res
