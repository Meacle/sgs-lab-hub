## v1.1.0 (2026-12-25)

面向大屏实测体验与说明书/标签核查主业生产力的聚焦迭代。

### 体验与布局
- **宽屏流式布局**：全局主工作区与标准库、合规核查各视图去除窄 `max-w-*` 限制，改全宽自适应网格与表格局部横向滚动，1920×1080/2K/4K 不再有大片右侧留白，1366px/1440px 窄屏无页面级横向溢出。
- **导航主次重构**：移除侧边栏 `P1`/`P2`/`P3` 阶段标签，改为「核心主业 / 辅助工具 / 系统设置」分组与简洁图标；「说明书与标签核查」置顶并作为启动默认落脚页直接加载。
- **核查页子页签拆分与术语人话化**：拆分为「说明书 / 标签核查、跨载体一致性稽核、核查标准管理、判标经验库、提示词管理」5 个独立子页签；无标准时提供一键引导；「先例记忆库」更名「判标经验库」并附说明；`红旗风险扫雷`、`拼写语法检查`、`增量复核锁定 PASS` 配人话悬浮提示。

### 模型配置与网关稳定性
- **模型列表拉取与快捷预设**：新增 `POST /api/core/configs/fetch-models`（支持未保存配置连接测试与从已存配置补全密钥），前端提供 DeepSeek 官方 / OpenAI / Gemini 兼容 / 本地网关预设按钮、模型下拉（支持搜索过滤）与手动输入。
- **精简全局设置表单**：移除「路由组」输入框与「纯文本模型」勾选框（数据库列保留向后兼容）。
- **自动纯文本识别与运行时降级**：`core/llm_gateway.py` 扩展 DeepSeek 等纯文本模型自动识别；带图请求遇到视觉不支持类 400 错误自动剥离图片转纯文本重试，并通过 `GET /api/core/notices` 与前端右下角提示条给出友好通知。

### 重磅新能力：AI 提炼说明书 / 标签核查规则
- **全标准无截断提炼**：新增 `POST /api/compliance/standards/extract-from-library` 与 `POST /api/compliance/standards/extract-upload`（支持直接拖入标准 PDF/DOCX/TXT），按章节分批通读全部条款并优先处理说明书/标签高相关章节，跨批合并去重，输出说明书清单、标签清单与该标准专属补充提示 `prompt_addon`。
- **预览微调与一键入库**：标准库每行操作栏与「核查标准管理」页均可一键发起提炼，弹窗内审阅修改清单与补充提示后「一键保存至核查标准管理」，自动分别按 `manual` / `label` 建档并关联 `source_library_doc_id`。
- **专属提示安全注入**：`check_standards` 新增 `prompt_addon` 列（幂等迁移），审核时将专属补充提示注入到系统提示词的 JSON 输出格式约束（`_JSON_SPEC`）之前，严格保持底层 JSON Schema 不变；跨模块读取仅经 `standard_library.public_api`，写入另提供 `compliance_audit.public_api.save_extracted_standards` 契约。

---

# Changelog

## v1.0.0 (2026-12-24)

首个正式融合版本，完成共享底座、三大业务模块与统一单号中心全站总装。

### 新增
- **Phase 0 共享底座与离线外壳**：`core/{paths,db,llm_gateway,file_vault,sse_runner,updater,contracts,routes}.py`、零打包离线 `static/`（含全局 PDF 预览与电子物理卡尺抽屉、全窗口防误拖拦截）、Windows 批处理脚本（UTF-8 与中文空格路径保护）及 AST 架构边界守卫 `tests/test_architecture.py`。
- **Phase 1 `standard_library`**：迁入 `standard-diff-workbench` `v2.4.0`，独占 `data/library.db`，路由挂载 `/api/library/*`，提供 `list_available_standards`、`get_standard_clauses` 与 `get_order_summary` 契约，前端拆分为 9 个原生 ES 模块。
- **Phase 2 `compliance_audit`**：迁入 `compliance-workbench` `v2.4.0`，独占 `data/compliance.db`，路由挂载 `/api/compliance/*`，打通直连 `standard_library.public_api` 一键同步条款与实验室批注，完整保留增量复核锁定、跨载体一致性稽核（可选维度 + `text_only` 防呆）、判标先例库与提示词管理。
- **Phase 3 `lab_report`**：迁入 `report-generator-workbench` `v2.0.0`（剔除 `.mp4`/场景图与 `scrub-engine.js`），领域资产封装于 `modules/lab_report/assets/`，独占 `data/report.db`，路由挂载 `/api/report/*`，支持只读联动 `compliance_audit.public_api.get_compliance_verdict_for_report`，`doc_converter.py` 支持跨平台延迟导入 `pywin32` 与 PyMuPDF PDF 解析。
