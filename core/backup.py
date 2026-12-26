"""core.backup：基于 sqlite3.Connection.backup() 的全库热备份与安全恢复。"""
from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import sqlite3
import stat
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

from core import paths, updater

BACKUP_DBS: tuple[str, ...] = ("core.db", "library.db", "compliance.db", "report.db")
SQLITE_MAGIC = b"SQLite format 3\x00"


def _timestamp_str() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _hot_backup_sqlite(src_path: Path, dst_path: Path) -> None:
    """严禁直接复制运行中 SQLite 文件，强制使用 sqlite3.Connection.backup()。"""
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    if dst_path.exists():
        dst_path.unlink()
    src_uri = f"file:{src_path.as_posix()}?mode=ro"
    try:
        src_conn = sqlite3.connect(src_uri, uri=True, timeout=30)
    except sqlite3.OperationalError:
        src_conn = sqlite3.connect(str(src_path), timeout=30)
    try:
        dst_conn = sqlite3.connect(str(dst_path), timeout=30)
        try:
            src_conn.backup(dst_conn)
            dst_conn.commit()
        finally:
            dst_conn.close()
    finally:
        src_conn.close()


def _validate_sqlite_file(db_path: Path) -> None:
    if not db_path.is_file():
        raise ValueError(f"数据库文件不存在：{db_path.name}")
    with db_path.open("rb") as fh:
        magic = fh.read(16)
    if magic != SQLITE_MAGIC:
        raise ValueError(f"非法 SQLite 文件头：{db_path.name}")
    conn = sqlite3.connect(str(db_path), timeout=15)
    try:
        row = conn.execute("PRAGMA integrity_check").fetchone()
        if not row or str(row[0]).lower() != "ok":
            raise ValueError(f"数据库完整性校验失败：{db_path.name} ({row})")
    finally:
        conn.close()


def _safe_extract_member_path(info: zipfile.ZipInfo, root_dir: Path) -> Path:
    """严格防御 Zip-Slip 路径穿越与软链接攻击。"""
    name = info.filename
    if not name or "\x00" in name:
        raise ValueError(f"非法压缩包路径：{name!r}")
    normalized = name.replace("\\", "/")
    if normalized.startswith("/") or (len(normalized) >= 2 and normalized[1] == ":"):
        raise ValueError(f"禁止绝对路径条目：{name}")
    parts = [p for p in normalized.split("/") if p not in ("", ".")]
    if ".." in parts:
        raise ValueError(f"检测到路径穿越条目（Zip-Slip）：{name}")
    mode = info.external_attr >> 16
    if stat.S_ISLNK(mode):
        raise ValueError(f"禁止软链接条目：{name}")

    target = (root_dir / Path(*parts)).resolve() if parts else root_dir.resolve()
    root_resolved = root_dir.resolve()
    if target != root_resolved and not str(target).startswith(str(root_resolved) + os.sep):
        raise ValueError(f"条目越界：{name}")
    return target


def export_backup_zip(include_uploads: bool = False) -> tuple[bytes, str]:
    """将所有运行中的 SQLite 数据库通过 backup() 热备份并打包为 ZIP。"""
    data_dir = paths.get_data_dir()
    upload_dir = paths.get_upload_dir()
    ts = _timestamp_str()
    filename = f"sgs-lab-hub-backup-{ts}.zip"

    with tempfile.TemporaryDirectory(prefix="sgs_backup_") as tmp_str:
        tmp_dir = Path(tmp_str)
        db_entries: list[dict[str, Any]] = []
        upload_count = 0

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
            for db_name in BACKUP_DBS:
                src = data_dir / db_name
                if not src.is_file():
                    continue
                snap = tmp_dir / db_name
                _hot_backup_sqlite(src, snap)
                zf.write(snap, arcname=db_name)
                db_entries.append({
                    "name": db_name,
                    "size": snap.stat().st_size,
                    "sha256": _sha256_file(snap),
                })

            if include_uploads and upload_dir.is_dir():
                for item in sorted(upload_dir.rglob("*")):
                    if not item.is_file():
                        continue
                    rel = item.relative_to(upload_dir).as_posix()
                    zf.write(item, arcname=f"uploads/{rel}")
                    upload_count += 1

            manifest = {
                "app": "sgs-lab-hub",
                "version": updater.get_version(),
                "created_at": datetime.now().isoformat(timespec="seconds"),
                "include_uploads": bool(include_uploads),
                "databases": db_entries,
                "upload_count": upload_count,
            }
            zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))

        return buf.getvalue(), filename


