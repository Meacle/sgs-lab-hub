# compliance_audit（说明书与合规核查）

## 职责
迁自 `compliance-workbench` (`v2.4.0`)：提供说明书/标签合规核查、增量复核锁定（PASS 继承）、跨载体一致性稽核（可选维度 + `text_only` 防呆）、实验室判标先例库、三类提示词管理、以及直连 `standard_library` 一键同步条款。

## 边界与底座复用
- 独占数据库：`data/compliance.db`（`check_standards`、`audit_prompts`、`audit_runs`、`consistency_audits`、`feedback_rules`、`doc_pages`、`chat_messages`；无 `visual_audits`、`orders`、`api_configs`、`files`）。
- 跨模块调用：仅通过 `modules.standard_library.public_api` 的 `list_available_standards()` 与 `get_standard_clauses()` 同步条款。
- 共享底座：LLM 走 `core/llm_gateway.py`，异步流走 `core/sse_runner.py`，文件/PDF 渲染/电子物理卡尺走 `core/file_vault.py`，单号建档走 `core/db.py`。

## 对外契约
- 路由前缀：`/api/compliance`
- `public_api.py`：
  - `get_order_summary(order_no: str) -> dict`
  - `get_compliance_verdict_for_report(order_no: str) -> dict`
  - `save_extracted_standards(payload: dict[str, Any]) -> dict`：纯 Python 入库契约（无需 HTTP Request），将 AI 提炼结果分别写入 `category='manual'` 与 `'label'` 记录，成功返回 `{"ok": True, "items": [...]}`，参数无效/异常返回 `{"ok": False, "error": "..."}`。
- 新增标准提炼路由（均在 `/api/compliance` 前缀下）：
  - `POST /standards/extract-from-library`：入参 `{"doc_id": "..."}`；读取标准库全部解析条款（`filter_compliance_only=False`，含 `[实验室批注]` 标注的批注），按 ~12000 字符预算全量分批、高相关批次优先但全部跑完；返回 `{ok, suggested_code, source_name, manual_items, label_items, prompt_addon, warnings}`。
  - `POST /standards/extract-upload`：multipart `file`（支持 `.pdf/.docx/.txt/.md`），完整页/段解析并按 ~11000 字符预算分批提炼，契约同上。
  - `POST /standards/save-extracted`：入参 `{code, manual_code, label_code, prompt_addon, source_library_doc_id, source_name, manual_items, label_items}`；`manual_items`/`label_items` 非空分别建一条对应 category 的标准（code 默认 `{code} 说明书核查清单` / `{code} 标签核查清单`，也支持自定义），`content` 仅含 `【条款 ...】标准原文 / 核查要点` 正文，`prompt_addon` 单独存列不混入正文。
  - `POST /standards/extract-from-library-async`、`POST /standards/extract-upload-async`：异步提炼版本（同步预检模型配置/文档/扩展名后由 `core.sse_runner` 后台执行），返回 `{"ok": true, "task_id"}`；单批 LLM 超时默认 90s 跳过并记入 `warnings`，结果额外带 `source_library_doc_id`（上传提炼为 `""`）。
  - `GET /standards/extract-tasks/{task_id}`：查询异步提炼任务快照（也可用通用 `GET /api/core/tasks/{task_id}` 轮询进度或 `POST /api/core/tasks/{task_id}/cancel` 取消）。
- 前端入口：`/modules/compliance_audit/web/index.js`（原生 ESM，样式限定 `.mod-compliance`）。
- 前端入口：`/modules/compliance_audit/web/index.js`（原生 ESM，样式限定 `.mod-compliance`）。

## 标准专属补充提示（prompt_addon）约定
- `check_standards` 新增列 `prompt_addon TEXT NOT NULL DEFAULT ''`（`init_db()` 用 `PRAGMA table_info` + `ALTER TABLE` 幂等迁移；`StandardBody` 与 create/update/copy 同步支持）。
- 审核系统提示词由 `batch_checker.build_system_prompt(..., prompt_addons=None)` 组装：优先按 `standard_ids`/`standard_id`、兜底按 `standard_name`/`code` 从 `check_standards` 收集非空 `prompt_addon`，经 `prompts.format_standard_addon` 包装后用 `prompts.insert_before_json_spec` 插入到 `## 四、输出格式` 之前；`_JSON_SPEC` 原文一字不改、位置在专属提示之后；无 `prompt_addon` 时 system prompt 与原有逻辑完全一致。