"""Pruebas del Healer (Mythos-Heal) con BD temporal: sin red, sin IA, sin disco.

Verifica: clasificación del fallo, bucle determinista (reintento → regenerar →
reparada), diagnóstico humano (causa + acciones + siguiente paso) y el estado
final cuando los remedios no bastan. La ejecución real se mocka."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.models.database import Base, Plan, TestItem
from app.services import healer_service


class HealerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        Session = sessionmaker(self.engine, class_=AsyncSession, expire_on_commit=False)
        self.db = Session()
        self.plan = Plan(name="Lab autorizado", target="lab.test", status="completed")
        self.db.add(self.plan)
        await self.db.flush()

        # IA no disponible: el healer tiene que apañárselas solo (como Mythos)
        ia = MagicMock(available=MagicMock(return_value=False), provider="local", model="offline")
        p1 = patch.object(healer_service, "get_claude_service", return_value=ia)
        p1.start()
        self.addCleanup(p1.stop)
        # memoria a tmp, no al results/ real
        p2 = patch.object(healer_service, "_persist")
        p2.start()
        self.addCleanup(p2.stop)

    async def asyncTearDown(self):
        await self.db.close()
        await self.engine.dispose()
        self.tmp.cleanup()

    def _failing_test(self, error="Connection refused", returncode=1,
                      results_json=None, artifact_type="http_headers"):
        t = TestItem(plan_id=self.plan.id, order=1, title="Cabeceras HTTP", tool="python",
                     artifact_type=artifact_type, status="fail", returncode=returncode,
                     error=error, results_json=results_json)
        self.db.add(t)
        return t

    def test_classify_covers_known_failures(self):
        casos = {
            "Timeout: la prueba no termino en 120s": "timeout",
            "URLError: [Errno 11001] getaddrinfo failed": "dns",
            "ConnectionRefusedError: Connection refused": "connect",
            "SyntaxError: invalid syntax": "syntax",
            "El fichero del artefacto no esta en disco": "artifact_missing",
            "PermissionError: [WinError 5] Acceso denegado": "permission",
        }
        for error, esperado in casos.items():
            with self.subTest(error=error):
                t = self._failing_test(error=error)
                self.assertEqual(healer_service._classify(t), esperado)
        # éxito vacío: exit 0 sin resultados
        t0 = self._failing_test(error="", returncode=0, results_json=None)
        self.assertEqual(healer_service._classify(t0), "empty")
        # sin patrón conocido
        t9 = self._failing_test(error="algo raro", results_json={"tool": "x"})
        self.assertEqual(healer_service._classify(t9), "unknown")

    async def test_heal_repairs_via_retry_then_regenerate(self):
        t = self._failing_test(error="Connection refused")
        self.db.add(t)
        await self.db.flush()

        # 1.ª reejecución: sigue fallando; 2.ª (tras regenerar): pasa de verdad
        llamadas = {"n": 0}

        async def fake_execute(test, plan, db):
            llamadas["n"] += 1
            if llamadas["n"] >= 2:
                test.status, test.returncode, test.error = "pass", 0, ""
                test.results_json = {"tool": "http_headers", "ok": True}
            else:
                test.status, test.returncode, test.error = "fail", 1, "Connection refused"

        mock_ex = MagicMock()
        mock_ex.execute_test = AsyncMock(side_effect=fake_execute)
        art = MagicMock(id=999, artifact_type="http_headers")
        crear = AsyncMock(return_value=art)
        mock_ex.stop_requested = MagicMock(return_value=False)

        with patch.object(healer_service, "executor_service", mock_ex), \
                patch.object(healer_service, "create_artifact", crear):
            memoria = await healer_service.heal(
                self.db, t, self.plan, Path(self.tmp.name) / "healing_1.json")

        self.assertEqual(memoria["resultado"], "healed")
        self.assertEqual(memoria["status"], "healed")
        self.assertEqual(t.status, "pass")
        self.assertEqual(t.healing["resultado"], "healed")
        self.assertEqual(llamadas["n"], 2)
        # decisiones: diagnóstico + reintento (falló) + regenerar (pasa)
        acciones = [d["accion"] for d in memoria["decisiones"]]
        self.assertEqual(acciones, ["diagnostico", "reintento", "regenerar_plantilla"])
        crear.assert_awaited()
        # diagnóstico humano: causa + resultado + nada por hacer
        self.assertIn("CAUSA:", t.diagnosis)
        self.assertIn("REPARADA AUTOM", t.diagnosis)
        self.assertIn("ACCIONES", t.diagnosis)

    async def test_heal_exhausted_writes_next_step(self):
        t = self._failing_test(error="Connection refused", artifact_type="custom_ia")
        self.db.add(t)
        await self.db.flush()

        async def fake_execute(test, plan, db):
            test.status, test.returncode, test.error = "fail", 1, "Connection refused"

        mock_ex = MagicMock()
        mock_ex.execute_test = AsyncMock(side_effect=fake_execute)
        crear = AsyncMock(return_value=None)  # la regeneración no produce artefacto
        mock_ex.stop_requested = MagicMock(return_value=False)

        with patch.object(healer_service, "executor_service", mock_ex), \
                patch.object(healer_service, "create_artifact", crear):
            memoria = await healer_service.heal(
                self.db, t, self.plan, Path(self.tmp.name) / "healing_2.json", chain_ai=False)

        self.assertEqual(memoria["resultado"], "failed")
        self.assertEqual(t.status, "fail")
        self.assertEqual(t.healing["resultado"], "failed")
        self.assertIn("SIGUIENTE PASO", t.diagnosis)
        self.assertIn("Reparar con IA", t.diagnosis)
        self.assertIn("Connection refused", t.diagnosis)


if __name__ == "__main__":
    unittest.main()