def _replace_sqlite_safely(src_db: Path, dst_db: Path) -> None:
    """用校验通过的 SQLite 快照安全替换目标数据库并清理旧 WAL/SHM。"""
    dst_db.parent.mkdir(parents=True, exist_ok=True)
    tmp_dst = dst_db.with_suffix(".db.restoring")
    if tmp_dst.exists():
        tmp_dst.unlink()
    _hot_backup_sqlite(src_db, tmp_dst)
    for suffix in ("-wal", "-shm"):
        sidecar = Path(str(dst_db) + suffix)
        if sidecar.exists():
            try:
                sidecar.unlink()
            except OSError:
                pass
    os.replace(tmp_dst, dst_db)


def restore_backup_zip(zip_bytes: bytes) -> dict[str, Any]:
    """校验并安全恢复备份 ZIP（Zip-Slip 防护 + SQLite 完整性校验 + 恢复前自动回滚快照）。"""
    if not zip_bytes:
        raise ValueError("上传的备份 ZIP 为空")
    try:
        zf_check = zipfile.ZipFile(io.BytesIO(zip_bytes), mode="r")
    except zipfile.BadZipFile as exc:
        raise ValueError("上传的文件不是合法的 ZIP 压缩包") from exc

    data_dir = paths.get_data_dir()
    upload_dir = paths.get_upload_dir()
    ts = _timestamp_str()

    with tempfile.TemporaryDirectory(prefix="sgs_restore_") as tmp_str:
        tmp_root = Path(tmp_str)
        extracted_dbs: list[Path] = []
        extracted_uploads: list[tuple[Path, Path]] = []

        with zf_check as zf:
            for info in zf.infolist():
                target = _safe_extract_member_path(info, tmp_root)
                if info.is_dir():
                    continue
                rel = info.filename.replace("\\", "/").lstrip("./")
                if rel == "manifest.json":
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(zf.read(info.filename))
                    continue
                if rel in BACKUP_DBS:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(info.filename, "r") as src_fh, target.open("wb") as dst_fh:
                        shutil.copyfileobj(src_fh, dst_fh)
                    extracted_dbs.append(target)
                    continue
                if rel.startswith("uploads/"):
                    sub_rel = rel[len("uploads/"):]
                    if not sub_rel:
                        continue
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(info.filename, "r") as src_fh, target.open("wb") as dst_fh:
                        shutil.copyfileobj(src_fh, dst_fh)
                    extracted_uploads.append((target, Path(sub_rel)))
                    continue
                # 忽略未知元数据文件但不越界解压
                raise ValueError(f"备份包包含未知或不允许的条目：{rel}")

        if not extracted_dbs:
            raise ValueError("备份包中未找到任何受支持的数据库文件（core.db / library.db / compliance.db / report.db）")

        # 全部校验通过后才生成回滚快照并执行替换
        for db_file in extracted_dbs:
            _validate_sqlite_file(db_file)

        bak_dir = data_dir / "_pre_restore_bak" / ts
        bak_dir.mkdir(parents=True, exist_ok=True)
        for db_name in BACKUP_DBS:
            cur = data_dir / db_name
            if cur.is_file():
                _hot_backup_sqlite(cur, bak_dir / db_name)
        if extracted_uploads and upload_dir.is_dir():
            shutil.copytree(upload_dir, bak_dir / "uploads", dirs_exist_ok=True)

        restored_dbs: list[str] = []
        for db_file in extracted_dbs:
            _replace_sqlite_safely(db_file, data_dir / db_file.name)
            restored_dbs.append(db_file.name)

        restored_uploads = 0
        if extracted_uploads:
            upload_dir.mkdir(parents=True, exist_ok=True)
            for src_file, rel_path in extracted_uploads:
                dest = (upload_dir / rel_path).resolve()
                upload_root = upload_dir.resolve()
                if not str(dest).startswith(str(upload_root) + os.sep):
                    raise ValueError(f"附件目标路径越界：{rel_path}")
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src_file, dest)
                restored_uploads += 1

        return {
            "ok": True,
            "restored_dbs": sorted(restored_dbs),
            "restored_uploads": restored_uploads,
            "backup_snapshot": str(bak_dir),
            "message": f"恢复成功（数据库 {len(restored_dbs)} 个，附件 {restored_uploads} 个），已自动备份回滚点至 {bak_dir.name}，请刷新页面。",
        }
