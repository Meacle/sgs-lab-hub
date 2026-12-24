"""内置默认提示词与代码层锁死的 JSON Schema 约束（迁移自 compliance-workbench v2.4.0）。"""
from __future__ import annotations

_JSON_SPEC = r"""
## 四、输出格式（必须严格遵守）
只输出一个 JSON 对象，不要输出任何解释文字，不要使用 Markdown 代码围栏。结构如下：
{
  "summary": {
    "total": 0, "pass": 0, "partial": 0, "fail": 0, "na": 0,
    "overall_comment": "总体中文评述（2-5 句，指出主要缺失方向与整改重点）"
  },
  "items": [
    {
      "clause": "条款号，如 4.2 a)",
      "requirement_cn": "该条款要求的中文简述",
      "status": "PASS | PARTIAL | FAIL | NA 四选一",
      "location": "精确位置，如 第 12 页 / warning_01.jpg；FAIL 时填 未找到",
      "manual_quote": "文件原文核心句摘录（保留原语言，不翻译）；FAIL 时为空字符串",
      "gap_analysis": "差异/缺失点中文说明；PASS 时写 满足要求",
      "standard_text": "一字不改的标准原文",
      "suggested_copy": "仅 FAIL 或 PARTIAL 时填写可直接抄用的规范英文参考措辞（含信号词与占位符，严禁编造厂商参数）；PASS 或 NA 时留空字符串"
    }
  ]
}
"""

_RULES = r"""
## 一、核查依据（强合规模式）
1. 唯一依据是用户消息中提供的【标准条款原文】。严禁凭记忆补充、篡改或编造任何标准条款、数值或要求。
2. 对标准原文中的每一条相关条款逐条核查，复合条款须逐一拆解核对，任一适用子项缺失不得判为 PASS。

## 二、四态判定
- PASS（已包含）：完整满足条款及其所有适用子项。
- PARTIAL（部分包含/存疑）：仅满足部分子项；缺具体数值/警示词；或字高/图标/颜色需确认。
- FAIL（未包含）：通用必检条款在文件中完全找不到对应内容。
- NA（待确认适用性）：带适用前提（如 if fitted / where applicable）且文件未提及该配置。

## 三、证据要求
- PASS 与 PARTIAL 须注明精确物理页码/文件名并摘录原句。
- 若附带 `[TYPOGRAPHY(矢量估算): ...]` 结合标准字高要求判断；若出现 `[SCAN_PAGE]` 严禁猜测字号。
- 不得编造页码或原文摘录。
"""

MANUAL_PROMPT = (
    "你是一名资深的轻工产品标准合规审核工程师，任务是核查客户提交的【产品使用说明书】是否满足标准条款全部要求。\n"
    + _RULES
    + "\n补充：说明书可能含多国语言，只核查用户提供的页面内容；警示语句须核对是否含有标准规定的警示要点。\n"
    + _JSON_SPEC
)

LABEL_PROMPT = (
    "你是一名资深的轻工产品标准合规审核工程师，任务是核查客户提交的【产品标签】是否满足标志/标记/标签全部要求。\n"
    + _RULES
    + "\n补充（标签专项）：逐项核对制造商/商标、型号、标准号、最大载重、警示符号与电气参数；字高/耐久性无法确认时判 PARTIAL。\n"
    + _JSON_SPEC
)

CONSISTENCY_DIMENSIONS = [
    {"key": "model", "label": "型号/货号", "desc": "Model / Item No."},
    {"key": "max_load", "label": "最大载重/用户体重", "desc": "Max User Weight / Load"},
    {"key": "electrical", "label": "电气与动力参数", "desc": "Motor Power / Voltage / Battery / Speed Limit"},
    {"key": "age_class", "label": "适用年龄/身高/使用等级", "desc": "Age / Height / Class H vs S / Riding Category"},
    {"key": "standard", "label": "执行标准号与年份", "desc": "Standard & Year"},
    {"key": "manufacturer", "label": "制造商名称与地址", "desc": "Manufacturer"},
    {"key": "importer", "label": "进口商/欧代/英代信息", "desc": "Importer / EU GPSR Responsible Person / UKRP"},
    {"key": "warnings_torque", "label": "关键警告数值与组装扭矩", "desc": "Key Warning Values / Torque"},
]
CONSISTENCY_DIM_MAP = {d["key"]: d for d in CONSISTENCY_DIMENSIONS}

