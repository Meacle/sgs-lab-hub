"""AI 智能提炼说明书/标签要求、上传文件提炼与一键入库路由。"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from core.llm_gateway import LLMConfigError
from core.sse_runner import runner as core_sse_runner
from modules.compliance_audit.services import llm_bridge, standard_extract

router = APIRouter(prefix="/api/compliance", tags=["compliance_standards"])


class ExtractLibraryBody(BaseModel):
    doc_id: str


class SaveExtractedBody(BaseModel):
    code: str = ""
    manual_code: str = ""
    label_code: str = ""
    prompt_addon: str = ""
    source_library_doc_id: str = ""
    source_name: str = ""
    manual_items: list[dict[str, Any]] = Field(default_factory=list)
    label_items: list[dict[str, Any]] = Field(default_factory=list)


@router.post("/standards/extract-from-library")
def extract_from_library(body: ExtractLibraryBody) -> dict[str, Any]:
    try:
        return standard_extract.extract_from_library(body.doc_id)
    except standard_extract.ExtractError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"提炼失败：{llm_bridge.friendly_error(exc)}") from exc


@router.post("/standards/extract-upload")
async def extract_upload(file: UploadFile = File(...)) -> dict[str, Any]:
    raw = await file.read()
    try:
        return standard_extract.extract_from_upload(file.filename or "upload.txt", raw)
    except standard_extract.ExtractError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"提炼失败：{llm_bridge.friendly_error(exc)}") from exc


@router.post("/standards/save-extracted")
def save_extracted(body: SaveExtractedBody) -> dict[str, Any]:
    try:
        return standard_extract.save_extracted_standards(body.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc



def _ensure_llm_config() -> None:
    try:
        llm_bridge.get_active_config()
    except LLMConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc) or llm_bridge.NO_CONFIG_MESSAGE) from exc


@router.post("/standards/extract-from-library-async")
def extract_from_library_async(body: ExtractLibraryBody) -> dict[str, Any]:
    doc_id = body.doc_id.strip()
    try:
        standard_extract.precheck_library(doc_id)
    except standard_extract.ExtractError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    _ensure_llm_config()

    def _worker(emit, cancel_event):
        res = standard_extract.extract_from_library(
            doc_id,
            progress_cb=lambda pct, msg: emit(pct, msg),
            cancel_event=cancel_event,
        )
        res["source_library_doc_id"] = doc_id
        return res

    rec = core_sse_runner.start_task(
        title=f"AI 提炼标准: {doc_id}",
        worker_fn=_worker,
        timeout_sec=3600,
        max_retries=0,
        module="compliance_audit",
        meta={"subTab": "standards"},
    )
    return {"ok": True, "task_id": rec.task_id}


@router.post("/standards/extract-upload-async")
async def extract_upload_async(file: UploadFile = File(...)) -> dict[str, Any]:
    filename = file.filename or "upload.txt"
    ext = Path(filename).suffix.lower()
    if ext not in standard_extract.SUPPORTED_EXTS:
        raise HTTPException(status_code=400, detail="不支持的文件格式，仅支持 .pdf、.docx、.txt、.md 文件")
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="上传文件为空")
    _ensure_llm_config()

    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=ext)
    try:
        tmp.write(raw)
        tmp.close()
    except Exception:
        tmp.close()
        try:
            os.unlink(tmp.name)
        except OSError:
            pass
        raise
    tmp_path = tmp.name

    def _worker(emit, cancel_event):
        try:
            data = Path(tmp_path).read_bytes()
            res = standard_extract.extract_from_upload(
                filename,
                data,
                progress_cb=lambda pct, msg: emit(pct, msg),
                cancel_event=cancel_event,
            )
            res["source_library_doc_id"] = ""
            return res
        finally:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

    try:
        rec = core_sse_runner.start_task(
            title=f"AI 上传提炼: {filename}",
            worker_fn=_worker,
            timeout_sec=3600,
            max_retries=0,
            module="compliance_audit",
            meta={"subTab": "standards"},
        )
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise
    return {"ok": True, "task_id": rec.task_id}


@router.get("/standards/extract-tasks/{task_id}")
def get_extract_task(task_id: str) -> dict[str, Any]:
    rec = core_sse_runner.get_task(task_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    return {"ok": True, "task": rec.snapshot()}