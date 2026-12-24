"""标准/Protocol 对比路由（/api/library/diff/*），复用 core.file_vault 与 core.llm_gateway。"""
from __future__ import annotations

import json
import shutil
import uuid
import zipfile
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import Response, StreamingResponse
from openpyxl.utils.exceptions import InvalidFileException
from pydantic import BaseModel, Field

from core import file_vault, paths as core_paths
from modules.standard_library.db import (
    delete_comparison,
    get_comparison,
    list_comparisons,
    save_comparison,
    update_comparison_result,
    upsert_row_review,
)
from modules.standard_library.services.ai_jobs import cancel_job, stream_triage
from modules.standard_library.services.diff_engine import run_workbook_diff
from modules.standard_library.services.doc_diff_engine import run_standard_doc_diff
from modules.standard_library.services.doc_parser import inspect_standard_document
from modules.standard_library.services.excel_exporter import (
    export_diff_report_bytes,
    export_doc_diff_report_bytes,
)
from modules.standard_library.services.excel_parser import (
    inspect_workbook,
    match_sheets,
    parse_sheet_table,
)
from modules.standard_library.services.llm_bridge import (
    LLMConfigError,
    get_active_config,
    stream_interpret_diff,
)
from modules.standard_library.services.word_report import build_word_report_bytes

router = APIRouter(prefix="/api/library/diff", tags=["standard_library_diff"])

EXCEL_EXTS = {".xlsx", ".xlsm", ".xltx", ".xltm"}
DOC_EXTS = {".pdf", ".docx"}
EXCEL_READ_ERRORS = (ValueError, KeyError, OSError, zipfile.BadZipFile, InvalidFileException)
DOC_READ_ERRORS = (ValueError, KeyError, OSError, RuntimeError, zipfile.BadZipFile)


def _uploads_dir() -> Path:
    d = core_paths.get_module_data_dir("standard_library") / "diff_uploads"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _validate_excel_filename(filename: str | None, label: str) -> str:
    name = (filename or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail=f"{label}缺少文件名")
    ext = Path(name).suffix.lower()
    if ext == ".xls":
        raise HTTPException(status_code=400, detail=f"{label}为旧版 .xls 格式，请先另存为 .xlsx 后上传")
    if ext not in EXCEL_EXTS:
        raise HTTPException(status_code=400, detail=f"{label}仅支持 .xlsx / .xlsm 文件")
    return name


def _validate_doc_filename(filename: str | None, label: str) -> str:
    name = (filename or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail=f"{label}缺少文件名")
    ext = Path(name).suffix.lower()
    if ext not in DOC_EXTS:
        raise HTTPException(status_code=400, detail=f"{label}仅支持 .pdf / .docx 标准文档")
    return name


def _load_session_meta(session_id: str) -> dict[str, Any]:
    if not session_id or "/" in session_id or "\\" in session_id or ".." in session_id:
        raise HTTPException(status_code=400, detail="无效的会话 ID")
    meta_path = _uploads_dir() / session_id / "session.json"
    if not meta_path.is_file():
        raise HTTPException(status_code=404, detail="上传会话已过期或不存在，请重新上传文件")
    return json.loads(meta_path.read_text(encoding="utf-8"))


class SheetConfig(BaseModel):
    enabled: bool = True
    old_sheet: str = ""
    new_sheet: str = ""
    old_header_row: int | None = None
    new_header_row: int | None = None
    key_columns: list[str] = Field(default_factory=list)
    category_column: str = ""
    ignore_columns: list[str] = Field(default_factory=list)
    label: str = ""


class PreviewHeaderRequest(BaseModel):
    session_id: str
    side: str = Field(pattern="^(old|new)$")
    sheet_name: str
    header_row: int | None = None
    ignore_hidden: bool = True


class CompareRequest(BaseModel):
    session_id: str
    sheet_configs: list[SheetConfig]
    ignore_whitespace: bool = True
    ignore_newlines: bool = True
    ignore_hidden: bool = True
    fuzzy_threshold: float = 0.72


