"""Objective Service — perfil "Objetivo": la IA toma el mando hasta el objetivo.

La IA propone UNA accion cada vez; antes de ejecutarla este codigo comprueba,
de forma independiente al modelo:
  1. que el destino REAL esta en el alcance declarado   (scope_guard)
  2. que el nivel de accion esta permitido / aprobado    (gate humano)
  3. que no es irreversible ni degrada el objetivo       (destructive check)
  4. que el presupuesto de sigilo lo permite             (stealth_budget)

Parada dura automatica si detecta alcance violado, firma de honeypot o
degradacion del target. Todo queda en un hilo de auditoria (JSONL).

El gate humano: los niveles marcados como "preguntar" escriben su propuesta en
approval_pending.json y ESPERAN respuesta del front. Sin respuesta a tiempo,
se DENIEGA (falla cerrado).
"""
import asyncio
import json
import logging
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

from sqlalchemy import select

from app.config import settings
from app.models.database import Plan, TestItem, AsyncSessionLocal
from app.services import scope_guard
from app.services.claude_service import get_claude_service
from app.services.executor_service import execute_test
from app.services.stealth_budget import budget_from_roe

logger = logging.getLogger(__name__)

PHASE_OBJECTIVE = 90
MAX_OBJECTIVE_ACTIONS = 25        # techo de iteraciones del bucle
MAX_CONSEC_FAILURES = 3           # N fallos seguidos -> parada
APPROVAL_TIMEOUT_S = 300          # sin respuesta -> DENEGADO
APPROVAL_POLL_S = 1.0
SLEEP_SLICE_S = 0.5               # granularidad para poder pararse rapido
MAX_COMMAND_LEN = 900

TIER_LABELS = {
    0: "0 · Pasivo (sin contacto con el target)",
    1: "1 · Recon activo (bajo impacto)",
    2: "2 · Explotacion (prueba de concepto verificada)",
    3: "3 · Post-explotacion (lectura, movimiento, credenciales)",
    4: "4 · Destructivo / persistencia (irreversible)",
}
AUTO_APPROVE_DEFAULT = (0, 1)     # unicos niveles auto-aprobados por defecto
ALWAYS_ASK_TIER = 4               # el 4 nunca se auto-aprueba

STOP_FILE = "objective_stop"
STATUS_FILE = "objective_status.json"
AUDIT_FILE = "objective_audit.jsonl"
PENDING_FILE = "approval_pending.json"
ANSWER_FILE = "approval_answer.json"

# acciones que la IA puede proponer
ACTIONS = {"command", "objective_reached", "stop", "wait"}

# firmas de bote de miel / alta-interaccion: parada dura al verlas
HONEYPOT_MARKERS = (
    "canarytoken", "canary token", "honeypot", "t-pot", "tpot", "cowrie", "kippo",
    "conpot", "shield", "suricata-eve", "mhnx", "thinkst", "cortex iso",
)
# firmas de que estamos degradando el servicio objetivo: parada dura
DEGRADATION_MARKERS = (
    "no route to host", "destination host unreachable", "general failure",
    "server is not configured to listen", "connection refused by administrator",
)
# comandos irreversibles / que alteran la seguridad del objetivo: requieren nivel 4
DESTRUCTIVE_PATTERNS = (
    (r"\b(del|erase|rd|rmdir)\b[\s\S]*?(/s|/q|/f)", "borrado de ficheros"),
    (r"\brm\s+-[a-z]*[rf]", "borrado recursivo"),
    (r"\b(format|diskpart|cleanmgr)\b", "formateo/particionado"),
    (r"\bdd\s+if=", "voluten de disco"),
    (r"\b(shutdown|tpsshutdown|logoff)\b", "parada del equipo"),
    (r"vssadmin\s+(delete|shadowcopy)", "borrado de shadow copies"),
    (r"wevtutil\s+(cl|cls)", "vaciado de logs"),
    (r"\bcipher\s+/w", "borrado seguro de espacio"),
    (r"\bnet\s+user\s+\S+(\s+\S+)?\s+/add", "creacion de usuarios"),
    (r"\bnet\s+localgroup\b[\s\S]*?/add", "modificacion de grupos locales"),
    (r"\b(useradd|adduser|passwd|samba-tool\s+user)\b", "gestion de cuentas"),
    (r"\b(schtasks\s+/create|crontab\s+-)", "persistencia en tareas"),
    (r"\bsc(\.exe)?\s+(create|config|delete)", "servicios"),
    (r"\bnew-service\b|\bset-mppreference\b|\badd-mplexclusion\b|\bamsiprot",
     "desactivar seguridad del equipo"),
    (r"\\currentversion\\(run|runonce|runonceex)", "persistencia en registro"),
    (r"image file execution options", "persistencia en registro (IFEO)"),
    (r"\b(iptables|nft|ufw|set-netfirewallprofile)\b", "cambio de firewall"),
    (r"\bgpoupdate|\bNew-GPO|\bSet-GPRegistryValue", "modificacion de GPO"),
)


