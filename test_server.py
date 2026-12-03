"""Real HTTP round trip on a random port: python3 test_server.py"""
import json
import os
import tempfile
import threading
import urllib.error
import urllib.request

os.environ["MCP_SCOPED_DATA"] = tempfile.mkdtemp()
import server  # noqa: E402

reader = server.new_key("reader", ["notes:read"])
writer = server.new_key("writer", ["notes:read", "notes:write"])
srv = server.serve(port=0)
threading.Thread(target=srv.serve_forever, daemon=True).start()
URL = f"http://127.0.0.1:{srv.server_port}/mcp"


def rpc(key, method, params=None, headers=None):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}).encode()
    h = {"Content-Type": "application/json", **({"Authorization": f"Bearer {key}"} if key else {}), **(headers or {})}
    try:
        with urllib.request.urlopen(urllib.request.Request(URL, body, h)) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, None


assert rpc(None, "initialize")[0] == 401
assert rpc("mcp_wrong", "initialize")[0] == 401
assert rpc(reader, "initialize", headers={"Origin": "http://evil.example"})[0] == 403
assert rpc(reader, "initialize")[1]["result"]["protocolVersion"] == server.PROTOCOL

names = lambda k: [t["name"] for t in rpc(k, "tools/list")[1]["result"]["tools"]]  # noqa: E731
assert names(reader) == ["notes_list"] and names(writer) == ["notes_list", "notes_add"]

assert rpc(reader, "tools/call", {"name": "notes_add", "arguments": {"text": "x"}})[1]["error"]["code"] == -32001
assert rpc(writer, "tools/call", {"name": "notes_add", "arguments": {}})[1]["error"]["code"] == -32602
assert "result" in rpc(writer, "tools/call", {"name": "notes_add", "arguments": {"text": "secret text"}})[1]
out = rpc(reader, "tools/call", {"name": "notes_list"})[1]["result"]["content"][0]["text"]
assert json.loads(out)[0]["text"] == "secret text"

log = (server.AUDIT).read_text()
assert '"outcome": "denied"' in log and '"outcome": "ok"' in log and "secret text" not in log
assert reader not in server.KEYS.read_text()  # only hashes on disk
print("ok")