class DocCompareRequest(BaseModel):
    session_id: str
    crop_header_footer: bool = True
    header_ratio: float = 0.08
    footer_ratio: float = 0.08
    skip_toc: bool = True
    ignore_whitespace: bool = True
    ignore_newlines: bool = True
    renumber_threshold: float = 0.68
    ignore_standard_years: bool = True
    ignore_layout_noise: bool = True
    frequency_filter: bool = True


class RecompareRequest(BaseModel):
    sheet_configs: list[SheetConfig] | None = None
    ignore_whitespace: bool = True
    ignore_newlines: bool = True
    ignore_hidden: bool = True
    fuzzy_threshold: float = 0.72
    crop_header_footer: bool | None = None
    header_ratio: float | None = None
    footer_ratio: float | None = None
    skip_toc: bool | None = None
    renumber_threshold: float | None = None
    ignore_standard_years: bool | None = None
    ignore_layout_noise: bool | None = None
    frequency_filter: bool | None = None


class ReviewUpdateRequest(BaseModel):
    tag: str | None = None
    note: str | None = None


class TriageRequest(BaseModel):
    retry_failed_only: bool = False


def _save_to_vault(content: bytes, filename: str) -> dict[str, Any]:
    return file_vault.save_uploaded_file(content, filename, module="standard_library")


@router.post("/inspect")
async def inspect_uploaded_files(
    old_file: UploadFile = File(...),
    new_file: UploadFile = File(...),
    ignore_hidden: bool = True,
):
    old_name = _validate_excel_filename(old_file.filename, "旧版本（Baseline）")
    new_name = _validate_excel_filename(new_file.filename, "新版本（Target）")
    uploads_dir = _uploads_dir()
    session_id = uuid.uuid4().hex[:12]
    session_dir = uploads_dir / session_id
    session_dir.mkdir(parents=True, exist_ok=True)
    old_path = session_dir / f"old{Path(old_name).suffix.lower()}"
    new_path = session_dir / f"new{Path(new_name).suffix.lower()}"
    try:
        old_bytes = await old_file.read()
        new_bytes = await new_file.read()
        if not old_bytes or not new_bytes:
            raise HTTPException(status_code=400, detail="上传的 Excel 文件不能为空")
        old_path.write_bytes(old_bytes)
        new_path.write_bytes(new_bytes)
        old_info = inspect_workbook(old_path, ignore_hidden=ignore_hidden)
        new_info = inspect_workbook(new_path, ignore_hidden=ignore_hidden)
        old_info["filename"] = old_name
        new_info["filename"] = new_name
        sheet_matches = match_sheets(old_info["sheets"], new_info["sheets"])
    except HTTPException:
        shutil.rmtree(session_dir, ignore_errors=True)
        raise
    except EXCEL_READ_ERRORS as exc:
        shutil.rmtree(session_dir, ignore_errors=True)
        raise HTTPException(status_code=400, detail=f"Excel 文件无法读取：{str(exc)[:140]}") from exc

    meta = {
        "session_id": session_id,
        "old_filename": old_name,
        "new_filename": new_name,
        "old_file_path": str(old_path),
        "new_file_path": str(new_path),
        "old_size": len(old_bytes),
        "new_size": len(new_bytes),
    }
    (session_dir / "session.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    return {
        "session_id": session_id,
        "old": {**old_info, "size": len(old_bytes)},
        "new": {**new_info, "size": len(new_bytes)},
        "sheet_matches": sheet_matches,
    }


@router.post("/preview-header")
def preview_sheet_header(req: PreviewHeaderRequest):
    meta = _load_session_meta(req.session_id)
    file_path = meta["old_file_path"] if req.side == "old" else meta["new_file_path"]
    try:
        table = parse_sheet_table(file_path, req.sheet_name, header_row=req.header_row, ignore_hidden=req.ignore_hidden)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "sheet_name": table["sheet_name"],
        "header_row": table["header_row"],
        "headers": table["headers"],
        "row_count": len(table["rows"]),
        "recommended_keys": table["recommended_keys"],
        "recommended_category_col": table["recommended_category_col"],
        "preview_rows": table["rows"][:5],
    }


