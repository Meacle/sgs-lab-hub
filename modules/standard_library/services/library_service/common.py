"""Library constants, code normalisation, reference extraction, metadata inference."""
from __future__ import annotations

from pathlib import Path
import re
from typing import Any


CODE_RE = re.compile(
    r"(?i)\b((?:EN\s+ISO|ISO/IEC|ISO|IEC|ASTM|GB/T|GB|BS\s+EN|BS|DIN|ANSI|UL)\s*"
    r"\d{2,6}(?:\s*[-‑–-]\s*\d{1,2})*)"
)


def code_from_match(match: re.Match, text: str) -> str:
    """Keep part numbers, but do not swallow a trailing edition year such as -2024."""
    code = normalize_code(match.group(1))
    tail = text[match.end():]
    if re.search(r"-(?:19|20)$", code) and re.match(r"\d{2}\b", tail):
        code = re.sub(r"-(?:19|20)$", "", code)
    return re.sub(r"-(?:19|20)\d{2}$", "", code)
YEAR_RE = re.compile(r"\b((?:19|20)\d{2})\b")
LABEL_RE = re.compile(r"(?i)(?:^|[^A-Za-z0-9])V\s*(\d+(?:\.\d+){0,2})\b")
CLAUSE_RE = re.compile(r"\b(\d{1,2}(?:\.\d{1,3}){1,5})\b")
CJK_RE = re.compile(r"[\u4e00-\u9fff]+")
FTS_TOKEN_RE = re.compile(r"[\w\u4e00-\u9fff.]+", re.UNICODE)


def normalize_code(raw: str) -> str:
    text = re.sub(r"\s+", " ", str(raw or "")).strip()
    text = text.replace("‑", "-").replace("–", "-")
    text = re.sub(r"\s*-\s*", "-", text)
    text = re.sub(r"(?i)^(en)\s+(iso)", r"EN ISO", text)
    text = re.sub(r"(?i)^(iso/iec)", "ISO/IEC", text)
    text = re.sub(r"(?i)^(iso|iec|astm|gb/t|gb|bs|din|ansi|ul)\b", lambda m: m.group(0).upper(), text)
    return text.strip()


def family_of(standard_code: str) -> str:
    code = normalize_code(standard_code)
    return re.sub(r"-\d+$", "", code)


def fts_fold(text: str) -> str:
    """Split each CJK run into single characters so unicode61 can match Chinese words."""
    folded = CJK_RE.sub(lambda m: " " + " ".join(m.group(0)) + " ", str(text or ""))
    return re.sub(r"\s+", " ", folded).strip()


def fts_match_query(text: str) -> str:
    folded = fts_fold(text)
    tokens = []
    for token in FTS_TOKEN_RE.findall(folded):
        cleaned = token.replace('"', "").strip(".")
        if cleaned:
            tokens.append(cleaned)
    if not tokens:
        return ""
    return " AND ".join(f'"{token}"' for token in tokens[:16])


PART_RE = re.compile(r"(?i)\bpart\s+(\d{1,2})\b|第\s*(\d{1,2})\s*部分")
SECTION_RE = re.compile(r"(?i)(?:§)\s*(\d+(?:\.\d+)+(?:\([a-z]\))?)")
SEE_CLAUSE_RE = re.compile(r"(?i)\b(?:see|clause)\s+(\d+(?:\.\d+){1,4})\b")
TRAILING_CLAUSE_RE = re.compile(r"(?i)^(?::\d{4})?\s*,?\s*(?:clause\s+)?(\d+(?:\.\d+){1,4})\b")


def _remember(found: list[str], code: str, clause: str = "") -> None:
    code = normalize_code(code)
    if not code:
        return
    if code not in found:
        found.append(code)
    if clause:
        token = f"{code}@{clause}"
        if token not in found:
            found.append(token)


def extract_references(text: str, self_code: str = "") -> list[str]:
    """Return cited standard codes. A '@clause' entry keeps the target clause for hop 2."""
    raw = str(text or "")
    own = normalize_code(self_code)
    family = family_of(own) if own else ""
    found: list[str] = []
    for match in CODE_RE.finditer(raw):
        code = code_from_match(match, raw)
        if not code or code == own:
            continue
        tail = raw[match.end(): match.end() + 32]
        clause_match = TRAILING_CLAUSE_RE.match(tail)
        _remember(found, code, clause_match.group(1) if clause_match else "")
    if family:
        for match in PART_RE.finditer(raw):
            part = match.group(1) or match.group(2)
            _remember(found, f"{family}-{int(part)}")
    for match in SECTION_RE.finditer(raw):
        _remember(found, f"§ {match.group(1)}")
    if own:
        for match in SEE_CLAUSE_RE.finditer(raw):
            _remember(found, f"{own}@{match.group(1)}")
    return found


def split_reference(token: str) -> tuple[str, str]:
    text = str(token or "")
    if "@" not in text:
        return text, ""
    code, clause = text.split("@", 1)
    return code, clause


def infer_metadata(filename: str, sample_text: str = "") -> dict[str, Any]:
    blob = f"{filename}\n{sample_text}"
    codes = [code_from_match(m, blob) for m in CODE_RE.finditer(blob)]
    codes = [c for c in codes if c]
    standard_code = codes[0] if codes else ""
    years = [int(m.group(1)) for m in YEAR_RE.finditer(blob)]
    label_match = LABEL_RE.search(filename) or LABEL_RE.search(sample_text)
    version_label = ""
    version_year = years[0] if years else None
    if label_match:
        version_label = f"V{label_match.group(1)}"
    elif version_year:
        version_label = str(version_year)
    title = Path(filename).stem.replace("_", " ")
    doc_type = "protocol" if Path(filename).suffix.lower() in {".xlsx", ".xlsm"} else "standard"
    return {
        "doc_type": doc_type,
        "family_code": family_of(standard_code) if standard_code else "",
        "standard_code": standard_code,
        "version_label": version_label,
        "version_year": version_year,
        "title": title[:180],
        "status": "active",
        "tags": [],
    }


def parse_search_query(q: str) -> dict[str, Any]:
    text = str(q or "").strip()
    codes = [code_from_match(m, text) for m in CODE_RE.finditer(text)]
    loose = re.findall(r"\b(\d{3,6}-\d{1,3})\b", text)
    clauses = CLAUSE_RE.findall(text)
    years = [int(m.group(1)) for m in YEAR_RE.finditer(text)]
    keywords = text
    for piece in codes + loose + clauses + [str(y) for y in years]:
        keywords = keywords.replace(piece, " ")
    return {
        "raw": text,
        "codes": codes or loose,
        "clauses": clauses,
        "years": years,
        "keywords": re.sub(r"\s+", " ", keywords).strip(),
    }


