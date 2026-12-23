"""Autofix Service — reparación de pruebas fallidas con IA.

Cuando una prueba falla, el usuario puede pedir que la IA la revise: el servicio
envía a Claude el código/comando actual junto con el error real de ejecución,
aplica la corrección propuesta y reejecuta la prueba, hasta MAX_FIX_ATTEMPTS
veces o hasta que pase. El progreso se escribe en results/plan_X/autofix_Y.json
(servido por /results) para que el front lo muestre en vivo.

Regla de oro (también en el prompt): la IA nunca debe falsear el éxito — si el
objetivo no se puede comprobar, la prueba debe seguir fallando con un motivo
claro. La reparación busca scripts correctos y robustos, no un "pass" vacío."""
import json
import logging
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

from sqlalchemy import select

from app.config import settings
from app.models.database import Artifact, Plan, TestItem, AsyncSessionLocal
from app.services.artifact_service import create_artifact
from app.services.claude_service import get_claude_service
from app.services.executor_service import execute_test, stop_requested

logger = logging.getLogger(__name__)

MAX_FIX_ATTEMPTS = 3
_active = set()  # test ids con reparación en curso (evita duplicados)


def try_acquire(test_id: int) -> bool:
    if test_id in _active:
        return False
    _active.add(test_id)
    return True


def release(test_id: int):
    _active.discard(test_id)


FIX_SYSTEM = """You are an expert offensive-security tooling engineer debugging a failing test.
You write complete, working, standard-library-only Python 3 scripts and correct shell commands.
You never fake results: a test may only exit 0 when it really ran its check.
Output strictly in the requested format. No prose outside it."""


def _artifact_prompt(test, plan, source, history) -> str:
    return f"""A security test script FAILED when executed. Repair it so it completes successfully (exit code 0) with REAL results.

Artifact type: {test.artifact_type}
Test: {test.title}
Target: {plan.target}
Purpose: {(test.description or '')[:400]}

Current source code:
```python
{source or '(no source available: write the full script from scratch)'}
```

Last execution:
- exit code: {test.returncode}
- stderr: {(test.error or '')[:2500]}
- stdout (tail): {(test.output or '')[-2500:]}

Previous repair attempts (do not repeat them):
{history or '(none)'}

Hard rules:
- Standard library ONLY. Keep the interface contract: def run(args, results) -> int, globals ARGS/RESULTS,
  CLI flags --target/--port/--timeout/--output/--results-dir/--delay.
- NEVER fake success: no hardcoded pass, no empty no-op checks, no blanket exception swallowing to exit 0.
  If the target cannot really be tested, exit 1 with a clear reason.
- Non-destructive, low impact; respect timeouts; catch exceptions per step.
- Return the COMPLETE corrected script, not a diff.

Reply in EXACTLY this format:
DIAGNOSIS: <2-3 lines with the root cause and your fix>
```python
<complete corrected script>
```"""


def _command_prompt(test, plan, history) -> str:
    return f"""A shell-command security test FAILED when executed on Windows (cmd.exe). Repair the command.

Test: {test.title}
Target: {plan.target}
Purpose: {(test.description or '')[:400]}

Current command:
{test.command}

Last execution:
- exit code: {test.returncode}
- stderr: {(test.error or '')[:2500]}
- stdout (tail): {(test.output or '')[-2500:]}

Previous repair attempts (do not repeat them):
{history or '(none)'}

Hard rules:
- The command must work in Windows cmd.exe (NOT bash): no grep, awk or other bashisms.
- Use the literal placeholder {{target}} where the target goes (the app substitutes it).
- Only real, read-only/non-destructive checks. If the tool is likely missing, prefer built-in Windows tools
  (nslookup, ping, curl.exe, powershell) or propose a Python one-liner with "python -c".
- Never fake success: do not replace the check with "exit 0" or a trivial echo.

Reply in EXACTLY this format:
DIAGNOSIS: <2-3 lines with the root cause and your fix>
COMMAND: <single-line corrected command>"""


def _parse_diagnosis(text: str) -> str:
    match = re.search(r"DIAGNOSIS:\s*(.+?)(?:```|COMMAND:|$)", text or "", re.DOTALL | re.IGNORECASE)
    return match.group(1).strip()[:900] if match else ""


def _parse_code(text: str):
    match = re.search(r"```python\s*(.*?)```", text or "", re.DOTALL | re.IGNORECASE)
    if not match:
        match = re.search(r"```\w*\s*(.*?)```", text or "", re.DOTALL)
    return match.group(1).strip() if match else None


def _parse_command(text: str):
    match = re.search(r"^\s*COMMAND:\s*(.+)$", text or "", re.MULTILINE)
    return match.group(1).strip().strip("`").strip() if match else None


def _save_progress(path, data):
    """Escritura atómica (tmp + replace) para que el front nunca lea JSON a medias."""
    try:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, path)
    except Exception:
        try:
            path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        except Exception:
            logger.warning("No se pudo escribir el progreso de autofix en %s", path)


