# standard_library（标准库与对比）

## 职责
提供标准文件台账、Excel Protocol 与标准文档（PDF/DOCX）版次对比、版本链趋势、实验室批注（`clause_notes` / 避坑便利贴标签）、横向最严苛对比、跨标准穿透问答、离线快照导入/导出与 AI 分级/解读；v1.2.0 新增 PDF Markdown 表格留存、引用图谱与缺册雷达、两跳多跳穿透检索、Standard Agent 异步解读与确定性 Excel/Word 导出、条款级 AI 翻译永久缓存。

## 边界与底座复用
- 独占数据库：`data/library.db`（位置遵循 `core.paths.get_data_dir()`，无独立 `api_configs` 表）。
- 大模型调用：统一通过 `services/llm_bridge.py` / `core/llm_gateway.py` 访问（读取 `core/db.py` 全局激活配置）；Standard Agent 流式输出走 `llm_gateway.chat_stream`（`stall_timeout=60`，透传任务 `cancel_event`）。
- 文件与 PDF 底座：原件经 `core.file_vault.save_uploaded_file` 存储于公共上传目录；Agent `citations.file_id` 返回公共 file_vault `file_id`，前端用 `ctx.openPdfDrawer({ fileId, pageNo, title })` 打开公共 PDF 卡尺抽屉。导出文件通过 `/api/core/files/{file_id}/download` 下载。
- 后台任务：复用 `core.sse_runner.runner`（`timeout_sec=900, max_retries=0`），任务状态与结果经 core 的 `GET /api/core/tasks/{task_id}`、`POST /api/core/tasks/{task_id}/cancel` 查询/取消。
- 禁止直接访问其他业务模块的数据库或内部源码。

## 数据库扩展（`db.init_db()` 幂等执行）
- `library_clauses` 新增列：`tables_md`（条款关联 Markdown 表格，同时追加进 `content` 尾部并随 `_insert_fts` 进入 FTS 索引）、`translation_zh`（中文译文永久缓存）。
- `clause_notes` 新增列：`tag`（自定义标签）。
- 新表：`clause_references`（标准引用明细，含 `target_std_code` 规范化大写、`target_clause_no`、索引 `source_doc_id`/`target_std_code`）、`reference_scan_log`（引用补扫记录，雷达/多跳查询时对存量未扫描文档自动回填一次）、`agent_sessions`、`agent_messages`（`ON DELETE CASCADE`，统一消息结构含 `citations`/`artifacts`/`sticky_notes`/`missing_standards`）。
- 条款列表 `/documents/{doc_id}/clauses` 每项返回 `tables_md`、`translation_zh`、`notes`（便利贴列表）；检索 `/search` 每项含 `standard_code`、`version_label`、`notes`。

