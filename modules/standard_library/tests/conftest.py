"""Fixtures for standard_library module tests (isolated SGS_HUB_DATA_DIR)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture()
def sl_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("SGS_HUB_DATA_DIR", str(tmp_path / "data"))
    import app_main
    from core import db as core_db
    from modules.standard_library import db as sl_db

    core_db.init_db()
    sl_db.init_db()
    return TestClient(app_main.create_app())


@pytest.fixture()
def sl_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    data_dir = tmp_path / "data"
    monkeypatch.setenv("SGS_HUB_DATA_DIR", str(data_dir))
    from core import db as core_db
    from modules.standard_library import db as sl_db

    core_db.init_db()
    sl_db.init_db()
    return data_dir
