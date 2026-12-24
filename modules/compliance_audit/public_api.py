"""compliance_audit 对外唯一允许跨模块调用的契约入口。"""
from __future__ import annotations

from typing import Any

MODULE_NAME = "compliance_audit"
MODULE_TITLE = "说明书与合规核查"
ROUTE_PREFIX = "/api/compliance"
MODULE_META = {"phase": 2, "status": "active"}


def get_order_summary(order_no: str) -> dict[str, Any]:
    """聚合指定单号下的说明书/标签核查轮次与跨载体稽核摘要（永不抛出未捕获异常）。"""
    try:
        from modules.compliance_audit import db

        key = str(order_no or "").strip()
        runs = db.query(
            "SELECT id, round, category, standard_name, pass_count, partial_count, fail_count, total, created_at "
            "FROM audit_runs WHERE order_no = ? COLLATE NOCASE ORDER BY id DESC",
            (key,),
        )
        cons = db.query(
            "SELECT id, conflict_count, partial_count, match_count, created_at "
            "FROM consistency_audits WHERE order_no = ? COLLATE NOCASE ORDER BY id DESC",
            (key,),
        )
        total = len(runs) + len(cons)
        latest_run = runs[0] if runs else None
        latest_con = cons[0] if cons else None
        parts = []
        if latest_run:
            parts.append(f"核查{len(runs)}轮(P{latest_run['pass_count']}/F{latest_run['fail_count']}/?{latest_run['partial_count']})")
        if latest_con:
            parts.append(f"跨载体{len(cons)}次(冲突{latest_con['conflict_count']})")
        return {
            "module": MODULE_NAME,
            "order_no": key,
            "status": "ok" if total > 0 else "empty",
            "count": total,
            "label": " · ".join(parts) if parts else "暂无核查记录",
            "items": runs[:10],
            "consistency_count": len(cons),
            "consistency_latest": latest_con,
        }
    except Exception as exc:
        return {"module": MODULE_NAME, "order_no": order_no, "status": "empty", "count": 0, "label": "暂不可用", "items": [], "error": str(exc)[:160]}


def get_compliance_verdict_for_report(order_no: str) -> dict[str, Any]:
    """供 Phase 3 测试报告模块只读获取本单合规结论摘要。"""
    summary = get_order_summary(order_no)
    items = summary.get("items") or []
    latest = items[0] if items else None
    con = summary.get("consistency_latest")
    verdict = "UNKNOWN"
    if latest:
        if latest.get("fail_count", 0) > 0 or (con and con.get("conflict_count", 0) > 0):
            verdict = "FAIL"
        elif latest.get("partial_count", 0) > 0:
            verdict = "PARTIAL"
        else:
            verdict = "PASS"
    return {"order_no": order_no, "verdict": verdict, "latest_audit": latest, "latest_consistency": con}



def save_extracted_standards(payload: dict[str, Any]) -> dict[str, Any]:
    """对外契约：把 AI 提炼出的说明书/标签清单写入 check_standards（不依赖 HTTP Request）。"""
    from modules.compliance_audit.services import standard_extract

    try:
        return standard_extract.save_extracted_standards(payload)
    except Exception as exc:
        return {"ok": False, "error": str(exc) or exc.__class__.__name__}