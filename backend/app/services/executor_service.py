"""Executor Service — ejecución "seamless" de las pruebas del plan.

Ejecuta comandos de shell y artefactos Python de forma secuencial, con timeout
y captura de salida; registra el resultado por prueba y el estado del plan.
Una prueba que falla nunca detiene el plan: se registra y se continúa."""
import asyncio
import json
import logging
import os
import random
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

from sqlalchemy import select

from app.config import settings
from app.models.database import Artifact, Plan, TestItem, AsyncSessionLocal

logger = logging.getLogger(__name__)

MAX_OUTPUT = 40000


def _subprocess_env():
    # Se construye en cada llamada (no al importar): las claves guardadas en
    # Ajustes en caliente (ANTHROPIC_API_KEY para el CLI de Claude / RAPTOR...)
    # deben llegar a los subprocesos sin reiniciar el backend.
    return {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}


def _fmt(command: str, target: str) -> str:
    return (command or "").replace("{target}", target or "").strip()


async def _wait(proc, timeout: int):
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        return (proc.returncode,
                (stdout or b"").decode("utf-8", "ignore")[:MAX_OUTPUT],
                (stderr or b"").decode("utf-8", "ignore")[:MAX_OUTPUT])
    except asyncio.TimeoutError:
        try:
            proc.kill()
        except ProcessLookupError:
            pass
        return 1, "", f"Timeout: la prueba no termino en {timeout}s"


async def _drain_and_stream(proc, timeout: int, stream_path):
    """Drena stdout/stderr de un proceso ya creado y los va escribiendo en
    stream_path (tee) para que el front pueda hacer polling en vivo."""
    sf = open(stream_path, "wb")
    out_buf, err_buf = bytearray(), bytearray()
    try:
        async def _drain(stream, buf):
            while True:
                chunk = await stream.read(4096)
                if not chunk:
                    break
                buf.extend(chunk)
                sf.write(chunk)
                sf.flush()

        async def _full():
            await asyncio.gather(
                _drain(proc.stdout, out_buf), _drain(proc.stderr, err_buf))
            await proc.wait()

        try:
            await asyncio.wait_for(_full(), timeout=timeout)
        except asyncio.TimeoutError:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            return (1, bytes(out_buf).decode("utf-8", "ignore")[:MAX_OUTPUT],
                    f"Timeout: la prueba no termino en {timeout}s")
        return (proc.returncode,
                bytes(out_buf).decode("utf-8", "ignore")[:MAX_OUTPUT],
                bytes(err_buf).decode("utf-8", "ignore")[:MAX_OUTPUT])
    finally:
        sf.close()


async def _run_shell(command: str, cwd: str, timeout: int, stream_path=None):
    proc = await asyncio.create_subprocess_shell(
        command, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, cwd=cwd)
    if stream_path:
        return await _drain_and_stream(proc, timeout, stream_path)
    return await _wait(proc, timeout)


async def _run_python(script: str, args, cwd: str, timeout: int, stream_path=None):
    proc = await asyncio.create_subprocess_exec(
        sys.executable, script, *args,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, cwd=cwd, env=_subprocess_env())
    if stream_path:
        return await _drain_and_stream(proc, timeout, stream_path)
    return await _wait(proc, timeout)


