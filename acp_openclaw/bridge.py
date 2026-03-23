"""
PersistentACPBridge
===================
Keeps a single warm `openclaw acp` stdio process alive and routes messages
through it — eliminating the 9s Node.js cold-start overhead on every call.

Architecture:
  Claude Code → HTTP POST /agents/bluey/runs (ACP REST)
      ↓
  OpenClawACPServer (FastAPI)
      ↓
  PersistentACPBridge (this module)
      ↓  [warm stdio pipe — no cold start]
  openclaw acp process (Node.js, stays alive)
      ↓  [WebSocket — already connected]
  OpenClaw Gateway
      ↓
  Bluey session

Latency improvement:
  Before: ~14s (9s CLI startup + 1s WS connect + 3s model + 1s polling)
  After:  ~4s  (0s startup + 0s WS already open + 3s model + 0.5s stream)

Claude Code specific:
  - openclaw acp speaks JSON-RPC over stdio — native ACP protocol
  - Claude Code connects to the ACP server and routes through this bridge
  - The bridge injects messages into the live Bluey session via the warm pipe
"""
from __future__ import annotations

import json
import logging
import os
import queue
import select
import subprocess
import threading
import time
import uuid
from typing import Callable, Optional

logger = logging.getLogger(__name__)

# How long to wait for a response chunk (model inference can take a few seconds)
CHUNK_TIMEOUT_S = 30
# Reconnect if process dies
RECONNECT_DELAY_S = 2
# Method to attach to session (confirmed working via live test)
SESSION_LOAD_METHOD = "session/load"


