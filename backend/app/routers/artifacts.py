from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, delete as sql_delete
from sqlalchemy.ext.asyncio import AsyncSession
from typing import Optional
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

from app.models.database import Artifact, TestItem, get_db
from app.serializers import art_out

router = APIRouter(prefix="/api/artifacts", tags=["artifacts"])


@router.get("")
async def list_artifacts(plan_id: Optional[int] = None, db: AsyncSession = Depends(get_db)):
    query = select(Artifact).order_by(Artifact.id.desc())
    if plan_id:
        query = query.where(Artifact.plan_id == plan_id)
    arts = (await db.execute(query)).scalars().all()
    return [art_out(a) for a in arts]


@router.get("/{artifact_id}")
async def get_artifact(artifact_id: int, db: AsyncSession = Depends(get_db)):
    artifact = (await db.execute(select(Artifact).where(Artifact.id == artifact_id))).scalar_one_or_none()
    if not artifact:
        raise HTTPException(status_code=404, detail="Artefacto no encontrado")
    return art_out(artifact, include_source=True)


@router.delete("/{artifact_id}")
async def delete_artifact(artifact_id: int, db: AsyncSession = Depends(get_db)):
    artifact = (await db.execute(select(Artifact).where(Artifact.id == artifact_id))).scalar_one_or_none()
    if not artifact:
        raise HTTPException(status_code=404, detail="Artefacto no encontrado")
    used = (await db.execute(
        select(TestItem).where(TestItem.artifact_id == artifact_id))).scalars().first()
    if used:
        raise HTTPException(status_code=409,
                            detail=f"El artefacto esta en uso por la prueba #{used.order} ('{used.title}'); genera otro en su lugar")
    if artifact.file_path and os.path.exists(artifact.file_path):
        try:
            os.remove(artifact.file_path)
        except OSError:
            pass
    await db.execute(sql_delete(Artifact).where(Artifact.id == artifact_id))
    await db.commit()
    return {"message": "Artefacto eliminado"}