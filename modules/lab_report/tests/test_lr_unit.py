"""Unit and integration tests for lab_report module."""
from __future__ import annotations

import sqlite3
import threading

import fitz
from fastapi.testclient import TestClient

from modules.lab_report import db as lr_db
from modules.lab_report import public_api as lr_public_api
from modules.lab_report.services import doc_converter, engine, schema_loader


def test_report_db_concurrent_init_and_isolation(lr_client: TestClient) -> None:
    errors: list[Exception] = []

    def _worker() -> None:
        try:
            lr_db.init_db()
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=_worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors

    conn = sqlite3.connect(str(lr_db.get_db_path()))
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    conn.close()
    assert "reports" in tables
    assert "api_presets" not in tables

    r = lr_client.get("/api/report/health")
    assert r.status_code == 200 and r.json()["ok"] is True


def test_schema_loader_assets_and_engine() -> None:
    standards = schema_loader.list_standards()
    ids = {s["schema_id"] for s in standards}
    assert {"cfr_1512", "en_iso_20957_1_2024", "en_iso_20957_4_2016"} <= ids

    schema = schema_loader.load_schema("cfr_1512")
    linkage = engine.evaluate_linkage(schema["default_sample"], schema)
    assert isinstance(linkage, dict) and len(linkage) > 0

    master_path = schema_loader.ASSETS_DIR / schema["master_template"]
    assert master_path.is_file()


def test_doc_converter_pdf_uses_pymupdf(tmp_path) -> None:
    pdf = tmp_path / "sample.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((50, 72), "Datasheet Sample EN ISO 20957-1", fontsize=12)
    doc.save(str(pdf))
    doc.close()

    txt = doc_converter.extract_document_text(pdf)
    assert "Datasheet Sample" in txt


def test_create_export_docx_and_order_hub_aggregation(lr_client: TestClient) -> None:
    r_create = lr_client.post(
        "/api/report/reports",
        json={
            "order_no": "SHHL260888",
            "sample_model": "Treadmill-Pro",
            "standard_id": "en_iso_20957_1_2024",
            "section_no": "1",
        },
    )
    assert r_create.status_code == 200
    rep = r_create.json()
    rid = rep["id"]
    assert rep["order_no"] == "SHHL260888"

    r_exp = lr_client.post(f"/api/report/reports/{rid}/export")
    assert r_exp.status_code == 200
    assert r_exp.content[:2] == b"PK"

    summary = lr_public_api.get_order_summary("SHHL260888")
    assert summary["status"] == "ok"
    assert summary["count"] == 1
    assert summary["latest_exported_filename"]

    r_order = lr_client.get("/api/core/orders/SHHL260888")
    assert r_order.status_code == 200
    mods = r_order.json()["item"]["modules"]
    assert {"standard_library", "compliance_audit", "lab_report"} <= set(mods.keys())
    assert mods["lab_report"]["count"] == 1

    r_verdict = lr_client.get("/api/report/compliance-verdict/SHHL260888")
    assert r_verdict.status_code == 200
    assert r_verdict.json()["verdict"] == "UNKNOWN"
