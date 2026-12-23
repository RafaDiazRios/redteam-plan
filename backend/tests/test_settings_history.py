"""Historial real de endpoints/modelos y claves solo enmascaradas."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.routers import settings as settings_router


class SettingsHistoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = Path(self.tmp.name) / ".env"
        self.hist = Path(self.tmp.name) / "history.json"
        self.env.write_text(
            'AI_PROVIDER=anthropic\nANTHROPIC_API_KEY=sk-ant-real-demo\n'
            'AI_MODEL=claude-opus-4-5-20251101\nAI_BASE_URL=\n', encoding="utf-8")
        self.patches = [
            patch.object(settings_router, "ENV_PATH", self.env),
            patch.object(settings_router, "HISTORY_PATH", self.hist),
            patch.dict(os.environ, {
                "AI_PROVIDER": "anthropic",
                "ANTHROPIC_API_KEY": "sk-ant-real-demo",
                "AI_MODEL": "claude-opus-4-5-20251101",
                "AI_BASE_URL": "",
            }, clear=False),
        ]
        for p in self.patches:
            p.start()
        settings_router.reload_claude_service()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        settings_router.reload_claude_service()
        self.tmp.cleanup()

    def test_history_recovers_real_values_and_never_returns_full_secret(self):
        base_log = Path(self.tmp.name) / "base.log"
        model_log = Path(self.tmp.name) / "model.log"
        # Los logs reales pueden separar la evidencia de URL y de modelo.
        base_log.write_text(
            'httpx: HTTP Request: POST https://endpoint-antiguo.cloud/v1/chat/completions\n', encoding="utf-8")
        model_log.write_text(
            'IA operativa: modelo=/repository/MODELO-ANTIGUO.gguf\n', encoding="utf-8")
        # Un historial parcial existente no debe ocultar lo recuperado de logs.
        self.hist.write_text('[{"provider":"anthropic","base_url":"","model":"otro-modelo"}]',
                             encoding="utf-8")
        with patch.object(settings_router, "LOG_PATHS", (base_log, model_log)):
            view = settings_router._current_view()
        self.assertEqual(view["history"][0]["provider"], "anthropic")
        self.assertEqual(view["history"][0]["base_url"], "")
        self.assertEqual(view["history"][0]["model"], "claude-opus-4-5-20251101")
        self.assertTrue(any(h["base_url"] == "https://endpoint-antiguo.cloud/v1"
                            and h["model"] == "/repository/MODELO-ANTIGUO.gguf"
                            for h in view["history"]))
        self.assertTrue(view["anthropic_key_masked"].endswith("demo"))
        self.assertNotIn("sk-ant-real-demo", str(view))

    def test_updates_are_deduplicated_and_only_store_hint(self):
        updates = {"AI_PROVIDER": "openai", "AI_BASE_URL": "https://nuevo.cloud/v1",
                   "AI_MODEL": "modelo-nuevo", "AI_API_KEY": "hf-clave-nueva"}
        settings_router._apply_updates(updates)
        settings_router._apply_updates(updates)
        history = settings_router._read_history()
        matches = [h for h in history
                   if h["base_url"] == "https://nuevo.cloud/v1" and h["model"] == "modelo-nuevo"]
        self.assertEqual(len(matches), 1)
        self.assertTrue(history[0]["base_url"] == "https://nuevo.cloud/v1")
        self.assertNotIn("hf-clave-nueva", self.hist.read_text(encoding="utf-8"))
        self.assertIn("ueva", matches[0]["api_key_hint"])


if __name__ == "__main__":
    unittest.main()
