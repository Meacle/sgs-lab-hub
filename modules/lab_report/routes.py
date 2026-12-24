"""lab_report 空路由占位（Phase 0）。"""
from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/api/lab_report", tags=["lab_report"])


@router.get("/ping")
def ping() -> dict:
    return {"ok": True, "module": "lab_report", "phase": 0}
