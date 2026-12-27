"""Unit tests for core.updater, /api/core/update/* routes, and restart_helper.bat safety."""
from __future__ import annotations

import io
import zipfile
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app_main import create_app
from core import paths, updater


class _FakeResp:
    def __init__(self, status_code: int, json_data=None, text: str = "", content: bytes = b""):
        self.status_code = status_code
        self._json = json_data
        self.text = text
        self.content = content

    def json(self):
        return self._json


class _FakeClient:
    def __init__(self, handler):
        self._handler = handler

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def get(self, url: str, headers=None):
        return self._handler(url)


def test_version_compare_with_v_prefix():
    assert updater.normalize_version("v1.3.0") == "1.3.0"
    assert updater.normalize_version(" V2.0.1 ") == "2.0.1"
    assert updater.is_newer("v1.3.0", "1.2.0") is True
    assert updater.is_newer("1.3.1", "v1.3.0") is True
    assert updater.is_newer("v1.3.0", "1.3.0") is False
    assert updater.is_newer("1.3.0", "1.3.0-alpha.0") is True
    assert updater.is_newer("v1.2.0", "v1.3.0") is False


def test_safe_extract_zip_protects_data_venv_and_config(tmp_path: Path):
    target = tmp_path / "app"
    (target / "data").mkdir(parents=True)
    (target / "data" / "core.db").write_text("KEEP_CORE_DB", encoding="utf-8")
    (target / "data" / "uploads").mkdir()
    (target / "data" / "uploads" / "a.pdf").write_text("KEEP_PDF", encoding="utf-8")
    (target / "venv").mkdir()
    (target / "venv" / "pyvenv.cfg").write_text("KEEP_VENV", encoding="utf-8")
    (target / "update_config.json").write_text('{"repo":"keep/me"}', encoding="utf-8")
    (target / "VERSION").write_text("1.2.0", encoding="utf-8")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("sgs-lab-hub-1.3.0/VERSION", "1.3.0")
        zf.writestr("sgs-lab-hub-1.3.0/data/core.db", "OVERWRITE_BAD")
        zf.writestr("sgs-lab-hub-1.3.0/data/uploads/a.pdf", "OVERWRITE_BAD")
        zf.writestr("sgs-lab-hub-1.3.0/venv/pyvenv.cfg", "OVERWRITE_BAD")
        zf.writestr("sgs-lab-hub-1.3.0/update_config.json", '{"repo":"bad/bad"}')
        zf.writestr("sgs-lab-hub-1.3.0/new_file.txt", "HELLO")

    res = updater.safe_extract_zip(buf.getvalue(), target)
    assert res["new_version"] == "1.3.0"
    assert (target / "new_file.txt").read_text(encoding="utf-8") == "HELLO"
    assert (target / "data" / "core.db").read_text(encoding="utf-8") == "KEEP_CORE_DB"
    assert (target / "data" / "uploads" / "a.pdf").read_text(encoding="utf-8") == "KEEP_PDF"
    assert (target / "venv" / "pyvenv.cfg").read_text(encoding="utf-8") == "KEEP_VENV"
    assert (target / "update_config.json").read_text(encoding="utf-8") == '{"repo":"keep/me"}'
    assert "data/core.db" in res["skipped_files"]
    assert "venv/pyvenv.cfg" in res["skipped_files"]
    assert "update_config.json" in res["skipped_files"]

    # Zip-Slip must raise ValueError
    bad = io.BytesIO()
    with zipfile.ZipFile(bad, "w") as zf:
        zf.writestr("../escape.txt", "evil")
    with pytest.raises(ValueError, match="Zip-Slip"):
        updater.safe_extract_zip(bad.getvalue(), target)


