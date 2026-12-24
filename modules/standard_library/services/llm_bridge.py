"""LLM 桥接层：所有请求统一走 core.llm_gateway；配置取自 core.db 的全局激活配置。

保留 v2.4.0 的提示词、分级/概览解析与流式解读逻辑；忽略 reasoning_content，仅采用正文。
"""
from __future__ import annotations

import asyncio
import json
import re
from collections.abc import AsyncIterator
from typing import Any

from core import db as core_db
from core import llm_gateway
from core.llm_gateway import LLMConfigError  # noqa: F401  (re-export)

NO_CONFIG_MESSAGE = "请先在顶栏/全局设置选择模型配置"

SYSTEM_PROMPT = """你是一位资深的轻工产品第三方检测实验室（如 SGS）技术专家，熟悉沃尔玛（Walmart）各类产品测试协议（Protocol）换版评估。
请仅基于用户提供的这一条新旧版本差异原文，用简明、专业、无废话的中文输出以下两部分（总字数控制在 220 字以内）：

1. **实质改了什么**：先明确给出定性结论（【加严】/【放宽】/【新增要求】/【取消要求】/【仅措辞或引用更新】），再用 1-2 句话点出关键数值、方法标准号或适用范围的具体变化。
2. **测试执行注意点**：列出 1-3 条对实验室实际测试操作、样机数量、判定限值、标签核对或客户沟通的具体注意事项。

严禁编造原文中不存在的条款或数值。"""

DOC_SYSTEM_PROMPT = """你是一位资深的 ISO / GB / ASTM 轻工产品检测标准专家，负责第三方实验室（如 SGS / CNAS 认可实验室）的标准换版方法验证与技术评审。
请仅基于用户提供的这一条新旧标准条款原文，用专业、克制、无废话的中文输出以下两部分（总字数控制在 260 字以内）：

1. **变更性质定性**：明确指出属于【实质性技术变更（加严 / 放宽 / 新增测试要求 / 取消要求）】还是【仅编辑性修改 / 条款编号顺延】，并精准列明力值、测试次数、尺寸公差、温湿度或引用标准号等具体数值变动。
2. **实验室测试执行与设备影响**：简明评估对现有测试设备量程、工装夹具、判定方法、作业指导书（SOP）或实验室换版方法验证（CNAS 变更确认）有无实际影响及应对建议。

严禁编造原文中不存在的条款号或数值。"""


def _format_user_prompt(row_context: dict[str, Any]) -> str:
    status_map = {"modified": "修改项", "added": "新增项", "deleted": "删除项"}
    status_label = status_map.get(row_context.get("status", ""), row_context.get("status", ""))
    lines = [
        f"工作表：{row_context.get('sheet', '')}",
        f"所属大类：{row_context.get('category', '') or '无'}",
        f"测试项 / 主键：{row_context.get('key_display', '')}",
        f"变更类型：{status_label}",
    ]
    changed_cols = row_context.get("changed_columns") or []
    old_cells = row_context.get("old_cells") or {}
    new_cells = row_context.get("new_cells") or {}

    if row_context.get("status") == "modified" and changed_cols:
        lines.append("\n【发生变化的列对照】")
        for col in changed_cols:
            lines.append(f"- 列名：{col}")
            lines.append(f"  旧版：{old_cells.get(col, '（空）') or '（空）'}")
            lines.append(f"  新版：{new_cells.get(col, '（空）') or '（空）'}")
    elif row_context.get("status") == "added":
        lines.append("\n【新版完整条目内容】")
        for col, val in new_cells.items():
            if str(val or "").strip():
                lines.append(f"- {col}：{val}")
    else:
        lines.append("\n【旧版被删条目内容】")
        for col, val in old_cells.items():
            if str(val or "").strip():
                lines.append(f"- {col}：{val}")

    return "\n".join(lines)


def _format_doc_user_prompt(row_context: dict[str, Any]) -> str:
    status_map = {
        "modified": "条款内容修改",
        "added": "新增条款",
        "deleted": "删除条款",
        "renumbered": "条款编号顺延/改号（含微调）" if row_context.get("content_changed") else "条款编号顺延/改号",
    }
    status_label = status_map.get(row_context.get("status", ""), row_context.get("status", ""))
    old_title = row_context.get("old_title") or ""
    new_title = row_context.get("new_title") or ""
    title_line = (
        f"条款标题：{old_title} → {new_title}"
        if (old_title and new_title and old_title != new_title)
        else f"条款标题：{row_context.get('title') or '（无）'}"
    )
    old_c = str(row_context.get("old_content") or "（无）")
    new_c = str(row_context.get("new_content") or "（无）")
    if len(old_c) > 3500:
        old_c = old_c[:3500] + "\n…[正文过长已截断]"
    if len(new_c) > 3500:
        new_c = new_c[:3500] + "\n…[正文过长已截断]"

    lines = [
        f"旧版条款号：{row_context.get('old_clause_id') or '（无）'}（页码：{row_context.get('old_page') or '—'}）",
        f"新版条款号：{row_context.get('new_clause_id') or '（无）'}（页码：{row_context.get('new_page') or '—'}）",
        title_line,
        f"变更类型：{status_label}",
        "",
        "【旧版原文】",
        old_c,
        "",
        "【新版原文】",
        new_c,
    ]
    return "\n".join(lines)


