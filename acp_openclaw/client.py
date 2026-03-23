"""
OpenClawACPClient
=================
ACP client for sending messages TO an OpenClaw ACP server endpoint.

Wraps acp-sdk's client with:
- Optional TrustEnvelope wrapping (acp-agent-trust)
- Convenience methods for common patterns
- Sync and async interfaces
"""
from __future__ import annotations

import asyncio
import time
import logging
from typing import Optional

import httpx

from .models import ACPMessage, RunResult, MessagePart
from .trust import TrustConfig, try_wrap_envelope

logger = logging.getLogger(__name__)

# Poll interval and max wait for run completion
# 0.5s gives ~half the overhead of 1s polling on a ~12-15s response
POLL_INTERVAL_S = 0.5
MAX_POLL_S = 120


class OpenClawACPClient:
    """
    Client for sending ACP messages to an OpenClaw ACP server.

    Usage:
        client = OpenClawACPClient(connector_url="http://localhost:8765")
        result = client.run(agent="bluey", message="What is the pipeline status?")
        print(result.text)
    """

    def __init__(
        self,
        connector_url: str,
        trust: Optional[TrustConfig] = None,
        timeout_seconds: int = 120,
    ):
        self.connector_url = connector_url.rstrip("/")
        self.trust = trust
        self.timeout_seconds = timeout_seconds

    def run(
        self,
        agent: str,
        message: str,
        role: str = "user",
        recipient_did: Optional[str] = None,
    ) -> RunResult:
        """
        Send a text message to an ACP agent and wait for the response.
        Synchronous wrapper around async_run.
        """
        return asyncio.get_event_loop().run_until_complete(
            self.async_run(agent=agent, message=message, role=role, recipient_did=recipient_did)
        )

    async def async_run(
        self,
        agent: str,
        message: str,
        role: str = "user",
        recipient_did: Optional[str] = None,
    ) -> RunResult:
        """
        Async: send a text message to an ACP agent and poll for result.
        """
        acp_message = ACPMessage.text_message(role=role, text=message)
        return await self._send_and_poll(agent=agent, message=acp_message, recipient_did=recipient_did)

    async def async_run_message(
        self,
        agent: str,
        message: ACPMessage,
        recipient_did: Optional[str] = None,
    ) -> RunResult:
        """
        Async: send a structured ACP message to an ACP agent.
        """
        return await self._send_and_poll(agent=agent, message=message, recipient_did=recipient_did)

    async def _send_and_poll(
        self,
        agent: str,
        message: ACPMessage,
        recipient_did: Optional[str] = None,
    ) -> RunResult:
        """Send message, get run_id, poll until complete."""
        run_url = f"{self.connector_url}/agents/{agent}/runs"

        # Build request body
        body: dict = {"messages": [message.to_dict()]}

        # Optionally wrap in TrustEnvelope
        if self.trust and self.trust.identity:
            r_did = recipient_did or f"did:acp-trust:{agent}:unknown"
            envelope = try_wrap_envelope(
                sender_identity=self.trust.identity,
                recipient_did=r_did,
                payload=message.to_dict(),
            )
            if envelope:
                body["trust_envelope"] = envelope

        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            # Start run
            try:
                resp = await client.post(run_url, json=body)
                resp.raise_for_status()
                run_data = resp.json()
            except Exception as e:
                return RunResult(
                    run_id="unknown",
                    agent=agent,
                    status="failed",
                    output=None,
                    raw_response=None,
                    error=f"Failed to start run: {e}",
                )

            run_id = run_data.get("run_id", "unknown")

            # Poll for completion
            poll_url = f"{self.connector_url}/agents/{agent}/runs/{run_id}"
            start = time.time()

            while True:
                if time.time() - start > MAX_POLL_S:
                    return RunResult(
                        run_id=run_id,
                        agent=agent,
                        status="timeout",
                        output=None,
                        raw_response=None,
                        error=f"Timed out after {MAX_POLL_S}s",
                    )

                await asyncio.sleep(POLL_INTERVAL_S)

                try:
                    poll_resp = await client.get(poll_url)
                    poll_resp.raise_for_status()
                    poll_data = poll_resp.json()
                except Exception as e:
                    logger.warning(f"Poll error (will retry): {e}")
                    continue

                status = poll_data.get("status")

                if status == "completed":
                    output_dict = poll_data.get("output")
                    output_msg = ACPMessage.from_dict(output_dict) if output_dict else None
                    return RunResult(
                        run_id=run_id,
                        agent=agent,
                        status="completed",
                        output=output_msg,
                        raw_response=output_msg.text() if output_msg else None,
                        duration_ms=int((time.time() - start) * 1000),
                    )

                elif status == "failed":
                    return RunResult(
                        run_id=run_id,
                        agent=agent,
                        status="failed",
                        output=None,
                        raw_response=None,
                        error=poll_data.get("error", "Unknown error"),
                        duration_ms=int((time.time() - start) * 1000),
                    )
                # else: still in_progress, keep polling
