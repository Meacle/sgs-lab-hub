# Changelog

## v1.3.2 (2026-12-27)

Windows 热更新重启脚本安全加固补丁，彻底消除脚本自覆盖偏移风险并修复 `robocopy` 错误码打印。

### 修复
- **`restart_helper.bat` 先拷贝至系统临时目录再启动**：`core/updater.py` 新增 `_stage_restart_helper()`，Windows 热更新时先将 `restart_helper.bat` 拷贝至 `%TEMP%\sgs_restart_helper_<pid>.bat` 并传入项目目录作为第 3 参数，防止后续版本更新 `.bat` 本身时出现自覆盖偏移错位。
- **修复 `robocopy` 错误码打印**：使用 `set "ROBO_RC=!ERRORLEVEL!"` 与 `if !ROBO_RC! GEQ 8` 判断并输出 `!ROBO_RC!`，避免复合 `if` 块中 `%ERRORLEVEL%` 提前展开显示旧值。
- **默认版本文案同步**：更新 `static/shell.js` 与 `static/update_modal.js` 的初始回退版本号为 `1.3.2`，补充 `tests/test_updater.py` 回归断言。

---

## v1.3.1 (2026-12-26)

彻底修复顶栏版本徽章点击无反应问题，补齐「版本与热更新」共享模态框、代理/Release Tag 兼容与中文报错提示。

### 问题修复与热更新增强
- **修复顶栏 `🟠 vX.X.X` 点击无反应**：原 `checkUpdate()` 仅静默更新圆点颜色而无任何弹窗/报错提示/更新按钮；现已抽离 `static/update_modal.js`，顶栏徽章与「全局设置 → 版本与在线热更新」卡片复用同一套模态框，清晰展示当前/远端版本、更新说明、状态徽章、「重新检查」与「一键安全更新」。
- **根治静默失败与国内网络代理适配**：`core/updater.py` 优先检查 GitHub `releases/latest`（自动剥离 `v` 前缀），无 Release 时回退最新 Git Tag 与分支 `VERSION`；自动继承环境变量或 Windows 系统代理（兼容 Clash），统一 15s 连接超时；超时、403/429 限流、404、连接异常均在弹窗内展示具体中文报错原因与排查建议，严禁静默吞错。
- **Windows 覆盖安全与文件锁保护**：`core/updater.py` 在 Windows 下先解压至 `_update_staging`，`restart_helper.bat` 先循环等待旧 PID 退出且 8000 端口完全释放（释放 4 个 SQLite 库文件锁）后，再通过 `robocopy` 排除 `data/`、`venv/`、`.venv/`、`.git/`、`__pycache__/`、`update_config.json` 安全覆盖并重启（保留 `chcp 65001 >nul` 与中文/空格路径双引号保护）。
- **新增 `tests/test_updater.py`**：覆盖 `v` 前缀版本比对、数据保护黑名单、Zip-Slip 拦截、Release/Tag/Branch 回退、网络异常结构化错误、`/api/core/update/*` 路由与 `restart_helper.bat` 安全检查。

---

## v1.3.0 (2026-12-26)

全站体验加固、老功能对齐、后台长任务切页不断连与数据安全热备份。

### 顶栏全局工作单号与跨模块文件复用
- **顶栏「📌 当前工作单号」选择器（`static/hub_state.js`、`static/order_bar.js`）**：支持搜索已有单号、展示 `单号 · 样品型号`、一键 `+ 新建单号` 弹窗与「清空/不绑定」，持久化于 `sessionStorage` 并通过 `hub:order-changed` 事件实时联动。
- **三大模块自动回填**：进入「说明书与标签核查」「跨载体一致性稽核」「测试报告生成」或切换顶栏单号时自动带入 `order_no` 与产品/样品型号（仍支持手动覆盖）。
- **同单号共享文件一键复用（`order_file_picker.js`）**：核查页与跨载体 4 张载体卡片新增「📂 从当前单号复用已传文件」，直接从 `core.db` `files` 表挂载已上传 PDF/图片，无需重复拖拽。