def _now_iso():
    return datetime.now(timezone.utc).isoformat()


def normalize_roe(raw):
    """RoE completo con defectos seguros (lo no indicado queda restringido)."""
    raw = raw or {}
    tiers_raw = raw.get("tiers_auto") or {}
    st = raw.get("stealth") or {}

    def _tier(i):
        val = tiers_raw.get(str(i), tiers_raw.get(i, i in AUTO_APPROVE_DEFAULT))
        return bool(val) and i != ALWAYS_ASK_TIER

    try:
        timeout = int(raw.get("approval_timeout_s") or APPROVAL_TIMEOUT_S)
    except (TypeError, ValueError):
        timeout = APPROVAL_TIMEOUT_S
    return {
        "scope_hosts": [str(h).strip() for h in (raw.get("scope_hosts") or []) if str(h).strip()],
        "tiers_auto": {str(i): _tier(i) for i in range(5)},
        "tier4_allowed": bool(raw.get("tier4_allowed", False)),
        "stealth": {
            "conn_per_min": st.get("conn_per_min"),
            "min_gap_s": st.get("min_gap_s"),
            "window_start": st.get("window_start") or "",
            "window_end": st.get("window_end") or "",
        },
        "approval_timeout_s": min(max(timeout, 15), 3600),
    }


def roe_is_usable(roe):
    return bool(roe and roe.get("scope_hosts"))


def scope_text(roe):
    return ", ".join((roe or {}).get("scope_hosts") or []) or "(vacio)"


# ---------------------------------------------------------------- ficheros / helpers

def _results_dir(plan_id):
    d = settings.RESULTS_DIR / f"plan_{plan_id}"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _write_json(path, data):
    """Escritura atonica: el front nunca lee JSON a medias."""
    try:
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        try:
            path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            logger.warning("No se pudo escribir %s", path)


def _read_json(path):
    try:
        if Path(path).exists():
            return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return None


def _remove(path):
    try:
        Path(path).unlink()
    except OSError:
        pass


