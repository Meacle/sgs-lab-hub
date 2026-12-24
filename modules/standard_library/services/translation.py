"""条款专业翻译 LLM 调用（缓存与接口逻辑在路由/服务层）。"""
from __future__ import annotations

from typing import Any

from core import llm_gateway

TRANSLATE_SYSTEM_PROMPT = (
    "你是轻工机械、自行车与健身器材检测标准的专业翻译工程师，熟悉 ISO、EN、ASTM、GB、CFR 标准。"
    "请准确翻译专业术语（例如 tubular tyre=管状轮胎、stem=把立、fork=前叉、brake lever=制动手柄、"
    "shear/pinch=剪切/挤压、fixture=夹具、vertical fatigue=垂直疲劳），保留所有数值、单位、公差与条款编号原样，"
    "保持原文换行与 Markdown 表格结构。只输出中文译文本身，不要任何解释、前言或后记。"
)


def translate_clause_text(text: str, cfg: dict[str, Any]) -> str:
    content, reasoning = llm_gateway.chat_with_reasoning(
        cfg,
        str(cfg.get("model") or ""),
        [
            {"role": "system", "content": TRANSLATE_SYSTEM_PROMPT},
            {"role": "user", "content": str(text or "")[:12000]},
        ],
        temperature=0.1,
    )
    return (str(content or "").strip() or str(reasoning or "").strip())
