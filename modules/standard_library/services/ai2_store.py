"""AI 2.0 存储扩展：表格/译文字段、引用图谱、会话与消息表（全部幂等）。"""
from __future__ import annotations

from pathlib import Path
import re
import sqlite3
from typing import Any

from modules.standard_library.db import _connect, _now_iso, init_db


def _add_column_if_missing(conn: sqlite3.Connection, table: str, name: str, typedef: str) -> None:
    cols = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if name not in cols:
        try:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {typedef}")
        except sqlite3.OperationalError as exc:
            if "duplicate column" not in str(exc).lower():
                raise


def ensure_ai2_schema(conn: sqlite3.Connection) -> None:
    _add_column_if_missing(conn, "library_clauses", "tables_md", "TEXT NOT NULL DEFAULT ''")
    _add_column_if_missing(conn, "library_clauses", "translation_zh", "TEXT NOT NULL DEFAULT ''")
    _add_column_if_missing(conn, "clause_notes", "tag", "TEXT NOT NULL DEFAULT ''")
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS clause_references (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_doc_id TEXT NOT NULL,
            source_clause_no TEXT NOT NULL DEFAULT '',
            target_std_code TEXT NOT NULL,
            target_clause_no TEXT NOT NULL DEFAULT '',
            raw_ref_text TEXT NOT NULL DEFAULT '',
            FOREIGN KEY (source_doc_id) REFERENCES library_documents(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_clause_refs_source ON clause_references(source_doc_id);
        CREATE INDEX IF NOT EXISTS idx_clause_refs_target ON clause_references(target_std_code);

        CREATE TABLE IF NOT EXISTS reference_scan_log (
            doc_id TEXT PRIMARY KEY,
            scanned_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS agent_sessions (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL DEFAULT '',
            mode TEXT NOT NULL DEFAULT 'general',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS agent_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            mode TEXT NOT NULL DEFAULT 'general',
            meta_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL,
            FOREIGN KEY (session_id) REFERENCES agent_sessions(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_agent_messages_session ON agent_messages(session_id, id);
        """
    )


_CODE_PART = r"\d{2,6}(?:\s*[-‑–.]\s*\d{1,3})?"
REF_CODE_RE = re.compile(
    r"(?<![A-Za-z0-9])("
    + r"EN\s+ISO\s+" + _CODE_PART
    + r"|ISO/IEC\s+" + _CODE_PART
    + r"|ISO\s+" + _CODE_PART
    + r"|EN\s+" + _CODE_PART
    + r"|ASTM\s*[A-Z]?\d{2,6}(?:\s*[-‑–.]\s*\d{1,3})?"
    + r"|GB/T\s*" + _CODE_PART
    + r"|GB\s*" + _CODE_PART
    + r"|\d{1,2}\s+CFR\s+\d{1,6}"
    + r"|CFR\s+Title\s+\d{1,2}\s+Part\s+\d{1,6}"
    + r")"
    + r"(?:\s*[:：]\s*(?:19|20)\d{2}|\s*\(\s*(?:19|20)\d{2}\s*\)|\s+(?:19|20)\d{2}(?=\s|[,，、;；）)]|$))?"
    + r"((?:\s*,?\s*(?:and\s+)?(?:Clause|Section|Sec\.|Table|条款)\s*[:：]?\s*(?:[0-9]+(?:\.[0-9A-Za-z-]+)*|[A-Z]\d*))?)",
    re.IGNORECASE,
)
TRAILING_CLAUSE_ONLY_RE = re.compile(
    r"^\s*,?\s*(?:Clause|Section|Sec\.|Table|条款)\s*[:：]?\s*"
    r"((?:Table\s+)?[0-9]+(?:\.[0-9A-Za-z-]+)*|[A-Z]\d*)",
    re.IGNORECASE,
)


def norm_code(raw: str) -> str:
    text = str(raw or "").upper()
    for ch in ("‑", "–", "—"):
        text = text.replace(ch, "-")
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"GB\s*/\s*T", "GB/T", text)
    text = re.sub(r"(\d)\s*:\s*(\d)", r"\1:\2", text)
    text = re.sub(r"\s*-\s*", "-", text)
    text = re.sub(r"(\d)\s*\.\s*(\d)", r"\1.\2", text)
    m_cfr1 = re.match(r"^(\d{1,2})\s+CFR\s+(\d+)$", text)
    if m_cfr1:
        return f"{m_cfr1.group(1)} CFR {m_cfr1.group(2)}"
    m_cfr2 = re.match(r"^CFR\s+TITLE\s+(\d{1,2})\s+PART\s+(\d+)$", text)
    if m_cfr2:
        return f"{m_cfr2.group(1)} CFR {m_cfr2.group(2)}"
    m = re.match(r"^(EN ISO|ISO/IEC|ISO|EN|ASTM|GB/T|GB)\s*(.*)$", text)
    if m:
        body = m.group(2).strip()
        if m.group(1) == "ASTM":
            body = re.sub(r"^([A-Z])\s*", r"\1", body) if re.match(r"^[A-Z]", body) else body
            return f"ASTM {body}".strip()
        return f"{m.group(1)} {body}".strip()
    return text


def _body_family(code: str) -> str:
    n = norm_code(code)
    if n.startswith("EN ISO"):
        return "ISO"
    if n.startswith("ISO"):
        return "ISO"
    if n.startswith("GB/T") or n.startswith("GB"):
        return "GB"
    if n.startswith("EN"):
        return "EN"
    if n.startswith("ASTM"):
        return "ASTM"
    if "CFR" in n:
        return "CFR"
    return n.split(" ")[0]


def core_part_number(code: str) -> str:
    n = norm_code(code)
    m_astm = re.match(r"^ASTM\s+([A-Z]?\d+(?:-\d+)?)$", n)
    if m_astm:
        return m_astm.group(1)
    m_cfr = re.match(r"^\d{1,2}\s+CFR\s+(\d+)$", n)
    if m_cfr:
        return m_cfr.group(1)
    m = re.search(r"(\d{2,6})(?:[-.](\d{1,3}))?$", n)
    if not m:
        return ""
    return f"{m.group(1)}-{m.group(2)}" if m.group(2) else m.group(1)


def codes_match(a: str, b: str) -> bool:
    na, nb = norm_code(a), norm_code(b)
    if not na or not nb:
        return False
    if na == nb:
        return True
    if _body_family(na) != _body_family(nb):
        return False
    ca, cb = core_part_number(na), core_part_number(nb)
    return bool(ca and ca == cb)


def series_info(code: str) -> tuple[str, str, str, int] | None:
    """返回 (series_key, 显示前缀, 分册分隔符, 当前分册数字)。"""
    n = norm_code(code)
    m = re.match(r"^(.*?)(\d+)([-.])(\d{1,2})$", n)
    if not m:
        return None
    prefix = f"{m.group(1).strip()} {m.group(2)}".strip() if m.group(1).strip() else m.group(2)
    skey = f"{_body_family(n)}:{int(m.group(2))}"
    return skey, prefix, m.group(3), int(m.group(4))


def _extract_from_match(match: re.Match[str], text: str) -> dict[str, str] | None:
    code = norm_code(match.group(1))
    if not code:
        return None
    tail = match.group(2) or ""
    cm = TRAILING_CLAUSE_ONLY_RE.match(tail)
    target_clause = ""
    if cm:
        raw_c = re.sub(r"\s+", " ", cm.group(1)).strip()
        if raw_c.lower().startswith("table"):
            num = re.sub(r"(?i)^table\s*", "", raw_c).strip()
            target_clause = f"Table {num}"
        else:
            target_clause = raw_c
    end_pos = match.start(2) + (cm.end() if cm else 0)
    raw_text = re.sub(r"\s+", " ", text[match.start():end_pos]).strip()
    return {
        "target_std_code": code,
        "target_clause_no": target_clause,
        "raw_ref_text": raw_text,
    }


def extract_standard_references(text: str) -> list[dict[str, str]]:
    raw = str(text or "")
    found: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for match in REF_CODE_RE.finditer(raw):
        item = _extract_from_match(match, raw)
        if not item:
            continue
        key = (item["target_std_code"], item["target_clause_no"])
        if key in seen:
            continue
        seen.add(key)
        found.append(item)
    return found


extract_clause_references = extract_standard_references


def _rebuild_doc_refs_conn(conn: sqlite3.Connection, doc_id: str) -> int:
    clauses = conn.execute(
        "SELECT clause_no, clause_title, content FROM library_clauses WHERE doc_id = ? ORDER BY id",
        (doc_id,),
    ).fetchall()
    conn.execute("DELETE FROM clause_references WHERE source_doc_id = ?", (doc_id,))
    count = 0
    seen: set[tuple[str, str, str]] = set()
    for row in clauses:
        text = f"{row['clause_title'] or ''}\n{row['content'] or ''}"
        for item in extract_standard_references(text):
            key = (row["clause_no"] or "", item["target_std_code"], item["target_clause_no"])
            if key in seen:
                continue
            seen.add(key)
            conn.execute(
                """
                INSERT INTO clause_references (
                    source_doc_id, source_clause_no, target_std_code, target_clause_no, raw_ref_text
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (doc_id, row["clause_no"] or "", item["target_std_code"], item["target_clause_no"], item["raw_ref_text"]),
            )
            count += 1
    conn.execute(
        "INSERT INTO reference_scan_log (doc_id, scanned_at) VALUES (?, ?) "
        "ON CONFLICT(doc_id) DO UPDATE SET scanned_at = excluded.scanned_at",
        (doc_id, _now_iso()),
    )
    return count


def rebuild_doc_references(
    doc_id: str,
    db_path: Path | None = None,
    conn: sqlite3.Connection | None = None,
) -> int:
    if conn is not None:
        return _rebuild_doc_refs_conn(conn, doc_id)
    init_db(db_path)
    with _connect(db_path) as own_conn:
        return _rebuild_doc_refs_conn(own_conn, doc_id)


def ensure_references_indexed(db_path: Path | None = None) -> int:
    init_db(db_path)
    scanned = 0
    with _connect(db_path) as conn:
        rows = conn.execute(
            """
            SELECT d.id FROM library_documents d
            LEFT JOIN reference_scan_log s ON s.doc_id = d.id
            WHERE s.doc_id IS NULL
            """
        ).fetchall()
        for row in rows:
            _rebuild_doc_refs_conn(conn, row["id"])
            scanned += 1
    return scanned


def find_matching_docs(docs: list[dict[str, Any]], target_code: str) -> list[dict[str, Any]]:
    exact = [d for d in docs if norm_code(d.get("standard_code") or "") == norm_code(target_code)]
    pool = exact or [d for d in docs if codes_match(d.get("standard_code") or "", target_code)]
    return sorted(pool, key=lambda d: (not bool(d.get("is_latest")), d.get("status") != "active", -(d.get("version_year") or 0)))


def radar_for_doc(doc: dict[str, Any], all_docs: list[dict[str, Any]], refs: list[dict[str, Any]]) -> dict[str, Any]:
    green: list[str] = []
    red: list[str] = []
    green_items: list[dict[str, Any]] = []
    red_items: list[dict[str, Any]] = []
    seen_codes: set[str] = set()
    mentioned_sibling_parts: set[int] = set()

    own_series = series_info(doc.get("standard_code") or "")
    # 自身基础号与各分册号集合（结合标题/原文件名找回被简写的 .1 等分册号）
    own_keys: set[str] = {core_part_number(doc.get("standard_code") or "")}
    doc_text = f"{doc.get('source_filename') or ''} {doc.get('title') or ''}"
    for tok in re.findall(r"\d{2,6}(?:\s*[-.\u2011\u2013]\s*\d{1,3})?", doc_text):
        if tok.strip().isdigit() and 1900 <= int(tok.strip()) <= 2099:
            continue
        k = core_part_number(tok)
        if k:
            own_keys.add(k)
    own_keys.discard("")
    for ref in refs:
        code = norm_code(ref["target_std_code"])
        key = core_part_number(code)
        if not code or codes_match(code, doc.get("standard_code") or "") or (key and key in own_keys):
            continue
        r_series = series_info(code)
        if own_series and r_series and r_series[0] == own_series[0]:
            mentioned_sibling_parts.add(r_series[3])
        key = core_part_number(code) or code
        if key in seen_codes:
            continue
        seen_codes.add(key)
        matches = find_matching_docs(all_docs, code)
        if matches:
            green.append(code)
            green_items.append({"code": code, "doc_id": matches[0]["id"]})
        else:
            red.append(code)
            red_items.append({"code": code})

    sibling_summary: dict[str, Any] = {"present": [], "missing": []}
    if own_series:
        skey, prefix, sep, _part = own_series
        part_map: dict[int, list[dict[str, Any]]] = {}
        for d in all_docs:
            ds = series_info(d.get("standard_code") or "")
            if ds and ds[0] == skey:
                part_map.setdefault(ds[3], []).append(d)
        present_parts = sorted(p for p, ds in part_map.items() if ds)
        candidate_parts = sorted({p for p in ({1, 3} | set(present_parts) | mentioned_sibling_parts) if 1 <= p <= 50})
        sibling_summary["present"] = [f"{prefix}{sep}{p}" for p in present_parts]
        sibling_summary["missing"] = [f"{prefix}{sep}{p}" for p in candidate_parts if p not in present_parts]

    return {
        "doc_id": doc["id"],
        "standard_code": doc.get("standard_code") or "",
        "version_label": doc.get("version_label") or "",
        "family_code": doc.get("family_code") or "",
        "green": green,
        "red": red,
        "green_items": green_items,
        "red_items": red_items,
        "sibling_summary": sibling_summary,
    }


def reference_radar(db_path: Path | None = None) -> list[dict[str, Any]]:
    ensure_references_indexed(db_path)
    with _connect(db_path) as conn:
        docs = [dict(r) for r in conn.execute("SELECT * FROM library_documents ORDER BY standard_code, id").fetchall()]
        refs = [dict(r) for r in conn.execute("SELECT * FROM clause_references").fetchall()]
    by_source: dict[str, list[dict[str, Any]]] = {}
    for r in refs:
        by_source.setdefault(r["source_doc_id"], []).append(r)
    return [radar_for_doc(doc, docs, by_source.get(doc["id"], [])) for doc in docs]


def doc_references(doc_id: str, db_path: Path | None = None) -> tuple[list[dict[str, Any]], dict[str, Any]] | None:
    ensure_references_indexed(db_path)
    with _connect(db_path) as conn:
        doc_row = conn.execute("SELECT * FROM library_documents WHERE id = ?", (doc_id,)).fetchone()
        if doc_row is None:
            return None
        doc = dict(doc_row)
        all_docs = [dict(r) for r in conn.execute("SELECT * FROM library_documents").fetchall()]
        items = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM clause_references WHERE source_doc_id = ? ORDER BY id", (doc_id,)
            ).fetchall()
        ]
    summary = radar_for_doc(doc, all_docs, items)
    return items, summary
