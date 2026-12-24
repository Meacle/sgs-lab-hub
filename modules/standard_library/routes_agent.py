"""Standard Agent 路由（/api/library/agent/*）。"""
from __future__ import annotations

from typing import Any
import uuid

from core import file_vault
from core.sse_runner import runner
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from modules.standard_library.services import agent_export, standard_agent as sa
from modules.standard_library.services.llm_bridge import LLMConfigError

router = APIRouter(prefix="/api/library/agent", tags=["standard_library_agent"])


class SessionCreateBody(BaseModel):
    title: str = ""
    mode: str = "general"


class ChatBody(BaseModel):
    session_id: str | None = None
    message: str = Field(min_length=1, max_length=12000)
    mode: str = "general"
    doc_ids: list[str] | None = None


class ExportBody(BaseModel):
    format: str
    message_id: int | None = None
    session_id: str | None = None
    title: str | None = None
    spec: dict[str, Any] | None = None


@router.get("/sessions")
def agent_sessions():
    return {"items": sa.list_sessions()}


@router.post("/sessions")
def agent_create_session(body: SessionCreateBody):
    return {"session": sa.create_session(body.title, body.mode)}


@router.delete("/sessions/{sid}")
def agent_delete_session(sid: str):
    sa.delete_session(sid)
    return {"ok": True}


@router.post("/sessions/{sid}/clear")
def agent_clear_session(sid: str):
    if not sa.clear_session(sid):
        raise HTTPException(status_code=404, detail="会话不存在")
    return {"ok": True}


@router.get("/sessions/{sid}/messages")
def agent_messages(sid: str):
    if sa.get_session(sid) is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    return {"items": sa.list_messages(sid)}


@router.post("/chat")
def agent_chat(body: ChatBody):
    mode = body.mode if body.mode in sa.VALID_MODES else "general"
    try:
        sa.get_active_agent_config()
    except LLMConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc) or sa.MODEL_CONFIG_DETAIL) from exc

    sid = body.session_id or ""
    if not sid or sa.get_session(sid) is None:
        sess = sa.create_session(title=body.message.strip()[:20], mode=mode)
        sid = sess["id"]
    question = body.message.strip()

    def worker(emit: Any, cancel_event: Any) -> dict[str, Any]:
        return sa.run_chat_task(emit, cancel_event, sid, question, mode, body.doc_ids)

    rec = runner.start_task(f"标准 AI 解读：{question[:20]}", worker, timeout_sec=900, max_retries=0)
    return {"ok": True, "task_id": rec.task_id, "session_id": sid}


@router.post("/tasks/{task_id}/cancel")
def agent_cancel_task(task_id: str):
    if not runner.cancel_task(task_id):
        raise HTTPException(status_code=404, detail="任务不存在")
    return {"ok": True}


@router.post("/export")
def agent_export_route(body: ExportBody):
    fmt = str(body.format or "").strip().lower()
    if fmt not in {"xlsx", "docx"}:
        raise HTTPException(status_code=400, detail="format 只能是 xlsx 或 docx")

    message_id = body.message_id
    if body.spec is not None:
        if not isinstance(body.spec, dict):
            raise HTTPException(status_code=400, detail="spec 必须是 JSON 对象")
        spec = dict(body.spec)
        if body.title:
            spec["title"] = body.title[:200]
    else:
        if message_id is None and body.session_id:
            msgs = [m for m in sa.list_messages(body.session_id) if m["role"] == "assistant"]
            if msgs:
                message_id = msgs[-1]["id"]
        if message_id is None:
            raise HTTPException(status_code=400, detail="请提供 spec 或 message_id")
        try:
            spec, _meta = sa.build_spec_from_message(message_id, fmt, body.title or "")
        except KeyError:
            raise HTTPException(status_code=404, detail="消息不存在") from None

    try:
        if fmt == "xlsx":
            blob, row_count = agent_export.build_xlsx_bytes(spec)
            filename = f"标准快查表_{sa.now_stamp()}_{uuid.uuid4().hex[:4]}.xlsx"
        else:
            blob, row_count = agent_export.build_docx_bytes(spec)
            filename = f"标准解读报告_{sa.now_stamp()}_{uuid.uuid4().hex[:4]}.docx"
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    rec = file_vault.save_uploaded_file(content=blob, original_name=filename, module="standard_library")
    artifact = {
        "file_id": rec["id"],
        "filename": filename,
        "download_url": f"/api/core/files/{rec['id']}/download",
        "kind": fmt,
        "row_count": row_count,
    }
    if message_id is not None:
        sa.record_export_artifact(message_id, artifact)
    return {
        "ok": True,
        "file_id": rec["id"],
        "filename": filename,
        "download_url": artifact["download_url"],
        "kind": fmt,
        "row_count": row_count,
        "artifact": artifact,
    }
