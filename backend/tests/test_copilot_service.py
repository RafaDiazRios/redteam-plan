"""Pruebas del copiloto con BD temporal: nunca tocan la BD ni la IA reales."""
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi import HTTPException
from app.models.database import Artifact, Base, Plan, TestItem
from app.services import copilot_service


class CopilotServiceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        self.Session = sessionmaker(self.engine, class_=AsyncSession, expire_on_commit=False)
        self.db = self.Session()
        plan = Plan(name="Lab autorizado", target="lab.test", methodology="PTES",
                    depth="standard", profile="stealth", status="draft", scope="lab.test")
        self.db.add(plan)
        await self.db.flush()
        self.plan_id = plan.id
        passed = TestItem(plan_id=plan.id, order=1, title="Informe", tool="python",
                          artifact_type="final_report", status="pass", results_json={
                              "tool": "final_report", "findings": [
                                  {"type": "web", "detail": "Missing CSP"}]})
        failed = TestItem(plan_id=plan.id, order=2, title="Cabeceras HTTP", tool="python",
                          artifact_type="http_headers", status="fail", returncode=1,
                          error="timeout", results_json={"tool": "http_headers"})
        pending = TestItem(plan_id=plan.id, order=3, title="TLS", tool="python",
                           artifact_type="tls_check", status="pending")
        self.db.add_all([passed, failed, pending])
        await self.db.flush()
        self.db.add(Artifact(plan_id=plan.id, test_id=passed.id, name="report.py",
                             artifact_type="final_report", source_code="print('ok')"))
        await self.db.commit()
        self.pending_id = pending.id
        self.local_ai = Mock(available=Mock(return_value=False), provider="local", model="offline")

    async def asyncTearDown(self):
        await self.db.close()
        await self.engine.dispose()

    async def test_context_contains_real_progress_results_and_artifacts(self):
        with patch.object(copilot_service, "get_claude_service", return_value=self.local_ai):
            ctx = await copilot_service.build_context(self.db, "/results", self.plan_id)
        selected = ctx["selected_plan"]
        self.assertEqual(ctx["page"], "results")
        self.assertEqual(ctx["workspace"]["plans_total"], 1)
        self.assertEqual(selected["progreso"]["por_estado"],
                         {"pass": 1, "fail": 1, "pending": 1})
        self.assertEqual(selected["hallazgos_informe"], ["Missing CSP"])
        self.assertEqual(selected["plan"]["artifacts"], 1)
        self.assertEqual(len(selected["tests"]), 3)

    async def test_local_chat_returns_evidence_and_navigation_actions(self):
        with patch.object(copilot_service, "get_claude_service", return_value=self.local_ai):
            out = await copilot_service.chat(
                self.db, "Resume los resultados", "/results", self.plan_id, "es")
        self.assertEqual(out["mode"], "local")
        self.assertIn("Missing CSP", out["reply"])
        self.assertIn("Cabeceras HTTP", out["reply"])
        self.assertEqual(out["context"]["plan_id"], self.plan_id)
        self.assertIn(f"/results?plan={self.plan_id}",
                      [action["path"] for action in out["actions"]])
        self.assertTrue(out["suggestions"])

    async def test_general_chat_identifies_plan_that_needs_attention(self):
        with patch.object(copilot_service, "get_claude_service", return_value=self.local_ai):
            out = await copilot_service.chat(
                self.db, "¿Qué plan necesita atención?", "/", None, "es")
        self.assertIn("Lab autorizado", out["reply"])
        self.assertIn("1 pruebas fallidas", out["reply"])
        self.assertIsNone(out["context"]["plan_id"])

    async def test_english_fallback_and_ai_history(self):
        ai = Mock(available=Mock(return_value=True), provider="test", model="model",
                  chat=AsyncMock(return_value="Evidence-based response"))
        history = [{"role": "user", "content": "Remember this authorised lab"}]
        with patch.object(copilot_service, "get_claude_service", return_value=ai):
            out = await copilot_service.chat(
                self.db, "What should I do next?", "/results", self.plan_id, "en", history)
        self.assertEqual(out["mode"], "ai")
        self.assertEqual(out["reply"], "Evidence-based response")
        prompt = ai.chat.await_args.args[0]
        self.assertIn("Remember this authorised lab", prompt)
        self.assertIn("Missing CSP", prompt)
        self.assertIn("English", prompt)

    async def test_ai_failure_uses_local_fallback(self):
        ai = Mock(available=Mock(return_value=True), provider="test", model="model",
                  chat=AsyncMock(side_effect=RuntimeError("offline")))
        with patch.object(copilot_service, "get_claude_service", return_value=ai):
            out = await copilot_service.chat(
                self.db, "What should I do next?", "/results", self.plan_id, "en")
        self.assertEqual(out["mode"], "local")
        self.assertIn("Review the failed tests", out["reply"])

    async def test_ai_fills_are_extracted_sanitised_and_resolved(self):
        fills_json = json.dumps({
            "plan": {"name": "Lab 1", "target": "https://lab.test/", "depth": "STANDARD",
                     "methodology": "owasp", "profile": "sigiloso", "use_ai": True,
                     "roeTiers": "0129", "roeTimeout": 240, "note": "x"},
            "tests": [
                {"order": 3, "command": "nmap -p- {target}", "artifact_type": "tls_check",
                 "title": "TLS endurecido"},
                {"order": 99, "command": "nope"},
                {"order": 2, "artifact_type": "desconocido"},
            ],
        }, ensure_ascii=False)
        reply = "Listo.\n\n```fills\n%s\n```" % fills_json
        ai = Mock(available=Mock(return_value=True), provider="test", model="model",
                  chat=AsyncMock(return_value=reply))
        with patch.object(copilot_service, "get_claude_service", return_value=ai):
            out = await copilot_service.chat(self.db, "Rellena el plan", "/", self.plan_id, "es")
        self.assertEqual(out["mode"], "ai")
        self.assertEqual(out["reply"], "Listo.")
        fills = out["fills"]
        self.assertEqual(fills["plan"], {
            "name": "Lab 1", "target": "lab.test", "depth": "standard",
            "methodology": "OWASP WSTG", "profile": "stealth", "use_ai": True,
            "roeTiers": "012", "roeTimeout": "240",
        })
        self.assertEqual(fills["plan_id"], self.plan_id)
        self.assertEqual(len(fills["tests"]), 2)
        first, second = fills["tests"]
        self.assertEqual(first["test_id"], self.pending_id)
        self.assertEqual(first["order"], 3)
        self.assertEqual(first["command"], "nmap -p- {target}")
        self.assertEqual(first["artifact_type"], "tls_check")
        self.assertEqual(first["title"], "TLS endurecido")
        self.assertEqual(second["order"], 2)
        self.assertEqual(second["title"], "Cabeceras HTTP")
        self.assertNotIn("command", second)
        self.assertNotIn("artifact_type", second)

    async def test_local_mode_parses_key_values_into_plan_fills(self):
        with patch.object(copilot_service, "get_claude_service", return_value=self.local_ai):
            filled = await copilot_service.chat(
                self.db, "target: 1.2.3.4, alcance: lab.test, profundidad: quick", "/", None, "es")
            empty = await copilot_service.chat(self.db, "Resume los resultados", "/", None, "es")
        self.assertEqual(filled["mode"], "local")
        self.assertEqual(filled["fills"]["plan"]["target"], "1.2.3.4")
        self.assertEqual(filled["fills"]["plan"]["scope"], "lab.test")
        self.assertEqual(filled["fills"]["plan"]["depth"], "quick")
        self.assertNotIn("tests", filled["fills"])
        self.assertIsNone(empty["fills"])

    async def test_unknown_selected_plan_returns_404(self):
        with patch.object(copilot_service, "get_claude_service", return_value=self.local_ai):
            with self.assertRaises(HTTPException) as raised:
                await copilot_service.build_context(self.db, "/results", 999999)
        self.assertEqual(raised.exception.status_code, 404)


if __name__ == "__main__":
    unittest.main()
