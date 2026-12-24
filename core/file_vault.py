"""core.file_vault：统一文件上传、SHA-256 去重元数据、PDF 多语种分区、红框高亮渲染与电子物理卡尺（/meta & /crop）。"""
from __future__ import annotations

import hashlib
import io
import mimetypes
import re
import uuid
from pathlib import Path
from typing import Any

from core.db import get_file_record, insert_file_record
from core.paths import ensure_core_dirs, get_upload_dir

try:
    import fitz  # PyMuPDF
except Exception:  # pragma: no cover
    fitz = None  # type: ignore[assignment]

try:
    from PIL import Image, ImageDraw
except Exception:  # pragma: no cover
    Image = None  # type: ignore[assignment]
    ImageDraw = None  # type: ignore[assignment]

_EU_STOPWORDS: dict[str, set[str]] = {
    "EN": {"the", "and", "for", "with", "not", "this", "from", "are", "use", "only", "warning", "do", "before", "you"},
    "DE": {"der", "die", "das", "und", "für", "mit", "nicht", "von", "auf", "ist", "sie", "warnung", "bitte", "nur"},
    "FR": {"les", "des", "pour", "avec", "pas", "une", "sur", "est", "dans", "par", "ne", "attention", "utilisation"},
    "ES": {"los", "las", "para", "con", "por", "una", "del", "que", "este", "solo", "no", "advertencia", "antes"},
    "IT": {"gli", "per", "con", "non", "una", "del", "che", "sono", "nel", "solo", "avvertenza", "prima"},
    "NL": {"het", "een", "van", "voor", "met", "niet", "dat", "zijn", "aan", "alleen", "waarschuwing", "gebruik"},
    "PT": {"dos", "das", "para", "com", "não", "uma", "por", "que", "este", "apenas", "aviso", "antes"},
    "PL": {"nie", "dla", "oraz", "jest", "przez", "przed", "tylko", "ostrzeżenie", "używać", "dzieci"},
}


def _open_pdf(path: Path):
    if fitz is None:
        raise RuntimeError("未安装 PyMuPDF (pymupdf)，无法处理 PDF 文件")
    return fitz.open(str(path))


def _format_page_ranges(pages: list[int]) -> str:
    if not pages:
        return ""
    s = sorted(set(pages))
    parts: list[str] = []
    start = prev = s[0]
    for p in s[1:]:
        if p == prev + 1:
            prev = p
        else:
            parts.append(f"{start}-{prev}" if start != prev else str(start))
            start = prev = p
    parts.append(f"{start}-{prev}" if start != prev else str(start))
    return ", ".join(parts)


def detect_page_language(text: str) -> str:
    """轻量级零外部依赖单页语种识别。"""
    t = (text or "").strip()
    compact = re.sub(r"\s+", "", t)
    if len(compact) < 15:
        return "IMG/UNKNOWN"

    zh = len(re.findall(r"[\u4e00-\u9fff]", compact))
    ja = len(re.findall(r"[\u3040-\u30ff]", compact))
    ko = len(re.findall(r"[\uac00-\ud7af]", compact))
    ru = len(re.findall(r"[\u0400-\u04ff]", compact))

    if ja >= 5:
        return "JA"
    if ko >= 5:
        return "KO"
    if ru >= 8:
        return "RU"
    if zh >= 8 and zh / max(1, len(compact)) >= 0.08:
        return "ZH"

    words = re.findall(r"[a-zA-ZÀ-ÿąęćłńóśźżĄĘĆŁŃÓŚŹŻ]{2,}", t.lower())
    if len(words) < 4:
        return "IMG/UNKNOWN"

    scores: dict[str, float] = {}
    for lang, sw in _EU_STOPWORDS.items():
        score = sum(1 for w in words if w in sw)
        if score > 0:
            scores[lang] = float(score)

    tl = t.lower()
    if re.search(r"[äöüß]", tl):
        scores["DE"] = scores.get("DE", 0.0) + 2.0
    if re.search(r"[œçàâêîôûéèëïù]", tl):
        scores["FR"] = scores.get("FR", 0.0) + 1.5
    if re.search(r"[ñ¿¡]", tl):
        scores["ES"] = scores.get("ES", 0.0) + 3.0
    if re.search(r"[ąćęłńóśźż]", tl):
        scores["PL"] = scores.get("PL", 0.0) + 3.0
    if re.search(r"[ãõ]", tl):
        scores["PT"] = scores.get("PT", 0.0) + 3.0

    if not scores:
        return "EN" if sum(1 for w in words if w.isascii()) / len(words) > 0.8 else "IMG/UNKNOWN"

    best_lang, best_score = max(scores.items(), key=lambda kv: kv[1])
    if best_score < 2 and len(words) < 12:
        return "EN" if sum(1 for w in words if w.isascii()) / len(words) > 0.9 else "IMG/UNKNOWN"
    return best_lang


