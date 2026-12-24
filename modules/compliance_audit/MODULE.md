# compliance_audit（说明书与合规核查）

## 职责
管理轻工产品说明书、标签、警示语的多模态合规核查、整改复核与跨文件一致性审查（后续 Phase 迁入）。

## 对外契约
- 路由前缀：`/api/compliance_audit`
- 跨模块入口：`modules/compliance_audit/public_api.py`
  - `get_order_summary(order_no: str) -> dict`
- 前端入口：`/modules/compliance_audit/web/index.js`（命名空间：`.mod-compliance_audit`）
- 专属数据目录：`data/modules/compliance_audit/`
