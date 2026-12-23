"""Serializadores compartidos entre routers."""
from typing import Optional


def plan_out(p, stats: Optional[dict] = None, include_phases: bool = False):
    stats = stats or {}
    total = sum(stats.values())
    passed = stats.get("pass", 0)
    failed = stats.get("fail", 0)
    out = {
        "id": p.id,
        "name": p.name,
        "target": p.target,
        "scope": p.scope,
        "methodology": p.methodology,
        "depth": p.depth,
        "profile": (getattr(p, "profile", None) or "normal"),
        "objective": (getattr(p, "objective", None) or ""),
        "roe": getattr(p, "roe", None),
        "status": p.status,
        "summary": (p.summary or "")[:300],
        "created_at": p.created_at.isoformat() if p.created_at else None,
        "progress": {
            "total": total,
            "passed": passed,
            "failed": failed,
            "pending": max(0, total - passed - failed),
            "percent": int(100 * passed / total) if total else 0,
        },
    }
    if include_phases:
        out["phases"] = p.phases or []
    return out


def test_out(t, output_limit: int = 4000):
    return {
        "id": t.id,
        "plan_id": t.plan_id,
        "phase": t.phase,
        "order": t.order,
        "title": t.title,
        "description": t.description,
        "tool": t.tool,
        "command": t.command,
        "artifact_type": t.artifact_type,
        "artifact_id": t.artifact_id,
        "status": t.status,
        "returncode": t.returncode,
        "duration_ms": t.duration_ms,
        "output": (t.output or "")[:output_limit],
        "error": (t.error or "")[:2000],
        "results_json": t.results_json,
        "diagnosis": (getattr(t, "diagnosis", None) or "")[:1500],
        "healing": getattr(t, "healing", None),
    }


def art_out(a, include_source: bool = False):
    out = {
        "id": a.id,
        "plan_id": a.plan_id,
        "test_id": a.test_id,
        "name": a.name,
        "artifact_type": a.artifact_type,
        "language": a.language,
        "file_path": a.file_path,
        "generator": a.generator,
        "created_at": a.created_at.isoformat() if a.created_at else None,
    }
    if include_source:
        out["source_code"] = a.source_code or ""
    return out
