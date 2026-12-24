# AGENTS.md — `sgs-lab-hub` 协作宪章

本项目是轻工产品实验室一体化工作台（模块化单体），目录结构如下：

```text
sgs-lab-hub/
├── app_main.py               # 应用入口：自动发现并挂载 core 与 modules/*
├── core/                     # 共享底座（paths/db/llm_gateway/file_vault/sse_runner/updater/contracts/routes）
├── modules/
│   ├── standard_library/     # 标准库与对比
│   ├── compliance_audit/     # 说明书与合规核查
│   └── lab_report/           # 测试报告生成
├── static/                   # 离线极简外壳（vendor/ + index.html + shell.js）
├── tests/                    # 架构边界守卫与核心/模块测试
└── data/                     # 本地运行数据（严禁提交 Git）
```

## 四大铁律（强制遵守）

1. **最小上下文原则**：修改任意单一业务模块时，只允许读取本文件 `AGENTS.md`、`core/contracts.py`、目标模块的 `MODULE.md` 以及该模块内部文件。**严禁扫描或读取其他业务模块的源码。**
2. **严格边界隔离**：跨模块调用**只能**通过对方根目录的 `public_api.py`（并优先经由 `core` 路由/合约协调）。禁止跨模块直接访问对方数据库、表、文件路径或内部服务函数。
3. **原生前端零打包**：前端统一采用浏览器原生 ES Modules（`<script type="module">`）与 `static/vendor/` 离线静态库。**禁止引入 Node.js / npm / Vite / Webpack 等打包工具**。单个 JS/CSS/HTML 文件控制在 **500 行以内**；独立模块 CSS 必须统一加 `.mod-<name>` 命名空间前缀（例如 `.mod-standard_library`、`.mod-compliance_audit`、`.mod-lab_report`）。
4. **数据隔离红线**：`data/`（含 `core.db`、模块 `.db`、上传原件、缓存与日志）以及 `venv/`、`__pycache__/` **严禁提交进 Git**。

## 常用约定

- 共享能力优先复用 `core/`：文件上传/PDF 渲染/电子物理卡尺（`core/file_vault.py`）、LLM/Magpie 网关（`core/llm_gateway.py`）、后台任务 SSE 流（`core/sse_runner.py`）、统一单号与配置（`core/db.py`）。
- 每次新增或修改模块边界后，必须运行 `pytest tests/test_architecture.py` 确保 AST 边界守卫通过。
- 涉及热更新与 Windows 批处理脚本时，必须保留 `chcp 65001 >nul` 且对所有路径加双引号，保护含中文与空格的安装目录。
- 模块对外暴露接口需在各自 `MODULE.md` 中简明记录（路由前缀、`public_api.py` 函数签名、前端入口 `web/index.js`）。
