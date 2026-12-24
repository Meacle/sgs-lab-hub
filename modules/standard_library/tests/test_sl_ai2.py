"""PDF 表格 Markdown、引用图谱/缺册雷达与多跳穿透测试。"""
from __future__ import annotations

from pathlib import Path

import fitz
from fastapi.testclient import TestClient

from modules.standard_library.services.ai2_store import (
    extract_standard_references,
    norm_code,
)
from modules.standard_library.services.doc_parser import parse_standard_document
from modules.standard_library.services.table_md import table_to_markdown
from modules.standard_library.services import multihop as mh_mod


def _pdf_with_table(path: Path, code: str, clause_line: str, body: str) -> Path:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((50, 130), f"{code}:2014\n{clause_line}", fontsize=11)
    page.insert_text((50, 170), body, fontsize=10)

    x0, y0 = 50, 210
    col_ws = [160, 160]
    row_h = 24
    vals = [["Load", "Cycles"], ["1200 N", "50000"], ["1500 N", "100000"]]
    for r in range(4):
        y = y0 + r * row_h
        page.draw_line((x0, y), (x0 + sum(col_ws), y))
    for c in range(3):
        x = x0 + sum(col_ws[:c])
        page.draw_line((x, y0), (x, y0 + 3 * row_h))
    for i, row in enumerate(vals):
        for j, val in enumerate(row):
            page.insert_text((x0 + sum(col_ws[:j]) + 8, y0 + i * row_h + 16), val, fontsize=10)
    doc.save(str(path))
    doc.close()
    return path


def _plain_pdf(path: Path, lines: list[str]) -> Path:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((50, 130), "\n".join(lines), fontsize=11)
    doc.save(str(path))
    doc.close()
    return path


def test_pdf_table_markdown_and_fallback(tmp_path: Path, sl_data_dir: Path) -> None:
    pdf = _pdf_with_table(
        tmp_path / "ISO_4210-6_table.pdf",
        "ISO 4210-6",
        "6.2 Frame load test",
        "The frame shall be loaded according to the values below.",
    )
    parsed = parse_standard_document(pdf)
    clause = next(c for c in parsed["clauses"] if c["clause_id"] == "6.2")
    assert clause["tables_md"]
    assert "|" in clause["tables_md"] and "| --- |" in clause["tables_md"]
    assert "1200 N" in clause["tables_md"] and "50000" in clause["tables_md"]
    assert clause["tables_md"].index("1200 N") < clause["tables_md"].index("1500 N")
    assert "| --- |" in clause["content"]
    assert "【数值表格（Markdown 原表）】" in clause["content"]

    # 假 table 对象：无 to_markdown 时回退 extract；竖线与换行正确清洗
    class FakeTable:
        bbox = (0, 0, 100, 50)

        def extract(self):
            return [["Load", "Note"], ["1200 N", "line1\nline2 | ok"]]

    md = table_to_markdown(FakeTable())
    assert "| Load | Note |" in md and "| --- | --- |" in md
    assert r"line2 \| ok" in md

    # find_tables 抛异常优雅降级，不影响正文
    class BrokenPage:
        def find_tables(self):
            raise RuntimeError("old pymupdf")

    from modules.standard_library.services.table_md import page_markdown_tables

    assert page_markdown_tables(BrokenPage()) == ([], [])

    # 入库后 clauses 接口带 tables_md
    from modules.standard_library.services.library_service import ingest_file

    doc_rec = ingest_file(pdf, source_filename="ISO_4210-6_table.pdf", overrides={"standard_code": "ISO 4210-6"})
    assert doc_rec["standard_code"] == "ISO 4210-6"


def test_table_mocked_find_tables_on_real_pdf(tmp_path: Path) -> None:
    pdf = _plain_pdf(tmp_path / "mock_table.pdf", ["4.1 Strength", "Apply the specified load."])
    real_open = fitz.open

    class FakeFound:
        tables = [
            type(
                "T",
                (),
                {
                    "bbox": (40, 180, 300, 240),
                    "to_markdown": lambda self: "| Force | Cycles |\n|---|---|\n| 900 N | 20000 |",
                },
            )()
        ]

    doc = real_open(str(pdf))
    orig_ft = fitz.Page.find_tables
    try:
        fitz.Page.find_tables = lambda self: FakeFound()  # type: ignore[method-assign]
        parsed = parse_standard_document(pdf)
    finally:
        fitz.Page.find_tables = orig_ft  # type: ignore[method-assign]
        doc.close()
    assert any("900 N" in c.get("tables_md", "") and "| --- |" in c["tables_md"] for c in parsed["clauses"])