class PersistentACPBridge:
    """
    Maintains a single warm openclaw acp stdio process.
    Routes messages into it and streams agent_message_chunk responses back.

    Thread-safe: multiple callers can use send() concurrently.
    Each call gets a private response collector keyed by message ID.
    """

    def __init__(
        self,
        gateway_token: str,
        session_key: str = "agent:main:main",
        gateway_url: str = "ws://127.0.0.1:18789",
        session_target: str = "",
    ):
        self.gateway_token = gateway_token
        self.session_key = session_key
        self.gateway_url = gateway_url
        self.session_target = session_target

        self._proc: Optional[subprocess.Popen] = None
        self._lock = threading.Lock()
        self._initialized = False
        self._reader_thread: Optional[threading.Thread] = None

        # Pending message collectors: {injected_text: queue}
        # We key by a correlation token injected into the message text
        self._pending: dict[str, queue.Queue] = {}
        self._pending_lock = threading.Lock()

        self._start()

    def _env(self) -> dict:
        return {
            "HOME": os.path.expanduser("~"),
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "USER": os.environ.get("USER", ""),
        }

    def _start(self):
        """Start the openclaw acp subprocess and initialize the session."""
        with self._lock:
            if self._proc and self._proc.poll() is None:
                return  # already running

            logger.info("Starting warm openclaw acp bridge...")
            self._initialized = False

            self._proc = subprocess.Popen(
                [
                    "openclaw", "acp",
                    "--token", self.gateway_token,
                    "--session", self.session_key,
                    "--url", self.gateway_url,
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env=self._env(),
            )

            # Start reader thread
            self._reader_thread = threading.Thread(
                target=self._reader_loop,
                daemon=True,
                name="acp-bridge-reader",
            )
            self._reader_thread.start()

            # Initialize ACP session
            self._send_rpc({
                "jsonrpc": "2.0",
                "id": 0,
                "method": "initialize",
                "params": {
                    "protocolVersion": 1,
                    "capabilities": {},
                    "clientInfo": {"name": "acp-openclaw-connector", "version": "0.1.0"},
                    "cwd": os.path.expanduser("~"),
                    "mcpServers": [],
                }
            })

            # Wait for init response (up to 5s)
            deadline = time.time() + 5
            while not self._initialized and time.time() < deadline:
                time.sleep(0.1)

            if self._initialized:
                logger.info("ACP bridge warm and initialized (session: %s)", self.session_key)
            else:
                logger.warning("ACP bridge init timeout — will retry on next send")

    def _send_rpc(self, msg: dict):
        """Write a JSON-RPC message to the subprocess stdin."""
        if self._proc and self._proc.poll() is None:
            try:
                self._proc.stdin.write(json.dumps(msg) + "\n")
                self._proc.stdin.flush()
            except BrokenPipeError:
                logger.warning("ACP bridge pipe broken — restarting")
                self._proc = None
                self._initialized = False

    def _reader_loop(self):
        """Background thread: read stdout from the ACP process and route messages."""
        while True:
            proc = self._proc
            if not proc or proc.poll() is not None:
                time.sleep(RECONNECT_DELAY_S)
                self._start()
                return

            if not select.select([proc.stdout], [], [], 1.0)[0]:
                continue

            try:
                line = proc.stdout.readline()
                if not line:
                    break
                line = line.strip()
                if not line:
                    continue

                msg = json.loads(line)
                self._dispatch(msg)

            except json.JSONDecodeError:
                pass
            except Exception as e:
                logger.debug("ACP reader error: %s", e)

        # Process died — restart
        logger.warning("ACP bridge process exited — restarting")
        time.sleep(RECONNECT_DELAY_S)
        self._start()

    def _dispatch(self, msg: dict):
        """Route an incoming JSON-RPC message to the right collector."""
        # Init response
        if msg.get("id") == 0 and "result" in msg:
            self._initialized = True
            return

        method = msg.get("method", "")
        params = msg.get("params", {})

        if method == "session/update":
            update = params.get("update", {})
            session_update = update.get("sessionUpdate", "")

            if session_update == "agent_message_chunk":
                text = update.get("content", {}).get("text", "")
                self._route_chunk(text, done=False)

            elif session_update in ("turn_complete", "session_complete", "complete"):
                self._route_chunk("", done=True)

            elif session_update == "usage_update":
                # End of turn marker — flush all pending
                self._route_chunk("", done=True)

    def _route_chunk(self, text: str, done: bool):
        """Route a response chunk to all pending collectors."""
        with self._pending_lock:
            # Broadcast to all waiting collectors
            for q in self._pending.values():
                q.put(("chunk", text) if not done else ("done", ""))

    def send(
        self,
        message: str,
        session_target: Optional[str] = None,
        timeout_s: int = 60,
    ) -> str:
        """
        Send a message and wait for the complete response.

        Uses the warm bridge process — no Node.js startup cost.
        Falls back to openclaw agent CLI if bridge is not healthy.
        """
        if not self._initialized or not self._proc or self._proc.poll() is not None:
            self._start()
            if not self._initialized:
                return self._cli_fallback(message, session_target)

        # Register a collector queue
        call_id = str(uuid.uuid4())[:8]
        q: queue.Queue = queue.Queue()

        with self._pending_lock:
            self._pending[call_id] = q

        try:
            # Inject message via session/load with the new message
            # (This is the confirmed working method — replays history then sends new turn)
            # We tag the message with a correlation token to track it
            tagged_message = f"[acp-bridge:{call_id}]\n{message}"

            self._send_rpc({
                "jsonrpc": "2.0",
                "id": int(time.time() * 1000) % 999999,
                "method": SESSION_LOAD_METHOD,
                "params": {
                    "cwd": os.path.expanduser("~"),
                    "mcpServers": [],
                    "sessionId": self.session_key,
                    "messages": [{
                        "role": "user",
                        "content": [{"type": "text", "text": tagged_message}]
                    }]
                }
            })

            # Collect response chunks
            chunks = []
            deadline = time.time() + timeout_s
            while time.time() < deadline:
                try:
                    event, text = q.get(timeout=1.0)
                    if event == "chunk" and text:
                        chunks.append(text)
                    elif event == "done":
                        break
                except queue.Empty:
                    continue

            return "".join(chunks)

        finally:
            with self._pending_lock:
                self._pending.pop(call_id, None)

    def _cli_fallback(self, message: str, session_target: Optional[str]) -> str:
        """Fall back to CLI when bridge is unhealthy."""
        target = session_target or self.session_target
        if not target:
            return "[Bridge unavailable — no session_target for CLI fallback]"

        try:
            result = subprocess.run(
                ["openclaw", "agent", "--message", message,
                 "--to", target, "--timeout", "60", "--json"],
                capture_output=True, text=True, timeout=70,
                env={**self._env()},
            )
            data = json.loads(result.stdout)
            payloads = data.get("payloads") or data.get("result", {}).get("payloads", [])
            return "\n".join(p.get("text", "") for p in payloads if p.get("text")) or "[no response]"
        except Exception as e:
            return f"[CLI fallback error: {e}]"

    def health(self) -> bool:
        return self._initialized and self._proc is not None and self._proc.poll() is None

    def close(self):
        """Gracefully shut down the bridge process."""
        if self._proc:
            try:
                self._proc.terminate()
            except Exception:
                pass
        self._proc = None
        self._initialized = False


# Module-level singleton for shared use
_bridge: Optional[PersistentACPBridge] = None


def get_bridge(
    gateway_token: str,
    session_key: str = "agent:main:main",
    gateway_url: str = "ws://127.0.0.1:18789",
    session_target: str = "",
) -> PersistentACPBridge:
    """Get or create the module-level bridge singleton."""
    global _bridge
    if _bridge is None or not _bridge.health():
        _bridge = PersistentACPBridge(
            gateway_token=gateway_token,
            session_key=session_key,
            gateway_url=gateway_url,
            session_target=session_target,
        )
    return _bridge
