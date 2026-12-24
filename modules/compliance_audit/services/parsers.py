"""合规专用文本解析、排版特征提取、页级 Diff、配置画像抽样与外部 8001 快照兜底解析。

PDF 渲染、语种检测、红框高亮与电子物理卡尺（/meta, /crop）统一复用 core.file_vault。
"""
from __future__ import annotations

import base64
import io
import json
import re
import sqlite3
import tempfile
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any

from core import file_vault

try:
    import fitz  # PyMuPDF
except Exception:  # pragma: no cover
    fitz = None  # type: ignore[assignment]

try:
    from docx import Document as DocxDocument
except Exception:  # pragma: no cover
    DocxDocument = None  # type: ignore[assignment]

try:
    import openpyxl
except Exception:  # pragma: no cover
    openpyxl = None  # type: ignore[assignment]

try:
    from PIL import Image
except Exception:  # pragma: no cover
    Image = None  # type: ignore[assignment]

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}
_SIGNAL_WORD_RE = re.compile(r"\b(DANGER|WARNING|CAUTION|NOTICE|ATTENTION|ACHTUNG|AVERTISSEMENT|ADVERTENCIA)\b|警告|危险|注意", re.I)
_CAP_HEIGHT_MM_FACTOR = 0.254  # 大写字母视觉高度粗估


def kind_of(path: Path) -> str:
    ext = path.suffix.lower()
    if ext == ".pdf":
        return "pdf"
    if ext == ".docx":
        return "docx"
    if ext in {".xlsx", ".xlsm"}:
        return "xlsx"
    if ext in IMAGE_EXTS:
        return "image"
    return "other"


def parse_page_range(spec: str | None, total: int) -> list[int]:
    if not (spec or "").strip():
        return list(range(1, total + 1))
    out: list[int] = []
    seen: set[int] = set()
    for part in re.split(r"[,，;\s]+", str(spec).strip()):
        if not part:
            continue
        m = re.fullmatch(r"(\d+)\s*[-~–—至]\s*(\d+)", part)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            for p in range(max(1, min(a, b)), min(total, max(a, b)) + 1):
                if p not in seen:
                    seen.add(p)
                    out.append(p)
        elif part.isdigit():
            p = int(part)
            if 1 <= p <= total and p not in seen:
                seen.add(p)
                out.append(p)
    return out or list(range(1, total + 1))


def extract_pdf_page_typography(page: Any, page_no: int) -> str:
    """提取矢量排版特征（字号 pt / 估算物理字高 mm / 加粗 / 警示词位置）。扫描页明确输出 SCAN_PAGE。"""
    try:
        info = page.get_text("dict")
    except Exception:
        return "[SCAN_PAGE: 无矢量字号信息，物理字高需人工卡尺复核]"

    page_h = float(page.rect.height or 1.0)
    sizes: list[float] = []
    bold_count = 0
    total_spans = 0
    signals: list[str] = []
    seen_sig: set[tuple[str, str]] = set()

    for block in info.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                txt = (span.get("text") or "").strip()
                if not txt:
                    continue
                size_pt = round(float(span.get("size") or 0.0), 1)
                if size_pt <= 0:
                    continue
                is_bold = bool(int(span.get("flags") or 0) & 16) or any(
                    k in str(span.get("font") or "").lower() for k in ("bold", "black", "heavy", "semibold")
                )
                sizes.append(size_pt)
                total_spans += 1
                if is_bold:
                    bold_count += 1
                m = _SIGNAL_WORD_RE.search(txt)
                if m:
                    bbox = span.get("bbox") or (0, 0, 0, 0)
                    y_ratio = (float(bbox[1]) + float(bbox[3])) / 2.0 / page_h
                    pos = "顶部" if y_ratio < 0.30 else ("底部" if y_ratio > 0.72 else "中部")
                    if page_no == 1:
                        pos = f"首页/封面-{pos}"
                    key = (m.group(0).upper(), pos)
                    if key not in seen_sig and len(signals) < 6:
                        seen_sig.add(key)
                        est_mm = round(size_pt * _CAP_HEIGHT_MM_FACTOR, 2)
                        signals.append(f"{key[0]}({pos}, {size_pt}pt≈{est_mm}mm, {'加粗' if is_bold else '常规'})")

    if not total_spans or not sizes:
        return "[SCAN_PAGE: 无矢量字号信息，物理字高需人工卡尺复核]"

    max_pt = max(sizes)
    common_pt = Counter(sizes).most_common(1)[0][0]
    parts = [
        f"常见字号 {common_pt}pt(≈{round(common_pt * _CAP_HEIGHT_MM_FACTOR, 2)}mm)",
        f"最大字号 {max_pt}pt(≈{round(max_pt * _CAP_HEIGHT_MM_FACTOR, 2)}mm)",
        f"加粗片段 {bold_count}/{total_spans}",
    ]
    if signals:
        parts.append("警示词: " + "; ".join(signals))
    return "[TYPOGRAPHY(矢量估算): " + " | ".join(parts) + "]"


