"""
Example: Expose Bluey (OpenClaw) as an ACP-discoverable agent.

Run this on the Jetson:
    python examples/bluey_as_acp_agent.py

Then any ACP client can:
    GET  http://jetson:8765/agents              → discover "bluey"
    POST http://jetson:8765/agents/bluey/runs   → send a message
    GET  http://jetson:8765/agents/bluey/runs/{id} → get response
"""
import os
from acp_openclaw import OpenClawACPServer

server = OpenClawACPServer(
    gateway_url=os.getenv("OPENCLAW_GATEWAY_URL", "http://localhost:18789"),
    gateway_token=os.getenv("OPENCLAW_TOKEN", ""),
    session_key="agent:main:main",
    session_target=os.getenv("OPENCLAW_SESSION_TARGET", "8711239054"),
    agent_name="bluey",
    agent_description="Bluey — CEO Agent, Protime Consulting / Mazalgo. Ask about pipeline, opportunities, revenue, and Mazalgo.",
    host="0.0.0.0",
    port=int(os.getenv("ACP_PORT", "8765")),
)

if __name__ == "__main__":
    print("Starting Bluey as ACP agent on port 8765...")
    server.run()
