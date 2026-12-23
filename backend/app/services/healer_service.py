"""Healer Service — auto-reparación determinista de pruebas fallidas (estilo Mythos).

Cuando un artefacto o comando falla, este servicio ejecuta el bucle OODA:
 1. OBSERVA:  clasifica el fallo en una categoría conocida (DNS, conexión,
    timeout, código, artefacto ausente, permisos, éxito vacío) con su confianza.
 2. ORIENTA:  ordena los remedios conocidos por confianza.
 3. DECIDE:   registra cada decisión (acción, confianza, razón) en la memoria
    results/plan_X/healing_<test>.json y en tests.healing — auditable, y
    visible en el front.
 4. ACTÚA:    ejecuta el remedio (reintento con jitter, regenerar el artefacto
    desde la plantilla local, regenerar con IA) y reejecuta la prueba.

Funciona 100% sin IA (determinista, como Mythos): la IA es el último recurso
opcional. Si tras todos los remedios sigue fallando, escribe en tests.diagnosis
la causa y el SIGUIENTE PASO concreto, para que el usuario nunca se quede
sin saber qué hacer.

Regla de oro: nunca se falsea un éxito — solo cuenta lo que realmente pasó."""
import asyncio
import logging
import os
import random
import re
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

from sqlalchemy import select

from app.config import settings
from app.models.database import Plan, TestItem, AsyncSessionLocal
from app.services import executor_service  # binding tardío: evita el ciclo de imports
from app.services.artifact_templates import TEMPLATE_BODIES
from app.services.artifact_service import create_artifact
from app.services.claude_service import get_claude_service


def _persist(path, data):
    """Escritura atómica de la memoria (importa tarde: ciclo executor↔healer↔autofix)."""
    from app.services.autofix_service import _save_progress
    _save_progress(path, data)

logger = logging.getLogger(__name__)

MAX_ACTIONS = 3           # acciones automáticas por prueba
RETRY_PAUSE = (2.0, 4.0)  # jitter entre reintento (seg) — patrón no maquinal

_active = set()  # test ids con healing en curso (evita duplicados)


def try_acquire(test_id: int) -> bool:
    if test_id in _active:
        return False
    _active.add(test_id)
    return True


def release(test_id: int):
    _active.discard(test_id)


# --- 1. OBSERVAR: clasificación del fallo --------------------------------------

CATEGORIES = {
    # categoria: (confianza, causa legible, siguiente paso sin IA)
    "dns": (0.75, "El objetivo no resolvió por DNS",
            "Comprueba que el dominio existe y responde: nslookup {target} (o usa la IP directa)"),
    "connect": (0.65, "Conexión rechazada o sin ruta: el objetivo no respondió",
            "Verifica que el puerto está abierto y el servicio arriba (prueba https://{target} en el navegador)"),
    "timeout": (0.6, "La prueba agotó su tiempo",
            "Si el objetivo es lento, sube TEST_TIMEOUT en el backend o ejecuta la prueba a mano"),
    "artifact_missing": (0.95, "El artefacto no está en disco o ya no existe",
            "Se regenera desde la plantilla automáticamente"),
    "syntax": (0.8, "Error de código dentro del artefacto (excepción de Python)",
            "Si fue generado por IA, reparar con IA; los de plantilla nunca deberían dar esto"),
    "permission": (0.5, "Permiso denegado durante la ejecución",
            "Revisa que la carpeta results/ del plan sea escribible por el usuario de la app"),
    "empty": (0.7, "Exit 0 pero sin resultados: éxito vacío",
            "Se regenera desde la plantilla automáticamente"),
    "unknown": (0.3, "Fallo sin patrón conocido",
            "Revisa la salida y el error; usa Reparar con IA si está disponible"),
}

_PATTERNS = [
    ("artifact_missing", ("no esta en disco", "ya no existe")),
    ("timeout", ("timeout: la prueba",)),
    ("syntax", ("syntaxerror", "traceback (most recent call last)", "modulenotfounderror",
                "importerror", "attributeerror", "nameerror", "keyerror", "indexerror",
                "typeerror", "jsondecodeerror")),
    ("permission", ("permissionerror", "access denied", "acceso denegado", "winerror 5")),
    ("dns", ("getaddrinfo", "name or service not known", "temporary failure in name resolution",
             "11001", "nxdomain")),
    ("connect", ("connectionrefused", "connection refused", "10061", "connectionreset",
                 "timed out", "no route", "10060", "unreach")),
]


