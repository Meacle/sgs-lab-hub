"""core.routes：共享底座 API（health / configs / orders / files / update / modules）。"""
from __future__ import annotations

import json
import time
import urllib.parse
from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel

from core import backup, contracts, db, file_vault, llm_gateway, security, sse_runner, updater

router = APIRouter(prefix="/api/core", tags=["core"])


class ApiConfigPayload(BaseModel):
    id: str | None = None
    name: str
    provider: str = "openai"
    base_url: str
    api_key: str | None = None
    model: str = ""
    route_group: str = ""
    text_only: bool = False
    is_active: bool = False
    clear_api_key: bool = False
    extra: dict[str, Any] = {}


class FetchModelsPayload(BaseModel):
    base_url: str = ""
    api_key: str | None = None
    config_id: str = ""


class SanitizationPayload(BaseModel):
    enabled: bool = False
    redact_email: bool = True
    redact_phone: bool = True
    custom_words: list[str] | str = []


class OrderPayload(BaseModel):
    order_no: str
    title: str = ""
    customer: str = ""
    product_name: str = ""
    status: str = "active"
    notes: str = ""
    meta: dict[str, Any] = {}


class UpdateConfigPayload(BaseModel):
    repo: str | None = None
    branch: str | None = None
    auto_check: bool | None = None


@router.get("/health")
def health() -> dict[str, Any]:
    mods = contracts.get_registered_modules()
    active_cfg = db.get_active_api_config()
    return {
        "ok": True,
        "app": "sgs-lab-hub",
        "version": updater.get_version(),
        "modules": list(mods.keys()),
        "active_model": (active_cfg or {}).get("model", ""),
        "active_security": security.classify_endpoint((active_cfg or {}).get("base_url", "")) if active_cfg else None,
    }


@router.get("/modules")
def list_modules() -> dict[str, Any]:
    mods = contracts.get_registered_modules()
    return {
        "items": [
            {
                "name": m.name,
                "title": m.title,
                "route_prefix": m.route_prefix,
                "web_entry": m.web_entry,
                "meta": m.meta,
            }
            for m in mods.values()
        ]
    }


# ---------------- configs (OpenAI / Magpie) ----------------

@router.get("/configs")
def list_configs() -> dict[str, Any]:
    items = db.list_api_configs(mask_secret=True)
    for item in items:
        item["security"] = security.classify_endpoint(item.get("base_url", ""))
    return {"items": items}


@router.post("/configs")
def save_config(payload: ApiConfigPayload) -> dict[str, Any]:
    try:
        saved = db.upsert_api_config(payload.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "item": {k: v for k, v in saved.items() if k != "api_key"}}

@router.post("/configs/fetch-models")
def fetch_models_unsaved(payload: FetchModelsPayload) -> dict[str, Any]:
    base_url = payload.base_url.strip()
    api_key = payload.api_key or ""
    if payload.config_id:
        saved = db.get_api_config(payload.config_id) or {}
        base_url = base_url or str(saved.get("base_url") or "").strip()
        if not api_key or "***" in api_key or "•" in api_key:
            api_key = str(saved.get("api_key") or "")
    if not base_url:
        raise HTTPException(status_code=400, detail="Base URL 不能为空")
    t0 = time.perf_counter()
    try:
        models = sorted({str(m).strip() for m in llm_gateway.list_models({"base_url": base_url, "api_key": api_key}) if str(m).strip()})
        return {
            "ok": True,
            "models": models,
            "message": f"连接成功，获取到 {len(models)} 个可用模型",
            "latency_ms": round((time.perf_counter() - t0) * 1000),
        }
    except Exception as exc:
        return {
            "ok": False,
            "models": [],
            "message": llm_gateway.friendly_error(exc),
            "latency_ms": round((time.perf_counter() - t0) * 1000),
        }


@router.get("/notices")
def get_notices() -> dict[str, Any]:
    return {"ok": True, "items": llm_gateway.drain_notices()}


@router.post("/configs/{config_id}/activate")
def activate_config(config_id: str) -> dict[str, Any]:
    try:
        saved = db.activate_api_config(config_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"ok": True, "item": {k: v for k, v in saved.items() if k != "api_key"}}


