"""LLM 桥接层：所有大模型调用统一转发至 core.llm_gateway。"""
from __future__ import annotations

import json
import re
from typing import Any, Iterator

from core import db as core_db
from core import llm_gateway

FIELDS = ("clause", "requirement_cn", "location", "manual_quote", "gap_analysis", "standard_text", "suggested_copy")
LANG_FIELDS = ("location", "type", "original", "suggestion", "reason")
RECTIFY_FIELDS = ("clause", "prev_status", "prev_gap", "new_location", "new_quote", "diff_analysis")
RED_FLAG_FIELDS = ("category", "severity", "location", "title", "detail", "quote")

NO_CONFIG_MESSAGE = "请先在顶栏模型切换器或【全局设置】启用模型配置"


def get_active_config() -> dict[str, Any]:
    cfg = core_db.get_active_api_config()
    if not cfg or not str(cfg.get("base_url") or "").strip() or not str(cfg.get("model") or "").strip():
        raise llm_gateway.LLMConfigError(NO_CONFIG_MESSAGE)
    return cfg


def is_text_only(cfg: dict[str, Any] | None = None, model: str = "") -> bool:
    c = cfg or core_db.get_active_api_config() or {}
    return llm_gateway.is_text_only_model(
        str(c.get("base_url") or ""),
        model or str(c.get("model") or ""),
        c,
    )


def chat_with_reasoning(cfg: dict[str, Any] | None, model: str, messages: list[dict[str, Any]]) -> tuple[str, str]:
    c = cfg or get_active_config()
    m = model or str(c.get("model") or "")
    return llm_gateway.chat_with_reasoning(c, m, messages)


def chat_stream(
    cfg: dict[str, Any] | None,
    model: str,
    messages: list[dict[str, Any]],
    stall_timeout: float = llm_gateway.BATCH_STALL_TIMEOUT,
    cancel_event: Any = None,
) -> Iterator[dict[str, str]]:
    c = cfg or get_active_config()
    m = model or str(c.get("model") or "")
    return llm_gateway.chat_stream(c, m, messages, stall_timeout=stall_timeout, cancel_event=cancel_event)


def friendly_error(exc: Exception) -> str:
    return llm_gateway.friendly_error(exc)


def _s(v: Any) -> str:
    if isinstance(v, list):
        return "\n".join(str(x) for x in v)
    return str(v if v is not None else "").strip()


def normalize_status(s: Any) -> str:
    v = str(s or "").strip().upper()
    if v in ("PASS", "PARTIAL", "FAIL", "NA"):
        return v
    if any(k in v for k in ("PARTIAL", "部分", "存疑")):
        return "PARTIAL"
    if any(k in v for k in ("FAIL", "未包含", "不符合", "缺失")):
        return "FAIL"
    if any(k in v for k in ("N/A", "NA", "待确认", "不适用")):
        return "NA"
    if any(k in v for k in ("PASS", "已包含", "符合")):
        return "PASS"
    return "PARTIAL"


def normalize_rectify(s: Any) -> str:
    v = str(s or "").strip().upper()
    if v in ("FIXED", "PARTIALLY_FIXED", "NOT_FIXED"):
        return v
    if any(k in v for k in ("PARTIAL", "部分", "存疑")):
        return "PARTIALLY_FIXED"
    if any(k in v for k in ("NOT", "UNFIXED", "未整改", "未修改")):
        return "NOT_FIXED"
    if any(k in v for k in ("FIX", "PASS", "已整改", "已修改")):
        return "FIXED"
    return "PARTIALLY_FIXED"


def _normalize_audit_result(obj: Any) -> dict[str, Any] | None:
    if isinstance(obj, list):
        obj = {"items": obj}
    if not isinstance(obj, dict) or not isinstance(obj.get("items"), list):
        return None
    items = [
        {**{k: _s(it.get(k)) for k in FIELDS}, "status": normalize_status(it.get("status"))}
        for it in obj["items"]
        if isinstance(it, dict)
    ]
    if not items:
        return None
    summary = obj.get("summary") if isinstance(obj.get("summary"), dict) else {}
    counts = {k.lower(): sum(1 for x in items if x["status"] == k) for k in ("PASS", "PARTIAL", "FAIL", "NA")}
    out: dict[str, Any] = {
        "summary": {
            "total": len(items),
            **counts,
            "overall_comment": _s(summary.get("overall_comment") or summary.get("comment") or ""),
        },
        "items": items,
    }
    if isinstance(obj.get("language_issues"), list):
        out["language_issues"] = [
            {k: _s(x.get(k)) for k in LANG_FIELDS}
            for x in obj["language_issues"]
            if isinstance(x, dict) and (x.get("original") or x.get("reason"))
        ]
    if isinstance(obj.get("recheck"), dict):
        rc = obj["recheck"]
        rects = [
            {**{k: _s(x.get(k)) for k in RECTIFY_FIELDS}, "rectify_status": normalize_rectify(x.get("rectify_status"))}
            for x in (rc.get("rectifications") or [])
            if isinstance(x, dict)
        ]
        others = [
            {"location": _s(x.get("location")), "description": _s(x.get("description"))}
            for x in (rc.get("other_changes") or [])
            if isinstance(x, dict) and _s(x.get("description"))
        ]
        out["recheck"] = {"overall_diff": _s(rc.get("overall_diff")), "rectifications": rects, "other_changes": others}
    if isinstance(obj.get("red_flags"), list):
        rfs = []
        for rf in obj["red_flags"]:
            if not isinstance(rf, dict) or not (_s(rf.get("title")) or _s(rf.get("detail"))):
                continue
            item = {k: _s(rf.get(k)) for k in RED_FLAG_FIELDS}
            item["severity"] = "HIGH" if item["severity"].upper() in ("HIGH", "高", "严重") else "MEDIUM"
            rfs.append(item)
        out["red_flags"] = rfs
    return out


