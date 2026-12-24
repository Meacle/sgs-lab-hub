# lab_report（测试报告生成）

## 职责
迁自 `report-generator-workbench` (`v2.0.0`)：内置多标准测试报告模板（`16 CFR 1512`、`EN ISO 20957-1:2024`、`EN ISO 20957-4:2016`），支持条款联动判定、草稿管理、多标准合并 Word (`.docx`) 导出及参考报告导入向导。已剔除原仓库 `.mp4`/场景图与 `scrub-engine.js`。

## 边界与底座复用
- 独占数据库：`data/report.db`（带 `_INIT_LOCK`，强制关联统一单号 `order_no` 并同步 `core.db.upsert_order`；已移除旧版 `api_presets` 表）。
- 领域资产封装于 `modules/lab_report/assets/`（`schemas/`、`templates/`、`scripts/`），按 `Path(__file__).resolve().parent` 相对加载。
- 跨模块只读联动：仅调用 `modules.compliance_audit.public_api.get_compliance_verdict_for_report(order_no)` 查看本单合规结论，不覆写实测数据。
- LLM 转发 `core/llm_gateway.py`，文件/产物对接 `core/file_vault.py`；`doc_converter.py` 对 `pywin32` 采用函数内延迟导入并在非 Windows 下安全降级。

## 对外契约
- 路由前缀：`/api/report`
- `public_api.py`：`get_order_summary(order_no: str) -> dict`
- 前端入口：`/modules/lab_report/web/index.js`（原生 ESM，样式限定 `.mod-report`）。