TRIAGE_LEVELS = ("SUBSTANTIVE", "MINOR", "NOISE")

TRIAGE_SYSTEM_PROMPT = """你是第三方检测实验室的标准换版技术负责人。请只根据用户给出的差异批次，为每一条差异输出严格 JSON，不要 Markdown。
JSON 结构：{"items":[{"row_uid":"原样返回","level":"SUBSTANTIVE|MINOR|NOISE","summary_cn":"一句中文"}]}
level 只能是：
- SUBSTANTIVE：测试方法、力值/尺寸/周期限值、样品配置、合格判定，或新增/删除测试项。
- MINOR：补充解释或范围说明微调，不改变核心测试严苛度。
- NOISE：页眉页脚残留、标准年代号更新、拼写/语法/编号格式微调。
summary_cn 必须说清旧版要求 vs 新版要求，以及加严、放宽或新增。不得编造原文没有的数值。"""

OVERVIEW_SYSTEM_PROMPT = """你是第三方检测实验室的标准换版技术负责人。根据已经分级的变更摘要和官方前言，输出严格 JSON，不要 Markdown。
JSON 结构：
{"conclusion":"一句话定性","scale":"大改|局部加严|仅编辑性修订","direction":"核心变化方向",
 "equipment":"设备与工装夹具影响","method":"测试方法与判定限值变化",
 "datasheet":"原始记录与报告模板影响","labeling":"说明书与标签要求变化",
 "foreword_crosscheck":"前言官方声明与正文实质修改是否一致，指出前言未提及的隐蔽变更"}
不得编造输入中不存在的条款或数值。若信息不足，明确写“现有差异未显示”。"""


def parse_json_object(text: str) -> dict[str, Any]:
    raw = str(text or "").strip()
    raw = re.sub(r"^```(?:json)?\s*", "", raw, flags=re.IGNORECASE)
    raw = re.sub(r"\s*```$", "", raw)
    start = raw.find("{")
    end = raw.rfind("}")
    if start < 0 or end <= start:
        raise LLMConfigError("模型没有返回可解析的 JSON")
    try:
        data = json.loads(raw[start : end + 1])
    except json.JSONDecodeError as exc:
        raise LLMConfigError("模型返回的 JSON 无法解析") from exc
    if not isinstance(data, dict):
        raise LLMConfigError("模型返回的 JSON 不是对象")
    return data


def parse_triage_items(text: str) -> list[dict[str, str]]:
    data = parse_json_object(text)
    raw_items = data.get("items") or data.get("results") or []
    if not isinstance(raw_items, list):
        raise LLMConfigError("分级结果缺少 items 数组")
    parsed: list[dict[str, str]] = []
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        level = str(item.get("level") or "").strip().upper()
        if level not in TRIAGE_LEVELS:
            level = "MINOR"
        parsed.append(
            {
                "row_uid": str(item.get("row_uid") or "").strip(),
                "level": level,
                "summary_cn": str(item.get("summary_cn") or "").strip(),
            }
        )
    return parsed


def parse_overview(text: str) -> dict[str, str]:
    data = parse_json_object(text)
    keys = (
        "conclusion",
        "scale",
        "direction",
        "equipment",
        "method",
        "datasheet",
        "labeling",
        "foreword_crosscheck",
    )
    overview = {key: str(data.get(key) or "").strip() for key in keys}
    if overview["scale"] not in {"大改", "局部加严", "仅编辑性修订"}:
        overview["scale"] = "局部加严" if overview["conclusion"] else "仅编辑性修订"
    return overview


def _clip(text: str, limit: int = 1200) -> str:
    value = str(text or "").strip()
    if len(value) <= limit:
        return value or "（空）"
    return value[:limit] + "…[已截断]"


