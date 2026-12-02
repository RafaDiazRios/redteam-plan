"""Companion Service — compañero IA que lee los resultados y hace estrategia contigo.

Con clave (ANTHROPIC_API_KEY) usa Claude; sin ella, un analista determinista
100% local: mismo briefing, mismas prioridades, cero dependencias."""
import json
import logging
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

from fastapi import HTTPException
from sqlalchemy import select

from app.config import settings
from app.models.database import CompanionMsg, Plan, TestItem
from app.services.claude_service import get_claude_service

logger = logging.getLogger(__name__)

COMPANION_SYSTEM = """Eres el Companion de RedTeam Plan: compañero IA de un pentester dentro de la aplicación.
Recibes un contexto JSON con los resultados REALES de las pruebas. Reglas:
- Responde SIEMPRE en español, en Markdown, breve (máx 200 palabras) y accionable.
- Usa SOLO los datos del contexto; no inventes resultados. Si falta un dato, señala qué prueba falta por ejecutar.
- Cierra siempre con una línea: "**Siguiente movimiento:** ..."."""


def _facts(test):
    """Extrae los datos clave del results_json de una prueba (según el tipo de artefacto)."""
    r = test.results_json or {}
    tool = r.get("tool") or test.artifact_type or ""
    f = {}
    if tool == "port_scanner":
        f["puertos_abiertos"] = [p.get("port") for p in r.get("open_ports", [])]
        f["puertos_probados"] = r.get("ports_tested")
    elif tool == "http_headers":
        f["http_status"] = r.get("status")
        f["tecnologias"] = r.get("technologies")
        f["cabeceras_faltantes"] = (r.get("security") or {}).get("missing", [])
        f["cookies"] = r.get("cookie_flags")
    elif tool == "tls_check":
        f["tls_versiones"] = r.get("versions_supported")
        f["tls_obsoletas"] = r.get("outdated_versions")
        f["cert_dias"] = r.get("days_left")
        f["cert_emisor"] = (r.get("certificate") or {}).get("issuer")
    elif tool == "banner_grabber":
        f["servicios"] = ["%s/TCP: %s" % (s.get("port"), (s.get("banner") or "")[:100])
                          for s in r.get("services", []) if s.get("banner") and "sin banner" not in s.get("banner", "")]
    elif tool == "dir_buster":
        f["rutas"] = [p.get("path") for p in r.get("paths_found", [])]
    elif tool == "sqli_probe":
        f["sql_errores"] = r.get("sql_errors_detected")
    elif tool == "doh_resolve":
        f["ips"] = r.get("ipv4")
    elif tool == "final_report":
        f["hallazgos"] = ["%s: %s" % (x.get("type"), x.get("detail")) for x in r.get("findings", [])]
    elif tool == "ad_roles":
        f["rol"] = r.get("rol")
        f["es_dc"] = r.get("es_dc")
        f["puertos_ad"] = r.get("puertos_ad")
    elif tool == "ad_kerberos":
        f["kerberos_usuarios"] = r.get("usuarios_validos")
        f["tickets_locales"] = r.get("tickets_locales")
        f["realm"] = r.get("realm")
    elif tool == "ntlm_info":
        f["ntlm_resumen"] = r.get("resumen")
        f["target_info"] = r.get("target_info")
    elif tool == "smb_shares":
        f["shares"] = r.get("shares")
        f["sysvol"] = r.get("sysvol")
    elif tool == "raptor_run":
        f["raptor_report"] = (r.get("report") or "")[-70:]
    if r.get("resumen"):
        f["resumen"] = r.get("resumen")
    if r.get("error"):
        f["error"] = str(r.get("error"))[:200]
    return f

async def build_context(db, plan: Plan) -> dict:
    """Contexto compacto y fiel: los resultados reales del plan (briefing y chat)."""
    tests = (await db.execute(
        select(TestItem).where(TestItem.plan_id == plan.id).order_by(TestItem.order)
    )).scalars().all()
    por_estado = {}
    for t in tests:
        por_estado[t.status] = por_estado.get(t.status, 0) + 1
    resultados, hallazgos = {}, []
    for t in tests:
        if t.status in ("pass", "fail") and (t.results_json or t.output):
            f = _facts(t)
            if f:
                resultados[t.title] = f
        r = t.results_json or {}
        if (r.get("tool") or "") == "final_report":
            hallazgos = [x.get("detail") for x in r.get("findings", []) if x.get("detail")]
    return {
        "plan": {"id": plan.id, "nombre": plan.name, "objetivo": plan.target,
                 "perfil": (getattr(plan, "profile", None) or "normal"),
                 "metodologia": plan.methodology, "profundidad": plan.depth, "estado": plan.status},
        "progreso": {"total": len(tests), "por_estado": por_estado},
        "hallazgos_informe": hallazgos,
        "resultados_por_prueba": resultados,
        "fallos": [{"prueba": t.title, "rc": t.returncode, "detalle": (t.error or (t.output or ""))[:200]}
                   for t in tests if t.status == "fail"],
    }


