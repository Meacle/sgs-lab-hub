"""lab_report 专属 SQLite 存储（独占 data/report.db，带 _INIT_LOCK 防并发竞态，无 api_presets 表）。"""
from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from core import db as core_db
from core import paths as core_paths

DB_FILENAME = "report.db"
_INIT_LOCK = threading.Lock()


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def get_db_path() -> Path:
    """调用时动态解析路径，遵守 SGS_HUB_DATA_DIR。"""
    return core_paths.get_data_dir() / DB_FILENAME


def init_db() -> Path:
    path = get_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with _INIT_LOCK:
        conn = sqlite3.connect(str(path), timeout=30.0)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA foreign_keys=ON;")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS reports (
                    id TEXT PRIMARY KEY,
                    order_no TEXT NOT NULL DEFAULT '',
                    standard_id TEXT NOT NULL,
                    report_no TEXT NOT NULL DEFAULT '',
                    sample_model TEXT NOT NULL DEFAULT '',
                    section_no TEXT NOT NULL DEFAULT '1',
                    status TEXT NOT NULL DEFAULT 'draft',
                    sample_json TEXT NOT NULL,
                    clauses_json TEXT NOT NULL,
                    standards_json TEXT NOT NULL DEFAULT '',
                    exported_filename TEXT NOT NULL DEFAULT '',
                    exported_at TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_reports_updated ON reports(updated_at DESC);
                CREATE INDEX IF NOT EXISTS idx_reports_standard ON reports(standard_id);
                CREATE INDEX IF NOT EXISTS idx_reports_order ON reports(order_no);
                """
            )
            conn.commit()
        finally:
            conn.close()
    return path


def _connect() -> sqlite3.Connection:
    path = init_db()
    conn = sqlite3.connect(str(path), timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.execute("PRAGMA busy_timeout=30000;")
    return conn


def _row_to_dict(row: sqlite3.Row, include_payload: bool = True) -> dict[str, Any]:
    item: dict[str, Any] = {
        "id": row["id"],
        "order_no": row["order_no"],
        "standard_id": row["standard_id"],
        "report_no": row["report_no"],
        "sample_model": row["sample_model"],
        "section_no": row["section_no"],
        "status": row["status"],
        "exported_filename": row["exported_filename"],
        "exported_at": row["exported_at"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }
    if include_payload:
        item["sample"] = json.loads(row["sample_json"])
        item["clause_results"] = json.loads(row["clauses_json"])
        raw_stds = row["standards_json"] or ""
        item["standards_data"] = (
            json.loads(raw_stds)
            if raw_stds
            else [{"standard_id": row["standard_id"], "sample": item["sample"], "clause_results": item["clause_results"]}]
        )
    else:
        raw_stds = row["standards_json"] or ""
        item["standard_ids"] = [s.get("standard_id", "") for s in json.loads(raw_stds)] if raw_stds else [row["standard_id"]]
        clauses = json.loads(row["clauses_json"])
        total = len(clauses)
        confirmed = sum(1 for v in clauses.values() if isinstance(v, dict) and v.get("confirmed"))
        non_pass = sum(
            1 for v in clauses.values() if isinstance(v, dict) and v.get("result") not in ("Pass", "-", "")
        )
        pct = round(confirmed / total * 100) if total else 0
        item["summary"] = {"total": total, "confirmed": confirmed, "non_pass": non_pass, "completion_pct": pct}
    return item


def _sync_core_order(order_no: str, sample_model: str) -> None:
    key = (order_no or "").strip()
    if key:
        core_db.upsert_order({"order_no": key, "product_name": (sample_model or "").strip() or key})


def list_reports(q: str = "", standard_id: str = "", order_no: str = "") -> list[dict[str, Any]]:
    sql = "SELECT * FROM reports WHERE 1=1"
    params: list[Any] = []
    if standard_id:
        sql += " AND standard_id = ?"
        params.append(standard_id)
    if order_no.strip():
        sql += " AND order_no = ? COLLATE NOCASE"
        params.append(order_no.strip())
    if q.strip():
        like = f"%{q.strip()}%"
        sql += " AND (order_no LIKE ? OR report_no LIKE ? OR sample_model LIKE ? OR exported_filename LIKE ?)"
        params.extend([like, like, like, like])
    sql += " ORDER BY updated_at DESC LIMIT 200"
    with _connect() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [_row_to_dict(r, include_payload=False) for r in rows]


def get_report(report_id: str) -> dict[str, Any] | None:
    with _connect() as conn:
        row = conn.execute("SELECT * FROM reports WHERE id = ?", (report_id,)).fetchone()
    return _row_to_dict(row, include_payload=True) if row else None


def create_report(
    standard_id: str,
    report_no: str,
    sample_model: str,
    section_no: str,
    sample: dict[str, Any],
    clause_results: dict[str, Any],
    standards_data: list[dict[str, Any]] | None = None,
    order_no: str = "",
) -> dict[str, Any]:
    rid = uuid.uuid4().hex[:12]
    now = _now_iso()
    ord_key = (order_no or report_no or "").strip()
    _sync_core_order(ord_key, sample_model)
    stds_payload = standards_data or [{"standard_id": standard_id, "sample": sample, "clause_results": clause_results}]
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO reports (
                id, order_no, standard_id, report_no, sample_model, section_no, status,
                sample_json, clauses_json, standards_json, exported_filename, exported_at, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'draft', ?, ?, ?, '', '', ?, ?)
            """,
            (
                rid,
                ord_key,
                standard_id,
                report_no.strip(),
                sample_model.strip(),
                section_no.strip() or "1",
                json.dumps(sample, ensure_ascii=False),
                json.dumps(clause_results, ensure_ascii=False),
                json.dumps(stds_payload, ensure_ascii=False),
                now,
                now,
            ),
        )
    return get_report(rid)  # type: ignore[return-value]