## 对外契约
- 路由前缀：`/api/library`
  - 标准库原有：`/api/library/documents`、`/upload`、`/documents/{doc_id}`、`/chain`、`/notes`、`/clauses`、`/pdf-page`、`/search`、`/snapshot/export|import`、`/archive/{comparison_id}`、`/compare`、`/compare/export`、`/ask`、`/health`
  - 对比：`/api/library/diff/{inspect,preview-header,compare,doc/inspect,doc/compare,comparisons/...}`
  - 引用与多跳（`routes_reading.py`）：
    - `GET /api/library/reference-radar` → `{"items": [{doc_id, standard_code, version_label, family_code, green, red, green_items, red_items, sibling_summary}]}`（`green`/`red` 聚焦实际引用关系，`sibling_summary.present/missing` 列同系列已入库/常见缺失分册）
    - `GET /api/library/documents/{doc_id}/references` → `{"items", "green", "red", "green_items", "red_items", "sibling_summary"}`
    - `POST /api/library/multihop/search` body `{query, doc_ids?, limit?}` → `{query, hop1, hop2, hop2_refs, preconditions, missing_standards, notice, synonyms_used}`
  - 翻译与便利贴（`routes_reading.py`）：
    - `POST /api/library/clauses/{clause_id}/translate` → `{ok, clause_id, translation_zh, cached}`（缓存命中绝不调用 LLM）
    - `POST /api/library/clauses/translate-batch` body `{clause_ids}` → `{ok, task_id}`；任务 `result` 为 `{ok, translations: {"<id>": "译文"}, cache_hits, translated}`
    - `POST /api/library/sticky-notes`（别名 `/api/library/agent/sticky-notes`）body `{doc_id, clause_no?, clause_id?, tag?, content}` → `{ok, note}`
    - `GET /api/library/sticky-notes?doc_id=` → `{items}`
  - Standard Agent（`routes_agent.py`，前缀 `/api/library/agent`）：
    - `GET /sessions` → `{items}`；`POST /sessions` `{title?, mode?}` → `{session}`；`DELETE /sessions/{sid}` → `{ok: true}`；`POST /sessions/{sid}/clear` → `{ok: true}`；`GET /sessions/{sid}/messages` → `{items}`
    - `POST /chat` body `{session_id?, message, mode?: hop|compare|explain|general, doc_ids?}`：无模型配置返回 HTTP 400 `{detail: "请先在顶栏模型切换器或【全局设置】启用模型配置"}`；成功返回 `{ok, task_id, session_id}`。后台任务结果在 `task.result.message`（统一 assistant 消息结构：`id, session_id, role, content, mode, citations, artifacts, sticky_notes, missing_standards, created_at`）。支持 core 任务取消接口及 `POST /api/library/agent/tasks/{task_id}/cancel` 代理取消。
    - `POST /export` body `{format: "xlsx"|"docx", message_id?, session_id?, title?, spec?}`：有 `spec` 时零 LLM 严格校验确定性生成；仅 `message_id` 时优先读 `meta_json` 缓存 spec，否则 LLM 整理 JSON spec（支持 batches 合并），失败自动走 Markdown 表格/文本确定性兜底。返回 `{ok, file_id, filename, download_url, kind, row_count, artifact}`，并把 `artifact` 持久化进消息 `meta_json.artifacts`。
      - xlsx 规范：A4 横向、`fitToWidth=1`、`fitToHeight=0`、`fitToPage=True`、`freeze_panes="A2"`（第 1 行表头，标题写页眉）、斑马纹、`strict`/`warn`/`non_merge` 与关键词红黄高亮、强制“标准条款与页码出处”列（附 `出处与说明` sheet）、公式注入前缀转义、上限 3000 行，支持 `merge_export_specs` 多批合并；零 `exec`/`eval`。
      - docx 规范：标题/Heading 2/段落/项目符号、`Table Grid` 表格（表头加粗）、带底纹「避坑提示」与页脚及文末 `标准出处：...` 溯源。

- 跨模块入口：`modules/standard_library/public_api.py`
  - `list_available_standards() -> list[dict]`
  - `get_standard_clauses(doc_id: str, filter_compliance_only: bool = False, include_notes: bool = True) -> list[dict]`
  - `get_order_summary(order_no: str) -> dict`
  - 新增：`multihop_lookup(query: str, doc_ids: list[str] | None = None, limit: int = 20) -> dict`
  - 新增：`get_reference_radar() -> list[dict]`

- 前端入口：`/modules/standard_library/web/index.js`（原生 ES Modules，作用域 `.mod-library`）。本轮仅交付后端能力；前端可直接通过上述 `/api/library/reference-radar`、`/multihop/search`、`/agent/*`、`/clauses/{id}/translate`、`/sticky-notes` 接口挂载引用雷达面板、AI 智能体抽屉、条款行内译文与黄色便利贴卡片，引用点击统一走外壳 `ctx.openPdfDrawer({ fileId: citation.file_id, pageNo: citation.page_no, title: citation.label })`。
