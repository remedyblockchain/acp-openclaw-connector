"""
OpenClawACPConnector
=====================
Core connector: sends a message to an OpenClaw session via its REST API
and returns the response as an ACP message.

This is the low-level transport layer. Use OpenClawACPServer or
OpenClawACPClient for higher-level interfaces.
"""
from __future__ import annotations

import time
import uuid
import logging
from typing import Optional

import httpx

from .models import ConnectorConfig, ACPMessage, RunResult
from .translator import ACPMessageTranslator
from .trust import TrustConfig, try_verify_envelope

logger = logging.getLogger(__name__)


class OpenClawACPConnector:
    """
    Low-level connector between ACP message format and OpenClaw session API.

    Handles:
    - ACP → OpenClaw text translation
    - Sending to OpenClaw session via REST
    - Polling for response (OpenClaw sessions are async)
    - OpenClaw response → ACP message translation
    - Optional trust envelope verification (via acp-agent-trust)
    """

    def __init__(self, config: ConnectorConfig, trust: Optional[TrustConfig] = None):
        self.config = config
        self.trust = trust
        self.translator = ACPMessageTranslator(agent_name=config.agent_name)
        self._headers = {
            "Authorization": f"Bearer {config.gateway_token}",
            "Content-Type": "application/json",
        }

    def run_sync(
        self,
        message: ACPMessage,
        run_id: Optional[str] = None,
        trust_payload: Optional[dict] = None,
    ) -> RunResult:
        """
        Synchronous run: send an ACP message to the OpenClaw session, wait for response.

        Args:
            message: ACP-format input message
            run_id: optional run ID (generated if not provided)
            trust_payload: optional TrustEnvelope dict to verify before delivery

        Returns:
            RunResult with ACP-format output
        """
        run_id = run_id or str(uuid.uuid4())
        start_ms = int(time.time() * 1000)

        # --- Trust verification (optional) ---
        sender_did = None
        trust_verified = False

        if trust_payload and self.trust:
            trust_verified, sender_did = try_verify_envelope(trust_payload, self.trust)
            if self.trust.require_verification and not trust_verified:
                return RunResult(
                    run_id=run_id,
                    agent=self.config.agent_name,
                    status="failed",
                    output=None,
                    raw_response=None,
                    error="Trust verification failed — message rejected",
                )
            if self.trust.log_verification:
                status = "VERIFIED" if trust_verified else "UNVERIFIED"
                logger.info(f"[acp-trust] {status} — sender: {sender_did or 'unknown'}")

        # --- Translate ACP message → OpenClaw input text ---
        input_text = self.translator.acp_to_openclaw(message)

        if sender_did:
            trust_prefix = self.translator.format_trust_context(sender_did, trust_verified)
            input_text = trust_prefix + input_text

        # --- Send to OpenClaw session via CLI (openclaw agent) ---
        # OpenClaw is WebSocket-native; the REST session API does not exist.
        # The official path is: openclaw agent --to <target> --message <text> --json
        # Extract the E.164 target from the session key (agent:main:telegram:direct:<number>)
        # or fall back to the configured gateway token route.
        import subprocess as _subprocess
        import json as _json

        to_target = self.config.session_target  # e.g. "8711239054"

        try:
            result = _subprocess.run(
                [
                    "openclaw", "agent",
                    "--message", input_text,
                    "--to", to_target,
                    "--timeout", str(self.config.timeout_seconds),
                    "--json",
                ],
                capture_output=True,
                text=True,
                timeout=self.config.timeout_seconds + 10,
            )

            # Parse JSON output
            raw_output = result.stdout.strip()
            try:
                data = _json.loads(raw_output)
            except Exception:
                # Fallback: extract any text from stdout
                data = {"response": raw_output or result.stderr.strip()}

        except _subprocess.TimeoutExpired:
            return RunResult(
                run_id=run_id,
                agent=self.config.agent_name,
                status="timeout",
                output=None,
                raw_response=None,
                error=f"openclaw agent timed out after {self.config.timeout_seconds}s",
                duration_ms=int(time.time() * 1000) - start_ms,
            )
        except Exception as e:
            return RunResult(
                run_id=run_id,
                agent=self.config.agent_name,
                status="failed",
                output=None,
                raw_response=None,
                error=f"Connector error: {e}",
                duration_ms=int(time.time() * 1000) - start_ms,
            )

        # --- Extract response text from openclaw agent JSON output ---
        response_text = None
        payloads = data.get("payloads", [])
        if payloads and isinstance(payloads, list):
            response_text = "\n".join(p.get("text", "") for p in payloads if p.get("text"))
        if not response_text:
            response_text = (
                data.get("response")
                or data.get("content")
                or data.get("message")
                or str(data)
            )

        # --- Translate response → ACP message ---
        output_message = self.translator.openclaw_to_acp(
            response_text,
            metadata={"run_id": run_id, "session_key": self.config.session_key},
        )

        duration_ms = int(time.time() * 1000) - start_ms

        return RunResult(
            run_id=run_id,
            agent=self.config.agent_name,
            status="completed",
            output=output_message,
            raw_response=response_text,
            duration_ms=duration_ms,
        )

    def health(self) -> bool:
        """Check if the OpenClaw gateway is reachable via CLI."""
        import subprocess as _subprocess
        try:
            result = _subprocess.run(
                ["openclaw", "gateway", "status"],
                capture_output=True, text=True, timeout=5
            )
            return result.returncode == 0
        except Exception:
            return False
