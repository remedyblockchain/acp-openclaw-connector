"""
ACP ↔ OpenClaw Connector
========================
Bridge between IBM ACP (BeeAI) agents and OpenClaw agent sessions.

Expose any OpenClaw session as an ACP-discoverable agent, or send ACP
messages from any agent to an OpenClaw session.

https://github.com/remedyblockchain/acp-openclaw-connector
"""

from .connector import OpenClawACPConnector
from .server import OpenClawACPServer
from .client import OpenClawACPClient
from .translator import ACPMessageTranslator
from .trust import TrustConfig
from .models import ConnectorConfig, RunResult

__all__ = [
    "OpenClawACPConnector",
    "OpenClawACPServer",
    "OpenClawACPClient",
    "ACPMessageTranslator",
    "TrustConfig",
    "ConnectorConfig",
    "RunResult",
]

__version__ = "0.1.0"
