"""统一目录与路径管理（支持通过环境变量 SGS_HUB_DATA_DIR 覆盖，便于测试隔离）。"""
from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"
MODULES_DIR = BASE_DIR / "modules"

REGISTERED_MODULES = ("standard_library", "compliance_audit", "lab_report")


def get_data_dir() -> Path:
    override = os.environ.get("SGS_HUB_DATA_DIR", "").strip()
    return Path(override).resolve() if override else (BASE_DIR / "data")


def get_upload_dir() -> Path:
    return get_data_dir() / "uploads"


def get_core_db_path() -> Path:
    return get_data_dir() / "core.db"


def get_module_data_dir(module_name: str) -> Path:
    name = str(module_name or "").strip()
    if not name or "/" in name or "\\" in name or ".." in name:
        raise ValueError(f"非法模块名称：{module_name}")
    d = get_data_dir() / "modules" / name
    d.mkdir(parents=True, exist_ok=True)
    return d


def ensure_core_dirs() -> dict[str, Path]:
    data_dir = get_data_dir()
    upload_dir = get_upload_dir()
    modules_data = data_dir / "modules"
    data_dir.mkdir(parents=True, exist_ok=True)
    upload_dir.mkdir(parents=True, exist_ok=True)
    modules_data.mkdir(parents=True, exist_ok=True)
    out = {
        "data_dir": data_dir,
        "upload_dir": upload_dir,
        "core_db": get_core_db_path(),
    }
    for m in REGISTERED_MODULES:
        d = modules_data / m
        d.mkdir(parents=True, exist_ok=True)
        out[f"module_{m}"] = d
    return out


# 便捷常量（用于默认运行路径）
DATA_DIR = get_data_dir()
UPLOAD_DIR = get_upload_dir()
CORE_DB_PATH = get_core_db_path()