def detect_pdf_page_languages(pdf_path: Path) -> dict[str, Any]:
    """按页识别 PDF 语种，返回每页主语种、按语种聚合区间与连续区间段。"""
    pages_info: list[dict[str, Any]] = []
    by_lang: dict[str, list[int]] = {}
    segments: list[dict[str, Any]] = []

    with _open_pdf(pdf_path) as d:
        total = d.page_count
        for i in range(total):
            pno = i + 1
            lang = detect_page_language(d[i].get_text())
            pages_info.append({"page": pno, "lang": lang})
            by_lang.setdefault(lang, []).append(pno)
            if segments and segments[-1]["lang"] == lang:
                segments[-1]["pages"].append(pno)
            else:
                segments.append({"lang": lang, "pages": [pno]})

    for seg in segments:
        seg["range"] = _format_page_ranges(seg["pages"])
        seg["count"] = len(seg["pages"])

    summary = [
        {"lang": lang, "pages": plist, "range": _format_page_ranges(plist), "count": len(plist)}
        for lang, plist in by_lang.items()
    ]
    return {"total_pages": total, "pages": pages_info, "summary": summary, "segments": segments}


def _find_highlight_rects(page: Any, query_str: str) -> list[Any]:
    raw = (query_str or "").strip()
    if not raw:
        return []
    phrases = [p.strip() for p in re.split(r"\s*\|\|\s*|\r?\n+", raw) if p.strip()]
    rects: list[Any] = []
    seen: set[tuple[float, float, float, float]] = set()

    def _add(found: list[Any]) -> None:
        for r in found:
            key = (round(r.x0, 1), round(r.y0, 1), round(r.x1, 1), round(r.y1, 1))
            if key not in seen:
                seen.add(key)
                rects.append(r)

    for ph in phrases:
        clean = re.sub(r"\s+", " ", ph).strip(" \"'“”‘’.,;:")
        if len(clean) < 3:
            continue
        hits = page.search_for(clean)
        if hits:
            _add(hits)
            continue
        words = clean.split()
        if len(words) >= 4:
            matched_sub = False
            for win in (6, 4):
                if len(words) < win:
                    continue
                step = max(1, win // 2)
                for i in range(0, len(words) - win + 1, step):
                    sub = " ".join(words[i : i + win])
                    sub_hits = page.search_for(sub)
                    if sub_hits:
                        _add(sub_hits)
                        matched_sub = True
                if matched_sub:
                    break
        elif len(clean) >= 6:
            for sub in (clean[:16], clean[:10]):
                sub_hits = page.search_for(sub)
                if sub_hits:
                    _add(sub_hits)
                    break
    return rects


def save_uploaded_file(
    content: bytes,
    original_name: str,
    order_no: str = "",
    module: str = "core",
    mime_type: str = "",
) -> dict[str, Any]:
    """保存上传文件并登记 32 位 UUID、SHA-256 与 PDF 多语种分区元信息。"""
    ensure_core_dirs()
    safe_orig = Path(original_name or "unnamed.bin").name
    ext = Path(safe_orig).suffix.lower()
    fid = uuid.uuid4().hex
    stored_name = f"{fid}{ext}"
    dest = get_upload_dir() / stored_name
    dest.write_bytes(content)

    sha256 = hashlib.sha256(content).hexdigest()
    guessed_mime = mime_type or mimetypes.guess_type(safe_orig)[0] or "application/octet-stream"
    page_count = 0
    meta: dict[str, Any] = {}

    if ext == ".pdf" and fitz is not None:
        try:
            lang_info = detect_pdf_page_languages(dest)
            page_count = int(lang_info["total_pages"])
            meta = {
                "type": "pdf",
                "languages": lang_info["summary"],
                "language_segments": lang_info["segments"],
            }
        except Exception as exc:
            meta = {"type": "pdf", "parse_warning": str(exc)[:200]}
    elif ext in {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}:
        page_count = 1
        meta = {"type": "image"}
        if Image is not None:
            try:
                with Image.open(io.BytesIO(content)) as im:
                    meta["width_px"], meta["height_px"] = im.size
            except Exception:
                pass
    else:
        meta = {"type": ext.lstrip(".") or "binary"}

    return insert_file_record(
        {
            "id": fid,
            "order_no": order_no,
            "module": module,
            "original_name": safe_orig,
            "stored_name": stored_name,
            "ext": ext,
            "mime_type": guessed_mime,
            "size_bytes": len(content),
            "sha256": sha256,
            "page_count": page_count,
            "meta": meta,
        }
    )


def resolve_file_path(file_id: str) -> tuple[dict[str, Any], Path]:
    rec = get_file_record(file_id)
    if not rec:
        raise FileNotFoundError(f"未找到文件记录：{file_id}")
    path = (get_upload_dir() / rec["stored_name"]).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"文件实体不存在：{rec['stored_name']}")
    return rec, path


