"""Cambio de proveedor: claves/URLs nunca se contaminan o borran al alternar."""
import os
import unittest
from unittest.mock import patch

from app.services.claude_service import ClaudeService


class ProviderSwitchTests(unittest.TestCase):
    @patch.dict(os.environ, {
        "AI_PROVIDER": "anthropic",
        "AI_BASE_URL": "https://endpoint-anterior.example/v1",
        "AI_API_KEY": "hf-key-anterior",
        "ANTHROPIC_API_KEY": "anthropic-key",
    }, clear=False)
    def test_anthropic_uses_official_sdk_and_own_key_even_with_old_endpoint(self):
        s = ClaudeService()
        self.assertEqual(s.provider, "anthropic")
        self.assertEqual(s.base_url, "")
        self.assertEqual(s.api_key, "anthropic-key")
        s._get_client()
        self.assertEqual(s._sdk, "anthropic")
        self.assertEqual(s.describe()["base_url"], "https://api.anthropic.com")

    @patch.dict(os.environ, {
        "AI_PROVIDER": "openai",
        "AI_BASE_URL": "https://endpoint-ejemplo.cloud/v1",
        "AI_API_KEY": "hf-key",
        "ANTHROPIC_API_KEY": "anthropic-key",
    }, clear=False)
    def test_openai_keeps_endpoint_and_own_key(self):
        s = ClaudeService()
        self.assertEqual(s.provider, "openai")
        self.assertEqual(s.base_url, "https://endpoint-ejemplo.cloud/v1")
        self.assertEqual(s.api_key, "hf-key")
        s._get_client()
        self.assertEqual(s._sdk, "openai")


if __name__ == "__main__":
    unittest.main()
