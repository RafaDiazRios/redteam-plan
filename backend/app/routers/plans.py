from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Response
from sqlalchemy import select, func, delete as sql_delete, update as sql_update
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel, Field
from typing import Optional
import shutil
import sys, os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

from app.config import settings
from app.models.database import Artifact, CompanionMsg, Plan, TestItem, get_db
from app.serializers import plan_out, test_out, art_out
from app.services.artifact_service import create_artifact
from app.services.executor_service import run_plan, request_stop, stop_requested
from app.services.planner_service import generate_plan
from app.services import autopilot_service
from app.services import objective_service
from app.services.claude_service import get_claude_service

router = APIRouter(prefix="/api/plans", tags=["plans"])


class PlanGenerateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=300)
    target: str = Field(..., min_length=1, max_length=300)
    scope: Optional[str] = ""
    methodology: str = Field("PTES", max_length=100)
    depth: str = Field("standard", max_length=20)
    profile: str = Field("stealth", max_length=20)
    use_ai: bool = False
    objective: Optional[str] = None          # perfil "objective": objetivo de testeo
    roe: Optional[dict] = None               # perfil "objective": reglas de enfrentamiento


class ApprovalRequest(BaseModel):
    decision: str = Field(..., max_length=20)  # approve | approve_tier | deny


class ObjectiveUpdate(BaseModel):
    objective: Optional[str] = None
    roe: Optional[dict] = None


def _clean_target(target: str) -> str:
    target = target.strip()
    for scheme in ("https://", "http://"):
        if target.startswith(scheme):
            target = target[len(scheme):]
    return target.rstrip("/")


@router.post("/generate", status_code=201)
async def generate(req: PlanGenerateRequest, db: AsyncSession = Depends(get_db)):
    """Genera un plan completo: fases, pruebas y los artefactos de cada prueba."""
    if req.depth not in ("quick", "standard", "full"):
        raise HTTPException(status_code=422, detail="depth debe ser quick | standard | full")
    if req.profile not in ("normal", "stealth", "objective"):
        raise HTTPException(status_code=422, detail="profile debe ser normal | stealth | objective")
    target = _clean_target(req.target)
    objective = (req.objective or "").strip()
    roe_saved = None
    if req.profile == "objective":
        if not objective:
            raise HTTPException(status_code=422, detail="el perfil objetivo necesita un objetivo de testeo")
        if not get_claude_service().available():
            raise HTTPException(status_code=400,
                                detail="el perfil objetivo necesita IA: abre Ajustes (icono de engranaje) "
                                       "y guarda un inference endpoint o una clave de Anthropic")
        roe = objective_service.normalize_roe(req.roe)
        if not roe["scope_hosts"]:
            # defecto: el target del plan; el alcance se puede editar despues
            roe["scope_hosts"] = [objective_service.scope_guard.normalize_host(target)]
        roe_saved = roe
    data = await generate_plan(req.name, target, req.scope, req.methodology, req.depth,
                               use_ai=req.use_ai, profile=req.profile)

    plan = Plan(
        name=req.name.strip(),
        target=target,
        scope=(req.scope or "").strip(),
        methodology=req.methodology,
        depth=req.depth,
        profile=req.profile,
        status="draft",
        objective=objective or None,
        roe=roe_saved,
        summary=data["summary"],
        phases=[{"order": p["order"], "name": p["name"]} for p in data["phases"]],
    )
    db.add(plan)
    await db.flush()

    total = 0
    for phase in data["phases"]:
        for raw in phase["tests"]:
            total += 1
            test = TestItem(
                plan_id=plan.id,
                phase=phase["order"],
                order=raw["order"],
                title=raw["title"],
                description=raw.get("description", ""),
                tool=raw.get("tool") or ("python" if raw.get("artifact_type") else "shell"),
                command=raw.get("command"),
                artifact_type=raw.get("artifact_type"),
            )
            db.add(test)
            await db.flush()
            if test.artifact_type:
                artifact = await create_artifact(db, plan, test, test.artifact_type, use_ai=req.use_ai)
                if artifact:
                    test.artifact_id = artifact.id
    await db.commit()

    return {"id": plan.id, "name": plan.name, "target": plan.target, "status": plan.status,
            "summary": plan.summary, "tests_count": total, "phases": plan.phases}

