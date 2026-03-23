# acp-openclaw-connector

Bridge between **IBM ACP (BeeAI)** agents and **OpenClaw** agent sessions.

Lets any ACP-compliant agent (Claude Code, BeeAI agents, custom agents) communicate with an OpenClaw session using the standard ACP message protocol. Supports optional cryptographic trust-envelope verification via [`acp-agent-trust`](https://github.com/remedyblockchain/acp-agent-trust).

---

## What This Solves

ACP defines *how* agents communicate. OpenClaw is *where* agents live and run.

| Without this connector | With this connector |
|---|---|
| ACP agents can't reach OpenClaw sessions | Any ACP agent can invoke an OpenClaw session |
| OpenClaw sessions aren't ACP-discoverable | Sessions expose a standard ACP REST interface |
| Multi-agent pipelines need a human relay | Direct agent-to-agent communication |

---

## Architecture

```
ACP Agent (Claude Code, BeeAI, custom)
        │
        │  POST /agents/{name}/runs   (ACP REST)
        ▼
  OpenClawACPServer  ─── optional: TrustEnvelope verification
        │
        │  openclaw agent --to <target> --message <text> --json  (CLI)
        ▼
  OpenClaw Gateway  (WebSocket-native, no REST session API)
        │
        ▼
  OpenClaw Agent Session
        │
        │  response → ACP message
        ▼
  ACP RunResult back to caller
```

**Note:** OpenClaw does not expose a REST session API. The connector uses the `openclaw agent` CLI as the transport. This is the supported path for programmatic session routing.

---

## Install

```bash
pip install httpx fastapi uvicorn pydantic
pip install -e .   # from repo root
```

**Optional — trust layer:**
```bash
pip install -e /path/to/acp-agent-trust
```

---

## Configuration

All configuration uses environment variables. Copy `.env.example` to `.env`:

```bash
cp .env.example .env
```

| Variable | Required | Default | Description |
|---|---|---|---|
| `OPENCLAW_TOKEN` | ✅ | — | Gateway bearer token (`openclaw config get gateway.token`) |
| `OPENCLAW_SESSION_TARGET` | ✅ | — | E.164 phone or session label (e.g. `+15551234567`) |
| `OPENCLAW_GATEWAY_URL` | — | `http://localhost:18789` | Gateway HTTP base URL |
| `OPENCLAW_SESSION_KEY` | — | `agent:main:main` | Session key for routing |
| `OPENCLAW_AGENT_NAME` | — | `agent` | ACP agent name advertised at `/agents` |
| `OPENCLAW_AGENT_DESC` | — | `OpenClaw agent session exposed via ACP` | Human-readable description |
| `ACP_PORT` | — | `8765` | Port for the ACP server |
| `ACP_HOST` | — | `0.0.0.0` | Bind address |

---

## Quick Start

### 1. Expose an OpenClaw session as an ACP agent

```bash
export OPENCLAW_TOKEN=$(openclaw config get gateway.token)
export OPENCLAW_SESSION_TARGET=+15551234567   # your E.164 number or session label
export OPENCLAW_AGENT_NAME=my-agent

python examples/serve_as_acp_agent.py
# → ACP server running at http://localhost:8765
# → GET http://localhost:8765/agents → discovers "my-agent"
```

Or in Python:

```python
import os
from acp_openclaw import OpenClawACPServer

server = OpenClawACPServer(
    gateway_url=os.getenv("OPENCLAW_GATEWAY_URL", "http://localhost:18789"),
    gateway_token=os.environ["OPENCLAW_TOKEN"],
    session_target=os.environ["OPENCLAW_SESSION_TARGET"],
    agent_name=os.getenv("OPENCLAW_AGENT_NAME", "agent"),
    port=int(os.getenv("ACP_PORT", "8765")),
)
server.run()
```

### 2. Send a message to the session

```bash
python examples/send_message.py "What is the current status?"
```

Or in Python:

```python
import asyncio
from acp_openclaw import OpenClawACPClient

async def main():
    client = OpenClawACPClient(connector_url="http://localhost:8765")
    result = await client.async_run(agent="my-agent", message="What is the status?")
    print(result.text)

asyncio.run(main())
```

### 3. Low-level connector (no HTTP server)

```python
from acp_openclaw import OpenClawACPConnector
from acp_openclaw.models import ConnectorConfig, ACPMessage
import os

config = ConnectorConfig(
    gateway_url=os.getenv("OPENCLAW_GATEWAY_URL", "http://localhost:18789"),
    gateway_token=os.environ["OPENCLAW_TOKEN"],
    session_target=os.environ["OPENCLAW_SESSION_TARGET"],
)
connector = OpenClawACPConnector(config)

msg = ACPMessage.text_message("user", "Hello from ACP")
result = connector.run_sync(msg)
print(result.text)
```

---

## ACP REST API

When running `OpenClawACPServer`, it exposes a standard ACP REST interface:

| Endpoint | Method | Description |
|---|---|---|
| `/agents` | GET | Discover available agents |
| `/agents/{name}/runs` | POST | Send message, get `run_id` (async) |
| `/agents/{name}/runs/{run_id}` | GET | Poll run status + get response |
| `/health` | GET | Gateway connectivity check |

**Request body for POST /agents/{name}/runs:**
```json
{
  "messages": [
    {
      "role": "user",
      "parts": [
        { "content_type": "text/plain", "content": "Your message here" }
      ]
    }
  ]
}
```

**Polling for response:**
```python
import httpx, time

run = httpx.post(f"{base}/agents/{agent}/runs", json=body).json()
run_id = run["run_id"]

while True:
    time.sleep(2)
    status = httpx.get(f"{base}/agents/{agent}/runs/{run_id}").json()
    if status["status"] == "completed":
        print(status["output"]["parts"][0]["content"])
        break
    if status["status"] in ("failed", "timeout"):
        print(f"Error: {status.get('error')}")
        break
```

---

## Trust Envelopes (Optional)

If you have `acp-agent-trust` installed, you can verify sender identity:

```python
from acp_openclaw import OpenClawACPConnector, TrustConfig
from acp_openclaw.models import ConnectorConfig
import os

config = ConnectorConfig(
    gateway_url=os.getenv("OPENCLAW_GATEWAY_URL", "http://localhost:18789"),
    gateway_token=os.environ["OPENCLAW_TOKEN"],
    session_target=os.environ["OPENCLAW_SESSION_TARGET"],
    verify_trust=True,
)
trust = TrustConfig(require_verification=True)
connector = OpenClawACPConnector(config, trust=trust)
```

Messages without a valid signature will be rejected before reaching the session.

---

## Claude Code Integration

To connect Claude Code to an OpenClaw session without a raw API key, use the native OpenClaw ACP bridge — no API key required:

```bash
# Get your gateway token
GATEWAY_TOKEN=$(openclaw config get gateway.token)

# Option 1: openclaw acp bridge (stdio, for Claude Code --server integration)
openclaw acp \
  --session agent:main:main \
  --token $GATEWAY_TOKEN \
  --url ws://localhost:18789

# Option 2: openclaw acp client (interactive test)
openclaw acp client

# Option 3: one-shot agent turn (confirmed working)
openclaw agent \
  --message "your message" \
  --to <E.164-number> \
  --timeout 60 \
  --json
```

**Why no API key?** OpenClaw routes LLM calls through its own configured provider credentials. Claude Code authenticates to the *OpenClaw gateway* (token-based), not to Anthropic directly.

**OAuth flow for Claude Code:**
```bash
# Uses Claude Code's built-in browser OAuth — no raw API key needed
openclaw acp client \
  --server "npx @anthropic-ai/claude-code" \
  --server-args "--permission-prompt-tool"
```

---

## Tests

```bash
# Using the project venv (avoids system-level pytest conflicts)
python -m venv .venv
.venv/bin/pip install httpx fastapi uvicorn pydantic pytest pytest-asyncio pytest-mock
PYTHONPATH=. .venv/bin/python -m pytest tests/ -v
```

Expected: **14 tests pass**

---

## Project Structure

```
acp_openclaw/
  __init__.py       — public API exports
  models.py         — ConnectorConfig, ACPMessage, RunResult
  connector.py      — OpenClawACPConnector (low-level transport)
  server.py         — OpenClawACPServer (ACP REST server)
  client.py         — OpenClawACPClient (ACP client with polling)
  translator.py     — ACPMessageTranslator (ACP ↔ text)
  trust.py          — TrustConfig, envelope verify/wrap helpers

examples/
  serve_as_acp_agent.py   — run OpenClaw session as ACP agent
  send_message.py         — send a message to the ACP server
  claude_code_to_bluey.py — Claude Code → ACP → OpenClaw pattern

tests/
  test_connector.py       — 14 unit tests (translator, models, connector)

.env.example              — environment variable reference
```

---

## Related

- [`acp-agent-trust`](https://github.com/remedyblockchain/acp-agent-trust) — cryptographic identity and trust envelopes for ACP messages
- [OpenClaw](https://openclaw.ai) — the AI agent platform this connector bridges
- [IBM ACP / BeeAI](https://github.com/i-am-bee/acp) — Agent Communication Protocol spec

---

*Apache 2.0*
