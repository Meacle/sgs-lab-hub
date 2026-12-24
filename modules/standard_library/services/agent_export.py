"""确定性 Excel / Word 导出（严格 schema 校验，零 exec/eval，防公式注入）。"""
from __future__ import annotations

from io import BytesIO
from typing import Any

import docx
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import RGBColor
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

VALID_LEVELS = {"normal", "strict", "warn", "non_merge"}
SOURCE_KEYS = ("出处", "来源", "标准条款")
MAX_ROWS = 3000


def _clean_cell(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).replace("\x00", "").strip()
    text = text[:2000]
    if text and text[0] in ("=", "+", "-", "@"):
        return "'" + text
    return text


def _clean_str_list(value: Any, limit: int = 500, item_limit: int = 500) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError("列表字段格式不正确")
    return [str(v or "")[:item_limit] for v in value[:limit]]


def _source_default(sources: list[str]) -> str:
    joined = "；".join(s for s in sources if s)[:800]
    return joined or "见标准原文/待核对页码"


def validate_xlsx_spec(spec: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(spec, dict):
        raise ValueError("Excel spec 必须是 JSON 对象")
    raw_headers = spec.get("headers")
    if not isinstance(raw_headers, list) or not raw_headers:
        raise ValueError("headers 必须是非空数组")
    base_headers = [str(h if h is not None else "")[:80] for h in raw_headers[:20]]
    has_source_col = any(any(k in h for k in SOURCE_KEYS) for h in base_headers)
    source_idx = next((i for i, h in enumerate(base_headers) if any(k in h for k in SOURCE_KEYS)), -1)
    headers = list(base_headers) if has_source_col else [*base_headers, "标准条款与页码出处"]
    out_source_idx = source_idx if has_source_col else len(headers) - 1

    sources = _clean_str_list(spec.get("sources"), limit=200)
    notes = _clean_str_list(spec.get("notes"), limit=200)
    default_source = _source_default(sources)
    raw_rows = spec.get("rows") or []
    if not isinstance(raw_rows, list):
        raise ValueError("rows 必须是数组")
    rows: list[dict[str, Any]] = []
    for item in raw_rows[:MAX_ROWS]:
        level = "normal"
        source = ""
        if isinstance(item, dict):
            cells = item.get("cells")
            level = str(item.get("level") or "normal")
            source = str(item.get("source") or item.get("source_ref") or item.get("出处") or "")[:500]
        elif isinstance(item, (list, tuple)):
            cells = list(item)
        else:
            continue
        if cells is None:
            cells = []
        if not isinstance(cells, (list, tuple)):
            cells = [cells]
        norm_cells = [_clean_cell(c) for c in cells[:len(headers)]]
        if len(norm_cells) < len(headers):
            norm_cells.extend([""] * (len(headers) - len(norm_cells)))
        if out_source_idx >= 0 and not norm_cells[out_source_idx]:
            norm_cells[out_source_idx] = _clean_cell(source) or default_source
        rows.append({"cells": norm_cells, "level": level if level in VALID_LEVELS else "normal"})
    if len(raw_rows) > MAX_ROWS:
        notes.append(f"数据行超过 {MAX_ROWS} 行，本次导出已截断前 {MAX_ROWS} 行。")
    return {
        "title": str(spec.get("title") or "标准参数快查表")[:200],
        "headers": headers,
        "rows": rows,
        "sources": sources,
        "notes": notes,
    }


def merge_export_specs(specs: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """按部件分批输出的多份 spec 合并（按表头名称对齐列）。"""
    if not isinstance(specs, list) or not specs:
        raise ValueError("待合并的 specs 不能为空")
    dicts = [s for s in specs if isinstance(s, dict)]
    if not dicts:
        raise ValueError("待合并的 specs 不能为空")
    headers: list[str] = []
    for s in dicts:
        for h in s.get("headers") or []:
            hs = str(h or "")[:80]
            if hs and hs not in headers and len(headers) < 20:
                headers.append(hs)
    if not headers:
        raise ValueError("待合并的 spec 缺少 headers")
    rows: list[dict[str, Any]] = []
    sources: list[str] = []
    notes: list[str] = []
    for s in dicts:
        h_list = [str(h or "") for h in (s.get("headers") or [])[:20]]
        for item in s.get("rows") or []:
            if isinstance(item, dict):
                cells = item.get("cells") or []
                level = item.get("level") or "normal"
                source = item.get("source") or ""
            elif isinstance(item, list):
                cells, level, source = item, "normal", ""
            else:
                continue
            cell_map = {h_list[i]: cells[i] for i in range(min(len(h_list), len(cells)))}
            rows.append({"cells": [cell_map.get(h, "") for h in headers], "level": level, "source": source})
        for src in s.get("sources") or []:
            if str(src) not in sources:
                sources.append(str(src))
        for nt in s.get("notes") or []:
            if str(nt) not in notes:
                notes.append(str(nt))
    return {"title": str(dicts[0].get("title") or "标准参数快查表"), "headers": headers, "rows": rows, "sources": sources, "notes": notes}


def _display_width(text: str) -> int:
    return sum(2 if ord(ch) > 127 else 1 for ch in text)


def build_xlsx_bytes(spec: dict[str, Any]) -> tuple[bytes, int]:
    data = validate_xlsx_spec(spec)
    wb = Workbook()
    ws = wb.active
    ws.title = "参数快查表"
    ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.freeze_panes = "A2"
    ws.print_title_rows = "1:1"
    ws.oddHeader.center.text = data["title"]
    ws.oddFooter.center.text = "第 &P / &N 页"

    header_fill = PatternFill(fill_type="solid", start_color="1F4E78", end_color="1F4E78")
    header_font = Font(bold=True, color="FFFFFF", size=10)
    zebra_fill = PatternFill(fill_type="solid", start_color="F2F6FA", end_color="F2F6FA")
    strict_fill = PatternFill(fill_type="solid", start_color="FFF2CC", end_color="FFF2CC")
    non_merge_fill = PatternFill(fill_type="solid", start_color="FCE4D6", end_color="FCE4D6")
    non_merge_font = Font(color="9C0006", bold=True)
    align = Alignment(wrap_text=True, vertical="top")

    ws.append(data["headers"])
    for cell in ws[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = align
    ws.row_dimensions[1].height = 28

    col_widths = [max(10, _display_width(h)) for h in data["headers"]]
    for r_idx, row in enumerate(data["rows"], start=2):
        ws.append(row["cells"])
        level = row.get("level") or "normal"
        for c_idx, cell in enumerate(ws[r_idx], start=1):
            cell.alignment = align
            text = str(cell.value or "")
            fill = zebra_fill if r_idx % 2 == 1 else None
            font = None
            if level == "non_merge" or "不可合并" in text:
                fill = non_merge_fill
                font = non_merge_font
            elif level == "strict" or level == "warn" or any(k in text for k in ("较严", "测严盖宽", "最严")):
                fill = strict_fill
            if fill is not None:
                cell.fill = fill
            if font is not None:
                cell.font = font
            line_w = max((_display_width(part) for part in text.split("\n")), default=0)
            if line_w + 2 > col_widths[c_idx - 1]:
                col_widths[c_idx - 1] = min(45, max(10, line_w + 2))

    for idx, width in enumerate(col_widths, start=1):
        letter = ws.cell(row=1, column=idx).column_letter
        ws.column_dimensions[letter].width = min(45, max(10, width))
    ws.auto_filter.ref = f"A1:{ws.cell(row=1, column=len(data['headers'])).column_letter}1"

    info = wb.create_sheet("出处与说明")
    info.page_setup.orientation = info.ORIENTATION_LANDSCAPE
    info.append(["类别", "内容"])
    for c in info[1]:
        c.fill = header_fill
        c.font = header_font
    for src in data["sources"]:
        info.append(["标准出处", src])
    for nt in data["notes"]:
        info.append(["说明", nt])
    info.column_dimensions["A"].width = 14
    info.column_dimensions["B"].width = 80

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue(), len(data["rows"])


def _validate_table(raw: Any) -> dict[str, Any] | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError("table 必须是对象")
    headers = raw.get("headers")
    if not isinstance(headers, list) or not headers:
        raise ValueError("table.headers 必须是非空数组")
    h_list = [str(h or "")[:80] for h in headers[:20]]
    rows_raw = raw.get("rows") or []
    if not isinstance(rows_raw, list):
        raise ValueError("table.rows 必须是数组")
    rows_out = []
    for item in rows_raw[:MAX_ROWS]:
        if isinstance(item, dict):
            cells = item.get("cells") or []
        elif isinstance(item, list):
            cells = item
        else:
            continue
        if not isinstance(cells, list):
            cells = [cells]
        norm = [_clean_cell(c) for c in cells[:len(h_list)]]
        norm.extend([""] * (len(h_list) - len(norm)))
        rows_out.append(norm)
    return {"headers": h_list, "rows": rows_out}


def validate_docx_spec(spec: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(spec, dict):
        raise ValueError("Word spec 必须是 JSON 对象")
    sections_raw = spec.get("sections")
    if not isinstance(sections_raw, list):
        raise ValueError("sections 必须是数组")
    sections: list[dict[str, Any]] = []
    for s in sections_raw[:200]:
        if not isinstance(s, dict):
            continue
        sections.append({
            "heading": str(s.get("heading") or "")[:200],
            "paragraphs": _clean_str_list(s.get("paragraphs"), limit=500, item_limit=4000),
            "bullets": _clean_str_list(s.get("bullets"), limit=500, item_limit=2000),
        })
    return {
        "title": str(spec.get("title") or "标准解读报告")[:200],
        "sections": sections,
        "table": _validate_table(spec.get("table")),
        "pitfalls": _clean_str_list(spec.get("pitfalls"), limit=200, item_limit=2000),
        "sources": _clean_str_list(spec.get("sources"), limit=200),
    }


def _shade_paragraph(paragraph: Any, fill: str) -> None:
    ppr = paragraph._p.get_or_add_pPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    ppr.append(shd)


def build_docx_bytes(spec: dict[str, Any]) -> tuple[bytes, int]:
    data = validate_docx_spec(spec)
    doc = docx.Document()
    doc.add_heading(data["title"], level=0)
    for sec in data["sections"]:
        if sec["heading"]:
            doc.add_heading(sec["heading"], level=2)
        for para in sec["paragraphs"]:
            if para.strip():
                doc.add_paragraph(para)
        for bullet in sec["bullets"]:
            if bullet.strip():
                doc.add_paragraph(bullet, style="List Bullet")

    table = data["table"]
    if table is not None:
        t = doc.add_table(rows=1 + len(table["rows"]), cols=len(table["headers"]))
        t.style = "Table Grid"
        for j, h in enumerate(table["headers"]):
            cell = t.rows[0].cells[j]
            cell.text = h
            for run in cell.paragraphs[0].runs:
                run.bold = True
        for i, row in enumerate(table["rows"], start=1):
            for j, val in enumerate(row):
                t.rows[i].cells[j].text = val

    if data["pitfalls"]:
        doc.add_heading("避坑提示", level=2)
        for tip in data["pitfalls"]:
            p = doc.add_paragraph(tip)
            _shade_paragraph(p, "FCE4D6")

    src_text = "；".join(s for s in data["sources"] if s) or "见标准原文/待核对页码"
    footer_line = f"标准出处：{src_text}"
    for section in doc.sections:
        fp = section.footer.paragraphs[0] if section.footer.paragraphs else section.footer.add_paragraph()
        fp.text = footer_line
        for run in fp.runs:
            run.font.size = docx.shared.Pt(9)
            run.font.color.rgb = RGBColor(0x44, 0x44, 0x44)
    p_src = doc.add_paragraph(footer_line)
    for run in p_src.runs:
        run.font.size = docx.shared.Pt(9)

    buf = BytesIO()
    doc.save(buf)
    count = len(doc.paragraphs) + sum(len(t.rows) for t in doc.tables)
    return buf.getvalue(), count