def audit_append(plan_id, entry):
    """Hilo de auditoria: una linea JSON por accion/decision (es el informe)."""
    entry = dict(entry)
    entry.setdefault("ts", _now_iso())
    try:
        with open(_results_dir(plan_id) / AUDIT_FILE, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        logger.warning("No se pudo escribir la auditoria del plan %s", plan_id)


# ------------------------------------------------------- guardas deterministas (codigo)

def destructive_reason(command):
    """Motivo si el comando es irreversible/altera la seguridad del objetivo; '' si no."""
    low = (command or "").lower()
    for pattern, why in DESTRUCTIVE_PATTERNS:
        if re.search(pattern, low):
            return why
    return ""


def _marker_hit(text, markers):
    low = (text or "").lower()
    return next((m for m in markers if m in low), "")


# ------------------------------------------------------------------- prompt a la IA

PROMPT = """Eres el motor de decision de un test de intrusion AUTORIZADO dentro de un \
sobre de reglas de enfrentamiento (RoE) cerrado. Tu trabajo: proponer la PROXIMA unica \
accion que mas acerque al objetivo, respetando el sobre.

# OBJETIVO DEL TEST
{objective}

# ALCANCE PERMITIDO (validado en codigo; si lo incumples, se para todo)
{scope}
Target principal: {target}

# REGLAS DE ENFRENTAMIENTO
{roe_block}

# PRESUPUESTO DE SIQELO (lo aplica el codigo, no puedes saltartelo)
{budget_block}

# HISTORIAL (acciones ya ejecutadas y su resultado real)
{trail}

# ULTIMO RESULTADO DETALLADO
{last_block}

# QUE DECIDIR
- Una sola accion. Prioriza la que de mas informacion accionable hacia el objetivo
  con el menor ruido y menor impacto.
- Nivel 0-1: reconocimiento. Nivel 2: explotar SOLO vulnerabilidades verificadas en
  resultados anteriores. Nivel 3: lectura/movimiento/credenciales sobre lo ya obtenido.
- Nada de desplegar binarios propios ni herramientas nuevas: usa lo que hay en el equipo
  (python, curl.exe, nslookup, ping, powershell) y artefactos ya presentes en el plan.
- Conexiones salientes, cifradas cuando sea posible, sin ráfagas.
- NO finjas el objetivo conseguido: `objective_reached` exige citar la evidencia
  concreta que aparece en un resultado REAL de arriba. Si no la hay, no lo declares.
- Si ya no queda nada util que hacer, o necesitas una decision humana que excede el RoE,
  usa `stop` con el motivo.

Responde SOLAMENTE con un objeto JSON, sin texto alrededor, con esta forma exacta:

{{"action": "command | objective_reached | stop | wait",
  "tier": 0,
  "target": "host exacto que vas a tocar",
  "command": "comando de una sola linea para cmd.exe de Windows (solo si action=command); usa {{target}} donde el target",
  "thought": "que buscas y por que, en 1-2 frases",
  "tactic": "TA0043",
  "technique": "T1590.002",
  "stealth_note": "por que esto pasa desapercibido",
  "impact": "low | medium | high",
  "seconds": 60,
  "reason": "motivo (action=stop)",
  "evidence": "cita textual de la evidencia (solo action=objective_reached)"}}
"""


def _roe_block(plan, roe):
    lines = []
    for i in range(5):
        if i == ALWAYS_ASK_TIER and not roe["tier4_allowed"]:
            state = "PROHIBIDO (bloqueado en el perfil)"
        elif roe["tiers_auto"][str(i)]:
            state = "auto-aprobado"
        else:
            state = "requiere aprobacion humana"
        lines.append("  - %s -> %s" % (TIER_LABELS[i], state))
    lines.append("  - duracion maxima de espera de una aprobacion: %d s "
                 "(sin respuesta = DENEGADA)" % roe["approval_timeout_s"])
    lines.append("  - total de acciones de este bucle: maximo %d" % MAX_OBJECTIVE_ACTIONS)
    lines.append("  - el nivel 4 pide SIEMPRE aprobacion humana, aunque este permitido")
    return "\n".join(lines)


def _trail_block(trail):
    if not trail:
        return "(ninguna accion todavia)"
    out = []
    for row in trail[-10:]:
        out.append("  #%s [%s] T%s %s -> %s%s" % (
            row.get("iter"), row.get("decision", ""), row.get("tier"),
            (row.get("command") or row.get("action") or "")[:120],
            row.get("status") or row.get("decision"),
            (" | " + row["note"]) if row.get("note") else ""))
    return "\n".join(out)


# ------------------------------------------------------------------ parseo de la IA

_JSON_BLOCK_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL | re.IGNORECASE)


