"""阅读增强路由：缺册雷达、多跳检索、AI 翻译缓存、避坑便利贴。"""
from __future__ import annotations

from typing import Any

from core import llm_gateway
from core.sse_runner import runner
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from modules.standard_library.db import _connect, init_db
from modules.standard_library.services.ai2_store import doc_references, reference_radar
from modules.standard_library.services.library_service.notes import add_sticky_note, list_sticky_notes
from modules.standard_library.services.llm_bridge import LLMConfigError, get_active_config
from modules.standard_library.services.multihop import multihop_search
from modules.standard_library.services.standard_agent import MODEL_CONFIG_DETAIL
from modules.standard_library.services.translation import translate_clause_text

router = APIRouter(prefix="/api/library", tags=["standard_library_reading"])


class MultihopBody(BaseModel):
    query: str = Field(min_length=1, max_length=4000)
    doc_ids: list[str] | None = None
    limit: int = Field(default=20, ge=1, le=100)


class TranslateBatchBody(BaseModel):
    clause_ids: list[int] = Field(default_factory=list, max_length=2000)


class StickyNoteBody(BaseModel):
    doc_id: str
    clause_no: str = ""
    clause_id: int | None = None
    tag: str = ""
    content: str = ""
    standard_code: str = ""


@router.get("/reference-radar")
def library_reference_radar():
    return {"items": reference_radar()}


@router.get("/documents/{doc_id}/references")
def library_doc_references(doc_id: str):
    result = doc_references(doc_id)
    if result is None:
        raise HTTPException(status_code=404, detail="标准库中没有这份文档")
    items, summary = result
    return {
        "items": items,
        "green": summary["green"],
        "red": summary["red"],
        "green_items": summary["green_items"],
        "red_items": summary["red_items"],
        "sibling_summary": summary["sibling_summary"],
    }


@router.post("/multihop/search")
def library_multihop_search(body: MultihopBody):
    return multihop_search(body.query, doc_ids=body.doc_ids, limit=body.limit)


@router.post("/clauses/{clause_id}/translate")
def library_translate_clause(clause_id: int):
    init_db()
    with _connect() as conn:
        row = conn.execute(
            "SELECT id, content, translation_zh FROM library_clauses WHERE id = ?",
            (clause_id,),
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="条款不存在")
    cached_zh = str(row["translation_zh"] or "").strip()
    if cached_zh:
        return {"ok": True, "clause_id": clause_id, "translation_zh": cached_zh, "cached": True}

    try:
        cfg = get_active_config()
    except LLMConfigError as exc:
        raise HTTPException(status_code=400, detail=MODEL_CONFIG_DETAIL or str(exc)) from exc
    try:
        zh = translate_clause_text(row["content"] or "", cfg)
    except Exception as exc:
        try:
            msg = llm_gateway.friendly_error(exc)
        except Exception:
            msg = str(exc)[:200]
        raise HTTPException(status_code=400, detail=msg or "翻译失败") from exc
    if not zh:
        raise HTTPException(status_code=400, detail="模型未返回译文，请重试")
    with _connect() as conn:
        conn.execute("UPDATE library_clauses SET translation_zh = ? WHERE id = ?", (zh, clause_id))
    return {"ok": True, "clause_id": clause_id, "translation_zh": zh, "cached": False}


@router.post("/clauses/translate-batch")
def library_translate_batch(body: TranslateBatchBody):
    ids = list(dict.fromkeys(int(i) for i in body.clause_ids))

    def worker(emit: Any, cancel_event: Any) -> dict[str, Any]:
        translations: dict[str, str] = {}
        cache_hits = 0
        translated = 0
        total = len(ids)
        cfg: dict[str, Any] | None = None
        emit(0, f"正在翻译第 0/{total} 条（命中缓存 0 条）...")
        for idx, cid in enumerate(ids, start=1):
            if cancel_event.is_set():
                break
            with _connect() as conn:
                row = conn.execute(
                    "SELECT id, content, translation_zh FROM library_clauses WHERE id = ?",
                    (cid,),
                ).fetchone()
            zh = ""
            if row is not None and str(row["translation_zh"] or "").strip():
                zh = row["translation_zh"]
                cache_hits += 1
            elif row is not None:
                if cfg is None:
                    try:
                        cfg = get_active_config()
                    except LLMConfigError as exc:
                        raise RuntimeError(MODEL_CONFIG_DETAIL) from exc
                try:
                    zh = translate_clause_text(row["content"] or "", cfg)
                except Exception as exc:
                    try:
                        msg = llm_gateway.friendly_error(exc)
                    except Exception:
                        msg = str(exc)[:200]
                    raise RuntimeError(msg or f"第 {cid} 条翻译失败") from exc
                with _connect() as conn:
                    conn.execute("UPDATE library_clauses SET translation_zh = ? WHERE id = ?", (zh, cid))
                translated += 1
            if row is not None:
                translations[str(cid)] = zh
            emit(min(99.0, round(idx / max(1, total) * 100, 2)), f"正在翻译第 {idx}/{total} 条（命中缓存 {cache_hits} 条）...")

        emit(100, f"批量翻译完成（命中缓存 {cache_hits} 条，新翻译 {translated} 条）")
        return {
            "ok": True,
            "translations": translations,
            "cache_hits": cache_hits,
            "translated": translated,
        }

    rec = runner.start_task("条款批量 AI 翻译", worker, timeout_sec=900, max_retries=0)
    return {"ok": True, "task_id": rec.task_id}


@router.post("/sticky-notes")
@router.post("/agent/sticky-notes")
def library_create_sticky_note(body: StickyNoteBody):
    if not body.content.strip():
        raise HTTPException(status_code=400, detail="便利贴内容不能为空")
    try:
        note = add_sticky_note(
            body.doc_id,
            content=body.content,
            clause_no=body.clause_no,
            clause_id=body.clause_id,
            tag=body.tag,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="标准库中没有这份文档或条款不存在") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "note": note}


@router.get("/sticky-notes")
def library_list_sticky_notes(doc_id: str = ""):
    return {"items": list_sticky_notes(doc_id or None)}
