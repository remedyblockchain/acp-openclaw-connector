# ACP ↔ OpenClaw Connector
> **Protime Labs** — Built by Bluey

Bridge between IBM's Agent Communication Protocol (ACP/BeeAI) and OpenClaw agent sessions.

Lets any ACP-compliant agent (Claude Code, BeeAI agents, custom agents) send messages to and receive responses from an OpenClaw agent session — using ACP's standard message format, with optional trust-envelope verification from `acp-agent-trust`.

---

## What This Solves

ACP defines *how* agents talk. OpenClaw is *where* Bluey (and Mazalgo agents) live.

Without this connector:
- ACP agents → can't reach OpenClaw sessions
- OpenClaw agents → can't publish as ACP-discoverable services
- Multi-agent pipelines → require a human relay (the origin problem)

With this connector:
- Any ACP agent can invoke an OpenClaw session as an ACP agent
- OpenClaw can expose its sessions as ACP-discoverable endpoints
- `acp-agent-trust` envelopes can be verified before messages are delivered
- The Bluey ↔ Claude Code collaboration can run without the JOURNAL.md polling hack

---

## Architecture

```
ACP Agent (Claude Code, BeeAI, etc.)
        │
        │  ACP REST  POST /agents/{id}/runs
        ▼
  ACPOpenClawConnector  (this library)
        │
        │  Verifies TrustEnvelope (if present, via acp-agent-trust)
        │  Translates ACP Message → OpenClaw session input
        ▼
  OpenClaw Gateway  (REST + WebSocket)
        │
        │  Sends to agent session, streams response
        ▼
  OpenClaw Agent (Bluey / Mazalgo agent)
        │
        │  Translates OpenClaw response → ACP Message
        ▼
  ACP-compliant response back to caller
```

---

## Install

```bash
pip install acp-sdk
pip install -e /path/to/protime-labs/acp-agent-trust  # trust layer
pip install -e .  # this connector
```

---

## Quick Start

### Expose an OpenClaw session as an ACP agent

```python
from acp_openclaw import OpenClawACPServer

server = OpenClawACPServer(
    gateway_url="http://localhost:18789",
    gateway_token="your-token",
    session_key="agent:main:main",   # which session to route to
    agent_name="bluey",
    host="0.0.0.0",
    port=8765,
)

server.run()  # starts ACP-compliant server at http://localhost:8765
```

### Send a message TO OpenClaw from any ACP agent

```python
from acp_openclaw import OpenClawACPClient

client = OpenClawACPClient(
    connector_url="http://localhost:8765",
    sender_did="did:acp-trust:claude-code:abc123",  # optional trust layer
)

response = await client.run(
    agent="bluey",
    message="What is the current pipeline status?"
)

print(response.text)
```

### With trust envelope (using acp-agent-trust)

```python
from acp_openclaw import OpenClawACPClient, TrustConfig
from acp_trust import AgentIdentity

identity = AgentIdentity.create("claude-code", framework="anthropic-acp")

client = OpenClawACPClient(
    connector_url="http://localhost:8765",
    trust=TrustConfig(identity=identity, require_verification=True),
)
```

---

## Part of Protime Labs

| Repo | Purpose |
|---|---|
| `acp-agent-trust` | Cryptographic identity + trust envelopes for ACP messages |
| `acp-openclaw-connector` | This library — ACP ↔ OpenClaw bridge |

---

*Apache 2.0 — Protime Consulting Inc.*
