"""Clause listing and clause notes."""
from __future__ import annotations

from difflib import SequenceMatcher
from pathlib import Path
import json
import re
import shutil
import uuid
from typing import Any

from modules.standard_library.db import get_library_dir, _connect, _now_iso, init_db
from modules.standard_library.services.doc_parser import parse_standard_document
from modules.standard_library.services.excel_parser import inspect_workbook
from modules.standard_library.services.library_service.common import *  # noqa: F401,F403


def list_clauses(doc_id: str, db_path: Path | None = None) -> list[dict[str, Any]]:
    with _connect(db_path) as conn:
        rows = conn.execute(
            """
            SELECT id, doc_id, clause_no, clause_title, content, page_start, page_end, references_json
              FROM library_clauses
             WHERE doc_id = ?
             ORDER BY id
            """,
            (doc_id,),
        ).fetchall()
    notes = notes_for_clauses([row["id"] for row in rows], db_path=db_path)
    return [
        {
            "id": row["id"],
            "doc_id": row["doc_id"],
            "clause_no": row["clause_no"],
            "clause_title": row["clause_title"],
            "content": row["content"],
            "page_start": row["page_start"],
            "page_end": row["page_end"],
            "references": json.loads(row["references_json"] or "[]"),
            "lab_note": notes.get(row["id"]),
        }
        for row in rows
    ]


def _note_dict(row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "doc_id": row["doc_id"],
        "clause_id": row["clause_id"],
        "clause_no": row["clause_no"],
        "equipment_code": row["equipment_code"],
        "fixture_tip": row["fixture_tip"],
        "fail_points": row["fail_points"],
        "audit_note": row["audit_note"],
        "updated_at": row["updated_at"],
    }


def notes_for_clauses(clause_ids: list[int], db_path: Path | None = None) -> dict[int, dict[str, Any]]:
    if not clause_ids:
        return {}
    init_db(db_path)
    marks = ",".join("?" for _ in clause_ids)
    with _connect(db_path) as conn:
        rows = conn.execute(
            f"SELECT * FROM clause_notes WHERE clause_id IN ({marks})",
            tuple(clause_ids),
        ).fetchall()
    return {int(row["clause_id"]): _note_dict(row) for row in rows if row["clause_id"] is not None}


def save_clause_note(doc_id: str, clause_id: int, fields: dict[str, Any], db_path: Path | None = None) -> dict[str, Any]:
    init_db(db_path)
    with _connect(db_path) as conn:
        clause = conn.execute(
            "SELECT id, clause_no FROM library_clauses WHERE id = ? AND doc_id = ?",
            (clause_id, doc_id),
        ).fetchone()
        if clause is None:
            raise KeyError(clause_id)
        existing = conn.execute(
            "SELECT id FROM clause_notes WHERE doc_id = ? AND clause_id = ?",
            (doc_id, clause_id),
        ).fetchone()
        now = _now_iso()
        payload = (
            str(fields.get("equipment_code") or ""),
            str(fields.get("fixture_tip") or ""),
            str(fields.get("fail_points") or ""),
            str(fields.get("audit_note") or ""),
            now,
        )
        if existing:
            conn.execute(
                """
                UPDATE clause_notes
                   SET equipment_code = ?, fixture_tip = ?, fail_points = ?, audit_note = ?, updated_at = ?
                 WHERE id = ?
                """,
                (*payload, existing["id"]),
            )
            note_id = existing["id"]
        else:
            cur = conn.execute(
                """
                INSERT INTO clause_notes (
                    doc_id, clause_id, clause_no, equipment_code, fixture_tip, fail_points, audit_note, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (doc_id, clause_id, clause["clause_no"], *payload),
            )
            note_id = cur.lastrowid
        row = conn.execute("SELECT * FROM clause_notes WHERE id = ?", (note_id,)).fetchone()
    return _note_dict(row)


def delete_clause_note(doc_id: str, clause_id: int, db_path: Path | None = None) -> bool:
    with _connect(db_path) as conn:
        cur = conn.execute(
            "DELETE FROM clause_notes WHERE doc_id = ? AND clause_id = ?",
            (doc_id, clause_id),
        )
        return cur.rowcount > 0


