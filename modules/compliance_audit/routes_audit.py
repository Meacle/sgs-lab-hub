"""合规核查、跨载体一致性稽核、历史记录、追问与 Word 导出路由。"""
from __future__ import annotations

import json
import time
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field

from core import db as core_db
from core import file_vault
from core.llm_gateway import LLMConfigError
from core.sse_runner import runner as core_sse_runner
from modules.compliance_audit import db
from modules.compliance_audit.services import batch_checker, llm_bridge, parsers, prompts, report

router = APIRouter(prefix="/api/compliance", tags=["compliance_audit"])


class CheckRequest(BaseModel):
    order_no: str = ""
    project: str = ""
    category: str = "manual"
    standard_id: int | None = None
    standard_ids: list[int] = Field(default_factory=list)
    standard_name: str = ""
    standard_content: str = ""
    file_refs: list[dict[str, Any]] = Field(default_factory=list)
    manual_text: str = ""
    page_ranges: str = ""
    mode: str = "text"
    spellcheck: bool = False
    red_flag_check: bool = False
    parent_id: int | None = None
    incremental: bool = True
    unlocked_clauses: list[str] = Field(default_factory=list)


class ProfileRequest(BaseModel):
    file_refs: list[dict[str, Any]] = Field(default_factory=list)


class ConsistencyCarrier(BaseModel):
    role: str = "manual"
    file_id: str = ""
    file_name: str = ""
    manual_text: str = ""
    range: str = ""


class ConsistencyAuditRequest(BaseModel):
    order_no: str = ""
    project: str = ""
    mode: str = "text"
    dimensions: list[str] | None = None
    custom_fields: list[str] = Field(default_factory=list)
    carriers: list[ConsistencyCarrier] = Field(default_factory=list)


class ReviewUpdateBody(BaseModel):
    items: list[dict[str, Any]] = Field(default_factory=list)


class ChatBody(BaseModel):
    question: str = Field(min_length=1)


