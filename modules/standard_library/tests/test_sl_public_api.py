"""Contract tests for modules.standard_library.public_api."""
from __future__ import annotations

from pathlib import Path

import fitz

from modules.standard_library import public_api
from modules.standard_library.services.library_service import ingest_file, save_clause_note


def _make_standard_pdf(path: Path) -> Path:
    doc = fitz.open()
    page = doc.new_page()
    text = (
        "EN 71-1:2024\n"
        "4 General requirements\n"
        "4.1 Material cleanliness\n"
        "Toys and the materials used must be visually clean and free from infestation.\n"
        "5.2 Warning and marking requirements\n"
        "Toys shall carry a visible WARNING label and user instruction manual in the packaging.\n"
        "6.1 使用说明与警示标签\n"
        "产品包装及说明书应包含清晰的中英文警示语与铭牌信息。\n"
    )
    page.insert_text((50, 60), text, fontsize=11)
    doc.save(str(path))
    doc.close()
    return path


def test_public_api_list_and_filter_clauses(sl_data_dir: Path, tmp_path: Path) -> None:
    assert public_api.list_available_standards() == []
    assert public_api.get_standard_clauses("nonexistent-id") == []

    pdf = _make_standard_pdf(tmp_path / "EN_71-1_2024.pdf")
    doc = ingest_file(pdf, source_filename="EN_71-1_2024.pdf")
    doc_id = doc["id"]

    standards = public_api.list_available_standards()
    assert len(standards) == 1
    assert standards[0]["doc_id"] == doc_id
    assert standards[0]["page_count"] == 1
    assert standards[0]["clause_count"] >= 1

    all_clauses = public_api.get_standard_clauses(doc_id, filter_compliance_only=False, include_notes=True)
    assert len(all_clauses) >= 1

    # Add a lab note on the first clause and ensure include_notes attaches it
    first_cid = all_clauses[0]["id"]
    save_clause_note(
        doc_id=doc_id,
        clause_id=first_cid,
        fields={
            "equipment_code": "EQ-001",
            "fixture_tip": "使用标准夹具A",
            "fail_points": "边缘易毛刺",
            "audit_note": "重点核对",
        },
    )

    with_notes = public_api.get_standard_clauses(doc_id, filter_compliance_only=False, include_notes=True)
    matched = [c for c in with_notes if c["id"] == first_cid]
    assert matched and "EQ-001" in matched[0]["notes_text"]
    assert matched[0]["notes"][0]["equipment_code"] == "EQ-001"

    without_notes = public_api.get_standard_clauses(doc_id, filter_compliance_only=False, include_notes=False)
    assert "notes" not in without_notes[0]

    # Compliance-only regex filter keeps warning/label/manual clauses
    comp_clauses = public_api.get_standard_clauses(doc_id, filter_compliance_only=True, include_notes=False)
    assert len(comp_clauses) >= 1
    for c in comp_clauses:
        assert public_api.COMPLIANCE_CLAUSE_RE.search(f"{c['clause_no']} {c['title']} {c['content']}")


def test_public_api_get_order_summary_never_raises(sl_data_dir: Path) -> None:
    summary = public_api.get_order_summary("SHHL260099")
    assert summary["module"] == "standard_library"
    assert summary["order_no"] == "SHHL260099"
    assert summary["status"] in ("ok", "empty")
    assert isinstance(summary["count"], int)
    assert isinstance(summary["items"], list)
