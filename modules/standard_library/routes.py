"""standard_library 空路由占位（Phase 0）。"""
from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/api/standard_library", tags=["standard_library"])


@router.get("/ping")
def ping() -> dict:
    return {"ok": True, "module": "standard_library", "phase": 0}
