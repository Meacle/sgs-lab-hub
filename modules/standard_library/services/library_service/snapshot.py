"""Snapshot export/import (zip)."""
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
from modules.standard_library.services.library_service.documents import _insert_fts, _recompute_latest, store_original


def export_snapshot(full: bool = False, db_path: Path | None = None) -> bytes:
    """Knowledge-base zip only. API keys and comparison tasks are never included."""
    import io
    import zipfile

    init_db(db_path)
    with _connect(db_path) as conn:
        documents = [dict(row) for row in conn.execute("SELECT * FROM library_documents").fetchall()]
        clauses = [dict(row) for row in conn.execute("SELECT * FROM library_clauses").fetchall()]
        notes = [dict(row) for row in conn.execute("SELECT * FROM clause_notes").fetchall()]
    stored_paths = {doc["id"]: Path(doc.get("file_path") or "") for doc in documents}
    for doc in documents:
        doc.pop("file_path", None)
    manifest = {
        "kind": "sgs-library-snapshot",
        "version": "2.4.0",
        "full": bool(full),
        "documents": documents,
        "clauses": clauses,
        "notes": notes,
    }
    raw = json.dumps(manifest, ensure_ascii=False).encode("utf-8")
    if b"api_key" in raw.lower() or b"sk-" in raw:
        raise RuntimeError("快照意外包含敏感配置")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", raw)
        if full:
            for doc in documents:
                stored = stored_paths.get(doc["id"]) or Path("")
                if stored.is_file():
                    archive.write(stored, f"library_files/{doc['id']}.{doc.get('file_ext') or 'bin'}")
    return buffer.getvalue()


def _safe_zip_name(name: str) -> str:
    normalized = name.replace("\\", "/").lstrip("/")
    parts = [part for part in normalized.split("/") if part not in ("", ".")]
    if any(part == ".." for part in parts):
        raise ValueError(f"检测到非法压缩包路径（Zip-Slip 拦截）：{name}")
    return "/".join(parts)


