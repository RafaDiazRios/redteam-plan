"""Autopilot Service — ejecución autónoma del plan con reparación IA.

Ejecuta todas las pruebas del plan en orden (como run_plan) y, cada vez que una
falla, lanza el bucle de reparación con IA (repair_loop) sin pedir confirmación.
El progreso global se escribe en results/plan_X/autopilot.json para el front:
prueba actual y etapa (run | autofix), contador, reparadas y sin reparar."""
import asyncio
import logging
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

from sqlalchemy import select

from app.config import settings
from app.models.database import Plan, TestItem, AsyncSessionLocal
from app.services.autofix_service import repair_loop, _save_progress
from app.services.claude_service import get_claude_service
from app.services.executor_service import execute_test

logger = logging.getLogger(__name__)

_active = set()  # plan ids con autopilot en marcha


def try_acquire(plan_id: int) -> bool:
    if plan_id in _active:
        return False
    _active.add(plan_id)
    return True


def release(plan_id: int):
    _active.discard(plan_id)


async def run_autopilot(plan_id: int):
    try:
        async with AsyncSessionLocal() as db:
            plan = (await db.execute(select(Plan).where(Plan.id == plan_id))).scalar_one_or_none()
            if not plan:
                return
            tests = (await db.execute(
                select(TestItem).where(TestItem.plan_id == plan_id).order_by(TestItem.order)
            )).scalars().all()
            results_dir = settings.RESULTS_DIR / f"plan_{plan.id}"
            results_dir.mkdir(parents=True, exist_ok=True)
            ap_path = results_dir / "autopilot.json"
            progress = {"plan_id": plan.id, "status": "running", "total": len(tests), "done": 0,
                        "current": None, "fixed": [], "unfixable": [], "message": ""}
            _save_progress(ap_path, progress)
            plan.status = "running"
            await db.commit()
            stealth = getattr(plan, "profile", "normal") == "stealth"
            logger.info("Autopilot del plan %s: %d pruebas", plan_id, len(tests))
            try:
                for i, test in enumerate(tests):
                    if stealth and i > 0:
                        await asyncio.sleep(2 + random.random() * 4)  # jitter entre pruebas
                    progress["current"] = {"id": test.id, "order": test.order,
                                           "title": test.title, "stage": "run"}
                    _save_progress(ap_path, progress)
                    await execute_test(test, plan, db)
                    if test.status == "fail":
                        if get_claude_service().available():
                            progress["current"]["stage"] = "autofix"
                            _save_progress(ap_path, progress)
                            await repair_loop(db, test, plan, results_dir / f"autofix_{test.id}.json")
                        if test.status == "pass":
                            progress["fixed"].append(test.id)
                        else:
                            progress["unfixable"].append(test.id)
                    progress["done"] += 1
                    _save_progress(ap_path, progress)
                passed = sum(1 for t in tests if t.status == "pass")
                progress["status"] = "done"
                progress["message"] = (f"Autopilot terminado: {passed}/{len(tests)} pruebas OK · "
                                       f"{len(progress['fixed'])} reparadas por IA · "
                                       f"{len(progress['unfixable'])} sin reparar")
            except Exception as exc:
                logger.exception("Autopilot del plan %s fallo", plan_id)
                progress["status"] = "error"
                progress["message"] = f"{type(exc).__name__}: {exc}"
            finally:
                plan.status = "completed"
                await db.commit()
                progress["current"] = None
                _save_progress(ap_path, progress)
            logger.info("Autopilot del plan %s: %s", plan_id, progress["message"])
    finally:
        release(plan_id)