def update_report(
    report_id: str,
    report_no: str,
    sample_model: str,
    section_no: str,
    sample: dict[str, Any],
    clause_results: dict[str, Any],
    standards_data: list[dict[str, Any]] | None = None,
    order_no: str = "",
) -> dict[str, Any] | None:
    now = _now_iso()
    ord_key = (order_no or report_no or "").strip()
    _sync_core_order(ord_key, sample_model)
    with _connect() as conn:
        if standards_data is not None and len(standards_data) > 0:
            first = standards_data[0]
            cur = conn.execute(
                """
                UPDATE reports
                SET order_no = COALESCE(NULLIF(?, ''), order_no),
                    standard_id = COALESCE(NULLIF(?, ''), standard_id),
                    report_no = ?, sample_model = ?, section_no = ?,
                    sample_json = ?, clauses_json = ?, standards_json = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    ord_key,
                    first.get("standard_id") or "",
                    report_no.strip(),
                    sample_model.strip(),
                    section_no.strip() or "1",
                    json.dumps(first.get("sample") or sample, ensure_ascii=False),
                    json.dumps(first.get("clause_results") or clause_results, ensure_ascii=False),
                    json.dumps(standards_data, ensure_ascii=False),
                    now,
                    report_id,
                ),
            )
        else:
            cur = conn.execute(
                """
                UPDATE reports
                SET order_no = COALESCE(NULLIF(?, ''), order_no),
                    report_no = ?, sample_model = ?, section_no = ?,
                    sample_json = ?, clauses_json = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    ord_key,
                    report_no.strip(),
                    sample_model.strip(),
                    section_no.strip() or "1",
                    json.dumps(sample, ensure_ascii=False),
                    json.dumps(clause_results, ensure_ascii=False),
                    now,
                    report_id,
                ),
            )
        if cur.rowcount == 0:
            return None
    return get_report(report_id)


def mark_exported(report_id: str, filename: str) -> dict[str, Any] | None:
    now = _now_iso()
    with _connect() as conn:
        cur = conn.execute(
            "UPDATE reports SET status = 'exported', exported_filename = ?, exported_at = ?, updated_at = ? WHERE id = ?",
            (filename, now, now, report_id),
        )
        if cur.rowcount == 0:
            return None
    return get_report(report_id)


def duplicate_report(report_id: str) -> dict[str, Any] | None:
    src = get_report(report_id)
    if not src:
        return None
    base_model = src["sample_model"]
    return create_report(
        standard_id=src["standard_id"],
        report_no="",
        sample_model=f"{base_model} (Copy)" if base_model else "",
        section_no=src["section_no"],
        sample=src["sample"],
        clause_results=src["clause_results"],
        standards_data=src.get("standards_data"),
        order_no=src.get("order_no") or "",
    )


def delete_report(report_id: str) -> bool:
    with _connect() as conn:
        cur = conn.execute("DELETE FROM reports WHERE id = ?", (report_id,))
        return cur.rowcount > 0
