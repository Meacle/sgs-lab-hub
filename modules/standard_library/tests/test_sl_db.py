"""Database isolation and schema tests for modules.standard_library.db."""
from __future__ import annotations

import sqlite3
from pathlib import Path

from modules.standard_library import db as sl_db


def test_library_db_excludes_api_configs_and_creates_fts(sl_data_dir: Path) -> None:
    db_path = sl_db.get_db_path()
    assert db_path == sl_data_dir / "library.db"
    assert db_path.is_file()

    conn = sqlite3.connect(str(db_path))
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    conn.close()

    assert "api_configs" not in tables
    assert {"comparisons", "row_reviews", "library_documents", "library_clauses", "library_clauses_fts", "clause_notes"} <= tables


def test_comparisons_and_reviews_crud(sl_data_dir: Path) -> None:
    cid = sl_db.save_comparison(
        old_filename="proto_v1.xlsx",
        new_filename="proto_v2.xlsx",
        old_file_path="",
        new_file_path="",
        options={"ignore_whitespace": True},
        summary={"total": 1},
        result={"sheets": []},
        mode="excel",
    )
    items = sl_db.list_comparisons()
    assert len(items) == 1 and items[0]["id"] == cid

    rev = sl_db.upsert_row_review(cid, "r1", tag="已确认", note="需更新SOP")
    assert rev["tag"] == "已确认"
    comp = sl_db.get_comparison(cid)
    assert comp is not None and comp["reviews"]["r1"]["note"] == "需更新SOP"

    assert sl_db.delete_comparison(cid) is True
    assert sl_db.get_comparison(cid) is None