async def execute_test(test: TestItem, plan: Plan, db) -> TestItem:
    """Ejecuta una prueba (comando de shell o artefacto) y registra el resultado."""
    results_dir = settings.RESULTS_DIR / f"plan_{plan.id}"
    results_dir.mkdir(parents=True, exist_ok=True)
    results_file = results_dir / f"test_{test.id}.json"
    stealth = getattr(plan, "profile", "normal") == "stealth"
    timeout = settings.TEST_TIMEOUT + (60 if stealth else 0)
    if test.artifact_type == "raptor_run":
        timeout += 300  # el modo agentic (RAPTOR / Claude Code) necesita margen extra

    test.status = "running"
    test.output = ""
    test.error = ""
    test.returncode = None
    await db.commit()

    # stream en vivo: fichero que el front hace polling mientras corre la prueba
    stream_file = results_dir / f"test_{test.id}.stream"
    try:
        stream_file.write_bytes(b"")
    except Exception:
        stream_file = None

    started = time.time()
    try:
        if test.artifact_id:
            artifact = (await db.execute(
                select(Artifact).where(Artifact.id == test.artifact_id))).scalar_one_or_none()
            if not artifact:
                test.status, test.error = "fail", "El artefacto asignado ya no existe (regeneralo)"
            elif not artifact.file_path or not os.path.exists(artifact.file_path):
                test.status, test.error = "fail", "El fichero del artefacto no esta en disco"
            else:
                args = ["--target", plan.target, "--port", "0", "--timeout", "20",
                        "--output", str(results_file), "--results-dir", str(results_dir)]
                if stealth:
                    # perfil sigiloso: conexiones espaciadas dentro del propio artefacto
                    args += ["--delay", "0.4"]
                rc, out, err = await _run_python(artifact.file_path, args, str(results_dir),
                                                 timeout, stream_path=stream_file)
                test.returncode, test.output, test.error = rc, out, err
                test.status = "pass" if rc == 0 else "fail"
        elif test.command:
            rc, out, err = await _run_shell(_fmt(test.command, plan.target), str(results_dir),
                                            timeout, stream_path=stream_file)
            test.returncode, test.output, test.error = rc, out, err
            test.status = "pass" if rc == 0 else "fail"
        else:
            test.status, test.error = "fail", "La prueba no tiene comando ni artefacto"
    except Exception as exc:  # defensa extra: una prueba nunca debe romper el plan
        logger.exception("Error ejecutando la prueba %s", test.id)
        test.status, test.error = "fail", f"{type(exc).__name__}: {exc}"

    # errores pre-ejecución también al stream para que el front los muestre
    if stream_file and test.error and not stream_file.stat().st_size:
        try:
            stream_file.write_text(test.error, encoding="utf-8")
        except Exception:
            pass

    if results_file.exists():
        try:
            test.results_json = json.loads(results_file.read_text(encoding="utf-8"))
        except Exception:
            pass
    test.duration_ms = int((time.time() - started) * 1000)
    await db.commit()
    return test


async def run_plan(plan_id: int):
    """Ejecuta secuencialmente todas las pruebas del plan (tarea en segundo plano)."""
    try:
        async with AsyncSessionLocal() as db:
            plan = (await db.execute(select(Plan).where(Plan.id == plan_id))).scalar_one_or_none()
            if not plan:
                logger.warning("Plan %s no encontrado para ejecucion", plan_id)
                return
            tests = (await db.execute(
                select(TestItem).where(TestItem.plan_id == plan_id).order_by(TestItem.order)
            )).scalars().all()
            plan.status = "running"
            await db.commit()
            logger.info("Ejecutando plan %s: %d pruebas", plan_id, len(tests))
            stealth = getattr(plan, "profile", "normal") == "stealth"
            for i, test in enumerate(tests):
                if stealth and i > 0:
                    # jitter entre pruebas: rompe la correlación temporal en el SIEM
                    await asyncio.sleep(2 + random.random() * 4)
                await execute_test(test, plan, db)
            plan.status = "completed"
            await db.commit()
            passed = sum(1 for t in tests if t.status == "pass")
            logger.info("Plan %s completado: %d/%d pruebas con exito", plan_id, passed, len(tests))
    except Exception:
        logger.exception("Error fatal ejecutando el plan %s", plan_id)
        try:
            async with AsyncSessionLocal() as db:
                plan = (await db.execute(select(Plan).where(Plan.id == plan_id))).scalar_one_or_none()
                if plan:
                    plan.status = "completed"
                    await db.commit()
        except Exception:
            pass