@router.delete("/configs/{config_id}")
def delete_config(config_id: str) -> dict[str, Any]:
    ok = db.delete_api_config(config_id)
    if not ok:
        raise HTTPException(status_code=404, detail="配置不存在")
    return {"ok": True}


@router.post("/configs/{config_id}/test")
def test_config_connection(config_id: str) -> dict[str, Any]:
    cfg = db.get_api_config(config_id)
    if not cfg:
        raise HTTPException(status_code=404, detail="配置不存在")
    return llm_gateway.test_connection(cfg)


@router.get("/configs/{config_id}/models")
def fetch_config_models(config_id: str) -> dict[str, Any]:
    cfg = db.get_api_config(config_id)
    if not cfg:
        raise HTTPException(status_code=404, detail="配置不存在")
    try:
        models = llm_gateway.list_models(cfg)
        return {"ok": True, "models": models}
    except Exception as exc:
        return {"ok": False, "models": [], "message": llm_gateway.friendly_error(exc)}


# ---------------- orders (Unified order hub) ----------------

@router.get("/orders")
def list_orders(q: str = Query(default=""), limit: int = Query(default=100, ge=1, le=500)) -> dict[str, Any]:
    items = db.list_orders(search=q, limit=limit)
    for item in items:
        item["modules"] = contracts.collect_order_summaries(item["order_no"])
    return {"items": items}


@router.post("/orders")
def save_order(payload: OrderPayload) -> dict[str, Any]:
    try:
        saved = db.upsert_order(payload.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    saved["modules"] = contracts.collect_order_summaries(saved["order_no"])
    return {"ok": True, "item": saved}


@router.get("/orders/{order_no}")
def get_order_detail(order_no: str) -> dict[str, Any]:
    order = db.get_order(order_no)
    if not order:
        raise HTTPException(status_code=404, detail=f"未找到单号：{order_no}")
    order["modules"] = contracts.collect_order_summaries(order_no)
    order["files"] = db.list_file_records(order_no=order_no, limit=100)
    return {"ok": True, "item": order}


@router.delete("/orders/{order_no}")
def delete_order(order_no: str) -> dict[str, Any]:
    ok = db.delete_order(order_no)
    if not ok:
        raise HTTPException(status_code=404, detail="单号不存在")
    return {"ok": True}


# ---------------- files (Vault + PDF caliper) ----------------

@router.post("/files/upload")
async def upload_file(
    file: UploadFile = File(...),
    order_no: str = Form(default=""),
    module: str = Form(default="core"),
) -> dict[str, Any]:
    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="上传文件为空")
    rec = file_vault.save_uploaded_file(
        content=content,
        original_name=file.filename or "unnamed.bin",
        order_no=order_no,
        module=module,
        mime_type=file.content_type or "",
    )
    return {"ok": True, "file": rec}


@router.get("/files")
def list_files(
    order_no: str = Query(default=""),
    module: str = Query(default=""),
    limit: int = Query(default=100, ge=1, le=500),
) -> dict[str, Any]:
    return {"items": db.list_file_records(order_no=order_no, module=module, limit=limit)}


@router.get("/files/{file_id}")
def get_file_info(file_id: str) -> dict[str, Any]:
    rec = db.get_file_record(file_id)
    if not rec:
        raise HTTPException(status_code=404, detail="文件不存在")
    return {"ok": True, "file": rec}


