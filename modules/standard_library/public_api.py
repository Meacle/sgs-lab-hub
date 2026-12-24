"""standard_library 对外唯一允许跨模块调用的契约入口。"""
from __future__ import annotations

import re
from typing import Any

MODULE_NAME = "standard_library"
MODULE_TITLE = "标准库与对比"
ROUTE_PREFIX = "/api/library"
MODULE_META = {"phase": 1, "status": "active"}

COMPLIANCE_CLAUSE_RE = re.compile(
    r"(instruction|manual|label|labelling|labeling|marking|warning|caution|packaging|identification|user\s+information"
    r"|说明书|使用说明|标签|标识|标志|铭牌|警示|警告|注意|包装|用户须知)",
    re.IGNORECASE,
)


def list_available_standards() -> list[dict[str, Any]]:
    """返回标准库中所有已入库标准/协议的摘要列表。"""
    from modules.standard_library.services.library_service import list_documents

    docs = list_documents()
    out: list[dict[str, Any]] = []
    for d in docs:
        out.append(
            {
                "doc_id": d.get("id", ""),
                "standard_code": d.get("standard_code", ""),
                "version_label": d.get("version_label", ""),
                "version_year": d.get("version_year"),
                "title": d.get("title", ""),
                "doc_type": d.get("doc_type", ""),
                "is_latest": bool(d.get("is_latest")),
                "family_code": d.get("family_code", ""),
                "status": d.get("status", "active"),
                "page_count": int(d.get("page_count") or 0),
                "clause_count": int(d.get("clause_count") or 0),
            }
        )
    return out


def get_standard_clauses(
    doc_id: str,
    filter_compliance_only: bool = False,
    include_notes: bool = True,
) -> list[dict[str, Any]]:
    """按 doc_id 读取条款列表；支持中英文正则筛选说明书/标签/警示条款，并可选拼接实验室批注。

    若 doc_id 不存在，返回空列表 []。
    """
    from modules.standard_library.services.library_service import get_document, list_clauses

    try:
        doc = get_document(doc_id)
    except KeyError:
        return []
    if doc is None:
        return []
    clauses = list_clauses(doc_id)
    out: list[dict[str, Any]] = []
    for c in clauses:
        clause_no = str(c.get("clause_no") or "")
        title = str(c.get("clause_title") or c.get("title") or "")
        content = str(c.get("content") or "")
        if filter_compliance_only:
            haystack = f"{clause_no}\n{title}\n{content}"
            if not COMPLIANCE_CLAUSE_RE.search(haystack):
                continue
        item: dict[str, Any] = {
            "id": c.get("id"),
            "doc_id": doc_id,
            "clause_no": clause_no,
            "title": title,
            "content": content,
            "page_start": c.get("page_start"),
            "page_end": c.get("page_end"),
            "references": c.get("references") or [],
        }
        if include_notes:
            raw_note = c.get("lab_note") or c.get("note") or c.get("notes") or None
            notes_list: list[dict[str, Any]] = []
            if isinstance(raw_note, dict):
                notes_list = [raw_note]
            elif isinstance(raw_note, list):
                notes_list = [n for n in raw_note if isinstance(n, dict)]
            parts: list[str] = []
            for n in notes_list:
                seg = " | ".join(
                    f"{k}: {n.get(v)}"
                    for k, v in (
                        ("设备", "equipment_code"),
                        ("夹具", "fixture_tip"),
                        ("易错点", "fail_points"),
                        ("审核备注", "audit_note"),
                    )
                    if str(n.get(v) or "").strip()
                )
                if seg:
                    parts.append(seg)
            item["notes"] = notes_list
            item["notes_text"] = "\n".join(parts)
        out.append(item)
    return out


def get_order_summary(order_no: str) -> dict[str, Any]:
    """按单号聚合标准库与对比模块摘要（永不抛出未捕获异常）。"""
    try:
        from modules.standard_library.db import list_comparisons
        from modules.standard_library.services.library_service import list_documents

        docs = list_documents()
        needle = str(order_no or "").strip().lower()
        matched_comps = []
        for comp in list_comparisons(limit=100):
            hay = f"{comp.get('old_filename', '')} {comp.get('new_filename', '')}".lower()
            if needle and needle in hay:
                matched_comps.append(
                    {
                        "id": comp.get("id"),
                        "mode": comp.get("mode"),
                        "old_filename": comp.get("old_filename"),
                        "new_filename": comp.get("new_filename"),
                    }
                )
        count = len(matched_comps)
        return {
            "module": MODULE_NAME,
            "order_no": order_no,
            "status": "ok" if count > 0 else "empty",
            "count": count,
            "label": f"库内 {len(docs)} 份 · 关联对比 {count} 条" if docs or count else "标准库空",
            "items": matched_comps[:20],
        }
    except Exception as exc:
        return {
            "module": MODULE_NAME,
            "order_no": order_no,
            "status": "empty",
            "count": 0,
            "label": "暂不可用",
            "items": [],
            "error": str(exc)[:160],
        }



def multihop_lookup(
    query: str,
    doc_ids: list[str] | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    """两跳标准穿透检索（含引用链目标、通用分册前置条件与缺失分册提示）。"""
    from modules.standard_library.services.multihop import multihop_search

    return multihop_search(query, doc_ids=doc_ids, limit=limit)


def get_reference_radar() -> list[dict[str, Any]]:
    """返回标准库引用分册缺册雷达摘要列表。"""
    from modules.standard_library.services.ai2_store import reference_radar

    return reference_radar()