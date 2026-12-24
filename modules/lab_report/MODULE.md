# lab_report（测试报告生成）

## 职责
管理实验室测试数据导入、Schema 映射、规则判定与标准 Word/PDF 测试报告导出（后续 Phase 迁入）。

## 对外契约
- 路由前缀：`/api/lab_report`
- 跨模块入口：`modules/lab_report/public_api.py`
  - `get_order_summary(order_no: str) -> dict`
- 前端入口：`/modules/lab_report/web/index.js`（命名空间：`.mod-lab_report`）
- 专属数据目录：`data/modules/lab_report/`