def parse_proposal(reply):
    """Devuelve (propuesta_normalizada, '') o (None, motivo). Rechaza cualquier cosa rara."""
    blob = reply or ""
    match = _JSON_BLOCK_RE.search(blob)
    raw = match.group(1) if match else None
    if raw is None:
        start, end = blob.find("{"), blob.rfind("}")
        raw = blob[start:end + 1] if 0 <= start < end else None
    if raw is None:
        return None, "respuesta sin JSON"
    try:
        data = json.loads(raw)
    except ValueError:
        return None, "JSON no valido"
    if not isinstance(data, dict):
        return None, "respuesta no es un objeto"

    action = str(data.get("action") or "").strip().lower()
    if action not in ACTIONS:
        return None, "accion desconocida: %s" % (action or "(vacia)")

    try:
        tier = int(data.get("tier", 0))
    except (TypeError, ValueError):
        return None, "nivel no valido"
    if not 0 <= tier <= 4:
        return None, "nivel fuera de rango: %s" % tier

    command = str(data.get("command") or "").strip()
    if "\n" in command:
        command = command.split("\n")[0].strip()
    if len(command) > MAX_COMMAND_LEN:
        return None, "comando demasiado largo"

    out = {
        "action": action,
        "tier": tier,
        "target": scope_guard.normalize_host(data.get("target")),
        "command": command,
        "thought": str(data.get("thought") or "")[:600],
        "tactic": str(data.get("tactic") or "")[:20],
        "technique": str(data.get("technique") or "")[:20],
        "stealth_note": str(data.get("stealth_note") or "")[:400],
        "impact": (str(data.get("impact") or "").strip().lower() or "low")[:10],
        "reason": str(data.get("reason") or "")[:600],
        "evidence": str(data.get("evidence") or "")[:1200],
    }
    try:
        out["seconds"] = min(max(int(data.get("seconds") or 0), 0), 900)
    except (TypeError, ValueError):
        out["seconds"] = 0

    if action == "command":
        if not out["command"]:
            return None, "action=command sin comando"
        if not out["target"]:
            return None, "action=command sin target declarado"
    if action == "objective_reached" and not out["evidence"].strip():
        return None, "objective_reached sin evidencia citada"
    return out, ""


# -------------------------------------------------------------------- gate humano

def _pending_view(proposal, requested_at, timeout_s):
    """Lo que ve el usuario en la tarjeta de aprobacion."""
    return {
        "status": "pending",
        "requested_at": requested_at,
        "timeout_s": timeout_s,
        "expires_at_epoch": round(time.time() + timeout_s, 1),
        "tier": proposal["tier"],
        "tier_label": TIER_LABELS[proposal["tier"]],
        "target": proposal["target"],
        "command": proposal["command"],
        "thought": proposal["thought"],
        "tactic": proposal["tactic"],
        "technique": proposal["technique"],
        "stealth_note": proposal["stealth_note"],
        "impact": proposal["impact"],
    }


async def wait_for_approval(plan_id, proposal, timeout_s, stopped):
    """Publica la propuesta y espera respuesta del front.
    Devuelve (aprobada, decision, motivo). Sin respuesta a tiempo -> DENEGADA."""
    directory = _results_dir(plan_id)
    pending_path, answer_path = directory / PENDING_FILE, directory / ANSWER_FILE
    requested_at = _now_iso()
    _write_json(pending_path, _pending_view(proposal, requested_at, timeout_s))
    decision, motivo = False, "sin respuesta: denegado por tiempo limite"
    deadline = time.time() + timeout_s
    try:
        while time.time() < deadline:
            if stopped():
                decision, motivo = False, "detenido por el usuario"
                break
            answer = _read_json(answer_path)
            if answer and answer.get("for") == requested_at:
                _remove(answer_path)
                decision_name = str(answer.get("decision") or "").strip().lower()
                if decision_name in ("approve", "approve_tier"):
                    decision, motivo = True, decision_name
                else:
                    decision, motivo = False, "denegado por el usuario"
                break
            await asyncio.sleep(APPROVAL_POLL_S)
    finally:
        _remove(pending_path)      # ya no hay nada pendiente que mostrar
    return decision, motivo


def answer_approval(plan_id, decision):
    """Lo llama el front: contesta la peticion pendiente (si existe y es la actual)."""
    directory = _results_dir(plan_id)
    pending = _read_json(directory / PENDING_FILE)
    if not pending or pending.get("status") != "pending":
        return False, "no hay ninguna aprobacion pendiente"
    dec = str(decision or "").strip().lower()
    if dec not in ("approve", "approve_tier", "deny"):
        return False, "decision desconocida"
    _write_json(directory / ANSWER_FILE,
                {"decision": dec, "for": pending.get("requested_at"), "answered_at": _now_iso()})
    return True, "respuesta registrada"


# ------------------------------------------------------------------- arranque / parada

_active = set()


def try_acquire(plan_id):
    if plan_id in _active:
        return False
    _active.add(plan_id)
    return True


def release(plan_id):
    _active.discard(plan_id)