def extract_json(text: str) -> dict[str, Any] | None:
    parsed = llm_gateway.extract_json(text)
    return _normalize_audit_result(parsed) if parsed is not None else None


def extract_generic_json(text: str) -> dict[str, Any] | None:
    return llm_gateway.extract_generic_json(text)


def normalize_consistency_status(s: Any) -> str:
    v = str(s or "").strip().upper()
    if v in ("CONFLICT", "PARTIAL", "MATCH", "NA"):
        return v
    if any(k in v for k in ("CONFLICT", "冲突", "不一致", "打架")):
        return "CONFLICT"
    if any(k in v for k in ("PARTIAL", "缺失", "单方", "部分")):
        return "PARTIAL"
    if any(k in v for k in ("MATCH", "一致", "等价", "相符")):
        return "MATCH"
    return "NA"


def normalize_consistency_result(obj: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(obj, dict) or not isinstance(obj.get("rows"), list):
        return None
    rows = []
    for r in obj["rows"]:
        if not isinstance(r, dict) or not _s(r.get("dimension")):
            continue
        vals = [
            {
                "role": _s(v.get("role")),
                "file_name": _s(v.get("file_name")),
                "value": _s(v.get("value")) or "未提及",
                "quote": _s(v.get("quote")),
                "location": _s(v.get("location")),
            }
            for v in (r.get("values") or [])
            if isinstance(v, dict)
        ]
        rows.append(
            {
                "dimension": _s(r.get("dimension")),
                "status": normalize_consistency_status(r.get("status")),
                "values": vals,
                "analysis": _s(r.get("analysis")),
            }
        )
    if not rows:
        return None
    counts = {
        "conflict_count": sum(1 for x in rows if x["status"] == "CONFLICT"),
        "partial_count": sum(1 for x in rows if x["status"] == "PARTIAL"),
        "match_count": sum(1 for x in rows if x["status"] == "MATCH"),
        "na_count": sum(1 for x in rows if x["status"] == "NA"),
    }
    summary_in = obj.get("summary") if isinstance(obj.get("summary"), dict) else {}
    return {
        "summary": {
            "overall_comment": _s(summary_in.get("overall_comment") or summary_in.get("comment") or ""),
            "total": len(rows),
            **counts,
        },
        "rows": rows,
    }


def extract_evidence_pages(location: str) -> list[int]:
    s = str(location or "")
    if not s or "未找到" in s:
        return []
    found: set[int] = set()
    for m in re.finditer(r"第\s*(\d{1,4})\s*(?:[-~–—至]\s*(\d{1,4})\s*)?页", s):
        a = int(m.group(1))
        if 1 <= a <= 2000:
            found.add(a)
        if m.group(2):
            b = int(m.group(2))
            if 1 <= b <= 2000 and abs(b - a) <= 20:
                found.update(range(min(a, b), max(a, b) + 1))
    for m in re.finditer(r"\[?\b[Pp]\.?\s*(\d{1,4})(?:\s*[-~–—]\s*[Pp]?\.?\s*(\d{1,4}))?\b\]?", s):
        a = int(m.group(1))
        if 1 <= a <= 2000:
            found.add(a)
    return sorted(found)


_STATUS_RANK = {"FAIL": 1, "NA": 2, "PARTIAL": 3, "PASS": 4}


def merge_batch_results(
    results: list[dict[str, Any]],
    spellcheck: bool = False,
    is_recheck: bool = False,
    red_flag_check: bool = False,
) -> dict[str, Any] | None:
    valid = [r for r in results if isinstance(r, dict) and isinstance(r.get("items"), list)]
    if not valid:
        return None
    merged: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    comments: list[str] = []
    lang_issues: list[dict[str, Any]] = []
    red_flags: list[dict[str, Any]] = []
    rects: list[dict[str, Any]] = []
    others: list[dict[str, Any]] = []
    rc_diffs: list[str] = []

    for res in valid:
        c = _s((res.get("summary") or {}).get("overall_comment"))
        if c and c not in comments:
            comments.append(c)
        for it in res.get("items") or []:
            key = re.sub(r"\s+", " ", (it.get("clause") or "").strip()).lower() or f"__item_{len(order)}"
            if key not in merged:
                merged[key] = dict(it)
                order.append(key)
            elif _STATUS_RANK.get(it.get("status"), 0) > _STATUS_RANK.get(merged[key].get("status"), 0):
                merged[key] = dict(it)
        lang_issues.extend(res.get("language_issues") or [])
        red_flags.extend(res.get("red_flags") or [])
        rc = res.get("recheck")
        if isinstance(rc, dict):
            od = _s(rc.get("overall_diff"))
            if od:
                rc_diffs.append(od)
            rects.extend(rc.get("rectifications") or [])
            others.extend(rc.get("other_changes") or [])

    items = [merged[k] for k in order]
    counts = {k.lower(): sum(1 for x in items if x["status"] == k) for k in ("PASS", "PARTIAL", "FAIL", "NA")}
    out: dict[str, Any] = {
        "summary": {"total": len(items), **counts, "overall_comment": " ".join(comments[:3])},
        "items": items,
    }
    if spellcheck or lang_issues:
        out["language_issues"] = lang_issues
    if red_flag_check or red_flags:
        out["red_flags"] = red_flags
    if is_recheck or rects or others or rc_diffs:
        out["recheck"] = {
            "overall_diff": " ".join(rc_diffs[:3]) or "已完成复查对比。",
            "rectifications": rects,
            "other_changes": others,
        }
    return out
