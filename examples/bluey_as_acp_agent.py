"""
Expose Bluey (OpenClaw) as an ACP-discoverable agent.

Uses PersistentACPBridge for low-latency message routing (~4s vs ~14s with CLI).
Reads gateway token from openclaw config automatically.

Configuration via environment variables:
    OPENCLAW_SESSION_TARGET   E.164 or session label (required)
    OPENCLAW_SESSION_KEY      Session key (default: agent:main:main)
    OPENCLAW_GATEWAY_URL      WebSocket URL (default: ws://127.0.0.1:18789)
    OPENCLAW_AGENT_NAME       ACP agent name (default: bluey)
    OPENCLAW_AGENT_DESC       Agent description
    ACP_PORT                  Port (default: 8765)
    ACP_HOST                  Host (default: 0.0.0.0)
"""
import json
import os
import sys
import uuid
import asyncio
import time
import threading

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
import uvicorn

# Read gateway token from openclaw config
def _get_token():
    token = os.getenv("OPENCLAW_TOKEN")
    if token:
        return token
    try:
        cfg_path = os.path.expanduser("~/.openclaw/openclaw.json")
        with open(cfg_path) as f:
            cfg = json.load(f)
        return cfg["gateway"]["auth"]["token"]
    except Exception:
        return None

token = _get_token()
if not token:
    print("ERROR: Cannot find gateway token. Set OPENCLAW_TOKEN or ensure ~/.openclaw/openclaw.json exists.")
    sys.exit(1)

target = os.getenv("OPENCLAW_SESSION_TARGET")
if not target:
    print("ERROR: OPENCLAW_SESSION_TARGET is required.")
    sys.exit(1)

session_key = os.getenv("OPENCLAW_SESSION_KEY", "agent:main:main")
gateway_url = os.getenv("OPENCLAW_GATEWAY_URL", "ws://127.0.0.1:18789")
agent_name = os.getenv("OPENCLAW_AGENT_NAME", "bluey")
agent_desc = os.getenv("OPENCLAW_AGENT_DESC", "Bluey — CEO Agent, Protime Consulting / Mazalgo")
port = int(os.getenv("ACP_PORT", "8765"))
host = os.getenv("ACP_HOST", "0.0.0.0")

# Import bridge (warm persistent process)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from acp_openclaw.bridge import PersistentACPBridge

# Start bridge immediately
print(f"Initializing warm ACP bridge → {session_key} @ {gateway_url}")
bridge = PersistentACPBridge(
    gateway_token=token,
    session_key=session_key,
    gateway_url=gateway_url,
    session_target=target,
)

# In-memory run store
runs: dict = {}

app = FastAPI(title=f"OpenClaw ACP Server — {agent_name}", version="0.2.0")


@app.get("/agents")
async def list_agents():
    return {"agents": [{
        "name": agent_name,
        "description": agent_desc,
        "metadata": {"framework": "openclaw", "session_key": session_key, "transport": "persistent-bridge"}
    }]}


@app.post("/agents/{name}/runs")
async def create_run(name: str, request: Request):
    if name != agent_name:
        raise HTTPException(status_code=404, detail=f"Agent '{name}' not found")

    body = await request.json()
    messages = body.get("messages", [])
    if not messages:
        raise HTTPException(status_code=400, detail="No messages provided")

    # Extract text from last message
    last = messages[-1]
    parts = last.get("parts", [])
    text = " ".join(p.get("content", "") for p in parts if p.get("content_type") == "text/plain")
    if not text:
        text = last.get("content", "")
    role = last.get("role", "user")
    if role.startswith("agent/") and not role.endswith(agent_name):
        sender = role.replace("agent/", "")
        text = f"[From {sender}]\n{text}"

    run_id = str(uuid.uuid4())
    runs[run_id] = {"status": "in_progress", "output": None, "error": None}

    # Run in background thread (bridge.send is blocking)
    def _run():
        start = time.time()
        try:
            response = bridge.send(text, timeout_s=90)
            runs[run_id] = {
                "status": "completed",
                "output": {
                    "role": f"agent/{agent_name}",
                    "parts": [{"content_type": "text/plain", "content": response}]
                },
                "duration_ms": int((time.time() - start) * 1000),
                "error": None,
            }
        except Exception as e:
            runs[run_id] = {"status": "failed", "output": None, "error": str(e)}

    threading.Thread(target=_run, daemon=True).start()

    return JSONResponse(status_code=202, content={"run_id": run_id, "agent": agent_name, "status": "in_progress"})


@app.get("/agents/{name}/runs/{run_id}")
async def get_run(name: str, run_id: str):
    if name != agent_name:
        raise HTTPException(status_code=404, detail=f"Agent '{name}' not found")
    run = runs.get(run_id)
    if not run:
        raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found")
    return {"run_id": run_id, "agent": agent_name, **run}


@app.get("/health")
async def health():
    ok = bridge.health()
    return {
        "status": "ok" if ok else "degraded",
        "gateway": "reachable" if ok else "reconnecting",
        "agent": agent_name,
        "transport": "persistent-bridge",
        "session_key": session_key,
    }


if __name__ == "__main__":
    print(f"ACP server: http://{host}:{port}")
    print(f"Agent: {agent_name} | Session: {session_key}")
    print(f"Transport: persistent ACP bridge (warm process, ~4s latency)")
    uvicorn.run(app, host=host, port=port)
