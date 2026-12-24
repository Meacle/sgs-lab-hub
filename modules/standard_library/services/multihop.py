"""两跳标准穿透检索：同义词扩展 + 引用链跳入 + 通用分册前置条件 + 缺册硬防呆。"""
from __future__ import annotations

import re
from typing import Any

from modules.standard_library.db import _connect
from modules.standard_library.services.ai2_store import (
    codes_match,
    core_part_number,
    ensure_references_indexed,
    find_matching_docs,
    norm_code,
    radar_for_doc,
    series_info,
)
from modules.standard_library.services.library_service.common import fts_fold, parse_search_query

SYNONYM_GROUPS: list[tuple[str, ...]] = [
    ("车架", "frame"),
    ("垂直疲劳", "vertical fatigue"),
    ("水平疲劳", "horizontal fatigue"),
    ("管状轮胎", "tubular tyre", "tubular tire"),
    ("把立", "stem"),
    ("车把", "handlebar"),
    ("间隙", "pinch", "shear"),
    ("夹具", "clamping", "fixture"),
    ("疲劳", "fatigue"),
    ("载荷", "load"),
    ("力值", "force"),
    ("次数", "cycles"),
    ("前叉", "fork"),
    ("制动手柄", "brake lever"),
    ("公差", "tolerance"),
    ("频率", "frequency"),
]

PRECONDITION_RE = re.compile(
    r"公差|tolerance|频率|frequency|最大频率|预加载|preload|pre-load|夹具|fixture|夹紧|"
    r"环境条件|环境温度|temperature|湿度|humidity|align|同轴度|载荷精度|load\s*accuracy",
    re.IGNORECASE,
)

WORD_RE = re.compile(r"[A-Za-z]{2,}|\d{3,6}(?:-\d+)?|[\u4e00-\u9fff]{2,}")


def expand_query_synonyms(query: str) -> tuple[list[str], list[str]]:
    low = str(query or "").lower()
    expanded = [str(query or "").strip()]
    synonyms: list[str] = []
    for group in SYNONYM_GROUPS:
        if any(term in low for term in group):
            for term in group:
                if term not in synonyms:
                    synonyms.append(term)
                if term.lower() not in low and term not in expanded:
                    expanded.append(term)
    for token in WORD_RE.findall(query or ""):
        if token not in expanded:
            expanded.append(token)
    return expanded, synonyms


def _fts_expr(terms: list[str]) -> str:
    groups: list[str] = []
    seen: set[str] = set()
    for term in terms[:24]:
        folded = fts_fold(term)
        toks = [re.sub(r'"', "", t) for t in folded.split() if re.sub(r'"', "", t).strip(".")]
        toks = [t for t in toks if t]
        if not toks:
            continue
        expr = " AND ".join(f'"{t}"' for t in toks[:6])
        if expr not in seen:
            seen.add(expr)
            groups.append(f"({expr})")
        if len(groups) >= 16:
            break
    return " OR ".join(groups)


def _clause_hit(row: Any, tables_default: str = "") -> dict[str, Any]:
    tables_md = row["tables_md"] if "tables_md" in row.keys() and row["tables_md"] else tables_default
    return {
        "clause_id": row["id"],
        "id": row["id"],
        "doc_id": row["doc_id"],
        "standard_code": row["standard_code"] if "standard_code" in row.keys() else "",
        "version_label": row["version_label"] if "version_label" in row.keys() else "",
        "clause_no": row["clause_no"] or "",
        "clause_title": row["clause_title"] or "",
        "title": row["clause_title"] or "",
        "content": row["content"] or "",
        "tables_md": tables_md or "",
        "page_start": row["page_start"],
        "page_end": row["page_end"],
    }


def _target_clause_match(cno: str, title: str, target: str) -> bool:
    t = str(target or "").strip().lower()
    if not t:
        return True
    is_table = t.startswith("table")
    tnum = re.sub(r"^table\s*", "", t).strip()
    c = str(cno or "").strip().lower()
    tail = c.split(":")[-1]
    if tail == tnum or tail.startswith(tnum + "."):
        return True
    if is_table and tnum in f"{c} {title or ''}".lower():
        return True
    return False


def _condition_type(text: str) -> str:
    if re.search(r"频率|frequency", text, re.I):
        return "测试频率"
    if re.search(r"预加载|preload|pre-load", text, re.I):
        return "预加载"
    if re.search(r"环境|温度|湿度|temperature|humidity", text, re.I):
        return "环境条件"
    if re.search(r"公差|tolerance|精度|accuracy|同轴度", text, re.I):
        return "载荷公差"
    return "夹具要求"


