"""core.contracts：跨模块唯一允许依赖的共享数据契约与模块元数据约定。"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Protocol, TypedDict


class OrderSummaryDict(TypedDict, total=False):
    module: str
    order_no: str
    status: str
    count: int
    label: str
    items: list[dict[str, Any]]
    updated_at: str


class ModulePublicAPI(Protocol):
    """每个业务模块根目录 `public_api.py` 必须实现的最小契约。"""

    MODULE_NAME: str
    MODULE_TITLE: str

    def get_order_summary(self, order_no: str) -> dict[str, Any]:
        """按单号返回该模块的摘要信息，禁止抛出未捕获异常。"""
        ...


@dataclass(frozen=True)
class ModuleDescriptor:
    name: str
    title: str
    route_prefix: str
    web_entry: str
    public_api: Any
    order_summary_fn: Callable[[str], dict[str, Any]] | None = None
    meta: dict[str, Any] = field(default_factory=dict)


# 运行时已注册模块表（由 app_main.py 在启动时填充）
_REGISTRY: dict[str, ModuleDescriptor] = {}


def register_module(desc: ModuleDescriptor) -> None:
    _REGISTRY[desc.name] = desc


def get_registered_modules() -> dict[str, ModuleDescriptor]:
    return dict(_REGISTRY)


def clear_registered_modules() -> None:
    _REGISTRY.clear()


def collect_order_summaries(order_no: str) -> dict[str, dict[str, Any]]:
    """动态调用所有已注册模块的 public_api.get_order_summary。"""
    results: dict[str, dict[str, Any]] = {}
    for name, desc in _REGISTRY.items():
        fn = desc.order_summary_fn or getattr(desc.public_api, "get_order_summary", None)
        if callable(fn):
            try:
                res = fn(order_no)
                if isinstance(res, dict):
                    results[name] = res
            except Exception as exc:
                results[name] = {
                    "module": name,
                    "order_no": order_no,
                    "status": "error",
                    "count": 0,
                    "error": str(exc)[:200],
                }
        else:
            results[name] = {
                "module": name,
                "order_no": order_no,
                "status": "unavailable",
                "count": 0,
            }
    return results
