"""Word 报告导出：说明书/标签合规核查报告 & 跨载体一致性稽核报告。"""
from __future__ import annotations

import io
from typing import Any

from docx import Document


def build_audit_docx(run: dict[str, Any]) -> tuple[bytes, str]:
    doc = Document()
    doc.add_heading("说明书/标签合规核查报告", level=0)
    doc.add_paragraph(f"单号：{run.get('order_no') or '未填写'}  |  项目：{run.get('project') or '—'}  |  轮次：第 {run.get('round') or 1} 轮")
    doc.add_paragraph(f"核查标准：{run.get('standard_name') or '—'}  |  模型：{run.get('model') or '—'}")

    res = run.get("result") or {}
    summary = res.get("summary") or {}
    doc.add_heading("一、核查摘要", level=1)
    doc.add_paragraph(
        f"共 {summary.get('total', 0)} 项：PASS {summary.get('pass', 0)} / "
        f"PARTIAL {summary.get('partial', 0)} / FAIL {summary.get('fail', 0)} / NA {summary.get('na', 0)}"
    )
    if summary.get("overall_comment"):
        doc.add_paragraph(str(summary["overall_comment"]))

    doc.add_heading("二、条款逐项核查", level=1)
    items = res.get("items") or []
    table = doc.add_table(rows=1, cols=5)
    table.style = "Table Grid"
    for i, h in enumerate(("条款", "状态", "位置", "差异分析", "建议英文范文")):
        table.rows[0].cells[i].text = h
    for it in items:
        row = table.add_row().cells
        row[0].text = str(it.get("clause") or "")
        row[1].text = str(it.get("status") or "")
        row[2].text = str(it.get("location") or "")
        row[3].text = str(it.get("gap_analysis") or "")
        row[4].text = str(it.get("suggested_copy") or "")

    rfs = res.get("red_flags") or []
    if rfs:
        doc.add_heading("三、红旗风险扫雷", level=1)
        for rf in rfs:
            doc.add_paragraph(f"[{rf.get('severity')}] {rf.get('category')} - {rf.get('title')}（{rf.get('location')}）：{rf.get('detail')}")

    buf = io.BytesIO()
    doc.save(buf)
    fname = f"compliance_audit_{run.get('order_no') or run.get('id') or 'report'}.docx"
    return buf.getvalue(), fname


def build_consistency_docx(audit: dict[str, Any]) -> tuple[bytes, str]:
    doc = Document()
    doc.add_heading("跨载体一致性稽核报告", level=0)
    doc.add_paragraph(f"单号：{audit.get('order_no') or '未填写'}  |  项目：{audit.get('project') or '—'}")
    res = audit.get("result") or {}
    summary = res.get("summary") or {}
    doc.add_paragraph(
        f"冲突：{summary.get('conflict_count', 0)}  |  缺失：{summary.get('partial_count', 0)}  |  一致：{summary.get('match_count', 0)}"
    )
    if summary.get("overall_comment"):
        doc.add_paragraph(str(summary["overall_comment"]))

    table = doc.add_table(rows=1, cols=4)
    table.style = "Table Grid"
    for i, h in enumerate(("核查维度", "状态", "各载体抽取参数", "比对分析")):
        table.rows[0].cells[i].text = h
    for r in res.get("rows") or []:
        row = table.add_row().cells
        row[0].text = str(r.get("dimension") or "")
        row[1].text = str(r.get("status") or "")
        row[2].text = "\n".join(f"{v.get('role')}: {v.get('value')} ({v.get('location')})" for v in (r.get("values") or []))
        row[3].text = str(r.get("analysis") or "")

    buf = io.BytesIO()
    doc.save(buf)
    fname = f"consistency_audit_{audit.get('order_no') or audit.get('id') or 'report'}.docx"
    return buf.getvalue(), fname
