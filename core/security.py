"""core.security：内网/公网模型链路识别与发送公网前可选文本脱敏。"""
from __future__ import annotations

import copy
import ipaddress
import json
import re
from typing import Any
from urllib.parse import urlparse

from core import db

META_KEY = "sanitization_config"

DEFAULT_SANITIZATION: dict[str, Any] = {
    "enabled": False,
    "redact_email": True,
    "redact_phone": True,
    "custom_words": [],
}

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
# 匹配常见国际/国内电话与手机号码（避免误伤纯短数字、条款号如 4.1.2 或年份）
_PHONE_RE = re.compile(
    r"(?<![A-Za-z0-9.])"
    r"(?:\+\d{1,3}[\s\-]?)?(?:\(\d{2,4}\)[\s\-]?)?"
    r"(?:1[3-9]\d{9}|\d{3,4}[\-\s]\d{7,8}|\d{3}[\-\s]\d{3}[\-\s]\d{4})"
    r"(?![A-Za-z0-9.])"
)


def classify_endpoint(base_url: str) -> dict[str, str]:
    """判定模型 API base_url 属于内网/本地还是公网 API。"""
    raw = str(base_url or "").strip()
    if not raw:
        return {"scope": "public", "label": "☁️ 公网 API", "host": ""}
    candidate = raw if "://" in raw else f"http://{raw}"
    try:
        parsed = urlparse(candidate)
        host = (parsed.hostname or "").strip().lower().rstrip(".")
    except Exception:
        return {"scope": "public", "label": "☁️ 公网 API", "host": ""}

    if not host:
        return {"scope": "public", "label": "☁️ 公网 API", "host": ""}

    if host == "localhost" or host.endswith(".localhost") or host.endswith(".local"):
        return {"scope": "local", "label": "🏠 内网/本地", "host": host}

    try:
        ip = ipaddress.ip_address(host)
        is_local_ip = ip.is_loopback or ip.is_private or ip.is_link_local
        if is_local_ip:
            return {"scope": "local", "label": "🏠 内网/本地", "host": host}
        return {"scope": "public", "label": "☁️ 公网 API", "host": host}
    except ValueError:
        return {"scope": "public", "label": "☁️ 公网 API", "host": host}


def _normalize_words(words: Any) -> list[str]:
    if isinstance(words, str):
        raw_list = re.split(r"[\r\n,，;；]+", words)
    elif isinstance(words, list):
        raw_list = [str(w) for w in words]
    else:
        raw_list = []
    seen: set[str] = set()
    out: list[str] = []
    for item in raw_list:
        w = item.strip()
        if not w:
            continue
        key = w.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(w)
    return out[:200]


def get_sanitization_settings() -> dict[str, Any]:
    raw = db.get_meta(META_KEY, "")
    data: dict[str, Any] = {}
    if raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                data = parsed
        except Exception:
            data = {}
    return {
        "enabled": bool(data.get("enabled", DEFAULT_SANITIZATION["enabled"])),
        "redact_email": bool(data.get("redact_email", DEFAULT_SANITIZATION["redact_email"])),
        "redact_phone": bool(data.get("redact_phone", DEFAULT_SANITIZATION["redact_phone"])),
        "custom_words": _normalize_words(data.get("custom_words", [])),
    }


def save_sanitization_settings(payload: dict[str, Any]) -> dict[str, Any]:
    current = get_sanitization_settings()
    updated = {
        "enabled": bool(payload.get("enabled", current["enabled"])),
        "redact_email": bool(payload.get("redact_email", current["redact_email"])),
        "redact_phone": bool(payload.get("redact_phone", current["redact_phone"])),
        "custom_words": _normalize_words(
            payload["custom_words"] if "custom_words" in payload else current["custom_words"]
        ),
    }
    db.set_meta(META_KEY, json.dumps(updated, ensure_ascii=False))
    return updated


def sanitize_text(text: str, settings: dict[str, Any]) -> str:
    """对单段文本执行邮箱、电话与自定义敏感词脱敏替换。"""
    if not text:
        return text
    out = str(text)
    if settings.get("redact_email", True):
        out = _EMAIL_RE.sub("[REDACTED_EMAIL]", out)
    if settings.get("redact_phone", True):
        out = _PHONE_RE.sub("[REDACTED_PHONE]", out)
    words = sorted(_normalize_words(settings.get("custom_words", [])), key=len, reverse=True)
    for w in words:
        pattern = re.compile(re.escape(w), flags=re.IGNORECASE)
        out = pattern.sub("[REDACTED_CUSTOM]", out)
    return out


def sanitize_messages(
    messages: list[dict[str, Any]],
    cfg: dict[str, Any] | None = None,
    settings: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """仅当开启脱敏且目标为公网 API 时，深拷贝并脱敏消息文本，绝不修改原输入或本地文件。"""
    active_settings = settings if settings is not None else get_sanitization_settings()
    if not active_settings.get("enabled"):
        return messages
    base_url = str((cfg or {}).get("base_url") or "")
    if classify_endpoint(base_url)["scope"] == "local":
        return messages

    cloned = copy.deepcopy(messages)
    for msg in cloned:
        if not isinstance(msg, dict):
            continue
        content = msg.get("content")
        if isinstance(content, str):
            msg["content"] = sanitize_text(content, active_settings)
        elif isinstance(content, list):
            for block in content:
                if isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str):
                    block["text"] = sanitize_text(block["text"], active_settings)
    return cloned
