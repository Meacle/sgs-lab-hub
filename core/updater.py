"""core.updater：零 Git 依赖 GitHub ZIP 热更新（防 Zip-Slip + 严格数据保护黑名单）。"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import subprocess
import sys
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx

from core.paths import BASE_DIR

PROTECTED_NAMES = frozenset({"data", "venv", ".venv", ".git", "update_config.json", "__pycache__"})
DEFAULT_CONFIG = {
    "repo": "Meacle/sgs-lab-hub",
    "branch": "main",
    "auto_check": True,
}

_last_check_cache: dict[str, Any] | None = None


def parse_version(v: str) -> tuple[int, ...]:
    nums = [int(x) for x in re.findall(r"\d+", str(v or ""))]
    return tuple(nums) if nums else (0,)


def is_newer(remote: str, local: str) -> bool:
    r, l = parse_version(remote), parse_version(local)
    n = max(len(r), len(l))
    r = r + (0,) * (n - len(r))
    l = l + (0,) * (n - len(l))
    return r > l


def get_version(base_dir: Path = BASE_DIR) -> str:
    vf = base_dir / "VERSION"
    if vf.is_file():
        return vf.read_text(encoding="utf-8").strip() or "0.0.0"
    return "0.0.0"


def get_changelog(base_dir: Path = BASE_DIR) -> str:
    cf = base_dir / "CHANGELOG.md"
    if cf.is_file():
        return cf.read_text(encoding="utf-8").strip()
    return ""


def get_config(base_dir: Path = BASE_DIR) -> dict[str, Any]:
    cfg = dict(DEFAULT_CONFIG)
    p = base_dir / "update_config.json"
    if p.is_file():
        try:
            loaded = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                cfg.update({k: v for k, v in loaded.items() if k in DEFAULT_CONFIG})
        except Exception:
            pass
    cfg["repo"] = str(cfg.get("repo") or DEFAULT_CONFIG["repo"]).strip().strip("/")
    cfg["branch"] = str(cfg.get("branch") or DEFAULT_CONFIG["branch"]).strip()
    cfg["auto_check"] = bool(cfg.get("auto_check", True))
    return cfg


def save_config(new_cfg: dict[str, Any], base_dir: Path = BASE_DIR) -> dict[str, Any]:
    cur = get_config(base_dir)
    if "repo" in new_cfg and str(new_cfg["repo"]).strip():
        repo = str(new_cfg["repo"]).strip().strip("/")
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
            raise ValueError("仓库格式无效，请使用 owner/repo 格式（例如 Meacle/sgs-lab-hub）")
        cur["repo"] = repo
    if "branch" in new_cfg and str(new_cfg["branch"]).strip():
        branch = str(new_cfg["branch"]).strip()
        if not re.fullmatch(r"[A-Za-z0-9_./-]+", branch) or ".." in branch:
            raise ValueError("分支名称无效")
        cur["branch"] = branch
    if "auto_check" in new_cfg:
        cur["auto_check"] = bool(new_cfg["auto_check"])
    (base_dir / "update_config.json").write_text(
        json.dumps(cur, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return cur


def is_protected(rel_path: str, protected: frozenset[str] = PROTECTED_NAMES) -> bool:
    norm = rel_path.replace("\\", "/").strip("/")
    if not norm:
        return True
    parts = [p for p in norm.split("/") if p]
    if not parts or parts[0] in protected:
        return True
    return any(p in (".git", "__pycache__") for p in parts)


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else ""


def safe_extract_zip(zip_bytes: bytes, target_dir: Path, protected: frozenset[str] = PROTECTED_NAMES) -> dict[str, Any]:
    target_root = target_dir.resolve()
    req_before = _sha256_file(target_root / "requirements.txt")
    updated_files: list[str] = []
    skipped_files: list[str] = []

    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        names = [info.filename for info in zf.infolist() if info.filename]
        top_dirs = {n.replace("\\", "/").split("/")[0] for n in names if "/" in n.replace("\\", "/")}
        first_top = next(iter(top_dirs)) if len(top_dirs) == 1 else ""
        strip_prefix = (
            first_top + "/"
            if first_top
            and all(n.replace("\\", "/").startswith(first_top + "/") or n.replace("\\", "/") == first_top for n in names)
            else ""
        )

        for info in zf.infolist():
            raw_name = info.filename.replace("\\", "/")
            if not raw_name or raw_name.endswith("/"):
                continue
            if raw_name.startswith("/") or ".." in raw_name.split("/"):
                raise ValueError(f"检测到非法压缩包路径（Zip-Slip 拦截）：{raw_name}")
            rel = raw_name[len(strip_prefix) :] if strip_prefix and raw_name.startswith(strip_prefix) else raw_name
            rel = rel.lstrip("/")
            if not rel:
                continue
            if ".." in rel.split("/"):
                raise ValueError(f"检测到非法相对路径（Zip-Slip 拦截）：{rel}")
            if is_protected(rel, protected):
                skipped_files.append(rel)
                continue
            dest = (target_root / rel).resolve()
            try:
                dest.relative_to(target_root)
            except ValueError as exc:
                raise ValueError(f"目标路径越界（Zip-Slip 拦截）：{rel}") from exc
            dest.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src, open(dest, "wb") as dst:
                dst.write(src.read())
            updated_files.append(rel)

    return {
        "updated_files": updated_files,
        "skipped_files": skipped_files,
        "requirements_changed": req_before != _sha256_file(target_root / "requirements.txt"),
        "new_version": get_version(target_root),
    }


def check_update(base_dir: Path = BASE_DIR) -> dict[str, Any]:
    global _last_check_cache
    cfg = get_config(base_dir)
    local_ver = get_version(base_dir)
    repo, branch = cfg["repo"], cfg["branch"]
    checked_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    ver_url = f"https://raw.githubusercontent.com/{repo}/{branch}/VERSION"
    log_url = f"https://raw.githubusercontent.com/{repo}/{branch}/CHANGELOG.md"

    try:
        with httpx.Client(timeout=12.0, follow_redirects=True) as client:
            r = client.get(ver_url, headers={"Cache-Control": "no-cache"})
            if r.status_code != 200:
                raise RuntimeError(f"无法读取远端 VERSION（HTTP {r.status_code}）")
            remote_ver = r.text.strip()
            remote_log = ""
            try:
                lr = client.get(log_url, headers={"Cache-Control": "no-cache"})
                if lr.status_code == 200:
                    remote_log = lr.text.strip()
            except Exception:
                pass
        res = {
            "ok": True,
            "current_version": local_ver,
            "latest_version": remote_ver,
            "has_update": is_newer(remote_ver, local_ver),
            "changelog": remote_log or get_changelog(base_dir),
            "repo": repo,
            "branch": branch,
            "checked_at": checked_at,
            "error": "",
        }
    except Exception as e:
        res = {
            "ok": False,
            "current_version": local_ver,
            "latest_version": local_ver,
            "has_update": False,
            "changelog": get_changelog(base_dir),
            "repo": repo,
            "branch": branch,
            "checked_at": checked_at,
            "error": f"检查更新失败：{e}",
        }
    _last_check_cache = res
    return res


def get_status(base_dir: Path = BASE_DIR) -> dict[str, Any]:
    cfg = get_config(base_dir)
    local_ver = get_version(base_dir)
    base: dict[str, Any] = {
        "current_version": local_ver,
        "latest_version": local_ver,
        "has_update": False,
        "changelog": get_changelog(base_dir),
        "repo": cfg["repo"],
        "branch": cfg["branch"],
        "auto_check": cfg["auto_check"],
        "checked_at": "",
        "error": "",
    }
    if _last_check_cache and _last_check_cache.get("repo") == cfg["repo"] and _last_check_cache.get("branch") == cfg["branch"]:
        base.update(_last_check_cache)
        base["current_version"] = local_ver
        base["auto_check"] = cfg["auto_check"]
        base["has_update"] = is_newer(str(base.get("latest_version", local_ver)), local_ver)
    return base


def apply_update(base_dir: Path = BASE_DIR, spawn_restart: bool = True) -> dict[str, Any]:
    cfg = get_config(base_dir)
    repo, branch = cfg["repo"], cfg["branch"]
    zip_url = f"https://github.com/{repo}/archive/refs/heads/{branch}.zip"
    with httpx.Client(timeout=120.0, follow_redirects=True) as client:
        r = client.get(zip_url)
        if r.status_code != 200:
            raise RuntimeError(f"下载更新包失败（HTTP {r.status_code}）")
        zip_bytes = r.content
    extract_res = safe_extract_zip(zip_bytes, base_dir)
    restarting = False
    if spawn_restart and sys.platform == "win32":
        helper = base_dir / "restart_helper.bat"
        if helper.is_file():
            subprocess.Popen(
                ["cmd.exe", "/c", "start", "", str(helper), str(os.getpid())],
                cwd=str(base_dir),
                creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
                close_fds=True,
            )
            restarting = True
    return {
        "ok": True,
        "new_version": extract_res["new_version"],
        "updated_count": len(extract_res["updated_files"]),
        "skipped_protected": extract_res["skipped_files"],
        "requirements_changed": extract_res["requirements_changed"],
        "restarting": restarting,
    }
