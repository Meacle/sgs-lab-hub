# standard_library（标准库与对比）

## 职责
迁自 `standard-diff-workbench` (`v2.4.0`)：提供标准文件台账、Excel Protocol 与标准文档（PDF/DOCX）版次对比、版本链趋势、实验室批注（`clause_notes`）、横向最严苛对比、跨标准穿透问答、离线快照导入/导出与 AI 分级/解读。

## 边界与底座复用
- 独占数据库：`data/library.db`（已移除旧版 `api_configs` 表）。
- 大模型调用：统一通过 `services/llm_bridge.py` 转发至 `core/llm_gateway.py`（读取 `core/db.py` 全局激活配置）。
- PDF 渲染与文件底座：复用 `core/file_vault.py` 与 `core/paths.py`。
- 禁止直接访问其他业务模块的数据库或内部源码。

## 对外契约
- 路由前缀：`/api/library`
  - 标准库：`/api/library/documents`、`/upload`、`/documents/{doc_id}`、`/chain`、`/notes`、`/clauses`、`/pdf-page`、`/search`、`/snapshot/export|import`、`/archive/{comparison_id}`、`/compare`、`/compare/export`、`/ask`、`/health`
  - 对比：`/api/library/diff/{inspect,preview-header,compare,doc/inspect,doc/compare,comparisons/...}`
- 跨模块入口：`modules/standard_library/public_api.py`
  - `list_available_standards() -> list[dict]`
  - `get_standard_clauses(doc_id: str, filter_compliance_only: bool = False, include_notes: bool = True) -> list[dict]`
  - `get_order_summary(order_no: str) -> dict`
- 前端入口：`/modules/standard_library/web/index.js`（原生 ES Modules，作用域 `.mod-library`）。
