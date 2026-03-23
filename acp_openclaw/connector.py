"""
OpenClawACPConnector
====================
Low-level transport layer: sends an ACP message to an OpenClaw session
and returns the response as a RunResult.

Transport: openclaw agent CLI (subprocess) — the gateway is WebSocket-native
and does not expose a REST session API. The CLI handles auth and routing.

Usage:
    from acp_openclaw import OpenClawACPConnector
    from acp_openclaw.models import ConnectorConfig, ACPMessage

    config = ConnectorConfig(
        gateway_url="http://localhost:18789",
        gateway_token="your-token",
        session_target="+15551234567",   # E.164 or session label
    )
    connector = OpenClawACPConnector(config)
    result = connector.run_sync(ACPMessage.text_message("user", "What is the pipeline status?"))
    print(result.text)
"""
from __future__ import annotations

import json as _json
import logging
import subprocess
import time
import uuid
from typing import Optional

from .models import ConnectorConfig, ACPMessage, RunResult
from .translator import ACPMessageTranslator
from .trust import TrustConfig, try_verify_envelope

logger = logging.getLogger(__name__)


class OpenClawACPConnector:
    """
    Core ACP ↔ OpenClaw connector.

    Translates an incoming ACP message to plain text, routes it to an OpenClaw
    session via the `openclaw agent` CLI, and wraps the response back as an
    ACP message.
    """

    def __init__(
        self,
        config: ConnectorConfig,
        trust: Optional[TrustConfig] = None,
    ):
        if not config.session_target:
            raise ValueError(
                "ConnectorConfig.session_target is required. "
                "Set it to an E.164 phone number (e.g. '+15551234567') or a session label."
            )
        self.config = config
        self.trust = trust
        self.translator = ACPMessageTranslator(agent_name=config.agent_name)

    def run_sync(
        self,
        message: ACPMessage,
        run_id: Optional[str] = None,
        trust_payload: Optional[dict] = None,
    ) -> RunResult:
        """
        Send an ACP message to the OpenClaw session and return the response.

        Args:
            message: ACP message to send.
            run_id: Optional run identifier for tracking.
            trust_payload: Optional TrustEnvelope dict for verification.

        Returns:
            RunResult with status, output, and timing.
        """
        run_id = run_id or str(uuid.uuid4())
        start_ms = int(time.time() * 1000)

        # --- Trust verification (optional) ---
        if self.trust and self.trust.require_verification:
            if not trust_payload:
                return RunResult(
                    run_id=run_id,
                    agent=self.config.agent_name,
                    status="failed",
                    output=None,
                    raw_response=None,
                    error="Trust verification failed: no trust_payload provided",
                    duration_ms=int(time.time() * 1000) - start_ms,
                )
            verified, _ = try_verify_envelope(trust_payload, self.trust)
            if not verified:
                return RunResult(
                    run_id=run_id,
                    agent=self.config.agent_name,
                    status="failed",
                    output=None,
                    raw_response=None,
                    error="Trust verification failed: invalid or missing signature",
                    duration_ms=int(time.time() * 1000) - start_ms,
                )

        # --- Translate ACP message → OpenClaw text ---
        trust_context = None
        if trust_payload and trust_payload.get("sender_did"):
            trust_context = self.translator.format_trust_context(
                sender_did=trust_payload["sender_did"],
                verified=bool(trust_payload.get("signature_hex")),
            )

        input_text = self.translator.acp_to_openclaw(message)
        if trust_context:
            input_text = trust_context + input_text
        if not input_text.strip():
            return RunResult(
                run_id=run_id,
                agent=self.config.agent_name,
                status="failed",
                output=None,
                raw_response=None,
                error="Empty message — nothing to send",
                duration_ms=0,
            )

        # --- Send to OpenClaw session via CLI ---
        # OpenClaw is WebSocket-native; there is no REST session API.
        # The official path is: openclaw agent --to <target> --message <text> --json
        to_target = self.config.session_target  # E.164 number or session label

        try:
            result = subprocess.run(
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

            raw_output = result.stdout.strip()
            try:
                data = _json.loads(raw_output)
            except Exception:
                data = {"response": raw_output or result.stderr.strip()}

        except subprocess.TimeoutExpired:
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

        # --- Translate back to ACP message ---
        output_message = self.translator.openclaw_to_acp(response_text)

        return RunResult(
            run_id=run_id,
            agent=self.config.agent_name,
            status="completed",
            output=output_message,
            raw_response=response_text,
            duration_ms=int(time.time() * 1000) - start_ms,
        )

    def health(self) -> bool:
        """Check if the OpenClaw gateway is reachable via CLI."""
        try:
            result = subprocess.run(
                ["openclaw", "gateway", "status"],
                capture_output=True, text=True, timeout=5
            )
            return result.returncode == 0
        except Exception:
            return False
