"""compliance_audit 空路由占位（Phase 0）。"""
from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/api/compliance_audit", tags=["compliance_audit"])


@router.get("/ping")
def ping() -> dict:
    return {"ok": True, "module": "compliance_audit", "phase": 0}
