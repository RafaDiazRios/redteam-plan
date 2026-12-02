"""Exportación del informe a PDF (reportlab). Funciona sin clave de IA."""
import asyncio
import io
import json
import logging
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

from fastapi import HTTPException
from sqlalchemy import select

from app.models.database import Plan, TestItem
from app.services.companion_service import _facts

logger = logging.getLogger(__name__)


def _latin(s, limit=None):
    """A texto seguro para las fuentes estándar del PDF (latin-1)."""
    if s is None:
        return ""
    s = str(s)
    if limit:
        s = s[:limit]
    return s.encode("latin-1", "replace").decode("latin-1")


def _esc(s, limit=None):
    return _latin(s, limit).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _build(plan, tests) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    now = datetime.now(timezone.utc).strftime("%d/%m/%Y %H:%M UTC")
    passed = sum(1 for t in tests if t.status == "pass")
    failed = sum(1 for t in tests if t.status == "fail")
    pending = len(tests) - passed - failed
    perfil = (getattr(plan, "profile", None) or "normal")
    hallazgos = []
    for t in tests:
        r = t.results_json or {}
        if (r.get("tool") or "") == "final_report":
            hallazgos = [x.get("detail") for x in r.get("findings", []) if x.get("detail")]

    ss = getSampleStyleSheet()
    h2 = ParagraphStyle("H2", parent=ss["Heading2"], textColor=colors.HexColor("#B91C1C"), spaceBefore=10)
    small = ParagraphStyle("Small", parent=ss["BodyText"], fontSize=8, leading=10)
    cell = ParagraphStyle("Cell", parent=small, spaceAfter=0)

    story = [
        Paragraph("RedTeam Plan — Informe de resultados", ss["Title"]),
        Spacer(1, 4),
        Paragraph("%s · objetivo: %s · perfil: %s · metodología: %s (%s)" %
                  (_esc(plan.name), _esc(plan.target), _esc(perfil), _esc(plan.methodology), _esc(plan.depth)),
                  ss["BodyText"]),
        Paragraph("Generado: %s · estado del plan: %s" % (now, _esc(plan.status)), small),
        Spacer(1, 10),
        Paragraph("Resumen ejecutivo", h2),
        Paragraph("%d pruebas: %d superadas, %d fallidas, %d pendientes. Alcance: %s" %
                  (len(tests), passed, failed, pending, _esc(plan.scope or "sin definir")), ss["BodyText"]),
    ]
    if (plan.summary or "").strip():
        story.append(Paragraph(_esc(plan.summary), small))
    story += [Paragraph("Hallazgos", h2)]
    if hallazgos:
        for h in hallazgos:
            story.append(Paragraph("• %s" % _esc(h), ss["BodyText"]))
    else:
        story.append(Paragraph("Sin hallazgos consolidados: ejecuta «Informe consolidado» (final_report) o pregunta al Companion.", ss["BodyText"]))

    # Tabla de pruebas
    data = [["#", "Prueba", "Herramienta", "Estado", "rc", "Dur.", "Detalle"]]
    for t in tests:
        estado = {"pass": "OK", "fail": "FALLO"}.get(t.status, t.status)
        dur = "%.1fs" % (t.duration_ms / 1000.0) if t.duration_ms is not None else "-"
        facts = _facts(t) if t.status in ("pass", "fail") else {}
        detalle = "; ".join("%s: %s" % (k, _latin(json.dumps(v, ensure_ascii=False, default=str)[:90]))
                            for k, v in facts.items() if k != "error")
        if t.error:
            detalle = (detalle + " | ERROR: " + _latin(t.error)[:100]).strip(" |")
        data.append([
            str(t.order), Paragraph(_esc(t.title), cell), _esc(t.tool or "-"), estado,
            "-" if t.returncode is None else str(t.returncode), dur, Paragraph(_esc(detalle), cell),
        ])
    if len(data) > 1:
        tabla = Table(data, colWidths=[8*mm, 42*mm, 24*mm, 16*mm, 9*mm, 12*mm, 71*mm], repeatRows=1)
        tabla.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#B91C1C")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 7),
            ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#9CA3AF")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F3F4F6")]),
        ]))
        story += [Paragraph("Pruebas", h2), tabla]
    else:
        story += [Paragraph("Pruebas", h2), Paragraph("Sin pruebas (plan vacío).", ss["BodyText"])]

    # Datos clave por prueba
    story += [Paragraph("Detalle (datos clave por prueba)", h2)]
    hay = False
    for t in tests:
        if t.status not in ("pass", "fail"):
            continue
        facts = _facts(t)
        if not facts:
            continue
        hay = True
        detalle = ", ".join("<b>%s</b>: %s" % (_esc(k), _esc(json.dumps(v, ensure_ascii=False, default=str)[:150]))
                            for k, v in facts.items() if k != "error")
        if facts.get("error"):
            detalle += ", <b>error</b>: %s" % _esc(facts["error"])
        story.append(Paragraph("<b>%s</b> — %s" % (_esc(t.title), detalle), small))
    if not hay:
        story.append(Paragraph("Sin resultados estructurados todavía: ejecuta el plan y vuelve a generar este informe.", ss["BodyText"]))

    story += [
        Spacer(1, 14),
        Paragraph("Generado por RedTeam Plan (reciclado de RedTeam Forge) · motor de explotación: RAPTOR (gadievron/raptor) · "
                  "solo uso autorizado; los resultados no certifican que el objetivo sea seguro.", small),
    ]
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4, leftMargin=14*mm, rightMargin=14*mm, topMargin=14*mm, bottomMargin=14*mm,
                      title="RedTeam Plan — %s" % _esc(plan.name), author="RedTeam Plan").build(story)
    return buf.getvalue()


async def build_pdf(db, plan_id: int) -> bytes:
    plan = (await db.execute(select(Plan).where(Plan.id == plan_id))).scalar_one_or_none()
    if not plan:
        raise HTTPException(status_code=404, detail="Plan no encontrado")
    tests = (await db.execute(
        select(TestItem).where(TestItem.plan_id == plan_id).order_by(TestItem.order)
    )).scalars().all()
    try:
        return await asyncio.to_thread(_build, plan, tests)
    except ImportError as exc:
        raise HTTPException(status_code=503, detail="Falta 'reportlab': reinstala dependencias (pip install -r requirements.txt). Detalle: %s" % exc)