def _classify(test: TestItem) -> str:
    blob = f"{test.error or ''}\n{test.output or ''}".lower()
    for categoria, patrones in _PATTERNS:
        if any(p in blob for p in patrones):
            return categoria
    if test.returncode == 0 and not test.results_json:
        return "empty"
    return "unknown"


# --- 3-4. DECIDIR + ACTUAR: remedios -------------------------------------------

async def _remedio_reintento(db, test, plan, memoria):
    """Los fallos de red/DNS/timeout suelen ser transitorios: 1 reintento con jitter."""
    await asyncio.sleep(RETRY_PAUSE[0] + random.random() * (RETRY_PAUSE[1] - RETRY_PAUSE[0]))
    return True


async def _remedio_regenerar(db, test, plan, memoria, con_ia: bool = False):
    """Recrea el artefacto: plantilla local (sin IA) o IA como último recurso."""
    if not test.artifact_type:
        return False
    if not con_ia and test.artifact_type not in TEMPLATE_BODIES:
        return False  # tipo desconocido: sin plantilla local, necesita IA
    try:
        artifact = await create_artifact(db, plan, test, test.artifact_type, force_ai=con_ia)
    except Exception as exc:
        logger.warning("Regeneración (%s) del artefacto %s falló: %s",
                       "IA" if con_ia else "plantilla", test.artifact_type, exc)
        return False
    if not artifact:
        return False
    test.artifact_id = artifact.id
    test.artifact_type = artifact.artifact_type
    await db.commit()
    memoria["nuevo_artefacto"] = artifact.id
    return True


def _candidatos(test, categoria: str):
    """Remedios ordenados por confianza, según la categoría diagnosticada.

    Nunca se inventan: cada uno tiene una razón conocida (la rationale) y solo se
    eligen los aplicables al tipo de prueba y a la categoría del fallo."""
    ia = get_claude_service().available()
    known = bool(test.artifact_type) and test.artifact_type in TEMPLATE_BODIES
    out = []
    if known:
        # la plantilla es determinista: más fiable que un artefacto dañado
        out.append(("regenerar_plantilla", 0.85 if categoria in
                    ("artifact_missing", "syntax", "empty") else 0.6,
                    "Regenero el artefacto desde la plantilla local (determinista, sin IA)"))
    if categoria in ("dns", "connect", "timeout", "permission", "unknown"):
        conf = 0.65 if categoria in ("dns", "connect") else 0.4
        out.append(("reintento", conf, "Reintento con jitter: los fallos de red suelen ser transitorios"))
    if not known and test.artifact_type:
        out.append(("regenerar_ia", 0.6, "Tipo sin plantilla local: regenero el código con IA"))
    out.sort(key=lambda x: -x[1])
    return out[:MAX_ACTIONS]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


