"""Clause listing and clause notes / sticky notes."""
from __future__ import annotations

from pathlib import Path
import json
from typing import Any

from modules.standard_library.db import _connect, _now_iso, init_db


def _note_text(row: Any) -> str:
    parts: list[str] = []
    for k in ("fail_points", "audit_note", "fixture_tip"):
        v = str(row[k] or "").strip()
        if v and v not in parts:
            parts.append(v)
    return " / ".join(parts) or str(row["equipment_code"] or "")


def _note_dict(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"],
        "note_id": row["id"],
        "doc_id": row["doc_id"],
        "clause_id": row["clause_id"],
        "clause_no": row["clause_no"],
        "equipment_code": row["equipment_code"],
        "fixture_tip": row["fixture_tip"],
        "fail_points": row["fail_points"],
        "audit_note": row["audit_note"],
        "tag": row["tag"] if "tag" in row.keys() else "",
        "text": _note_text(row),
        "updated_at": row["updated_at"],
    }


def list_clauses(doc_id: str, db_path: Path | None = None) -> list[dict[str, Any]]:
    init_db(db_path)
    with _connect(db_path) as conn:
        rows = conn.execute(
            """
            SELECT id, doc_id, clause_no, clause_title, content, page_start, page_end, references_json,
                   tables_md, translation_zh
              FROM library_clauses
             WHERE doc_id = ?
             ORDER BY id
            """,
            (doc_id,),
        ).fetchall()
        note_rows = conn.execute(
            "SELECT * FROM clause_notes WHERE doc_id = ? ORDER BY id DESC", (doc_id,)
        ).fetchall()

    notes_by_clause: dict[int, list[dict[str, Any]]] = {}
    notes_by_cno: dict[str, list[dict[str, Any]]] = {}
    for nr in note_rows:
        nd = _note_dict(nr)
        if nr["clause_id"] is not None:
            notes_by_clause.setdefault(int(nr["clause_id"]), []).append(nd)
        elif nr["clause_no"]:
            notes_by_cno.setdefault(nr["clause_no"], []).append(nd)

    out = []
    for row in rows:
        matched_notes = list(notes_by_clause.get(row["id"], []))
        known_ids = {n["id"] for n in matched_notes}
        for extra in notes_by_cno.get(row["clause_no"], []):
            if extra["id"] not in known_ids:
                matched_notes.append(extra)
        out.append({
            "id": row["id"],
            "doc_id": row["doc_id"],
            "clause_no": row["clause_no"],
            "clause_title": row["clause_title"],
            "content": row["content"],
            "tables_md": row["tables_md"] or "",
            "translation_zh": row["translation_zh"] or "",
            "page_start": row["page_start"],
            "page_end": row["page_end"],
            "references": json.loads(row["references_json"] or "[]"),
            "lab_note": matched_notes[0] if matched_notes else None,
            "notes": matched_notes,
        })
    return out


def notes_for_clauses(clause_ids: list[int], db_path: Path | None = None) -> dict[int, dict[str, Any]]:
    if not clause_ids:
        return {}
    init_db(db_path)
    marks = ",".join("?" for _ in clause_ids)
    with _connect(db_path) as conn:
        rows = conn.execute(
            f"SELECT * FROM clause_notes WHERE clause_id IN ({marks}) ORDER BY id DESC",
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
            "SELECT id, tag FROM clause_notes WHERE doc_id = ? AND clause_id = ? ORDER BY id DESC LIMIT 1",
            (doc_id, clause_id),
        ).fetchone()
        now = _now_iso()
        tag = str(fields.get("tag") if fields.get("tag") is not None else (existing["tag"] if existing else ""))[:120]
        payload = (
            str(fields.get("equipment_code") or ""),
            str(fields.get("fixture_tip") or ""),
            str(fields.get("fail_points") or ""),
            str(fields.get("audit_note") or ""),
            tag,
            now,
        )
        if existing:
            conn.execute(
                """
                UPDATE clause_notes
                   SET equipment_code = ?, fixture_tip = ?, fail_points = ?, audit_note = ?, tag = ?, updated_at = ?
                 WHERE id = ?
                """,
                (*payload, existing["id"]),
            )
            note_id = existing["id"]
        else:
            cur = conn.execute(
                """
                INSERT INTO clause_notes (
                    doc_id, clause_id, clause_no, equipment_code, fixture_tip, fail_points, audit_note, tag, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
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


def add_sticky_note(
    doc_id: str,
    content: str,
    clause_no: str = "",
    clause_id: int | None = None,
    tag: str = "",
    db_path: Path | None = None,
) -> dict[str, Any]:
    init_db(db_path)
    text = str(content or "").strip()
    if not text:
        raise ValueError("便利贴内容不能为空")
    with _connect(db_path) as conn:
        doc = conn.execute("SELECT id, standard_code FROM library_documents WHERE id = ?", (doc_id,)).fetchone()
        if doc is None:
            raise KeyError(doc_id)
        clause_row = None
        if clause_id is not None:
            clause_row = conn.execute(
                "SELECT id, clause_no FROM library_clauses WHERE id = ? AND doc_id = ?",
                (int(clause_id), doc_id),
            ).fetchone()
            if clause_row is None:
                raise KeyError(int(clause_id))
        elif clause_no:
            clause_row = conn.execute(
                "SELECT id, clause_no FROM library_clauses WHERE doc_id = ? AND clause_no = ? ORDER BY id LIMIT 1",
                (doc_id, str(clause_no)),
            ).fetchone()
        real_cid = clause_row["id"] if clause_row else (int(clause_id) if clause_id is not None else None)
        real_cno = clause_row["clause_no"] if clause_row else str(clause_no or "")
        clean_tag = str(tag or "")[:120]
        cur = conn.execute(
            """
            INSERT INTO clause_notes (
                doc_id, clause_id, clause_no, equipment_code, fixture_tip, fail_points, audit_note, tag, updated_at
            ) VALUES (?, ?, ?, ?, '', '', ?, ?, ?)
            """,
            (doc_id, real_cid, real_cno, clean_tag, text, clean_tag, _now_iso()),
        )
        row = conn.execute("SELECT * FROM clause_notes WHERE id = ?", (int(cur.lastrowid),)).fetchone()
    result = _note_dict(row)
    result["standard_code"] = doc["standard_code"] or ""
    return result


def list_sticky_notes(doc_id: str | None = None, db_path: Path | None = None) -> list[dict[str, Any]]:
    init_db(db_path)
    sql = (
        "SELECT n.*, d.standard_code FROM clause_notes n "
        "LEFT JOIN library_documents d ON d.id = n.doc_id"
    )
    args: tuple[Any, ...] = ()
    if doc_id:
        sql += " WHERE n.doc_id = ?"
        args = (doc_id,)
    sql += " ORDER BY n.id DESC"
    with _connect(db_path) as conn:
        rows = conn.execute(sql, args).fetchall()
    out = []
    for r in rows:
        item = _note_dict(r)
        item["standard_code"] = r["standard_code"] or ""
        out.append(item)
    return out
