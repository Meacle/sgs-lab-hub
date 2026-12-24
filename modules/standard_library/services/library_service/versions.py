"""Version chains."""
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
from modules.standard_library.services.library_service.documents import get_document, list_documents


def version_chain(doc_id: str, db_path: Path | None = None) -> list[dict[str, Any]]:
    current = get_document(doc_id, db_path=db_path)
    docs = [item for item in list_documents(db_path=db_path) if item["standard_code"] == current["standard_code"]]
    newer = {}
    for item in docs:
        if item.get("supersedes_doc_id"):
            newer[item["supersedes_doc_id"]] = item["id"]
    by_id = {item["id"]: item for item in docs}
    starts = [item["id"] for item in docs if item["id"] not in newer.values()]
    chains = []
    for start in starts or [doc_id]:
        chain = []
        seen = set()
        cursor = start
        while cursor and cursor not in seen and cursor in by_id:
            seen.add(cursor)
            chain.append(by_id[cursor])
            cursor = newer.get(cursor)
        if doc_id in {item["id"] for item in chain}:
            chains.append(chain)
    if not chains:
        return [current]
    return max(chains, key=len)


def suggest_revision_comparison(standard_code: str, db_path: Path | None = None) -> str:
    from modules.standard_library.db import list_comparisons

    code = normalize_code(standard_code)
    if not code:
        return ""
    for item in list_comparisons(limit=200, db_path=db_path):
        old_name = item.get("old_filename") or ""
        new_name = item.get("new_filename") or ""
        if code in old_name and code in new_name:
            return item["id"]
    return ""


