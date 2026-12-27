"""core.updater：零 Git 依赖 GitHub 热更新（支持代理、Release/Tag 回退、防 Zip-Slip 与数据保护黑名单）。"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx

from core.paths import BASE_DIR

PROTECTED_NAMES = frozenset({
    "data",
    "venv",
    ".venv",
    ".git",
    "update_config.json",
    "__pycache__",
    "_update_staging",
    "_pre_restore_bak",
})
DEFAULT_CONFIG = {
    "repo": "Meacle/sgs-lab-hub",
    "branch": "main",
    "auto_check": True,
}
CHECK_TIMEOUT_SEC = 15.0
DOWNLOAD_TIMEOUT_SEC = 120.0

_last_check_cache: dict[str, Any] | None = None


def normalize_version(v: str) -> str:
    """去除版本字符串前导空白与 v/V 前缀，如 'v1.3.0' -> '1.3.0'。"""
    s = str(v or "").strip()
    if s.startswith(("v", "V")) and len(s) > 1 and s[1].isdigit():
        s = s[1:]
    return s


def parse_version(v: str) -> tuple[int, ...]:
    nums = [int(x) for x in re.findall(r"\d+", normalize_version(v))]
    return tuple(nums) if nums else (0,)


def _is_prerelease(v: str) -> bool:
    return bool(re.search(r"-(?:alpha|beta|rc|pre|dev)", normalize_version(v), flags=re.IGNORECASE))


def is_newer(remote: str, local: str) -> bool:
    r, l = parse_version(remote), parse_version(local)
    n = max(len(r), len(l))
    r = r + (0,) * (n - len(r))
    l = l + (0,) * (n - len(l))
    if r != l:
        return r > l
    # 同主版本号时，正式版视为高于预发布版（如 1.3.0 > 1.3.0-alpha.0）
    return _is_prerelease(local) and not _is_prerelease(remote)


def get_version(base_dir: Path = BASE_DIR) -> str:
    vf = base_dir / "VERSION"
    if vf.is_file():
        return normalize_version(vf.read_text(encoding="utf-8").strip()) or "0.0.0"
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


def _detect_proxy_url() -> str | None:
    """自动继承环境变量或 Windows 系统代理（兼容 Clash 等本地代理）。"""
    for key in ("HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy", "HTTP_PROXY", "http_proxy"):
        val = (os.environ.get(key) or "").strip()
        if val:
            return val
    try:
        sys_proxies = urllib.request.getproxies() or {}
        for key in ("https", "http", "all"):
            val = (sys_proxies.get(key) or "").strip()
            if val:
                return val if "://" in val else f"http://{val}"
    except Exception:
        pass
    return None


def _make_client(read_timeout: float = CHECK_TIMEOUT_SEC) -> tuple[httpx.Client, bool]:
    proxy = _detect_proxy_url()
    timeout = httpx.Timeout(connect=CHECK_TIMEOUT_SEC, read=read_timeout, write=CHECK_TIMEOUT_SEC, pool=CHECK_TIMEOUT_SEC)
    kwargs: dict[str, Any] = {
        "timeout": timeout,
        "follow_redirects": True,
        "trust_env": True,
        "headers": {
            "Accept": "application/vnd.github+json",
            "User-Agent": f"sgs-lab-hub/{get_version()}",
            "Cache-Control": "no-cache",
        },
    }
    if proxy:
        kwargs["proxy"] = proxy
    return httpx.Client(**kwargs), bool(proxy)


def _friendly_error(exc: Exception | None = None, status_code: int | None = None, repo: str = "") -> tuple[str, str]:
    if status_code in (403, 429):
        return (
            f"GitHub 接口触发频率限制（HTTP {status_code}）。",
            "未登录访问 GitHub API 每小时限额 60 次，请稍后再试或切换代理节点。",
        )
    if status_code == 404:
        return (
            f"未找到仓库或版本信息（HTTP 404）：{repo}。",
            "请确认 update_config.json 中的 repo 为 Meacle/sgs-lab-hub，且仓库处于可访问状态。",
        )
    if status_code is not None and status_code >= 400:
        return (
            f"GitHub 服务返回异常状态码（HTTP {status_code}）。",
            "请检查网络代理是否正常，或稍后重新检查更新。",
        )
    if exc is None:
        return "未知更新错误。", "请稍后重试。"
    if isinstance(exc, httpx.TimeoutException):
        return (
            f"连接 GitHub 超时（超过 {int(CHECK_TIMEOUT_SEC)} 秒未响应）。",
            "国内网络直连 GitHub 易超时，请开启 Clash 等系统代理，或设置 HTTP_PROXY / HTTPS_PROXY 环境变量后重试。",
        )
    if isinstance(exc, (httpx.ProxyError, httpx.ConnectError)):
        return (
            f"无法连接到 GitHub 或代理服务：{exc}",
            "请确认系统代理（如 Clash）已启动、端口未冲突，且允许访问 api.github.com 与 github.com。",
        )
    return (
        f"请求 GitHub 失败：{exc}",
        "请检查网络连接、系统代理设置及防火墙放行策略后重试。",
    )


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


def _extract_changelog_head(md: str, max_chars: int = 1800) -> str:
    txt = str(md or "").strip()
    if not txt:
        return ""
    return txt[:max_chars] + ("…" if len(txt) > max_chars else "")


def check_update(base_dir: Path = BASE_DIR) -> dict[str, Any]:
    global _last_check_cache
    cfg = get_config(base_dir)
    local_ver = get_version(base_dir)
    repo, branch = cfg["repo"], cfg["branch"]
    checked_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    local_changelog = get_changelog(base_dir)
    proxy_detected = bool(_detect_proxy_url())

    def _fail(err_msg: str, hint: str) -> dict[str, Any]:
        global _last_check_cache
        res = {
            "ok": False,
            "current_version": local_ver,
            "latest_version": local_ver,
            "latest_tag": "",
            "has_update": False,
            "release_notes": "",
            "release_url": "",
            "changelog": _extract_changelog_head(local_changelog),
            "source": "none",
            "repo": repo,
            "branch": branch,
            "checked_at": checked_at,
            "proxy_detected": proxy_detected,
            "error": err_msg,
            "hint": hint,
        }
        _last_check_cache = res
        return res

    latest_ver = ""
    latest_tag = ""
    release_notes = ""
    release_url = ""
    source = "none"
    last_err: tuple[str, str] | None = None

    try:
        client, proxy_detected = _make_client(CHECK_TIMEOUT_SEC)
        with client:
            # 1) 优先检查 GitHub Releases latest（自动兼容带 v 前缀 Tag，如 v1.3.0）
            rel_resp = client.get(f"https://api.github.com/repos/{repo}/releases/latest")
            if rel_resp.status_code == 200:
                rel = rel_resp.json() or {}
                latest_tag = str(rel.get("tag_name") or "").strip()
                latest_ver = normalize_version(latest_tag)
                release_notes = str(rel.get("body") or "").strip()
                release_url = str(rel.get("html_url") or "").strip()
                if latest_ver:
                    source = "release"
            elif rel_resp.status_code == 404:
                # 2) 无 Release 时回退检查最新 Git Tag
                tags_resp = client.get(f"https://api.github.com/repos/{repo}/tags?per_page=1")
                if tags_resp.status_code == 200:
                    tags = tags_resp.json() or []
                    if isinstance(tags, list) and tags:
                        latest_tag = str(tags[0].get("name") or "").strip()
                        latest_ver = normalize_version(latest_tag)
                        release_url = f"https://github.com/{repo}/tags"
                        if latest_ver:
                            source = "tag"
                else:
                    last_err = _friendly_error(status_code=tags_resp.status_code, repo=repo)
            else:
                last_err = _friendly_error(status_code=rel_resp.status_code, repo=repo)

            # 3) 若 API 未拿到版本号（如 403 限流或无 Tag），回退读取 raw VERSION
            remote_changelog = ""
            if not latest_ver:
                ver_resp = client.get(f"https://raw.githubusercontent.com/{repo}/{branch}/VERSION")
                if ver_resp.status_code == 200:
                    latest_ver = normalize_version(ver_resp.text.strip())
                    source = "branch"
                    last_err = None
                elif last_err is None:
                    last_err = _friendly_error(status_code=ver_resp.status_code, repo=repo)
            if not release_notes:
                try:
                    lr = client.get(f"https://raw.githubusercontent.com/{repo}/{branch}/CHANGELOG.md")
                    if lr.status_code == 200:
                        remote_changelog = lr.text.strip()
                except Exception:
                    pass
    except Exception as exc:
        err_msg, hint = _friendly_error(exc=exc, repo=repo)
        return _fail(err_msg, hint)

    if not latest_ver:
        err_msg, hint = last_err or ("未能在远端找到有效版本标识。", "请检查仓库 Release/Tag 或分支 VERSION 文件。")
        return _fail(err_msg, hint)

    summary_notes = release_notes or _extract_changelog_head(remote_changelog or local_changelog)
    res = {
        "ok": True,
        "current_version": local_ver,
        "latest_version": latest_ver,
        "latest_tag": latest_tag,
        "has_update": is_newer(latest_ver, local_ver),
        "release_notes": summary_notes,
        "release_url": release_url or f"https://github.com/{repo}/releases",
        "changelog": _extract_changelog_head(remote_changelog or local_changelog),
        "source": source,
        "repo": repo,
        "branch": branch,
        "checked_at": checked_at,
        "proxy_detected": proxy_detected,
        "error": "",
        "hint": "",
    }
    _last_check_cache = res
    return res


def get_status(base_dir: Path = BASE_DIR) -> dict[str, Any]:
    cfg = get_config(base_dir)
    local_ver = get_version(base_dir)
    base: dict[str, Any] = {
        "ok": True,
        "current_version": local_ver,
        "latest_version": local_ver,
        "latest_tag": "",
        "has_update": False,
        "release_notes": "",
        "release_url": "",
        "changelog": _extract_changelog_head(get_changelog(base_dir)),
        "source": "none",
        "repo": cfg["repo"],
        "branch": cfg["branch"],
        "auto_check": cfg["auto_check"],
        "checked_at": "",
        "proxy_detected": bool(_detect_proxy_url()),
        "error": "",
        "hint": "",
    }
    if _last_check_cache and _last_check_cache.get("repo") == cfg["repo"] and _last_check_cache.get("branch") == cfg["branch"]:
        base.update(_last_check_cache)
        base["current_version"] = local_ver
        base["auto_check"] = cfg["auto_check"]
        if base.get("ok"):
            base["has_update"] = is_newer(str(base.get("latest_version", local_ver)), local_ver)
    return base


def _download_archive_bytes(repo: str, branch: str, latest_tag: str = "") -> bytes:
    urls: list[str] = []
    if latest_tag:
        urls.append(f"https://github.com/{repo}/archive/refs/tags/{latest_tag}.zip")
    urls.append(f"https://github.com/{repo}/archive/refs/heads/{branch}.zip")

    client, _ = _make_client(DOWNLOAD_TIMEOUT_SEC)
    last_err: tuple[str, str] | None = None
    with client:
        for url in urls:
            try:
                r = client.get(url)
                if r.status_code == 200 and r.content:
                    return r.content
                last_err = _friendly_error(status_code=r.status_code, repo=repo)
            except Exception as exc:
                last_err = _friendly_error(exc=exc, repo=repo)
    err_msg, hint = last_err or ("下载更新包失败。", "请检查网络或代理设置后重试。")
    raise RuntimeError(f"{err_msg} {hint}".strip())


def _stage_restart_helper(helper: Path) -> Path:
    """将 restart_helper.bat 拷贝至系统临时目录再启动，避免热更新覆盖自身引发偏移错位。"""
    tmp_helper = Path(tempfile.gettempdir()) / f"sgs_restart_helper_{os.getpid()}.bat"
    shutil.copy2(helper, tmp_helper)
    return tmp_helper


def apply_update(base_dir: Path = BASE_DIR, spawn_restart: bool = True) -> dict[str, Any]:
    cfg = get_config(base_dir)
    repo, branch = cfg["repo"], cfg["branch"]
    latest_tag = ""
    if _last_check_cache and _last_check_cache.get("repo") == repo and _last_check_cache.get("ok"):
        if _last_check_cache.get("source") in ("release", "tag"):
            latest_tag = str(_last_check_cache.get("latest_tag") or "").strip()

    zip_bytes = _download_archive_bytes(repo, branch, latest_tag=latest_tag)

    # Windows 运行态优先解压至暂存目录，由拷贝到临时目录的 restart_helper.bat 等待旧进程退出释放 SQLite 锁后再覆盖
    if spawn_restart and sys.platform == "win32":
        staging_dir = base_dir / "_update_staging"
        if staging_dir.exists():
            shutil.rmtree(staging_dir, ignore_errors=True)
        staging_dir.mkdir(parents=True, exist_ok=True)
        extract_res = safe_extract_zip(zip_bytes, staging_dir)
        req_changed = _sha256_file(base_dir / "requirements.txt") != _sha256_file(staging_dir / "requirements.txt")
        restarting = False
        helper = base_dir / "restart_helper.bat"
        if helper.is_file():
            run_helper = _stage_restart_helper(helper)
            subprocess.Popen(
                ["cmd.exe", "/c", "start", "", str(run_helper), str(os.getpid()), str(staging_dir), str(base_dir)],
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
            "requirements_changed": req_changed,
            "restarting": restarting,
            "staged": True,
        }

    extract_res = safe_extract_zip(zip_bytes, base_dir)
    return {
        "ok": True,
        "new_version": extract_res["new_version"],
        "updated_count": len(extract_res["updated_files"]),
        "skipped_protected": extract_res["skipped_files"],
        "requirements_changed": extract_res["requirements_changed"],
        "restarting": False,
        "staged": False,
    }
