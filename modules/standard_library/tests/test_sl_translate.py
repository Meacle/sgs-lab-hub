"""条款 AI 翻译 SQLite 永久缓存、批量任务与便利贴标签测试。"""
from __future__ import annotations

import time

from fastapi.testclient import TestClient
import fitz
import pytest

from core import db as core_db, llm_gateway


def _wait_task(client: TestClient, task_id: str, timeout: float = 6.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        task = client.get(f"/api/core/tasks/{task_id}").json()["task"]
        if task["status"] in {"done", "failed", "cancelled", "timeout"}:
            return task
        time.sleep(0.05)
    raise AssertionError("翻译批量任务超时未结束")


def test_translation_cache_single_and_batch(sl_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = {"base_url": "http://127.0.0.1:9/v1", "api_key": "sk-test", "model": "mock-model"}
    monkeypatch.setattr(core_db, "get_active_api_config", lambda: cfg)
    calls = {"n": 0}

    def mock_llm(cfg_arg, model, messages, temperature=0.1):
        calls["n"] += 1
        src = messages[-1]["content"]
        return f"中文译文#{calls['n']}：" + src.splitlines()[0][:20], ""

    monkeypatch.setattr(llm_gateway, "chat_with_reasoning", mock_llm)

    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((50, 130), "ISO 4210-2:2014\n4.1 Scope\nThe tubular tyre test applies.\n4.2 Load\nApply load to the stem.\n4.3 Marking\nCheck the warning label on frame.", fontsize=11)
    blob = doc.tobytes()
    doc.close()
    r_up = sl_client.post(
        "/api/library/upload",
        files=[("files", ("ISO 4210-2.pdf", blob, "application/pdf"))],
    )
    assert r_up.status_code == 200
    doc_id = r_up.json()["items"][0]["id"]

    r_cl = sl_client.get(f"/api/library/documents/{doc_id}/clauses")
    clauses = r_cl.json()["items"]
    assert len(clauses) >= 3
    cid1, cid2 = clauses[0]["id"], clauses[1]["id"]

    r1 = sl_client.post(f"/api/library/clauses/{cid1}/translate")
    assert r1.status_code == 200
    assert r1.json()["cached"] is False
    assert r1.json()["translation_zh"].startswith("中文译文#1")
    assert calls["n"] == 1

    r2 = sl_client.post(f"/api/library/clauses/{cid1}/translate")
    assert r2.status_code == 200 and r2.json()["cached"] is True
    assert r2.json()["translation_zh"] == r1.json()["translation_zh"]
    assert calls["n"] == 1

    # clauses 接口返回 translation_zh 字段
    cl_now = sl_client.get(f"/api/library/documents/{doc_id}/clauses").json()["items"]
    assert cl_now[0]["translation_zh"] == r1.json()["translation_zh"]

    # 批量翻译：cid1 命中缓存不调 LLM，只翻 cid2
    rb = sl_client.post("/api/library/clauses/translate-batch", json={"clause_ids": [cid1, cid2]})
    assert rb.status_code == 200
    task = _wait_task(sl_client, rb.json()["task_id"])
    assert task["status"] == "done", task.get("error")
    res = task["result"]
    assert res["ok"] is True and res["cache_hits"] == 1 and res["translated"] == 1
    assert set(res["translations"].keys()) == {str(cid1), str(cid2)}
    assert calls["n"] == 2

    # 未配置模型时单条未缓存新翻译 400（取第 3 条未翻译条款）
    untranslated_id = next(c["id"] for c in clauses if c["id"] not in {cid1, cid2})
    monkeypatch.setattr(core_db, "get_active_api_config", lambda: None)
    r_no = sl_client.post(f"/api/library/clauses/{untranslated_id}/translate")
    assert r_no.status_code == 400


def test_sticky_notes_tag_and_inline_visibility(sl_client: TestClient) -> None:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((50, 130), "ISO 4210-2:2014\n5.1 Tubular tyre strength\nTubular tyre shall resist load.", fontsize=11)
    blob = doc.tobytes()
    doc.close()
    doc_id = sl_client.post(
        "/api/library/upload", files=[("files", ("ISO 4210-2.pdf", blob, "application/pdf"))]
    ).json()["items"][0]["id"]
    clauses = sl_client.get(f"/api/library/documents/{doc_id}/clauses").json()["items"]
    target = next(c for c in clauses if c["clause_no"] == "5.1")

    r_bad_doc = sl_client.post("/api/library/sticky-notes", json={"doc_id": "nope", "content": "x"})
    assert r_bad_doc.status_code == 404
    r_empty = sl_client.post("/api/library/sticky-notes", json={"doc_id": doc_id, "content": "  "})
    assert r_empty.status_code == 400

    r_note = sl_client.post(
        "/api/library/sticky-notes",
        json={"doc_id": doc_id, "clause_no": "5.1", "tag": "管状轮胎", "content": "胎压与管胎区分先核对"},
    )
    assert r_note.status_code == 200
    note = r_note.json()["note"]
    assert note["tag"] == "管状轮胎"
    assert note["text"] == "胎压与管胎区分先核对"
    assert note["clause_id"] == target["id"]

    # 别名路由也可保存
    r_alias = sl_client.post(
        "/api/library/agent/sticky-notes",
        json={"doc_id": doc_id, "clause_id": target["id"], "tag": "夹具", "content": "用标准夹具 B"},
    )
    assert r_alias.status_code == 200

    r_list = sl_client.get("/api/library/sticky-notes", params={"doc_id": doc_id})
    assert r_list.status_code == 200
    items = r_list.json()["items"]
    assert len(items) >= 2 and all("tag" in n and "text" in n for n in items)

    # clauses 与 search 结果内嵌 notes
    cl_after = sl_client.get(f"/api/library/documents/{doc_id}/clauses").json()["items"]
    t_after = next(c for c in cl_after if c["clause_no"] == "5.1")
    assert any(n["tag"] == "管状轮胎" for n in t_after["notes"])

    r_s = sl_client.get("/api/library/search", params={"q": "tubular"})
    hits = r_s.json()["items"]
    assert hits and all("notes" in h and "standard_code" in h and "version_label" in h for h in hits)
    hit_target = next(h for h in hits if h["clause_no"] == "5.1")
    assert any(n["tag"] == "管状轮胎" for n in hit_target["notes"])