def _hydrate_run(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if not row:
        return None
    out = dict(row)
    for k in ("result", "files", "file_refs", "standard_ids"):
        if isinstance(out.get(k), str):
            try:
                out[k] = json.loads(out[k] or ("{}" if k == "result" else "[]"))
            except Exception:
                out[k] = {} if k == "result" else []
    return out


def _hydrate_consistency(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if not row:
        return None
    out = dict(row)
    for k in ("result", "carriers", "custom_fields"):
        if isinstance(out.get(k), str):
            try:
                out[k] = json.loads(out[k] or ("{}" if k == "result" else "[]"))
            except Exception:
                out[k] = {} if k == "result" else []
    return out


# ---------------- manual / label check ----------------

@router.post("/check")
def run_check(body: CheckRequest) -> dict[str, Any]:
    try:
        cfg = llm_bridge.get_active_config()
    except LLMConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    try:
        res = batch_checker.run_check_sync(body.model_dump(), cfg)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    run = _hydrate_run(db.one("SELECT * FROM audit_runs WHERE id = ?", (res["id"],)))
    return {"ok": True, "item": run, "locked_pass_count": res["locked_pass_count"]}


@router.post("/check/stream")
def start_check_stream(body: CheckRequest) -> dict[str, Any]:
    try:
        cfg = llm_bridge.get_active_config()
    except LLMConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    rec = batch_checker.start_stream_check(body.model_dump(), cfg)
    return {"ok": True, "task_id": rec.task_id}


@router.get("/check/{task_id}/events")
async def stream_check_events(task_id: str) -> StreamingResponse:
    return StreamingResponse(
        core_sse_runner.stream_events(task_id),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/check/{task_id}/abort")
def abort_check(task_id: str) -> dict[str, Any]:
    return {"ok": core_sse_runner.cancel_task(task_id)}


@router.post("/profile")
def detect_product_profile(body: ProfileRequest) -> dict[str, Any]:
    try:
        cfg = llm_bridge.get_active_config()
    except LLMConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    sample = parsers.build_profile_sample_text(body.file_refs)
    if not sample.strip():
        raise HTTPException(status_code=400, detail="未能提取到用于配置画像的文本内容")
    content, _ = llm_bridge.chat_with_reasoning(
        cfg,
        str(cfg.get("model") or ""),
        [{"role": "system", "content": prompts.PRODUCT_PROFILE_PROMPT}, {"role": "user", "content": sample}],
    )
    parsed = llm_bridge.extract_generic_json(content) or {"profile": {}, "suggested_na_clauses": []}
    return {"ok": True, **parsed}


# ---------------- cross-carrier consistency audit ----------------

@router.get("/consistency/dimensions")
def get_consistency_dimensions() -> dict[str, Any]:
    return {"items": prompts.CONSISTENCY_DIMENSIONS}


@router.post("/consistency/audit")
def run_consistency_audit(body: ConsistencyAuditRequest) -> dict[str, Any]:
    if len(body.carriers) < 2:
        raise HTTPException(status_code=400, detail="请至少提供 2 份待比对的产品载体")
    try:
        cfg = llm_bridge.get_active_config()
    except LLMConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    # text_only 纯图片防呆拦截
    text_only = llm_bridge.is_text_only(cfg)
    has_image_only_carrier = False
    carrier_blocks: list[str] = []
    image_parts: list[dict[str, Any]] = []
    carrier_meta: list[dict[str, Any]] = []

    for c in body.carriers:
        text_val = c.manual_text.strip()
        fname = c.file_name or c.role
        if c.file_id:
            try:
                rec, path = file_vault.resolve_file_path(c.file_id)
                fname = rec.get("original_name") or fname
                if parsers.kind_of(path) == "image":
                    if text_only:
                        has_image_only_carrier = True
                    else:
                        image_parts.append({"type": "text", "text": f"【载体图片：{c.role} / {fname}】"})
                        image_parts.append({"type": "image_url", "image_url": {"url": parsers.encode_image_data_url(path)}})
                        text_val = text_val or f"[图片载体: {fname}]"
                else:
                    pages = parsers.extract_pages_for_files([{"id": c.file_id, "range": c.range}], include_typography=False)
                    extracted = "\n".join(p.get("raw_text") or p.get("text") or "" for p in pages).strip()
                    text_val = f"{text_val}\n{extracted}".strip()
            except FileNotFoundError:
                pass
        carrier_meta.append({"role": c.role, "file_id": c.file_id, "file_name": fname})
        carrier_blocks.append(f"### 载体 [{c.role}] ({fname})\n{text_val or '（无文本）'}")

    if has_image_only_carrier and text_only:
        raise HTTPException(
            status_code=400,
            detail="当前激活模型为纯文本模式（text_only），无法直接识别图片载体。请在顶栏切换支持视觉的多模态模型，或补充载体文本摘要。",
        )

    t0 = time.perf_counter()
    rules_text = db.get_prompt("consistency")
    selected_dims = body.dimensions if body.dimensions is not None else [d["key"] for d in prompts.CONSISTENCY_DIMENSIONS]
    sys_prompt = prompts.build_consistency_system_prompt(rules_text, selected_dims, body.custom_fields)
    user_text = "\n\n".join(carrier_blocks)
    user_content: Any = user_text if not image_parts else ([{"type": "text", "text": user_text}] + image_parts)

    content, reasoning = llm_bridge.chat_with_reasoning(
        cfg,
        str(cfg.get("model") or ""),
        [{"role": "system", "content": sys_prompt}, {"role": "user", "content": user_content}],
    )
    raw_obj = llm_bridge.extract_generic_json(content)
    normalized = llm_bridge.normalize_consistency_result(raw_obj) or {
        "summary": {"overall_comment": "模型未返回可解析 JSON", "total": 0, "conflict_count": 0, "partial_count": 0, "match_count": 0, "na_count": 0},
        "rows": [],
    }
    normalized["selected_dimensions"] = selected_dims
    normalized["custom_fields"] = body.custom_fields
    duration = time.perf_counter() - t0
    summary = normalized["summary"]

    order_no = body.order_no.strip()
    if order_no:
        core_db.upsert_order({"order_no": order_no, "product_name": body.project.strip() or order_no})

    aid = db.execute(
        """
        INSERT INTO consistency_audits(
            order_no, project, carriers, custom_fields, model, config_name, mode,
            result, raw, reasoning, conflict_count, partial_count, match_count, duration, created_at
        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            order_no,
            body.project.strip(),
            json.dumps(carrier_meta, ensure_ascii=False),
            json.dumps(body.custom_fields, ensure_ascii=False),
            str(cfg.get("model") or ""),
            str(cfg.get("name") or ""),
            "vision" if image_parts else "text",
            json.dumps(normalized, ensure_ascii=False),
            content[:100000],
            reasoning[:40000],
            int(summary.get("conflict_count") or 0),
            int(summary.get("partial_count") or 0),
            int(summary.get("match_count") or 0),
            round(duration, 2),
            db.now(),
        ),
    )
    return {"ok": True, "item": _hydrate_consistency(db.one("SELECT * FROM consistency_audits WHERE id = ?", (aid,)))}


@router.get("/consistency/audits")
def list_consistency_audits(order_no: str = Query(default="")) -> dict[str, Any]:
    if order_no.strip():
        rows = db.query("SELECT * FROM consistency_audits WHERE order_no = ? COLLATE NOCASE ORDER BY id DESC", (order_no.strip(),))
    else:
        rows = db.query("SELECT * FROM consistency_audits ORDER BY id DESC LIMIT 100")
    return {"items": [_hydrate_consistency(r) for r in rows]}


@router.get("/consistency/audits/{aid}")
def get_consistency_audit(aid: int) -> dict[str, Any]:
    row = _hydrate_consistency(db.one("SELECT * FROM consistency_audits WHERE id = ?", (aid,)))
    if not row:
        raise HTTPException(status_code=404, detail="跨载体稽核记录不存在")
    return {"ok": True, "item": row}


@router.delete("/consistency/audits/{aid}")
def delete_consistency_audit(aid: int) -> dict[str, Any]:
    db.execute("DELETE FROM consistency_audits WHERE id = ?", (aid,))
    return {"ok": True}


@router.get("/consistency/audits/{aid}/export")
def export_consistency_audit(aid: int) -> Response:
    row = _hydrate_consistency(db.one("SELECT * FROM consistency_audits WHERE id = ?", (aid,)))
    if not row:
        raise HTTPException(status_code=404, detail="记录不存在")
    data, fname = report.build_consistency_docx(row)
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="consistency.docx"; filename*=UTF-8\'\'{quote(fname)}'},
    )


# ---------------- history / review / chat / export ----------------

@router.get("/history")
def list_history(order_no: str = Query(default="")) -> dict[str, Any]:
    if order_no.strip():
        rows = db.query("SELECT * FROM audit_runs WHERE order_no = ? COLLATE NOCASE ORDER BY id DESC", (order_no.strip(),))
    else:
        rows = db.query("SELECT * FROM audit_runs ORDER BY id DESC LIMIT 100")
    return {"items": [_hydrate_run(r) for r in rows]}


@router.get("/history/{hid}")
def get_history_detail(hid: int) -> dict[str, Any]:
    row = _hydrate_run(db.one("SELECT * FROM audit_runs WHERE id = ?", (hid,)))
    if not row:
        raise HTTPException(status_code=404, detail="核查记录不存在")
    return {"ok": True, "item": row}


@router.delete("/history/{hid}")
def delete_history(hid: int) -> dict[str, Any]:
    db.execute("DELETE FROM audit_runs WHERE id = ?", (hid,))
    return {"ok": True}


@router.put("/history/{hid}/review")
def save_history_review(hid: int, body: ReviewUpdateBody) -> dict[str, Any]:
    row = _hydrate_run(db.one("SELECT * FROM audit_runs WHERE id = ?", (hid,)))
    if not row:
        raise HTTPException(status_code=404, detail="核查记录不存在")
    res = row.get("result") or {}
    res["items"] = body.items
    counts = {k.lower(): sum(1 for x in body.items if str(x.get("status")).upper() == k) for k in ("PASS", "PARTIAL", "FAIL", "NA")}
    res.setdefault("summary", {}).update({"total": len(body.items), **counts})
    db.execute(
        "UPDATE audit_runs SET result=?, pass_count=?, partial_count=?, fail_count=?, total=? WHERE id=?",
        (json.dumps(res, ensure_ascii=False), counts["pass"], counts["partial"], counts["fail"], len(body.items), hid),
    )
    return {"ok": True, "summary": res["summary"]}


@router.get("/history/{hid}/export")
def export_history_docx(hid: int) -> Response:
    row = _hydrate_run(db.one("SELECT * FROM audit_runs WHERE id = ?", (hid,)))
    if not row:
        raise HTTPException(status_code=404, detail="核查记录不存在")
    data, fname = report.build_audit_docx(row)
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="audit_report.docx"; filename*=UTF-8\'\'{quote(fname)}'},
    )


@router.get("/history/{hid}/chat")
def get_run_chat(hid: int) -> dict[str, Any]:
    return {"items": db.get_chat_messages(hid)}


@router.post("/history/{hid}/chat")
def ask_run_chat(hid: int, body: ChatBody) -> dict[str, Any]:
    run = _hydrate_run(db.one("SELECT * FROM audit_runs WHERE id = ?", (hid,)))
    if not run:
        raise HTTPException(status_code=404, detail="核查记录不存在")
    cfg = llm_bridge.get_active_config()
    pages = db.get_doc_pages(hid)
    context = "\n\n".join(f"[P.{p['page_no']}] {p['text'][:1500]}" for p in pages[:8])
    db.add_chat_message(hid, "user", body.question)
    answer, reasoning = llm_bridge.chat_with_reasoning(
        cfg,
        str(cfg.get("model") or ""),
        [
            {"role": "system", "content": "你是轻工合规审核专家，请仅基于本次核查记录与文档原文用简洁中文回答工程师追问。"},
            {"role": "user", "content": f"【核查结论】\n{json.dumps((run.get('result') or {}).get('summary') or {}, ensure_ascii=False)}\n\n【文档摘录】\n{context}\n\n【问题】{body.question}"},
        ],
    )
    db.add_chat_message(hid, "assistant", answer, reasoning)
    return {"ok": True, "answer": answer}


@router.delete("/history/{hid}/chat")
def clear_run_chat(hid: int) -> dict[str, Any]:
    db.clear_chat_messages(hid)
    return {"ok": True}
