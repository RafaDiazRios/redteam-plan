"""Artifact Service — genera el código fuente de las pruebas (los "artefactos").

Por defecto usa plantillas técnicas 100% locales (stdlib). Con IA: Claude, con
caída automática a la plantilla si la IA no está disponible o falla."""
import logging
import os
import re
import sys
from typing import Optional

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

from app.config import settings
from app.services.claude_service import get_claude_service
from app.services.artifact_templates import TEMPLATE_TITLES, TEMPLATE_BODIES
from app.models.database import Artifact

logger = logging.getLogger(__name__)

SCRIPT_SKELETON = '''#!/usr/bin/env python3
"""__TITLE__ — prueba red team generada por RedTeam Plan (tipo: __TYPE__).
Interfaz estándar: --target, --port, --timeout, --output (JSON de resultados), --results-dir."""

import argparse, concurrent.futures, json, os, random, re, socket, ssl, string, sys, threading, time
import urllib.error, urllib.parse, urllib.request
from datetime import datetime, timezone

import warnings
warnings.filterwarnings("ignore", category=DeprecationWarning)

ARGS = None
RESULTS = {"tool": "__TYPE__", "target": None, "started_at": None, "error": None}


def _save():
    if ARGS and ARGS.output:
        RESULTS["finished_at"] = datetime.now(timezone.utc).isoformat()
        try:
            with open(ARGS.output, "w", encoding="utf-8") as fh:
                json.dump(RESULTS, fh, indent=2, ensure_ascii=False)
        except OSError as exc:
            print(f"[!] No se pudo escribir el resultado: {exc}")


def _pause(args):
    """Pausa entre conexiones: patrón de tráfico no uniforme (perfil sigiloso)."""
    delay = getattr(args, "delay", 0) or 0
    if delay > 0:
        time.sleep(delay * (0.5 + random.random()))


__BODY__


def main():
    return run(ARGS, RESULTS) or 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Prueba RedTeam Plan (__TYPE__)")
    parser.add_argument("--target", required=True, help="host o dominio objetivo")
    parser.add_argument("--port", type=int, default=0, help="puerto opcional")
    parser.add_argument("--timeout", type=int, default=15)
    parser.add_argument("--output", default=None, help="ruta del JSON de resultados")
    parser.add_argument("--results-dir", default=None, help="directorio de resultados del plan")
    parser.add_argument("--delay", type=float, default=0, help="pausa entre conexiones (perfil sigiloso)")
    ARGS = parser.parse_args()
    RESULTS["started_at"] = datetime.now(timezone.utc).isoformat()
    RESULTS["target"] = ARGS.target
    rc = 0
    try:
        rc = main()
    except Exception as exc:
        RESULTS["error"] = f"{type(exc).__name__}: {exc}"
        print(f"[!] Error: {exc}")
        rc = 1
    _save()
    print("-" * 60)
    try:
        print(json.dumps(RESULTS, indent=2, ensure_ascii=False)[:4000])
    except Exception:
        pass
    sys.exit(rc)
'''

def _assemble(artifact_type: str, body: str) -> str:
    return (SCRIPT_SKELETON
            .replace("__TITLE__", TEMPLATE_TITLES.get(artifact_type, artifact_type))
            .replace("__TYPE__", artifact_type)
            .replace("__BODY__", body))


def build_script(artifact_type: str, source_code: Optional[str] = None) -> Optional[str]:
    """Ensambla el script final. Con source_code (IA) se usa ese código; si no, la plantilla."""
    if source_code:
        source = source_code.strip()
        if "__main__" in source:
            return source  # la IA devolvió un script completo
        if "def run(" in source:
            return _assemble(artifact_type, source)  # solo el cuerpo: se ensambla
        return source
    if artifact_type in TEMPLATE_BODIES:
        return _assemble(artifact_type, TEMPLATE_BODIES[artifact_type])
    return None


AI_SCRIPT_SYSTEM = """You are an expert offensive-security tooling engineer. You write complete, working, standard-library-only Python 3 test scripts. No placeholders, no TODOs, no external dependencies. Output ONLY code."""

AI_SCRIPT_TEMPLATE = """Write ONE complete, self-contained Python 3 (standard library ONLY) pentest test script.

Type: {artifact_type}
Target: {target}
Purpose: {purpose}

Interface contract (MANDATORY):
- def run(args, results) -> int  (return 0 = ok, 1 = failed)
- Globals: ARGS (argparse result), RESULTS (dict). Add findings to RESULTS and print progress with [*] (info) or [!] (warning).
- args fields: args.target, args.port (int, 0 = ignore), args.timeout (int, seconds), args.output, args.results_dir
- RESULTS is dumped to ARGS.output as JSON by the scaffolding; do not write result files yourself.
- Non-destructive, passive/low-impact; respect timeouts; never crash: catch exceptions.

Output ONLY the code inside a ```python block."""


async def claude_script(artifact_type: str, target: str, purpose: str) -> str:
    """Genera el código del artefacto con Claude. Lanza excepción si la IA no está."""
    claude = get_claude_service()
    prompt = AI_SCRIPT_TEMPLATE.format(artifact_type=artifact_type, target=target,
                                       purpose=purpose or f"standard {artifact_type} check")
    response = await claude.chat(prompt, system=AI_SCRIPT_SYSTEM)
    match = re.search(r"```python\s*(.*?)```", response, re.DOTALL | re.IGNORECASE)
    if match:
        return match.group(1)
    match = re.search(r"```\w*\s*(.*?)```", response, re.DOTALL)
    return match.group(1) if match else response


async def create_artifact(db, plan, test, artifact_type: str, use_ai: bool = False, force_ai: bool = False,
                          source: Optional[str] = None):
    """Crea (y escribe a disco) el artefacto de una prueba. Devuelve el Artifact o None.

    use_ai:   intenta IA solo para tipos desconocidos (los conocidos usan plantilla: rápido y fiable)
    force_ai: fuerza IA aunque la plantilla exista (con fallback a plantilla si falla)
    source:   código ya generado (p. ej. por el autofix con IA): se usa tal cual, sin llamar a la IA"""
    src, generator = source, ("claude" if source else "template")
    if src is None and (force_ai or (use_ai and artifact_type not in TEMPLATE_BODIES)):
        try:
            src = await claude_script(artifact_type, plan.target, (test.description or "")[:500])
            generator = "claude"
        except Exception as exc:
            logger.warning("Generación con IA falló (%s); usando plantilla: %s", artifact_type, exc)
    final = build_script(artifact_type, src)
    if final is None:
        return None
    artifact_dir = settings.ARTIFACTS_DIR / f"plan_{plan.id}"
    artifact_dir.mkdir(parents=True, exist_ok=True)
    path = artifact_dir / f"test_{test.order:02d}_{artifact_type}.py"
    path.write_text(final, encoding="utf-8")
    artifact = Artifact(
        plan_id=plan.id,
        test_id=test.id,
        name=f"{test.title} · {artifact_type}",
        artifact_type=artifact_type,
        language="python",
        source_code=final,
        file_path=str(path),
        generator=generator,
    )
    db.add(artifact)
    await db.flush()
    return artifact