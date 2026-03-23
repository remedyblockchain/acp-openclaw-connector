"""
Tests for ACP ↔ OpenClaw Connector.
Run: pytest tests/ -v
"""
import pytest
from unittest.mock import MagicMock, patch
from acp_openclaw.models import ACPMessage, MessagePart, ConnectorConfig, RunResult
from acp_openclaw.translator import ACPMessageTranslator
from acp_openclaw.connector import OpenClawACPConnector


# ─── Translator tests ────────────────────────────────────────────────────────

class TestACPMessageTranslator:

    def test_text_message_to_openclaw(self):
        t = ACPMessageTranslator(agent_name="bluey")
        msg = ACPMessage.text_message("user", "What is the pipeline status?")
        result = t.acp_to_openclaw(msg)
        assert result == "What is the pipeline status?"

    def test_multi_part_message(self):
        t = ACPMessageTranslator(agent_name="bluey")
        msg = ACPMessage(role="user", parts=[
            MessagePart(content_type="text/plain", content="Check this:"),
            MessagePart(content_type="text/plain", content="Is the gateway healthy?"),
        ])
        result = t.acp_to_openclaw(msg)
        assert "Check this:" in result
        assert "Is the gateway healthy?" in result

    def test_named_agent_prefix(self):
        t = ACPMessageTranslator(agent_name="bluey")
        msg = ACPMessage.text_message("agent/claude-code", "Need help with pairing.")
        result = t.acp_to_openclaw(msg)
        assert "[From claude-code]" in result
        assert "Need help with pairing." in result

    def test_same_agent_no_prefix(self):
        t = ACPMessageTranslator(agent_name="bluey")
        msg = ACPMessage.text_message("agent/bluey", "Self-message test.")
        result = t.acp_to_openclaw(msg)
        assert "[From bluey]" not in result

    def test_openclaw_to_acp(self):
        t = ACPMessageTranslator(agent_name="bluey")
        acp_msg = t.openclaw_to_acp("Pipeline has 17 active opportunities.")
        assert acp_msg.role == "agent/bluey"
        assert acp_msg.text() == "Pipeline has 17 active opportunities."

    def test_url_part_noted(self):
        t = ACPMessageTranslator(agent_name="bluey")
        msg = ACPMessage(role="user", parts=[
            MessagePart(content_type="image/png", content_url="https://example.com/diagram.png"),
        ])
        result = t.acp_to_openclaw(msg)
        assert "https://example.com/diagram.png" in result

    def test_trust_context_prefix_verified(self):
        t = ACPMessageTranslator()
        prefix = t.format_trust_context("did:acp-trust:claude-code:abc123", verified=True)
        assert "VERIFIED" in prefix
        assert "did:acp-trust:claude-code:abc123" in prefix

    def test_trust_context_prefix_unverified(self):
        t = ACPMessageTranslator()
        prefix = t.format_trust_context("did:acp-trust:unknown:xxx", verified=False)
        assert "UNVERIFIED" in prefix


# ─── Model tests ─────────────────────────────────────────────────────────────

class TestACPMessage:

    def test_text_message_factory(self):
        msg = ACPMessage.text_message("user", "Hello")
        assert msg.role == "user"
        assert len(msg.parts) == 1
        assert msg.text() == "Hello"

    def test_to_dict_round_trip(self):
        msg = ACPMessage.text_message("agent/bluey", "Response text")
        d = msg.to_dict()
        restored = ACPMessage.from_dict(d)
        assert restored.role == "agent/bluey"
        assert restored.text() == "Response text"

    def test_empty_parts_text(self):
        msg = ACPMessage(role="user", parts=[])
        assert msg.text() == ""


# ─── Connector tests (mocked) ────────────────────────────────────────────────

class TestOpenClawACPConnector:

    def _make_connector(self) -> OpenClawACPConnector:
        config = ConnectorConfig(
            gateway_url="http://localhost:18789",
            gateway_token="test-token",
            session_key="agent:main:main",
            session_target="+15551234567",   # required — use placeholder in tests
            agent_name="bluey",
        )
        return OpenClawACPConnector(config)

    def test_missing_session_target_raises(self):
        """session_target is required — empty string should raise ValueError."""
        config = ConnectorConfig(
            gateway_url="http://localhost:18789",
            gateway_token="test-token",
            session_key="agent:main:main",
            session_target="",   # intentionally empty
        )
        with pytest.raises(ValueError, match="session_target is required"):
            OpenClawACPConnector(config)

    def test_run_sync_success(self):
        connector = self._make_connector()

        mock_result = MagicMock()
        mock_result.returncode = 0
        mock_result.stdout = '{"payloads": [{"text": "Pipeline is healthy."}]}'
        mock_result.stderr = ""

        with patch("subprocess.run", return_value=mock_result):
            msg = ACPMessage.text_message("user", "Status?")
            result = connector.run_sync(msg)

        assert result.status == "completed"
        assert result.text == "Pipeline is healthy."
        assert result.output is not None
        assert result.output.role == "agent/bluey"

    def test_run_sync_http_error(self):
        connector = self._make_connector()

        with patch("subprocess.run", side_effect=Exception("Connection refused")):
            msg = ACPMessage.text_message("user", "Status?")
            result = connector.run_sync(msg)

        assert result.status == "failed"
        assert result.error is not None

    def test_trust_verification_required_fails(self):
        from acp_openclaw.trust import TrustConfig
        config = ConnectorConfig(
            gateway_url="http://localhost:18789",
            gateway_token="test-token",
            session_key="agent:main:main",
            session_target="+15551234567",
            agent_name="bluey",
            verify_trust=True,
        )
        trust = TrustConfig(require_verification=True)
        connector = OpenClawACPConnector(config, trust=trust)

        msg = ACPMessage.text_message("user", "Sneaky message")
        # trust_payload has no signature_hex — should fail
        result = connector.run_sync(msg, trust_payload={"no": "signature"})

        assert result.status == "failed"
        assert "Trust verification failed" in (result.error or "")
