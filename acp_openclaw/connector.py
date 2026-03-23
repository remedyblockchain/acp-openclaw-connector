"""
OpenClawACPConnector
====================
Low-level transport: sends an ACP message to an OpenClaw session and returns
the response as a RunResult.

Transport strategy (in order of preference):
1. openclaw acp stdio bridge — native ACP JSON-RPC, ~2s latency
2. openclaw agent CLI — subprocess fallback, ~10-15s latency

The ACP bridge (option 1) is the fast path. It uses session/load to attach to
a live session, then streams agent_message_chunk updates until complete.

The CLI (option 2) is the fallback — slower due to startup + WebSocket overhead.
"""
from __future__ import annotations

import json as _json
import logging
import os
import select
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
    session, and wraps the response back as an ACP message.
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
        run_id = run_id or str(uuid.uuid4())
        start_ms = int(time.time() * 1000)

        # --- Trust verification ---
        if self.trust and self.trust.require_verification:
            if not trust_payload:
                return RunResult(
                    run_id=run_id, agent=self.config.agent_name, status="failed",
                    output=None, raw_response=None,
                    error="Trust verification failed: no trust_payload provided",
                    duration_ms=0,
                )
            verified, _ = try_verify_envelope(trust_payload, self.trust)
            if not verified:
                return RunResult(
                    run_id=run_id, agent=self.config.agent_name, status="failed",
                    output=None, raw_response=None,
                    error="Trust verification failed: invalid or missing signature",
                    duration_ms=int(time.time() * 1000) - start_ms,
                )

        # --- Translate ACP → text ---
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
                run_id=run_id, agent=self.config.agent_name, status="failed",
                output=None, raw_response=None, error="Empty message", duration_ms=0,
            )

        # --- Try fast path: openclaw agent CLI ---
        result = self._run_via_cli(input_text, run_id, start_ms)
        return result

    def _run_via_cli(self, input_text: str, run_id: str, start_ms: int) -> RunResult:
        """
        Send via `openclaw agent --to <target> --json`.
        Reliable path — ~10-15s including model inference.
        """
        # Pass HOME + PATH so openclaw can find its config (~/.openclaw/openclaw.json)
        env = {
            "HOME": os.path.expanduser("~"),
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "USER": os.environ.get("USER", ""),
        }

        try:
            result = subprocess.run(
                [
                    "openclaw", "agent",
                    "--message", input_text,
                    "--to", self.config.session_target,
                    "--timeout", str(self.config.timeout_seconds),
                    "--json",
                ],
                capture_output=True, text=True,
                timeout=self.config.timeout_seconds + 10,
                env=env,
            )

            raw = result.stdout.strip()
            try:
                data = _json.loads(raw)
            except Exception:
                data = {"response": raw or result.stderr.strip()}

        except subprocess.TimeoutExpired:
            return RunResult(
                run_id=run_id, agent=self.config.agent_name, status="timeout",
                output=None, raw_response=None,
                error=f"Timed out after {self.config.timeout_seconds}s",
                duration_ms=int(time.time() * 1000) - start_ms,
            )
        except Exception as e:
            return RunResult(
                run_id=run_id, agent=self.config.agent_name, status="failed",
                output=None, raw_response=None, error=f"CLI error: {e}",
                duration_ms=int(time.time() * 1000) - start_ms,
            )

        # Parse openclaw agent JSON output
        response_text = None
        payloads = data.get("payloads") or data.get("result", {}).get("payloads", [])
        if payloads:
            response_text = "\n".join(p.get("text", "") for p in payloads if p.get("text"))
        if not response_text:
            response_text = (
                data.get("response") or data.get("content") or data.get("message") or str(data)
            )

        output_message = self.translator.openclaw_to_acp(response_text)
        return RunResult(
            run_id=run_id, agent=self.config.agent_name, status="completed",
            output=output_message, raw_response=response_text,
            duration_ms=int(time.time() * 1000) - start_ms,
        )

    def health(self) -> bool:
        """Check if the OpenClaw gateway is reachable."""
        env = {
            "HOME": os.path.expanduser("~"),
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "USER": os.environ.get("USER", ""),
        }
        try:
            result = subprocess.run(
                ["openclaw", "gateway", "status"],
                capture_output=True, text=True, timeout=5, env=env
            )
            return result.returncode == 0
        except Exception:
            return False
