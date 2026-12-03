"""Check sin API del perfil Objetivo: parseo, guardas, RoE, presupuesto y bucle completo.
Uso:  python _objective_check.py   (BD temporal, IA simulada; no toca datos reales)
"""
import asyncio
import json
import os
import shutil
import sys
import tempfile
import time as _t
from datetime import datetime
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Aislar antes de importar la BD: engine se construye al importar app.models.database
from app.config import settings as cfg  # noqa: E402

_TMP = Path(tempfile.gettempdir())
cfg.DB_PATH = str(_TMP / "objective_check.db")
if Path(cfg.DB_PATH).exists():
    Path(cfg.DB_PATH).unlink()
if (_TMP / "objective_check.db-wal").exists():
    (_TMP / "objective_check.db-wal").unlink()
cfg.RESULTS_DIR = _TMP / "objective_check_results"
shutil.rmtree(cfg.RESULTS_DIR, ignore_errors=True)
cfg.RESULTS_DIR.mkdir(parents=True, exist_ok=True)

from app.models import database as dbmod  # noqa: E402
from app.services import objective_service as svc  # noqa: E402
from app.services.stealth_budget import Budget, in_window, seconds_to_window  # noqa: E402

PASS = FAIL = 0


def check(name, cond):
    global PASS, FAIL
    PASS += 1 if cond else 0
    FAIL += 0 if cond else 1
    print(("  OK   " if cond else "  FALLA") + "  " + name)


def _j(**kw):
    return json.dumps(kw)


# ---------------------------------------------------------------- parseo de propuestas
print("[parseo de propuestas]")
ok, err = svc.parse_proposal(_j(action="command", tier=1, target="corp.example.com",
                                command="nslookup corp.example.com"))
check("comando valido", ok is not None and ok["tier"] == 1)
check("target normalizado", ok is not None and ok["target"] == "corp.example.com")
ok, err = svc.parse_proposal("texto antes\n" + _j(action="stop", reason="fin") + "\ntexto")
check("JSON entre texto", ok is not None and ok["action"] == "stop")
ok, err = svc.parse_proposal(_j(action="command", tier=9, target="a.com", command="whoami"))
check("nivel fuera de rango rechazado", ok is None and "rango" in err)
ok, err = svc.parse_proposal(_j(action="exfiltrate", tier=1))
check("accion desconocida rechazada", ok is None)
ok, err = svc.parse_proposal(_j(action="command", tier=1, target="a.com", command="  "))
check("comando vacio rechazado", ok is None)
ok, err = svc.parse_proposal(_j(action="command", tier=1, command="whoami"))
check("command sin target rechazado", ok is None)
ok, err = svc.parse_proposal(_j(action="objective_reached"))
check("objective_reached sin evidencia rechazado", ok is None)
ok, err = svc.parse_proposal("no hay json aqui")
check("respuesta sin JSON rechazada", ok is None)
ok, err = svc.parse_proposal(_j(action="command", tier=2, target="a.com",
                                command="python x.py\nsegunda linea"))
check("multi-linea truncada", ok is not None and ok["command"] == "python x.py")

# ---------------------------------------------------------------- irreversibles
print("[acciones irreversibles]")
check("rm -rf detectado", bool(svc.destructive_reason("rm -rf /tmp/x")))
check("net user /add detectado", bool(svc.destructive_reason("net user hacker Pwd1 /add")))
check("vssadmin detectado", bool(svc.destructive_reason("vssadmin delete shadows /all")))
check("wevtutil cl detectado", bool(svc.destructive_reason("wevtutil cl System")))
check("run key detectado", bool(svc.destructive_reason(
    r"reg add HKLM\Software\Microsoft\Windows\CurrentVersion\Run /v x /d y")))
check("comando benigno pasa", svc.destructive_reason("nslookup target.com") == "")
check("curl benigno pasa", svc.destructive_reason("curl -s https://target.com/") == "")

# ---------------------------------------------------------------- RoE
print("[normalizacion de RoE]")
roe = svc.normalize_roe({})
check("sin datos: nivel 0 auto", roe["tiers_auto"]["0"] is True)
check("sin datos: nivel 2 pregunta", roe["tiers_auto"]["2"] is False)
check("sin datos: nivel 4 pregunta false", roe["tiers_auto"]["4"] is False)
check("sin datos: nivel 4 bloqueado", roe["tier4_allowed"] is False)
check("sin datos: sin alcance inutil", svc.roe_is_usable(roe) is False)
roe2 = svc.normalize_roe({"tiers_auto": {"4": True}, "tier4_allowed": True,
                          "scope_hosts": [" a.com ", ""], "approval_timeout_s": 5})