@router.get("")
async def list_plans(db: AsyncSession = Depends(get_db)):
    plans = (await db.execute(select(Plan).order_by(Plan.created_at.desc()))).scalars().all()
    rows = (await db.execute(
        select(TestItem.plan_id, TestItem.status, func.count()).group_by(TestItem.plan_id, TestItem.status)
    )).all()
    by_plan = {}
    for plan_id, status, count in rows:
        by_plan.setdefault(plan_id, {})[status] = count
    return [plan_out(p, by_plan.get(p.id, {})) for p in plans]


@router.get("/{plan_id}")
async def get_plan(plan_id: int, db: AsyncSession = Depends(get_db)):
    plan = (await db.execute(select(Plan).where(Plan.id == plan_id))).scalar_one_or_none()
    if not plan:
        raise HTTPException(status_code=404, detail="Plan no encontrado")
    tests = (await db.execute(
        select(TestItem).where(TestItem.plan_id == plan_id).order_by(TestItem.order)
    )).scalars().all()
    artifacts = (await db.execute(
        select(Artifact).where(Artifact.plan_id == plan_id).order_by(Artifact.id)
    )).scalars().all()
    stats = {}
    for t in tests:
        stats[t.status] = stats.get(t.status, 0) + 1
    return {
        "plan": plan_out(plan, stats, include_phases=True),
        "tests": [test_out(t) for t in tests],
        "artifacts": [art_out(a) for a in artifacts],
    }


@router.post("/{plan_id}/run")
async def run(plan_id: int, background: BackgroundTasks, db: AsyncSession = Depends(get_db)):
    """Ejecuta todas las pruebas del plan, en orden y en segundo plano."""
    plan = (await db.execute(select(Plan).where(Plan.id == plan_id))).scalar_one_or_none()
    if not plan:
        raise HTTPException(status_code=404, detail="Plan no encontrado")
    if plan.status == "running":
        raise HTTPException(status_code=409, detail="El plan ya se esta ejecutando")
    background.add_task(run_plan, plan_id)
    return {"message": "Ejecucion iniciada", "plan_id": plan_id}


@router.post("/{plan_id}/autopilot", status_code=202)
async def autopilot(plan_id: int, background: BackgroundTasks, db: AsyncSession = Depends(get_db)):
    """Modo autónomo: ejecuta todo el plan y repara con IA cada prueba que falle."""
    plan = (await db.execute(select(Plan).where(Plan.id == plan_id))).scalar_one_or_none()
    if not plan:
        raise HTTPException(status_code=404, detail="Plan no encontrado")
    if plan.status == "running":
        raise HTTPException(status_code=409, detail="El plan ya se esta ejecutando")
    if not get_claude_service().available():
        raise HTTPException(status_code=400,
                            detail="La IA no esta configurada: abre Ajustes (icono de engranaje) "
                                   "y guarda un inference endpoint o una clave de Anthropic")
    if not autopilot_service.try_acquire(plan_id):
        raise HTTPException(status_code=409, detail="El autopilot ya esta en marcha para este plan")
    background.add_task(autopilot_service.run_autopilot, plan_id)
    return {"message": "Autopilot iniciado", "plan_id": plan_id}


@router.post("/{plan_id}/stop", status_code=202)
async def stop_plan(plan_id: int, db: AsyncSession = Depends(get_db)):
    """Emergency stop global: mata el proceso vivo del artefacto (árbol completo)
    y para el siguiente. También cubre el perfil Objetivo y los bucles de reparación."""
    plan = (await db.execute(select(Plan).where(Plan.id == plan_id))).scalar_one_or_none()
    if not plan:
        raise HTTPException(status_code=404, detail="Plan no encontrado")
    era_running = plan.status == "running"
    killed = await request_stop(plan_id)
    if plan_id in getattr(objective_service, "_active", set()):
        objective_service.request_stop(plan_id)
    return {"message": "Emergency stop solicitado", "plan_id": plan_id,
            "running_before": era_running, "process_killed": killed}


