"""v1.3.0 core tests: security classification, sanitization, hot backup/restore, Zip-Slip guard, and active jobs API."""
from __future__ import annotations

import io
import sqlite3
import threading
import time
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app_main import create_app
from core import backup, db as core_db, paths, security, sse_runner


@pytest.fixture()
def v13_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    data_dir = tmp_path / "data"
    monkeypatch.setenv("SGS_HUB_DATA_DIR", str(data_dir))
    paths.ensure_core_dirs()
    core_db.init_db()
    # Initialize module DBs so all 4 DBs can be tested in hot backup
    from modules.compliance_audit import db as ca_db
    from modules.lab_report import db as lr_db
    from modules.standard_library import db as sl_db

    sl_db.init_db()
    ca_db.init_db()
    lr_db.init_db()
    client = TestClient(create_app())
    return client, data_dir


def test_classify_endpoint_local_vs_public():
    assert security.classify_endpoint("http://127.0.0.1:8080/v1")["scope"] == "local"
    assert security.classify_endpoint("http://localhost:11434/v1")["scope"] == "local"
    assert security.classify_endpoint("http://192.168.1.50:8000/v1")["scope"] == "local"
    assert security.classify_endpoint("http://10.0.0.5:8080/v1")["scope"] == "local"
    assert security.classify_endpoint("http://172.16.10.2:8000/v1")["scope"] == "local"
    assert security.classify_endpoint("https://api.deepseek.com/v1")["scope"] == "public"
    assert security.classify_endpoint("https://api.openai.com/v1")["scope"] == "public"
    assert security.classify_endpoint("https://api.openai.com/v1")["label"] == "☁️ 公网 API"
    assert security.classify_endpoint("http://127.0.0.1:8080/v1")["label"] == "🏠 内网/本地"


def test_sanitization_default_off_and_public_only(v13_env):
    client, _ = v13_env
    # Default is OFF
    r0 = client.get("/api/core/security/settings")
    assert r0.status_code == 200
    assert r0.json()["settings"]["enabled"] is False

    orig = [
        {"role": "user", "content": "请联系 alice@acme.com 或 13812345678，客户 Acme Fitness Ltd. 需要核查。"}
    ]
    # OFF -> untouched
    assert security.sanitize_messages(orig, {"base_url": "https://api.openai.com/v1"}) == orig

    # Enable via API
    r1 = client.put(
        "/api/core/security/settings",
        json={
            "enabled": True,
            "redact_email": True,
            "redact_phone": True,
            "custom_words": ["Acme Fitness Ltd."],
        },
    )
    assert r1.status_code == 200
    assert r1.json()["settings"]["enabled"] is True

    # Local endpoint -> bypassed
    local_out = security.sanitize_messages(orig, {"base_url": "http://127.0.0.1:8080/v1"})
    assert "alice@acme.com" in local_out[0]["content"]

    # Public endpoint -> redacted without mutating original list
    pub_out = security.sanitize_messages(orig, {"base_url": "https://api.deepseek.com/v1"})
    assert "[REDACTED_EMAIL]" in pub_out[0]["content"]
    assert "[REDACTED_PHONE]" in pub_out[0]["content"]
    assert "[REDACTED_CUSTOM]" in pub_out[0]["content"]
    assert "alice@acme.com" in orig[0]["content"]