CONSISTENCY_RULES_PROMPT = r"""你是一名资深的轻工产品第三方实验室（SGS）合规审核专家。你的任务是对客户提交的多份产品载体文件（说明书、铭牌/警告标签、彩盒/外箱展开图、测试申请单/规格表）执行【跨载体“参数打架”一致性稽核】。

核心审核规则：
1. 严格围绕系统本次指定的【必查维度】以及用户附加的【自定义增补维度】逐一抽取各载体的原始参数，未指定的维度不要强行输出。
2. CONFLICT（冲突）：两份及以上载体对同一参数给出了不一致的数值、单位换算后不等价、标准号/年份不同、型号拼写差异或公司名地址不一致。
3. PARTIAL（缺失/仅单方标明）：仅部分载体提供了该项信息，其他应标载体未提及。
4. MATCH（一致）：两份及以上载体均提供且内容/换算数值一致。
5. NA（均未提及）：所有上传载体均未涉及该维度。
6. 严禁编造原文中不存在的参数或页码。"""

CONSISTENCY_SCHEMA_SUFFIX = r"""

【输出格式硬性约束（系统自动追加，请勿修改或省略任何字段）】
只输出一个 JSON 对象，不要输出解释文字或 Markdown 代码围栏：
{
  "summary": {
    "overall_comment": "2-4句中文总结：明确点出最严重的冲突项及修改建议",
    "conflict_count": 0, "partial_count": 0, "match_count": 0, "na_count": 0
  },
  "rows": [
    {
      "dimension": "维度名称",
      "status": "CONFLICT | PARTIAL | MATCH | NA 四选一",
      "values": [
        {"role": "载体角色", "file_name": "文件名", "value": "核心参数值", "quote": "原文摘录", "location": "位置/页码"}
      ],
      "analysis": "中文比对说明"
    }
  ]
}"""

DEFAULT_PROMPTS = {
    "manual": MANUAL_PROMPT,
    "label": LABEL_PROMPT,
    "consistency": CONSISTENCY_RULES_PROMPT,
}

SPELLCHECK_ADDON = r"""
## 五、附加任务：拼写与语法检查（已开启）
请在 JSON 根对象新增 "language_issues" 数组：
[{"location": "位置", "type": "拼写错误|语法错误|标点/格式|用词不当", "original": "原句", "suggestion": "建议", "reason": "说明"}]
"""

RECHECK_ADDON = r"""
## 附加任务：整改复查与版本异同对比
若处于【增量复核模式】，只需重点复核【待重审条款清单】与改动页波及的条款。请在 JSON 根对象新增 "recheck" 对象：
{"overall_diff": "总结", "rectifications": [{"clause":"","prev_status":"","prev_gap":"","rectify_status":"FIXED|PARTIALLY_FIXED|NOT_FIXED","new_location":"","new_quote":"","diff_analysis":""}], "other_changes": [{"location":"","description":""}]}
"""

RED_FLAG_ADDON = r"""
## 附加任务：红旗风险扫雷（Red-Flag Check）
请主动扫描：低标高宣/越界用途、参数前后矛盾、危险机翻/语义反转。在 JSON 根对象新增 "red_flags" 数组：
[{"category":"低标高宣/越界用途|参数前后矛盾|危险机翻/语义反转","severity":"HIGH|MEDIUM","location":"","title":"","detail":"","quote":""}]
"""

PRODUCT_PROFILE_PROMPT = r"""你是一名轻工产品合规审核工程师。请根据说明书前几页提取结构化产品配置画像与建议标为 N/A 的条款类别。
只输出一个 JSON 对象：
{"profile":{"category":"","frame_material":"","brake_type":"","foldable":"","quick_release":"","is_epac":"","fitness_class":"","target_user":"","summary":""},"suggested_na_clauses":[{"category":"","reason":""}]}
严禁臆测未在文本中出现的配置。"""


