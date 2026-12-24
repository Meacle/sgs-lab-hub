"""sgs-lab-hub 主入口：初始化 core 底座并自动挂载 modules/* 插件。"""
from __future__ import annotations

import importlib
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from core import contracts, db, paths, routes as core_routes, updater


def discover_and_mount_modules(app: FastAPI) -> list[str]:
    """自动扫描 `modules/` 下所有包含 `public_api.py` 的业务模块并挂载路由与静态资源。"""
    contracts.clear_registered_modules()
    mounted: list[str] = []
    if not paths.MODULES_DIR.is_dir():
        return mounted

    for mod_dir in sorted(paths.MODULES_DIR.iterdir()):
        if not mod_dir.is_dir() or mod_dir.name.startswith(("_", ".")):
            continue
        public_api_file = mod_dir / "public_api.py"
        if not public_api_file.is_file():
            continue

        mod_name = mod_dir.name
        public_api = importlib.import_module(f"modules.{mod_name}.public_api")
        title = str(getattr(public_api, "MODULE_TITLE", mod_name))
        route_prefix = str(getattr(public_api, "ROUTE_PREFIX", f"/api/{mod_name}"))
        web_entry = f"/modules/{mod_name}/web/index.js"

        desc = contracts.ModuleDescriptor(
            name=mod_name,
            title=title,
            route_prefix=route_prefix,
            web_entry=web_entry,
            public_api=public_api,
            order_summary_fn=getattr(public_api, "get_order_summary", None),
            meta=dict(getattr(public_api, "MODULE_META", {}) or {}),
        )
        contracts.register_module(desc)

        if (mod_dir / "routes.py").is_file():
            routes_mod = importlib.import_module(f"modules.{mod_name}.routes")
            mod_router = getattr(routes_mod, "router", None)
            if mod_router is not None:
                app.include_router(mod_router)

        web_dir: Path = mod_dir / "web"
        if web_dir.is_dir():
            app.mount(
                f"/modules/{mod_name}/web",
                StaticFiles(directory=str(web_dir)),
                name=f"mod_{mod_name}_web",
            )
        mounted.append(mod_name)

    return mounted


def create_app() -> FastAPI:
    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> Any:
        paths.ensure_core_dirs()
        db.init_db()
        yield

    app = FastAPI(
        title="SGS Lab Hub",
        version=updater.get_version(),
        lifespan=lifespan,
    )

    paths.ensure_core_dirs()
    db.init_db()

    app.include_router(core_routes.router)
    discover_and_mount_modules(app)

    if paths.STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=str(paths.STATIC_DIR)), name="static")

    @app.get("/", include_in_schema=False)
    def serve_index() -> FileResponse:
        return FileResponse(str(paths.STATIC_DIR / "index.html"))

    return app


app = create_app()