def _puertos(facts):
    return sorted({p for f in facts.values() for p in (f.get("puertos_abiertos") or []) if p is not None})

def _prioridades(ctx, facts, ports):
    prios = []
    if ctx["fallos"]:
        prios.append("Revisar pruebas fallidas: %s. Ejecútalas en solitario y mira la salida (suele ser herramienta ausente o conexión)."
                     % "; ".join("%s (rc=%s)" % (f["prueba"], f["rc"]) for f in ctx["fallos"][:3]))
    if 8080 in ports or 8443 in ports:
        alt = [p for p in (8080, 8443) if p in ports]
        prios.append("Servicios web alternativos abiertos (%s): repite cabeceras, rutas y tecnologías contra esos puertos; suelen estar menos vigilados."
                     % ", ".join(map(str, alt)))
    for f in facts.values():
        miss = f.get("cabeceras_faltantes") or []
        if miss:
            prios.append("Web sin endurecer (faltan %d cabeceras: %s%s): prueba clickjacking y revisa CSP/JS antes de explotar."
                         % (len(miss), ", ".join(miss[:3]), "..." if len(miss) > 3 else ""))
            break
    if any(f.get("sql_errores") for f in facts.values()):
        prios.append("Errores SQL visibles: confirma inyección (comilla simple, UNION SELECT) y saca la versión del gestor.")
    for f in facts.values():
        if f.get("tls_obsoletas"):
            prios.append("TLS anticuado (%s): prueba downgrade y cifrados débiles (POODLE/BEAST)." % ", ".join(f["tls_obsoletas"]))
        if f.get("cert_dias") is not None and 0 <= f["cert_dias"] < 30:
            prios.append("Certificado caduca en %s días: buen momento para phishing o suplantación del vhost." % f["cert_dias"])
    rutas = [r for f in facts.values() for r in (f.get("rutas") or [])]
    if rutas:
        prios.append("Rutas expuestas (%s): prueba credenciales por defecto, ficheros de backup y paneles de login." % ", ".join(rutas[:5]))
    for f in facts.values():
        if f.get("es_dc"):
            prios.append("Objetivo = Controlador de Dominio: aquí Pass-the-Hash/Overpass-the-Hash y el ticket krbtgt mueven todo el dominio; SYSVOL/GPO también viajan por 445.")
            break
    for f in facts.values():
        if f.get("ntlm_resumen"):
            prios.append("NTLM: %s. Con el hash NT (no hace falta la contraseña): Pass-the-Hash por 445/5985; firmado no lo bloquea, solo firma los paquetes." % f["ntlm_resumen"])
    for f in facts.values():
        if f.get("kerberos_usuarios"):
            prios.append("Kerberos: usuarios válidos %s. Password spraying suave (1 intento/usuario) no bloquea; y con cualquier cuenta: acceso directo." % ", ".join(f["kerberos_usuarios"][:5]))
    for f in facts.values():
        if f.get("shares"):
            prios.append("Shares SMB %s: IPC$ para enumerar; SYSVOL = DC (GPO y contraseñas cifradas: gpppassword); escritura = drop & ejecuta." % ", ".join(f["shares"][:5]))
    for f in facts.values():
        if f.get("raptor_resumen"):
            prios.append("RAPTOR: %s — informe agentic completo en results/plan_*/raptor_report.md." % (f["raptor_resumen"][:120]))
    if not prios:
        if ports:
            prios.append("Superficie mínima (solo %s): el juego está en la capa web — tecnologías, rutas y configuración." % ", ".join(map(str, ports)))
        else:
            prios.append("Sin resultados todavía: ejecuta el plan (botón «Ejecutar todo») y reabro el análisis en cuanto haya datos.")
    prios.append("Re-ejecuta tras cada cambio para que actualice este análisis; para más profundidad, genera el plan en profundidad 'standard/full'.")
    return prios


