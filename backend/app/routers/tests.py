from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from typing import Optional
import sys, os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

from app.models.database import Plan, TestItem, get_db
from app.serializers import test_out, art_out
from app.services.artifact_service import create_artifact
from app.services.executor_service import execute_test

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
async def execute(test_id: int, db: AsyncSession = Depends(get_db)):
    """Ejecuta una prueba concreta ahora mismo."""
    test = await _get_test(db, test_id)
    plan = await _get_plan(db, test.plan_id)
    if plan.status == "running":
        raise HTTPException(status_code=409, detail="El plan ya se esta ejecutando; espera a que termine")
    test = await execute_test(test, plan, db)
    return test_out(test, output_limit=20000)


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