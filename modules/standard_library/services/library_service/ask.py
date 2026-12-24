"""Cross-standard Q&A: penetration of references and aggregate card."""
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
from modules.standard_library.services.library_service.search import _clause_prefix_ok, _hit, retrieve_for_question
from modules.standard_library.services.library_service.documents import get_document
from modules.standard_library.services.library_service.notes import notes_for_clauses


def reextract_references(doc_id: str, db_path: Path | None = None) -> int:
    """Recompute references_json from stored clause text after parser rules change."""
    doc = get_document(doc_id, db_path=db_path)
    updated = 0
    with _connect(db_path) as conn:
        rows = conn.execute(
            "SELECT id, clause_title, content FROM library_clauses WHERE doc_id = ?",
            (doc_id,),
        ).fetchall()
        for row in rows:
            refs = extract_references(f"{row['clause_title']}\n{row['content']}", doc["standard_code"])
            conn.execute(
                "UPDATE library_clauses SET references_json = ? WHERE id = ?",
                (json.dumps(refs, ensure_ascii=False), row["id"]),
            )
            updated += 1
    from modules.standard_library.services.ai2_store import rebuild_doc_references

    rebuild_doc_references(doc_id, db_path=db_path)
    return updated


def _known_codes(conn) -> set[str]:
    rows = conn.execute("SELECT DISTINCT standard_code FROM library_documents").fetchall()
    return {normalize_code(row["standard_code"]) for row in rows if row["standard_code"]}


def _latest_doc_id(conn, standard_code: str, years: list[int] | None = None) -> str:
    code = normalize_code(standard_code)
    if years:
        row = conn.execute(
            """
            SELECT id FROM library_documents
             WHERE standard_code = ? AND version_year IN ({})
             ORDER BY is_latest DESC, version_year DESC
             LIMIT 1
            """.format(",".join("?" for _ in years)),
            (code, *years),
        ).fetchone()
        return row["id"] if row else ""
    row = conn.execute(
        """
        SELECT id FROM library_documents
         WHERE standard_code = ? AND is_latest = 1
         LIMIT 1
        """,
        (code,),
    ).fetchone()
    return row["id"] if row else ""


def _hit_from_id(conn, clause_id: int) -> dict[str, Any] | None:
    row = conn.execute(
        """
        SELECT c.*, d.standard_code, d.version_label, d.version_year, d.status,
               d.is_latest, d.family_code, d.title AS doc_title, d.file_ext, d.doc_type
          FROM library_clauses c
          JOIN library_documents d ON d.id = c.doc_id
         WHERE c.id = ?
        """,
        (clause_id,),
    ).fetchone()
    if row is None:
        return None
    return _hit(row, {"clauses": [], "codes": [], "keywords": ""})


