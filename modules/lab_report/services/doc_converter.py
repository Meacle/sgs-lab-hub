"""Legacy .doc silent converter (Windows COM lazy-imported with safe non-Windows fallback) + Datasheet text extraction."""
from __future__ import annotations

import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from lxml import etree

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS = {"w": W}

DOC_CONVERT_ERROR = (
    "当前环境不支持 Microsoft Word COM（非 Windows 或未安装 Word/pywin32），"
    "请将 .doc 文件另存为 .docx 后上传；系统已自动尝试二进制纯文本降级提取。"
)

_COM_WORKER_CODE = r"""
import sys
import pythoncom
import win32com.client

src, dst = sys.argv[1], sys.argv[2]
pythoncom.CoInitialize()
word = None
doc = None
try:
    word = win32com.client.DispatchEx("Word.Application")
    word.Visible = False
    word.DisplayAlerts = 0
    try:
        word.AutomationSecurity = 3
    except Exception:
        pass
    doc = word.Documents.Open(
        src,
        ConfirmConversions=False,
        ReadOnly=True,
        AddToRecentFiles=False,
        Visible=False,
        OpenAndRepair=False,
        NoEncodingDialog=True,
    )
    doc.SaveAs2(dst, FileFormat=16)
finally:
    if doc is not None:
        try:
            doc.Close(False)
        except Exception:
            pass
    if word is not None:
        try:
            word.Quit()
        except Exception:
            pass
    try:
        pythoncom.CoUninitialize()
    except Exception:
        pass
"""


def convert_doc_to_docx(doc_path: Path, out_path: Path | None = None, timeout_sec: int = 18) -> Path:
    """Silently convert legacy .doc to .docx via pywin32 COM (lazy-imported only on Windows)."""
    if sys.platform != "win32":
        raise ValueError(DOC_CONVERT_ERROR)

    src = Path(doc_path).resolve()
    if not src.exists():
        raise FileNotFoundError(f"Source .doc not found: {src}")

    if out_path is None:
        tmp_dir = Path(tempfile.mkdtemp(prefix="sgs_doc_"))
        dst = tmp_dir / f"{src.stem}.docx"
    else:
        dst = Path(out_path).resolve()
        dst.parent.mkdir(parents=True, exist_ok=True)

    try:
        import pythoncom  # noqa: F401
        import win32com.client  # noqa: F401
    except Exception as exc:
        raise ValueError(DOC_CONVERT_ERROR) from exc

    try:
        proc = subprocess.run(
            [sys.executable, "-c", _COM_WORKER_CODE, str(src), str(dst)],
            capture_output=True,
            text=True,
            timeout=timeout_sec,
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError(DOC_CONVERT_ERROR) from exc

    if proc.returncode != 0 or not dst.exists() or dst.stat().st_size == 0:
        err_tail = (proc.stderr or "").strip().splitlines()[-1:] or ["unknown"]
        raise ValueError(f"{DOC_CONVERT_ERROR} ({err_tail[0]})")
    return dst


def extract_doc_text_binary_fallback(doc_path: Path, max_chars: int = 24000) -> str:
    """Zero-dependency fallback text extractor for legacy Word .doc (OLE2 binary)."""
    raw = doc_path.read_bytes()
    parts: list[str] = []
    for m in re.finditer(rb"(?:[\x20-\x7e]\x00){4,}", raw):
        s = m.group(0).decode("utf-16le", errors="ignore").strip()
        if s and not s.startswith(("Root Entry", "WordDocument", "Table", "SummaryInformation")):
            parts.append(s)
    for m in re.finditer(rb"[\x20-\x7e]{6,}", raw):
        s = m.group(0).decode("ascii", errors="ignore").strip()
        if s and any(ch.isalpha() for ch in s):
            parts.append(s)
    seen: set[str] = set()
    uniq: list[str] = []
    for p in parts:
        if p not in seen:
            seen.add(p)
            uniq.append(p)
    return "\n".join(uniq)[:max_chars]


def extract_docx_text(docx_path: Path, max_chars: int = 24000) -> str:
    """Extract clean readable text (paragraphs + table rows) from a .docx file."""
    chunks: list[str] = []
    with zipfile.ZipFile(docx_path, "r") as z:
        root = etree.fromstring(z.read("word/document.xml"))
    body = root.find("w:body", NS)
    if body is None:
        return ""
    for el in body:
        tag = etree.QName(el).localname
        if tag == "p":
            txt = "".join(el.itertext()).strip()
            if txt:
                chunks.append(txt)
        elif tag == "tbl":
            for tr in el.findall("w:tr", NS):
                cells = ["".join(tc.itertext()).strip().replace("\n", " ") for tc in tr.findall("w:tc", NS)]
                line = " | ".join(c for c in cells if c)
                if line:
                    chunks.append(line)
    return "\n".join(chunks)[:max_chars]


def extract_document_text(file_path: Path, max_chars: int = 24000) -> str:
    """Extract plain text from .docx, .doc (COM with binary fallback), or .pdf (via PyMuPDF)."""
    ext = file_path.suffix.lower()
    if ext == ".docx":
        return extract_docx_text(file_path, max_chars=max_chars)
    if ext == ".doc":
        try:
            converted = convert_doc_to_docx(file_path, timeout_sec=12)
            try:
                return extract_docx_text(converted, max_chars=max_chars)
            finally:
                try:
                    converted.unlink(missing_ok=True)
                    converted.parent.rmdir()
                except Exception:
                    pass
        except ValueError:
            fallback = extract_doc_text_binary_fallback(file_path, max_chars=max_chars)
            if fallback:
                return fallback
            raise
    if ext == ".pdf":
        import pymupdf

        with pymupdf.open(str(file_path)) as doc:
            text = "\n".join((page.get_text() or "") for page in doc)
        return text[:max_chars]
    raise ValueError(f"不支持的文件格式: {ext}，请上传 .docx、.doc 或 .pdf。")
