"""
OpenClawACPServer
=================
Exposes an OpenClaw session as an ACP-compliant agent server.

Any ACP client (BeeAI, Claude Code via acp-sdk, custom agents) can:
- Discover this agent via GET /agents
- Send messages via POST /agents/{name}/runs
- Poll results via GET /agents/{name}/runs/{run_id}

This makes OpenClaw/Bluey a first-class citizen in any ACP agent network.
"""
from __future__ import annotations

import asyncio
import logging
import uuid
from typing import Optional

import os
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
import uvicorn

from .connector import OpenClawACPConnector
from .models import ConnectorConfig, ACPMessage, RunResult
from .trust import TrustConfig

logger = logging.getLogger(__name__)


class OpenClawACPServer:
    """
    ACP-compliant server that routes incoming agent messages to an OpenClaw session.

    Implements the ACP REST API:
      GET  /agents                       → list available agents
      POST /agents/{name}/runs           → start a run (send message to OpenClaw)
      GET  /agents/{name}/runs/{run_id}  → poll run status / get result
    """

    def __init__(
        self,
        gateway_url: str,
        gateway_token: str,
        session_key: str = "agent:main:main",
        session_target: str = "8711239054",
        agent_name: str = "bluey",
        agent_description: str = "Bluey — AI CEO Agent for Protime Consulting / Mazalgo",
        host: str = "0.0.0.0",
        port: int = 8765,
        trust: Optional[TrustConfig] = None,
        timeout_seconds: int = 120,
    ):
        self.config = ConnectorConfig(
            gateway_url=gateway_url,
            gateway_token=gateway_token,
            session_key=session_key,
            session_target=session_target,
            agent_name=agent_name,
            timeout_seconds=timeout_seconds,
        )
        self.agent_description = agent_description
        self.host = host
        self.port = port
        self.trust = trust
        self.connector = OpenClawACPConnector(self.config, trust=trust)
        self._runs: dict[str, RunResult] = {}  # in-memory run store
        self.app = self._build_app()

    def _build_app(self) -> FastAPI:
        app = FastAPI(
            title=f"OpenClaw ACP Server — {self.config.agent_name}",
            description="ACP ↔ OpenClaw connector. Protime Labs.",
            version="0.1.0",
        )

        agent_name = self.config.agent_name
        description = self.agent_description
        connector = self.connector
        runs = self._runs

        @app.get("/agents")
        async def list_agents():
            """ACP agent discovery endpoint."""
            return {
                "agents": [{
                    "name": agent_name,
                    "description": description,
                    "metadata": {
                        "framework": "openclaw",
                        "provider": "protime-labs",
                        "session_key": self.config.session_key,
                    }
                }]
            }

        @app.post("/agents/{name}/runs")
        async def create_run(name: str, request: Request):
            """
            Start an ACP agent run — sends message to OpenClaw session.
            ACP spec: POST /agents/{name}/runs
            Body: { "messages": [ { "role": "user", "parts": [...] } ] }
            """
            if name != agent_name:
                raise HTTPException(status_code=404, detail=f"Agent '{name}' not found")

            body = await request.json()
            messages = body.get("messages", [])
            if not messages:
                raise HTTPException(status_code=400, detail="No messages provided")

            # Use the last user message
            last_message_dict = messages[-1]
            message = ACPMessage.from_dict(last_message_dict)
            trust_payload = body.get("trust_envelope")  # optional TrustEnvelope

            run_id = str(uuid.uuid4())

            # Store as pending
            runs[run_id] = RunResult(
                run_id=run_id,
                agent=agent_name,
                status="in_progress",
                output=None,
                raw_response=None,
            )

            # Run in background
            asyncio.create_task(
                _run_async(connector, message, run_id, trust_payload, runs)
            )

            return JSONResponse(
                status_code=202,
                content={
                    "run_id": run_id,
                    "agent": agent_name,
                    "status": "in_progress",
                }
            )

        @app.get("/agents/{name}/runs/{run_id}")
        async def get_run(name: str, run_id: str):
            """Poll run status. ACP spec: GET /agents/{name}/runs/{run_id}"""
            if name != agent_name:
                raise HTTPException(status_code=404, detail=f"Agent '{name}' not found")

            result = runs.get(run_id)
            if not result:
                raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found")

            response = {"run_id": run_id, "agent": agent_name, "status": result.status}

            if result.status == "completed" and result.output:
                response["output"] = result.output.to_dict()

            if result.status == "failed":
                response["error"] = result.error

            return response

        @app.get("/health")
        async def health():
            gateway_ok = connector.health()
            return {
                "status": "ok" if gateway_ok else "degraded",
                "gateway": "reachable" if gateway_ok else "unreachable",
                "agent": agent_name,
            }

        return app

    def run(self):
        """Start the ACP server (blocking)."""
        logger.info(f"Starting OpenClaw ACP Server — agent: {self.config.agent_name} at {self.host}:{self.port}")
        uvicorn.run(self.app, host=self.host, port=self.port)


async def _run_async(
    connector: OpenClawACPConnector,
    message: ACPMessage,
    run_id: str,
    trust_payload: Optional[dict],
    runs: dict,
):
    """Background task: execute connector run and store result."""
    try:
        result = await asyncio.get_event_loop().run_in_executor(
            None,
            lambda: connector.run_sync(message, run_id=run_id, trust_payload=trust_payload)
        )
        runs[run_id] = result
    except Exception as e:
        runs[run_id] = RunResult(
            run_id=run_id,
            agent=connector.config.agent_name,
            status="failed",
            output=None,
            raw_response=None,
            error=str(e),
        )
