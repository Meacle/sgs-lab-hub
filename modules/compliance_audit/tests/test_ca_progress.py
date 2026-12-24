"""异步 AI 提炼进度任务与单批超时防卡死单元测试（零真实网络、隔离数据目录）。"""
from __future__ import annotations

import json
import threading
import time
from typing import Any

from fastapi.testclient import TestClient

from core.llm_gateway import LLMConfigError
from core.sse_runner import runner as core_sse_runner
from modules.compliance_audit.services import batch_checker, llm_bridge, standard_extract
from modules.standard_library import public_api as sl_public_api


def _fake_cfg() -> dict[str, Any]:
    return {"model": "fake-model", "name": "fake", "base_url": "http://127.0.0.1:9/v1", "api_key": "sk-fake"}


def _patch_active_config(monkeypatch, cfg: dict[str, Any] | None = None) -> None:
    monkeypatch.setattr(llm_bridge, "get_active_config", lambda: dict(cfg or _fake_cfg()))


def _seed_docs(monkeypatch, docs: list[dict], clauses_by_doc: dict[str, list[dict]]) -> None:
    monkeypatch.setattr(sl_public_api, "list_available_standards", lambda: list(docs))
    monkeypatch.setattr(
        sl_public_api,
        "get_standard_clauses",
        lambda doc_id, filter_compliance_only=True, include_notes=True: list(clauses_by_doc.get(doc_id, [])),
    )


