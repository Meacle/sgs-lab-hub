"""Cross-document clause comparison with strictness picking."""
from __future__ import annotations

from difflib import SequenceMatcher
from pathlib import Path
import json
import re
import shutil
import uuid
from typing import Any

from modules.standard_library.db import get_library_dir, _connect, _now_iso, init_db
from modules.standard_library.services.doc_parser import parse_standard_document
from modules.standard_library.services.excel_parser import inspect_workbook
from modules.standard_library.services.library_service.common import *  # noqa: F401,F403
from modules.standard_library.services.library_service.documents import get_document
from modules.standard_library.services.library_service.ask import penetrate_question
from modules.standard_library.services.library_service.search import search_library


LOWER_STRICT_KEYS = (
    "distance", "deformation", "clearance", "gap", "deflection", "protrusion",
    "最大距离", "距离", "变形", "间隙", "偏差",
)
HIGHER_STRICT_KEYS = ("load", "force", "cycles", "torque", "载荷", "力值", "次数", "扭矩", "疲劳")


def strictness_direction(query: str, texts: list[str]) -> str:
    blob = f"{query} {' '.join(texts)}".lower()
    lower = any(key.lower() in blob for key in LOWER_STRICT_KEYS)
    higher = any(key.lower() in blob for key in HIGHER_STRICT_KEYS)
    if re.search(r"\d+(?:\.\d+)?\s*n\b", blob) and not lower:
        higher = True
    if lower and higher:
        return "non_comparable"
    if lower:
        return "lower_is_stricter"
    if higher:
        return "higher_is_stricter"
    return "non_comparable"


def _measure_numbers(text: str) -> list[float]:
    cleaned = CODE_RE.sub(" ", text or "")
    with_unit = re.findall(r"\b(\d+(?:\.\d+)?)\s*(?:N|mm|m|km/h|cycles?)\b", cleaned, flags=re.IGNORECASE)
    if with_unit:
        return [float(item) for item in with_unit]
    return [float(item) for item in re.findall(r"\b(\d+(?:\.\d+)?)\b", cleaned)]


def pick_worst_case(columns: list[dict[str, Any]], values: dict[str, list[float]], direction: str) -> dict[str, Any] | None:
    if direction == "non_comparable":
        distinct = {tuple(nums) for nums in values.values() if nums}
        if len(values) >= 2 and len(distinct) > 1:
            return {
                "doc_id": "",
                "standard_code": "",
                "value": None,
                "strictness_direction": "non_comparable",
                "reason": "⚠️ 存在数值差异（请核对上下限方向）",
            }
        return None
    scored = {}
    for doc_id, nums in values.items():
        if not nums:
            continue
        scored[doc_id] = min(nums) if direction == "lower_is_stricter" else max(nums)
    if not scored:
        return None
    if direction == "lower_is_stricter":
        worst_id = min(scored, key=scored.get)
        word = "更小"
    else:
        worst_id = max(scored, key=scored.get)
        word = "更大"
    label = next(col["standard_code"] for col in columns if col["doc_id"] == worst_id)
    return {
        "doc_id": worst_id,
        "standard_code": label,
        "value": scored[worst_id],
        "strictness_direction": direction,
        "reason": f"{label} 的数值 {scored[worst_id]:g} {word}，按该指标方向更严。",
    }


def apply_strictness_payload(matrix: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    direction = str(payload.get("strictness_direction") or "")
    if direction not in {"higher_is_stricter", "lower_is_stricter", "non_comparable"}:
        direction = "non_comparable"
    values: dict[str, list[float]] = {}
    text_row = next((row for row in matrix.get("rows") or [] if row.get("dimension") == "要求摘录"), None)
    if text_row:
        for doc_id, text in (text_row.get("cells") or {}).items():
            nums = _measure_numbers(text)
            if nums:
                values[doc_id] = nums
    worst = pick_worst_case(matrix.get("columns") or [], values, direction)
    if payload.get("reason") and worst:
        worst["reason"] = str(payload["reason"])
    updated = dict(matrix)
    updated["strictness_direction"] = direction
    updated["worst_case"] = worst
    return updated


def compare_documents(doc_ids: list[str], query: str, db_path: Path | None = None) -> dict[str, Any]:
    if not 2 <= len(doc_ids) <= 4:
        raise ValueError("请选择 2 到 4 份标准或协议")
    columns = []
    missing_by_doc: dict[str, list[str]] = {}
    cells_clause = {}
    cells_text = {}
    forces: dict[str, float] = {}
    for doc_id in doc_ids:
        doc = get_document(doc_id, db_path=db_path)
        columns.append(
            {
                "doc_id": doc_id,
                "standard_code": doc["standard_code"],
                "version_label": doc["version_label"],
                "is_latest": doc["is_latest"],
                "title": doc["title"],
            }
        )
        scoped = [
            hit for hit in search_library(query, latest_only=False, db_path=db_path, limit=20)
            if hit["doc_id"] == doc_id
        ]
        penetration = penetrate_question(f"{doc['standard_code']} {query}", db_path=db_path)
        own_hits = [hit for hit in penetration["hits"] if hit["doc_id"] == doc_id] or scoped
        missing_by_doc[doc_id] = [
            code for code in penetration["missing_standards"] if code != doc["standard_code"]
        ]
        top = own_hits[0] if own_hits else None
        cells_clause[doc_id] = top["citation"] if top else "未检索到"
        cells_text[doc_id] = (top["content"] if top else "")[:400]
        nums = _measure_numbers(top["content"] if top else "")
        if nums:
            forces[doc_id] = nums
    direction = strictness_direction(query, list(cells_text.values()))
    worst = pick_worst_case(columns, forces, direction)
    return {
        "query": query,
        "columns": columns,
        "rows": [
            {"dimension": "命中条款", "cells": cells_clause},
            {"dimension": "要求摘录", "cells": cells_text},
        ],
        "missing_by_doc": missing_by_doc,
        "strictness_direction": direction,
        "worst_case": worst,
    }


