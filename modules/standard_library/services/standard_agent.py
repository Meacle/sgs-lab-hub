"""Standard Agent：会话持久化、异步流式问答任务、引用溯源与确定性导出组装。"""
from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
import re
import uuid
from typing import Any

from core import file_vault, llm_gateway
from core.db import get_file_record
from modules.standard_library.db import _connect, _now_iso, init_db
from modules.standard_library.services import agent_export
from modules.standard_library.services.llm_bridge import NO_CONFIG_MESSAGE, LLMConfigError, get_active_config
from modules.standard_library.services.multihop import multihop_search

MODEL_CONFIG_DETAIL = "请先在顶栏模型切换器或【全局设置】启用模型配置"
VALID_MODES = {"hop", "compare", "explain", "general"}

COMMON_RULES = (
    "你是 SGS 实验室资深标准工程师。严格规则：\n"
    "1. 所有力值、载荷、循环次数、频率、温度、尺寸公差等具体数值只能来自下方上下文给出的标准原文与 Markdown 原表，"
    "严禁使用记忆或行业常识补数值。\n"
    "2. 若上下文列出 missing_standards 或标注缺少某分册，必须明确写出缺少该分册，相关数值写“待补充标准原文后确认”，绝不编造。\n"
    "3. 每条关键结论后用 [标准号, Clause 条款号, P.页码] 标注出处。\n"
    "4. 使用清晰、专业的中文回答，保留 Markdown 表格原貌要点。\n"
)

MODE_PROMPTS = {
    "hop": (
        "【模式：嵌套穿透查数】严格按以下固定五段小标题输出（不得缺段）：\n"
        "① **要求来源**：哪本标准哪条提出测试要求；\n"
        "② **方法来源**：具体试验方法条款/分册；\n"
        "③ **分车型/等级参数矩阵**：用 Markdown 表格列出 车型/等级 × 力值 × 次数 × 频率 × 加载方向，并附标准原表要点；\n"
        "④ **隐蔽前置条件**：公差/夹具/频率/预加载/环境等；\n"
        "⑤ **合格判据**。每条注明 [标准号, Clause X, P.页码]。"
    ),
    "compare": (
        "【模式：一测多标打印级快查表】跨多套标准按「部件 × 测试项 × 适用车型」合并比对（Markdown 表格），"
        "单独成段明确标注 **测严盖宽（较严项）**（哪些标准更严、如何包络，适用处用红黄警示思维标出）与 "
        "**不可合并项（夹具/工况差异）**（为什么不能合并），所有行列明出处。"
    ),
    "explain": (
        "【模式：术语/条款防瞎判白话解读】严格按以下 4 段小标题输出：\n"
        "① **实物长啥样（大白话）**\n"
        "② **为什么测这条（失效机理）**\n"
        "③ **适用性红线（何时判 `N/A`、何时必测，防闭眼打 PASS）**\n"
        "④ **现场 3 秒辨别法**\n"
        "语言通俗、面向一线检测工程师，但数值与适用红线仍只能取自原文。"
    ),
    "general": "【模式：通用标准问答】基于检索到的标准原文直接回答问题并标注出处；原文不足就明确说“当前检索原文未覆盖/不知道”。",
}


def get_active_agent_config() -> dict[str, Any]:
    try:
        return get_active_config()
    except LLMConfigError:
        raise LLMConfigError(MODEL_CONFIG_DETAIL)