def _extract_docx_text(path: Path) -> str:
    if DocxDocument is None:
        return ""
    doc = DocxDocument(str(path))
    parts = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    for tbl in doc.tables:
        for row in tbl.rows:
            line = " | ".join(c.text.strip().replace("\n", " ") for c in row.cells if c.text.strip())
            if line:
                parts.append(line)
    return "\n".join(parts)


def _extract_xlsx_text(path: Path) -> str:
    if openpyxl is None:
        return ""
    wb = openpyxl.load_workbook(str(path), data_only=True, read_only=True)
    parts: list[str] = []
    try:
        for ws in wb.worksheets:
            parts.append(f"[Sheet: {ws.title}]")
            for row in ws.iter_rows(values_only=True):
                vals = [str(v).strip() for v in row if v is not None and str(v).strip()]
                if vals:
                    parts.append(" | ".join(vals))
    finally:
        wb.close()
    return "\n".join(parts)


def extract_pages_for_files(file_refs: list[dict[str, Any]], include_typography: bool = True) -> list[dict[str, Any]]:
    """从 core.file_vault 已登记的文件列表按页抽取文本与排版元数据。"""
    pages: list[dict[str, Any]] = []
    for ref in file_refs:
        fid = str(ref.get("id") or ref.get("file_id") or "").strip()
        if not fid:
            continue
        try:
            rec, path = file_vault.resolve_file_path(fid)
        except FileNotFoundError:
            continue
        fname = rec.get("original_name") or path.name
        k = kind_of(path)
        if k == "pdf" and fitz is not None:
            with fitz.open(str(path)) as d:
                picked = parse_page_range(ref.get("range"), d.page_count)
                for pno in picked:
                    page = d[pno - 1]
                    txt = (page.get_text() or "").strip()
                    typo = extract_pdf_page_typography(page, pno) if include_typography else ""
                    pages.append(
                        {
                            "file_id": fid,
                            "file_name": fname,
                            "file_type": "pdf",
                            "page_no": pno,
                            "text": f"{typo}\n{txt}".strip() if typo else txt,
                            "raw_text": txt,
                        }
                    )
        elif k == "docx":
            pages.append({"file_id": fid, "file_name": fname, "file_type": "docx", "page_no": 1, "text": _extract_docx_text(path), "raw_text": _extract_docx_text(path)})
        elif k == "xlsx":
            pages.append({"file_id": fid, "file_name": fname, "file_type": "xlsx", "page_no": 1, "text": _extract_xlsx_text(path), "raw_text": _extract_xlsx_text(path)})
        elif k == "image":
            pages.append({"file_id": fid, "file_name": fname, "file_type": "image", "page_no": 1, "text": f"[IMAGE: {fname}]", "raw_text": ""})
    return pages


def encode_image_data_url(path: Path, max_edge: int = 1600) -> str:
    if Image is None:
        raw = path.read_bytes()
        return f"data:image/png;base64,{base64.b64encode(raw).decode('ascii')}"
    with Image.open(path) as im:
        im = im.convert("RGB")
        if max(im.size) > max_edge:
            im.thumbnail((max_edge, max_edge))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=85)
    return f"data:image/jpeg;base64,{base64.b64encode(buf.getvalue()).decode('ascii')}"


def diff_pages(prev_pages: list[dict[str, Any]], new_pages: list[dict[str, Any]]) -> dict[str, Any]:
    """轻量页级文本 Diff：返回变更页码列表与未变更页码列表（供增量复核锁定已 PASS 条款）。"""
    def _norm(s: str) -> str:
        return re.sub(r"\s+", " ", (s or "").strip()).lower()

    prev_map = {int(p.get("page_no") or 1): _norm(p.get("text") or "") for p in prev_pages}
    new_map = {int(p.get("page_no") or 1): _norm(p.get("text") or "") for p in new_pages}
    all_p = sorted(set(prev_map) | set(new_map))
    changed = [p for p in all_p if prev_map.get(p) != new_map.get(p)]
    unchanged = [p for p in all_p if prev_map.get(p) == new_map.get(p) and p in new_map]
    return {"changed_pages": changed, "unchanged_pages": unchanged}


