"""core.db：共享底座 SQLite 数据库（orders / api_configs / files / app_meta）。"""
from __future__ import annotations

import json
import sqlite3
import time
import uuid
from contextlib import contextmanager
from typing import Any, Iterator

from core.paths import ensure_core_dirs, get_core_db_path


def _now_iso() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def connect() -> sqlite3.Connection:
    ensure_core_dirs()
    conn = sqlite3.connect(str(get_core_db_path()), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


@contextmanager
def get_conn() -> Iterator[sqlite3.Connection]:
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS app_meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS api_configs (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                provider TEXT NOT NULL DEFAULT 'openai',
                base_url TEXT NOT NULL,
                api_key TEXT NOT NULL DEFAULT '',
                model TEXT NOT NULL DEFAULT '',
                route_group TEXT NOT NULL DEFAULT '',
                text_only INTEGER NOT NULL DEFAULT 0,
                is_active INTEGER NOT NULL DEFAULT 0,
                extra_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS orders (
                order_no TEXT PRIMARY KEY,
                title TEXT NOT NULL DEFAULT '',
                customer TEXT NOT NULL DEFAULT '',
                product_name TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'active',
                notes TEXT NOT NULL DEFAULT '',
                meta_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS files (
                id TEXT PRIMARY KEY,
                order_no TEXT NOT NULL DEFAULT '',
                module TEXT NOT NULL DEFAULT 'core',
                original_name TEXT NOT NULL,
                stored_name TEXT NOT NULL,
                ext TEXT NOT NULL DEFAULT '',
                mime_type TEXT NOT NULL DEFAULT '',
                size_bytes INTEGER NOT NULL DEFAULT 0,
                sha256 TEXT NOT NULL,
                page_count INTEGER NOT NULL DEFAULT 0,
                meta_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_files_sha256 ON files(sha256);
            CREATE INDEX IF NOT EXISTS idx_files_order_no ON files(order_no);
            """
        )
        now = _now_iso()
        conn.execute(
            "INSERT OR IGNORE INTO app_meta(key, value, updated_at) VALUES (?, ?, ?)",
            ("schema_version", "1", now),
        )


def _row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    d = dict(row)
    for k in ("meta_json", "extra_json"):
        if k in d:
            try:
                d[k[:-5]] = json.loads(d[k] or "{}")
            except Exception:
                d[k[:-5]] = {}
    if "text_only" in d:
        d["text_only"] = bool(d["text_only"])
    if "is_active" in d:
        d["is_active"] = bool(d["is_active"])
    return d


# ---------------- app_meta ----------------

def get_meta(key: str, default: str = "") -> str:
    with get_conn() as conn:
        row = conn.execute("SELECT value FROM app_meta WHERE key = ?", (key,)).fetchone()
        return str(row["value"]) if row else default


def set_meta(key: str, value: str) -> None:
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO app_meta(key, value, updated_at) VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
            """,
            (key, str(value), _now_iso()),
        )


# ---------------- api_configs ----------------

def list_api_configs(mask_secret: bool = False) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM api_configs ORDER BY is_active DESC, updated_at DESC, name ASC"
        ).fetchall()
    out = []
    for r in rows:
        d = _row_to_dict(r)
        assert d is not None
        if mask_secret:
            key = d.get("api_key") or ""
            d["has_api_key"] = bool(key)
            d["api_key_masked"] = (f"{key[:4]}...{key[-4:]}" if len(key) > 10 else ("***" if key else ""))
            d.pop("api_key", None)
        out.append(d)
    return out


def get_api_config(config_id: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM api_configs WHERE id = ?", (config_id,)).fetchone()
    return _row_to_dict(row)


def get_active_api_config() -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM api_configs WHERE is_active = 1 ORDER BY updated_at DESC LIMIT 1"
        ).fetchone()
    return _row_to_dict(row)


def upsert_api_config(payload: dict[str, Any]) -> dict[str, Any]:
    cid = str(payload.get("id") or "").strip() or uuid.uuid4().hex
    existing = get_api_config(cid)
    now = _now_iso()
    name = str(payload.get("name") or (existing or {}).get("name") or "未命名配置").strip()
    provider = str(payload.get("provider") or (existing or {}).get("provider") or "openai").strip()
    base_url = str(payload.get("base_url") or (existing or {}).get("base_url") or "").strip().rstrip("/")
    if not base_url:
        raise ValueError("base_url 不能为空")
    raw_key = payload.get("api_key")
    if raw_key is None or (raw_key == "" and existing is not None and not payload.get("clear_api_key")):
        api_key = (existing or {}).get("api_key") or ""
    else:
        api_key = str(raw_key).strip()
    model = str(payload.get("model") if "model" in payload else (existing or {}).get("model") or "").strip()
    route_group = str(
        payload.get("route_group") if "route_group" in payload else (existing or {}).get("route_group") or ""
    ).strip()
    text_only = 1 if payload.get("text_only", (existing or {}).get("text_only", False)) else 0
    is_active = 1 if payload.get("is_active", (existing or {}).get("is_active", False)) else 0
    extra = payload.get("extra") if isinstance(payload.get("extra"), dict) else (existing or {}).get("extra", {})
    extra_json = json.dumps(extra, ensure_ascii=False)

    with get_conn() as conn:
        if is_active:
            conn.execute("UPDATE api_configs SET is_active = 0")
        conn.execute(
            """
            INSERT INTO api_configs(
                id, name, provider, base_url, api_key, model, route_group,
                text_only, is_active, extra_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name = excluded.name,
                provider = excluded.provider,
                base_url = excluded.base_url,
                api_key = excluded.api_key,
                model = excluded.model,
                route_group = excluded.route_group,
                text_only = excluded.text_only,
                is_active = excluded.is_active,
                extra_json = excluded.extra_json,
                updated_at = excluded.updated_at
            """,
            (cid, name, provider, base_url, api_key, model, route_group, text_only, is_active, extra_json, now, now),
        )
    res = get_api_config(cid)
    assert res is not None
    return res


def activate_api_config(config_id: str) -> dict[str, Any]:
    existing = get_api_config(config_id)
    if not existing:
        raise KeyError(f"未找到 API 配置：{config_id}")
    with get_conn() as conn:
        conn.execute("UPDATE api_configs SET is_active = 0")
        conn.execute(
            "UPDATE api_configs SET is_active = 1, updated_at = ? WHERE id = ?",
            (_now_iso(), config_id),
        )
    res = get_api_config(config_id)
    assert res is not None
    return res


def delete_api_config(config_id: str) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM api_configs WHERE id = ?", (config_id,))
        return cur.rowcount > 0


# ---------------- orders ----------------

def upsert_order(payload: dict[str, Any]) -> dict[str, Any]:
    order_no = str(payload.get("order_no") or "").strip()
    if not order_no:
        raise ValueError("order_no 不能为空")
    existing = get_order(order_no)
    now = _now_iso()
    title = str(payload.get("title") if "title" in payload else (existing or {}).get("title") or "").strip()
    customer = str(payload.get("customer") if "customer" in payload else (existing or {}).get("customer") or "").strip()
    product_name = str(
        payload.get("product_name") if "product_name" in payload else (existing or {}).get("product_name") or ""
    ).strip()
    status = str(payload.get("status") if "status" in payload else (existing or {}).get("status") or "active").strip()
    notes = str(payload.get("notes") if "notes" in payload else (existing or {}).get("notes") or "").strip()
    meta = payload.get("meta") if isinstance(payload.get("meta"), dict) else (existing or {}).get("meta", {})
    meta_json = json.dumps(meta, ensure_ascii=False)

    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO orders(order_no, title, customer, product_name, status, notes, meta_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(order_no) DO UPDATE SET
                title = excluded.title,
                customer = excluded.customer,
                product_name = excluded.product_name,
                status = excluded.status,
                notes = excluded.notes,
                meta_json = excluded.meta_json,
                updated_at = excluded.updated_at
            """,
            (order_no, title, customer, product_name, status, notes, meta_json, now, now),
        )
    res = get_order(order_no)
    assert res is not None
    return res


def get_order(order_no: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM orders WHERE order_no = ?", (order_no,)).fetchone()
    return _row_to_dict(row)


def list_orders(search: str = "", limit: int = 100) -> list[dict[str, Any]]:
    q = f"%{search.strip()}%" if (search or "").strip() else ""
    with get_conn() as conn:
        if q:
            rows = conn.execute(
                """
                SELECT * FROM orders
                WHERE order_no LIKE ? OR title LIKE ? OR customer LIKE ? OR product_name LIKE ?
                ORDER BY updated_at DESC LIMIT ?
                """,
                (q, q, q, q, max(1, min(int(limit), 500))),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM orders ORDER BY updated_at DESC LIMIT ?",
                (max(1, min(int(limit), 500)),),
            ).fetchall()
    return [_row_to_dict(r) for r in rows if r is not None]  # type: ignore[misc]


def delete_order(order_no: str) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM orders WHERE order_no = ?", (order_no,))
        return cur.rowcount > 0


# ---------------- files ----------------

def insert_file_record(rec: dict[str, Any]) -> dict[str, Any]:
    fid = str(rec.get("id") or uuid.uuid4().hex).strip()
    if len(fid) != 32:
        raise ValueError("file id 必须是 32 位 UUID hex")
    now = _now_iso()
    meta = rec.get("meta") if isinstance(rec.get("meta"), dict) else {}
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO files(
                id, order_no, module, original_name, stored_name, ext,
                mime_type, size_bytes, sha256, page_count, meta_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                fid,
                str(rec.get("order_no") or "").strip(),
                str(rec.get("module") or "core").strip(),
                str(rec.get("original_name") or "").strip(),
                str(rec.get("stored_name") or "").strip(),
                str(rec.get("ext") or "").strip().lower(),
                str(rec.get("mime_type") or "").strip(),
                int(rec.get("size_bytes") or 0),
                str(rec.get("sha256") or "").strip().lower(),
                int(rec.get("page_count") or 0),
                json.dumps(meta, ensure_ascii=False),
                now,
            ),
        )
    res = get_file_record(fid)
    assert res is not None
    return res


def get_file_record(file_id: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM files WHERE id = ?", (file_id,)).fetchone()
    return _row_to_dict(row)


def list_file_records(order_no: str = "", module: str = "", limit: int = 100) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if order_no.strip():
        clauses.append("order_no = ?")
        params.append(order_no.strip())
    if module.strip():
        clauses.append("module = ?")
        params.append(module.strip())
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(max(1, min(int(limit), 500)))
    with get_conn() as conn:
        rows = conn.execute(
            f"SELECT * FROM files {where} ORDER BY created_at DESC LIMIT ?",
            tuple(params),
        ).fetchall()
    return [_row_to_dict(r) for r in rows if r is not None]  # type: ignore[misc]
