"""Library documents: ingest, list/get/update, latest flag, delete."""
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


def _sample_text_from_clauses(clauses: list[dict[str, Any]]) -> str:
    parts = []
    for clause in clauses[:8]:
        parts.append(str(clause.get("clause_id") or ""))
        parts.append(str(clause.get("title") or ""))
        parts.append(str(clause.get("content") or "")[:400])
    return "\n".join(parts)


def clauses_from_standard(path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    parsed = parse_standard_document(path)
    rows = []
    for clause in parsed.get("clauses") or []:
        rows.append(
            {
                "clause_no": str(clause.get("clause_id") or ""),
                "clause_title": str(clause.get("title") or ""),
                "content": str(clause.get("content") or ""),
                "page_start": clause.get("page_start"),
                "page_end": clause.get("page_end"),
                "tables_md": str(clause.get("tables_md") or ""),
            }
        )
    return parsed, rows


def clauses_from_workbook(path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    from modules.standard_library.services.excel_parser import parse_sheet_table

    info = inspect_workbook(path)
    rows = []
    for sheet in info.get("sheets") or []:
        if sheet.get("hidden"):
            continue
        table = parse_sheet_table(path, sheet["name"], header_row=sheet.get("detected_header_row"))
        for row in table.get("rows") or []:
            cells = row.get("cells") or {}
            bits = [f"{key}: {value}" for key, value in cells.items() if str(value or "").strip()]
            if not bits:
                continue
            title = next((str(v) for v in cells.values() if str(v or "").strip()), sheet.get("name") or "")
            rows.append(
                {
                    "clause_no": f"{sheet.get('name')}:R{row.get('excel_row')}",
                    "clause_title": title[:180],
                    "content": " | ".join(bits),
                    "page_start": None,
                    "page_end": None,
                }
            )
    return {"page_count": 0, "filename": path.name}, rows


def _recompute_latest(conn, standard_code: str) -> None:
    code = normalize_code(standard_code)
    if not code:
        return
    rows = conn.execute(
        """
        SELECT id, status, version_year, version_label, created_at
          FROM library_documents
         WHERE standard_code = ?
        """,
        (code,),
    ).fetchall()
    chosen = ""
    best = None
    for row in rows:
        if (row["status"] or "") != "active":
            continue
        year = int(row["version_year"] or 0)
        label = str(row["version_label"] or "")
        key = (year, label, row["created_at"] or "", row["id"])
        if best is None or key > best:
            best = key
            chosen = row["id"]
    conn.execute("UPDATE library_documents SET is_latest = 0 WHERE standard_code = ?", (code,))
    if chosen:
        conn.execute("UPDATE library_documents SET is_latest = 1 WHERE id = ?", (chosen,))


def _insert_fts(conn, clause_id: int, doc: dict[str, Any], clause: dict[str, Any]) -> None:
    conn.execute(
        """
        INSERT INTO library_clauses_fts (
            clause_id, doc_id, standard_code, version_label, clause_no, clause_title, content
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            str(clause_id),
            doc["id"],
            fts_fold(doc.get("standard_code") or ""),
            fts_fold(doc.get("version_label") or ""),
            fts_fold(clause.get("clause_no") or ""),
            fts_fold(clause.get("clause_title") or ""),
            fts_fold(clause.get("content") or ""),
        ),
    )


def _delete_fts_for_doc(conn, doc_id: str) -> None:
    conn.execute("DELETE FROM library_clauses_fts WHERE doc_id = ?", (doc_id,))

def store_original(src: Path, filename: str, data: bytes | None = None) -> Path:
    """经 core.file_vault.save_uploaded_file 登记并保存原件，返回落盘绝对路径。"""
    from core import file_vault

    blob = data if data is not None else Path(src).read_bytes()
    rec = file_vault.save_uploaded_file(blob, filename or Path(src).name, module="standard_library")
    return (get_library_dir() / rec["stored_name"]).resolve()


def ingest_file(
    file_path: str | Path,
    source_filename: str | None = None,
    overrides: dict[str, Any] | None = None,
    db_path: Path | None = None,
    copy_into_library: bool = True,
) -> dict[str, Any]:
    init_db(db_path)
    src = Path(file_path)
    filename = source_filename or src.name
    ext = src.suffix.lower()
    if ext in {".pdf", ".docx"}:
        parsed, clauses = clauses_from_standard(src)
        page_count = int(parsed.get("page_count") or 0)
    elif ext in {".xlsx", ".xlsm"}:
        parsed, clauses = clauses_from_workbook(src)
        page_count = 0
    else:
        raise ValueError("知识库只接收 .pdf / .docx / .xlsx / .xlsm")
    meta = infer_metadata(filename, _sample_text_from_clauses(clauses))
    if overrides:
        for key in ("doc_type", "family_code", "standard_code", "version_label", "title", "status"):
            if overrides.get(key):
                meta[key] = str(overrides[key]).strip()
        if overrides.get("version_year") not in (None, ""):
            meta["version_year"] = int(overrides["version_year"])
        if overrides.get("tags") is not None:
            meta["tags"] = overrides["tags"]
    meta["standard_code"] = normalize_code(meta.get("standard_code") or "")
    meta["family_code"] = normalize_code(meta.get("family_code") or "") or family_of(meta["standard_code"])
    doc_id = uuid.uuid4().hex[:12]
    if copy_into_library:
        stored = store_original(src, filename)
    else:
        stored = src
    now = _now_iso()
    with _connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO library_documents (
                id, doc_type, family_code, standard_code, version_label, version_year,
                title, status, is_latest, file_path, file_ext, page_count, tags_json,
                supersedes_doc_id, source_filename, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, NULL, ?, ?)
            """,
            (
                doc_id,
                meta["doc_type"] if meta["doc_type"] in {"standard", "protocol"} else "standard",
                meta["family_code"],
                meta["standard_code"],
                meta["version_label"],
                meta.get("version_year"),
                meta["title"],
                meta["status"] if meta["status"] in {"active", "obsolete", "draft"} else "active",
                str(stored),
                ext.lstrip("."),
                page_count,
                json.dumps(meta.get("tags") or [], ensure_ascii=False),
                filename,
                now,
            ),
        )
        doc_row = {
            "id": doc_id,
            "standard_code": meta["standard_code"],
            "version_label": meta["version_label"],
        }
        for clause in clauses:
            refs = extract_references(
                f"{clause['clause_title']}\n{clause['content']}",
                meta["standard_code"],
            )
            cur = conn.execute(
                """
                INSERT INTO library_clauses (
                    doc_id, clause_no, clause_title, content, page_start, page_end, references_json, tables_md
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    doc_id,
                    clause["clause_no"],
                    clause["clause_title"],
                    clause["content"],
                    clause["page_start"],
                    clause["page_end"],
                    json.dumps(refs, ensure_ascii=False),
                    clause.get("tables_md") or "",
                ),
            )
            _insert_fts(conn, int(cur.lastrowid), doc_row, clause)
        from modules.standard_library.services.ai2_store import rebuild_doc_references

        rebuild_doc_references(doc_id, conn=conn)
        _recompute_latest(conn, meta["standard_code"])
    return get_document(doc_id, db_path=db_path)


def list_documents(db_path: Path | None = None) -> list[dict[str, Any]]:
    init_db(db_path)
    with _connect(db_path) as conn:
        rows = conn.execute(
            """
            SELECT d.*,
                   (SELECT COUNT(*) FROM library_clauses c WHERE c.doc_id = d.id) AS clause_count
              FROM library_documents d
             ORDER BY d.family_code, d.standard_code, d.version_year DESC, d.created_at DESC
            """
        ).fetchall()
    return [_doc_dict(row) for row in rows]


def get_document(doc_id: str, db_path: Path | None = None) -> dict[str, Any]:
    with _connect(db_path) as conn:
        row = conn.execute("SELECT * FROM library_documents WHERE id = ?", (doc_id,)).fetchone()
        if row is None:
            raise KeyError(doc_id)
        count = conn.execute("SELECT COUNT(*) AS n FROM library_clauses WHERE doc_id = ?", (doc_id,)).fetchone()["n"]
    data = _doc_dict(row)
    data["clause_count"] = count
    return data


def _doc_dict(row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "doc_type": row["doc_type"],
        "family_code": row["family_code"],
        "standard_code": row["standard_code"],
        "version_label": row["version_label"],
        "version_year": row["version_year"],
        "title": row["title"],
        "status": row["status"],
        "is_latest": bool(row["is_latest"]),
        "file_path": row["file_path"],
        "file_ext": row["file_ext"],
        "page_count": row["page_count"],
        "tags": json.loads(row["tags_json"] or "[]"),
        "supersedes_doc_id": row["supersedes_doc_id"],
        "source_filename": row["source_filename"],
        "created_at": row["created_at"],
        "datasheet_ref": row["datasheet_ref"] if "datasheet_ref" in row.keys() else "",
        "report_template_status": row["report_template_status"] if "report_template_status" in row.keys() else "",
        "sop_ref": row["sop_ref"] if "sop_ref" in row.keys() else "",
        "last_checked_at": row["last_checked_at"] if "last_checked_at" in row.keys() else "",
        "revision_comparison_id": row["revision_comparison_id"] if "revision_comparison_id" in row.keys() else "",
        "needs_check": needs_standard_check(row),
        "clause_count": row["clause_count"] if "clause_count" in row.keys() else None,
    }


def needs_standard_check(row, today=None) -> bool:
    status = row["status"] if "status" in row.keys() else ""
    if status != "active":
        return False
    raw = row["last_checked_at"] if "last_checked_at" in row.keys() else ""
    if not str(raw or "").strip():
        return True
    from datetime import date, datetime

    checked = datetime.strptime(str(raw)[:10], "%Y-%m-%d").date()
    current = today or date.today()
    return (current - checked).days > 180


def update_document(doc_id: str, fields: dict[str, Any], db_path: Path | None = None) -> dict[str, Any]:
    current = get_document(doc_id, db_path=db_path)
    old_code = current["standard_code"]
    allowed = (
        "doc_type",
        "family_code",
        "standard_code",
        "version_label",
        "title",
        "status",
        "datasheet_ref",
        "report_template_status",
        "sop_ref",
        "last_checked_at",
        "revision_comparison_id",
        "supersedes_doc_id",
    )
    updates = {}
    for key in allowed:
        if key in fields and fields[key] is not None:
            updates[key] = str(fields[key]).strip()
    if "version_year" in fields:
        updates["version_year"] = int(fields["version_year"]) if fields["version_year"] not in (None, "") else None
    if "standard_code" in updates:
        updates["standard_code"] = normalize_code(updates["standard_code"])
        if "family_code" not in updates:
            updates["family_code"] = family_of(updates["standard_code"])
    if "tags" in fields and fields["tags"] is not None:
        updates["tags_json"] = json.dumps(fields["tags"], ensure_ascii=False)
    if not updates:
        return current
    assignments = ", ".join(f"{key} = ?" for key in updates)
    with _connect(db_path) as conn:
        conn.execute(
            f"UPDATE library_documents SET {assignments} WHERE id = ?",
            (*updates.values(), doc_id),
        )
        doc = conn.execute("SELECT * FROM library_documents WHERE id = ?", (doc_id,)).fetchone()
        clauses = conn.execute("SELECT * FROM library_clauses WHERE doc_id = ?", (doc_id,)).fetchall()
        _delete_fts_for_doc(conn, doc_id)
        doc_row = {"id": doc_id, "standard_code": doc["standard_code"], "version_label": doc["version_label"]}
        for clause in clauses:
            _insert_fts(
                conn,
                clause["id"],
                doc_row,
                {
                    "clause_no": clause["clause_no"],
                    "clause_title": clause["clause_title"],
                    "content": clause["content"],
                },
            )
        _recompute_latest(conn, old_code)
        _recompute_latest(conn, doc["standard_code"])
    return get_document(doc_id, db_path=db_path)


def set_latest(doc_id: str, db_path: Path | None = None) -> dict[str, Any]:
    doc = get_document(doc_id, db_path=db_path)
    with _connect(db_path) as conn:
        conn.execute(
            "UPDATE library_documents SET is_latest = 0 WHERE standard_code = ?",
            (doc["standard_code"],),
        )
        conn.execute("UPDATE library_documents SET is_latest = 1 WHERE id = ?", (doc_id,))
    return get_document(doc_id, db_path=db_path)


def delete_document(doc_id: str, db_path: Path | None = None) -> None:
    doc = get_document(doc_id, db_path=db_path)
    with _connect(db_path) as conn:
        _delete_fts_for_doc(conn, doc_id)
        conn.execute("DELETE FROM clause_references WHERE source_doc_id = ?", (doc_id,))
        conn.execute("DELETE FROM reference_scan_log WHERE doc_id = ?", (doc_id,))
        conn.execute("DELETE FROM library_documents WHERE id = ?", (doc_id,))
        _recompute_latest(conn, doc["standard_code"])
    path = Path(doc["file_path"])
    library_root = get_library_dir().resolve()  # core.file_vault 上传目录
    try:
        if path.is_file() and path.resolve().parent == library_root:
            path.unlink()
    except Exception:
        pass


