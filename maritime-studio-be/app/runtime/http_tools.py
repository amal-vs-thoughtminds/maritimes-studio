"""HTTP API tools: call an external REST endpoint from an agent. Needs httpx only.

Tool config:
  method, url (may contain {param} path placeholders), query {name: "{param}"}, headers {name: value},
  body_mode "none" | "args" (all arguments as JSON) | "template" (body is a JSON template),
  body, auth {type: none|bearer|header|basic, token|token_env, header, username, password|password_env},
  timeout_s, response_path ("data.items.0.name"), max_chars.
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
import socket
from urllib.parse import quote, urlsplit

import httpx

MAX_BYTES = 1_000_000
_PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
_ALWAYS_BLOCKED = {ipaddress.ip_address("169.254.169.254"), ipaddress.ip_address("fd00:ec2::254")}


class HttpToolError(Exception):
    pass


def check_url(url: str, allow_private: bool = False) -> None:
    """Reject non-http(s) URLs and addresses an agent must not reach (loopback, link-local, metadata, LAN)."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise HttpToolError("The URL must start with http:// or https:// and include a host.")
    try:
        infos = socket.getaddrinfo(parts.hostname, parts.port or (443 if parts.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        raise HttpToolError(f"Could not resolve the host '{parts.hostname}'.")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip in _ALWAYS_BLOCKED or ip.is_link_local or ip.is_multicast or ip.is_unspecified or ip.is_reserved:
            raise HttpToolError("That address is not allowed for tools.")
        if (ip.is_loopback or ip.is_private) and not allow_private:
            raise HttpToolError("Private and local network addresses are blocked. Set ALLOW_PRIVATE_TOOL_HOSTS=true to allow them.")


def _render_str(template: str, args: dict, quote_values: bool = False) -> str:
    def sub(m: re.Match) -> str:
        v = args.get(m.group(1))
        if v is None:
            raise KeyError(m.group(1))
        return quote(str(v), safe="") if quote_values else str(v)
    return _PLACEHOLDER.sub(sub, template)


def _render_json(node, args: dict):
    if isinstance(node, str):
        whole = _PLACEHOLDER.fullmatch(node)
        if whole:
            return args.get(whole.group(1))
        try:
            return _render_str(node, args)
        except KeyError:
            return _PLACEHOLDER.sub(lambda m: str(args.get(m.group(1), "")), node)
    if isinstance(node, dict):
        return {k: _render_json(v, args) for k, v in node.items()}
    if isinstance(node, list):
        return [_render_json(v, args) for v in node]
    return node


def _extract(data, path: str):
    for part in [p for p in path.split(".") if p]:
        if isinstance(data, list) and part.isdigit():
            data = data[int(part)] if int(part) < len(data) else None
        elif isinstance(data, dict):
            data = data.get(part)
        else:
            return None
    return data


def _auth_headers(auth: dict, env) -> dict:
    kind = (auth or {}).get("type", "none")
    token = auth.get("token") or env.get(auth.get("token_env", "") or "", "") if auth else ""
    if kind == "bearer" and token:
        return {"Authorization": f"Bearer {token}"}
    if kind == "header" and token:
        return {auth.get("header") or "X-API-Key": token}
    if kind == "basic":
        import base64
        pw = auth.get("password") or env.get(auth.get("password_env", "") or "", "")
        return {"Authorization": "Basic " + base64.b64encode(f"{auth.get('username', '')}:{pw}".encode()).decode()}
    return {}


def build_request(config: dict, args: dict, env=os.environ) -> tuple[str, str, dict, dict, object | None]:
    method = (config.get("method") or "GET").upper()
    try:
        url = _render_str(config["url"], args, quote_values=True)
    except KeyError as e:
        raise HttpToolError(f"Missing value for URL parameter {e}.")
    query = {}
    for k, tmpl in (config.get("query") or {}).items():
        if isinstance(tmpl, dict):  # {"env": "NAME"}: a static credential kept out of the config file
            if env.get(tmpl.get("env", "")):
                query[k] = env[tmpl["env"]]
            continue
        try:
            query[k] = _render_str(str(tmpl), args)
        except KeyError:
            continue  # optional parameter not supplied
    headers = {"Accept": "application/json"}
    for k, v in (config.get("headers") or {}).items():
        val = env.get(v.get("env", ""), "") if isinstance(v, dict) else str(v)  # {"env": "NAME"} reads the value from the environment
        if val:
            headers[str(k)] = val
    headers.update(_auth_headers(config.get("auth") or {}, env))
    mode = config.get("body_mode", "none")
    body = None
    if method in ("POST", "PUT", "PATCH"):
        if mode == "args":
            body = args
        elif mode == "template":
            body = _render_json(config.get("body") or {}, args)
    return method, url, query, headers, body


def execute(config: dict, args: dict, allow_private: bool = False, env=os.environ) -> dict:
    try:
        method, url, query, headers, body = build_request(config, args, env)
        check_url(url, allow_private)
        timeout = float(config.get("timeout_s") or 15)
        with httpx.Client(timeout=timeout, follow_redirects=False) as client:
            with client.stream(method, url, params=query or None, headers=headers, json=body) as r:
                raw = b""
                for chunk in r.iter_bytes():
                    raw += chunk
                    if len(raw) > MAX_BYTES:
                        break
                status, ctype = r.status_code, r.headers.get("content-type", "")
    except HttpToolError as e:
        return {"error": str(e)}
    except httpx.TimeoutException:
        return {"error": f"The request timed out after {config.get('timeout_s') or 15}s."}
    except httpx.HTTPError as e:
        return {"error": f"Request failed: {type(e).__name__}"}
    text = raw.decode("utf-8", "replace")
    limit = int(config.get("max_chars") or 6000)
    if status >= 400:
        return {"error": f"The API returned HTTP {status}.", "status": status, "body": text[:600]}
    data: object = text
    if "json" in ctype or text[:1] in "{[":
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            pass
    if config.get("response_path") and not isinstance(data, str):
        data = _extract(data, config["response_path"])
    out = {"status": status, "data": data}
    if len(json.dumps(out, default=str)) > limit:
        out = {"status": status, "data": json.dumps(data, default=str)[:limit] + " …(truncated)", "truncated": True}
    return out
