"""AI 智能提炼说明书/标签合规要求：全量分批、跨批去重、专属提示汇总与入库。"""
from __future__ import annotations

import difflib
import os
import re
import tempfile
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
from pathlib import Path
from typing import Any

from modules.compliance_audit import db
from modules.compliance_audit.services import llm_bridge, parsers
from modules.standard_library import public_api as sl_public_api

BATCH_CHAR_BUDGET = 12000
UPLOAD_BATCH_CHAR_BUDGET = 11000
MAX_ADDON_CHARS = 3000
SUPPORTED_EXTS = {".pdf", ".docx", ".txt", ".md"}
BATCH_LLM_TIMEOUT = 90.0

_KEYWORD_RE = re.compile(
    r"说明书|使用说明|标签|标识|标志|铭牌|警示|警告|注意|包装|用户须知"
    r"|instruction|manual|marking|label|labell?ing|warning|caution|packaging|user\s+information",
    re.I,
)

_EXTRACT_SYSTEM_PROMPT = """你是一名资深轻工标准工程师，负责从给定标准原文批次中筛选并拆解合规要求。
任务范围：
1. 与【产品说明书（Instructions / Manual / User information）】相关的全部要求放入 manual_items。
2. 与【铭牌/标签/警示/包装标识（Marking / Label / Labelling / Warning / Packaging）】相关的全部要求放入 label_items。
要求：
- 保留原标准条款号到 clause_no；一条复合条款可拆成多个子项，但不得遗漏限定条件。
- original 字段必须尽量原句完整摘录标准原文（保留数值、单位、公差、信号词 shall/must/warning 等），不得改写缩写导致丢失条件。
- point 字段用简洁中文写出可直接用于核查的要点。
- prompt_addon 总结本批次该标准特有的判标尺度素材（如字高、字号、位置、信号词、耐久性、语言、高频雷区等），简洁分点列出；只写判标经验要点，不要写 JSON 格式说明。
- 只处理本批次原文中真实存在的内容，严禁编造批次中不存在的条款或数值；无关批次可返回空数组。
- 严格只输出一个 JSON 对象，不要 Markdown 代码围栏，不要解释文字：
{"manual_items":[{"clause_no":"","original":"","point":""}],"label_items":[{"clause_no":"","original":"","point":""}],"prompt_addon":"..."}"""


class ExtractError(Exception):
    """可转为 HTTP 400/404 的业务错误。"""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


def _s(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, list):
        return "\n".join(_s(x) for x in v if _s(x))
    return str(v).strip()