def test_hot_backup_export_integrity_and_restore(v13_env):
    client, data_dir = v13_env
    core_db.upsert_order({"order_no": "SHHL260130", "product_name": "BeforeBackup"})
    upload_file = paths.get_upload_dir() / "sample.txt"
    upload_file.write_text("hello-backup", encoding="utf-8")

    # DB-only export
    r_db = client.get("/api/core/backup/export?include_uploads=false")
    assert r_db.status_code == 200
    assert r_db.headers["content-type"] == "application/zip"
    assert "sgs-lab-hub-backup-" in r_db.headers.get("x-backup-filename", "")
    db_zip_bytes = r_db.content
    with zipfile.ZipFile(io.BytesIO(db_zip_bytes)) as zf:
        names = set(zf.namelist())
        assert {"core.db", "library.db", "compliance.db", "report.db", "manifest.json"}.issubset(names)
        assert not any(n.startswith("uploads/") for n in names)

    # Full export with uploads
    r_full = client.get("/api/core/backup/export?include_uploads=true")
    assert r_full.status_code == 200
    with zipfile.ZipFile(io.BytesIO(r_full.content)) as zf:
        assert "uploads/sample.txt" in zf.namelist()

    # Mutate live DB after backup
    core_db.upsert_order({"order_no": "SHHL260130", "product_name": "AfterMutation"})
    assert core_db.get_order("SHHL260130")["product_name"] == "AfterMutation"

    # Restore DB-only backup -> rolls back state and creates _pre_restore_bak
    r_restore = client.post(
        "/api/core/backup/restore",
        files={"file": ("backup.zip", db_zip_bytes, "application/zip")},
    )
    assert r_restore.status_code == 200
    body = r_restore.json()
    assert body["ok"] is True
    assert "core.db" in body["restored_dbs"]
    assert Path(body["backup_snapshot"]).is_dir()
    assert (data_dir / "_pre_restore_bak").is_dir()
    assert core_db.get_order("SHHL260130")["product_name"] == "BeforeBackup"


def test_backup_restore_rejects_zip_slip_and_corrupt_db(v13_env):
    client, _ = v13_env

    # Zip-Slip payload
    slip_buf = io.BytesIO()
    with zipfile.ZipFile(slip_buf, "w") as zf:
        zf.writestr("../evil.txt", "pwned")
    r_slip = client.post(
        "/api/core/backup/restore",
        files={"file": ("slip.zip", slip_buf.getvalue(), "application/zip")},
    )
    assert r_slip.status_code == 400
    assert "穿越" in r_slip.json()["detail"] or "Zip-Slip" in r_slip.json()["detail"]

    # Corrupt .db magic bytes
    bad_buf = io.BytesIO()
    with zipfile.ZipFile(bad_buf, "w") as zf:
        zf.writestr("core.db", b"not-a-real-sqlite-database")
    r_bad = client.post(
        "/api/core/backup/restore",
        files={"file": ("bad.zip", bad_buf.getvalue(), "application/zip")},
    )
    assert r_bad.status_code == 400
    assert "SQLite" in r_bad.json()["detail"]

    # Ensure core.db remains intact and usable
    conn = sqlite3.connect(str(paths.get_core_db_path()))
    assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    conn.close()


def test_jobs_active_endpoint_tracks_running_and_recent_done(v13_env):
    client, _ = v13_env
    gate = threading.Event()

    def _worker(emit, cancel_event):
        emit(50, "正在处理第 2/4 批", {"batch": 2, "total": 4})
        gate.wait(timeout=5)
        emit(100, "已完成", {"batch": 4, "total": 4})
        return {"id": "run-123"}

    rec = sse_runner.runner.start_task(
        title="说明书核查: EN 71-1",
        worker_fn=_worker,
        module="compliance_audit",
        order_no="SHHL260999",
        meta={"subTab": "manual"},
    )
    time.sleep(0.1)

    r_run = client.get("/api/core/jobs/active")
    assert r_run.status_code == 200
    items = r_run.json()["items"]
    found = next((x for x in items if x["job_id"] == rec.task_id), None)
    assert found is not None
    assert found["module"] == "compliance_audit"
    assert found["order_no"] == "SHHL260999"
    assert found["progress_current"] == 2
    assert found["progress_total"] == 4

    gate.set()
    time.sleep(0.15)
    r_done = client.get("/api/core/jobs/active")
    done_found = next((x for x in r_done.json()["items"] if x["job_id"] == rec.task_id), None)
    assert done_found is not None
    assert done_found["status"] == "done"
    assert done_found["result_id"] == "run-123"
