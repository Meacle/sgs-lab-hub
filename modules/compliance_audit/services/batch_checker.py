"""合规核查后台分批执行、增量复核锁定（PASS 继承）、中止与断点重试。"""
from __future__ import annotations

import json
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
from typing import Any

from core import db as core_db
from core import file_vault
from core.sse_runner import runner as core_sse_runner
from modules.compliance_audit import db
from modules.compliance_audit.services import llm_bridge, parsers, prompts


BATCH_CHECK_TIMEOUT = 150.0


def _clause_key(clause: str) -> str:
    import re

    return re.sub(r"\s+", " ", str(clause or "").strip()).lower()


def compute_incremental_locks(
    prev_result: dict[str, Any] | None,
    changed_pages: list[int],
    unlocked_clauses: list[str] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """增量复核锁定策略：未波及到改动页且上轮为 PASS 的条款自动锁定继承。"""
    if not prev_result or not isinstance(prev_result.get("items"), list):
        return [], []
    changed_set = set(changed_pages)
    unlocked_set = {_clause_key(c) for c in (unlocked_clauses or [])}
    locked: list[dict[str, Any]] = []
    to_recheck: list[dict[str, Any]] = []
    for it in prev_result["items"]:
        if not isinstance(it, dict):
            continue
        status = str(it.get("status") or "").upper()
        key = _clause_key(it.get("clause"))
        ev_pages = llm_bridge.extract_evidence_pages(str(it.get("location") or ""))
        impacted = bool(ev_pages and changed_set.intersection(ev_pages))
        if status == "PASS" and not impacted and key not in unlocked_set:
            locked.append({**it, "_locked": True, "_lock_reason": "未改动页自动继承 PASS"})
        else:
            to_recheck.append(it)
    return locked, to_recheck


def _collect_prompt_addons(
    standard_name: str = "",
    standard_id: Any = None,
    standard_ids: list[Any] | None = None,
) -> list[str]:
    """按选中的 standard_ids/standard_id 优先、standard_name/code 兜底收集非空 prompt_addon。"""
    addons: list[str] = []
    seen: set[str] = set()

    def _push(rows: list[dict[str, Any]]) -> None:
        for r in rows:
            txt = str(r.get("prompt_addon") or "").strip()
            if txt and txt not in seen:
                seen.add(txt)
                addons.append(txt)

    raw_ids = list(standard_ids or [])
    if standard_id is not None:
        raw_ids.append(standard_id)
    ids: list[int] = []
    for i in raw_ids:
        try:
            n = int(i)
            if n > 0 and n not in ids:
                ids.append(n)
        except (TypeError, ValueError):
            continue
    if ids:
        ph = ",".join("?" for _ in ids)
        _push(db.query(f"SELECT id, prompt_addon FROM check_standards WHERE id IN ({ph}) ORDER BY id", tuple(ids)))
    if not addons and (standard_name or "").strip():
        name = standard_name.strip()
        _push(db.query("SELECT id, prompt_addon FROM check_standards WHERE code = ? ORDER BY id", (name,)))
        if not addons:
            _push(db.query("SELECT id, prompt_addon FROM check_standards WHERE code LIKE ? ORDER BY id LIMIT 10", (f"%{name}%",)))
    return addons


def build_system_prompt(
    category: str,
    standard_name: str,
    spellcheck: bool = False,
    is_recheck: bool = False,
    red_flag_check: bool = False,
    prompt_addons: list[str] | None = None,
) -> tuple[str, list[int]]:
    base = db.get_prompt("label" if category == "label" else "manual")
    rules = db.match_feedback_rules(standard_name, category)
    if rules:
        base += prompts.format_feedback_rules_addon(rules)
    if spellcheck:
        base += prompts.SPELLCHECK_ADDON
    if is_recheck:
        base += prompts.RECHECK_ADDON
    if red_flag_check:
        base += prompts.RED_FLAG_ADDON
    addons = list(prompt_addons) if prompt_addons is not None else _collect_prompt_addons(standard_name=standard_name)
    addon_block = prompts.format_standard_addon(addons)
    if addon_block:
        base = prompts.insert_before_json_spec(base, addon_block)
    return base, [int(r["id"]) for r in rules if r.get("id")]


def _persist_run(
    payload: dict[str, Any],
    result: dict[str, Any],
    raw: str,
    reasoning: str,
    duration: float,
    pages: list[dict[str, Any]],
    cfg: dict[str, Any],
) -> int:
    order_no = str(payload.get("order_no") or "").strip()
    project = str(payload.get("project") or "").strip()
    if order_no:
        core_db.upsert_order({"order_no": order_no, "product_name": project or order_no})

    summary = result.get("summary") or {}
    parent_id = payload.get("parent_id")
    round_no = 1
    if parent_id:
        parent = db.one("SELECT round FROM audit_runs WHERE id = ?", (int(parent_id),))
        round_no = int((parent or {}).get("round") or 1) + 1

    run_id = db.execute(
        """
        INSERT INTO audit_runs(
            order_no, round, parent_id, project, category, standard_id, standard_ids,
            standard_name, standard_content, files, file_refs, page_ranges, mode,
            model, config_name, result, raw, reasoning,
            fail_count, partial_count, pass_count, total, duration, created_at
        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            order_no,
            round_no,
            int(parent_id) if parent_id else None,
            project,
            str(payload.get("category") or "manual"),
            payload.get("standard_id"),
            json.dumps(payload.get("standard_ids") or [], ensure_ascii=False),
            str(payload.get("standard_name") or ""),
            str(payload.get("standard_content") or ""),
            json.dumps([p.get("file_name") for p in pages[:1] or []], ensure_ascii=False),
            json.dumps(payload.get("file_refs") or [], ensure_ascii=False),
            str(payload.get("page_ranges") or ""),
            str(payload.get("mode") or "text"),
            str(cfg.get("model") or ""),
            str(cfg.get("name") or ""),
            json.dumps(result, ensure_ascii=False),
            raw[:200000],
            reasoning[:60000],
            int(summary.get("fail") or 0),
            int(summary.get("partial") or 0),
            int(summary.get("pass") or 0),
            int(summary.get("total") or 0),
            round(duration, 2),
            db.now(),
        ),
    )
    if pages:
        db.save_doc_pages(run_id, pages)
    return run_id


def run_check_sync(payload: dict[str, Any], cfg: dict[str, Any], emit=None, cancel_event: threading.Event | None = None) -> dict[str, Any]:
    """同步执行单次/分批核查（供 /check 与 SSE 后台线程共用）。"""
    t0 = time.perf_counter()
    category = str(payload.get("category") or "manual")
    std_name = str(payload.get("standard_name") or "自定义标准")
    std_content = str(payload.get("standard_content") or "")
    file_refs = payload.get("file_refs") or []
    spellcheck = bool(payload.get("spellcheck"))
    red_flag_check = bool(payload.get("red_flag_check"))
    parent_id = payload.get("parent_id")
    is_recheck = bool(parent_id)
    incremental = bool(payload.get("incremental", True)) and is_recheck

    pages = parsers.extract_pages_for_files(file_refs, include_typography=True)
    if not pages and not str(payload.get("manual_text") or "").strip():
        raise ValueError("未提取到可核查的文档内容，请先上传说明书或标签文件")

    locked_items: list[dict[str, Any]] = []
    recheck_hint = ""
    if is_recheck and parent_id:
        prev = db.one("SELECT result FROM audit_runs WHERE id = ?", (int(parent_id),))
        prev_result = json.loads(prev["result"]) if prev and prev.get("result") else {}
        prev_pages = db.get_doc_pages(int(parent_id))
        diff_info = parsers.diff_pages(prev_pages, pages)
        if incremental and prev_result:
            locked_items, pending_items = compute_incremental_locks(
                prev_result, diff_info["changed_pages"], payload.get("unlocked_clauses") or []
            )
            recheck_hint = f"\n\n【增量复核模式】已锁定继承 {len(locked_items)} 条未改动 PASS 条款；变动页：{diff_info['changed_pages']}。待重审条款：{[x.get('clause') for x in pending_items]}"
        else:
            recheck_hint = f"\n\n【全量复查模式】上轮变动页：{diff_info['changed_pages']}"

    sys_prompt, rule_ids = build_system_prompt(
        category, std_name, spellcheck, is_recheck, red_flag_check,
        prompt_addons=_collect_prompt_addons(std_name, payload.get("standard_id"), payload.get("standard_ids")),
    )
    batches = parsers.slice_page_batches(pages, batch_size=5, overlap=1) if pages else [[]]
    batch_results: list[dict[str, Any]] = []
    all_raw: list[str] = []
    all_reasoning: list[str] = []

    batch_warnings: list[str] = []
    total_batches = max(1, len(batches))
    for idx, batch in enumerate(batches, 1):
        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError("用户已中止核查任务")
        if emit:
            emit(round((idx - 1) / total_batches * 90, 1), f"正在核查第 {idx}/{len(batches)} 批...", {"batch": idx, "total": len(batches)})
        doc_text = "\n\n".join(f"=== 第 {p['page_no']} 页 ({p['file_name']}) ===\n{p['text']}" for p in batch)
        if not doc_text:
            doc_text = str(payload.get("manual_text") or "")
        user_msg = f"【标准条款原文】\n{std_content}{recheck_hint}\n\n【待核查文件内容】\n{doc_text}"
        messages = [{"role": "system", "content": sys_prompt}, {"role": "user", "content": user_msg}]
        model = str(cfg.get("model") or "")
        executor = ThreadPoolExecutor(max_workers=1)
        try:
            future = executor.submit(llm_bridge.chat_with_reasoning, cfg, model, messages)
            content, reasoning = future.result(timeout=BATCH_CHECK_TIMEOUT)
        except FuturesTimeoutError:
            msg = f"第 {idx}/{len(batches)} 批模型超时（>{BATCH_CHECK_TIMEOUT:g}s），已跳过该批并继续后续批次（可在结果中重审）"
            batch_warnings.append(msg)
            all_raw.append(f"[{msg}]")
            if emit:
                emit(round(idx / total_batches * 90, 1), msg, {"batch": idx, "total": len(batches), "done_batches": idx})
            continue
        finally:
            executor.shutdown(wait=False)
        all_raw.append(content)
        if reasoning:
            all_reasoning.append(reasoning)
        parsed = llm_bridge.extract_json(content)
        if parsed:
            batch_results.append(parsed)
        if emit:
            emit(
                round(idx / total_batches * 90, 1),
                f"已完成第 {idx}/{len(batches)} 批核查，累计命中条款 {len(batch_results)} 组",
                {"batch": idx, "total": len(batches), "done_batches": idx},
            )

    if emit:
        emit(95, "正在合并核查结果并生成报告…")
    merged = llm_bridge.merge_batch_results(batch_results, spellcheck=spellcheck, is_recheck=is_recheck, red_flag_check=red_flag_check)
    if not merged:
        merged = {"summary": {"total": 0, "pass": 0, "partial": 0, "fail": 0, "na": 0, "overall_comment": "模型未返回可解析 JSON，请查看原始输出。"}, "items": []}
    if batch_warnings:
        merged.setdefault("warnings", []).extend(batch_warnings)

    if locked_items:
        existing_keys = {_clause_key(it.get("clause")) for it in merged["items"]}
        for lk in locked_items:
            if _clause_key(lk.get("clause")) not in existing_keys:
                merged["items"].append(lk)
        items = merged["items"]
        merged["summary"].update({
            "total": len(items),
            "pass": sum(1 for x in items if x.get("status") == "PASS"),
            "partial": sum(1 for x in items if x.get("status") == "PARTIAL"),
            "fail": sum(1 for x in items if x.get("status") == "FAIL"),
            "na": sum(1 for x in items if x.get("status") == "NA"),
            "locked_pass_count": len(locked_items),
        })

    if rule_ids:
        db.increment_feedback_hits(rule_ids)

    try:
        from core import llm_gateway
        for _fn_name in ("recent_notices", "drain_notices"):
            _fn = getattr(llm_gateway, _fn_name, None)
            if callable(_fn):
                _notices = _fn() or []
                if _notices:
                    merged["notices"] = [str(n) for n in _notices]
                break
    except Exception:
        pass
    duration = time.perf_counter() - t0
    run_id = _persist_run(payload, merged, "\n\n".join(all_raw), "\n\n".join(all_reasoning), duration, pages, cfg)
    return {"id": run_id, "result": merged, "duration": round(duration, 2), "locked_pass_count": len(locked_items)}


def start_stream_check(payload: dict[str, Any], cfg: dict[str, Any]):
    """复用 core.sse_runner 启动异步核查任务。"""
    def _worker(emit, cancel_event):
        return run_check_sync(payload, cfg, emit=emit, cancel_event=cancel_event)

    return core_sse_runner.start_task(
        title=f"说明书核查: {payload.get('standard_name') or '标准'}",
        worker_fn=_worker,
        timeout_sec=3600.0,
        max_retries=0,
        module="compliance_audit",
        order_no=str(payload.get("order_no") or "").strip(),
        meta={"subTab": "manual"},
    )