def _local_briefing(ctx) -> str:
    p, prog, facts = ctx["plan"], ctx["progreso"], ctx["resultados_por_prueba"]
    passed = prog["por_estado"].get("pass", 0)
    failed = prog["por_estado"].get("fail", 0)
    pending = prog["por_estado"].get("pending", 0) + prog["por_estado"].get("running", 0)
    ports = _puertos(facts)
    lines = ["## Briefing — %s" % p["nombre"], ""]
    lines.append("**Objetivo:** %s · **Perfil:** %s · **Metodología:** %s (%s)"
                 % (p["objetivo"], p["perfil"], p["metodologia"], p["profundidad"]))
    lines.append("**Ejecución:** %d pruebas → %d ✔ · %d ✘ · %d pendientes" % (prog["total"], passed, failed, pending))
    lines.append("")
    lines.append("### Hallazgos clave")
    if ctx["hallazgos_informe"]:
        for h in ctx["hallazgos_informe"][:8]:
            lines.append("- %s" % h)
    elif facts:
        if ports:
            lines.append("- Puertos abiertos: %s" % ", ".join(map(str, ports)))
        for title, f in facts.items():
            miss = f.get("cabeceras_faltantes")
            if miss:
                lines.append("- Web: faltan %d cabeceras de seguridad (%s)" % (len(miss), ", ".join(miss[:4])))
            if f.get("tecnologias"):
                lines.append("- Tecnologías: %s" % f["tecnologias"])
            if f.get("cert_dias") is not None:
                lines.append("- TLS: caduca en %s días; versiones: %s" % (f["cert_dias"], ", ".join(f.get("tls_versiones") or [])))
            if f.get("ips"):
                lines.append("- IPs: %s" % ", ".join(f["ips"]))
            if f.get("rol"):
                lines.append("- AD: %s" % f["rol"])
            if f.get("ntlm_resumen"):
                lines.append("- NTLM: %s" % f["ntlm_resumen"])
            if f.get("kerberos_usuarios") is not None:
                lines.append("- Kerberos: %s (tickets locales: %s)" % (", ".join(f["kerberos_usuarios"][:5]) or "ninguno", f.get("tickets_locales")))
            if f.get("shares") is not None:
                lines.append("- Shares: %s" % (", ".join(f["shares"][:6]) or "ninguna visible"))
            if f.get("raptor_resumen"):
                lines.append("- RAPTOR: %s" % f["raptor_resumen"])
    else:
        lines.append("- Sin resultados todavía: ejecuta el plan y vuelvo con el análisis.")
    lines.append("")
    lines.append("### Prioridades")
    for i, prio in enumerate(_prioridades(ctx, facts, ports), 1):
        lines.append("%d. %s" % (i, prio))
    return "\n".join(lines)

