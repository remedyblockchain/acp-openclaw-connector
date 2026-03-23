"""
Trust integration layer.
Connects acp-agent-trust envelope verification into the ACP ↔ OpenClaw connector.
Optional dependency — connector works without it.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Optional, TYPE_CHECKING

if TYPE_CHECKING:
    # acp-agent-trust is an optional dep — only imported if available
    from acp_trust import AgentIdentity, IdentityRegistry, TrustEnvelope


@dataclass
class TrustConfig:
    """
    Optional trust configuration for the connector.

    When present:
    - Outbound messages from OpenClawACPClient are wrapped in TrustEnvelope
    - Inbound messages to OpenClawACPServer are verified before delivery
    - Verification failures reject the message (if require_verification=True)
    """
    identity: Optional["AgentIdentity"] = None       # sender identity (for client)
    registry: Optional["IdentityRegistry"] = None    # known identities (for server)
    require_verification: bool = False                # reject unverified inbound?
    log_verification: bool = True                     # log all verification attempts?


def try_verify_envelope(payload: dict, config: TrustConfig) -> tuple[bool, Optional[str]]:
    """
    Attempt to verify a TrustEnvelope in an incoming ACP message payload.
    Returns (verified: bool, sender_did: str | None).
    Gracefully handles missing acp-agent-trust dependency.
    """
    try:
        from acp_trust import TrustEnvelope, IdentityRegistry
    except ImportError:
        return False, None

    try:
        if "signature_hex" not in payload:
            return False, None

        envelope = TrustEnvelope(**payload)
        registry = config.registry or IdentityRegistry()
        verified = envelope.verify(registry)
        return verified, envelope.sender_did if verified else None

    except Exception:
        return False, None


def try_wrap_envelope(sender_identity: "AgentIdentity", recipient_did: str, payload: dict) -> Optional[dict]:
    """
    Wrap a payload in a TrustEnvelope if acp-agent-trust is available.
    Returns the envelope dict, or None if unavailable.
    """
    try:
        from acp_trust.envelope import TrustEnvelope, CONTENT_TYPE_GENERIC
        envelope = TrustEnvelope.create(
            sender=sender_identity,
            recipient_did=recipient_did,
            payload=payload,
            content_type=CONTENT_TYPE_GENERIC,
        )
        return envelope.to_dict()
    except Exception:
        return None