@router.post("/compare")
def compare_workbooks(req: CompareRequest):
    meta = _load_session_meta(req.session_id)
    configs = [c.model_dump() for c in req.sheet_configs if c.enabled and (c.old_sheet or c.new_sheet)]
    if not configs:
        raise HTTPException(status_code=400, detail="请至少勾选一组需要对比的工作表（Sheet）")
    try:
        summary, result = run_workbook_diff(
            old_file_path=meta["old_file_path"],
            new_file_path=meta["new_file_path"],
            sheet_configs=configs,
            ignore_whitespace=req.ignore_whitespace,
            ignore_newlines=req.ignore_newlines,
            fuzzy_threshold=req.fuzzy_threshold,
            ignore_hidden=req.ignore_hidden,
        )
    except EXCEL_READ_ERRORS as exc:
        raise HTTPException(status_code=400, detail=f"解析比对失败：{str(exc)[:140]}") from exc

    cid = uuid.uuid4().hex[:12]
    cmp_dir = _uploads_dir() / f"cmp_{cid}"
    cmp_dir.mkdir(parents=True, exist_ok=True)
    dst_old = cmp_dir / Path(meta["old_file_path"]).name
    dst_new = cmp_dir / Path(meta["new_file_path"]).name
    shutil.copy2(meta["old_file_path"], dst_old)
    shutil.copy2(meta["new_file_path"], dst_new)
    options = {
        "sheet_configs": configs,
        "ignore_whitespace": req.ignore_whitespace,
        "ignore_newlines": req.ignore_newlines,
        "ignore_hidden": req.ignore_hidden,
        "fuzzy_threshold": req.fuzzy_threshold,
    }
    save_comparison(meta["old_filename"], meta["new_filename"], str(dst_old), str(dst_new), options, summary, result, cid)
    return get_comparison(cid)


@router.post("/doc/inspect")
async def inspect_standard_docs(
    old_file: UploadFile = File(...),
    new_file: UploadFile = File(...),
    crop_header_footer: bool = True,
    header_ratio: float = 0.08,
    footer_ratio: float = 0.08,
    skip_toc: bool = True,
    frequency_filter: bool = True,
):
    old_name = _validate_doc_filename(old_file.filename, "旧版标准（Baseline）")
    new_name = _validate_doc_filename(new_file.filename, "新版标准（Target）")
    uploads_dir = _uploads_dir()
    session_id = uuid.uuid4().hex[:12]
    session_dir = uploads_dir / session_id
    session_dir.mkdir(parents=True, exist_ok=True)
    old_path = session_dir / f"old{Path(old_name).suffix.lower()}"
    new_path = session_dir / f"new{Path(new_name).suffix.lower()}"
    try:
        old_bytes = await old_file.read()
        new_bytes = await new_file.read()
        if not old_bytes or not new_bytes:
            raise HTTPException(status_code=400, detail="上传的标准文档不能为空")
        old_path.write_bytes(old_bytes)
        new_path.write_bytes(new_bytes)
        old_info = inspect_standard_document(
            old_path, crop_header_footer=crop_header_footer, header_ratio=header_ratio,
            footer_ratio=footer_ratio, skip_toc=skip_toc, frequency_filter=frequency_filter,
        )
        new_info = inspect_standard_document(
            new_path, crop_header_footer=crop_header_footer, header_ratio=header_ratio,
            footer_ratio=footer_ratio, skip_toc=skip_toc, frequency_filter=frequency_filter,
        )
        old_info["filename"] = old_name
        new_info["filename"] = new_name
    except HTTPException:
        shutil.rmtree(session_dir, ignore_errors=True)
        raise
    except DOC_READ_ERRORS as exc:
        shutil.rmtree(session_dir, ignore_errors=True)
        raise HTTPException(status_code=400, detail=f"标准文档解析失败：{str(exc)[:160]}") from exc

    meta = {
        "session_id": session_id, "mode": "doc",
        "old_filename": old_name, "new_filename": new_name,
        "old_file_path": str(old_path), "new_file_path": str(new_path),
        "old_size": len(old_bytes), "new_size": len(new_bytes),
    }
    (session_dir / "session.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    return {
        "session_id": session_id,
        "old": {**old_info, "size": len(old_bytes)},
        "new": {**new_info, "size": len(new_bytes)},
    }