def _session_dict(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"],
        "title": row["title"] or "",
        "mode": row["mode"] or "general",
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _message_dict(row: Any) -> dict[str, Any]:
    try:
        meta = json.loads(row["meta_json"] or "{}")
    except Exception:
        meta = {}
    if not isinstance(meta, dict):
        meta = {}
    return {
        "id": row["id"],
        "session_id": row["session_id"],
        "role": row["role"],
        "content": row["content"],
        "mode": row["mode"] or meta.get("mode") or "general",
        "citations": meta.get("citations") or [],
        "artifacts": meta.get("artifacts") or [],
        "sticky_notes": meta.get("sticky_notes") or [],
        "missing_standards": meta.get("missing_standards") or [],
        "created_at": row["created_at"],
    }


def create_session(title: str = "", mode: str = "general", session_id: str | None = None) -> dict[str, Any]:
    init_db()
    sid = session_id or uuid.uuid4().hex
    mode = mode if mode in VALID_MODES else "general"
    now = _now_iso()
    with _connect() as conn:
        conn.execute(
            "INSERT INTO agent_sessions (id, title, mode, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
            (sid, str(title or "")[:120], mode, now, now),
        )
        row = conn.execute("SELECT * FROM agent_sessions WHERE id = ?", (sid,)).fetchone()
    return _session_dict(row)


def get_session(sid: str) -> dict[str, Any] | None:
    init_db()
    with _connect() as conn:
        row = conn.execute("SELECT * FROM agent_sessions WHERE id = ?", (sid,)).fetchone()
    return _session_dict(row) if row else None


def list_sessions() -> list[dict[str, Any]]:
    init_db()
    with _connect() as conn:
        rows = conn.execute("SELECT * FROM agent_sessions ORDER BY updated_at DESC, rowid DESC").fetchall()
    return [_session_dict(r) for r in rows]


def delete_session(sid: str) -> bool:
    init_db()
    with _connect() as conn:
        conn.execute("DELETE FROM agent_messages WHERE session_id = ?", (sid,))
        cur = conn.execute("DELETE FROM agent_sessions WHERE id = ?", (sid,))
        return cur.rowcount > 0


def clear_session(sid: str) -> bool:
    init_db()
    with _connect() as conn:
        exists = conn.execute("SELECT 1 FROM agent_sessions WHERE id = ?", (sid,)).fetchone()
        if not exists:
            return False
        conn.execute("DELETE FROM agent_messages WHERE session_id = ?", (sid,))
        conn.execute("UPDATE agent_sessions SET updated_at = ? WHERE id = ?", (_now_iso(), sid))
    return True


def add_message(session_id: str, role: str, content: str, mode: str = "general", meta: dict[str, Any] | None = None) -> dict[str, Any]:
    now = _now_iso()
    with _connect() as conn:
        cur = conn.execute(
            "INSERT INTO agent_messages (session_id, role, content, mode, meta_json, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (session_id, role, content, mode, json.dumps(meta or {}, ensure_ascii=False), now),
        )
        conn.execute("UPDATE agent_sessions SET updated_at = ? WHERE id = ?", (now, session_id))
        row = conn.execute("SELECT * FROM agent_messages WHERE id = ?", (int(cur.lastrowid),)).fetchone()
    return _message_dict(row)


def list_messages(session_id: str, limit: int | None = None) -> list[dict[str, Any]]:
    init_db()
    with _connect() as conn:
        if limit:
            rows = conn.execute(
                "SELECT * FROM agent_messages WHERE session_id = ? ORDER BY id DESC LIMIT ?",
                (session_id, int(limit)),
            ).fetchall()
            rows = list(reversed(rows))
        else:
            rows = conn.execute("SELECT * FROM agent_messages WHERE session_id = ? ORDER BY id", (session_id,)).fetchall()
    return [_message_dict(r) for r in rows]


def get_message(message_id: int) -> dict[str, Any] | None:
    init_db()
    with _connect() as conn:
        row = conn.execute("SELECT * FROM agent_messages WHERE id = ?", (int(message_id),)).fetchone()
    return _message_dict(row) if row else None


def _get_message_meta_and_content(message_id: int) -> tuple[dict[str, Any], str, str] | None:
    with _connect() as conn:
        row = conn.execute("SELECT meta_json, content, mode FROM agent_messages WHERE id = ?", (int(message_id),)).fetchone()
    if not row:
        return None
    try:
        meta = json.loads(row["meta_json"] or "{}")
    except Exception:
        meta = {}
    return (meta if isinstance(meta, dict) else {}), row["content"] or "", row["mode"] or "general"


def update_message_meta(message_id: int, meta: dict[str, Any]) -> None:
    with _connect() as conn:
        conn.execute(
            "UPDATE agent_messages SET meta_json = ? WHERE id = ?",
            (json.dumps(meta, ensure_ascii=False), int(message_id)),
        )


def ensure_vault_file_id(doc_id: str) -> str:
    """原件 file_path 的 stem 即 vault file_id；若 core files 表无记录则兜底重新注册。"""
    with _connect() as conn:
        row = conn.execute("SELECT file_path, source_filename FROM library_documents WHERE id = ?", (doc_id,)).fetchone()
    if not row:
        return ""
    path = Path(row["file_path"] or "")
    fid = path.stem if path.name else ""
    if fid:
        try:
            if get_file_record(fid):
                return fid
        except Exception:
            pass
    if path.is_file():
        try:
            rec = file_vault.save_uploaded_file(
                path.read_bytes(), row["source_filename"] or path.name, module="standard_library"
            )
            return str(rec["id"])
        except Exception:
            pass
    return fid


def _collect_sticky_notes(hits: list[dict[str, Any]], limit: int = 40) -> list[dict[str, Any]]:
    doc_ids = list(dict.fromkeys(h.get("doc_id") for h in hits if h.get("doc_id")))[:40]
    if not doc_ids:
        return []
    marks = ",".join("?" for _ in doc_ids)
    with _connect() as conn:
        rows = conn.execute(
            f"SELECT n.*, d.standard_code FROM clause_notes n "
            f"LEFT JOIN library_documents d ON d.id = n.doc_id WHERE n.doc_id IN ({marks}) ORDER BY n.id DESC",
            tuple(doc_ids),
        ).fetchall()
    cid_set = {h.get("clause_id") for h in hits if h.get("clause_id")}
    cno_set = {(h.get("doc_id"), str(h.get("clause_no") or "")) for h in hits}
    ordered = sorted(
        rows,
        key=lambda r: 0 if (r["clause_id"] in cid_set or (r["doc_id"], r["clause_no"]) in cno_set) else 1,
    )
    out: list[dict[str, Any]] = []
    seen: set[int] = set()
    for r in ordered:
        if r["id"] in seen:
            continue
        seen.add(r["id"])
        parts: list[str] = []
        for k in ("fail_points", "audit_note", "fixture_tip"):
            v = str(r[k] or "").strip()
            if v and v not in parts:
                parts.append(v)
        tag = (r["tag"] if "tag" in r.keys() else "") or r["equipment_code"] or ""
        out.append({
            "note_id": r["id"],
            "doc_id": r["doc_id"],
            "clause_id": r["clause_id"],
            "clause_no": r["clause_no"] or "",
            "tag": tag,
            "text": " / ".join(parts) or tag,
            "standard_code": r["standard_code"] or "",
        })
        if len(out) >= limit:
            break
    return out


def _format_context_block(item: dict[str, Any]) -> str:
    page = item.get("page_start") or 1
    src = f"{item.get('standard_code') or ''} {item.get('version_label') or ''}".strip()
    extra = ""
    if item.get("via_ref_from"):
        extra += f"\n穿透来源：{item['via_ref_from']}"
    if item.get("condition_type"):
        extra += f"\n条件类型：{item['condition_type']}"
    content = str(item.get("content") or "")[:2800]
    tables_md = str(item.get("tables_md") or "")
    if tables_md and tables_md not in content:
        content += "\n\n" + tables_md[:2000]
    return (
        f"【来源 {src} · Clause {item.get('clause_no') or '—'} · P.{page}】{extra}\n"
        f"标题：{item.get('clause_title') or item.get('title') or ''}\n{content}"
    )


def _build_messages(
    question: str,
    mode: str,
    history: list[dict[str, Any]],
    mh: dict[str, Any],
    sticky_notes: list[dict[str, Any]],
) -> list[dict[str, str]]:
    system = COMMON_RULES + "\n" + MODE_PROMPTS.get(mode, MODE_PROMPTS["general"])
    if mh.get("notice"):
        system += f"\n\n缺册核对提示：{mh['notice']}"
    messages = [{"role": "system", "content": system}]
    for h in history[-8:]:
        if h.get("role") in {"user", "assistant"} and str(h.get("content") or "").strip():
            messages.append({"role": h["role"], "content": str(h["content"])[:1800]})

    sections: list[str] = [f"用户问题：{question}"]
    sections.append("\n【第 1 跳：主标准条款】\n" + ("\n\n".join(_format_context_block(h) for h in mh.get("hop1", [])[:14]) or "（未命中主标准条款）"))
    sections.append("\n【第 2 跳：引用链目标条款】\n" + ("\n\n".join(_format_context_block(h) for h in mh.get("hop2", [])[:14]) or "（无本地可穿透目标）"))
    sections.append("\n【同系列通用分册前置条件】\n" + ("\n\n".join(_format_context_block(p) for p in mh.get("preconditions", [])[:12]) or "（未检出）"))
    sections.append(f"\n【缺册列表】：{'、'.join(mh.get('missing_standards') or []) or '无'}")
    if sticky_notes:
        notes_txt = "\n".join(f"- [{n.get('tag') or '备注'}] {n.get('standard_code') or ''} Clause {n.get('clause_no')}: {n.get('text')}" for n in sticky_notes[:20])
        sections.append(f"\n【实验室避坑便利贴】（供参考，不替代标准原文数值）：\n{notes_txt}")
    messages.append({"role": "user", "content": "\n".join(sections)[:48000]})
    return messages


def _build_citations(hits: list[dict[str, Any]], answer_text: str, limit: int = 12) -> list[dict[str, Any]]:
    deduped: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for h in hits:
        key = (h.get("doc_id") or "", str(h.get("clause_no") or ""))
        if key in seen or not key[0]:
            continue
        seen.add(key)
        deduped.append(h)
    # 优先含力值表格或正文提及条款号的条目
    def _prio(h: dict[str, Any]) -> int:
        in_text = 0 if (h.get("clause_no") and str(h["clause_no"]) in answer_text) else 1
        has_table = 0 if h.get("tables_md") else 1
        return (in_text, has_table)

    ordered = sorted(enumerate(deduped), key=lambda p: (_prio(p[1]), p[0]))
    file_ids: dict[str, str] = {}
    citations: list[dict[str, Any]] = []
    for _, h in ordered[:limit]:
        doc_id = h["doc_id"]
        if doc_id not in file_ids:
            file_ids[doc_id] = ensure_vault_file_id(doc_id)
        page_no = max(1, int(h.get("page_start") or 1))
        try:
            m_p = re.search(rf"Clause\s*{re.escape(str(h.get('clause_no') or ''))}[^\n]{{0,40}}P\.(\d+)", answer_text, re.I)
            if m_p:
                page_no = max(1, int(m_p.group(1)))
        except Exception:
            pass
        code = h.get("standard_code") or "标准"
        cno = h.get("clause_no") or "—"
        citations.append({
            "doc_id": doc_id,
            "file_id": file_ids[doc_id],
            "page_no": page_no,
            "clause_no": str(h.get("clause_no") or ""),
            "label": f"{code} Clause {cno}",
        })
    return citations


def run_chat_task(emit: Any, cancel_event: Any, session_id: str, question: str, mode: str, doc_ids: list[str] | None) -> dict[str, Any]:
    mode = mode if mode in VALID_MODES else "general"
    emit(5, "正在理解问题并扩展中英文同义词…")
    mh = multihop_search(question, doc_ids=doc_ids, limit=20)
    emit(20, f"第 1 跳召回 {len(mh['hop1'])} 条主标准条款，正在穿透引用链与通用分册…")
    all_hits = list(mh["hop1"]) + list(mh["hop2"]) + list(mh["preconditions"])
    sticky_notes = _collect_sticky_notes(all_hits)
    emit(40, f"第 2 跳已关联 {len(mh['hop2']) + len(mh['preconditions'])} 条引用条款与前置条件；正在检查缺册与避坑便利贴…")

    history = list_messages(session_id, limit=8)
    messages = _build_messages(question, mode, history, mh, sticky_notes)
    emit(55, "正在调用大模型解读（流式输出中）…")

    cfg = get_active_agent_config()
    model = str(cfg.get("model") or "")
    parts: list[str] = []
    notices: list[str] = []
    last_emit_len = 0
    cur_len = 0
    try:
        stream = llm_gateway.chat_stream(
            cfg,
            model,
            messages,
            stall_timeout=60,
            cancel_event=cancel_event,
            temperature=0.1,
        )
        for chunk in stream:
            if cancel_event.is_set():
                break
            if not isinstance(chunk, dict):
                continue
            ctype = chunk.get("type")
            delta = str(chunk.get("delta") or "")
            if ctype == "content" and delta:
                parts.append(delta)
                cur_len += len(delta)
                if cur_len - last_emit_len >= 150:
                    last_emit_len = cur_len
                    emit(55 + min(40, cur_len // 200), f"AI 正在生成解读…已输出 {cur_len} 字")
            elif ctype == "notice" and delta:
                notices.append(delta)
    except Exception as exc:
        if cancel_event.is_set() or exc.__class__.__name__ == "CheckAbortedError":
            raise
        try:
            msg = llm_gateway.friendly_error(exc)
        except Exception:
            msg = str(exc)[:300]
        raise RuntimeError(msg or f"AI 解读失败：{str(exc)[:200]}") from exc

    text = "".join(parts).strip()
    if not text and notices:
        text = "\n".join(notices)
    if not text:
        if cancel_event.is_set():
            raise RuntimeError("任务已取消")
        raise RuntimeError("AI 解读未返回正文内容，请重试或切换模型配置")

    meta = {
        "citations": _build_citations(all_hits, text),
        "sticky_notes": sticky_notes,
        "missing_standards": mh.get("missing_standards") or [],
        "mode": mode,
    }
    add_message(session_id, "user", question, mode, {})
    assistant_msg = add_message(session_id, "assistant", text, mode, meta)
    emit(100, "标准解读已完成")
    return {"ok": True, "session_id": session_id, "message": assistant_msg}


# ---------------- 确定性导出（message_id -> spec） ----------------

def _split_md_row(line: str) -> list[str]:
    parts = re.split(r"(?<!\\)\|", line.strip())
    if parts and parts[0] == "":
        parts = parts[1:]
    if parts and parts[-1] == "":
        parts = parts[:-1]
    return [p.strip().replace(r"\|", "|") for p in parts]


def _parse_md_tables(content: str) -> list[tuple[list[str], list[list[str]]]]:
    tables: list[tuple[list[str], list[list[str]]]] = []
    block: list[str] = []
    for line in (content or "").splitlines() + [""]:
        s = line.strip()
        if s.startswith("|") and s.count("|") >= 2:
            block.append(s)
            continue
        if block:
            rows = [_split_md_row(ln) for ln in block]
            clean_rows = []
            for r in rows:
                joined = "".join(c.replace(" ", "") for c in r)
                if joined and re.fullmatch(r"[:\-|]+", joined) and "-" in joined:
                    continue
                clean_rows.append(r)
            if len(clean_rows) >= 2:
                width = len(clean_rows[0])
                body = [r[:width] + [""] * max(0, width - len(r)) for r in clean_rows[1:]]
                tables.append((clean_rows[0], body))
            block = []
    return tables


def fallback_export_spec(content: str, citations: list[dict[str, Any]], fmt: str) -> dict[str, Any]:
    labels = [c.get("label") for c in citations if c.get("label")]
    md_tables = _parse_md_tables(content)
    if fmt == "xlsx":
        specs: list[dict[str, Any]] = []
        for headers, rows in md_tables[:20]:
            specs.append({
                "title": "标准快查表",
                "headers": headers,
                "rows": [{"cells": r, "level": "normal"} for r in rows[:500]],
                "sources": labels,
            })
        if specs:
            return agent_export.merge_export_specs(specs) if len(specs) > 1 else specs[0]
        lines = [ln.strip() for ln in (content or "").splitlines() if ln.strip() and not ln.strip().startswith("|")]
        rows_out = [{"cells": [ln[:1800]], "level": "normal"} for ln in lines[:500]]
        if not rows_out:
            rows_out = [{"cells": ["（该回答无可导出正文）"], "level": "normal"}]
        return {"title": "标准解读摘录", "headers": ["原文内容"], "rows": rows_out, "sources": labels}

    sections: list[dict[str, Any]] = []
    current: dict[str, Any] = {"heading": "标准解读原文", "paragraphs": [], "bullets": []}
    for ln in (content or "").splitlines():
        s = ln.strip()
        if not s:
            continue
        m_h = re.match(r"^#{1,4}\s*(.+)$", s)
        if m_h:
            if current["paragraphs"] or current["bullets"]:
                sections.append(current)
            current = {"heading": m_h.group(1)[:200], "paragraphs": [], "bullets": []}
        elif s.startswith("|"):
            continue
        else:
            current["paragraphs"].append(s[:4000])
    if current["paragraphs"] or current["bullets"] or not sections:
        sections.append(current)
    pitfalls = [
        ln.strip(" -*") for ln in (content or "").splitlines()
        if any(k in ln for k in ("避坑", "严禁", "不可合并", "N/A", "注意")) and not ln.strip().startswith("|")
    ][:15]
    table = None
    if md_tables:
        table = {"headers": md_tables[0][0], "rows": md_tables[0][1][:500]}
    return {"title": "标准解读报告", "sections": sections, "table": table, "pitfalls": pitfalls, "sources": labels}


def _merge_docx_specs(specs: list[dict[str, Any]]) -> dict[str, Any]:
    merged: dict[str, Any] = {"title": str(specs[0].get("title") or "标准解读报告"), "sections": [], "pitfalls": [], "sources": []}
    table = None
    for s in specs:
        if isinstance(s.get("sections"), list):
            merged["sections"].extend(s["sections"])
        if isinstance(s.get("pitfalls"), list):
            merged["pitfalls"].extend(s["pitfalls"])
        for src in s.get("sources") or []:
            if src not in merged["sources"]:
                merged["sources"].append(src)
        if table is None and isinstance(s.get("table"), dict):
            table = s["table"]
    merged["table"] = table
    return merged


def build_spec_from_message(message_id: int, fmt: str, title_override: str = "") -> tuple[dict[str, Any], dict[str, Any] | None]:
    """返回 (校验前可用的 spec, 消息完整 meta)；调用方负责校验器与异常兜底。"""
    found = _get_message_meta_and_content(message_id)
    if found is None:
        raise KeyError(message_id)
    meta, content, _mode = found
    cached = (meta.get("export_specs") or {}).get(fmt)
    if isinstance(cached, dict):
        return cached, meta
    labels = [c.get("label") for c in (meta.get("citations") or []) if c.get("label")]
    schema_hint = (
        '{"title":"...","headers":["测试项","力值","出处"],"rows":[{"cells":["...","...","标准号 Clause X, P.页码"],"level":"strict","source":"..."}],"sources":["..."],"notes":["..."]}'
        if fmt == "xlsx"
        else '{"title":"...","sections":[{"heading":"...","paragraphs":["..."],"bullets":["..."]}],"table":{"headers":["列1","列2"],"rows":[["a","b"]]},"pitfalls":["..."],"sources":["..."]}'
    )
    prompt = (
        f"请把下面这份标准 AI 解读整理成导出用严格 JSON（format={fmt}）。只输出 JSON，不要 Markdown 代码围栏。"
        f"JSON 结构示例：{schema_hint}。若参数矩阵很长，可在顶层输出 {{\"batches\": [多份同结构 JSON]}} 分批，不得遗漏出处。原文如下：\n\n{content[:24000]}"
    )
    spec: dict[str, Any] | None = None
    try:
        cfg = get_active_config()
        raw, reasoning = llm_gateway.chat_with_reasoning(
            cfg, str(cfg.get("model") or ""), [{"role": "user", "content": prompt}], temperature=0.1
        )
        parsed = llm_gateway.extract_json(raw or reasoning)
        candidates: list[dict[str, Any]] = []
        if isinstance(parsed, dict) and isinstance(parsed.get("batches"), list):
            candidates = [b for b in parsed["batches"] if isinstance(b, dict)]
        elif isinstance(parsed, dict):
            candidates = [parsed]
        elif isinstance(parsed, list):
            candidates = [p for p in parsed if isinstance(p, dict)]
        if candidates:
            if fmt == "xlsx":
                spec = agent_export.merge_export_specs(candidates) if len(candidates) > 1 else candidates[0]
            else:
                spec = _merge_docx_specs(candidates) if len(candidates) > 1 else candidates[0]
            # 立即用严格校验器验证，失败走确定性兜底
            if fmt == "xlsx":
                agent_export.validate_xlsx_spec(spec)
            else:
                agent_export.validate_docx_spec(spec)
    except Exception:
        spec = None
    if spec is None:
        spec = fallback_export_spec(content, meta.get("citations") or [], fmt)
    if title_override:
        spec["title"] = title_override[:200]
    return spec, meta


def record_export_artifact(message_id: int, artifact: dict[str, Any]) -> None:
    found = _get_message_meta_and_content(message_id)
    if not found:
        return
    meta, _content, _mode = found
    meta = dict(meta)
    existing = [a for a in (meta.get("artifacts") or []) if isinstance(a, dict) and a.get("file_id") != artifact.get("file_id")]
    meta["artifacts"] = [*existing, artifact]
    update_message_meta(message_id, meta)


def now_stamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


__all__ = [
    "NO_CONFIG_MESSAGE",
    "MODEL_CONFIG_DETAIL",
    "VALID_MODES",
    "create_session",
    "get_session",
    "list_sessions",
    "delete_session",
    "clear_session",
    "add_message",
    "list_messages",
    "get_message",
    "ensure_vault_file_id",
    "run_chat_task",
    "build_spec_from_message",
    "record_export_artifact",
    "now_stamp",
]
