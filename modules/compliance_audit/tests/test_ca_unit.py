"""Unit and cross-module integration tests for compliance_audit."""
from __future__ import annotations

import io
import json
import sqlite3
import threading

import fitz
from fastapi.testclient import TestClient
from PIL import Image

from core import db as core_db
from modules.compliance_audit import db as ca_db
from modules.compliance_audit import public_api as ca_public_api
from modules.compliance_audit.services import batch_checker, llm_bridge


def _make_pdf_bytes(text: str) -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((50, 72), text, fontsize=11)
    b = doc.tobytes()
    doc.close()
    return b


def _make_png_bytes() -> bytes:
    im = Image.new("RGB", (64, 64), (255, 255, 255))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def _seed_core_config(text_only: bool = False, model: str = "openai/gpt-4o") -> None:
    core_db.upsert_api_config(
        {
            "name": "Test Magpie",
            "provider": "magpie",
            "base_url": "http://127.0.0.1:8080/v1",
            "api_key": "sk-test",
            "model": model,
            "text_only": text_only,
            "is_active": True,
        }
    )


def test_compliance_db_concurrent_init_and_isolation(ca_client: TestClient) -> None:
    errors: list[Exception] = []

    def _worker() -> None:
        try:
            ca_db.init_db()
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=_worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors

    conn = sqlite3.connect(str(ca_db.get_db_path()))
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    conn.close()

    assert {"check_standards", "audit_prompts", "audit_runs", "consistency_audits", "feedback_rules"} <= tables
    for forbidden in ("visual_audits", "api_configs", "orders", "files"):
        assert forbidden not in tables

    # Health endpoint works cleanly
    r = ca_client.get("/api/compliance/health")
    assert r.status_code == 200 and r.json()["ok"] is True


def test_cross_module_library_sync_with_lab_notes(ca_client: TestClient) -> None:
    # 1. Ingest a standard PDF into standard_library via HTTP API (respects module boundary!)
    pdf = _make_pdf_bytes(
        "EN 71-1:2024\n"
        "4.1 General cleanliness\n"
        "Materials shall be visually clean.\n"
        "5.2 Warning and marking label\n"
        "Toys shall carry a visible WARNING label and instruction manual.\n"
    )
    r_up = ca_client.post("/api/library/upload", files=[("files", ("EN_71-1_2024.pdf", pdf, "application/pdf"))])
    assert r_up.status_code == 200
    doc_id = (r_up.json().get("items") or r_up.json().get("documents"))[0]["id"]

    # Attach lab note to a compliance clause in standard_library
    r_cl = ca_client.get(f"/api/library/documents/{doc_id}/clauses")
    clauses = r_cl.json().get("items") or r_cl.json().get("clauses") or []
    warn_clause = next(c for c in clauses if "warning" in f"{c.get('clause_title','')} {c.get('content','')}".lower())
    r_note = ca_client.post(
        f"/api/library/documents/{doc_id}/notes",
        json={"clause_id": warn_clause["id"], "equipment_code": "CAL-99", "fail_points": "字体高度不足"},
    )
    assert r_note.status_code == 200

    # 2. Direct memory sync from compliance_audit -> standard_library.public_api
    r_list = ca_client.get("/api/compliance/library-sync/standards")
    assert r_list.status_code == 200
    assert any(d["doc_id"] == doc_id for d in r_list.json()["items"])

    r_prev = ca_client.get(f"/api/compliance/library-sync/clauses/{doc_id}", params={"filter_compliance_only": True, "include_notes": True})
    assert r_prev.status_code == 200
    prev_items = r_prev.json()["items"]
    assert len(prev_items) >= 1
    assert any("CAL-99" in (c.get("notes_text") or "") for c in prev_items)

    r_commit = ca_client.post(
        "/api/compliance/library-sync/commit",
        json={"doc_id": doc_id, "category": "manual", "filter_compliance_only": True, "include_notes": True},
    )
    assert r_commit.status_code == 200
    committed = r_commit.json()
    assert committed["notes_count"] >= 1
    assert committed["item"]["source_library_doc_id"] == doc_id
    assert "CAL-99" in committed["item"]["content"]


def test_incremental_recheck_locking_and_unlock() -> None:
    prev = {
        "items": [
            {"clause": "4.1", "status": "PASS", "location": "第 1 页"},
            {"clause": "4.2", "status": "PASS", "location": "第 3 页"},
            {"clause": "4.3", "status": "FAIL", "location": "未找到"},
        ]
    }
    locked, pending = batch_checker.compute_incremental_locks(prev, changed_pages=[3], unlocked_clauses=[])
    assert [x["clause"] for x in locked] == ["4.1"]
    assert sorted(x["clause"] for x in pending) == ["4.2", "4.3"]

    locked2, pending2 = batch_checker.compute_incremental_locks(prev, changed_pages=[3], unlocked_clauses=["4.1"])
    assert locked2 == []
    assert len(pending2) == 3


