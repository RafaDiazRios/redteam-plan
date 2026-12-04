"""API del copiloto global y contextual."""
from typing import Literal, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.database import get_db
from app.services import copilot_service

router = APIRouter(prefix="/api/copilot", tags=["copilot"])


class CopilotTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(..., min_length=1, max_length=4000)


class CopilotChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)
    page: str = Field("/", max_length=200)
    plan_id: Optional[int] = Field(None, ge=1)
    language: Literal["es", "en"] = "es"
    history: list[CopilotTurn] = Field(default_factory=list, max_length=12)


@router.post("/chat")
async def chat(req: CopilotChatRequest, db: AsyncSession = Depends(get_db)):
    """Responde con contexto real y acciones de navegación; no ejecuta pruebas."""
    history = [{"role": turn.role, "content": turn.content} for turn in req.history]
    return await copilot_service.chat(
        db, req.message.strip(), req.page, req.plan_id, req.language, history,
    )