@router.post("/doc/compare")
def compare_standard_docs(req: DocCompareRequest):
    meta = _load_session_meta(req.session_id)
    try:
        summary, result = run_standard_doc_diff(
            old_file_path=meta["old_file_path"], new_file_path=meta["new_file_path"],
            crop_header_footer=req.crop_header_footer, header_ratio=req.header_ratio,
            footer_ratio=req.footer_ratio, skip_toc=req.skip_toc,
            ignore_whitespace=req.ignore_whitespace, ignore_newlines=req.ignore_newlines,
            renumber_threshold=req.renumber_threshold, ignore_standard_years=req.ignore_standard_years,
            ignore_layout_noise=req.ignore_layout_noise, frequency_filter=req.frequency_filter,
        )
    except DOC_READ_ERRORS as exc:
        raise HTTPException(status_code=400, detail=f"标准文档条款比对失败：{str(exc)[:160]}") from exc

    cid = uuid.uuid4().hex[:12]
    cmp_dir = _uploads_dir() / f"cmp_{cid}"
    cmp_dir.mkdir(parents=True, exist_ok=True)
    dst_old = cmp_dir / Path(meta["old_file_path"]).name
    dst_new = cmp_dir / Path(meta["new_file_path"]).name
    shutil.copy2(meta["old_file_path"], dst_old)
    shutil.copy2(meta["new_file_path"], dst_new)
    options = req.model_dump(exclude={"session_id"})
    save_comparison(meta["old_filename"], meta["new_filename"], str(dst_old), str(dst_new), options, summary, result, cid, mode="doc")
    return get_comparison(cid)


@router.post("/comparisons/{comparison_id}/recompare")
def recompare_saved(comparison_id: str, req: RecompareRequest):
    comp = get_comparison(comparison_id)
    if comp is None:
        raise HTTPException(status_code=404, detail="未找到该历史对比记录")
    old_path = Path(comp.get("old_file_path") or "")
    new_path = Path(comp.get("new_file_path") or "")
    if not old_path.is_file() or not new_path.is_file():
        raise HTTPException(status_code=400, detail="原始上传文件已被清理，请重新上传对比")
    old_opts = comp.get("options") or {}
    if comp.get("mode") == "doc":
        opts = {
            "crop_header_footer": req.crop_header_footer if req.crop_header_footer is not None else old_opts.get("crop_header_footer", True),
            "header_ratio": req.header_ratio if req.header_ratio is not None else old_opts.get("header_ratio", 0.08),
            "footer_ratio": req.footer_ratio if req.footer_ratio is not None else old_opts.get("footer_ratio", 0.08),
            "skip_toc": req.skip_toc if req.skip_toc is not None else old_opts.get("skip_toc", True),
            "ignore_whitespace": req.ignore_whitespace,
            "ignore_newlines": req.ignore_newlines,
            "renumber_threshold": req.renumber_threshold if req.renumber_threshold is not None else old_opts.get("renumber_threshold", 0.68),
            "ignore_standard_years": req.ignore_standard_years if req.ignore_standard_years is not None else old_opts.get("ignore_standard_years", True),
            "ignore_layout_noise": req.ignore_layout_noise if req.ignore_layout_noise is not None else old_opts.get("ignore_layout_noise", True),
            "frequency_filter": req.frequency_filter if req.frequency_filter is not None else old_opts.get("frequency_filter", True),
        }
        try:
            summary, result = run_standard_doc_diff(old_file_path=old_path, new_file_path=new_path, **opts)
        except DOC_READ_ERRORS as exc:
            raise HTTPException(status_code=400, detail=f"标准文档重新比对失败：{str(exc)[:160]}") from exc
        preserved = (comp.get("result") or {}).get("ai_assessment")
        if preserved:
            result["ai_assessment"] = preserved
        update_comparison_result(comparison_id, options=opts, summary=summary, result=result)
        return get_comparison(comparison_id)

    configs = [c.model_dump() for c in req.sheet_configs] if req.sheet_configs is not None else (old_opts.get("sheet_configs") or [])
    if not configs:
        raise HTTPException(status_code=400, detail="缺少有效的工作表对比配置")
    try:
        summary, result = run_workbook_diff(
            old_file_path=old_path, new_file_path=new_path, sheet_configs=configs,
            ignore_whitespace=req.ignore_whitespace, ignore_newlines=req.ignore_newlines,
            fuzzy_threshold=req.fuzzy_threshold, ignore_hidden=req.ignore_hidden,
        )
    except EXCEL_READ_ERRORS as exc:
        raise HTTPException(status_code=400, detail=f"重新比对失败：{str(exc)[:140]}") from exc
    options = {
        "sheet_configs": configs, "ignore_whitespace": req.ignore_whitespace,
        "ignore_newlines": req.ignore_newlines, "ignore_hidden": req.ignore_hidden,
        "fuzzy_threshold": req.fuzzy_threshold,
    }
    update_comparison_result(comparison_id, options=options, summary=summary, result=result)
    return get_comparison(comparison_id)


