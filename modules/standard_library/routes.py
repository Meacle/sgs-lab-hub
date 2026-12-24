"""standard_library 模块聚合路由（全部挂载在 /api/library/*）。"""
from __future__ import annotations

from fastapi import APIRouter

from modules.standard_library import routes_agent, routes_diff, routes_library, routes_reading

router = APIRouter()
router.include_router(routes_library.router)
router.include_router(routes_diff.router)
router.include_router(routes_agent.router)
router.include_router(routes_reading.router)
