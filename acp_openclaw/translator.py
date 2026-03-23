"""
ACPMessageTranslator
====================
Translates between ACP message format and OpenClaw session input/output.

ACP message → plain text string for OpenClaw session input
OpenClaw response text → ACP message with agent/{name} role
"""
from __future__ import annotations
from typing import Optional
from .models import ACPMessage, MessagePart


class ACPMessageTranslator:
    """
    Bidirectional translation between ACP messages and OpenClaw session I/O.

    OpenClaw sessions accept plain text messages and return plain text responses.
    ACP messages are structured multi-part objects with roles and MIME types.

    This translator is intentionally simple — it handles text/plain content.
    Binary/multi-modal translation (images, files) is on the roadmap.
    """

    def __init__(self, agent_name: str = "bluey"):
        self.agent_name = agent_name

    def acp_to_openclaw(self, message: ACPMessage) -> str:
        """
        Convert an ACP message to a plain text string for OpenClaw session input.

        Extracts all text/plain parts in order. Non-text parts are noted but
        not transmitted (OpenClaw sessions are text-first).
        """
        parts = []

        for part in message.parts:
            if part.content_type == "text/plain":
                if part.content:
                    parts.append(part.content)
            elif part.content_type == "application/json" and part.content:
                parts.append(f"[JSON artifact]\n{part.content}")
            elif part.content_url:
                parts.append(f"[{part.content_type}] → {part.content_url}")
            elif part.name:
                parts.append(f"[artifact: {part.name} ({part.content_type})]")

        text = "\n\n".join(parts).strip()

        # Include sender role as context prefix if it's a named agent
        if message.role.startswith("agent/"):
            sender = message.role.replace("agent/", "")
            if sender != self.agent_name:
                text = f"[From {sender}]\n{text}"

        return text

    def openclaw_to_acp(self, response_text: str, metadata: Optional[dict] = None) -> ACPMessage:
        """
        Convert an OpenClaw response string to an ACP message.

        Returns an ACPMessage with role agent/{name} and a single text/plain part.
        """
        parts = [MessagePart(
            content_type="text/plain",
            content=response_text,
            metadata=metadata,
        )]

        return ACPMessage(
            role=f"agent/{self.agent_name}",
            parts=parts,
        )

    def format_trust_context(self, sender_did: str, verified: bool) -> str:
        """
        Build a trust context prefix to prepend to OpenClaw input.
        Tells the receiving agent who sent the message and whether it was verified.
        """
        status = "VERIFIED" if verified else "UNVERIFIED"
        return f"[ACP Trust — Sender: {sender_did} | Signature: {status}]\n"
