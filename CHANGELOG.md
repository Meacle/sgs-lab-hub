# Changelog

## v1.0.0 (2026-12-24)

首个正式融合版本，完成共享底座、三大业务模块与统一单号中心全站总装。

### 新增
- **Phase 0 共享底座与离线外壳**：`core/{paths,db,llm_gateway,file_vault,sse_runner,updater,contracts,routes}.py`、零打包离线 `static/`（含全局 PDF 预览与电子物理卡尺抽屉、全窗口防误拖拦截）、Windows 批处理脚本（UTF-8 与中文空格路径保护）及 AST 架构边界守卫 `tests/test_architecture.py`。
- **Phase 1 `standard_library`**：迁入 `standard-diff-workbench` `v2.4.0`，独占 `data/library.db`，路由挂载 `/api/library/*`，提供 `list_available_standards`、`get_standard_clauses` 与 `get_order_summary` 契约，前端拆分为 9 个原生 ES 模块。
- **Phase 2 `compliance_audit`**：迁入 `compliance-workbench` `v2.4.0`，独占 `data/compliance.db`，路由挂载 `/api/compliance/*`，打通直连 `standard_library.public_api` 一键同步条款与实验室批注，完整保留增量复核锁定、跨载体一致性稽核（可选维度 + `text_only` 防呆）、判标先例库与提示词管理。
- **Phase 3 `lab_report`**：迁入 `report-generator-workbench` `v2.0.0`（剔除 `.mp4`/场景图与 `scrub-engine.js`），领域资产封装于 `modules/lab_report/assets/`，独占 `data/report.db`，路由挂载 `/api/report/*`，支持只读联动 `compliance_audit.public_api.get_compliance_verdict_for_report`，`doc_converter.py` 支持跨平台延迟导入 `pywin32` 与 PyMuPDF PDF 解析。
