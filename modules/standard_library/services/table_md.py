"""PDF 数值表格转标准 Markdown（兼容 PyMuPDF 多版本 find_tables 返回值）。"""
from __future__ import annotations

import re
from typing import Any


def _clean_cell(value: Any) -> str:
    raw = str(value or "").replace("\r\n", "\n").replace("\r", "\n")
    parts = [re.sub(r"[ \t]+", " ", line).strip() for line in raw.split("\n") if line.strip()]
    text = "<br>".join(parts)
    return text.replace("|", r"\|").strip()


def _escape_md_pipes(md: str) -> str:
    return md.strip()


def _from_rows(data: list[Any]) -> str:
    rows: list[list[str]] = []
    max_cols = 0
    for row in data or []:
        if not isinstance(row, (list, tuple)):
            continue
        cells = [_clean_cell(c) for c in row]
        if not any(cells):
            continue
        rows.append(cells)
        max_cols = max(max_cols, len(cells))
    if not rows or max_cols < 1:
        return ""
    norm_rows = [r + [""] * (max_cols - len(r)) for r in rows]
    lines = ["| " + " | ".join(norm_rows[0]) + " |"]
    lines.append("| " + " | ".join(["---"] * max_cols) + " |")
    for r in norm_rows[1:]:
        lines.append("| " + " | ".join(r) + " |")
    return "\n".join(lines)


def _split_pipe_row(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith(r"\|"):
        s = s[:-1]
    return [c.strip() for c in re.split(r"(?<!\\)\|", s)]


def _normalise_markdown(md: str) -> str:
    lines = [ln.strip() for ln in str(md or "").splitlines() if ln.strip()]
    if len(lines) < 2 or "|" not in lines[0]:
        return ""
    rows = [_split_pipe_row(ln) for ln in lines]
    width = max(len(r) for r in rows) if rows else 0
    if width < 1:
        return ""
    sep_cells = [c.replace(" ", "") for c in rows[1]]
    is_sep = bool(sep_cells) and all(sep_cells) and all(re.match(r"^:?-+:?$", c) for c in sep_cells)
    norm_rows = [r + [""] * (width - len(r)) for r in rows]
    body_start = 1 if is_sep else 0
    out = ["| " + " | ".join(norm_rows[0]) + " |", "| " + " | ".join(["---"] * width) + " |"]
    for r in norm_rows[1:]:
        if body_start == 1 and r is norm_rows[1]:
            continue
        out.append("| " + " | ".join(r) + " |")
    return "\n".join(out)


def table_to_markdown(table_obj: Any) -> str:
    """优先使用 to_markdown，失败回退 extract 生成首行表头 + | --- | 分隔行。"""
    if table_obj is None:
        return ""
    to_md = getattr(table_obj, "to_markdown", None)
    if callable(to_md):
        try:
            md = _normalise_markdown(_escape_md_pipes(to_md()))
            if md:
                return md
        except Exception:
            pass
    extract = getattr(table_obj, "extract", None)
    if callable(extract):
        try:
            return _from_rows(extract() or [])
        except Exception:
            return ""
    return ""


# 兼容下划线命名习惯
_table_to_markdown = table_to_markdown


def page_markdown_tables(page: Any) -> tuple[list[tuple[float, str]], list[Any]]:
    """返回当前页 [(y0, markdown_table)] 与表格 bbox 列表；任何识别异常均优雅降级。"""
    try:
        found = page.find_tables()
    except Exception:
        return [], []
    tables = getattr(found, "tables", None) or []
    groups: list[tuple[float, str]] = []
    rects: list[Any] = []
    for table in tables:
        try:
            bbox = getattr(table, "bbox", None)
            if not bbox:
                continue
            md = table_to_markdown(table)
            if not md:
                continue
            groups.append((float(bbox[1]), md))
            import pymupdf

            rects.append(pymupdf.Rect(bbox))
        except Exception:
            continue
    return groups, rects