### 后台长任务切页不断连
- **后端活跃任务列表 `GET /api/core/jobs/active`**：`core/sse_runner.py` 扩展 `module`、`order_no`、`progress_current`、`progress_total` 与 `meta` 字段，返回运行中及最近 5 分钟内刚结束的后台任务。
- **全局浮动任务进度胶囊（`static/job_tracker.js`）**：无任务时自动隐藏；切去其他模块仍持续轮询保活显示批次进度（如 `⏳ 说明书核查 [SHHL260001] 4/8 批`），完成/失败后弹出醒目提示横幅，点击「立即查看结果」一键跳回对应模块并打开该次结果记录。

### 功能对齐（Feature Parity）补全
- **说明书/标签核查**：证据与红旗扫雷中的 `P.X` 页码解析为可点击徽章，一键调起公共 PDF 预览抽屉并带 `highlight_query` 红框定位；客户整改邮件升级为 **中英双语 + 纯文本 / HTML 表格富文本双复制**；跨载体 4 张载体卡片补齐 `data-local-dropzone` 防全局拖拽遮罩抢传，并增加「仅看冲突项」快捷胶囊。
- **测试报告生成**：补齐 **多标准联合选单** 与编辑页多标准页签切换、条款行内实测数据/备注与附注 `see_note` 编辑、`自动联动判定`（调用 `evaluate_linkage`），以及原始记录/Datasheet 拖拽上传区（自动归档至当前单号共享文件库）。

### 实验室数据安全与全库热备份/恢复
- **内网/公网模型安全感知徽章（`core/security.py`）**：根据 `base_url` 自动判定并在顶栏与配置列表展示 `🏠 内网/本地`（绿色）或 `☁️ 公网 API`（琥珀色）。
- **发送公网 API 前自动脱敏（默认关闭）**：全局设置新增可选开关与规则（邮箱、电话及自定义敏感词），仅在目标为公网 API 且开关开启时于 `core/llm_gateway.py` 发包前深拷贝替换，绝不修改本地原始文件。
- **SQLite 一致性热备份 & 安全恢复（`core/backup.py`）**：新增 `GET /api/core/backup/export?include_uploads=false|true`，强制使用 `sqlite3.Connection.backup()` 打包四库（支持仅数据库轻量备份与含附件完整备份）；新增 `POST /api/core/backup/restore`，执行 Zip-Slip 路径穿越/软链接拦截、SQLite 魔数与 `PRAGMA integrity_check` 校验，并在 `data/_pre_restore_bak/` 自动生成回滚快照后再安全替换。

### 视觉层级、空状态引导与深色模式修复
- 新增 `static/shell_styles.css` 统一主/次/危险按钮层级并修复深色模式下 `<select>` / `<option>` / `<input>` / `<textarea>` 可读性问题；
- 「工作台总览 / 单号中心」「说明书与标签核查」「标准库与对比」空状态升级为 1-2-3 步新手引导卡片（含直达按钮）；
- 清理 `core/routes.py` 中重复的 `activate` 路由装饰器。

---

## v1.2.0 (2026-12-25)

标准库 AI 2.0：多跳穿透查数、可出打印级 Excel/Word 的标准 Agent 与极致阅标体验，并修复拖拽遮罩与 AI 任务进度不可见问题。

### 实测问题修复与 AI 进度可视化
- **修复拖拽上传标准后灰色遮罩卡死 BUG**：全局外壳在 window 捕获阶段监听 `drop` 强制复位拖拽状态，识别 `data-local-dropzone` 局部上传区，局部拖拽不再弹出“上传到共享文件库”全屏遮罩、不抢传文件或残留遮罩；合规核查与标准上传拖拽区均已接入局部隔离标记。
- **AI 解读/提炼与说明书核查全程进度条**：AI 提炼标准改走 `extract-from-library-async` / `extract-upload-async` 异步任务并逐批 `emit` 进度；说明书核查前端切换至已有 `/check/stream` 异步任务并展示百分比进度条、批次文案、秒级计时与取消按钮。单批 LLM 调用增加超时保护（提炼 90s、核查 150s，超时跳过该批并提示，绝不无限挂死），Agent 流式输出带 60s 无新数据停滞超时与实时字数进度。

