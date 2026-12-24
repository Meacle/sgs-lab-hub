"""lab_report 模块路由（全部挂载在 /api/report/*，无重复 /health）。"""
from __future__ import annotations

import copy
import tempfile
import urllib.parse
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel, Field

from core import db as core_db
from core import file_vault
from modules.compliance_audit import public_api as ca_public_api
from modules.lab_report import db
from modules.lab_report.services.doc_converter import extract_document_text
from modules.lab_report.services.docx_exporter import export_combined_docx
from modules.lab_report.services.engine import (
    build_note_items,
    build_note_paragraphs,
    build_sample_description_lines,
    evaluate_linkage,
    suggest_bike_type,
)
from modules.lab_report.services.importer import (
    build_schema_deterministic,
    enrich_schema_with_llm,
    scan_reference_report,
    slice_master_docx,
)
from modules.lab_report.services.schema_loader import (
    TEMPLATES_DIR,
    delete_schema,
    duplicate_schema,
    list_standards,
    load_schema,
    sanitize_schema_id,
    save_schema,
)

router = APIRouter(prefix="/api/report", tags=["lab_report"])

_import_sessions: dict[str, dict[str, Any]] = {}


class PreviewPayload(BaseModel):
    standard_id: str = "cfr_1512"
    section_no: str = "1"
    sample: dict[str, Any] = Field(default_factory=dict)


class ReportCreatePayload(BaseModel):
    order_no: str = ""
    standard_id: str = "cfr_1512"
    standard_ids: list[str] | None = None
    report_no: str = ""
    sample_model: str = ""
    section_no: str = "1"
    sample: dict[str, Any] | None = None
    clause_results: dict[str, Any] | None = None
    standards_data: list[dict[str, Any]] | None = None


class ReportUpdatePayload(BaseModel):
    order_no: str = ""
    report_no: str = ""
    sample_model: str = ""
    section_no: str = "1"
    sample: dict[str, Any] = Field(default_factory=dict)
    clause_results: dict[str, Any] = Field(default_factory=dict)
    standards_data: list[dict[str, Any]] | None = None
    page_break_between: bool = False


class StandardSavePayload(BaseModel):
    schema_data: dict[str, Any]


class StandardDuplicatePayload(BaseModel):
    name: str = ""


def _build_default_clauses(schema: dict[str, Any], sample: dict[str, Any]) -> dict[str, Any]:
    evaluated = evaluate_linkage(sample, schema)
    return {
        k: {
            "result": info["result"],
            "see_note": bool(info.get("see_note", False)),
            "note_ref": info.get("note_ref"),
            "auto": info["auto"],
            "linked": info["linked"],
            "reason": info["reason"],
            "confirmed": not info["auto"],
        }
        for k, info in evaluated.items()
    }


def _init_standard_entry(standard_id: str) -> dict[str, Any]:
    schema = load_schema(standard_id)
    sample = copy.deepcopy(schema["default_sample"])
    return {"standard_id": standard_id, "sample": sample, "clause_results": _build_default_clauses(schema, sample)}


@router.get("/health")
def report_health() -> dict[str, Any]:
    return {"ok": True, "module": "lab_report", "standards": len(list_standards()), "reports": len(db.list_reports())}


# --- Cross-module read-only verdict lookup ---

@router.get("/compliance-verdict/{order_no}")
def get_order_compliance_verdict(order_no: str) -> dict[str, Any]:
    return {"ok": True, **ca_public_api.get_compliance_verdict_for_report(order_no)}


# --- Standards Schemas CRUD ---

@router.get("/standards")
def api_list_standards() -> list[dict[str, Any]]:
    return list_standards()


