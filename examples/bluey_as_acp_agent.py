"""
Example: Expose an OpenClaw session as an ACP-discoverable agent.

Configuration via environment variables (no hardcoded values):

    OPENCLAW_GATEWAY_URL      Gateway HTTP URL (default: http://localhost:18789)
    OPENCLAW_TOKEN            Gateway bearer token (required)
    OPENCLAW_SESSION_TARGET   E.164 phone or session label to route to (required)
    OPENCLAW_AGENT_NAME       ACP agent name to advertise (default: "agent")
    OPENCLAW_AGENT_DESC       Agent description (optional)
    ACP_PORT                  Port to run the ACP server on (default: 8765)
    ACP_HOST                  Host to bind (default: 0.0.0.0)

Usage:
    export OPENCLAW_TOKEN=<your-gateway-token>
    export OPENCLAW_SESSION_TARGET=<your-session-target>
    python examples/serve_as_acp_agent.py
"""
import os
from acp_openclaw import OpenClawACPServer

token = os.getenv("OPENCLAW_TOKEN")
target = os.getenv("OPENCLAW_SESSION_TARGET")

if not token:
    raise SystemExit("OPENCLAW_TOKEN is required. Set it to your OpenClaw gateway token.")
if not target:
    raise SystemExit("OPENCLAW_SESSION_TARGET is required. Set it to an E.164 phone number or session label.")

server = OpenClawACPServer(
    gateway_url=os.getenv("OPENCLAW_GATEWAY_URL", "http://localhost:18789"),
    gateway_token=token,
    session_key=os.getenv("OPENCLAW_SESSION_KEY", "agent:main:main"),
    session_target=target,
    agent_name=os.getenv("OPENCLAW_AGENT_NAME", "agent"),
    agent_description=os.getenv("OPENCLAW_AGENT_DESC", "OpenClaw agent session exposed via ACP"),
    host=os.getenv("ACP_HOST", "0.0.0.0"),
    port=int(os.getenv("ACP_PORT", "8765")),
)

if __name__ == "__main__":
    print(f"Starting ACP server — agent: {server.config.agent_name} on port {server.port}")
    server.run()