async def heal(db, test, plan, mem_path=None, chain_ai: bool = False) -> dict:
    """Bucle OODA sobre una prueba fallida. Nunca falsea: cuenta lo que pasa.

    Devuelve la memoria; también queda en test.healing, en test.diagnosis (texto
    humano: causa + acciones + siguiente paso) y, si mem_path, en
    results/plan_X/healing_<test>.json (auditable, servida por /results).

    chain_ai: si tras los remedios sigue fallando y hay IA, marca el resultado
    "escalated_ai" para que el llamador lance la reparación con IA."""
    results_dir = settings.RESULTS_DIR / f"plan_{plan.id}"
    if mem_path is None:
        mem_path = results_dir / f"healing_{test.id}.json"
    results_dir.mkdir(parents=True, exist_ok=True)

    categoria = _classify(test)
    conf, causa, _sig = CATEGORIES.get(categoria, CATEGORIES["unknown"])
    # pistas por herramienta: el diagnóstico dice algo útil, no genérico
    herramienta = (test.tool or "").strip().lower()
    pistas = {
        "nmap": "Nmap/Npcap: ¿instalados? En Windows la interfaz no se llama 'eth0' (usa el nombre de tu tarjeta)",
        "curl": "curl.exe: comprueba que existe (Windows 10+ lo trae) y que la URL/puerto responde",
    }
    if categoria in ("unknown", "connect", "timeout") and herramienta in pistas:
        causa = f"{causa}. Pista ({herramienta}): {pistas[herramienta]}"
        conf = max(conf, 0.5)
    memoria = {
        "test_id": test.id, "plan_id": plan.id, "target": plan.target,
        "title": test.title, "started": _now(), "status": "running",
        "categoria": categoria, "confianza": conf, "causa": causa,
        "decisiones": [], "resultado": None, "message": "",
    }
    memoria["decisiones"].append({
        "t": _now(), "accion": "diagnostico", "confianza": round(conf, 2),
        "rationale": f"Fallo clasificado como '{categoria}': {causa}", "resultado": None})

    def save():
        test.healing = memoria
        _persist(mem_path, memoria)

    save()
    await db.commit()

    acciones = 0
    for accion, confianza, rationale in _candidatos(test, categoria):
        if test.status == "pass":
            break
        if executor_service.stop_requested(plan.id):
            memoria["decisiones"].append({
                "t": _now(), "accion": "stop", "confianza": 1.0,
                "rationale": "Parada de emergencia solicitada por el operador", "resultado": None})
            break
        acciones += 1
        memoria["decisiones"].append({
            "t": _now(), "accion": accion, "confianza": round(confianza, 2),
            "rationale": rationale, "resultado": "en curso"})
        save()
        if accion == "reintento":
            aplicado = await _remedio_reintento(db, test, plan, memoria)
        elif accion == "regenerar_plantilla":
            aplicado = await _remedio_regenerar(db, test, plan, memoria, con_ia=False)
        elif accion == "regenerar_ia":
            aplicado = await _remedio_regenerar(db, test, plan, memoria, con_ia=True)
        else:
            aplicado = False
        if not aplicado:
            memoria["decisiones"][-1]["resultado"] = "no aplicable"
            continue
        # ACTUAR: reejecutar la prueba (la salida real, sin trucos)
        await executor_service.execute_test(test, plan, db)
        memoria["decisiones"][-1]["resultado"] = (
            f"status={test.status} rc={test.returncode}; error={(test.error or '')[:200]}")
        memoria["finished"] = _now()
        save()
        await db.commit()
        if test.status == "pass":
            memoria["status"] = "healed"
            memoria["resultado"] = "healed"
            memoria["message"] = f"Reparada automaticamente ({accion}; {acciones} accion(es))"
            break

    if memoria["status"] == "running":
        for d in memoria["decisiones"]:
            if d.get("resultado") == "en curso":
                d["resultado"] = "no aplicable"
        if test.status == "pass":
            memoria["status"] = "healed"
            memoria["resultado"] = "healed"
            memoria["message"] = "Reparada automaticamente"
        elif executor_service.stop_requested(plan.id):
            memoria["status"] = "stopped"
            memoria["resultado"] = "stopped"
            memoria["message"] = "Detenida por el operador; puedes continuarla después"
        elif chain_ai and get_claude_service().available():
            memoria["status"] = "escalated_ai"
            memoria["resultado"] = "escalated_ai"
            memoria["message"] = "Los remedios deterministas no bastaron: escalo a reparacion con IA"
        else:
            memoria["status"] = "failed"
            memoria["resultado"] = "failed"
            memoria["message"] = "Los remedios automaticos no bastaron"

    memoria["finished"] = _now()
    memoria["message"] = memoria.get("message") or ""
    test.diagnosis = _final_diagnosis(test, plan, memoria, chain_ai)
    memoria["finished"] = _now()
    save()
    await db.commit()
    logger.info("Healing test %s (%s): %s", test.id, categoria, memoria["message"])
    return memoria


