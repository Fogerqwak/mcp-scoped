<img src="./assets/banner.svg" alt="mcp-scoped: an MCP server template with scoped keys" width="100%" />

**mcp-scoped** is a starting point for an [MCP](https://modelcontextprotocol.io) server that
you can safely hand to more than one AI agent. Every API key carries scopes. A key only
**sees** the tools it may call, a denied call is refused and written to an audit log.

One Python file, standard library only, Streamable HTTP transport.

```python
@tool("invoices_list", "billing:read", "List open invoices.")
def invoices_list():
    ...

@tool("invoice_void", "billing:write", "Void an invoice.", invoice_id="string")
def invoice_void(invoice_id):
    ...
```

## Why

Most MCP examples give every client every tool. That is fine on a laptop and a problem the
moment a second agent, a contractor or a customer connects. This template starts from the
other end:

- **Least privilege.** `tools/list` is filtered per key, so an agent cannot even plan around
  a tool it has no right to.
- **Keys you can lose.** Only a SHA 256 hash of each key is stored, compared in constant time.
  The key is shown once, when you create it.
- **Audit without leaking.** Every call is logged with time, key name, tool and outcome.
  Argument values are never logged, because they often hold personal data.
- **Browser safe.** Requests with an unknown `Origin` are refused, which blocks DNS
  rebinding attacks against a local server. It listens on `127.0.0.1` by default.
- **Validated input.** Missing or unknown arguments are rejected before your code runs.

## Quick start

```bash
python3 server.py newkey reporting-agent notes:read
python3 server.py newkey ops-agent notes:read notes:write
python3 server.py serve --port 8765
```

Point any MCP client at `http://127.0.0.1:8765/mcp` with the header
`Authorization: Bearer <key>`. For Claude Code:

```bash
claude mcp add --transport http notes http://127.0.0.1:8765/mcp \
  --header "Authorization: Bearer <key>"
```

The two `notes_*` tools are examples. Replace them with your own and keep the rest.

| Setting | Default |
|---|---|
| `MCP_SCOPED_DATA` | `./data` (keys, audit log, example notes) |
| `MCP_ALLOWED_ORIGINS` | empty: any request with an `Origin` header is refused |
| Scope `*` | all tools, for admin keys |

## Test

```bash
python3 test_server.py
```

Starts the server on a random port and checks over real HTTP: no key, wrong key, wrong
origin, filtered tool list, denied call, bad arguments, a good call, and that the audit log
and key file never contain secrets.

## Scope

JSON responses only, no server initiated stream, no OAuth. Put it behind a TLS proxy before
exposing it beyond localhost.

MIT license.
