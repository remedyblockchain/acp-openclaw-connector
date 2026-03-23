"""
Data models for ACP ↔ OpenClaw Connector.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Optional, List, Any


@dataclass
class ConnectorConfig:
    """Configuration for the ACP ↔ OpenClaw connector."""
    gateway_url: str                          # e.g. "http://localhost:18789"
    gateway_token: str                        # OpenClaw bearer token
    session_key: str = "agent:main:main"      # which OpenClaw session to route to
    session_target: str = ""                  # E.164 number or session target for openclaw agent --to (required)
    agent_name: str = "bluey"                 # ACP agent name advertised
    timeout_seconds: int = 120                # max wait for OpenClaw response
    verify_trust: bool = False                # require acp-agent-trust envelope
    stream: bool = False                      # stream response chunks


@dataclass
class MessagePart:
    """Single part of an ACP message."""
    content_type: str
    content: Optional[str] = None
    content_url: Optional[str] = None
    content_encoding: str = "plain"
    name: Optional[str] = None
    metadata: Optional[dict] = None


@dataclass
class ACPMessage:
    """ACP-format message."""
    role: str
    parts: List[MessagePart] = field(default_factory=list)

    def text(self) -> str:
        """Extract plain text content from all text/plain parts."""
        return "\n".join(
            p.content or ""
            for p in self.parts
            if p.content_type == "text/plain" and p.content
        )

    @classmethod
    def text_message(cls, role: str, text: str) -> "ACPMessage":
        return cls(role=role, parts=[MessagePart(content_type="text/plain", content=text)])

    def to_dict(self) -> dict:
        return {
            "role": self.role,
            "parts": [
                {k: v for k, v in {
                    "content_type": p.content_type,
                    "content": p.content,
                    "content_url": p.content_url,
                    "content_encoding": p.content_encoding,
                    "name": p.name,
                    "metadata": p.metadata,
                }.items() if v is not None}
                for p in self.parts
            ]
        }

    @classmethod
    def from_dict(cls, d: dict) -> "ACPMessage":
        return cls(
            role=d.get("role", "user"),
            parts=[
                MessagePart(
                    content_type=p["content_type"],
                    content=p.get("content"),
                    content_url=p.get("content_url"),
                    content_encoding=p.get("content_encoding", "plain"),
                    name=p.get("name"),
                    metadata=p.get("metadata"),
                )
                for p in d.get("parts", [])
            ]
        )


@dataclass
class RunResult:
    """Result of an ACP agent run."""
    run_id: str
    agent: str
    status: str                    # "completed" | "failed" | "timeout"
    output: Optional[ACPMessage]   # ACP-format response
    raw_response: Optional[str]    # raw OpenClaw response text
    error: Optional[str] = None
    duration_ms: Optional[int] = None

    @property
    def text(self) -> str:
        if self.output:
            return self.output.text()
        return self.raw_response or ""

    def to_dict(self) -> dict:
        return {
            "run_id": self.run_id,
            "agent": self.agent,
            "status": self.status,
            "output": self.output.to_dict() if self.output else None,
            "error": self.error,
            "duration_ms": self.duration_ms,
        }
