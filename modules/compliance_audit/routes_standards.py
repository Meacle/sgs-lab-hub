"""合规标准清单（含标准库内存级直连同步）、提示词管理与判标先例库路由。"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from pydantic import BaseModel

from modules.compliance_audit import db
from modules.compliance_audit.services import parsers, prompts
from modules.standard_library import public_api as sl_public_api

router = APIRouter(prefix="/api/compliance", tags=["compliance_standards"])


class StandardBody(BaseModel):
    code: str
    category: str = "manual"
    content: str
    note: str = ""
    source_library_doc_id: str = ""
    prompt_addon: str = ""


class SyncFromLibraryBody(BaseModel):
    doc_id: str
    category: str = "manual"
    filter_compliance_only: bool = True
    include_notes: bool = True
    clause_ids: list[int] | None = None
    code_override: str = ""


class PromptUpdateBody(BaseModel):
    content: str


class FeedbackRuleBody(BaseModel):
    standard_name: str = "*"
    category: str = "all"
    clause_pattern: str = ""
    ai_misjudgment: str = ""
    lab_rule: str
    expected_tendency: str = "GUIDANCE"
    enabled: bool = True


# ---------------- standards CRUD ----------------

@router.get("/standards")
def list_standards() -> dict[str, Any]:
    return {"items": db.query("SELECT * FROM check_standards ORDER BY updated_at DESC, id DESC")}


@router.post("/standards")
def create_standard(body: StandardBody) -> dict[str, Any]:
    ts = db.now()
    sid = db.execute(
        "INSERT INTO check_standards(code, category, content, note, source_library_doc_id, prompt_addon, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?)",
        (body.code.strip(), body.category, body.content, body.note, body.source_library_doc_id, body.prompt_addon or "", ts, ts),
    )
    return {"ok": True, "item": db.one("SELECT * FROM check_standards WHERE id = ?", (sid,))}


@router.put("/standards/{sid}")
def update_standard(sid: int, body: StandardBody) -> dict[str, Any]:
    if not db.one("SELECT id FROM check_standards WHERE id = ?", (sid,)):
        raise HTTPException(status_code=404, detail="标准不存在")
    db.execute(
        "UPDATE check_standards SET code=?, category=?, content=?, note=?, prompt_addon=?, updated_at=? WHERE id=?",
        (body.code.strip(), body.category, body.content, body.note, body.prompt_addon or "", db.now(), sid),
    )
    return {"ok": True, "item": db.one("SELECT * FROM check_standards WHERE id = ?", (sid,))}


@router.post("/standards/{sid}/copy")
def copy_standard(sid: int) -> dict[str, Any]:
    src = db.one("SELECT * FROM check_standards WHERE id = ?", (sid,))
    if not src:
        raise HTTPException(status_code=404, detail="标准不存在")
    ts = db.now()
    new_id = db.execute(
        "INSERT INTO check_standards(code, category, content, note, source_library_doc_id, prompt_addon, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?)",
        (f"{src['code']} (副本)", src["category"], src["content"], src["note"], src.get("source_library_doc_id") or "", src.get("prompt_addon") or "", ts, ts),
    )
    return {"ok": True, "item": db.one("SELECT * FROM check_standards WHERE id = ?", (new_id,))}


@router.delete("/standards/{sid}")
def delete_standard(sid: int) -> dict[str, Any]:
    db.execute("DELETE FROM check_standards WHERE id = ?", (sid,))
    return {"ok": True}


# ---------------- direct sync from standard_library.public_api ----------------

@router.get("/library-sync/standards")
def library_sync_list_standards() -> dict[str, Any]:
    return {"items": sl_public_api.list_available_standards()}


@router.get("/library-sync/clauses/{doc_id}")
def library_sync_preview_clauses(
    doc_id: str,
    filter_compliance_only: bool = Query(default=True),
    include_notes: bool = Query(default=True),
) -> dict[str, Any]:
    clauses = sl_public_api.get_standard_clauses(
        doc_id,
        filter_compliance_only=filter_compliance_only,
        include_notes=include_notes,
    )
    return {"items": clauses, "count": len(clauses)}


@router.post("/library-sync/commit")
def library_sync_commit(body: SyncFromLibraryBody) -> dict[str, Any]:
    standards = sl_public_api.list_available_standards()
    doc_meta = next((d for d in standards if d.get("doc_id") == body.doc_id), None)
    if not doc_meta:
        raise HTTPException(status_code=404, detail="标准库中未找到指定文档")

    clauses = sl_public_api.get_standard_clauses(
        body.doc_id,
        filter_compliance_only=body.filter_compliance_only,
        include_notes=body.include_notes,
    )
    if body.clause_ids:
        allow = {int(i) for i in body.clause_ids}
        clauses = [c for c in clauses if c.get("id") in allow]
    if not clauses:
        raise HTTPException(status_code=400, detail="没有符合筛选条件的条款可同步")

    blocks: list[str] = []
    notes_count = 0
    for c in clauses:
        header = f"{c.get('clause_no', '')} {c.get('title', '')}".strip()
        seg = f"{header}\n{c.get('content', '')}".strip()
        if body.include_notes and str(c.get("notes_text") or "").strip():
            notes_count += 1
            seg += f"\n[实验室批注] {c['notes_text']}"
        blocks.append(seg)

    code = (
        body.code_override.strip()
        or f"{doc_meta.get('standard_code') or ''} {doc_meta.get('version_label') or ''}".strip()
        or doc_meta.get("title")
        or body.doc_id
    )
    note = f"直连标准库同步（{len(clauses)} 条，含批注 {notes_count} 条）"
    ts = db.now()
    sid = db.execute(
        "INSERT INTO check_standards(code, category, content, note, source_library_doc_id, created_at, updated_at) VALUES(?,?,?,?,?,?,?)",
        (code, body.category, "\n\n".join(blocks), note, body.doc_id, ts, ts),
    )
    return {"ok": True, "item": db.one("SELECT * FROM check_standards WHERE id = ?", (sid,)), "clause_count": len(clauses), "notes_count": notes_count}


# ---------------- external snapshot fallback import (.zip / .json) ----------------

@router.post("/standards/import-snapshot")
async def import_external_snapshot(file: UploadFile = File(...)) -> dict[str, Any]:
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="上传文件为空")
    try:
        items = parsers.parse_external_snapshot_bytes(file.filename or "snapshot.json", raw)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"解析快照失败：{exc}") from exc
    if not items:
        raise HTTPException(status_code=400, detail="快照中未找到可导入的标准条款")
    ts = db.now()
    created = []
    for it in items:
        sid = db.execute(
            "INSERT INTO check_standards(code, category, content, note, source_library_doc_id, created_at, updated_at) VALUES(?,?,?,?,?,?,?)",
            (it["code"], it["category"], it["content"], it["note"], "", ts, ts),
        )
        created.append(db.one("SELECT * FROM check_standards WHERE id = ?", (sid,)))
    return {"ok": True, "count": len(created), "items": created}


# ---------------- prompts management ----------------

def _prompt_payload(cat: str) -> dict[str, Any]:
    if cat not in ("manual", "label", "consistency"):
        raise HTTPException(status_code=404, detail=f"未知提示词类别：{cat}")
    return {
        "category": cat,
        "content": db.get_prompt(cat),
        "default_content": prompts.DEFAULT_PROMPTS[cat],
        "is_default": db.is_default_prompt(cat),
        "schema_locked": True,
        "dimensions": prompts.CONSISTENCY_DIMENSIONS if cat == "consistency" else [],
    }


@router.get("/prompts/{cat}")
def get_prompt(cat: str) -> dict[str, Any]:
    return _prompt_payload(cat)


@router.put("/prompts/{cat}")
def update_prompt(cat: str, body: PromptUpdateBody) -> dict[str, Any]:
    if cat not in ("manual", "label", "consistency"):
        raise HTTPException(status_code=404, detail=f"未知提示词类别：{cat}")
    db.save_prompt(cat, body.content)
    return _prompt_payload(cat)


@router.post("/prompts/{cat}/reset")
def reset_prompt(cat: str) -> dict[str, Any]:
    if cat not in ("manual", "label", "consistency"):
        raise HTTPException(status_code=404, detail=f"未知提示词类别：{cat}")
    db.reset_prompt(cat)
    return _prompt_payload(cat)


# ---------------- feedback rules (lab precedent memory) ----------------

@router.get("/feedback-rules")
def list_feedback_rules(category: str = Query(default="")) -> dict[str, Any]:
    if category.strip():
        rows = db.query("SELECT * FROM feedback_rules WHERE category = ? OR category = 'all' ORDER BY id DESC", (category.strip(),))
    else:
        rows = db.query("SELECT * FROM feedback_rules ORDER BY id DESC")
    return {"items": rows}


@router.post("/feedback-rules")
def create_feedback_rule(body: FeedbackRuleBody) -> dict[str, Any]:
    ts = db.now()
    rid = db.execute(
        """
        INSERT INTO feedback_rules(standard_name, category, clause_pattern, ai_misjudgment, lab_rule, expected_tendency, enabled, created_at, updated_at)
        VALUES(?,?,?,?,?,?,?,?,?)
        """,
        (body.standard_name.strip() or "*", body.category, body.clause_pattern, body.ai_misjudgment, body.lab_rule.strip(), body.expected_tendency, 1 if body.enabled else 0, ts, ts),
    )
    return {"ok": True, "item": db.one("SELECT * FROM feedback_rules WHERE id = ?", (rid,))}


@router.put("/feedback-rules/{rid}")
def update_feedback_rule(rid: int, body: FeedbackRuleBody) -> dict[str, Any]:
    if not db.one("SELECT id FROM feedback_rules WHERE id = ?", (rid,)):
        raise HTTPException(status_code=404, detail="先例不存在")
    db.execute(
        """
        UPDATE feedback_rules SET standard_name=?, category=?, clause_pattern=?, ai_misjudgment=?, lab_rule=?, expected_tendency=?, enabled=?, updated_at=?
        WHERE id=?
        """,
        (body.standard_name.strip() or "*", body.category, body.clause_pattern, body.ai_misjudgment, body.lab_rule.strip(), body.expected_tendency, 1 if body.enabled else 0, db.now(), rid),
    )
    return {"ok": True, "item": db.one("SELECT * FROM feedback_rules WHERE id = ?", (rid,))}


@router.patch("/feedback-rules/{rid}/toggle")
def toggle_feedback_rule(rid: int) -> dict[str, Any]:
    row = db.one("SELECT id, enabled FROM feedback_rules WHERE id = ?", (rid,))
    if not row:
        raise HTTPException(status_code=404, detail="先例不存在")
    new_val = 0 if row["enabled"] else 1
    db.execute("UPDATE feedback_rules SET enabled=?, updated_at=? WHERE id=?", (new_val, db.now(), rid))
    return {"ok": True, "enabled": bool(new_val)}


@router.delete("/feedback-rules/{rid}")
def delete_feedback_rule(rid: int) -> dict[str, Any]:
    db.execute("DELETE FROM feedback_rules WHERE id = ?", (rid,))
    return {"ok": True}


@router.get("/feedback-rules/export")
def export_feedback_rules() -> dict[str, Any]:
    return {"items": db.query("SELECT standard_name, category, clause_pattern, ai_misjudgment, lab_rule, expected_tendency, enabled FROM feedback_rules ORDER BY id ASC")}


@router.post("/feedback-rules/import")
async def import_feedback_rules(file: UploadFile = File(...)) -> dict[str, Any]:
    import json

    raw = await file.read()
    data = json.loads(raw.decode("utf-8", errors="replace"))
    rows = data.get("items") if isinstance(data, dict) else (data if isinstance(data, list) else [])
    ts = db.now()
    count = 0
    for r in rows:
        if not isinstance(r, dict) or not str(r.get("lab_rule") or "").strip():
            continue
        db.execute(
            "INSERT INTO feedback_rules(standard_name, category, clause_pattern, ai_misjudgment, lab_rule, expected_tendency, enabled, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (str(r.get("standard_name") or "*"), str(r.get("category") or "all"), str(r.get("clause_pattern") or ""), str(r.get("ai_misjudgment") or ""), str(r.get("lab_rule")).strip(), str(r.get("expected_tendency") or "GUIDANCE"), 1 if r.get("enabled", True) else 0, ts, ts),
        )
        count += 1
    return {"ok": True, "count": count}
