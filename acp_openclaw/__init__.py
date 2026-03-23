"""
ACP ↔ OpenClaw Connector
========================
Bridge between IBM ACP (BeeAI) agents and OpenClaw agent sessions.

Protime Labs — https://github.com/remedyblockchain/protime-labs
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