def _make_clauses(n: int, size: int = 220) -> list[dict[str, Any]]:
    return [
        {
            "clause_no": f"{i}.1",
            "title": f"manual instructions and label warning {i}",
            "content": f"Clause {i}: the instruction manual and warning label shall comply. " * (size // 62),
            "notes_text": "",
        }
        for i in range(1, n + 1)
    ]


def _extract_payload(n: int) -> str:
    return json.dumps(
        {
            "manual_items": [{"clause_no": f"M{n}", "original": f"Manual text {n}", "point": f"说明书要点{n}"}],
            "label_items": [{"clause_no": f"L{n}", "original": f"Label text {n}", "point": f"标签要点{n}"}],
            "prompt_addon": f"批次 {n} 专属提示",
        },
        ensure_ascii=False,
    )


def _check_payload() -> str:
    return json.dumps(
        {
            "summary": {"total": 1, "pass": 1, "partial": 0, "fail": 0, "na": 0, "overall_comment": "ok"},
            "items": [
                {
                    "clause": "1", "requirement_cn": "r", "status": "PASS", "location": "第 1 页",
                    "manual_quote": "a", "gap_analysis": "满足", "standard_text": "s", "suggested_copy": "",
                }
            ],
        },
        ensure_ascii=False,
    )


def _wait_task(client: TestClient, task_id: str, timeout: float = 5.0) -> tuple[dict[str, Any], list[str]]:
    deadline = time.monotonic() + timeout
    messages: list[str] = []
    last: dict[str, Any] = {}
    while time.monotonic() < deadline:
        r = client.get(f"/api/core/tasks/{task_id}")
        assert r.status_code == 200
        last = r.json()["task"]
        if last.get("message"):
            messages.append(last["message"])
        if last["status"] in ("done", "failed", "cancelled", "timeout"):
            return last, messages
        time.sleep(0.02)
    raise AssertionError(f"task {task_id} 未在 {timeout}s 内结束: {last}")


def test_extract_from_library_async_progress_and_precheck(ca_client: TestClient, monkeypatch) -> None:
    clauses = _make_clauses(12, size=220)
    _seed_docs(
        monkeypatch,
        [{"doc_id": "doc-async", "standard_code": "EN ASYNC", "title": "异步测试标准"}, {"doc_id": "doc-empty", "standard_code": "E", "title": "空标准"}],
        {"doc-async": clauses, "doc-empty": []},
    )
    monkeypatch.setattr(standard_extract, "BATCH_CHAR_BUDGET", 500)
    _patch_active_config(monkeypatch)

    counter = {"n": 0}
    lock = threading.Lock()

    def fake_llm(system_prompt: str, user_prompt: str) -> str:
        with lock:
            counter["n"] += 1
            n = counter["n"]
        return _extract_payload(n)

    monkeypatch.setattr(standard_extract, "_call_llm", fake_llm)

    r = ca_client.post("/api/compliance/standards/extract-from-library-async", json={"doc_id": "doc-async"})
    assert r.status_code == 200, r.text
    task_id = r.json()["task_id"]
    assert task_id

    task, messages = _wait_task(ca_client, task_id, timeout=5.0)
    assert task["status"] == "done", task
    assert task["progress"] == 100
    assert task["message"]
    res = task["result"]
    assert res["ok"] is True
    assert res["manual_items"] and res["label_items"] and res["prompt_addon"]
    assert res["source_library_doc_id"] == "doc-async"

    rec = core_sse_runner.get_task(task_id)
    assert rec is not None
    progress_msgs = [d.get("message", "") for _, d in rec.events if d.get("message")]
    assert any("正在分析第" in m and "批标准条款" in m for m in progress_msgs)
    assert any("已完成第" in m for m in progress_msgs)
    assert any("已识别说明书" in m for m in progress_msgs)

    # 便利查询路由与 404
    r_conv = ca_client.get(f"/api/compliance/standards/extract-tasks/{task_id}")
    assert r_conv.status_code == 200 and r_conv.json()["task"]["status"] == "done"
    assert ca_client.get("/api/compliance/standards/extract-tasks/nonexistent").status_code == 404

    # 同步预检：不存在文档 404、无条款 400、无模型配置 400
    r404 = ca_client.post("/api/compliance/standards/extract-from-library-async", json={"doc_id": "missing"})
    assert r404.status_code == 404
    r400_empty = ca_client.post("/api/compliance/standards/extract-from-library-async", json={"doc_id": "doc-empty"})
    assert r400_empty.status_code == 400

    def no_cfg():
        raise LLMConfigError("请先启用模型配置")

    monkeypatch.setattr(llm_bridge, "get_active_config", no_cfg)
    r_cfg = ca_client.post("/api/compliance/standards/extract-from-library-async", json={"doc_id": "doc-async"})
    assert r_cfg.status_code == 400 and "模型" in r_cfg.json()["detail"]


def test_extract_upload_async(ca_client: TestClient, monkeypatch) -> None:
    _patch_active_config(monkeypatch)
    monkeypatch.setattr(standard_extract, "_call_llm", lambda s, u: _extract_payload(1))

    raw = "说明书：应标注警示语。\n标签：应印制厂名与 CE 标志。".encode("utf-8")
    r = ca_client.post(
        "/api/compliance/standards/extract-upload-async",
        files={"file": ("上传标准.txt", raw, "text/plain")},
    )
    assert r.status_code == 200, r.text
    task_id = r.json()["task_id"]
    task, _ = _wait_task(ca_client, task_id, timeout=5.0)
    assert task["status"] == "done", task
    res = task["result"]
    assert res["manual_items"] and "label_items" in res and res["prompt_addon"]
    assert res["source_library_doc_id"] == ""

    assert ca_client.post(
        "/api/compliance/standards/extract-upload-async",
        files={"file": ("a.exe", b"MZ123", "application/octet-stream")},
    ).status_code == 400
    assert ca_client.post(
        "/api/compliance/standards/extract-upload-async",
        files={"file": ("a.txt", b"", "text/plain")},
    ).status_code == 400

    def no_cfg():
        raise LLMConfigError("未启用模型配置")

    monkeypatch.setattr(llm_bridge, "get_active_config", no_cfg)
    assert ca_client.post(
        "/api/compliance/standards/extract-upload-async",
        files={"file": ("a.txt", raw, "text/plain")},
    ).status_code == 400


def test_extract_batch_timeout_skips_and_continues(ca_client: TestClient, monkeypatch) -> None:
    _seed_docs(
        monkeypatch,
        [{"doc_id": "doc-to", "standard_code": "EN TO", "title": "超时测试标准"}],
        {"doc-to": _make_clauses(8, size=200)},
    )
    monkeypatch.setattr(standard_extract, "BATCH_CHAR_BUDGET", 260)
    monkeypatch.setattr(standard_extract, "BATCH_LLM_TIMEOUT", 0.3)
    _patch_active_config(monkeypatch)

    state = {"calls": 0}
    lock = threading.Lock()

    def slow_first_llm(system_prompt: str, user_prompt: str) -> str:
        with lock:
            state["calls"] += 1
            n = state["calls"]
        if n == 1:
            time.sleep(2.0)
        return _extract_payload(n)

    monkeypatch.setattr(standard_extract, "_call_llm", slow_first_llm)

    t0 = time.perf_counter()
    r = ca_client.post("/api/compliance/standards/extract-from-library-async", json={"doc_id": "doc-to"})
    assert r.status_code == 200, r.text
    task, _ = _wait_task(ca_client, r.json()["task_id"], timeout=1.8)
    elapsed = time.perf_counter() - t0

    assert elapsed < 1.8, f"超时批次阻塞了任务：{elapsed:.2f}s"
    assert task["status"] == "done", task
    res = task["result"]
    assert any("超时" in w for w in res["warnings"]), res["warnings"]
    assert res["manual_items"], "后续批次应正常完成并产出条款"


def test_batch_checker_timeout_and_progress(ca_client: TestClient, monkeypatch) -> None:
    monkeypatch.setattr(batch_checker, "BATCH_CHECK_TIMEOUT", 0.3)
    pages = [{"page_no": i, "file_name": "manual.pdf", "text": f"page {i} warning text"} for i in range(1, 13)]
    monkeypatch.setattr(batch_checker.parsers, "extract_pages_for_files", lambda refs, include_typography=True: pages)

    state = {"calls": 0}
    lock = threading.Lock()

    def fake_chat(cfg, model, messages):
        with lock:
            state["calls"] += 1
            n = state["calls"]
        if n == 1:
            time.sleep(2.0)
        return _check_payload(), ""

    monkeypatch.setattr(llm_bridge, "chat_with_reasoning", fake_chat)
    events: list[tuple[float, str, Any]] = []

    def emit(pct: float, msg: str, extra=None) -> None:
        events.append((pct, msg, extra))

    t0 = time.perf_counter()
    res = batch_checker.run_check_sync(
        {"category": "manual", "standard_name": "Test Std", "standard_content": "【条款 1】warning", "manual_text": "warning"},
        cfg=_fake_cfg(),
        emit=emit,
        cancel_event=threading.Event(),
    )
    elapsed = time.perf_counter() - t0

    assert elapsed < 1.8, f"核查单批超时未生效：{elapsed:.2f}s"
    assert res["id"] > 0 and isinstance(res["result"].get("items"), list)
    assert any("超时" in w for w in res["result"].get("warnings", []))
    msgs = [m for _, m, _ in events]
    assert any("正在核查第" in m for m in msgs)
    assert any("已完成第" in m for m in msgs)
    assert any(p == 95 for p, _, _ in events)


def test_check_stream_task_progress_and_abort(ca_client: TestClient, monkeypatch) -> None:
    _patch_active_config(monkeypatch)
    pages = [{"page_no": i, "file_name": "manual.pdf", "text": f"page {i} warning text"} for i in range(1, 13)]
    monkeypatch.setattr(batch_checker.parsers, "extract_pages_for_files", lambda refs, include_typography=True: pages)

    def fake_chat(cfg, model, messages):
        time.sleep(0.05)
        return _check_payload(), ""

    monkeypatch.setattr(llm_bridge, "chat_with_reasoning", fake_chat)

    body = {
        "order_no": "",
        "category": "manual",
        "standard_name": "EN STREAM TEST",
        "standard_content": "【条款 1】warning text shall appear",
        "manual_text": "warning text",
    }
    r = ca_client.post("/api/compliance/check/stream", json=body)
    assert r.status_code == 200, r.text
    task_id = r.json()["task_id"]
    r_snap = ca_client.get(f"/api/core/tasks/{task_id}")
    assert r_snap.status_code == 200 and "progress" in r_snap.json()["task"]
    task, _ = _wait_task(ca_client, task_id, timeout=5.0)
    assert task["status"] == "done", task
    assert task["progress"] == 100 and task["result"]["id"] > 0

    # 慢速任务用于中止测试
    def slow_chat(cfg, model, messages):
        time.sleep(0.4)
        return _check_payload(), ""

    monkeypatch.setattr(llm_bridge, "chat_with_reasoning", slow_chat)
    r2 = ca_client.post("/api/compliance/check/stream", json=body)
    assert r2.status_code == 200
    task_id2 = r2.json()["task_id"]
    r_abort = ca_client.post(f"/api/compliance/check/{task_id2}/abort")
    assert r_abort.status_code == 200 and r_abort.json()["ok"] is True
    task2, _ = _wait_task(ca_client, task_id2, timeout=5.0)
    assert task2["status"] == "cancelled"
