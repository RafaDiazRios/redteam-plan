"""Router de Ajustes — configuración de la IA desde la UI, en caliente.

Lee/escribe el <repo>/.env (gitignored), actualiza os.environ y reconstruye el
cliente de IA: no hace falta reiniciar el backend ni editar ficheros a mano.

Soporta:
  - Endpoint OpenAI-compatible (HF Inference Endpoints, OpenRouter, Groq,
    Together, Ollama, vLLM...): AI_BASE_URL + AI_API_KEY + AI_MODEL
  - Claude directo: ANTHROPIC_API_KEY (también la hereda el CLI `claude`
    que usa RAPTOR en modo agéntico — los subprocesos leen os.environ vivo)
  - OpenAI: OPENAI_API_KEY (reservada para integraciones)

Las claves NUNCA se devuelven completas: solo una pista enmascarada (…últimos 4).
"""
import asyncio
import json
import logging
import os
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

from app.services.claude_service import get_claude_service, reload_claude_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/settings", tags=["settings"])

REPO_ROOT = Path(__file__).resolve().parents[3]
ENV_PATH = REPO_ROOT / ".env"
RAPTOR_PATH = REPO_ROOT / "third_party" / "raptor" / "raptor.py"

# claves gestionadas desde la UI (el resto de líneas del .env se respetan)
MANAGED_KEYS = ("AI_PROVIDER", "AI_BASE_URL", "AI_API_KEY", "AI_MODEL",
                "ANTHROPIC_API_KEY", "OPENAI_API_KEY")
HISTORY_PATH = REPO_ROOT / "settings_history.json"
LOG_PATHS = (REPO_ROOT / "uvicorn.err.log", REPO_ROOT / "app.err.log")


def _read_history() -> list:
    """Historial local de endpoints/modelos (sin secretos, solo hints enmascarados)."""
    try:
        return json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return []


def _write_history(items: list):
    HISTORY_PATH.write_text(json.dumps(items[:8], ensure_ascii=False, indent=2),
                            encoding="utf-8")