def _local_reply(ctx, question) -> str:
    q = (question or "").lower()
    facts = ctx["resultados_por_prueba"]
    ports = _puertos(facts)
    if any(k in q for k in ["puerto", "port", "abiert", "escan", "8443", "8080"]):
        if ports:
            extra = [p for p in ports if p not in (80, 443)]
            out = "**Puertos abiertos:** %s." % ", ".join(map(str, ports))
            if extra:
                out += " Los alternativos (%s) suelen estar menos vigilados: repite ahí cabeceras, rutas y banners." % ", ".join(map(str, extra))
            else:
                out += " Solo 80/443: la superficie es mínima; el juego está en la capa web."
            return out
        return "Aún no hay resultados del escáner de puertos: ejecuta «Escaneo lento de puertos» y vuelvo con el análisis."
    if any(k in q for k in ["web", "http", "cabecera", "header", "csp", "cookie", "clickjack"]):
        for f in facts.values():
            if f.get("cabeceras_faltantes") is not None:
                miss = f.get("cabeceras_faltantes") or []
                return ("**Web:** HTTP %s. Tecnologías: %s. Cookies: %s. Cabeceras de seguridad: %s." %
                        (f.get("http_status"), f.get("tecnologias") or "no evidentes", f.get("cookies") or "n/d",
                         ("faltan %d (%s)" % (len(miss), ", ".join(miss))) if miss else "completas"))
        return "Sin resultados web todavía: ejecuta «Cabeceras y tecnologías HTTP»."
    if any(k in q for k in ["tls", "ssl", "certificado", "cert", "https"]):
        for f in facts.values():
            if f.get("tls_versiones") is not None:
                if f.get("tls_obsoletas"):
                    extra = " Hay versiones obsoletas: prueba downgrade (POODLE/BEAST)."
                elif f.get("cert_dias") is not None and f["cert_dias"] < 30:
                    extra = " El certificado caduca pronto: momento perfecto para suplantación."
                else:
                    extra = " Sin puntos débiles evidentes: pasa a la capa aplicación."
                return ("**TLS:** versiones %s · cert caduca en %s días · emisor: %s.%s" %
                        (", ".join(f.get("tls_versiones") or []), f.get("cert_dias"),
                         (f.get("cert_emisor") or "n/d")[:80], extra))
        return "Sin análisis TLS todavía: ejecuta «Análisis TLS/SSL»."
    if any(k in q for k in ["error", "fallo", "fallid", "fail", "rojo"]):
        if ctx["fallos"]:
            return "**Fallos:** %s. Causas típicas: herramienta ausente (nmap), sin conexión o timeout. Ejecuta la prueba en solitario y revisa la salida." % "; ".join(
                "%s (rc=%s)" % (f["prueba"], f["rc"]) for f in ctx["fallos"][:3])
        return "Sin fallos: todas las pruebas ejecutadas han pasado. Buen momento para subir la profundidad o cambiar de objetivo."
    if any(k in q for k in ["informe", "report", "descarg", "evidencia", "export"]):
        return ("El informe consolidado (HTML) está en Resultados → «Informe HTML», y los resultados brutos se exportan en JSON. "
                "El fichero vive en results/plan_%d/informe.html dentro del proyecto." % ctx["plan"]["id"])
    if any(k in q for k in ["estrateg", "siguiente", "paso", "prioridad", "hago", "ahora", "recomienda"]):
        return _local_briefing(ctx)
    if any(k in q for k in ["kerberos", "klist", "ticket", "krbtgt", "as-req"]):
        for f in facts.values():
            if f.get("kerberos_usuarios") is not None:
                return ("**Kerberos (pasivo):** usuarios válidos vía AS-REQ: %s. Tickets locales: %s. "
                        "Siguiente: password spraying suave (1 intento/usuario) y, con cualquier hash, Pass-the-Hash sobre 445/5985."
                        % (", ".join(f["kerberos_usuarios"][:6]) or "ninguno", f.get("tickets_locales")))
        return "Sin resultados Kerberos: ejecuta «Windows-AD: Kerberos pasivo» (aparece en profundidad completa)."
    if any(k in q for k in ["ntlm", "pass-the-hash", "pth", "hash"]):
        for f in facts.values():
            if f.get("ntlm_resumen"):
                return ("**NTLM:** %s. Con el hash NT (no hace falta la contraseña): Pass-the-Hash por 445/5985; "
                        "firmado no lo bloquea, solo firma los paquetes." % f["ntlm_resumen"])
        return "Sin negociación NTLM todavía: ejecuta «Windows-AD: NTLM / Pass-the-Hash (pasivo)»."
    if any(k in q for k in ["smb", "compart", "share", "ipc"]):
        for f in facts.values():
            if f.get("shares") is not None:
                return ("**Shares SMB:** %s. IPC$ = enumeración; SYSVOL/NETLOGON = DC (GPO, gpppassword); "
                        "si hay escritura: drop & ejecuta." % (", ".join(f["shares"]) or "ninguna visible (restringido)"))
        return "Sin shares todavía: ejecuta «Windows-AD: comparticiones SMB»."
    if any(k in q for k in ["dominio", "controlador", "windows-ad", "dc"]):
        for f in facts.values():
            if f.get("rol"):
                return ("**Windows-AD:** %s (puertos: %s). %s"
                        % (f["rol"], ", ".join(map(str, f.get("puertos_ad") or [])),
                           "Es DC: todo Pass-the-Hash/Kerberos aquí mueve el dominio." if f.get("es_dc")
                           else "No parece DC: busca los DCs por DNS (SRV) o prueba otro objetivo."))
        return "Sin detección AD: ejecuta «Windows-AD: rol» — si el objetivo no es DC, también lo indica."
    if any(k in q for k in ["raptor", "explot", "motor"]):
        for f in facts.values():
            if f.get("raptor_resumen"):
                return ("**RAPTOR:** %s. Informe agentic completo: results/plan_%d/raptor_report.md; "
                        "misión: results/plan_%d/raptor_mission.md (sin CLI 'claude' queda preparada para lanzar a mano)."
                        % (f["raptor_resumen"], ctx["plan"]["id"], ctx["plan"]["id"]))
        return "RAPTOR no ejecutado aún: aparece en la fase «Explotación» (lo instala install.bat: third_party/raptor)."
    if any(k in q for k in ["hola", "buenas", "hey", "quien", "quién", "eres"]):
        return "Soy tu Companion: he leído todos los resultados de este plan. Pregúntame por **puertos, web, TLS, errores, informe** o pídeme **estrategia**."
    return "Pregúntame por **puertos, web, TLS, errores, informe o estrategia**. Mientras, aquí va mi análisis:\n\n" + _local_briefing(ctx)

