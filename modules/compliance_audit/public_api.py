"""compliance_audit 对外唯一允许跨模块调用的契约入口。"""
from __future__ import annotations

from typing import Any

MODULE_NAME = "compliance_audit"
MODULE_TITLE = "说明书与合规核查"
ROUTE_PREFIX = "/api/compliance_audit"
MODULE_META = {"phase": 0, "status": "placeholder"}


def get_order_summary(order_no: str) -> dict[str, Any]:
    """返回指定单号在说明书与合规核查模块中的摘要（Phase 0 占位实现）。"""
    return {
        "module": MODULE_NAME,
        "order_no": order_no,
        "status": "placeholder",
        "count": 0,
        "label": "待迁入（Phase 2）",
        "items": [],
    }