def _call_llm(system_prompt: str, user_prompt: str) -> str:
    """唯一底层 LLM 调用入口（单测通过 monkeypatch 本函数隔离网络）。"""
    cfg = llm_bridge.get_active_config()
    content, _ = llm_bridge.chat_with_reasoning(
        cfg,
        str(cfg.get("model") or ""),
        [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
    )
    return content or ""


def _norm_item(raw: Any) -> dict[str, str] | None:
    if not isinstance(raw, dict):
        return None
    clause_no = _s(raw.get("clause_no") or raw.get("clause") or raw.get("clause_number"))
    original = _s(raw.get("original") or raw.get("original_text") or raw.get("requirement") or raw.get("standard_text"))
    point = _s(raw.get("point") or raw.get("summary") or raw.get("point_cn") or raw.get("check_point") or raw.get("requirement_cn"))
    if not original and not point:
        return None
    return {"clause_no": clause_no, "original": original, "point": point}


def _pick_list(data: dict[str, Any], keys: tuple[str, ...]) -> list[dict[str, str]]:
    for k in keys:
        v = data.get(k)
        if isinstance(v, list):
            out = []
            for x in v:
                it = _norm_item(x)
                if it is not None:
                    out.append(it)
            return out
    return []


def _normalize_batch_dict(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ValueError("模型返回结果不是 JSON 对象")
    addon_raw = data.get("prompt_addon") or data.get("addons") or ""
    addon = _s(addon_raw)
    return {
        "manual_items": _pick_list(data, ("manual_items", "manual", "instructions")),
        "label_items": _pick_list(data, ("label_items", "labels", "label", "marking_items")),
        "prompt_addon": addon,
    }


def _extract_batch(system_prompt: str, user_prompt: str) -> dict[str, Any]:
    raw = _call_llm(system_prompt, user_prompt)
    if isinstance(raw, dict):
        return _normalize_batch_dict(raw)
    parsed = llm_bridge.extract_generic_json(str(raw or ""))
    if parsed is None:
        raise ValueError("模型返回内容无法解析为有效 JSON")
    return _normalize_batch_dict(parsed)


def _format_clause_block(c: dict[str, Any]) -> str:
    clause_no = _s(c.get("clause_no"))
    title = _s(c.get("title") or c.get("clause_title"))
    content = _s(c.get("content"))
    notes = _s(c.get("notes_text"))
    header = f"【条款 {clause_no or '未编号'}】" + (f" {title}" if title else "")
    seg = f"{header}\n{content or '（无正文）'}"
    if notes:
        seg += f"\n[实验室批注] {notes}"
    return seg


def _prioritize_batches(batches: list[str]) -> list[tuple[int, str]]:
    """高相关关键词命中的批次优先，其余批次紧跟；全部批次都保留处理。"""
    indexed = list(enumerate(batches, 1))
    indexed.sort(key=lambda t: (-len(_KEYWORD_RE.findall(t[1])), t[0]))
    return indexed


def _pack_blocks(blocks: list[str], budget: int = BATCH_CHAR_BUDGET) -> list[str]:
    batches: list[str] = []
    cur: list[str] = []
    cur_len = 0
    for block in blocks:
        if len(block) > 30000:
            # 极端超长单条才切片续传，保证每个字符都进入批次且上下文连续标注
            if cur:
                batches.append("\n\n".join(cur))
                cur, cur_len = [], 0
            step = budget - 120
            total = max(1, (len(block) + step - 1) // step)
            for p in range(total):
                piece = block[p * step : (p + 1) * step]
                batches.append(f"（单条超长条款续段 {p + 1}/{total}，前后段拼接还原完整上下文）\n{piece}")
            continue
        add_len = len(block) + (2 if cur else 0)
        if cur and cur_len + add_len > budget:
            batches.append("\n\n".join(cur))
            cur, cur_len = [], 0
        cur.append(block)
        cur_len += len(block) + (2 if cur_len else 0)
    if cur:
        batches.append("\n\n".join(cur))
    return _prioritize_batches(batches)


def _pack_segments(segments: list[tuple[str, str]], budget: int = UPLOAD_BATCH_CHAR_BUDGET) -> list[tuple[int, str]]:
    """按页/段打包；超长单页拆为连续子段且不丢任何字符。"""
    blocks: list[str] = []
    for label, text in segments:
        if not text:
            continue
        piece_size = max(500, budget - len(label) - 40)
        if len(text) <= piece_size:
            blocks.append(f"{label}\n{text}")
        else:
            total = (len(text) + piece_size - 1) // piece_size
            for p in range(total):
                piece = text[p * piece_size : (p + 1) * piece_size]
                blocks.append(f"{label}（子段 {p + 1}/{total}）\n{piece}")
    batches: list[str] = []
    cur: list[str] = []
    cur_len = 0
    for block in blocks:
        if cur and cur_len + len(block) + 2 > budget:
            batches.append("\n\n".join(cur))
            cur, cur_len = [], 0
        cur.append(block)
        cur_len += len(block) + (2 if cur_len > 0 else 0)
    if cur:
        batches.append("\n\n".join(cur))
    return _prioritize_batches(batches)


def _norm_space(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip()).lower()


def _norm_clause(s: str) -> str:
    return re.sub(r"\s+", "", (s or "").strip().lower())


def _same_original(a: str, b: str) -> bool:
    na, nb = _norm_space(a), _norm_space(b)
    if not na or not nb:
        return False
    if na[:60] == nb[:60]:
        return True
    if min(len(na), len(nb)) >= 20 and (na in nb or nb in na):
        return True
    return difflib.SequenceMatcher(None, na[:200], nb[:200]).ratio() >= 0.78


def _clause_sort_key(item: dict[str, str]) -> tuple:
    parts = re.split(r"(\d+)", item.get("clause_no") or "")
    return tuple(int(p) if p.isdigit() else p.lower() for p in parts)


def _merge_items(items: list[dict[str, str]]) -> list[dict[str, str]]:
    merged: list[dict[str, str]] = []
    clause_index: dict[str, list[int]] = {}
    for it in items:
        ck = _norm_clause(it["clause_no"])
        target: int | None = None
        if ck:
            for idx in clause_index.get(ck, []):
                if _same_original(merged[idx]["original"], it["original"]) or (
                    not merged[idx]["original"] and not it["original"]
                    and _norm_space(merged[idx]["point"])[:40] == _norm_space(it["point"])[:40]
                ):
                    target = idx
                    break
        else:
            for idx, m in enumerate(merged):
                if m["clause_no"] == "" and _same_original(m["original"], it["original"]):
                    target = idx
                    break
        if target is None:
            clause_index.setdefault(ck, []).append(len(merged))
            merged.append(dict(it))
        else:
            cur = merged[target]
            if len(it["original"]) > len(cur["original"]):
                cur["original"] = it["original"]
            if len(it["point"]) > len(cur["point"]):
                cur["point"] = it["point"]
    merged.sort(key=_clause_sort_key)
    return merged


def _merge_addons(addons: list[str]) -> str:
    seen: set[str] = set()
    parts: list[str] = []
    total = 0
    for text in addons:
        for raw_line in str(text or "").splitlines():
            line = re.sub(r"^\s*(?:[-*•]|\d+[.、)])\s*", "", raw_line).strip()
            if not line or any(bad in line for bad in ("manual_items", "label_items", "```", "JSON Schema")):
                continue
            pieces = [s.strip() for s in re.split(r"(?<=。)\s*", line) if s.strip()] if len(line) > 100 else [line]
            for piece in pieces:
                key = _norm_space(piece)
                if key in seen:
                    continue
                remaining = MAX_ADDON_CHARS - total - (1 if parts else 0)
                if remaining <= 20:
                    return "\n".join(parts)
                piece = piece[:remaining]
                seen.add(key)
                parts.append(piece)
                total += len(piece) + (1 if parts else 0)
    return "\n".join(parts)


def _friendly_reason(exc: Exception) -> str:
    if exc.__class__.__name__ == "LLMConfigError":
        return str(exc) or llm_bridge.NO_CONFIG_MESSAGE
    try:
        return llm_bridge.friendly_error(exc)
    except Exception:
        return str(exc) or exc.__class__.__name__


def _run_extraction(
    ordered_batches: list[tuple[int, str]],
    source_name: str,
    standard_code: str,
    progress_cb: Callable[[float, str], None] | None = None,
    cancel_event: Any = None,
) -> dict[str, Any]:
    if not ordered_batches:
        raise ExtractError("没有可提交提炼的文本批次")
    manual_raw: list[dict[str, str]] = []
    label_raw: list[dict[str, str]] = []
    addons: list[str] = []
    warnings: list[str] = []
    first_exc: Exception | None = None
    ok_count = 0
    total = len(ordered_batches)
    if progress_cb is not None:
        progress_cb(2, "已读取全部条款，正在分批规划…")
    for pos, (orig_no, body) in enumerate(ordered_batches, 1):
        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError("用户已取消提炼任务")
        m_count, l_count = len(manual_raw), len(label_raw)
        if progress_cb is not None:
            progress_cb(
                round(5 + (pos - 1) / total * 90, 2),
                f"正在分析第 {pos}/{total} 批标准条款（已识别说明书 {m_count} 条、标签 {l_count} 条）…",
            )
        user_prompt = (
            f"【标准编号】{standard_code or source_name}\n"
            f"【文档名称】{source_name}\n"
            f"【批次进度】正在处理第 {pos}/{total} 批（原始批次序号 {orig_no}，全文共 {total} 批，后续批次会另行处理，勿因非高相关而跳过要求）\n\n"
            f"【本批标准原文】\n{body}"
        )
        batch_failed = False
        stop_for_config = False
        executor = ThreadPoolExecutor(max_workers=1)
        try:
            future = executor.submit(_extract_batch, _EXTRACT_SYSTEM_PROMPT, user_prompt)
            res = _normalize_batch_dict(future.result(timeout=BATCH_LLM_TIMEOUT))
            ok_count += 1
            manual_raw.extend(res["manual_items"])
            label_raw.extend(res["label_items"])
            if res["prompt_addon"]:
                addons.append(res["prompt_addon"])
        except FuturesTimeoutError:
            batch_failed = True
            warnings.append(f"第 {pos} 批模型响应超时（>{BATCH_LLM_TIMEOUT:g}s），已跳过，可在预览中重试")
            if progress_cb is not None:
                progress_cb(round(5 + pos / total * 90, 2), f"第 {pos} 批响应超时，已跳过并继续后续批次（累计说明书 {len(manual_raw)} 条、标签 {len(label_raw)} 条）")
        except Exception as exc:  # noqa: BLE001 - 单批容错继续后续批次
            batch_failed = True
            if first_exc is None:
                first_exc = exc
            warnings.append(f"第 {pos} 批（原始序号 {orig_no}）提炼失败：{_friendly_reason(exc)[:200]}")
            if progress_cb is not None:
                progress_cb(round(5 + pos / total * 90, 2), f"第 {pos} 批提炼失败已跳过，继续后续批次")
            if exc.__class__.__name__ == "LLMConfigError":
                stop_for_config = True
        finally:
            executor.shutdown(wait=False)
        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError("用户已取消提炼任务")
        if progress_cb is not None and not batch_failed:
            progress_cb(
                round(5 + pos / total * 90, 2),
                f"已完成第 {pos}/{total} 批，累计说明书 {len(manual_raw)} 条、标签 {len(label_raw)} 条",
            )
        if stop_for_config:
            break
    manual_items = _merge_items(manual_raw)
    label_items = _merge_items(label_raw)
    if ok_count == 0 or (not manual_items and not label_items):
        if first_exc is not None:
            detail = f"AI 提炼失败：{_friendly_reason(first_exc)}"
        else:
            detail = "未能从标准原文中提炼出说明书或标签相关的有效条款，请检查文档内容或更换模型后重试"
        raise ExtractError(detail, status_code=400)
    if warnings:
        warnings.append(f"共 {total} 批，成功 {ok_count} 批，部分批次失败后已保留成功批次结果。")
    return {
        "ok": True,
        "suggested_code": standard_code,
        "source_name": source_name,
        "manual_items": manual_items,
        "label_items": label_items,
        "prompt_addon": _merge_addons(addons),
        "warnings": warnings,
    }


def extract_from_library(
    doc_id: str,
    *,
    progress_cb: Callable[[float, str], None] | None = None,
    cancel_event: Any = None,
) -> dict[str, Any]:
    doc_id = _s(doc_id)
    docs = sl_public_api.list_available_standards() or []
    doc_meta = next((d for d in docs if str(d.get("doc_id")) == doc_id), None)
    if not doc_meta:
        raise ExtractError("标准库中未找到指定文档", status_code=404)
    suggested_code = _s(doc_meta.get("standard_code")) or _s(doc_meta.get("title")) or doc_id
    source_name = _s(doc_meta.get("title")) or suggested_code
    clauses = sl_public_api.get_standard_clauses(doc_id, filter_compliance_only=False, include_notes=True) or []
    if not clauses:
        raise ExtractError("该标准暂无可提炼的解析条款，可先在标准库中完成解析，或改用上传文件提炼")
    blocks = [_format_clause_block(c) for c in clauses if isinstance(c, dict)]
    batches = _pack_blocks(blocks, BATCH_CHAR_BUDGET)
    return _run_extraction(batches, source_name, suggested_code, progress_cb=progress_cb, cancel_event=cancel_event)


def precheck_library(doc_id: str) -> None:
    """异步提炼启动前的同步预检（文档存在且已有解析条款）。"""
    doc_id = _s(doc_id)
    docs = sl_public_api.list_available_standards() or []
    if not next((d for d in docs if str(d.get("doc_id")) == doc_id), None):
        raise ExtractError("标准库中未找到指定文档", status_code=404)
    clauses = sl_public_api.get_standard_clauses(doc_id, filter_compliance_only=False, include_notes=True) or []
    if not clauses:
        raise ExtractError("该标准暂无可提炼的解析条款，可先在标准库中完成解析，或改用上传文件提炼")


def _parse_upload_segments(ext: str, tmp_path: Path, raw: bytes) -> list[tuple[str, str]]:
    if ext == ".pdf":
        if parsers.fitz is None:
            raise ExtractError("PDF 解析组件不可用，请改用 .txt 文件提炼")
        try:
            with parsers.fitz.open(str(tmp_path)) as doc:
                return [(f"=== 第 {i} 页 ===", page.get_text("text") or "") for i, page in enumerate(doc, 1)]
        except Exception as exc:
            raise ExtractError(f"PDF 解析失败：{str(exc)[:160]}") from exc
    if ext == ".docx":
        try:
            text = parsers._extract_docx_text(tmp_path)
        except Exception as exc:
            raise ExtractError(f"DOCX 解析失败：{str(exc)[:160]}") from exc
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        return [(f"[第 {i} 段]", ln) for i, ln in enumerate(lines, 1)]
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("gb18030", errors="replace")
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    return [(f"[第 {i} 行]", ln) for i, ln in enumerate(lines, 1)]


def extract_from_upload(
    filename: str,
    raw: bytes,
    *,
    progress_cb: Callable[[float, str], None] | None = None,
    cancel_event: Any = None,
) -> dict[str, Any]:
    filename = filename or "upload.txt"
    ext = Path(filename).suffix.lower()
    if ext not in SUPPORTED_EXTS:
        raise ExtractError("不支持的文件格式，仅支持 .pdf、.docx、.txt、.md 文件")
    if not raw:
        raise ExtractError("上传文件为空")
    fd, tmp_name = tempfile.mkstemp(suffix=ext)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(raw)
        segments = _parse_upload_segments(ext, Path(tmp_name), raw)
    finally:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
    if not any(txt.strip() for _, txt in segments):
        raise ExtractError("未从文件中提取到文字内容（扫描版 PDF 可能无文字层，请先 OCR 或改用标准库已解析文档）")
    batches = _pack_segments(segments)
    suggested_code = (Path(filename).stem or "上传标准")[:80]
    return _run_extraction(batches, filename, suggested_code, progress_cb=progress_cb, cancel_event=cancel_event)


def build_items_content(items: list[dict[str, str]]) -> str:
    blocks = []
    for it in items:
        clause = it["clause_no"] or "补充要求"
        blocks.append(f"【条款 {clause}】\n标准原文：{it['original']}\n核查要点：{it['point']}")
    return "\n\n".join(blocks)


def save_extracted_standards(payload: dict[str, Any]) -> dict[str, Any]:
    """纯 Python 入库服务：分别写入 manual / label 两条标准记录。"""
    payload = payload or {}
    manual_items = []
    for x in payload.get("manual_items") or []:
        it = _norm_item(x)
        if it is not None:
            manual_items.append(it)
    label_items = []
    for x in payload.get("label_items") or []:
        it = _norm_item(x)
        if it is not None:
            label_items.append(it)
    if not manual_items and not label_items:
        raise ValueError("说明书清单与标签清单至少需包含一条有效要求（original 或 point 非空）")

    code = _s(payload.get("code"))
    source_name = _s(payload.get("source_name"))
    base_name = code or source_name or "AI提炼标准"
    manual_code = _s(payload.get("manual_code")) or f"{base_name} 说明书核查清单"
    label_code = _s(payload.get("label_code")) or f"{base_name} 标签核查清单"
    prompt_addon = _s(payload.get("prompt_addon"))
    doc_id = _s(payload.get("source_library_doc_id"))
    note = f"AI 智能提炼自标准库（{source_name or base_name}）" if doc_id else f"AI 上传文件提炼（{source_name or base_name}）"
    ts = db.now()
    created: list[dict[str, Any]] = []
    for category, list_code, items in (("manual", manual_code, manual_items), ("label", label_code, label_items)):
        if not items:
            continue
        sid = db.execute(
            "INSERT INTO check_standards(code, category, content, note, source_library_doc_id, prompt_addon, created_at, updated_at) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (list_code, category, build_items_content(items), note, doc_id, prompt_addon, ts, ts),
        )
        row = db.one("SELECT * FROM check_standards WHERE id = ?", (sid,))
        if row is not None:
            created.append(row)
    return {"ok": True, "items": created}