@router.get("/files/{file_id}/download")
def download_file(file_id: str) -> Response:
    try:
        rec, path = file_vault.resolve_file_path(file_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    encoded_name = urllib.parse.quote(rec["original_name"])
    return Response(
        content=path.read_bytes(),
        media_type=rec.get("mime_type") or "application/octet-stream",
        headers={"Content-Disposition": f"inline; filename*=UTF-8''{encoded_name}"},
    )


@router.get("/files/{file_id}/page/{page_no}/render")
def render_page(
    file_id: str,
    page_no: int,
    dpi: int = Query(default=160, ge=72, le=300),
    highlight: str = Query(default=""),
) -> Response:
    try:
        rec, path = file_vault.resolve_file_path(file_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if rec.get("ext") != ".pdf":
        raise HTTPException(status_code=400, detail="仅 PDF 文件支持按页渲染")
    try:
        png = file_vault.render_pdf_page(path, page_no, dpi=dpi, highlight_query=highlight)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return Response(content=png, media_type="image/png")


@router.get("/files/{file_id}/page/{page_no}/meta")
def pdf_page_meta(file_id: str, page_no: int) -> dict[str, Any]:
    try:
        rec, path = file_vault.resolve_file_path(file_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if rec.get("ext") != ".pdf":
        raise HTTPException(status_code=400, detail="仅 PDF 文件支持物理尺寸读取")
    try:
        return file_vault.get_pdf_page_meta(path, page_no)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/files/{file_id}/page/{page_no}/crop")
def pdf_page_crop(
    file_id: str,
    page_no: int,
    x0: float = Query(..., ge=0.0, le=1.0),
    y0: float = Query(..., ge=0.0, le=1.0),
    x1: float = Query(..., ge=0.0, le=1.0),
    y1: float = Query(..., ge=0.0, le=1.0),
    max_edge: int = Query(default=2000, ge=300, le=2400),
) -> Response:
    try:
        rec, path = file_vault.resolve_file_path(file_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if rec.get("ext") != ".pdf":
        raise HTTPException(status_code=400, detail="仅 PDF 文件支持局部高清裁切")
    try:
        png, meta = file_vault.render_pdf_page_crop(path, page_no, x0, y0, x1, y1, max_edge=max_edge)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return Response(
        content=png,
        media_type="image/png",
        headers={"X-Crop-Meta": json.dumps(meta, ensure_ascii=True)},
    )


# ---------------- tasks (SSE) ----------------

@router.get("/tasks/{task_id}")
def get_task_status(task_id: str) -> dict[str, Any]:
    rec = sse_runner.runner.get_task(task_id)
    if not rec:
        raise HTTPException(status_code=404, detail="任务不存在")
    return {"ok": True, "task": rec.snapshot()}


@router.post("/tasks/{task_id}/cancel")
def cancel_task(task_id: str) -> dict[str, Any]:
    ok = sse_runner.runner.cancel_task(task_id)
    if not ok:
        raise HTTPException(status_code=404, detail="任务不存在")
    return {"ok": True}


@router.get("/tasks/{task_id}/events")
async def stream_task_events(task_id: str) -> StreamingResponse:
    return StreamingResponse(
        sse_runner.runner.stream_events(task_id),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ---------------- update ----------------

@router.get("/update/status")
def update_status() -> dict[str, Any]:
    return updater.get_status()


@router.post("/update/check")
def update_check() -> dict[str, Any]:
    return updater.check_update()


@router.post("/update/config")
def update_save_config(payload: UpdateConfigPayload) -> dict[str, Any]:
    try:
        cfg = updater.save_config(payload.model_dump(exclude_none=True))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "config": cfg}


@router.post("/update/apply")
def update_apply() -> dict[str, Any]:
    try:
        return updater.apply_update(spawn_restart=True)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc) or "下载或应用更新失败，请检查网络代理后重试。") from exc


# ---------------- active jobs (global pill) ----------------

@router.get("/jobs/active")
def list_active_jobs(recent_sec: float = Query(default=300.0, ge=0.0, le=3600.0)) -> dict[str, Any]:
    return {"ok": True, "items": sse_runner.runner.list_active_tasks(recent_sec=recent_sec)}


# ---------------- security (sanitization settings) ----------------

@router.get("/security/settings")
def get_security_settings() -> dict[str, Any]:
    return {"ok": True, "settings": security.get_sanitization_settings()}


@router.put("/security/settings")
def save_security_settings(payload: SanitizationPayload) -> dict[str, Any]:
    saved = security.save_sanitization_settings(payload.model_dump())
    return {"ok": True, "settings": saved}


# ---------------- backup & restore (sqlite3.Connection.backup) ----------------

@router.get("/backup/export")
def export_backup(include_uploads: bool = Query(default=False)) -> Response:
    try:
        zip_bytes, filename = backup.export_backup_zip(include_uploads=include_uploads)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"备份导出失败：{exc}") from exc
    encoded = urllib.parse.quote(filename)
    return Response(
        content=zip_bytes,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"; filename*=UTF-8\'\'{encoded}',
            "X-Backup-Filename": encoded,
        },
    )


@router.post("/backup/restore")
async def restore_backup(file: UploadFile = File(...)) -> dict[str, Any]:
    raw = await file.read()
    try:
        return backup.restore_backup_zip(raw)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"恢复失败：{exc}") from exc