def penetrate_question(question: str, db_path: Path | None = None, char_budget: int = 10000) -> dict[str, Any]:
    """Two-hop lookup. Hop 2 reads only is_latest targets unless the question names a year."""
    bundle = retrieve_for_question(question, db_path=db_path)
    parsed = bundle["intent"]
    hops = list(bundle["hits"])
    seen = {hit["clause_id"] for hit in hops}
    missing: list[str] = []
    used = sum(len(hit.get("content") or "") for hit in hops)
    with _connect(db_path) as conn:
        known = _known_codes(conn)
        for hit in list(hops):
            if used >= char_budget:
                break
            stored = hit.get("references") or []
            live = extract_references(f"{hit.get('clause_title')}\n{hit.get('content')}", hit.get("standard_code") or "")
            tokens = []
            for item in list(stored) + live:
                if isinstance(item, str):
                    tokens.append(item)
            for token in tokens:
                code, clause = split_reference(token)
                if not code or code == hit.get("standard_code"):
                    if clause:
                        code = hit.get("standard_code") or ""
                    else:
                        continue
                if code not in known:
                    if code not in missing and not code.startswith(hit.get("standard_code") or "___"):
                        missing.append(code)
                    continue
                doc_id = _latest_doc_id(conn, code, parsed["years"] or None)
                if not doc_id:
                    if code not in missing:
                        missing.append(code)
                    continue
                rows = conn.execute(
                    """
                    SELECT id, clause_no, clause_title, content
                      FROM library_clauses
                     WHERE doc_id = ?
                    """,
                    (doc_id,),
                ).fetchall()
                chosen = []
                if clause:
                    chosen = [row for row in rows if _clause_prefix_ok(row["clause_no"], clause)]
                if not chosen and parsed["keywords"]:
                    words = [w.lower() for w in parsed["keywords"].split() if len(w) > 1]
                    chosen = [
                        row for row in rows
                        if any(word in f"{row['clause_title']} {row['content']}".lower() for word in words)
                    ][:2]
                for row in chosen[:3]:
                    if row["id"] in seen or used >= char_budget:
                        continue
                    extra = _hit_from_id(conn, row["id"])
                    if extra is None:
                        continue
                    extra["hop"] = 2
                    hops.append(extra)
                    seen.add(row["id"])
                    used += len(extra.get("content") or "")
        family_codes = {family_of(hit.get("standard_code") or "") for hit in hops if hit.get("standard_code")}
        for family in family_codes:
            term_code = f"{family}-1" if family and not family.endswith("-1") else ""
            if not term_code or term_code not in known:
                continue
            doc_id = _latest_doc_id(conn, term_code, None)
            if not doc_id:
                continue
            row = conn.execute(
                """
                SELECT id, content FROM library_clauses
                 WHERE doc_id = ? AND (clause_no = '3' OR clause_no LIKE '3.%')
                 ORDER BY id LIMIT 1
                """,
                (doc_id,),
            ).fetchone()
            if row and row["id"] not in seen and used < char_budget:
                extra = _hit_from_id(conn, row["id"])
                if extra:
                    extra["hop"] = 2
                    extra["role"] = "terms"
                    hops.append(extra)
                    seen.add(row["id"])
                    used += len(row["content"] or "")
    for hit in hops:
        hit.setdefault("hop", 1)
        hit.setdefault("role", "requirement" if hit["hop"] == 1 else "method")
    notes = notes_for_clauses([hit["clause_id"] for hit in hops if hit.get("clause_id")], db_path=db_path)
    for hit in hops:
        hit["lab_note"] = notes.get(hit["clause_id"])
    return {
        "intent": parsed,
        "latest_only": bundle["latest_only"],
        "hits": hops,
        "missing_standards": missing,
        "used_obsolete": any(hit.get("status") == "obsolete" for hit in hops),
    }


def build_aggregate_card(penetration: dict[str, Any]) -> dict[str, Any]:
    hits = penetration.get("hits") or []
    requirement = next((hit for hit in hits if hit.get("hop", 1) == 1), None)
    method = next((hit for hit in hits if hit.get("role") == "method" and hit is not requirement), None)
    terms = next((hit for hit in hits if hit.get("role") == "terms"), None)

    def block(hit):
        if not hit:
            return None
        return {
            "text": (hit.get("content") or "")[:1200],
            "title": hit.get("clause_title") or "",
            "citation": hit.get("citation") or "",
            "doc_id": hit.get("doc_id") or "",
            "page": hit.get("page_start"),
            "file_ext": hit.get("file_ext") or "",
            "standard_code": hit.get("standard_code") or "",
            "version_label": hit.get("version_label") or "",
        }

    return {
        "requirement": block(requirement),
        "method": block(method),
        "terms": block(terms),
    }


def parse_aggregate_card(text: str) -> dict[str, Any]:
    """Accept a model JSON card. Missing or broken JSON becomes empty blocks, not an exception."""
    from modules.standard_library.services.llm_bridge import parse_json_object

    empty = {"text": "", "citation": ""}
    try:
        data = parse_json_object(text)
    except Exception:
        return {"ok": False, "requirement": dict(empty), "method": dict(empty), "terms": dict(empty)}

    def block(key: str) -> dict[str, str]:
        raw = data.get(key) or {}
        if isinstance(raw, str):
            raw = {"text": raw, "citation": ""}
        if not isinstance(raw, dict):
            raw = {}
        return {"text": str(raw.get("text") or ""), "citation": str(raw.get("citation") or "")}

    return {
        "ok": True,
        "requirement": block("requirement"),
        "method": block("method"),
        "terms": block("terms"),
    }