def _current_profile() -> dict:
    claude = get_claude_service()
    return {"provider": claude.provider,
            "base_url": claude.base_url,
            "model": claude.model,
            "api_key_hint": _mask(claude.api_key),
            "used_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}


def _bootstrap_history() -> list:
    """Recupera valores usados realmente (logs existentes), no presets inventados."""
    if not LOG_PATHS:
        return []
    recovered = []
    bases, models = [], []
    last_used = 0.0
    for log in LOG_PATHS:
        try:
            text = log.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        bases.extend(re.findall(r"https://[^/\s\"]+/v1", text))
        models.extend(re.findall(r"modelo=([^|\s]+)", text))
        last_used = max(last_used, log.stat().st_mtime)
    if bases and models:
        recovered.append({"provider": "openai", "base_url": bases[0], "model": models[0],
                          "api_key_hint": "",
                          "used_at": datetime.fromtimestamp(last_used, timezone.utc).isoformat(timespec="seconds")})
    return recovered


def _history_view() -> list:
    history = _read_history()
    # Fusiona el historial persistido con la evidencia de logs aunque ya exista
    # algún registro: un archivo parcial no debe ocultar configuraciones reales.
    for recovered in _bootstrap_history():
        key = (recovered["provider"], recovered["base_url"], recovered["model"])
        if not any((h.get("provider"), h.get("base_url"), h.get("model")) == key
                   for h in history):
            history.append(recovered)
    current = _current_profile()
    # El actual siempre primero; no hay duplicados de proveedor+URL+modelo.
    key = (current["provider"], current["base_url"], current["model"])
    history = [h for h in history
               if (h.get("provider"), h.get("base_url"), h.get("model")) != key]
    history.insert(0, current)
    return history[:8]


def _record_history():
    reload_claude_service()
    current = _current_profile()
    history = [h for h in _history_view()
               if (h.get("provider"), h.get("base_url"), h.get("model"))
               != (current["provider"], current["base_url"], current["model"])]
    _write_history([current, *history])


class AiSettingsUpdate(BaseModel):
    # None = no tocar · "" = borrar la variable · valor = establecer
    provider: Optional[str] = Field(None, max_length=20)   # "" | anthropic | openai ("" = auto)
    base_url: Optional[str] = Field(None, max_length=500)
    model: Optional[str] = Field(None, max_length=300)
    api_key: Optional[str] = Field(None, max_length=400)
    anthropic_api_key: Optional[str] = Field(None, max_length=400)
    openai_api_key: Optional[str] = Field(None, max_length=400)


def _mask(value: str) -> str:
    value = (value or "").strip()
    return ("…" + value[-4:]) if value else ""


def _read_env_lines():
    try:
        return ENV_PATH.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []


def _apply_updates(updates: dict):
    """Escribe el .env (preservando comentarios y claves ajenas) y os.environ.

    updates: {KEY: valor} — valor "" o None borra la variable."""
    kept = []
    for line in _read_env_lines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in line:
            key = line.split("=", 1)[0].strip()
            if key in updates:
                continue  # se reescribe (o se elimina) más abajo
        kept.append(line)
    for key, value in updates.items():
        if value:
            kept.append(f"{key}={value}")
            os.environ[key] = value
        else:
            os.environ.pop(key, None)
    ENV_PATH.write_text("\n".join(kept).rstrip() + "\n", encoding="utf-8")
    claude = get_claude_service()
    key_hint = ""
    if claude.api_key:
        key_hint = f" · key=…{claude.api_key[-4:]}"
    logger.info("IA operativa: disponible=%s | proveedor=%s | modelo=%s%s | ajustes guardados en %s (%s)",
                claude.available(), claude.provider, claude.model, key_hint,
                ENV_PATH, ", ".join(sorted(updates)))
    _record_history()


def _current_view() -> dict:
    claude = get_claude_service()
    return {
        "provider": claude.provider,
        "provider_raw": (os.getenv("AI_PROVIDER") or "").strip().lower(),
        "base_url": claude.base_url,
        "model": claude.model,
        "ai_model_raw": (os.getenv("AI_MODEL") or "").strip(),
        "api_key_hint": _mask(os.getenv("AI_API_KEY")),
        "anthropic_key_hint": _mask(os.getenv("ANTHROPIC_API_KEY")),
        "openai_key_hint": _mask(os.getenv("OPENAI_API_KEY")),
        "api_key_masked": _mask(os.getenv("AI_API_KEY")),
        "anthropic_key_masked": _mask(os.getenv("ANTHROPIC_API_KEY")),
        "openai_key_masked": _mask(os.getenv("OPENAI_API_KEY")),
        "history": _history_view(),
        "ai_available": claude.available(),
        "claude_cli": bool(shutil.which("claude")),
        "raptor_present": RAPTOR_PATH.exists(),
        "env_file": str(ENV_PATH),
    }


@router.get("/ai")
async def get_ai_settings():
    """Configuración actual (claves enmascaradas) + detección de CLI/RAPTOR."""
    return _current_view()


@router.put("/ai")
async def put_ai_settings(req: AiSettingsUpdate):
    """Guarda la configuración en el .env y la aplica en caliente (sin reiniciar)."""
    updates = {}
    if req.provider is not None:
        prov = req.provider.strip().lower()
        if prov not in ("", "anthropic", "openai"):
            raise HTTPException(status_code=422, detail="provider debe ser auto | anthropic | openai")
        updates["AI_PROVIDER"] = prov
    if req.base_url is not None:
        updates["AI_BASE_URL"] = req.base_url.strip().rstrip("/")
    if req.model is not None:
        updates["AI_MODEL"] = req.model.strip()
    if req.api_key is not None:
        updates["AI_API_KEY"] = req.api_key.strip()
    if req.anthropic_api_key is not None:
        updates["ANTHROPIC_API_KEY"] = req.anthropic_api_key.strip()
    if req.openai_api_key is not None:
        updates["OPENAI_API_KEY"] = req.openai_api_key.strip()
    if updates:
        _apply_updates(updates)
        reload_claude_service()
    return _current_view()


@router.post("/ai/test")
async def test_ai_settings():
    """Ping real al proveedor configurado (la 1.ª vez puede tardar: cold start)."""
    claude = get_claude_service()
    if not claude.available():
        return {"ok": False, "describe": claude.describe(),
                "error": "IA no disponible: falta la clave del endpoint o el SDK"}
    try:
        reply = await asyncio.wait_for(
            claude.chat("Responde con exactamente estas dos palabras: CONEXION OK",
                        max_tokens=32),
            timeout=120)
        return {"ok": True, "reply": (reply or "")[:300], "describe": claude.describe()}
    except Exception as exc:
        logger.warning("Prueba de conexión IA fallida: %s", exc)
        return {"ok": False, "describe": claude.describe(),
                "error": f"{type(exc).__name__}: {exc}"}