@router.get("/comparisons")
def get_comparison_history(limit: int = 50):
    return {"items": list_comparisons(limit=limit)}


@router.get("/comparisons/{comparison_id}")
def get_comparison_detail(comparison_id: str):
    comp = get_comparison(comparison_id)
    if comp is None:
        raise HTTPException(status_code=404, detail="未找到该对比记录，可能已被删除")
    return comp


@router.delete("/comparisons/{comparison_id}")
def remove_comparison(comparison_id: str):
    comp = get_comparison(comparison_id)
    if comp is None:
        raise HTTPException(status_code=404, detail="未找到要删除的历史记录")
    delete_comparison(comparison_id)
    uploads_root = _uploads_dir().resolve()
    for key in ("old_file_path", "new_file_path"):
        p_str = comp.get(key) or ""
        if p_str:
            target_dir = Path(p_str).resolve().parent
            if target_dir.parent == uploads_root and target_dir != uploads_root:
                shutil.rmtree(target_dir, ignore_errors=True)
                break
    return {"ok": True, "id": comparison_id}


@router.put("/comparisons/{comparison_id}/reviews/{row_uid:path}")
def save_row_review(comparison_id: str, row_uid: str, req: ReviewUpdateRequest):
    if get_comparison(comparison_id) is None:
        raise HTTPException(status_code=404, detail="对比记录不存在")
    return upsert_row_review(comparison_id=comparison_id, row_uid=row_uid, tag=req.tag, note=req.note)


@router.get("/comparisons/{comparison_id}/export")
def export_comparison_excel(comparison_id: str):
    comp = get_comparison(comparison_id)
    if comp is None:
        raise HTTPException(status_code=404, detail="未找到对比记录，无法导出报告")
    if comp.get("mode") == "doc":
        xlsx_bytes, filename = export_doc_diff_report_bytes(comp)
        fallback = "standard_doc_diff_report.xlsx"
    else:
        xlsx_bytes, filename = export_diff_report_bytes(comp)
        fallback = "protocol_diff_report.xlsx"
    quoted = quote(filename, safe="")
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fallback}"; filename*=UTF-8\'\'{quoted}'},
    )


@router.get("/comparisons/{comparison_id}/export-docx")
def export_comparison_word(comparison_id: str):
    comp = get_comparison(comparison_id)
    if comp is None:
        raise HTTPException(status_code=404, detail="未找到对比记录，无法导出 Word 报告")
    try:
        payload, filename = build_word_report_bytes(comp)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Word 报告生成失败：{str(exc)[:160]}") from exc
    quoted = quote(filename, safe="")
    return Response(
        content=payload,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="revision_ai_report.docx"; filename*=UTF-8\'\'{quoted}'},
    )