def test_consistency_dims_text_only_guard_and_public_api(ca_client: TestClient, monkeypatch) -> None:
    # 1. text_only config blocks image carrier
    _seed_core_config(text_only=True, model="deepseek/deepseek-chat")
    up_img = ca_client.post("/api/core/files/upload", files={"file": ("label.png", _make_png_bytes(), "image/png")})
    assert up_img.status_code == 200
    img_id = up_img.json()["file"]["id"]

    r_block = ca_client.post(
        "/api/compliance/consistency/audit",
        json={
            "order_no": "ORD-IMG-1",
            "carriers": [
                {"role": "manual", "manual_text": "Max Load: 100 kg"},
                {"role": "label", "file_id": img_id},
            ],
        },
    )
    assert r_block.status_code == 400
    assert "text_only" in r_block.json()["detail"]

    # 2. Switch to multimodal config, run with selected dimensions (exclude electrical)
    _seed_core_config(text_only=False, model="openai/gpt-4o")
    captured: dict[str, str] = {}

    def _fake_chat(cfg, model, messages):
        captured["system"] = messages[0]["content"]
        return json.dumps(
            {
                "summary": {"conflict_count": 1, "partial_count": 0, "match_count": 1, "na_count": 0, "overall_comment": "载重冲突"},
                "rows": [
                    {"dimension": "型号/货号", "status": "MATCH", "values": [{"role": "manual", "value": "X1"}], "analysis": "一致"},
                    {"dimension": "最大载重/用户体重", "status": "CONFLICT", "values": [{"role": "manual", "value": "120kg"}, {"role": "label", "value": "100kg"}], "analysis": "冲突"},
                ],
            },
            ensure_ascii=False,
        ), ""

    monkeypatch.setattr(llm_bridge, "chat_with_reasoning", _fake_chat)

    r_ok = ca_client.post(
        "/api/compliance/consistency/audit",
        json={
            "order_no": "SHHL260777",
            "project": "折叠椅",
            "dimensions": ["model", "max_load"],
            "custom_fields": ["包装语言"],
            "carriers": [
                {"role": "manual", "manual_text": "Model X1, 120 kg"},
                {"role": "label", "manual_text": "Model X1, 100 kg"},
            ],
        },
    )
    assert r_ok.status_code == 200
    assert "电气与动力参数" not in captured["system"]
    assert "包装语言" in captured["system"]
    aid = r_ok.json()["item"]["id"]

    # Auto upserted to core orders hub
    r_order = ca_client.get("/api/core/orders/SHHL260777")
    assert r_order.status_code == 200
    ca_summary = r_order.json()["item"]["modules"]["compliance_audit"]
    assert ca_summary["consistency_count"] == 1
    assert ca_summary["consistency_latest"]["conflict_count"] == 1

    # Export docx
    r_docx = ca_client.get(f"/api/compliance/consistency/audits/{aid}/export")
    assert r_docx.status_code == 200 and r_docx.content[:2] == b"PK"

    # public_api verdict for Phase 3 report module
    verdict = ca_public_api.get_compliance_verdict_for_report("SHHL260777")
    assert verdict["order_no"] == "SHHL260777"
    assert verdict["latest_consistency"]["conflict_count"] == 1


def test_feedback_rules_injection_and_prompts_reset(ca_client: TestClient) -> None:
    r_rule = ca_client.post(
        "/api/compliance/feedback-rules",
        json={"standard_name": "EN 71-1", "category": "manual", "clause_pattern": "5.2", "lab_rule": "字高不得小于 2.5mm", "expected_tendency": "FAIL"},
    )
    assert r_rule.status_code == 200
    sys_prompt, rule_ids = batch_checker.build_system_prompt("manual", "EN 71-1:2024")
    assert "字高不得小于 2.5mm" in sys_prompt
    assert len(rule_ids) == 1

    # Prompts edit & reset (schema_locked=True)
    p0 = ca_client.get("/api/compliance/prompts/consistency").json()
    assert p0["is_default"] is True and p0["schema_locked"] is True
    p1 = ca_client.put("/api/compliance/prompts/consistency", json={"content": "自定义跨载体规则"}).json()
    assert p1["is_default"] is False and p1["content"] == "自定义跨载体规则"
    p2 = ca_client.post("/api/compliance/prompts/consistency/reset").json()
    assert p2["is_default"] is True