def _ai_ctx(ctx) -> str:
    return json.dumps(ctx, ensure_ascii=False, default=str)


async def _ai_reply(ctx, history, question, kind="chat") -> str:
    claude = get_claude_service()
    conv = "\n".join("%s: %s" % (m["role"], (m["content"] or "")[:300]) for m in history) or "(sin conversación previa)"
    if kind == "briefing":
        task = ("Genera el briefing inicial para el pentester: estado, hallazgos clave (máx 5) "
                "y 3 prioridades numeradas. Sé concreto: usa los datos reales del contexto.")
    else:
        task = "El pentester te pregunta. Responde a su pregunta usando solo el contexto."
    prompt = ("CONTEXTO (JSON, resultados reales):\n%s\n\nCONVERSACIÓN PREVIA:\n%s\n\nTAREA: %s\nPREGUNTA: %s" %
              (_ai_ctx(ctx), conv, task, question or "(sin pregunta)"))
    return await claude.chat(prompt, system=COMPANION_SYSTEM, max_tokens=2000)


async def briefing(db, plan_id: int) -> dict:
    """Análisis inicial: estado, hallazgos clave y prioridades (IA si hay clave; local si no)."""
    plan = (await db.execute(select(Plan).where(Plan.id == plan_id))).scalar_one_or_none()
    if not plan:
        raise HTTPException(status_code=404, detail="Plan no encontrado")
    ctx = await build_context(db, plan)
    claude = get_claude_service()
    if claude.available():
        try:
            return {"mode": "ai", "reply": await _ai_reply(ctx, [], None, kind="briefing")}
        except Exception as exc:
            logger.warning("Companion IA no disponible (%s); analista local", exc)
    return {"mode": "local", "reply": _local_briefing(ctx)}


async def chat(db, plan_id: int, message: str) -> dict:
    """Conversación: guarda turno, responde con contexto de resultados + historial."""
    plan = (await db.execute(select(Plan).where(Plan.id == plan_id))).scalar_one_or_none()
    if not plan:
        raise HTTPException(status_code=404, detail="Plan no encontrado")
    ctx = await build_context(db, plan)
    rows = (await db.execute(
        select(CompanionMsg).where(CompanionMsg.plan_id == plan_id)
        .order_by(CompanionMsg.id.desc()).limit(12)
    )).scalars().all()
    history = [{"role": m.role, "content": m.content} for m in reversed(rows)]
    claude = get_claude_service()
    if claude.available():
        try:
            reply, mode = await _ai_reply(ctx, history, message, kind="chat"), "ai"
        except Exception as exc:
            logger.warning("Companion IA no disponible (%s); analista local", exc)
            reply, mode = _local_reply(ctx, message), "local"
    else:
        reply, mode = _local_reply(ctx, message), "local"
    db.add(CompanionMsg(plan_id=plan_id, role="user", content=message))
    db.add(CompanionMsg(plan_id=plan_id, role="assistant", content=reply))
    await db.commit()
    return {"mode": mode, "reply": reply}


async def history(db, plan_id: int) -> list:
    """Conversación previa del Companion para este plan (más antigua → más reciente)."""
    rows = (await db.execute(
        select(CompanionMsg).where(CompanionMsg.plan_id == plan_id).order_by(CompanionMsg.id)
    )).scalars().all()
    return [{"role": m.role, "content": m.content,
             "created_at": m.created_at.isoformat() if m.created_at else None} for m in rows]