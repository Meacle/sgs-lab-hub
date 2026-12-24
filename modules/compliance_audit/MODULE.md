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
- 前端入口：`/modules/compliance_audit/web/index.js`（原生 ESM，样式限定 `.mod-compliance`）。