def test_check_update_release_tag_fallback_and_network_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    (tmp_path / "VERSION").write_text("1.2.0", encoding="utf-8")
    (tmp_path / "update_config.json").write_text('{"repo":"Meacle/sgs-lab-hub","branch":"main","auto_check":true}', encoding="utf-8")

    # 1) Release with v-prefix tag
    def rel_handler(url: str):
        if url.endswith("/releases/latest"):
            return _FakeResp(200, json_data={"tag_name": "v1.3.0", "body": "更新说明内容", "html_url": "https://example.com/rel"})
        return _FakeResp(404)

    monkeypatch.setattr(updater, "_make_client", lambda timeout=15.0: (_FakeClient(rel_handler), True))
    res = updater.check_update(tmp_path)
    assert res["ok"] is True
    assert res["source"] == "release"
    assert res["latest_version"] == "1.3.0"
    assert res["latest_tag"] == "v1.3.0"
    assert res["has_update"] is True
    assert "更新说明内容" in res["release_notes"]
    assert res["proxy_detected"] is True

    # 2) No release (404) -> fallback to tags
    def tag_handler(url: str):
        if url.endswith("/releases/latest"):
            return _FakeResp(404)
        if "/tags?" in url:
            return _FakeResp(200, json_data=[{"name": "v1.4.0"}])
        return _FakeResp(404)

    monkeypatch.setattr(updater, "_make_client", lambda timeout=15.0: (_FakeClient(tag_handler), False))
    res2 = updater.check_update(tmp_path)
    assert res2["ok"] is True
    assert res2["source"] == "tag"
    assert res2["latest_version"] == "1.4.0"
    assert res2["has_update"] is True

    # 3) Network timeout -> structured Chinese error & hint, never raises
    def timeout_handler(url: str):
        raise httpx.ReadTimeout("timed out")

    monkeypatch.setattr(updater, "_make_client", lambda timeout=15.0: (_FakeClient(timeout_handler), False))
    res3 = updater.check_update(tmp_path)
    assert res3["ok"] is False
    assert "超时" in res3["error"]
    assert "Clash" in res3["hint"] or "代理" in res3["hint"]

    # 4) Rate limit 403 and no raw fallback -> clear Chinese error
    def limit_handler(url: str):
        if "raw.githubusercontent.com" in url:
            return _FakeResp(403)
        return _FakeResp(403)

    monkeypatch.setattr(updater, "_make_client", lambda timeout=15.0: (_FakeClient(limit_handler), False))
    res4 = updater.check_update(tmp_path)
    assert res4["ok"] is False
    assert "频率限制" in res4["error"]


def test_update_routes_end_to_end(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    data_dir = tmp_path / "data"
    monkeypatch.setenv("SGS_HUB_DATA_DIR", str(data_dir))
    paths.ensure_core_dirs()
    updater._last_check_cache = None

    monkeypatch.setattr(
        updater,
        "check_update",
        lambda base_dir=paths.BASE_DIR: {
            "ok": True,
            "current_version": "1.3.1",
            "latest_version": "1.4.0",
            "latest_tag": "v1.4.0",
            "has_update": True,
            "release_notes": "mock release notes",
            "release_url": "https://github.com/Meacle/sgs-lab-hub/releases/tag/v1.4.0",
            "source": "release",
            "repo": "Meacle/sgs-lab-hub",
            "branch": "main",
            "checked_at": "2026-12-26 14:30:00",
            "proxy_detected": False,
            "error": "",
            "hint": "",
        },
    )
    monkeypatch.setattr(
        updater,
        "apply_update",
        lambda base_dir=paths.BASE_DIR, spawn_restart=True: {
            "ok": True,
            "new_version": "1.4.0",
            "updated_count": 3,
            "skipped_protected": ["data/core.db", "venv/pyvenv.cfg", "update_config.json"],
            "requirements_changed": False,
            "restarting": False,
            "staged": False,
        },
    )

    client = TestClient(create_app())
    r_status = client.get("/api/core/update/status")
    assert r_status.status_code == 200
    assert r_status.json()["repo"] == "Meacle/sgs-lab-hub"

    r_check = client.post("/api/core/update/check")
    assert r_check.status_code == 200
    assert r_check.json()["has_update"] is True
    assert r_check.json()["latest_version"] == "1.4.0"

    r_apply = client.post("/api/core/update/apply")
    assert r_apply.status_code == 200
    assert r_apply.json()["ok"] is True
    assert "data/core.db" in r_apply.json()["skipped_protected"]

    # Error path returns 502 with Chinese detail
    def fail_apply(base_dir=paths.BASE_DIR, spawn_restart=True):
        raise RuntimeError("连接 GitHub 超时，请开启代理后重试")

    monkeypatch.setattr(updater, "apply_update", fail_apply)
    r_fail = client.post("/api/core/update/apply")
    assert r_fail.status_code == 502
    assert "超时" in r_fail.json()["detail"]


def test_restart_helper_bat_safety_guards():
    bat = (paths.BASE_DIR / "restart_helper.bat").read_text(encoding="utf-8")
    assert "chcp 65001 >nul" in bat
    assert 'pushd "%APP_DIR%"' in bat
    assert "ARG_APP_DIR=%~3" in bat
    assert "WAIT_LOOP" in bat
    assert "robocopy" in bat
    assert 'set "ROBO_RC=!ERRORLEVEL!"' in bat
    assert "if !ROBO_RC! GEQ 8" in bat
    assert "robocopy 错误码 !ROBO_RC!" in bat
    for protected in ('"data"', '"venv"', '"update_config.json"'):
        assert protected in bat


def test_stage_restart_helper_copies_to_temp_dir(tmp_path: Path):
    src = tmp_path / "restart_helper.bat"
    src.write_text("@echo off\r\necho ok\r\n", encoding="utf-8")
    staged = updater._stage_restart_helper(src)
    try:
        assert staged.is_file()
        assert staged.parent.resolve() != src.parent.resolve()
        assert staged.read_text(encoding="utf-8") == src.read_text(encoding="utf-8")
    finally:
        staged.unlink(missing_ok=True)