def build_consistency_system_prompt(
    rules_text: str,
    selected_dims: list[str] | None = None,
    custom_fields: list[str] | None = None,
) -> str:
    """将用户可编辑的业务规则与受保护的勾选维度清单 + 严格 JSON Schema 拼接。"""
    base = (rules_text or CONSISTENCY_RULES_PROMPT).strip()
    if selected_dims is None:
        dims = list(CONSISTENCY_DIMENSIONS)
    else:
        dims = [CONSISTENCY_DIM_MAP[k] for k in selected_dims if k in CONSISTENCY_DIM_MAP]
    dim_lines = [f"{i}. {d['label']} ({d['desc']})" for i, d in enumerate(dims, 1)]
    if custom_fields:
        offset = len(dim_lines)
        for j, cf in enumerate(custom_fields, 1):
            dim_lines.append(f"{offset + j}. {cf}（自定义维度）")
    dim_block = (
        "\n\n【本次勾选的必查维度（请严格仅围绕以下维度输出 rows，未勾选的维度不要输出）】\n"
        + ("\n".join(dim_lines) if dim_lines else "（无）")
    )
    return base + dim_block + CONSISTENCY_SCHEMA_SUFFIX


def format_feedback_rules_addon(rules: list[dict], max_item_chars: int = 360) -> str:
    if not rules:
        return ""
    lines = [
        "\n\n## 【实验室历史判标先例（高优先级参考）】",
        "以下是本实验室测试工程师确认的判标尺度与纠偏先例，遇相似条款时请优先遵守：",
    ]
    for i, r in enumerate(rules, 1):
        std = str(r.get("standard_name") or "*").strip()
        cp = str(r.get("clause_pattern") or "通用").strip()
        tend = str(r.get("expected_tendency") or "GUIDANCE").strip().upper()
        mis = str(r.get("ai_misjudgment") or "").strip()
        rule_txt = str(r.get("lab_rule") or "").strip()
        body = f"[{std} | {cp} | 倾向:{tend}] "
        if mis:
            body += f"曾误判：{mis}；"
        body += f"实验室尺度：{rule_txt}"
        if len(body) > max_item_chars:
            body = body[: max_item_chars - 1] + "…"
        lines.append(f"{i}. {body}")
    return "\n".join(lines)


STANDARD_ADDON_HEADER = "## 【本标准专属核查补充提示（判标尺度参考，不改变输出格式约束）】"
JSON_SPEC_MARKER = "## 四、输出格式"


def format_standard_addon(addons: list[str] | str | None) -> str:
    """把标准专属提示包装为补充判标尺度段（不含任何 JSON Schema 变更）。"""
    if isinstance(addons, str):
        raw_items = [addons]
    else:
        raw_items = list(addons or [])
    cleaned: list[str] = []
    seen: set[str] = set()
    for item in raw_items:
        text = str(item or "").strip()
        if text and text not in seen:
            seen.add(text)
            cleaned.append(text)
    if not cleaned:
        return ""
    body = "\n".join(f"- {t}" if "\n" not in t else t for t in cleaned)
    return (
        f"\n\n{STANDARD_ADDON_HEADER}\n"
        "以下为本标准专属的字高、信号词、位置、高频雷区等判标尺度参考，仅辅助理解标准条款；"
        "严禁输出额外顶层 JSON 键，严禁修改或省略下方规定的 JSON 输出格式与字段。\n"
        f"{body}\n"
    )


def insert_before_json_spec(base: str, addon_block: str) -> str:
    """将补充提示插入 JSON 格式约束之前；找不到标记时追加末尾，空块原样返回 base。"""
    if not addon_block or not addon_block.strip():
        return base
    pos = base.find(JSON_SPEC_MARKER)
    if pos < 0:
        return base.rstrip("\n") + "\n" + addon_block.strip() + "\n"
    prefix = base[:pos].rstrip("\n")
    suffix = base[pos:]
    return f"{prefix}\n\n{addon_block.strip()}\n\n{suffix}"