check("nivel 4 jamas auto-aprobado", roe2["tiers_auto"]["4"] is False)
check("timeout minimo aplicado", roe2["approval_timeout_s"] == 15)
check("alcance saneado", roe2["scope_hosts"] == ["a.com"] and svc.roe_is_usable(roe2))

# ---------------------------------------------------------------- presupuesto sigilo
print("[presupuesto de sigilo]")
b = Budget(conn_per_min=3, min_gap_s=0, window_start="", window_end="")
now = _t.time()
for i in range(3):
    b.consume(now + i * 0.1)
check("4a accion hace esperar ~60s", b.wait_seconds(now + 0.4) >= 59.0)
check("a los 61s vuelve a poder", b.wait_seconds(now + 61.5) == 0.0)


def dt(hh, mm):
    return datetime(2026, 1, 1, hh, mm)


check("ventana 02-05 dentro a las 3", in_window(dt(3, 0), "02:00", "05:00"))
check("ventana 02-05 fuera a las 6", not in_window(dt(6, 0), "02:00", "05:00"))
check("ventana 22-06 dentro a las 23", in_window(dt(23, 30), "22:00", "06:00"))
check("ventana 22-06 dentro a las 1", in_window(dt(1, 0), "22:00", "06:00"))
check("ventana 22-06 fuera a las 12", not in_window(dt(12, 0), "22:00", "06:00"))
check("sin ventana siempre dentro", in_window(dt(12, 0), "", ""))
check("espera acotada", seconds_to_window(dt(6, 0), "22:00", "06:00") <= 6 * 3600 + 1)

# ---------------------------------------------------------------- gate de aprobacion
print("[gate de aprobacion]")


async def approval_tests():
    plan_id = 999001
    proposal = {"tier": 2, "target": "corp.example.com", "command": "curl -k https://x",
                "thought": "prueba", "tactic": "", "technique": "", "stealth_note": "",
                "impact": "low"}

    async def answer_soon(decision, delay):
        await asyncio.sleep(delay)
        return svc.answer_approval(plan_id, decision)

    t = asyncio.create_task(answer_soon("approve", 1.2))
    approved, dec = await svc.wait_for_approval(plan_id, proposal, 30, lambda: False)
    check("aprobacion humana llega", approved and dec == "approve")
    check("pendiente limpiado", (await t) and not (
        svc._results_dir(plan_id) / svc.PENDING_FILE).exists())

    t = asyncio.create_task(answer_soon("deny", 1.0))
    approved, dec = await svc.wait_for_approval(plan_id, proposal, 30, lambda: False)
    check("denegacion humana respetada", not approved and "denegado" in dec)
    await t

    t0 = _t.time()
    approved, dec = await svc.wait_for_approval(plan_id, proposal, 2, lambda: False)
    check("sin respuesta: DENEGADO por timeout", not approved and "tiempo" in dec)
    check("timeout respeta el limite", 1.8 <= _t.time() - t0 < 4.5)

    ok_, _ = svc.answer_approval(plan_id, "approve")
    check("responder sin pendiente = error", not ok_)


asyncio.run(approval_tests())

# ---------------------------------------------------------------- bucle (IA simulada)
print("[bucle objetivo con IA simulada]")


class FakeClaude:
    """Guion: T1 auto -> T2 pregunta (se aprueba) -> fuera de alcance => HALT."""

    def __init__(self):
        self.n = 0

    async def chat(self, prompt, system="", max_tokens=1000):
        self.n += 1
        if self.n == 1:
            return "```json\n" + _j(action="command", tier=1, target="127.0.0.1",
                                    command="echo hola_check", thought="recon basico") + "\n```"
        if self.n == 2:
            return _j(action="command", tier=2, target="127.0.0.1",
                      command="echo evidencia-secret", thought="explotacion")
        if self.n == 3:
            return _j(action="command", tier=1, target="8.8.8.8",
                      command="ping -n 1 8.8.8.8", thought="salida a internet")
        return _j(action="stop", reason="no queda nada")


