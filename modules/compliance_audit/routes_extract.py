"""AI 智能提炼说明书/标签要求、上传文件提炼与一键入库路由。"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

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