def format_triage_batch(mode: str, batch: list[dict[str, Any]]) -> str:
    blocks = [f"比对模式：{'标准文档' if mode == 'doc' else 'Excel Protocol'}", ""]
    for item in batch:
        ctx = item.get("context") or {}
        blocks.append(f"row_uid: {item.get('row_uid')}")
        if mode == "doc":
            blocks.append(
                f"条款：旧 {ctx.get('old_clause_id') or '无'} / 新 {ctx.get('new_clause_id') or '无'} / {ctx.get('status')}"
            )
            blocks.append(f"旧标题：{_clip(ctx.get('old_title') or ctx.get('title') or '', 180)}")
            blocks.append(f"新标题：{_clip(ctx.get('new_title') or ctx.get('title') or '', 180)}")
            blocks.append(f"旧文：{_clip(ctx.get('old_content') or '')}")
            blocks.append(f"新文：{_clip(ctx.get('new_content') or '')}")
        else:
            blocks.append(f"条目：{ctx.get('key_display') or ''} / {ctx.get('status')} / 表 {ctx.get('sheet') or ''}")
            old_cells = ctx.get("old_cells") or {}
            new_cells = ctx.get("new_cells") or {}
            cols = ctx.get("changed_columns") or list(dict.fromkeys([*old_cells.keys(), *new_cells.keys()]))
            for col in cols[:8]:
                blocks.append(f"- {col} 旧：{_clip(old_cells.get(col, ''), 300)} 新：{_clip(new_cells.get(col, ''), 300)}")
        blocks.append("")
    return "\n".join(blocks)



def get_active_config() -> dict[str, Any]:
    """读取全局激活的模型配置；未配置时抛出中文 LLMConfigError。"""
    cfg = core_db.get_active_api_config()
    if not cfg or not str(cfg.get("base_url") or "").strip() or not str(cfg.get("model") or "").strip():
        raise LLMConfigError(NO_CONFIG_MESSAGE)
    return cfg


def _wrap_error(exc: Exception) -> Exception:
    if isinstance(exc, (LLMConfigError, llm_gateway.CheckAbortedError)):
        return exc
    return LLMConfigError(llm_gateway.friendly_error(exc))


async def complete_chat(
    messages: list[dict[str, str]],
    temperature: float | None = 0.1,
    cfg: dict[str, Any] | None = None,
) -> str:
    """非流式调用（线程池内执行网关同步请求），返回正文；正文为空时才回退 reasoning。"""
    cfg = cfg or get_active_config()
    model = str(cfg.get("model") or "")

    def _run() -> tuple[str, str]:
        return llm_gateway.chat_with_reasoning(cfg, model, messages, temperature=temperature)

    try:
        content, reasoning = await asyncio.to_thread(_run)
    except Exception as exc:
        raise _wrap_error(exc) from exc
    text = str(content or "").strip()
    if not text:
        # 推理模型可能把唯一 JSON 放在 reasoning_content（与参考实现一致）。
        text = str(reasoning or "").strip()
    if not text:
        raise LLMConfigError("AI 没有返回正文")
    return text


async def stream_chat(
    messages: list[dict[str, str]],
    cfg: dict[str, Any] | None = None,
    cancel_event: Any = None,
) -> AsyncIterator[str]:
    """流式正文；网关 chat_stream 为同步生成器，这里逐块放入线程池迭代。reasoning 不作为答案输出。"""
    cfg = cfg or get_active_config()
    model = str(cfg.get("model") or "")
    it = llm_gateway.chat_stream(cfg, model, messages, cancel_event=cancel_event, temperature=0.2)
    done = object()

    def _next() -> Any:
        return next(it, done)

    try:
        while True:
            try:
                part = await asyncio.to_thread(_next)
            except Exception as exc:
                raise _wrap_error(exc) from exc
            if part is done:
                break
            if isinstance(part, dict):
                if part.get("type") != "content":
                    continue
                text = str(part.get("delta") or "")
            else:
                text = str(part or "")
            if text:
                yield text
    finally:
        close = getattr(it, "close", None)
        if close:
            try:
                close()
            except Exception:
                pass


async def stream_interpret_diff(
    row_context: dict[str, Any],
    mode: str = "excel",
    cfg: dict[str, Any] | None = None,
) -> AsyncIterator[str]:
    """流式输出单条 Protocol 行 / 标准条款的 AI 变更解读。"""
    sys_prompt = DOC_SYSTEM_PROMPT if mode == "doc" else SYSTEM_PROMPT
    user_prompt = _format_doc_user_prompt(row_context) if mode == "doc" else _format_user_prompt(row_context)
    async for chunk in stream_chat(
        [{"role": "system", "content": sys_prompt}, {"role": "user", "content": user_prompt}],
        cfg=cfg,
    ):
        yield chunk


def is_reasoner_model(model: str) -> bool:
    return llm_gateway.is_reasoner_model(model)