def render_pdf_page(path: Path, page_no: int, dpi: int = 160, highlight_query: str = "") -> bytes:
    """按需将 PDF 指定页码（1 基）渲染为 PNG 字节流；支持 highlight_query 红框高亮定位。"""
    dpi = max(72, min(int(dpi or 160), 300))
    scale = dpi / 72.0
    with _open_pdf(path) as d:
        if page_no < 1 or page_no > d.page_count:
            raise ValueError(f"页码 {page_no} 超出范围（该 PDF 共 {d.page_count} 页）")
        page = d[page_no - 1]
        pix = page.get_pixmap(dpi=dpi, alpha=False)
        if not (highlight_query or "").strip():
            return pix.tobytes("png")

        rects = _find_highlight_rects(page, highlight_query)
        if not rects or Image is None or ImageDraw is None:
            return pix.tobytes("png")

        base_img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples).convert("RGBA")
        overlay = Image.new("RGBA", base_img.size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        pad = max(2, int(round(2.5 * scale / 2.2)))
        border_w = max(2, int(round(dpi / 60)))
        for r in rects:
            x0 = max(0, int(round(r.x0 * scale)) - pad)
            y0 = max(0, int(round(r.y0 * scale)) - pad)
            x1 = min(base_img.width - 1, int(round(r.x1 * scale)) + pad)
            y1 = min(base_img.height - 1, int(round(r.y1 * scale)) + pad)
            draw.rectangle([x0, y0, x1, y1], fill=(239, 68, 68, 56), outline=(220, 38, 38, 235), width=border_w)
        out = Image.alpha_composite(base_img, overlay).convert("RGB")
        buf = io.BytesIO()
        out.save(buf, "PNG", optimize=True)
        return buf.getvalue()


def get_pdf_page_meta(pdf_path: Path, page_no: int) -> dict[str, Any]:
    """读取 PDF 指定物理页尺寸（pt 与精确 mm，自动适配旋转与 CropBox）。"""
    with _open_pdf(pdf_path) as d:
        total = d.page_count
        if not (1 <= page_no <= total):
            raise ValueError(f"页码超出范围：第 {page_no} 页（共 {total} 页）")
        page = d[page_no - 1]
        rect = page.rect
        w_pt = float(rect.width)
        h_pt = float(rect.height)
        return {
            "page_no": page_no,
            "total_pages": total,
            "width_pt": round(w_pt, 3),
            "height_pt": round(h_pt, 3),
            "width_mm": round(w_pt * 25.4 / 72.0, 2),
            "height_mm": round(h_pt * 25.4 / 72.0, 2),
            "rotation": int(page.rotation or 0),
            "is_vector": bool((page.get_text() or "").strip()),
        }


def render_pdf_page_crop(
    pdf_path: Path,
    page_no: int,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    max_edge: int = 2000,
) -> tuple[bytes, dict[str, Any]]:
    """按归一化矩形 [0,1] 对 PDF 指定页进行局部高清 clip 渲染并返回精确物理宽高（mm）。"""
    if not all(isinstance(v, (int, float)) for v in (x0, y0, x1, y1)):
        raise ValueError("裁切坐标必须是数字")
    if x0 < 0.0 or y0 < 0.0 or x1 > 1.0 or y1 > 1.0 or x1 <= x0 or y1 <= y0:
        raise ValueError("裁切框参数越界或无效（要求 0 <= x0 < x1 <= 1 且 0 <= y0 < y1 <= 1）")
    if (x1 - x0) < 0.005 or (y1 - y0) < 0.005:
        raise ValueError("裁切区域过小，请拉取更大的矩形区域")
    max_edge = max(300, min(2400, int(max_edge)))

    with _open_pdf(pdf_path) as d:
        total = d.page_count
        if not (1 <= page_no <= total):
            raise ValueError(f"页码超出范围：第 {page_no} 页（共 {total} 页）")
        page = d[page_no - 1]
        pr = page.rect
        clip = fitz.Rect(
            pr.x0 + x0 * pr.width,
            pr.y0 + y0 * pr.height,
            pr.x0 + x1 * pr.width,
            pr.y0 + y1 * pr.height,
        )
        long_pt = max(clip.width, clip.height, 1.0)
        zoom = min(16.0, max_edge / long_pt)
        pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=clip, alpha=False)
        meta = {
            "page_no": page_no,
            "x0": round(float(x0), 6),
            "y0": round(float(y0), 6),
            "x1": round(float(x1), 6),
            "y1": round(float(y1), 6),
            "page_width_mm": round(float(pr.width) * 25.4 / 72.0, 2),
            "page_height_mm": round(float(pr.height) * 25.4 / 72.0, 2),
            "crop_width_mm": round(float(clip.width) * 25.4 / 72.0, 2),
            "crop_height_mm": round(float(clip.height) * 25.4 / 72.0, 2),
            "pixel_width": int(pix.width),
            "pixel_height": int(pix.height),
        }
        return pix.tobytes("png"), meta