@router.get("/{plan_id}/exploit-plan")
async def get_exploit_plan(plan_id: int, db: AsyncSession = Depends(get_db)):
    """Progreso/disponibilidad del plan de explotación del plan ya ejecutado."""
    import json as _json
    path = settings.RESULTS_DIR / f"plan_{plan_id}" / "plan_explotacion.json"
    if not path.exists():
        return {"status": "none"}
    try:
        progress = _json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        raise HTTPException(500, detail="No se pudo leer el progreso del plan de explotación")
    if progress.get("status") == "done":
        progress["markdown_url"] = f"/results/plan_{plan_id}/plan_explotacion.md"
        try:
            progress["markdown"] = (path.parent / "plan_explotacion.md").read_text(encoding="utf-8")
        except OSError:
            progress["markdown"] = ""
    return progress


@router.post("/{plan_id}/exploit-plan", status_code=202)
async def create_exploit_plan(plan_id: int, background: BackgroundTasks,
                              db: AsyncSession = Depends(get_db)):
    """La IA analiza cada artefacto y elabora el plan de explotación (fallback local)."""
    from app.services import exploit_plan_service
    plan = (await db.execute(select(Plan).where(Plan.id == plan_id))).scalar_one_or_none()
    if not plan:
        raise HTTPException(404, "Plan no encontrado")
    if plan.status == "running":
        raise HTTPException(409, "El plan se está ejecutando: espera o usa emergency stop primero")
    background.add_task(exploit_plan_service.generate, plan_id, False)
    return {"message": "La IA está elaborando el plan de explotación",
            "plan_id": plan_id, "status": "running"}


# ------------------------------------------------------ perfil Objetivo (IA al mando)

@router.put("/{plan_id}/objective")
async def update_objective(plan_id: int, req: ObjectiveUpdate,
                           db: AsyncSession = Depends(get_db)):
    """Edita objetivo y/o RoE (solo con el bucle parado)."""
    plan = (await db.execute(select(Plan).where(Plan.id == plan_id))).scalar_one_or_none()
    if not plan:
        raise HTTPException(status_code=404, detail="Plan no encontrado")
    if plan.status == "running":
        raise HTTPException(status_code=409, detail="El plan se esta ejecutando")
    if req.objective is not None:
        plan.objective = req.objective.strip() or None
    if req.roe is not None:
        plan.roe = objective_service.normalize_roe(req.roe)
        if not objective_service.roe_is_usable(plan.roe):
            raise HTTPException(status_code=422, detail="el RoE necesita al menos un host en el alcance")
    await db.commit()
    return {"message": "Objetivo actualizado", "objective": plan.objective, "roe": plan.roe}


@router.post("/{plan_id}/objective", status_code=202)
async def start_objective(plan_id: int, background: BackgroundTasks,
                          db: AsyncSession = Depends(get_db)):
    """Perfil Objetivo: la IA decide y ejecuta accion a accion hasta el objetivo.
    Los niveles marcados como 'preguntar' esperan aprobacion humana (sin respuesta = denegada)."""
    plan = (await db.execute(select(Plan).where(Plan.id == plan_id))).scalar_one_or_none()
    if not plan:
        raise HTTPException(status_code=404, detail="Plan no encontrado")
    if plan.status == "running":
        raise HTTPException(status_code=409, detail="El plan ya se esta ejecutando")
    if not get_claude_service().available():
        raise HTTPException(status_code=400,
                            detail="La IA no esta configurada: abre Ajustes (icono de engranaje) "
                                   "y guarda un inference endpoint o una clave de Anthropic")
    if not (plan.objective or "").strip():
        raise HTTPException(status_code=422, detail="este plan no tiene objetivo definido")
    roe = objective_service.normalize_roe(plan.roe)
    if not objective_service.roe_is_usable(roe):
        raise HTTPException(status_code=422,
                            detail="define el alcance en el RoE antes de lanzar el objetivo")
    plan.roe = roe
    await db.commit()
    if not objective_service.try_acquire(plan_id):
        raise HTTPException(status_code=409, detail="El objetivo ya esta en marcha para este plan")
    background.add_task(objective_service.run_objective, plan_id)
    return {"message": "Objetivo iniciado", "plan_id": plan_id}


