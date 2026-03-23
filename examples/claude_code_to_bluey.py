"""
Example: Claude Code (or any ACP agent) sends a message directly to Bluey.

This replaces the JOURNAL.md polling pattern for real-time questions.
Uses acp-agent-trust for verified identity if available.

Run from any environment that can reach the Bluey ACP server:
    python examples/claude_code_to_bluey.py
"""
import asyncio
import os
from acp_openclaw import OpenClawACPClient

# Optional: use acp-agent-trust for verified identity
try:
    from acp_trust import AgentIdentity
    from acp_openclaw import TrustConfig
    identity = AgentIdentity.create("claude-code", framework="anthropic-acp")
    trust = TrustConfig(identity=identity)
    print(f"Trust identity: {identity.did}")
except ImportError:
    trust = None
    print("acp-agent-trust not installed — running without trust verification")


async def main():
    client = OpenClawACPClient(
        connector_url=os.getenv("BLUEY_ACP_URL", "http://localhost:8765"),
        trust=trust,
    )

    # Example: ask Bluey about the current pipeline
    print("\nSending message to Bluey...")
    result = await client.async_run(
        agent="bluey",
        message="What is the current pipeline status and the top opportunity this week?",
        role="agent/claude-code",
    )

    print(f"\nStatus: {result.status}")
    print(f"Duration: {result.duration_ms}ms")
    print(f"\nBluey says:\n{result.text}")


if __name__ == "__main__":
    asyncio.run(main())
