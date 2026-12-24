# standard_library（标准库与对比）

## 职责
管理标准文件库、版本比对（Excel Protocol / 标准 PDF/Word）、AI 变更分级与摘要（后续 Phase 迁入）。

## 对外契约
- 路由前缀：`/api/standard_library`
- 跨模块入口：`modules/standard_library/public_api.py`
  - `get_order_summary(order_no: str) -> dict`
- 前端入口：`/modules/standard_library/web/index.js`（命名空间：`.mod-standard_library`）
- 专属数据目录：`data/modules/standard_library/`