### 模块 1：标准解析增强（Markdown 表格 + 引用图谱 + 缺册雷达 + 多跳穿透）
- **PDF 数值表格留存**：`doc_parser` 集成 PyMuPDF `page.find_tables()`，表格转标准 Markdown 写入 `tables_md` 并附入对应条款正文与 FTS 索引，避免力值/次数表按纯文本抽取串行错位。
- **`clause_references` 引用图谱与缺册雷达**：正则识别 `ISO`/`EN ISO`/`EN`/`ASTM`/`16 CFR`/`GB` 等标准号及紧随 `Clause/Section/Table` 编号并入库；台账新增「引用分册状态」列，直观展示 🟢 已入库分册与 🔴 缺失分册。
- **多跳穿透检索引擎 `services/multihop.py`**：第 1 跳 FTS5 + 中英部件同义词扩展召回主标准条款，第 2 跳顺引用链拉取目标分册条款与表格并检出同系列通用分册（`-3`/`-1` 等）隐蔽前置条件（公差/频率/预加载/环境）；缺失分册进入 `missing_standards` 并强制输出“严禁凭记忆编造力值/次数”提示。

### 模块 2：🤖 标准 AI 助手（Standard Agent）
- **会话持久化与多轮对话**：`agent_sessions` / `agent_messages` 落盘 `library.db`，支持新建、清空、删除会话与多轮上下文。
- **3 个快捷模式胶囊**：⚡ 嵌套穿透查数（测试速查卡五段结构 + `📄 原页 P.X` 按钮一键调起公共 PDF 卡尺抽屉核对原表）、📊 一测多标打印级快查表（部件×测试项×车型合并，标出测严盖宽与不可合并项）、🧠 术语/条款防瞎判白话解读（四段式讲透 + 适用性红线防闭眼打 PASS），解读气泡可「⭐ 存为老师傅避坑便利贴」一键写入 `clause_notes`。
- **对话内确定性导出 `.xlsx` / `.docx`（零 `exec`）**：严格校验 JSON spec（支持按部件分批组装），`openpyxl` 生成 A4 横向、适应 1 页宽、冻结首行、斑马纹、红黄警示高亮、强制“标准条款与页码出处”列且防公式注入的打印级 Excel；`python-docx` 生成标题层级、规范边框表格、避坑提示框与出处页脚的 Word；经 `core.file_vault` 落地，气泡内渲染一键下载卡片。

### 模块 3：三大阅标增效神器
- **按需双语对照（永久缓存）与带出处复制**：`library_clauses` 增加 `translation_zh` 缓存列，条款旁「译」按钮与「批量翻译当前页」（带任务进度条）首次调 LLM 后永久落盘，二次 0 LLM 调用；「仅原文 / 双语对照」切换；「📋 带出处复制」一键复制 `[<标准号>:<版本> Clause <条款号>] <原文>`（双语模式自动附译文）。
- **纯前端单位悬停换算 `unit_converter.js`**：零依赖精确换算 lbf/N/kgf、in-lbf/ft-lbf↔Nm、inch/in/ft↔mm/cm、lb↔kg、psi↔kPa/bar，HTML 安全转义防 XSS，条款与 Agent 回复自动虚线下划线高亮并悬停浮窗显示换算值。
- **黄色「老师傅避坑便利贴」显性外显**：便利贴支持自定义关键词 `tag`，在条款行内、全文检索结果行内与 Agent 回答中直接以黄色卡片外显，支持快速新增沉淀团队避坑词典。
- **`public_api.py` 新增**：`multihop_lookup(query, doc_ids=None, limit=20)` 与 `get_reference_radar()`。

---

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