def import_snapshot(zip_bytes: bytes, db_path: Path | None = None) -> dict[str, int]:
    import io
    import zipfile

    init_db(db_path)
    added = skipped = notes_merged = 0
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as archive:
        manifest_name = ""
        for info in archive.infolist():
            safe = _safe_zip_name(info.filename)
            if safe == "manifest.json":
                manifest_name = info.filename
        if not manifest_name:
            raise ValueError("快照缺少 manifest.json")
        manifest = json.loads(archive.read(manifest_name).decode("utf-8"))
        if manifest.get("kind") != "sgs-library-snapshot" or "documents" not in manifest:
            raise ValueError("manifest.json 结构无效")
        files = {}
        for info in archive.infolist():
            safe = _safe_zip_name(info.filename)
            if safe.startswith("library_files/") and not info.is_dir():
                files[Path(safe).name] = archive.read(info.filename)
    touched = set()
    with _connect(db_path) as conn:
        for doc in manifest["documents"]:
            code = normalize_code(doc.get("standard_code") or "")
            label = str(doc.get("version_label") or "")
            existing = conn.execute(
                "SELECT * FROM library_documents WHERE standard_code = ? AND version_label = ?",
                (code, label),
            ).fetchone()
            if existing:
                skipped += 1
                fill = {}
                for key in ("datasheet_ref", "report_template_status", "sop_ref", "last_checked_at", "revision_comparison_id"):
                    if not str(existing[key] or "").strip() and str(doc.get(key) or "").strip():
                        fill[key] = doc[key]
                if fill:
                    assignments = ", ".join(f"{key} = ?" for key in fill)
                    conn.execute(
                        f"UPDATE library_documents SET {assignments} WHERE id = ?",
                        (*fill.values(), existing["id"]),
                    )
                local_clauses = {
                    row["clause_no"]: row["id"]
                    for row in conn.execute(
                        "SELECT id, clause_no FROM library_clauses WHERE doc_id = ?",
                        (existing["id"],),
                    ).fetchall()
                }
                for note in manifest.get("notes") or []:
                    if note.get("doc_id") != doc.get("id"):
                        continue
                    clause_id = local_clauses.get(note.get("clause_no") or "")
                    if not clause_id:
                        continue
                    duplicate = conn.execute(
                        """
                        SELECT 1 FROM clause_notes
                         WHERE doc_id = ? AND clause_no = ? AND equipment_code = ?
                           AND fixture_tip = ? AND fail_points = ? AND audit_note = ?
                        """,
                        (
                            existing["id"],
                            note.get("clause_no") or "",
                            note.get("equipment_code") or "",
                            note.get("fixture_tip") or "",
                            note.get("fail_points") or "",
                            note.get("audit_note") or "",
                        ),
                    ).fetchone()
                    if duplicate:
                        continue
                    conn.execute(
                        """
                        INSERT INTO clause_notes (
                            doc_id, clause_id, clause_no, equipment_code, fixture_tip, fail_points, audit_note, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            existing["id"],
                            clause_id,
                            note.get("clause_no") or "",
                            note.get("equipment_code") or "",
                            note.get("fixture_tip") or "",
                            note.get("fail_points") or "",
                            note.get("audit_note") or "",
                            note.get("updated_at") or _now_iso(),
                        ),
                    )
                    notes_merged += 1
                continue
            new_id = uuid.uuid4().hex[:12]
            ext = str(doc.get("file_ext") or "bin").lstrip(".")
            blob = files.get(f"{doc.get('id')}.{ext}")
            stored = ""
            if blob:
                stored = str(store_original(Path(f"{new_id}.{ext}"), f"{new_id}.{ext}", data=blob))
            conn.execute(
                """
                INSERT INTO library_documents (
                    id, doc_type, family_code, standard_code, version_label, version_year, title, status,
                    is_latest, file_path, file_ext, page_count, tags_json, supersedes_doc_id, source_filename,
                    created_at, datasheet_ref, report_template_status, sop_ref, last_checked_at, revision_comparison_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    new_id,
                    doc.get("doc_type") or "standard",
                    doc.get("family_code") or "",
                    code,
                    label,
                    doc.get("version_year"),
                    doc.get("title") or "",
                    doc.get("status") or "active",
                    stored,
                    ext,
                    int(doc.get("page_count") or 0),
                    doc.get("tags_json") or "[]",
                    None,
                    doc.get("source_filename") or "",
                    doc.get("created_at") or _now_iso(),
                    doc.get("datasheet_ref") or "",
                    doc.get("report_template_status") or "",
                    doc.get("sop_ref") or "",
                    doc.get("last_checked_at") or "",
                    doc.get("revision_comparison_id") or "",
                ),
            )
            id_map = {}
            for clause in manifest.get("clauses") or []:
                if clause.get("doc_id") != doc.get("id"):
                    continue
                cur = conn.execute(
                    """
                    INSERT INTO library_clauses (
                        doc_id, clause_no, clause_title, content, page_start, page_end, references_json, tables_md
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        new_id,
                        clause.get("clause_no") or "",
                        clause.get("clause_title") or "",
                        clause.get("content") or "",
                        clause.get("page_start"),
                        clause.get("page_end"),
                        clause.get("references_json") or "[]",
                        clause.get("tables_md") or "",
                    ),
                )
                id_map[clause.get("id")] = cur.lastrowid
                _insert_fts(
                    conn,
                    int(cur.lastrowid),
                    {"id": new_id, "standard_code": code, "version_label": label},
                    clause,
                )
            from modules.standard_library.services.ai2_store import rebuild_doc_references

            rebuild_doc_references(new_id, conn=conn)
            for note in manifest.get("notes") or []:
                if note.get("doc_id") != doc.get("id"):
                    continue
                conn.execute(
                    """
                    INSERT INTO clause_notes (
                        doc_id, clause_id, clause_no, equipment_code, fixture_tip, fail_points, audit_note, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        new_id,
                        id_map.get(note.get("clause_id")),
                        note.get("clause_no") or "",
                        note.get("equipment_code") or "",
                        note.get("fixture_tip") or "",
                        note.get("fail_points") or "",
                        note.get("audit_note") or "",
                        note.get("updated_at") or _now_iso(),
                    ),
                )
                notes_merged += 1
            touched.add(code)
            added += 1
        for code in touched:
            _recompute_latest(conn, code)
    return {"added": added, "skipped": skipped, "notes_merged": notes_merged}