@router.get("/{plan_id}/objective")
async def objective_state(plan_id: int, db: AsyncSession = Depends(get_db)):
    """Estado del bucle: progreso + propuesta pendiente de aprobacion + senal de parada."""
    plan = (await db.execute(select(Plan).where(Plan.id == plan_id))).scalar_one_or_none()
    if not plan:
        raise HTTPException(status_code=404, detail="Plan no encontrado")
    status = objective_service.read_status(plan_id)
    pending = objective_service._read_json(
        objective_service._results_dir(plan_id) / objective_service.PENDING_FILE)
    if pending and pending.get("status") != "pending":
        pending = None
    return {"objective": plan.objective or "", "roe": plan.roe,
            "status": status, "pending": pending,
            "stop_requested": objective_service.stop_requested(plan_id)}


@router.post("/{plan_id}/objective/approval")
async def objective_approval(plan_id: int, req: ApprovalRequest):
    """Contesta la propuesta pendiente: approve | approve_tier | deny."""
    ok, msg = objective_service.answer_approval(plan_id, req.decision)
    if not ok:
        raise HTTPException(status_code=409, detail=msg)
    return {"message": msg}


@router.post("/{plan_id}/objective/stop")
async def objective_stop(plan_id: int):
    """Kill switch: para el bucle en cuanto acabe la accion en curso."""
    objective_service.request_stop(plan_id)
    return {"message": "Parada solicitada"}


@router.get("/{plan_id}/objective/audit")
async def objective_audit(plan_id: int, limit: int = 200):
    """Hilo de auditoria: cada decision/accion con su resultado (es el informe)."""
    path = objective_service._results_dir(plan_id) / objective_service.AUDIT_FILE
    import json as _json
    entries = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()[-max(1, min(limit, 1000)):]
        for line in lines:
            try:
                entries.append(_json.loads(line))
            except ValueError:
                continue
    except OSError:
        pass
    return {"entries": entries}


@router.post("/{plan_id}/reset")
async def reset(plan_id: int, db: AsyncSession = Depends(get_db)):
    plan = (await db.execute(select(Plan).where(Plan.id == plan_id))).scalar_one_or_none()
    if not plan:
        raise HTTPException(status_code=404, detail="Plan no encontrado")
    if plan.status == "running":
        raise HTTPException(status_code=409, detail="El plan se esta ejecutando")
    await db.execute(sql_update(TestItem).where(TestItem.plan_id == plan_id).values(
        status="pending", output=None, error=None, returncode=None, duration_ms=None,
        results_json=None, diagnosis=None, healing=None))
    plan.status = "draft"
    await db.commit()
    return {"message": "Plan reiniciado", "plan_id": plan_id}


@router.delete("/{plan_id}")
async def delete_plan(plan_id: int, db: AsyncSession = Depends(get_db)):
    plan = (await db.execute(select(Plan).where(Plan.id == plan_id))).scalar_one_or_none()
    if not plan:
        raise HTTPException(status_code=404, detail="Plan no encontrado")
    if plan.status == "running":
        raise HTTPException(status_code=409, detail="El plan se esta ejecutando")
    for d in (settings.ARTIFACTS_DIR / f"plan_{plan_id}", settings.RESULTS_DIR / f"plan_{plan_id}"):
        shutil.rmtree(d, ignore_errors=True)
    await db.execute(sql_delete(CompanionMsg).where(CompanionMsg.plan_id == plan_id))
    await db.execute(sql_delete(TestItem).where(TestItem.plan_id == plan_id))
    await db.execute(sql_delete(Artifact).where(Artifact.plan_id == plan_id))
    await db.execute(sql_delete(Plan).where(Plan.id == plan_id))
    await db.commit()
    return {"message": f"Plan {plan_id} eliminado"}


@router.get("/{plan_id}/report.pdf")
async def report_pdf(plan_id: int, db: AsyncSession = Depends(get_db)):
    """Informe de resultados en PDF (reportlab; funciona sin clave de IA)."""
    from app.services import report_pdf_service
    pdf = await report_pdf_service.build_pdf(db, plan_id)
    return Response(content=pdf, media_type="application/pdf",
                    headers={"Content-Disposition": 'inline; filename="informe_plan_%d.pdf"' % plan_id})