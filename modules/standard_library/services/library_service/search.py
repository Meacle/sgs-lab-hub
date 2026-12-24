"""FTS search and question retrieval."""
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


def _snippet(content: str, needles: list[str]) -> str:
    text = str(content or "")
    lower = text.lower()
    idx = -1
    hit = ""
    for needle in needles:
        if not needle:
            continue
        found = lower.find(needle.lower())
        if found >= 0 and (idx < 0 or found < idx):
            idx = found
            hit = needle
    if idx < 0:
        return text[:180]
    start = max(0, idx - 40)
    end = min(len(text), idx + len(hit) + 80)
    chunk = text[start:end]
    if hit:
        chunk = re.sub(re.escape(hit), lambda m: f"[[{m.group(0)}]]", chunk, count=1, flags=re.IGNORECASE)
    prefix = "…" if start else ""
    suffix = "…" if end < len(text) else ""
    return prefix + chunk + suffix


def _clause_prefix_ok(clause_no: str, wanted: str) -> bool:
    left = str(clause_no or "").strip()
    right = str(wanted or "").strip()
    if not right:
        return True
    tail = left.split(":")[-1]
    return left == right or left.startswith(right + ".") or tail == right or tail.startswith(right + ".")


def search_library(
    q: str,
    latest_only: bool = True,
    family: str = "",
    db_path: Path | None = None,
    limit: int = 30,
) -> list[dict[str, Any]]:
    init_db(db_path)
    parsed = parse_search_query(q)
    if not parsed["raw"]:
        return []
    where = ["1 = 1"]
    args: list[Any] = []
    if latest_only:
        where.append("d.is_latest = 1")
    if family:
        where.append("d.family_code = ?")
        args.append(normalize_code(family))
    code_sql = ""
    if parsed["codes"]:
        likes = []
        for code in parsed["codes"]:
            likes.append("(d.standard_code LIKE ? OR d.family_code LIKE ?)")
            args.extend([f"%{code}%", f"%{code}%"])
        code_sql = " AND (" + " OR ".join(likes) + ")"
    hits: dict[int, dict[str, Any]] = {}
    with _connect(db_path) as conn:
        if parsed["clauses"] or parsed["codes"]:
            rows = conn.execute(
                f"""
                SELECT c.*, d.standard_code, d.version_label, d.version_year, d.status,
                       d.is_latest, d.family_code, d.title AS doc_title, d.file_ext, d.doc_type
                  FROM library_clauses c
                  JOIN library_documents d ON d.id = c.doc_id
                 WHERE {' AND '.join(where)} {code_sql}
                """,
                args,
            ).fetchall()
            for row in rows:
                if parsed["clauses"] and not any(_clause_prefix_ok(row["clause_no"], cno) for cno in parsed["clauses"]):
                    continue
                hits[row["id"]] = _hit(row, parsed)
        match = fts_match_query(parsed["keywords"] or ("" if parsed["clauses"] else parsed["raw"]))
        if match and (parsed["keywords"] or not parsed["clauses"]):
            fts_args = list(args)
            try:
                fts_rows = conn.execute(
                    f"""
                    SELECT c.*, d.standard_code, d.version_label, d.version_year, d.status,
                           d.is_latest, d.family_code, d.title AS doc_title, d.file_ext, d.doc_type
                      FROM library_clauses_fts f
                      JOIN library_clauses c ON c.id = CAST(f.clause_id AS INTEGER)
                      JOIN library_documents d ON d.id = c.doc_id
                     WHERE library_clauses_fts MATCH ?
                       AND {' AND '.join(where)} {code_sql}
                     LIMIT ?
                    """,
                    [match, *fts_args, limit],
                ).fetchall()
            except Exception:
                fts_rows = []
            for row in fts_rows:
                hits.setdefault(row["id"], _hit(row, parsed))
    ordered = list(hits.values())
    ordered.sort(key=lambda item: (not item["exact_clause"], item["standard_code"], item["clause_no"]))
    result = ordered[:limit]
    if result:
        doc_ids = list({h["doc_id"] for h in result})
        marks = ",".join("?" for _ in doc_ids)
        from modules.standard_library.services.library_service.notes import _note_dict

        with _connect(db_path) as conn:
            nrows = conn.execute(
                f"SELECT * FROM clause_notes WHERE doc_id IN ({marks}) ORDER BY id DESC", tuple(doc_ids)
            ).fetchall()
        for h in result:
            h["notes"] = [
                _note_dict(n) for n in nrows
                if n["clause_id"] == h.get("clause_id")
                or (n["clause_id"] is None and n["clause_no"] == h.get("clause_no"))
            ]
    return result


