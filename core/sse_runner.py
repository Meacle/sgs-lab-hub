"""core.sse_runner：通用后台异步任务 + SSE 实时进度流 + 超时中止 + 失败重试底座。"""
from __future__ import annotations

import asyncio
import json
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Callable


def format_sse(event: str, data: Any) -> str:
    payload = json.dumps(data, ensure_ascii=False)
    return f"event: {event}\ndata: {payload}\n\n"


@dataclass
class TaskRecord:
    task_id: str
    title: str
    module: str = "core"
    order_no: str = ""
    status: str = "pending"  # pending | running | done | failed | cancelled | timeout
    progress: float = 0.0
    progress_current: int | None = None
    progress_total: int | None = None
    message: str = ""
    result: Any = None
    error: str = ""
    attempts: int = 0
    max_retries: int = 1
    timeout_sec: float = 600.0
    meta: dict[str, Any] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    cancel_event: threading.Event = field(default_factory=threading.Event, repr=False)
    events: list[tuple[str, dict[str, Any]]] = field(default_factory=list, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def push_event(self, event: str, data: dict[str, Any]) -> None:
        with self._lock:
            self.updated_at = time.time()
            self.events.append((event, data))

    def snapshot(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "job_id": self.task_id,
            "module": self.module,
            "title": self.title,
            "order_no": self.order_no,
            "status": self.status,
            "progress": round(self.progress, 2),
            "progress_current": self.progress_current,
            "progress_total": self.progress_total,
            "message": self.message,
            "result": self.result,
            "error": self.error,
            "attempts": self.attempts,
            "max_retries": self.max_retries,
            "meta": dict(self.meta or {}),
            "updated_at": self.updated_at,
        }

    def compact_summary(self) -> dict[str, Any]:
        res_id = ""
        if isinstance(self.result, dict):
            res_id = str(self.result.get("id") or "")
        return {
            "job_id": self.task_id,
            "task_id": self.task_id,
            "module": self.module,
            "title": self.title,
            "order_no": self.order_no,
            "status": self.status,
            "progress": round(self.progress, 2),
            "progress_current": self.progress_current,
            "progress_total": self.progress_total,
            "message": self.message,
            "error": self.error,
            "result_id": res_id,
            "meta": dict(self.meta or {}),
            "updated_at": self.updated_at,
        }


class SSERunner:
    """线程安全的通用后台任务调度器，支持 SSE 订阅、超时中止与自动/手动重试。"""

    def __init__(self) -> None:
        self._tasks: dict[str, TaskRecord] = {}
        self._lock = threading.Lock()

    def get_task(self, task_id: str) -> TaskRecord | None:
        with self._lock:
            return self._tasks.get(task_id)

    def list_active_tasks(self, recent_sec: float = 300.0) -> list[dict[str, Any]]:
        """返回运行中及最近 recent_sec 秒内刚结束的后台任务摘要列表。"""
        now = time.time()
        items: list[dict[str, Any]] = []
        with self._lock:
            records = list(self._tasks.values())
        for rec in records:
            if rec.status in ("pending", "running") or (now - rec.updated_at <= recent_sec):
                items.append(rec.compact_summary())
        items.sort(key=lambda x: x["updated_at"], reverse=True)
        return items

    def cancel_task(self, task_id: str) -> bool:
        rec = self.get_task(task_id)
        if not rec:
            return False
        rec.cancel_event.set()
        if rec.status in ("pending", "running"):
            rec.status = "cancelled"
            rec.message = "已请求中止任务"
            rec.push_event("cancelled", rec.snapshot())
        return True

    def start_task(
        self,
        title: str,
        worker_fn: Callable[[Callable[[float, str, dict[str, Any] | None], None], threading.Event], Any],
        timeout_sec: float = 600.0,
        max_retries: int = 1,
        module: str = "core",
        order_no: str = "",
        meta: dict[str, Any] | None = None,
    ) -> TaskRecord:
        task_id = uuid.uuid4().hex
        rec = TaskRecord(
            task_id=task_id,
            title=title,
            module=str(module or "core"),
            order_no=str(order_no or "").strip(),
            timeout_sec=max(1.0, float(timeout_sec)),
            max_retries=max(0, int(max_retries)),
            meta=dict(meta or {}),
        )
        with self._lock:
            self._tasks[task_id] = rec

        def _emit(progress: float, message: str = "", extra: dict[str, Any] | None = None) -> None:
            rec.progress = max(0.0, min(100.0, float(progress)))
            if message:
                rec.message = message
            data = {"progress": rec.progress, "message": rec.message, "status": rec.status}
            if extra:
                data.update(extra)
                for k in ("progress_current", "batch", "current", "done_batches"):
                    if extra.get(k) is not None:
                        try:
                            rec.progress_current = int(extra[k])
                            break
                        except (TypeError, ValueError):
                            pass
                for k in ("progress_total", "total", "total_batches"):
                    if extra.get(k) is not None:
                        try:
                            rec.progress_total = int(extra[k])
                            break
                        except (TypeError, ValueError):
                            pass
            rec.push_event("progress", data)

        def _run() -> None:
            rec.status = "running"
            rec.push_event("start", rec.snapshot())
            started_at = time.monotonic()

            for attempt in range(1, rec.max_retries + 2):
                if rec.cancel_event.is_set():
                    rec.status = "cancelled"
                    rec.push_event("cancelled", rec.snapshot())
                    return
                if time.monotonic() - started_at > rec.timeout_sec:
                    rec.status = "timeout"
                    rec.error = f"任务超时（>{int(rec.timeout_sec)} 秒）"
                    rec.push_event("timeout", rec.snapshot())
                    return
                rec.attempts = attempt
                try:
                    result = worker_fn(_emit, rec.cancel_event)
                    if rec.cancel_event.is_set():
                        rec.status = "cancelled"
                        rec.push_event("cancelled", rec.snapshot())
                        return
                    if time.monotonic() - started_at > rec.timeout_sec:
                        rec.status = "timeout"
                        rec.error = f"任务超时（>{int(rec.timeout_sec)} 秒）"
                        rec.push_event("timeout", rec.snapshot())
                        return
                    rec.result = result
                    rec.progress = 100.0
                    rec.status = "done"
                    rec.message = rec.message or "任务完成"
                    rec.push_event("done", rec.snapshot())
                    return
                except Exception as exc:
                    if rec.cancel_event.is_set():
                        rec.status = "cancelled"
                        rec.push_event("cancelled", rec.snapshot())
                        return
                    rec.error = str(exc)[:500]
                    if attempt <= rec.max_retries:
                        rec.push_event(
                            "retry",
                            {"attempt": attempt, "max_retries": rec.max_retries, "error": rec.error},
                        )
                        continue
                    rec.status = "failed"
                    rec.push_event("error", rec.snapshot())
                    return

        t = threading.Thread(target=_run, name=f"sse-task-{task_id[:8]}", daemon=True)
        t.start()
        return rec

    async def stream_events(self, task_id: str, poll_interval: float = 0.2) -> AsyncIterator[str]:
        rec = self.get_task(task_id)
        if not rec:
            yield format_sse("error", {"error": f"未找到任务：{task_id}"})
            return
        cursor = 0
        terminal = {"done", "failed", "cancelled", "timeout"}
        while True:
            with rec._lock:
                batch = rec.events[cursor:]
                cursor += len(batch)
            for evt, data in batch:
                yield format_sse(evt, data)
            if rec.status in terminal and cursor >= len(rec.events):
                break
            await asyncio.sleep(poll_interval)


# 全局默认实例
runner = SSERunner()