def build_profile_sample_text(file_refs: list[dict[str, Any]], max_pages: int = 6, max_chars: int = 12000) -> str:
    """抽样封面与前几页文本，供产品配置画像识别。"""
    pages = extract_pages_for_files(file_refs, include_typography=False)
    chunks: list[str] = []
    used = 0
    for p in pages[:max_pages]:
        seg = f"--- [{p['file_name']} P.{p['page_no']}] ---\n{p.get('raw_text') or p.get('text') or ''}"
        if used + len(seg) > max_chars:
            chunks.append(seg[: max(0, max_chars - used)])
            break
        chunks.append(seg)
        used += len(seg)
    return "\n\n".join(chunks)


def slice_page_batches(items: list[dict[str, Any]], batch_size: int = 5, overlap: int = 1) -> list[list[dict[str, Any]]]:
    if not items:
        return []
    batch_size = max(2, int(batch_size))
    overlap = max(0, min(int(overlap), batch_size - 1))
    if len(items) <= batch_size + 1:
        return [list(items)]
    step = batch_size - overlap
    batches: list[list[dict[str, Any]]] = []
    idx = 0
    n = len(items)
    while idx < n:
        batches.append(items[idx : idx + batch_size])
        if idx + batch_size >= n:
            break
        idx += step
    return batches


def parse_external_snapshot_bytes(filename: str, content: bytes) -> list[dict[str, Any]]:
    """兼容导入外部 8001 标准库快照（.zip 内含 library.db/sqlite 或 .json）。"""
    ext = Path(filename or "").suffix.lower()
    if ext == ".json":
        data = json.loads(content.decode("utf-8", errors="replace"))
        docs = data.get("documents") if isinstance(data, dict) else (data if isinstance(data, list) else [])
        out: list[dict[str, Any]] = []
        for d in docs:
            if not isinstance(d, dict):
                continue
            clauses = d.get("clauses") or []
            body = d.get("content") or "\n\n".join(
                f"{c.get('clause_no', '')} {c.get('title') or c.get('clause_title') or ''}\n{c.get('content', '')}".strip()
                for c in clauses
                if isinstance(c, dict)
            )
            if str(body).strip():
                out.append(
                    {
                        "code": str(d.get("standard_code") or d.get("code") or d.get("title") or "导入标准").strip(),
                        "category": str(d.get("category") or "manual").strip() or "manual",
                        "content": str(body).strip(),
                        "note": str(d.get("note") or "外部快照导入").strip(),
                    }
                )
        return out

    if ext == ".zip":
        with zipfile.ZipFile(io.BytesIO(content)) as zf:
            for name in zf.namelist():
                if name.lower().endswith(".json") and "snapshot" in name.lower():
                    return parse_external_snapshot_bytes(name, zf.read(name))
            for name in zf.namelist():
                if name.lower().endswith((".db", ".sqlite", ".sqlite3")):
                    with tempfile.NamedTemporaryFile(suffix=".db") as tf:
                        tf.write(zf.read(name))
                        tf.flush()
                        conn = sqlite3.connect(tf.name)
                        conn.row_factory = sqlite3.Row
                        try:
                            docs = conn.execute("SELECT id, standard_code, version_label, title FROM library_documents").fetchall()
                            out = []
                            for doc in docs:
                                clauses = conn.execute(
                                    "SELECT clause_no, clause_title, content FROM library_clauses WHERE doc_id=? ORDER BY id ASC",
                                    (doc["id"],),
                                ).fetchall()
                                body = "\n\n".join(
                                    f"{c['clause_no']} {c['clause_title']}\n{c['content']}".strip() for c in clauses
                                )
                                if body.strip():
                                    code = f"{doc['standard_code']} {doc['version_label']}".strip() or doc["title"] or "导入标准"
                                    out.append({"code": code, "category": "manual", "content": body, "note": "外部 ZIP 快照导入"})
                            return out
                        finally:
                            conn.close()
    raise ValueError("仅支持包含标准 JSON 或 SQLite 库的 .zip / .json 快照文件")