def _hit(row, parsed: dict[str, Any]) -> dict[str, Any]:
    exact = bool(parsed["clauses"]) and any(_clause_prefix_ok(row["clause_no"], cno) for cno in parsed["clauses"])
    needles = parsed["clauses"] + parsed["codes"] + [parsed["keywords"]]
    return {
        "clause_id": row["id"],
        "doc_id": row["doc_id"],
        "doc_type": row["doc_type"],
        "family_code": row["family_code"],
        "standard_code": row["standard_code"],
        "version_label": row["version_label"],
        "version_year": row["version_year"],
        "status": row["status"],
        "is_latest": bool(row["is_latest"]),
        "file_ext": row["file_ext"],
        "doc_title": row["doc_title"],
        "clause_no": row["clause_no"],
        "clause_title": row["clause_title"],
        "content": row["content"],
        "tables_md": row["tables_md"] if "tables_md" in row.keys() else "",
        "translation_zh": row["translation_zh"] if "translation_zh" in row.keys() else "",
        "page_start": row["page_start"],
        "page_end": row["page_end"],
        "references": json.loads(row["references_json"] or "[]"),
        "snippet": _snippet(row["content"], [n for n in needles if n]),
        "exact_clause": exact,
        "citation": _citation(row),
    }


def _citation(row) -> str:
    year = row["version_label"] or (str(row["version_year"]) if row["version_year"] else "")
    code = row["standard_code"] or row["doc_title"] or "文档"
    label = f"{code}:{year}" if year and year not in code else code
    page = row["page_start"] or row["page_end"]
    page_bit = f"P.{page}" if page else "无页码"
    return f"{label} · {row['clause_no']} · {page_bit}"


def _title_sim(a: str, b: str) -> float:
    return SequenceMatcher(None, (a or "").lower(), (b or "").lower()).ratio()


def retrieve_for_question(question: str, db_path: Path | None = None) -> dict[str, Any]:
    parsed = parse_search_query(question)
    years = parsed["years"]
    latest_only = not years
    hits = search_library(
        question,
        latest_only=latest_only,
        db_path=db_path,
        limit=40,
    )
    if years:
        hits = [
            hit for hit in hits
            if int(hit.get("version_year") or 0) in years or any(str(y) in str(hit.get("version_label") or "") for y in years)
        ]
        if parsed["clauses"] and len({hit["doc_id"] for hit in hits}) >= 1:
            hits = _fill_shifted_clauses(hits, parsed, years, db_path)
    obsolete = [hit for hit in hits if hit.get("status") == "obsolete"]
    return {
        "intent": parsed,
        "latest_only": latest_only,
        "hits": hits[:12],
        "used_obsolete": bool(obsolete),
    }


def _fill_shifted_clauses(hits, parsed, years, db_path) -> list[dict[str, Any]]:
    """If a requested version has no same-number clause, recall by the sibling title."""
    if not hits or not parsed["clauses"]:
        return hits
    titles = [hit["clause_title"] for hit in hits if hit.get("clause_title")]
    if not titles:
        return hits
    extra_query = " ".join(titles[:2])
    more = search_library(extra_query, latest_only=False, db_path=db_path, limit=20)
    seen = {hit["clause_id"] for hit in hits}
    for hit in more:
        if hit["clause_id"] in seen:
            continue
        if years and int(hit.get("version_year") or 0) not in years and not any(str(y) in str(hit.get("version_label") or "") for y in years):
            continue
        if max(_title_sim(hit["clause_title"], title) for title in titles) < 0.45:
            continue
        if any(_clause_prefix_ok(hit["clause_no"], cno) for cno in parsed["clauses"]):
            continue
        hits.append(hit)
        seen.add(hit["clause_id"])
    return hits