def test_reference_extraction_and_radar(sl_client: TestClient, tmp_path: Path) -> None:
    text = "see ISO 4210-6, Clause 6.2 and EN ISO 4210-3, Table 4 and ASTM F2711 and 16 CFR 1512"
    refs = extract_standard_references(text)
    codes = {r["target_std_code"] for r in refs}
    assert "ISO 4210-6" in codes
    assert any("4210-3" in c for c in codes)
    assert "ASTM F2711" in codes
    assert "16 CFR 1512" in codes
    r62 = next(r for r in refs if r["target_std_code"] == "ISO 4210-6")
    assert r62["target_clause_no"] == "6.2"
    assert norm_code("en iso  4210-6") == "EN ISO 4210-6"

    pdf2 = _plain_pdf(
        tmp_path / "ISO 4210-2.pdf",
        ["ISO 4210-2:2014", "6.4 Frame test", "Use ISO 4210-6, Clause 6.2 and ISO 4210-5 for procedure."],
    )
    pdf6 = _plain_pdf(tmp_path / "ISO 4210-6.pdf", ["ISO 4210-6:2014", "6.2 Method", "Test procedure text."])
    r_up2 = sl_client.post(
        "/api/library/upload",
        files=[("files", ("ISO 4210-2.pdf", pdf2.read_bytes(), "application/pdf"))],
    )
    assert r_up2.status_code == 200
    doc2_id = r_up2.json()["items"][0]["id"]
    r_up6 = sl_client.post(
        "/api/library/upload",
        files=[("files", ("ISO 4210-6.pdf", pdf6.read_bytes(), "application/pdf"))],
    )
    assert r_up6.status_code == 200
    doc6_id = r_up6.json()["items"][0]["id"]

    r_radar = sl_client.get("/api/library/reference-radar")
    assert r_radar.status_code == 200
    item2 = next(i for i in r_radar.json()["items"] if i["doc_id"] == doc2_id)
    assert any("4210-6" in c for c in item2["green"])
    assert item2["green_items"] and any(g["doc_id"] == doc6_id for g in item2["green_items"])
    assert any("4210-5" in c for c in item2["red"])
    assert item2["sibling_summary"]["present"]
    assert any("4210-1" in c for c in item2["sibling_summary"]["missing"])

    r_refs = sl_client.get(f"/api/library/documents/{doc2_id}/references")
    assert r_refs.status_code == 200
    assert r_refs.json()["items"]
    assert any("4210-6" in c for c in r_refs.json()["green"])
    assert any("4210-5" in c for c in r_refs.json()["red"])


def test_multihop_two_hops_preconditions_and_missing(sl_client: TestClient, tmp_path: Path) -> None:
    pdf2 = _plain_pdf(
        tmp_path / "ISO 4210-2_mh_src.pdf",
        [
            "ISO 4210-2:2014",
            "6.4 Frame vertical fatigue",
            "The frame vertical fatigue test shall follow ISO 4210-6, Clause 6.2 and ISO 4210-3.",
            "Additional safety reference: ISO 4210-99.",
        ],
    )
    pdf6 = _pdf_with_table(
        tmp_path / "ISO 4210-6_mh_src.pdf",
        "ISO 4210-6",
        "6.2 Fatigue method",
        "Apply cyclic load with the fixture as specified in Table 1.",
    )
    pdf3 = _plain_pdf(
        tmp_path / "ISO 4210-3_mh_src.pdf",
        [
            "ISO 4210-3:2014",
            "5.1 General test conditions",
            "Test frequency shall be max 5 Hz and load tolerance is within 2 percent.",
            "Fixture alignment and ambient temperature of 23 C are required.",
        ],
    )
    for doc_name, blob_path in [("ISO 4210-2.pdf", pdf2), ("ISO 4210-6.pdf", pdf6), ("ISO 4210-3.pdf", pdf3)]:
        r = sl_client.post("/api/library/upload", files=[("files", (doc_name, blob_path.read_bytes(), "application/pdf"))])
        assert r.status_code == 200

    r = sl_client.post("/api/library/multihop/search", json={"query": "车架垂直疲劳 load"})
    assert r.status_code == 200
    data = r.json()
    assert data["hop1"], "hop1 应命中主标准条款"
    assert any("4210-2" in h["standard_code"] for h in data["hop1"])
    assert "frame" in data["synonyms_used"] or "fatigue" in data["synonyms_used"]
    assert any("4210-6" in h["standard_code"] and h["tables_md"] for h in data["hop2"])
    assert all(h.get("via_ref_from") for h in data["hop2"])
    assert data["preconditions"], "应检出 -3 通用分册前置条件"
    assert any(p.get("condition_type") for p in data["preconditions"])
    assert "ISO 4210-99" in data["missing_standards"]
    assert "严禁凭记忆" in data["notice"]

    from modules.standard_library import public_api

    pub = public_api.multihop_lookup("车架垂直疲劳 load")
    assert pub["hop1"] and "ISO 4210-99" in pub["missing_standards"]
    assert public_api.get_reference_radar()
    assert mh_mod.multihop_search("")["query"] == ""