@router.get("/comparisons/{comparison_id}/pdf-page")
def render_comparison_pdf_page(comparison_id: str, side: str, page: int, zoom: float = 1.6, highlight: str = ""):
    if side not in {"old", "new"}:
        raise HTTPException(status_code=400, detail="side 只能是 old 或 new")
    if page < 1 or page > 5000:
        raise HTTPException(status_code=400, detail="页码超出范围")
    comp = get_comparison(comparison_id)
    if comp is None or (comp.get("mode") or "") != "doc":
        raise HTTPException(status_code=404, detail="未找到标准文档对比记录")
    path = Path(comp.get("old_file_path") if side == "old" else comp.get("new_file_path") or "")
    if path.suffix.lower() != ".pdf" or not path.is_file():
        raise HTTPException(status_code=400, detail="该侧不是可预览的 PDF 原件")
    dpi = int(round(max(72.0, min(260.0, float(zoom) * 72.0))))
    try:
        png = file_vault.render_pdf_page(path, page, dpi=dpi, highlight_query=highlight)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return Response(content=png, media_type="image/png", headers={"Cache-Control": "private, max-age=300"})


def _find_row_context(comp: dict[str, Any], row_uid: str) -> dict[str, Any] | None:
    result = comp.get("result") or {}
    if comp.get("mode") == "doc":
        for c in result.get("clauses") or []:
            if c.get("row_uid") == row_uid:
                return c
        return None
    for sh in result.get("sheets") or []:
        for row in sh.get("rows") or []:
            if row.get("row_uid") == row_uid:
                return {
                    "sheet": sh.get("label") or sh.get("new_sheet") or sh.get("old_sheet") or "",
                    "category": row.get("category", ""),
                    "key_display": row.get("key_display", ""),
                    "status": row.get("status", ""),
                    "changed_columns": row.get("changed_columns") or [],
                    "old_cells": row.get("old_cells") or {},
                    "new_cells": row.get("new_cells") or {},
                }
    return None


@router.post("/comparisons/{comparison_id}/rows/{row_uid:path}/ai-interpret")
async def interpret_diff_row_stream(comparison_id: str, row_uid: str):
    comp = get_comparison(comparison_id)
    if comp is None:
        raise HTTPException(status_code=404, detail="未找到对比记录")
    row_ctx = _find_row_context(comp, row_uid)
    if row_ctx is None:
        raise HTTPException(status_code=404, detail="未找到指定的差异条目")
    try:
        cfg = get_active_config()
    except LLMConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    comp_mode = comp.get("mode") or "excel"

    async def event_generator():
        accumulated: list[str] = []
        try:
            async for chunk in stream_interpret_diff(row_context=row_ctx, mode=comp_mode, cfg=cfg):
                accumulated.append(chunk)
                yield f"data: {json.dumps({'type': 'chunk', 'text': chunk}, ensure_ascii=False)}\n\n"
            full_text = "".join(accumulated).strip()
            if full_text:
                upsert_row_review(comparison_id, row_uid, ai_summary=full_text)
            yield f"data: {json.dumps({'type': 'done', 'text': full_text}, ensure_ascii=False)}\n\n"
        except LLMConfigError as exc:
            yield f"data: {json.dumps({'type': 'error', 'message': str(exc)}, ensure_ascii=False)}\n\n"
        except Exception as exc:
            yield f"data: {json.dumps({'type': 'error', 'message': f'AI 解读中断：{str(exc)[:140]}'}, ensure_ascii=False)}\n\n"

    return StreamingResponse(event_generator(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.post("/comparisons/{comparison_id}/ai-triage")
async def triage_comparison(comparison_id: str, req: TriageRequest):
    comp = get_comparison(comparison_id)
    if comp is None:
        raise HTTPException(status_code=404, detail="未找到对比记录")
    try:
        cfg = get_active_config()
    except LLMConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    async def event_generator():
        try:
            async for frame in stream_triage(comp, cfg=cfg, retry_failed_only=req.retry_failed_only):
                yield frame
        except Exception as exc:
            yield f"data: {json.dumps({'type': 'error', 'message': f'AI 分级中断：{str(exc)[:160]}'}, ensure_ascii=False)}\n\n"

    return StreamingResponse(event_generator(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.post("/comparisons/{comparison_id}/ai-triage/cancel")
def cancel_triage(comparison_id: str, job_id: str):
    if get_comparison(comparison_id) is None:
        raise HTTPException(status_code=404, detail="未找到对比记录")
    return {"ok": cancel_job(job_id), "job_id": job_id}