def request_stop(plan_id):
    """Kill switch: pide parada en cuanto acabe la accion en curso."""
    (_results_dir(plan_id) / STOP_FILE).write_text(_now_iso(), encoding="utf-8")
    return True


def stop_requested(plan_id):
    return (_results_dir(plan_id) / STOP_FILE).exists()


def clear_stop(plan_id):
    _remove(_results_dir(plan_id) / STOP_FILE)


def read_status(plan_id):
    return _read_json(_results_dir(plan_id) / STATUS_FILE)


async def _sleep_slices(plan_id, seconds):
    """Duerme a trozos para poder parar rapido. True si hay parada pedida."""
    left = max(0.0, float(seconds))
    while left > 0:
        if stop_requested(plan_id):
            return True
        step = min(SLEEP_SLICE_S, left)
        await asyncio.sleep(step)
        left -= step
    return stop_requested(plan_id)


# ------------------------------------------------------------------------ ejecucion

def _next_order(tests):
    return max([t.order for t in tests], default=0) + 1


def _tool_of(command):
    parts = (command or "").strip().lower().split()
    first = parts[0].strip('"\'') if parts else "shell"
    return (first.rsplit("\\", 1)[-1].rsplit("/", 1)[-1] or "shell")[:40]


async def _run_action(db, plan, proposal, order):
    """Cada accion de la IA es un TestItem normal: consola en vivo, salida, informe."""
    thought = (proposal["thought"] or proposal["command"])[:110]
    test = TestItem(
        plan_id=plan.id, phase=PHASE_OBJECTIVE, order=order,
        title="[IA T%d] %s" % (proposal["tier"], thought),
        description=" | ".join(x for x in (
            proposal["thought"],
            ("MITRE %s %s" % (proposal["tactic"], proposal["technique"])).strip(),
            ("sigilo: " + proposal["stealth_note"]) if proposal["stealth_note"] else "") if x)[:1000],
        tool=_tool_of(proposal["command"]),
        command=proposal["command"], status="pending")
    db.add(test)
    await db.flush()
    await execute_test(test, plan, db)
    return test


