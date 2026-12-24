"""compliance_audit 专属 SQLite 存储（独占 data/compliance.db，无 orders/api_configs/files/visual_audits）。"""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

from core import paths as core_paths
from modules.compliance_audit.services import prompts

DB_FILENAME = "compliance.db"
_INIT_LOCK = threading.Lock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS check_standards (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'manual',
    content TEXT NOT NULL,
    note TEXT DEFAULT '',
    source_library_doc_id TEXT DEFAULT '',
    prompt_addon TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_prompts (
    category TEXT PRIMARY KEY,
    content TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_no TEXT DEFAULT '',
    round INTEGER DEFAULT 1,
    parent_id INTEGER,
    project TEXT DEFAULT '',
    category TEXT DEFAULT 'manual',
    standard_id INTEGER,
    standard_ids TEXT DEFAULT '[]',
    standard_name TEXT DEFAULT '',
    standard_content TEXT DEFAULT '',
    files TEXT DEFAULT '[]',
    file_refs TEXT DEFAULT '[]',
    page_ranges TEXT DEFAULT '',
    mode TEXT DEFAULT 'text',
    model TEXT DEFAULT '',
    config_name TEXT DEFAULT '',
    result TEXT DEFAULT '{}',
    raw TEXT DEFAULT '',
    reasoning TEXT DEFAULT '',
    fail_count INTEGER DEFAULT 0,
    partial_count INTEGER DEFAULT 0,
    pass_count INTEGER DEFAULT 0,
    total INTEGER DEFAULT 0,
    duration REAL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_audit_runs_order ON audit_runs(order_no);

CREATE TABLE IF NOT EXISTS doc_pages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL,
    file_id TEXT DEFAULT '',
    file_name TEXT NOT NULL,
    file_type TEXT DEFAULT 'pdf',
    page_no INTEGER NOT NULL,
    text TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    FOREIGN KEY (run_id) REFERENCES audit_runs(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_doc_pages_run ON doc_pages(run_id, page_no);

CREATE TABLE IF NOT EXISTS chat_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    reasoning TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    FOREIGN KEY (run_id) REFERENCES audit_runs(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_chat_messages_run ON chat_messages(run_id, id);

CREATE TABLE IF NOT EXISTS consistency_audits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_no TEXT DEFAULT '',
    project TEXT DEFAULT '',
    carriers TEXT DEFAULT '[]',
    custom_fields TEXT DEFAULT '[]',
    model TEXT DEFAULT '',
    config_name TEXT DEFAULT '',
    mode TEXT DEFAULT 'text',
    result TEXT DEFAULT '{}',
    raw TEXT DEFAULT '',
    reasoning TEXT DEFAULT '',
    conflict_count INTEGER DEFAULT 0,
    partial_count INTEGER DEFAULT 0,
    match_count INTEGER DEFAULT 0,
    duration REAL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_consistency_order ON consistency_audits(order_no);

CREATE TABLE IF NOT EXISTS feedback_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    standard_name TEXT NOT NULL DEFAULT '*',
    category TEXT NOT NULL DEFAULT 'all',
    clause_pattern TEXT DEFAULT '',
    ai_misjudgment TEXT DEFAULT '',
    lab_rule TEXT NOT NULL,
    expected_tendency TEXT DEFAULT 'GUIDANCE',
    enabled INTEGER DEFAULT 1,
    hit_count INTEGER DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_feedback_rules_cat ON feedback_rules(enabled, category);
"""


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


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
            conn.executescript(SCHEMA)
            std_cols = {row[1] for row in conn.execute("PRAGMA table_info(check_standards)").fetchall()}
            if "prompt_addon" not in std_cols:
                conn.execute("ALTER TABLE check_standards ADD COLUMN prompt_addon TEXT NOT NULL DEFAULT ''")
            ts = now()
            # 幂等预置三类提示词
            for cat in ("manual", "label", "consistency"):
                conn.execute(
                    "INSERT OR IGNORE INTO audit_prompts(category, content, updated_at) VALUES(?, ?, ?)",
                    (cat, prompts.DEFAULT_PROMPTS[cat], ts),
                )
            conn.commit()
        finally:
            conn.close()
    return path


@contextmanager
def get_conn() -> Iterator[sqlite3.Connection]:
    path = init_db()
    conn = sqlite3.connect(str(path), timeout=30.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys=ON;")
        conn.execute("PRAGMA busy_timeout=30000;")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def query(sql: str, args: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(sql, args).fetchall()]


def one(sql: str, args: tuple[Any, ...] = ()) -> dict[str, Any] | None:
    rows = query(sql, args)
    return rows[0] if rows else None


def execute(sql: str, args: tuple[Any, ...] = ()) -> int:
    with get_conn() as conn:
        cur = conn.execute(sql, args)
        return int(cur.lastrowid or 0)


def get_prompt(category: str) -> str:
    row = one("SELECT content FROM audit_prompts WHERE category = ?", (category,))
    if row and str(row.get("content") or "").strip():
        return str(row["content"])
    return prompts.DEFAULT_PROMPTS[category]


def is_default_prompt(category: str) -> bool:
    cur = get_prompt(category).strip()
    return cur == prompts.DEFAULT_PROMPTS[category].strip()


def save_prompt(category: str, content: str) -> str:
    ts = now()
    text = str(content or "").strip() or prompts.DEFAULT_PROMPTS[category]
    execute(
        """
        INSERT INTO audit_prompts(category, content, updated_at) VALUES(?, ?, ?)
        ON CONFLICT(category) DO UPDATE SET content = excluded.content, updated_at = excluded.updated_at
        """,
        (category, text, ts),
    )
    return text


def reset_prompt(category: str) -> str:
    text = prompts.DEFAULT_PROMPTS[category]
    execute(
        """
        INSERT INTO audit_prompts(category, content, updated_at) VALUES(?, ?, ?)
        ON CONFLICT(category) DO UPDATE SET content = excluded.content, updated_at = excluded.updated_at
        """,
        (category, text, now()),
    )
    return text


def save_doc_pages(run_id: int, pages: list[dict[str, Any]]) -> None:
    ts = now()
    with get_conn() as conn:
        conn.execute("DELETE FROM doc_pages WHERE run_id = ?", (run_id,))
        for p in pages:
            conn.execute(
                "INSERT INTO doc_pages(run_id, file_id, file_name, file_type, page_no, text, created_at) VALUES(?,?,?,?,?,?,?)",
                (
                    run_id,
                    str(p.get("file_id") or ""),
                    str(p.get("file_name") or ""),
                    str(p.get("file_type") or "pdf"),
                    int(p.get("page_no") or 1),
                    str(p.get("text") or ""),
                    ts,
                ),
            )


def get_doc_pages(run_id: int) -> list[dict[str, Any]]:
    return query(
        "SELECT file_id, file_name, file_type, page_no, text FROM doc_pages WHERE run_id = ? ORDER BY id ASC",
        (run_id,),
    )


def get_chat_messages(run_id: int) -> list[dict[str, Any]]:
    return query(
        "SELECT id, role, content, reasoning, created_at FROM chat_messages WHERE run_id = ? ORDER BY id ASC",
        (run_id,),
    )


def add_chat_message(run_id: int, role: str, content: str, reasoning: str = "") -> int:
    return execute(
        "INSERT INTO chat_messages(run_id, role, content, reasoning, created_at) VALUES(?,?,?,?,?)",
        (run_id, role, content, reasoning or "", now()),
    )


def clear_chat_messages(run_id: int) -> None:
    execute("DELETE FROM chat_messages WHERE run_id = ?", (run_id,))


def match_feedback_rules(standard_name: str, category: str, max_rules: int = 12) -> list[dict[str, Any]]:
    rows = query(
        "SELECT * FROM feedback_rules WHERE enabled = 1 AND (category = 'all' OR category = ?) ORDER BY id DESC",
        (category,),
    )
    target = (standard_name or "").strip().lower()
    scored = []
    for r in rows:
        rs = (r.get("standard_name") or "").strip().lower()
        if not rs or rs == "*":
            prio = 0
        elif rs == target:
            prio = 2
        elif target and (rs in target or target in rs):
            prio = 1
        else:
            continue
        scored.append((prio, int(r.get("hit_count") or 0), r.get("updated_at") or "", int(r.get("id") or 0), r))
    scored.sort(key=lambda t: (t[0], t[1], t[2], t[3]), reverse=True)
    return [t[4] for t in scored[:max_rules]]


def increment_feedback_hits(rule_ids: list[int]) -> None:
    ids = [int(i) for i in (rule_ids or []) if i]
    if not ids:
        return
    placeholders = ",".join("?" for _ in ids)
    execute(f"UPDATE feedback_rules SET hit_count = COALESCE(hit_count, 0) + 1 WHERE id IN ({placeholders})", tuple(ids))