@router.get("/standards/{standard_id}")
def api_get_standard(standard_id: str) -> dict[str, Any]:
    try:
        return load_schema(standard_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Standard not found: {standard_id}") from exc


@router.post("/standards")
def api_save_standard(payload: StandardSavePayload) -> dict[str, Any]:
    try:
        return save_schema(payload.schema_data)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/standards/{standard_id}")
def api_update_standard(standard_id: str, payload: StandardSavePayload) -> dict[str, Any]:
    data = dict(payload.schema_data)
    data["schema_id"] = standard_id
    try:
        return save_schema(data)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/standards/{standard_id}/duplicate")
def api_duplicate_standard(standard_id: str, payload: StandardDuplicatePayload | None = None) -> dict[str, Any]:
    try:
        return duplicate_schema(standard_id, payload.name if payload else "")
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Standard not found: {standard_id}") from exc


@router.delete("/standards/{standard_id}")
def api_delete_standard(standard_id: str) -> dict[str, bool]:
    try:
        deleted = delete_schema(standard_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Standard not found: {standard_id}")
    return {"deleted": True}


# --- AI Standard Import Wizard (uses core.file_vault + core.llm_gateway) ---

@router.post("/standards/import/scan")
async def api_import_scan(file: UploadFile = File(...)) -> dict[str, Any]:
    fname = file.filename or "reference.docx"
    if not fname.lower().endswith(".docx"):
        raise HTTPException(status_code=400, detail="参考报告必须为 .docx 格式文件")
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="上传文件为空")
    file_vault.save_uploaded_file(raw, fname, module="lab_report")
    try:
        scanned = scan_reference_report(raw)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    sid = uuid.uuid4().hex[:12]
    if len(_import_sessions) >= 10:
        _import_sessions.pop(next(iter(_import_sessions)))
    _import_sessions[sid] = {"bytes": raw, "filename": fname, "blocks": scanned["blocks"]}
    return {
        "session_id": sid,
        "filename": fname,
        "blocks": [
            {k: b[k] for k in ("block_index", "section_no", "full_title", "code", "short_code", "suggested_id", "scorable_count", "readonly_count", "ratings")}
            for b in scanned["blocks"]
        ],
    }


@router.post("/standards/import/generate")
async def api_import_generate(
    session_id: str = Form(...),
    block_index: int = Form(...),
    target_schema_id: str = Form(default=""),
    use_llm: bool = Form(default=True),
    datasheet: UploadFile | None = File(default=None),
) -> dict[str, Any]:
    sess = _import_sessions.get(session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="导入会话已过期，请重新上传参考报告")
    blocks = sess["blocks"]
    if block_index < 0 or block_index >= len(blocks):
        raise HTTPException(status_code=400, detail="无效的标准区块索引")

    block_meta = copy.deepcopy(blocks[block_index])
    schema_id = sanitize_schema_id(target_schema_id or block_meta["suggested_id"])
    block_meta["suggested_id"] = schema_id

    ds_text = ""
    ds_status = "未上传 Datasheet"
    if datasheet is not None and datasheet.filename:
        suffix = Path(datasheet.filename).suffix.lower()
        tmp_dir = Path(tempfile.mkdtemp(prefix="sgs_ds_"))
        tmp_file = tmp_dir / f"upload{suffix}"
        try:
            content = await datasheet.read()
            file_vault.save_uploaded_file(content, datasheet.filename, module="lab_report")
            tmp_file.write_bytes(content)
            ds_text = await run_in_threadpool(extract_document_text, tmp_file)
            ds_status = f"已解析 {datasheet.filename}（{len(ds_text)} 字符）"
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        finally:
            tmp_file.unlink(missing_ok=True)
            try:
                tmp_dir.rmdir()
            except Exception:
                pass

    master_rel = f"templates/{schema_id}_master.docx"
    master_abs = TEMPLATES_DIR / f"{schema_id}_master.docx"
    TEMPLATES_DIR.mkdir(parents=True, exist_ok=True)
    slice_info = slice_master_docx(sess["bytes"], block_meta, master_abs)
    base_schema = build_schema_deterministic(block_meta, master_rel, datasheet_text=ds_text)
    preset = core_db.get_active_api_config() if use_llm else None
    final_schema, mode, detail = await run_in_threadpool(enrich_schema_with_llm, base_schema, block_meta, ds_text, preset)
    return {"schema": final_schema, "mode": mode, "detail": detail, "datasheet_status": ds_status, "master_bytes": slice_info["bytes"]}


# --- Preview & Reports CRUD + Export ---

@router.post("/preview")
def api_preview(payload: PreviewPayload) -> dict[str, Any]:
    try:
        schema = load_schema(payload.standard_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Standard not found: {payload.standard_id}") from exc
    sec = (payload.section_no or schema.get("default_section_no", "1")).strip().rstrip(".")
    return {
        "section_heading": f"{sec}. {schema['full_title']}" if sec else schema["full_title"],
        "header_position": schema.get("header_position", "before_title"),
        "description_lines": build_sample_description_lines(payload.sample, schema),
        "note_items": build_note_items(payload.sample, schema=schema),
        "note_paragraphs": build_note_paragraphs(payload.sample, schema=schema),
        "linkage": evaluate_linkage(payload.sample, schema),
        "suggested_bike_type": suggest_bike_type(payload.sample.get("max_saddle_height"))
        if schema.get("engine_mode", "cfr_1512") == "cfr_1512"
        else None,
    }


@router.get("/reports")
def api_list_reports(q: str = Query(default=""), standard_id: str = Query(default=""), order_no: str = Query(default="")) -> list[dict[str, Any]]:
    return db.list_reports(q=q, standard_id=standard_id, order_no=order_no)


@router.post("/reports")
def api_create_report(payload: ReportCreatePayload) -> dict[str, Any]:
    std_ids = payload.standard_ids if payload.standard_ids else [payload.standard_id]
    try:
        if payload.standards_data:
            stds_data = payload.standards_data
            first = stds_data[0]
            primary_id, primary_sample, primary_clauses = first["standard_id"], first["sample"], first["clause_results"]
        elif len(std_ids) == 1 and (payload.sample is not None or payload.clause_results is not None):
            primary_id = std_ids[0]
            schema = load_schema(primary_id)
            primary_sample = copy.deepcopy(payload.sample) if payload.sample is not None else copy.deepcopy(schema["default_sample"])
            primary_clauses = payload.clause_results if payload.clause_results is not None else _build_default_clauses(schema, primary_sample)
            stds_data = [{"standard_id": primary_id, "sample": primary_sample, "clause_results": primary_clauses}]
        else:
            stds_data = [_init_standard_entry(sid) for sid in std_ids]
            primary_id, primary_sample, primary_clauses = stds_data[0]["standard_id"], stds_data[0]["sample"], stds_data[0]["clause_results"]
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    return db.create_report(
        standard_id=primary_id,
        report_no=payload.report_no,
        sample_model=payload.sample_model,
        section_no=payload.section_no or "1",
        sample=primary_sample,
        clause_results=primary_clauses,
        standards_data=stds_data,
        order_no=payload.order_no,
    )


@router.get("/reports/{report_id}")
def api_get_report(report_id: str) -> dict[str, Any]:
    item = db.get_report(report_id)
    if not item:
        raise HTTPException(status_code=404, detail="Report not found")
    return item


@router.put("/reports/{report_id}")
def api_update_report(report_id: str, payload: ReportUpdatePayload) -> dict[str, Any]:
    updated = db.update_report(
        report_id=report_id,
        report_no=payload.report_no,
        sample_model=payload.sample_model,
        section_no=payload.section_no,
        sample=payload.sample,
        clause_results=payload.clause_results,
        standards_data=payload.standards_data,
        order_no=payload.order_no,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Report not found")
    return updated


@router.post("/reports/{report_id}/duplicate")
def api_duplicate_report(report_id: str) -> dict[str, Any]:
    dup = db.duplicate_report(report_id)
    if not dup:
        raise HTTPException(status_code=404, detail="Report not found")
    return dup


@router.delete("/reports/{report_id}")
def api_delete_report(report_id: str) -> dict[str, bool]:
    if not db.delete_report(report_id):
        raise HTTPException(status_code=404, detail="Report not found")
    return {"deleted": True}


@router.post("/reports/{report_id}/export")
def api_export_report(report_id: str, payload: ReportUpdatePayload | None = None) -> Response:
    page_break = False
    if payload is not None:
        page_break = bool(payload.page_break_between)
        rep = db.update_report(
            report_id=report_id,
            report_no=payload.report_no,
            sample_model=payload.sample_model,
            section_no=payload.section_no,
            sample=payload.sample,
            clause_results=payload.clause_results,
            standards_data=payload.standards_data,
            order_no=payload.order_no,
        )
    else:
        rep = db.get_report(report_id)
    if not rep:
        raise HTTPException(status_code=404, detail="Report not found")

    stds_data = rep.get("standards_data") or [
        {"standard_id": rep["standard_id"], "sample": rep["sample"], "clause_results": rep["clause_results"]}
    ]
    items = [(entry, load_schema(entry["standard_id"])) for entry in stds_data]
    report_meta = {"report_no": rep["report_no"], "sample_model": rep["sample_model"], "section_no": rep["section_no"]}
    docx_bytes, filename = export_combined_docx(items, report_meta, page_break_between=page_break)
    db.mark_exported(report_id, filename)
    file_vault.save_uploaded_file(docx_bytes, filename, order_no=rep.get("order_no") or "", module="lab_report")

    ascii_fallback = filename.encode("ascii", "ignore").decode("ascii") or "TestResults.docx"
    utf8_quoted = urllib.parse.quote(filename)
    return Response(
        content=docx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={
            "Content-Disposition": f'attachment; filename="{ascii_fallback}"; filename*=UTF-8\'\'{utf8_quoted}',
            "X-Export-Filename": utf8_quoted,
        },
    )
