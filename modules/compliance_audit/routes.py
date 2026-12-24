"""compliance_audit 聚合路由（统一挂载于 /api/compliance/*，无重复 /health）。"""
from __future__ import annotations

from fastapi import APIRouter

from modules.compliance_audit import db, routes_audit, routes_extract, routes_standards

router = APIRouter()
router.include_router(routes_standards.router)
router.include_router(routes_audit.router)
router.include_router(routes_extract.router)


@router.get("/api/compliance/health", tags=["compliance_audit"])
def compliance_health() -> dict:
    stds = db.query("SELECT COUNT(*) AS n FROM check_standards")
    runs = db.query("SELECT COUNT(*) AS n FROM audit_runs")
    return {
        "ok": True,
        "module": "compliance_audit",
        "standards_count": int(stds[0]["n"]) if stds else 0,
        "runs_count": int(runs[0]["n"]) if runs else 0,
    }
