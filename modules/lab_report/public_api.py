"""lab_report 对外唯一允许跨模块调用的契约入口。"""
from __future__ import annotations

from typing import Any

MODULE_NAME = "lab_report"
MODULE_TITLE = "测试报告生成"
ROUTE_PREFIX = "/api/report"
MODULE_META = {"phase": 3, "status": "active"}


def get_order_summary(order_no: str) -> dict[str, Any]:
    """返回指定单号关联的报告项目数、选用标准、录入完成度及最新导出记录（永不抛异常）。"""
    try:
        from modules.lab_report import db

        key = str(order_no or "").strip()
        rows = db.list_reports(order_no=key) if key else []
        if not rows:
            return {
                "module": MODULE_NAME,
                "order_no": key,
                "status": "empty",
                "count": 0,
                "label": "暂无报告项目",
                "items": [],
            }
        latest = rows[0]
        pct = int((latest.get("summary") or {}).get("completion_pct") or 0)
        exp_flag = "已导出" if latest.get("exported_filename") else "草稿"
        label = f"{len(rows)} 份报告 · {latest.get('standard_id')} ({pct}% · {exp_flag})"
        return {
            "module": MODULE_NAME,
            "order_no": key,
            "status": "ok",
            "count": len(rows),
            "label": label,
            "items": rows[:10],
            "latest_exported_filename": latest.get("exported_filename") or "",
            "latest_exported_at": latest.get("exported_at") or "",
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
