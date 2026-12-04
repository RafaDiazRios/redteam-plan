"""RedTeam Plan — API backend.

App simplificada (reciclada de RedTeam Forge) para crear planes de pruebas
red team, generar sus artefactos y ejecutarlos sin fricción."""
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger(__name__)

# Variables de entorno desde <repo>/.env (AI_BASE_URL/AI_API_KEY/AI_MODEL...).
# Debe cargarse ANTES de importar config/servicios, que leen os.environ.
try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
except ImportError:
    pass  # python-dotenv no instalado: se usan solo variables de entorno reales

from app.config import settings
from app.models.database import init_db
from app.routers import companion, copilot, plans, tests, artifacts, settings as settings_router
from app.services.claude_service import get_claude_service


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("=" * 60)
    logger.info("  RedTeam Plan — iniciando backend...")
    logger.info("=" * 60)
    await init_db()
    logger.info("[OK] Base de datos inicializada")
    claude = get_claude_service()
    key_hint = ""
    if claude.api_key:
        key_hint = f" · key=…{claude.api_key[-4:]}"
    logger.info("[OK] IA operativa: disponible=%s | proveedor=%s | modelo=%s%s",
                claude.available(), claude.provider, claude.model, key_hint)
    logger.info("[OK] API en http://%s:%s (docs: /docs)", settings.API_HOST, settings.API_PORT)
    yield
    logger.info("RedTeam Plan — servidor detenido")


app = FastAPI(title="RedTeam Plan API", version=settings.APP_VERSION, lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # sin cookies: la UI también funciona vía 127.0.0.1/localhost/LAN
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(plans.router)
app.include_router(tests.router)
app.include_router(artifacts.router)
app.include_router(companion.router)
app.include_router(copilot.router)
app.include_router(settings_router.router)

# Informes HTML y resultados (results/plan_<id>/informe.html)
app.mount("/results", StaticFiles(directory=settings.RESULTS_DIR), name="results")


@app.get("/api")
async def root():
    return {"name": settings.APP_NAME, "version": settings.APP_VERSION,
            "status": "operational", "docs": "/docs"}


@app.get("/api/health")
async def health():
    claude = get_claude_service()
    return {
        "status": "healthy",
        "ai_available": claude.available(),
        "ai_provider": claude.provider,
        "ai_model": claude.model,
        "ai_base_url": claude.base_url or None,
        "artifacts_dir": str(settings.ARTIFACTS_DIR),
        "results_dir": str(settings.RESULTS_DIR),
        "db": settings.DB_PATH,
    }


# UI compilada: sirve la app entera (frontend/build) desde este mismo puerto,
# sin necesidad de Node ni del servidor de desarrollo. Se registra la última
# para que /api, /docs y /results tengan prioridad.
FRONTEND_BUILD = Path(__file__).resolve().parent.parent / "frontend" / "build"
if (FRONTEND_BUILD / "index.html").exists():
    try:
        # siempre re-escrito: si recompilas la UI, el 404.html queda sincronizado
        (FRONTEND_BUILD / "404.html").write_text(
            (FRONTEND_BUILD / "index.html").read_text(encoding="utf-8"), encoding="utf-8")
        app.mount("/", StaticFiles(directory=FRONTEND_BUILD, html=True), name="spa")
        logger.info("[OK] UI incluida: http://127.0.0.1:%s", settings.API_PORT)
    except OSError as exc:
        logger.warning("No se pudo servir la UI compilada: %s", exc)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host=settings.API_HOST, port=settings.API_PORT,
                reload=settings.DEBUG, log_level="info")