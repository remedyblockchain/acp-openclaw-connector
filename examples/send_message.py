"""
Example: Send a message to an OpenClaw session via the ACP connector.

Configuration via environment variables:

    BLUEY_ACP_URL     URL of a running OpenClawACPServer (default: http://localhost:8765)
    ACP_AGENT_NAME    Name of the ACP agent to target (default: "agent")
    ACP_MESSAGE       Message to send (or set as CLI arg)

Usage:
    # Start the server first:
    OPENCLAW_TOKEN=<token> OPENCLAW_SESSION_TARGET=<target> python examples/serve_as_acp_agent.py

    # Then send a message:
    ACP_AGENT_NAME=agent python examples/send_message.py "What is the pipeline status?"
"""
import asyncio
import os
import sys
from acp_openclaw import OpenClawACPClient


async def main():
    message = " ".join(sys.argv[1:]) or os.getenv("ACP_MESSAGE", "Hello from ACP client")
    agent = os.getenv("ACP_AGENT_NAME", "agent")
    url = os.getenv("BLUEY_ACP_URL", "http://localhost:8765")

    client = OpenClawACPClient(connector_url=url)

    print(f"Sending to {agent} @ {url}")
    print(f"Message: {message}\n")

    result = await client.async_run(agent=agent, message=message)

    print(f"Status:   {result.status}")
    print(f"Duration: {result.duration_ms}ms")
    print(f"\nResponse:\n{result.text}")


if __name__ == "__main__":
    asyncio.run(main())
