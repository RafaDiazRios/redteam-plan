from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel, Field
import sys, os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

from app.models.database import Plan, get_db
from app.services import companion_service

router = APIRouter(prefix="/api/companion", tags=["companion"])


class ChatRequest(BaseModel):
    plan_id: int
    message: str = Field(..., min_length=1, max_length=4000)


@router.get("/briefing/{plan_id}")
async def briefing(plan_id: int, db: AsyncSession = Depends(get_db)):
    """Análisis inicial de los resultados: estado, hallazgos y prioridades.

    Con ANTHROPIC_API_KEY responde Claude; sin ella, el analista local determinista."""
    return await companion_service.briefing(db, plan_id)


@router.get("/history/{plan_id}")
async def history(plan_id: int, db: AsyncSession = Depends(get_db)):
    plan = (await db.execute(select(Plan).where(Plan.id == plan_id))).scalar_one_or_none()
    if not plan:
        raise HTTPException(status_code=404, detail="Plan no encontrado")
    return await companion_service.history(db, plan_id)


@router.post("/chat", status_code=201)
async def chat(req: ChatRequest, db: AsyncSession = Depends(get_db)):
    """Conversa con el Companion: lee los resultados reales del plan y propone estrategia."""
    return await companion_service.chat(db, req.plan_id, req.message.strip())