"""Route-level tests for /api/library/* and /api/library/diff/*."""
from __future__ import annotations

import io
from pathlib import Path

import fitz
import openpyxl
from fastapi.testclient import TestClient


def _excel_bytes(rows: list[list[str]]) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Tests"
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _pdf_bytes(text: str) -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((50, 72), text, fontsize=11)
    b = doc.tobytes()
    doc.close()
    return b


def test_library_health_upload_notes_search_and_snapshot(sl_client: TestClient) -> None:
    r = sl_client.get("/api/library/health")
    assert r.status_code == 200
    assert r.json()["ok"] is True

    pdf_v1 = _pdf_bytes("EN 1234:2020\n4.1 Safety warning\nWarning label height must be at least 2 mm.\n")
    r_up = sl_client.post(
        "/api/library/upload",
        files=[("files", ("EN_1234_2020.pdf", pdf_v1, "application/pdf"))],
    )
    assert r_up.status_code == 200
    items = r_up.json().get("items") or r_up.json().get("documents") or []
    assert len(items) == 1
    doc_id = items[0]["id"]

    # Clauses + note CRUD
    r_cl = sl_client.get(f"/api/library/documents/{doc_id}/clauses")
    assert r_cl.status_code == 200
    clauses = r_cl.json().get("items") or r_cl.json().get("clauses") or []
    assert len(clauses) >= 1
    cid = clauses[0]["id"]

    r_note = sl_client.post(
        f"/api/library/documents/{doc_id}/notes",
        json={"clause_id": cid, "equipment_code": "CAL-01", "fail_points": "字体过小"},
    )
    assert r_note.status_code == 200

    # Search
    r_s = sl_client.get("/api/library/search", params={"q": "warning"})
    assert r_s.status_code == 200

    # Chain & Snapshot export/import
    r_chain = sl_client.get(f"/api/library/documents/{doc_id}/chain")
    assert r_chain.status_code == 200

    r_exp = sl_client.post("/api/library/snapshot/export")
    assert r_exp.status_code == 200
    assert r_exp.content[:2] == b"PK"

    r_imp = sl_client.post(
        "/api/library/snapshot/import",
        files={"file": ("snap.zip", r_exp.content, "application/zip")},
    )
    assert r_imp.status_code == 200


def test_excel_and_doc_diff_flow(sl_client: TestClient) -> None:
    old_xlsx = _excel_bytes([["Clause", "Requirement", "Limit"], ["4.1", "Drop test", "100 cm"]])
    new_xlsx = _excel_bytes([["Clause", "Requirement", "Limit"], ["4.1", "Drop test", "120 cm"], ["4.2", "Pull test", "50 N"]])

    r_ins = sl_client.post(
        "/api/library/diff/inspect",
        files={
            "old_file": ("old.xlsx", old_xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
            "new_file": ("new.xlsx", new_xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
        },
    )
    assert r_ins.status_code == 200
    ins = r_ins.json()
    sid = ins["session_id"]

    r_cmp = sl_client.post(
        "/api/library/diff/compare",
        json={
            "session_id": sid,
            "sheet_configs": [{"enabled": True, "old_sheet": "Tests", "new_sheet": "Tests", "key_columns": ["Clause"]}],
        },
    )
    assert r_cmp.status_code == 200
    comp = r_cmp.json()
    comp_id = comp["id"]

    r_list = sl_client.get("/api/library/diff/comparisons")
    assert r_list.status_code == 200
    assert any(x["id"] == comp_id for x in r_list.json()["items"])

    r_xlsx = sl_client.get(f"/api/library/diff/comparisons/{comp_id}/export")
    assert r_xlsx.status_code == 200 and r_xlsx.content[:2] == b"PK"

    r_docx = sl_client.get(f"/api/library/diff/comparisons/{comp_id}/export-docx")
    assert r_docx.status_code == 200 and r_docx.content[:2] == b"PK"

    # Doc diff flow
    old_pdf = _pdf_bytes("4.1 Strength\nApply force of 50 N for 10 seconds.\n")
    new_pdf = _pdf_bytes("4.1 Strength\nApply force of 75 N for 10 seconds.\n")
    r_dins = sl_client.post(
        "/api/library/diff/doc/inspect",
        files={
            "old_file": ("old.pdf", old_pdf, "application/pdf"),
            "new_file": ("new.pdf", new_pdf, "application/pdf"),
        },
    )
    assert r_dins.status_code == 200
    r_dcmp = sl_client.post("/api/library/diff/doc/compare", json={"session_id": r_dins.json()["session_id"]})
    assert r_dcmp.status_code == 200
    dc_id = r_dcmp.json()["id"]

    r_page = sl_client.get(f"/api/library/diff/comparisons/{dc_id}/pdf-page", params={"side": "new", "page": 1})
    assert r_page.status_code == 200 and r_page.content.startswith(b"\x89PNG")