def _final_diagnosis(test: TestItem, plan: Plan, memoria: dict, chain_ai: bool) -> str:
    """Texto humano: causa + acciones + resultado + siguiente paso.

    Es la respuesta a la pregunta "¿qué hago ahora que falla?": si se reparó,
    nada; si no, el motivo y la acción concreta."""
    resultado = memoria.get("resultado")
    pasos = [f"{i}. {d['accion']} → {str(d.get('resultado'))[:110]}"
             for i, d in enumerate(memoria["decisiones"], 1) if d["accion"] != "diagnostico"]
    acciones_txt = "\n".join(f"  - {p}" for p in pasos) if pasos else \
        "  (no había remedios automáticos aplicables para este tipo de fallo)"
    lineas = [f"CAUSA: {memoria.get('causa')} (categoría: {memoria.get('categoria')}, "
              f"confianza: {memoria.get('confianza')})",
              "ACCIONES AUTOMÁTICAS:", acciones_txt]
    if resultado == "healed":
        lineas.append("RESULTADO: ✓ REPARADA AUTOMÁTICAMENTE — no tienes que hacer nada. "
                      "La salida actual es real (verla abajo).")
    elif resultado == "stopped":
        lineas.append("RESULTADO: ⏹ DETENIDA por el operador (emergency stop). "
                      "El proceso del artefacto se cerró; para continuarla, pulsa ▶ o ⚡ "
                      "cuando quieras. El stop no altera el objetivo.")
    elif resultado == "escalated_ai":
        lineas.append("RESULTADO: los remedios automáticos no bastaron; he escalado a la "
                      "reparación con IA (sigue la prueba: la IA reescribe y reejecuta).")
    else:
        lineas.append(f"RESULTADO: sigue FALLANDO tras {len(pasos) or 0} acción(es) automática(s).")
        _conf, _causa, siguiente = CATEGORIES.get(memoria.get("categoria"), CATEGORIES["unknown"])
        if not get_claude_service().available():
            lineas.append(f"SIGUIENTE PASO: {siguiente.replace('{target}', plan.target or 'el objetivo')} · "
                          "Con IA configurada (Ajustes) también puedes usar «Reparar con IA».")
        elif chain_ai:
            lineas.append("SIGUIENTE PASO: la reparación con IA se lanzará ahora automáticamente.")
        else:
            lineas.append("SIGUIENTE PASO: pulsa «Reparar con IA» en la ficha de la prueba: "
                          "la IA reescribirá el código con el error real y la reejecutará (máx. 3).")
    if test.error:
        lineas.append(f"Detalle: {(test.error or '')[:280]}")
    return "\n".join(lineas)


async def run_heal(test_id: int):
    """Auto-reparación bajo demanda (POST /api/tests/{id}/heal, 202 en 2.º plano).

    Bucle determinista primero; si sigue fallando y hay IA, encadena la
    reparación IA (repair_loop) — un solo clic resuelve todo lo resoluble."""
    try:
        async with AsyncSessionLocal() as db:
            test = (await db.execute(
                select(TestItem).where(TestItem.id == test_id))).scalar_one_or_none()
            if not test:
                return
            plan = (await db.execute(
                select(Plan).where(Plan.id == test.plan_id))).scalar_one()
            results_dir = settings.RESULTS_DIR / f"plan_{plan.id}"
            results_dir.mkdir(parents=True, exist_ok=True)
            mem_path = results_dir / f"healing_{test_id}.json"

            prev = plan.status if plan.status != "running" else "draft"
            plan.status = "running"
            await db.commit()
            try:
                memoria = await heal(db, test, plan, mem_path, chain_ai=True)
                if memoria.get("resultado") == "escalated_ai":
                    from app.services.autofix_service import repair_loop
                    await repair_loop(db, test, plan, results_dir / f"autofix_{test_id}.json")
                    memoria["post_ia"] = {"status": test.status, "returncode": test.returncode}
                    if test.status == "pass":
                        memoria["resultado"] = "healed"
                        memoria["message"] = "Reparada por la IA tras agotar los remedios deterministas"
                        test.diagnosis = (test.diagnosis or "") + \
                            "\nREPARADA POR LA IA: pasa tras la reparación (ver sus intentos en la prueba)."
                    else:
                        test.diagnosis = (test.diagnosis or "") + \
                            ("\nLa IA tampoco logró repararla: puede ser un fallo del entorno o del "
                             "objetivo. Revisa la salida; también puedes editar el comando a mano.")
                    test.healing = memoria
                    memoria["status"] = "done"  # (la cadena IA terminó: estado final)
                    _persist(mem_path, memoria)
                    await db.commit()
            finally:
                plan.status = prev if prev != "running" else "draft"
                await db.commit()
            logger.info("Healing del test %s: %s", test_id, memoria.get("message"))
    except Exception:
        logger.exception("Healing de la prueba %s falló", test_id)
    finally:
        release(test_id)