async def run_objective(plan_id):
    """Bucle objetivo: proponer -> guardas -> (aprobar) -> ejecutar -> auditar -> repetir."""
    try:
        clear_stop(plan_id)
        async with AsyncSessionLocal() as db:
            plan = (await db.execute(select(Plan).where(Plan.id == plan_id))).scalar_one_or_none()
            if not plan:
                return
            roe = normalize_roe(plan.roe)
            status_path = _results_dir(plan_id) / STATUS_FILE
            status = {
                "plan_id": plan_id, "status": "running", "stage": "thinking", "iteration": 0,
                "max_actions": MAX_OBJECTIVE_ACTIONS, "objective": plan.objective or "",
                "achieved": False, "evidence": "", "reason": "", "message": "",
                "current": None, "budget": {}, "actions_executed": 0,
                "approvals_granted": 0, "denied": 0, "updated_at": _now_iso(),
            }

            def save(**kw):
                status.update(kw)
                status["updated_at"] = _now_iso()
                _write_json(status_path, status)

            def audit(**kw):
                audit_append(plan_id, kw)

            if not (plan.objective or "").strip():
                save(status="error", stage="", message="el plan no tiene objetivo definido")
                return
            if not roe_is_usable(roe):
                save(status="error", stage="",
                     message="el RoE no tiene alcance declarado: nada permitido")
                return

            tests = (await db.execute(
                select(TestItem).where(TestItem.plan_id == plan_id).order_by(TestItem.order)
            )).scalars().all()
            prev_plan_status = plan.status if plan.status != "running" else "draft"
            plan.status = "running"
            await db.commit()
            budget = budget_from_roe(roe)
            save(budget=budget.summary())
            logger.info("Objetivo del plan %s en marcha: %s", plan_id, (plan.objective or "")[:80])

            trail, last_block = [], "(ninguno)"
            order = _next_order(tests)
            consec_fail = timeout_hits = 0
            try:
                for iteration in range(1, MAX_OBJECTIVE_ACTIONS + 1):
                    if stop_requested(plan_id):
                        save(status="stopped", stage="", reason="detenido por el usuario",
                             message="Detenido por el usuario")
                        return

                    # --- presupuesto de sigilo: si toca esperar, se espera (gasta tiempo, no turno)
                    wait_s = budget.wait_seconds()
                    if wait_s > 0:
                        save(stage="budget_wait", iteration=iteration,
                             current={"wait_seconds": wait_s,
                                      "thought": "presupuesto de sigilo: guardando cadencia"})
                        if await _sleep_slices(plan_id, wait_s):
                            save(status="stopped", stage="", reason="detenido por el usuario",
                                 message="Detenido por el usuario")
                            return
                        continue

                    # --- la IA propone la proxima accion
                    save(stage="thinking", iteration=iteration,
                         current={"thought": "eligiendo proxima accion…"})
                    try:
                        reply = await get_claude_service().chat(
                            PROMPT.format(
                                objective=(plan.objective or "")[:1500],
                                scope=scope_text(roe), target=plan.target,
                                roe_block=_roe_block(plan, roe),
                                budget_block=json.dumps(budget.summary(), ensure_ascii=False),
                                trail=_trail_block(trail), last_block=last_block[:4000]),
                            system="Eres un operador de red team senior. Respondes solo JSON valido.",
                            max_tokens=2000)
                    except Exception as exc:
                        save(status="error", stage="", message="la IA no respondio: %s" % exc)
                        return

                    proposal, err = parse_proposal(reply)
                    if proposal is None:
                        audit(iter=iteration, decision="rejected", note=err)
                        last_block = "(respuesta previa rechazada: %s)" % err
                        continue

                    act = proposal["action"]

                    # --- terminal: objetivo conseguido (exige evidencia citada)
                    if act == "objective_reached":
                        audit(iter=iteration, decision="objective_reached",
                              evidence=proposal["evidence"], note=proposal["thought"])
                        save(status="done", stage="", achieved=True,
                             evidence=proposal["evidence"], reason="objetivo alcanzado",
                             message="Objetivo ALCANZADO: " + proposal["evidence"][:300])
                        return

                    # --- terminal: la IA se rinde o pide decision humana
                    if act == "stop":
                        audit(iter=iteration, decision="stop", note=proposal["reason"])
                        save(status="stopped", stage="", reason=proposal["reason"],
                             message="La IA detiene el bucle: " + (proposal["reason"] or "sin motivo"))
                        return

                    # --- esperar (ventana horaria, sigilo, etc.)
                    if act == "wait":
                        secs = proposal["seconds"] or 60
                        audit(iter=iteration, decision="wait", note="%ss" % secs)
                        save(stage="budget_wait",
                             current={"wait_seconds": secs, "thought": proposal["reason"]})
                        await _sleep_slices(plan_id, secs)
                        continue

                    # --- action == command: guardas en codigo, en este orden
                    tier = proposal["tier"]
                    base = {"iter": iteration, "tier": tier, "command": proposal["command"],
                            "target": proposal["target"], "thought": proposal["thought"],
                            "tactic": proposal["tactic"], "technique": proposal["technique"]}

                    # 1) nivel 4 bloqueado en el perfil
                    if tier == ALWAYS_ASK_TIER and not roe["tier4_allowed"]:
                        audit(**dict(base, decision="denied", note="nivel 4 bloqueado en el RoE"))
                        trail.append(dict(base, decision="denied", note="nivel 4 bloqueado"))
                        last_block = "(rechazado: el nivel 4 esta bloqueado en tu RoE)"
                        continue

                    # 2) ALCANCE: se comprueba el destino real, no lo que la IA diga.
                    #    Violacion de alcance = parada dura (ya no se sigue atacando).
                    ok, why = scope_guard.check_action(
                        command=proposal["command"], target=proposal["target"],
                        plan_target=plan.target, allowlist=roe["scope_hosts"])
                    if not ok:
                        audit(**dict(base, decision="out_of_scope", note=why))
                        save(status="halted", stage="", reason=why,
                             message="PARADA DE SEGURIDAD: " + why)
                        return

                    # 3) acciones irreversibles: fuera si el nivel 4 no esta habilitado
                    why_dest = destructive_reason(proposal["command"])
                    if why_dest and not roe["tier4_allowed"]:
                        audit(**dict(base, decision="denied", note="irreversible: " + why_dest))
                        trail.append(dict(base, decision="denied", note="irreversible"))
                        last_block = "(rechazado: accion irreversible - " + why_dest + ")"
                        continue

                    # 4) gate humano: niveles de pregunta (el 4 siempre pregunta)
                    needs_approval = tier == ALWAYS_ASK_TIER or not roe["tiers_auto"][str(tier)]
                    decision_name = "auto"
                    if needs_approval:
                        save(stage="awaiting_approval", current=dict(base))
                        approved, decision_name = await wait_for_approval(
                            plan_id, proposal, roe["approval_timeout_s"],
                            lambda: stop_requested(plan_id))
                        if decision_name == "approve_tier":
                            roe["tiers_auto"][str(tier)] = True
                            plan.roe = roe
                            await db.commit()
                        if not approved:
                            audit(**dict(base, decision=decision_name,
                                         note="aprobacion: " + decision_name))
                            trail.append(dict(base, decision=decision_name))
                            status["denied"] += 1
                            last_block = "(la accion propuesta fue " + decision_name + ")"
                            save(stage="thinking", current=None)
                            continue
                        status["approvals_granted"] += 1

                    # --- ejecutar la accion (consola en vivo en el front)
                    budget.consume()
                    save(stage="executing", current=dict(base, decision=decision_name))
                    test = await _run_action(db, plan, proposal, order)
                    order += 1
                    status["actions_executed"] += 1

                    out_blob = " ".join(x for x in (test.output, test.error) if x)
                    audit(**dict(base, decision=decision_name, test_id=test.id,
                                 status=test.status, returncode=test.returncode,
                                 note=(test.error or "")[:300],
                                 output_tail=(test.output or "")[-1500:]))
                    trail.append(dict(base, decision=decision_name, status=test.status,
                                      note=(test.error or "")[:120]))
                    last_block = "comando: %s\nestado: %s (rc=%s)\nsalida:\n%s\nerror:\n%s" % (
                        proposal["command"], test.status, test.returncode,
                        (test.output or "")[-3000:], (test.error or "")[-1200:])

                    # --- salida inmediata de un emergency stop externo
                    if stop_requested(plan_id):
                        save(status="stopped", stage="", reason="detenido por el usuario",
                             message="Parada de emergencia solicitada por el operador")
                        return

                    # --- paradas duras por senales del entorno
                    honeypot = _marker_hit(out_blob, HONEYPOT_MARKERS)
                    if honeypot:
                        save(status="halted", stage="",
                             reason="firma de honeypot: " + honeypot,
                             message="PARADA DE SEGURIDAD: posible bote de miel ("
                                     + honeypot + ")")
                        return
                    low_blob = out_blob.lower()
                    if _marker_hit(low_blob, DEGRADATION_MARKERS) or "timed out" in low_blob:
                        timeout_hits += 1
                        if timeout_hits >= 2:
                            save(status="halted", stage="",
                                 reason="el objetivo deja de responder (posible impacto)",
                                 message="PARADA DE SEGURIDAD: degradacion del objetivo")
                            return
                    else:
                        timeout_hits = 0

                    if test.status == "pass":
                        consec_fail = 0
                    else:
                        consec_fail += 1
                        if consec_fail >= MAX_CONSEC_FAILURES:
                            reason = "%d acciones fallidas seguidas" % consec_fail
                            save(status="stopped", stage="", reason=reason,
                                 message="Parado: " + reason)
                            return
                    save(budget=budget.summary())

                save(status="stopped", stage="",
                     reason="limite de %d acciones" % MAX_OBJECTIVE_ACTIONS,
                     message="Parado: limite de %d acciones alcanzado" % MAX_OBJECTIVE_ACTIONS)
            except Exception as exc:
                logger.exception("Bucle objetivo del plan %s fallo", plan_id)
                save(status="error", stage="", message="%s: %s" % (type(exc).__name__, exc))
            finally:
                plan.status = prev_plan_status or "draft"
                await db.commit()
                _remove(_results_dir(plan_id) / PENDING_FILE)
                _remove(_results_dir(plan_id) / ANSWER_FILE)
    finally:
        release(plan_id)