async def repair_loop(db, test, plan, prog_path=None, max_attempts=MAX_FIX_ATTEMPTS):
    """Bucle revisar → corregir → reejecutar usando la sesión dada (lo usa también el
    autopilot). No toca plan.status: eso lo gestiona el llamador. Devuelve el progreso."""
    progress = {"test_id": test.id, "plan_id": plan.id, "status": "running",
                "max_attempts": max_attempts, "attempts": [], "message": ""}

    def save():
        if prog_path:
            _save_progress(prog_path, progress)

    save()
    history = []
    try:
        for n in range(1, max_attempts + 1):
            if stop_requested(plan.id):
                progress["status"] = "stopped"
                progress["message"] = "Reparación detenida por el operador (emergency stop)"
                save()
                return progress
            source = None
            if test.artifact_id:
                art = (await db.execute(
                    select(Artifact).where(Artifact.id == test.artifact_id))).scalar_one_or_none()
                source = art.source_code if art else None

            # 1) pedir la reparación a la IA
            is_artifact = bool(test.artifact_type or test.artifact_id)
            prompt = (_artifact_prompt(test, plan, source, "\n".join(history))
                      if is_artifact else _command_prompt(test, plan, "\n".join(history)))
            try:
                reply = await get_claude_service().chat(prompt, system=FIX_SYSTEM, max_tokens=8000)
            except Exception as exc:
                progress["status"] = "error"
                progress["message"] = f"La IA no respondio: {exc}"
                save()
                return progress
            diagnosis = _parse_diagnosis(reply)

            # 2) aplicar la corrección
            if is_artifact:
                code = _parse_code(reply)
                if not code:
                    progress["attempts"].append({"n": n, "status": "no_fix", "returncode": None,
                                                 "diagnosis": diagnosis or "La IA no devolvio codigo utilizable"})
                    history.append(f"Attempt {n}: unusable AI reply (no code block)")
                    save()
                    continue
                artifact = await create_artifact(db, plan, test, test.artifact_type or "custom_fix",
                                                 source=code)
                if not artifact:
                    progress["attempts"].append({"n": n, "status": "no_fix", "returncode": None,
                                                 "diagnosis": diagnosis or "No se pudo ensamblar el artefacto"})
                    save()
                    continue
                test.artifact_id = artifact.id
                test.artifact_type = artifact.artifact_type
            else:
                command = _parse_command(reply)
                if not command:
                    progress["attempts"].append({"n": n, "status": "no_fix", "returncode": None,
                                                 "diagnosis": diagnosis or "La IA no devolvio un comando utilizable"})
                    history.append(f"Attempt {n}: unusable AI reply (no COMMAND line)")
                    save()
                    continue
                test.command = command
            await db.commit()

            # 3) reejecutar (la salida se ve en la consola en vivo del front)
            await execute_test(test, plan, db)
            if stop_requested(plan.id):
                progress["status"] = "stopped"
                progress["message"] = "Reparación detenida por el operador (emergency stop)"
                save()
                return progress
            progress["attempts"].append({
                "n": n, "status": test.status, "returncode": test.returncode,
                "diagnosis": diagnosis, "error": (test.error or "")[:600]})
            history.append(f"Attempt {n}: {diagnosis[:200]} -> exit {test.returncode}; "
                           f"stderr: {(test.error or '')[:300]}")
            save()

            if test.status == "pass":
                progress["status"] = "done"
                progress["message"] = f"Prueba reparada por la IA en {n} intento(s)"
                save()
                return progress

        progress["status"] = "failed"
        progress["message"] = (f"La IA no logro que la prueba pasara tras {max_attempts} intentos. "
                               "Revisa el ultimo error: puede ser un fallo del entorno o del objetivo.")
    except Exception as exc:
        logger.exception("Autofix de la prueba %s fallo", test.id)
        progress["status"] = "error"
        progress["message"] = f"{type(exc).__name__}: {exc}"
    finally:
        save()
    return progress


async def run_autofix(test_id: int):
    """Reparación bajo demanda de una prueba: bloquea el plan y lanza repair_loop."""
    try:
        async with AsyncSessionLocal() as db:
            test = (await db.execute(select(TestItem).where(TestItem.id == test_id))).scalar_one_or_none()
            if not test:
                return
            plan = (await db.execute(select(Plan).where(Plan.id == test.plan_id))).scalar_one()
            results_dir = settings.RESULTS_DIR / f"plan_{plan.id}"
            results_dir.mkdir(parents=True, exist_ok=True)
            prog_path = results_dir / f"autofix_{test_id}.json"

            # bloquea run/reset/delete del plan mientras dura la reparación
            prev_plan_status = plan.status if plan.status != "running" else "draft"
            plan.status = "running"
            await db.commit()
            try:
                await repair_loop(db, test, plan, prog_path)
            finally:
                plan.status = prev_plan_status
                await db.commit()
    finally:
        release(test_id)
