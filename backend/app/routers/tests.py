from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from typing import Optional
import sys, os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

from app.models.database import Plan, TestItem, get_db
from app.serializers import test_out, art_out
from app.services.artifact_service import create_artifact
from app.services.executor_service import execute_test, request_stop, clear_stop
from app.services import autofix_service, healer_service
from app.services.claude_service import get_claude_service

router = APIRouter(prefix="/api/tests", tags=["tests"])


async def _get_test(db, test_id: int) -> TestItem:
    test = (await db.execute(select(TestItem).where(TestItem.id == test_id))).scalar_one_or_none()
    if not test:
        raise HTTPException(status_code=404, detail="Prueba no encontrada")
    return test


async def _get_plan(db, plan_id: int) -> Plan:
    plan = (await db.execute(select(Plan).where(Plan.id == plan_id))).scalar_one_or_none()
    if not plan:
        raise HTTPException(status_code=404, detail="Plan no encontrado")
    return plan


@router.post("/{test_id}/execute")
async def execute(test_id: int, background: BackgroundTasks, db: AsyncSession = Depends(get_db)):
    """Ejecuta una prueba concreta ahora mismo."""
    test = await _get_test(db, test_id)
    plan = await _get_plan(db, test.plan_id)
    if plan.status == "running":
        raise HTTPException(status_code=409, detail="El plan ya se esta ejecutando; espera a que termine")
    clear_stop(plan.id)  # una ejecución individual nueva no hereda ningún stop antiguo
    test = await execute_test(test, plan, db)
    if test.status == "fail" and healer_service.try_acquire(test.id):
        # Mythos-Heal: tras un fallo, la auto-reparación sale sola (2.º plano)
        background.add_task(healer_service.run_heal, test.id)
    return test_out(test, output_limit=20000)


@router.post("/{test_id}/autofix", status_code=202)
async def autofix(test_id: int, background: BackgroundTasks, db: AsyncSession = Depends(get_db)):
    """Reparación con IA de una prueba fallida: la revisa y la reejecuta hasta que pase (máx. 3)."""
    test = await _get_test(db, test_id)
    plan = await _get_plan(db, test.plan_id)
    if plan.status == "running" or test.status == "running":
        raise HTTPException(status_code=409, detail="El plan o la prueba se estan ejecutando; espera a que terminen")
    if not (test.artifact_type or test.artifact_id or test.command):
        raise HTTPException(status_code=400, detail="La prueba no tiene artefacto ni comando que reparar")
    if not get_claude_service().available():
        raise HTTPException(status_code=400,
                            detail="La IA no esta configurada: abre Ajustes (icono de engranaje) "
                                   "y guarda un inference endpoint o una clave de Anthropic")
    if not autofix_service.try_acquire(test_id):
        raise HTTPException(status_code=409, detail="Ya hay una reparacion con IA en curso para esta prueba")
    background.add_task(autofix_service.run_autofix, test_id)
    return {"message": "Reparacion con IA iniciada", "test_id": test_id}


@router.post("/{test_id}/heal", status_code=202)
async def heal(test_id: int, background: BackgroundTasks, db: AsyncSession = Depends(get_db)):
    """Auto-reparación determinista (Mythos-Heal): diagnostica el fallo, aplica
    remedios conocidos (reintento / regenerar desde plantilla) y reejecuta.
    Funciona sin IA; si hay IA y no basta, encadena la reparación con IA."""
    test = await _get_test(db, test_id)
    plan = await _get_plan(db, test.plan_id)
    if plan.status == "running" or test.status == "running":
        raise HTTPException(status_code=409, detail="El plan o la prueba se estan ejecutando; espera a que terminen")
    if not (test.artifact_type or test.artifact_id or test.command):
        raise HTTPException(status_code=400, detail="La prueba no tiene artefacto ni comando que reparar")
    if test.status not in ("fail", "stopped"):
        raise HTTPException(status_code=400, detail="La prueba no esta en FALLÓ/DETENIDA: nada que reparar")
    if not healer_service.try_acquire(test_id):
        raise HTTPException(status_code=409, detail="Ya hay una auto-reparacion en curso para esta prueba")
    background.add_task(healer_service.run_heal, test_id)
    return {"message": "Auto-reparacion (Mythos-Heal) iniciada", "test_id": test_id}


@router.post("/{test_id}/stop", status_code=202)
async def stop_test(test_id: int, db: AsyncSession = Depends(get_db)):
    """Emergency stop del artefacto que está corriendo (o del plan al que pertenece)."""
    test = await _get_test(db, test_id)
    plan = await _get_plan(db, test.plan_id)
    if test.status != "running" and plan.status != "running":
        raise HTTPException(400, "La prueba y el plan no están ejecutándose: nada que parar")
    killed = await request_stop(plan.id)
    return {"message": "Emergency stop del artefacto solicitado",
            "test_id": test_id, "plan_id": plan.id, "process_killed": killed}


@router.post("/{test_id}/regenerate", status_code=201)
async def regenerate(test_id: int, data: Optional[dict] = None, db: AsyncSession = Depends(get_db)):
    """Regenera el artefacto de una prueba (IA opcional, con fallback a plantilla)."""
    test = await _get_test(db, test_id)
    plan = await _get_plan(db, test.plan_id)
    if plan.status == "running":
        raise HTTPException(status_code=409, detail="El plan se esta ejecutando")
    body = data or {}
    artifact_type = body.get("artifact_type") or test.artifact_type
    if not artifact_type:
        raise HTTPException(status_code=400, detail="La prueba no tiene tipo de artefacto (es de comando)")
    artifact = await create_artifact(db, plan, test, artifact_type, force_ai=bool(body.get("use_ai")))
    if not artifact:
        raise HTTPException(status_code=400, detail=f"No se pudo generar el artefacto de tipo '{artifact_type}'")
    test.artifact_type = artifact_type
    test.artifact_id = artifact.id
    await db.commit()
    return art_out(artifact, include_source=True)


@router.put("/{test_id}")
async def update(test_id: int, data: dict, db: AsyncSession = Depends(get_db)):
    """Edita comando/titulo de una prueba (la reinicia a pendiente)."""
    test = await _get_test(db, test_id)
    plan = await _get_plan(db, test.plan_id)
    if plan.status == "running":
        raise HTTPException(status_code=409, detail="El plan se esta ejecutando")
    if "command" in data and data["command"] is not None:
        test.command = str(data["command"])
        test.status = "pending"
        test.output = None
        test.error = None
        test.returncode = None
        test.duration_ms = None
        test.results_json = None
    if "title" in data and data["title"]:
        test.title = str(data["title"])[:300]
    await db.commit()
    return test_out(test)