def multihop_search(
    query: str,
    doc_ids: list[str] | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    q = str(query or "").strip()
    limit = max(1, min(int(limit or 20), 100))
    ensure_references_indexed()
    terms, synonyms_used = expand_query_synonyms(q)
    parsed = parse_search_query(q)

    where_doc = ""
    doc_args: list[Any] = []
    if doc_ids:
        marks = ",".join("?" for _ in doc_ids)
        where_doc = f" AND c.doc_id IN ({marks})"
        doc_args = list(doc_ids)

    with _connect() as conn:
        all_docs = [dict(r) for r in conn.execute("SELECT * FROM library_documents").fetchall()]
        doc_by_id = {d["id"]: d for d in all_docs}
        hop1_rows: dict[int, Any] = {}
        match_expr = _fts_expr(terms)
        base_select = (
            "SELECT c.*, d.standard_code, d.version_label FROM library_clauses_fts f "
            "JOIN library_clauses c ON c.id = CAST(f.clause_id AS INTEGER) "
            "JOIN library_documents d ON d.id = c.doc_id "
        )
        if match_expr:
            try:
                for row in conn.execute(
                    base_select + f"WHERE library_clauses_fts MATCH ?{where_doc} LIMIT ?",
                    [match_expr, *doc_args, max(limit * 4, 60)],
                ).fetchall():
                    hop1_rows[row["id"]] = row
            except Exception:
                pass
        # LIKE 兜底保证短词、连字符与中文组合稳定召回
        like_clauses = []
        like_args: list[Any] = []
        for term in terms[:12]:
            if not term or len(term) < 2:
                continue
            like_clauses.append("(c.content LIKE ? OR c.clause_title LIKE ?)")
            like_args.extend([f"%{term}%", f"%{term}%"])
        code_sql = ""
        code_args: list[Any] = []
        for code in parsed.get("codes") or []:
            code_sql += " OR d.standard_code LIKE ?"
            code_args.append(f"%{code}%")
        if like_clauses or code_sql:
            where_like = " OR ".join(like_clauses)
            if code_sql:
                where_like = f"{where_like} {code_sql}" if where_like else code_sql.lstrip(" OR")
            try:
                for row in conn.execute(
                    "SELECT c.*, d.standard_code, d.version_label FROM library_clauses c "
                    "JOIN library_documents d ON d.id = c.doc_id "
                    f"WHERE ({where_like}){where_doc} LIMIT ?",
                    [*like_args, *code_args, *doc_args, max(limit * 4, 60)],
                ).fetchall():
                    hop1_rows.setdefault(row["id"], row)
            except Exception:
                pass

        needles = [t.lower() for t in terms if len(t) >= 2]

        def _score(row: Any) -> tuple[int, int]:
            hay = f"{row['clause_title'] or ''}\n{row['content'] or ''}\n{row['standard_code'] or ''}".lower()
            hits = sum(1 for n in needles if n in hay)
            exact = 1 if any(cno == (row["clause_no"] or "") for cno in parsed.get("clauses") or []) else 0
            return (exact, hits)

        ranked = sorted(hop1_rows.values(), key=lambda r: (-_score(r)[0], -_score(r)[1], r["id"]))
        hop1 = [_clause_hit(r) for r in ranked[:limit]]

        hop2: list[dict[str, Any]] = []
        hop2_ids: set[int] = set()
        missing_standards: list[str] = []
        hop1_doc_ids = {h["doc_id"] for h in hop1}

        ref_targets: list[tuple[dict[str, Any], str, str, str]] = []
        seen_ref: set[tuple[str, str, str]] = set()
        for h in hop1[:15]:
            refs = conn.execute(
                "SELECT * FROM clause_references WHERE source_doc_id = ? AND (source_clause_no = ? OR source_clause_no = '')",
                (h["doc_id"], h["clause_no"]),
            ).fetchall()
            candidates = [(r["target_std_code"], r["target_clause_no"], r["raw_ref_text"]) for r in refs]
            # 兜底现场正则：兼容未走 ingest 钩子直接写入的条款
            from modules.standard_library.services.ai2_store import extract_standard_references

            for item in extract_standard_references(f"{h['clause_title']}\n{h['content']}"):
                candidates.append((item["target_std_code"], item["target_clause_no"], item["raw_ref_text"]))
            for tcode, tclause, raw_ref in candidates:
                src_doc = doc_by_id.get(h["doc_id"], {})
                if codes_match(tcode, src_doc.get("standard_code") or h["standard_code"]):
                    continue
                key = (h["doc_id"], norm_code(tcode), tclause or "")
                if key in seen_ref:
                    continue
                seen_ref.add(key)
                ref_targets.append((h, tcode, tclause or "", raw_ref or ""))

        for src_hit, tcode, tclause, raw_ref in ref_targets:
            matches = find_matching_docs(all_docs, tcode)
            if not matches:
                if tcode not in missing_standards:
                    missing_standards.append(tcode)
                continue
            target_doc = matches[0]
            clauses = conn.execute(
                "SELECT c.*, d.standard_code, d.version_label FROM library_clauses c "
                "JOIN library_documents d ON d.id = c.doc_id WHERE c.doc_id = ? ORDER BY c.id",
                (target_doc["id"],),
            ).fetchall()
            chosen: list[Any] = []
            if tclause:
                chosen = [r for r in clauses if _target_clause_match(r["clause_no"], r["clause_title"], tclause)][:3]
            if not chosen and needles:
                scored = []
                for r in clauses:
                    hay = f"{r['clause_title'] or ''}\n{r['content'] or ''}".lower()
                    sc = sum(1 for n in needles if n in hay)
                    if sc:
                        scored.append((sc, r))
                scored.sort(key=lambda x: (-x[0], x[1]["id"]))
                chosen = [r for _, r in scored[:2]]
            if not chosen:
                with_tables = [r for r in clauses if ("tables_md" in r.keys() and r["tables_md"])] or clauses
                chosen = with_tables[:2]
            for r in chosen:
                if r["id"] in hop2_ids:
                    continue
                item = _clause_hit(r)
                item["via_ref_from"] = f"由 {src_hit['standard_code']} Clause {src_hit['clause_no']} 引用跳入"
                item["raw_ref_text"] = raw_ref
                item["hop"] = 2
                hop2.append(item)
                hop2_ids.add(r["id"])

        # 同系列通用分册（-1 通用要求、-3 通用测试方法等）中的隐蔽前置条件
        preconditions: list[dict[str, Any]] = []
        pre_seen: set[int] = set()
        series_main_parts: dict[str, set[int]] = {}
        for h in hop1:
            si = series_info(h["standard_code"])
            if si:
                series_main_parts.setdefault(si[0], set()).add(si[3])
        primary_part = series_info(hop1[0]["standard_code"])[3] if hop1 and series_info(hop1[0]["standard_code"]) else None
        for d in all_docs:
            si = series_info(d.get("standard_code") or "")
            if not si or si[0] not in series_main_parts or (si[3] == primary_part and d["id"] in hop1_doc_ids):
                continue
            rows = conn.execute(
                "SELECT c.*, d.standard_code, d.version_label FROM library_clauses c "
                "JOIN library_documents d ON d.id = c.doc_id WHERE c.doc_id = ? ORDER BY c.id",
                (d["id"],),
            ).fetchall()
            for r in rows:
                hay = f"{r['clause_title'] or ''}\n{r['content'] or ''}"
                if PRECONDITION_RE.search(hay) and r["id"] not in pre_seen:
                    item = _clause_hit(r)
                    item["condition_type"] = _condition_type(hay)
                    item["via_ref_from"] = f"同系列通用分册前置条件（{d.get('standard_code') or ''}）"
                    preconditions.append(item)
                    pre_seen.add(r["id"])
                    if len(preconditions) >= 25:
                        break

        # 同系列缺失分册合并进 missing_standards
        doc_refs_all = [dict(r) for r in conn.execute("SELECT * FROM clause_references").fetchall()]
        refs_by_doc: dict[str, list[dict[str, Any]]] = {}
        for r in doc_refs_all:
            refs_by_doc.setdefault(r["source_doc_id"], []).append(r)
        for h_doc_id in hop1_doc_ids:
            d = doc_by_id.get(h_doc_id)
            if not d:
                continue
            summ = radar_for_doc(d, all_docs, refs_by_doc.get(h_doc_id, []))
            for mcode in summ["sibling_summary"].get("missing", []):
                if not find_matching_docs(all_docs, mcode) and mcode not in missing_standards:
                    missing_standards.append(mcode)

    if missing_standards:
        notice = (
            f"⚠️ 本地库缺少以下被引用分册：{'、'.join(missing_standards)}。"
            "严禁凭记忆编造这些分册中的力值、次数、频率等具体参数；涉及缺失分册的数值必须标注“待补充标准原文后确认”。"
        )
    else:
        notice = "本次检索未发现缺失的被引用分册；所有力值、次数与频率数值仍须严格取自上述本地标准原文。"

    return {
        "query": q,
        "hop1": hop1,
        "hop2": hop2[:limit * 2],
        "hop2_refs": hop2[:limit * 2],
        "preconditions": preconditions,
        "missing_standards": missing_standards,
        "notice": notice,
        "synonyms_used": synonyms_used,
    }
