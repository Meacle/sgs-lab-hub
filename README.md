# SGS Lab Hub (`v1.0.0`)

轻工产品第三方检测实验室一体化工作台（模块化单体），将标准库与版次对比、说明书/标签与跨载体合规核查、多标准测试报告生成整合于同一离线外壳与统一单号中心。

> **完整教学培训与操作手册（含 9 张高清界面截图 + 16 页 PPT 分页大纲）**：[docs/USER_GUIDE.md](docs/USER_GUIDE.md)

## 架构总览

```text
sgs-lab-hub/
├── app_main.py                 # 应用入口：自动挂载 core 与 modules/*
├── core/                       # 共享底座（paths / db / llm_gateway / file_vault / sse_runner / updater / contracts / routes）
├── modules/
│   ├── standard_library/       # 标准库与版次对比（独占 data/library.db，/api/library/*）
│   ├── compliance_audit/       # 说明书/标签与跨载体合规核查（独占 data/compliance.db，/api/compliance/*）
│   └── lab_report/             # 多标准测试报告生成（独占 data/report.db，/api/report/*）
├── static/                     # 零打包离线外壳（vendor/ + index.html + shell.js + 全局 PDF 电子物理卡尺抽屉）
└── tests/                      # AST 边界守卫与 core 测试
```

- **模块边界**：跨模块仅允许通过对方根目录 `public_api.py` 调用，由 `tests/test_architecture.py`（AST 扫描）强制守卫。
- **前端规范**：原生 ES Modules（`<script type="module">`）+ `static/vendor/` 离线库（Vue 3、Tailwind、Marked），零 Node.js/打包工具、零外部 CDN 请求。
- **数据隔离**：`data/`（含 `core.db`、`library.db`、`compliance.db`、`report.db` 及上传原件）严格排除于 Git 之外。

## 三大业务模块

1. **标准库与对比（`standard_library`）**
   - 标准/Protocol 台账、批量拖拽入库、FTS5 全文检索、版本链与实验室批注（`clause_notes`）。
   - Excel Protocol 与标准文档（PDF/DOCX）双模式对比、审阅标注、AI 分级与单条解读。
   - 横向最严苛对比矩阵、跨标准穿透问答、离线快照 ZIP 导入导出。
2. **说明书与合规核查（`compliance_audit`）**
   - 直连 `standard_library.public_api` 一键同步说明书/标签/警示条款及实验室批注。
   - 多语种胶囊物理隔离、产品配置画像、红旗风险扫雷、增量复核锁定（自动继承未改动 `PASS` 条款并支持单条解锁）、`suggested_copy` 英文范文与双语邮件草稿。
   - 跨载体一致性稽核（2~4 份载体拖拽/`Ctrl+V` 贴图、8 大必查维度可勾选胶囊、纯文本模型 `text_only` 纯图片防呆）、判标先例记忆库、三类提示词管理。
3. **测试报告生成（`lab_report`）**
   - 内置 `16 CFR 1512`、`EN ISO 20957-1:2024`、`EN ISO 20957-4:2016` 资产模板与 Schema（封装于 `modules/lab_report/assets/`）。
   - 统一单号关联、条款联动判定、只读拉取本单合规核查结论、多标准合并 Word (`.docx`) 导出及参考报告导入向导。

## 快速启动

### Windows（一键脚本）
双击根目录 `start.bat`（已内置 `chcp 65001 >nul` 及中文/空格路径双引号保护），自动创建 `venv`、安装 `requirements.txt` 并启动 `http://127.0.0.1:8000`。

### Linux / macOS / 开发环境
```bash
python3 -m pip install -r requirements.txt
python3 -m uvicorn app_main:app --host 127.0.0.1 --port 8000
```

## Magpie / OpenAI 兼容网关接入

1. 点击左侧 **「全局设置」** 新增模型配置：
   - Base URL：如 `http://127.0.0.1:8080/v1` 或 `https://api.deepseek.com`
   - Model ID：原生支持 Magpie `provider/model` 与自定义路由组
   - 若为纯文本模型，请勾选 **「纯文本模型（无视觉输入能力）」** 以启用跨载体图片防呆
2. 在顶栏模型切换器一键切换全局激活模型，三大模块实时共享。

## 架构与测试校验

```bash
pytest -v
```