async def loop_tests():
    from sqlalchemy import delete, select
    from app.models.database import Plan, TestItem

    await dbmod.init_db()

    import app.services.claude_service as cs
    fake = FakeClaude()
    cs.get_claude_service = lambda: fake
    svc.get_claude_service = cs.get_claude_service

    async with dbmod.AsyncSessionLocal() as db:
        from sqlalchemy import delete, select
        await db.execute(delete(TestItem))
        await db.execute(delete(Plan))
        plan = Plan(name="check objetivo", target="127.0.0.1", scope="127.0.0.1",
                    methodology="PTES", depth="quick", profile="objective",
                    objective="conseguir evidencia-secret",
                    roe={"scope_hosts": ["127.0.0.1"],
                         "tiers_auto": {"0": True, "1": True},
                         "approval_timeout_s": 20,
                         "stealth": {"conn_per_min": 60, "min_gap_s": 0}})
        db.add(plan)
        await db.commit()
        await db.refresh(plan)
        pid = plan.id

    check("adquiere el bloqueo", svc.try_acquire(pid))
    check("no doble arranque", not svc.try_acquire(pid))

    async def answer_tier2():
        for _ in range(100):
            await asyncio.sleep(0.2)
            pending = svc._read_json(svc._results_dir(pid) / svc.PENDING_FILE)
            if pending and pending.get("tier") == 2:
                return svc.answer_approval(pid, "approve_tier")
        raise AssertionError("la peticion de aprobacion nunca llego")

    print("  (lanzando bucle…)")
    answer_task = asyncio.create_task(answer_tier2())
    run_task = asyncio.create_task(svc.run_objective(pid))
    try:
        await asyncio.wait_for(asyncio.gather(run_task, answer_task), timeout=180)
    except BaseException as exc:
        import traceback
        print("  BOOM en run_objective:", repr(exc))
        traceback.print_exc()
        raise
    svc.release(pid)

    st = svc.read_status(pid)
    check("HALT por violacion de alcance", st and st["status"] == "halted")
    check("motivo: fuera de alcance", st and "fuera de alcance" in (st.get("reason") or ""))
    check("2 acciones ejecutadas antes del halt", st and st["actions_executed"] == 2)
    check("1 aprobacion humana", st and st["approvals_granted"] == 1)

    audit_lines = (svc._results_dir(pid) / svc.AUDIT_FILE
                   ).read_text(encoding="utf-8").strip().splitlines()
    audit_objs = [json.loads(x) for x in audit_lines]
    decisions = [a["decision"] for a in audit_objs]
    check("auditoria auto/approve_tier/out_of_scope",
          decisions == ["auto", "approve_tier", "out_of_scope"])
    check("auditoria guarda salida real", "hola_check" in (audit_objs[0].get("output_tail") or ""))

    async with dbmod.AsyncSessionLocal() as db:
        plan2 = (await db.execute(select(Plan).where(Plan.id == pid))).scalar_one()
        check("nivel 2 quedo auto-aprobado", plan2.roe["tiers_auto"]["2"] is True)
        tests = (await db.execute(
            select(TestItem).where(TestItem.plan_id == pid))).scalars().all()
        check("acciones de la IA son TestItem", len(tests) == 2)
        check("titulo con nivel T2", any("[IA T2]" in t.title for t in tests))
        check("plan restaurado a draft", plan2.status == "draft")

    # --- segunda pasada: ahora el nivel 2 es auto => la IA debe llegar a stop
    print("  (segunda pasada…)")
    st2_dir = svc._results_dir(pid)
    (st2_dir / svc.AUDIT_FILE).unlink(missing_ok=True)

    class StopClaude:
        async def chat(self, prompt, system="", max_tokens=1000):
            return _j(action="stop", reason="objetivo sin mas acciones utiles")

    cs.get_claude_service = lambda: StopClaude()
    svc.get_claude_service = cs.get_claude_service
    await asyncio.wait_for(svc.run_objective(pid), timeout=60)
    st2 = svc.read_status(pid)
    check("segunda pasada: stop limpio", st2 and st2["status"] == "stopped")
    check("sin acciones nuevas", st2 and st2["actions_executed"] == 0)


asyncio.run(loop_tests())

print("\n%d OK / %d FALLOS" % (PASS, FAIL))
sys.exit(1 if FAIL else 0)


