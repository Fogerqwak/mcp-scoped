#!/usr/bin/env python3
"""mcp-scoped: a minimal MCP server template where every API key has scopes.

Streamable HTTP transport (JSON responses), standard library only.
  python3 server.py newkey <name> <scope> [<scope> ...]   prints a key once, stores only its hash
  python3 server.py serve [--port 8765]                    listens on 127.0.0.1
"""
import hashlib
import hmac
import json
import os
import secrets
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

DATA = Path(os.environ.get("MCP_SCOPED_DATA", Path(__file__).with_name("data")))
KEYS = DATA / "keys.json"
AUDIT = DATA / "audit.jsonl"
ALLOWED_ORIGINS = {o for o in os.environ.get("MCP_ALLOWED_ORIGINS", "").split(",") if o}
PROTOCOL = "2025-06-18"

TOOLS = {}


def tool(name, scope, description, **props):
    """Register a tool. `props` maps argument name to JSON type; all are required."""
    def wrap(fn):
        TOOLS[name] = {"fn": fn, "scope": scope, "spec": {
            "name": name, "description": description,
            "inputSchema": {"type": "object", "required": list(props),
                            "properties": {k: {"type": v} for k, v in props.items()}}}}
        return fn
    return wrap


# ---------- example tools: replace with your own ----------

NOTES = DATA / "notes.json"


def _notes():
    return json.loads(NOTES.read_text()) if NOTES.exists() else []


@tool("notes_list", "notes:read", "List all notes.")
def notes_list():
    return _notes()


@tool("notes_add", "notes:write", "Add a note.", text="string")
def notes_add(text):
    notes = _notes() + [{"id": len(_notes()) + 1, "text": text}]
    NOTES.write_text(json.dumps(notes, indent=2))
    return notes[-1]


# ---------- keys ----------

def _h(key):
    return hashlib.sha256(key.encode()).hexdigest()


def load_keys():
    return json.loads(KEYS.read_text()) if KEYS.exists() else {}


def new_key(name, scopes):
    key = "mcp_" + secrets.token_urlsafe(32)
    keys = load_keys()
    keys[_h(key)] = {"name": name, "scopes": scopes}
    DATA.mkdir(parents=True, exist_ok=True)
    fd = os.open(KEYS, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(keys, f, indent=2)
    return key


def who(auth_header):
    """Key record for a Bearer header, or None. Constant time compare on the hash."""
    if not auth_header.startswith("Bearer "):
        return None
    h = _h(auth_header[7:].strip())
    for stored, rec in load_keys().items():
        if hmac.compare_digest(stored, h):
            return rec
    return None


def allowed(rec, scope):
    return scope in rec["scopes"] or "*" in rec["scopes"]


def audit(rec, method, tool_name, outcome):
    # Argument values are never logged: they may hold personal data.
    with open(AUDIT, "a") as f:
        f.write(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "key": rec["name"],
                            "method": method, "tool": tool_name, "outcome": outcome}) + "\n")


# ---------- JSON-RPC ----------

def handle(rec, msg):
    method, mid, params = msg.get("method"), msg.get("id"), msg.get("params") or {}

    def ok(result):
        return {"jsonrpc": "2.0", "id": mid, "result": result}

    def err(code, text):
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": text}}

    if mid is None:  # notification, e.g. notifications/initialized
        return None
    if method == "initialize":
        return ok({"protocolVersion": PROTOCOL, "capabilities": {"tools": {}},
                   "serverInfo": {"name": "mcp-scoped", "version": "0.1.0"}})
    if method == "ping":
        return ok({})
    if method == "tools/list":  # a key only sees what it may call
        return ok({"tools": [t["spec"] for t in TOOLS.values() if allowed(rec, t["scope"])]})
    if method == "tools/call":
        name, args = params.get("name"), params.get("arguments") or {}
        t = TOOLS.get(name)
        if not t:
            audit(rec, method, name, "unknown")
            return err(-32602, f"unknown tool: {name}")
        if not allowed(rec, t["scope"]):
            audit(rec, method, name, "denied")
            return err(-32001, f"key '{rec['name']}' lacks scope {t['scope']}")
        missing = [k for k in t["spec"]["inputSchema"]["required"] if k not in args]
        if missing or set(args) - set(t["spec"]["inputSchema"]["properties"]):
            audit(rec, method, name, "bad_args")
            return err(-32602, f"bad arguments, required: {t['spec']['inputSchema']['required']}")
        try:
            result = t["fn"](**args)
        except Exception as e:
            audit(rec, method, name, "error")
            return ok({"isError": True, "content": [{"type": "text", "text": str(e)}]})
        audit(rec, method, name, "ok")
        return ok({"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}]})
    return err(-32601, f"method not found: {method}")


class Handler(BaseHTTPRequestHandler):
    def reply(self, code, body=None):
        data = json.dumps(body).encode() if body is not None else b""
        self.send_response(code)
        if body is not None:
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        if self.path != "/mcp":
            return self.reply(404)
        origin = self.headers.get("Origin")
        if origin and origin not in ALLOWED_ORIGINS:  # blocks DNS rebinding from browsers
            return self.reply(403, {"error": "origin not allowed"})
        rec = who(self.headers.get("Authorization", ""))
        if not rec:
            return self.reply(401, {"error": "missing or unknown key"})
        try:
            msg = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
        except ValueError:
            return self.reply(400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}})
        res = handle(rec, msg)
        return self.reply(202) if res is None else self.reply(200, res)

    def do_GET(self):  # no server initiated stream in this template
        self.reply(405)

    def log_message(self, *a):
        pass


def serve(port=8765, host="127.0.0.1"):
    DATA.mkdir(parents=True, exist_ok=True)
    srv = ThreadingHTTPServer((host, port), Handler)
    print(f"mcp-scoped on http://{host}:{srv.server_port}/mcp", file=sys.stderr)
    return srv


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["newkey"] and len(a) >= 3:
        print(new_key(a[1], a[2:]))
    elif a[:1] == ["serve"]:
        serve(int(a[2]) if a[1:2] == ["--port"] else 8765).serve_forever()
    else:
        sys.exit(__doc__)
