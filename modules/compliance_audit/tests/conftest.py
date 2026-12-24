"""Fixtures for compliance_audit tests (isolated SGS_HUB_DATA_DIR)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture()
def ca_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("SGS_HUB_DATA_DIR", str(tmp_path / "data"))
    import app_main
    from core import db as core_db
    from modules.compliance_audit import db as ca_db

    core_db.init_db()
    ca_db.init_db()
    return TestClient(app_main.create_app())
