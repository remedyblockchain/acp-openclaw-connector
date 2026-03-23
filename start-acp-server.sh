#!/bin/bash
# Start Bluey as an ACP agent server
# Reads gateway token directly from openclaw config

TOKEN=$(python3 -c "import json; print(json.load(open('/home/mazalgo/.openclaw/openclaw.json'))['gateway']['auth']['token'])" 2>/dev/null)

if [ -z "$TOKEN" ]; then
  echo "ERROR: Could not read gateway token from ~/.openclaw/openclaw.json"
  exit 1
fi

cd "$(dirname "$0")"

OPENCLAW_TOKEN="$TOKEN" \
OPENCLAW_SESSION_TARGET="${OPENCLAW_SESSION_TARGET:-8711239054}" \
OPENCLAW_AGENT_NAME="${OPENCLAW_AGENT_NAME:-bluey}" \
ACP_PORT="${ACP_PORT:-8765}" \
PYTHONPATH=. \
.venv/bin/python examples/bluey_as_acp_agent.py
