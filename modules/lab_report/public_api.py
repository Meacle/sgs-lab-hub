"""lab_report 对外唯一允许跨模块调用的契约入口。"""
from __future__ import annotations

from typing import Any

MODULE_NAME = "lab_report"
MODULE_TITLE = "测试报告生成"
ROUTE_PREFIX = "/api/lab_report"
MODULE_META = {"phase": 0, "status": "placeholder"}


def get_order_summary(order_no: str) -> dict[str, Any]:
    """返回指定单号在测试报告生成模块中的摘要（Phase 0 占位实现）。"""
    return {
        "module": MODULE_NAME,
        "order_no": order_no,
        "status": "placeholder",
        "count": 0,
        "label": "待迁入（Phase 3）",
        "items": [],
    }
