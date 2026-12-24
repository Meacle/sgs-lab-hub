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
    status: str = "pending"  # pending | running | done | failed | cancelled | timeout
    progress: float = 0.0
    message: str = ""
    result: Any = None
    error: str = ""
    attempts: int = 0
    max_retries: int = 1
    timeout_sec: float = 600.0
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
            "title": self.title,
            "status": self.status,
            "progress": round(self.progress, 2),
            "message": self.message,
            "result": self.result,
            "error": self.error,
            "attempts": self.attempts,
            "max_retries": self.max_retries,
        }


class SSERunner:
    """线程安全的通用后台任务调度器，支持 SSE 订阅、超时中止与自动/手动重试。"""

    def __init__(self) -> None:
        self._tasks: dict[str, TaskRecord] = {}
        self._lock = threading.Lock()

    def get_task(self, task_id: str) -> TaskRecord | None:
        with self._lock:
            return self._tasks.get(task_id)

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
    ) -> TaskRecord:
        task_id = uuid.uuid4().hex
        rec = TaskRecord(
            task_id=task_id,
            title=title,
            timeout_sec=max(1.0, float(timeout_sec)),
            max_retries=max(0, int(max_retries)),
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
