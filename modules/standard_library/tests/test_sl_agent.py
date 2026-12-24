"""Standard Agent 会话、流式异步问答与确定性 xlsx/docx 导出测试。"""
from __future__ import annotations

from io import BytesIO
import json
import time

import docx
import fitz
import openpyxl
import pytest
from fastapi.testclient import TestClient

from core import db as core_db, llm_gateway


def _wait_task(client: TestClient, task_id: str, timeout: float = 6.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        r = client.get(f"/api/core/tasks/{task_id}")
        assert r.status_code == 200
        task = r.json()["task"]
        if task["status"] in {"done", "failed", "cancelled", "timeout"}:
            return task
        time.sleep(0.05)
    raise AssertionError(f"任务未在 {timeout}s 内结束：{task_id}")


def _upload_std(client: TestClient, filename: str, text: str) -> dict:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((50, 130), text, fontsize=11)
    blob = doc.tobytes()
    doc.close()
    r = client.post("/api/library/upload", files=[("files", (filename, blob, "application/pdf"))])
    assert r.status_code == 200
    return r.json()["items"][0]


@pytest.fixture()
def fake_model(monkeypatch: pytest.MonkeyPatch) -> dict:
    cfg = {"base_url": "http://127.0.0.1:9/v1", "api_key": "sk-test", "model": "mock-model"}
    monkeypatch.setattr(core_db, "get_active_api_config", lambda: cfg)
    return cfg


def test_agent_chat_modes_persistence_and_crud(sl_client: TestClient, fake_model: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    doc = _upload_std(
        sl_client,
        "ISO 4210-2.pdf",
        "ISO 4210-2:2014\n6.4 Frame vertical fatigue\nThe frame load is 1200 N for 100000 cycles.",
    )
    seen_calls: list[list[dict]] = []

    def mock_stream(cfg, model, messages, stall_timeout=60, cancel_event=None, temperature=0.1):
        assert stall_timeout == 60
        seen_calls.append(messages)
        yield {"type": "reasoning", "delta": "内部思考不应混入正文"}
        yield {"type": "notice", "delta": "提示通知"}
        for piece in ["① **实物长啥样（大白话）**\n", "车架就是自行车的主骨架。",
                      f"\n出处 [ISO 4210-2, Clause 6.4, P.1]，力值 1200 N。"]:
            yield {"type": "content", "delta": piece}

    monkeypatch.setattr(llm_gateway, "chat_stream", mock_stream)

    # 无模型配置时直接 400
    monkeypatch.setattr(core_db, "get_active_api_config", lambda: None)
    r_no_cfg = sl_client.post("/api/library/agent/chat", json={"message": "测试"})
    assert r_no_cfg.status_code == 400
    assert r_no_cfg.json()["detail"] == "请先在顶栏模型切换器或【全局设置】启用模型配置"
    monkeypatch.setattr(core_db, "get_active_api_config", lambda: fake_model)

    r_chat = sl_client.post("/api/library/agent/chat", json={"message": "车架怎么测", "mode": "explain"})
    assert r_chat.status_code == 200
    body = r_chat.json()
    sid = body["session_id"]
    task = _wait_task(sl_client, body["task_id"])
    assert task["status"] == "done", task.get("error")
    msg = task["result"]["message"]
    assert task["result"]["ok"] is True
    assert msg["mode"] == "explain"
    assert "内部思考" not in msg["content"] and "提示通知" not in msg["content"]
    assert "车架就是自行车的主骨架" in msg["content"]
    assert msg["citations"] and all(c["file_id"] and c["page_no"] >= 1 for c in msg["citations"])

    # 历史消息持久化：user + assistant
    r_hist = sl_client.get(f"/api/library/agent/sessions/{sid}/messages")
    assert r_hist.status_code == 200
    hist = r_hist.json()["items"]
    assert [m["role"] for m in hist] == ["user", "assistant"]
    assert hist[1]["id"] == msg["id"]

    # 第二轮携带多轮历史
    r_chat2 = sl_client.post(
        "/api/library/agent/chat",
        json={"session_id": sid, "message": "那次数呢", "mode": "hop"},
    )
    assert r_chat2.status_code == 200
    t2 = _wait_task(sl_client, r_chat2.json()["task_id"])
    assert t2["status"] == "done", t2.get("error")
    assert t2["result"]["message"]["mode"] == "hop"
    assert any(m.get("role") == "assistant" and "主骨架" in m.get("content", "") for m in seen_calls[-1])
    assert any("五段" in m.get("content", "") or "要求来源" in m.get("content", "") for m in seen_calls[-1] if m["role"] == "system")

    # citations 对应的 file_id 可直接走公共 PDF 文件下载
    r_file = sl_client.get(f"/api/core/files/{msg['citations'][0]['file_id']}/download")
    assert r_file.status_code == 200 and r_file.content.startswith(b"%PDF")

    # 会话 CRUD
    r_new = sl_client.post("/api/library/agent/sessions", json={"title": "手动会话", "mode": "compare"})
    assert r_new.status_code == 200
    sid2 = r_new.json()["session"]["id"]
    assert any(s["id"] == sid2 for s in sl_client.get("/api/library/agent/sessions").json()["items"])
    sl_client.post(f"/api/library/agent/sessions/{sid2}/clear")
    assert sl_client.get(f"/api/library/agent/sessions/{sid2}/messages").json()["items"] == []
    assert sl_client.delete(f"/api/library/agent/sessions/{sid2}").json()["ok"] is True
    assert all(s["id"] != sid2 for s in sl_client.get("/api/library/agent/sessions").json()["items"])
    assert doc["id"]


def test_agent_export_xlsx_docx_and_message_id(sl_client: TestClient, fake_model: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    spec = {
        "title": "ISO 4210 疲劳参数快查表",
        "headers": ["测试项", "力值"],
        "rows": [
            {"cells": ["车架垂直疲劳", "1200 N"], "level": "strict", "source": "ISO 4210-6 Clause 6.2, P.8"},
            {"cells": ["夹具差异", "不可合并"], "level": "non_merge", "source": "ISO 4210-3 Clause 5.1, P.3"},
            {"cells": ["公式测试", "=HYPERLINK(\"http://evil\")"], "level": "normal"},
        ],
        "sources": ["ISO 4210-6:2014 Clause 6.2 P.8"],
        "notes": ["测严盖宽"],
    }
    r_x = sl_client.post("/api/library/agent/export", json={"format": "xlsx", "spec": spec})
    assert r_x.status_code == 200, r_x.text
    data_x = r_x.json()
    assert data_x["row_count"] == 3
    assert data_x["artifact"]["kind"] == "xlsx"
    dl = sl_client.get(data_x["download_url"])
    assert dl.status_code == 200 and dl.content[:2] == b"PK"
    wb = openpyxl.load_workbook(BytesIO(dl.content))
    ws = wb.active
    assert ws.page_setup.orientation == ws.ORIENTATION_LANDSCAPE
    assert int(ws.page_setup.fitToWidth) == 1
    assert ws.freeze_panes == "A2"
    headers = [ws.cell(1, c).value for c in range(1, ws.max_column + 1)]
    assert any("出处" in h or "来源" in h or "标准条款" in h for h in headers)
    assert ws.max_row - 1 == 3
    fills = [ws.cell(r, c).fill.fill_type for r in range(2, 5) for c in range(1, ws.max_column + 1)]
    assert fills.count("solid") >= 2  # strict / non_merge 高亮 + 出处列底色检查
    # 精确检查 strict 和 non_merge 单元格着色与公式注入防护
    assert ws.cell(2, 2).fill.fgColor.rgb not in (None, "00000000")
    assert ws.cell(3, 2).fill.fgColor.rgb not in (None, "00000000")
    formula_val = ws.cell(4, 2).value
    assert str(formula_val).startswith("'=")

    # 显式 spec 非法 headers -> 400
    r_bad = sl_client.post("/api/library/agent/export", json={"format": "xlsx", "spec": {"headers": [], "rows": []}})
    assert r_bad.status_code == 400

    wspec = {
        "title": "车架疲劳白话解读",
        "sections": [{"heading": "实物长啥样", "paragraphs": ["车架是主承力结构"], "bullets": ["看管材焊缝"]}],
        "table": {"headers": ["项目", "数值"], "rows": [["力值", "1200 N"]]},
        "pitfalls": ["管状轮胎不可闭眼打 PASS"],
        "sources": ["ISO 4210-6 Clause 6.2, P.8"],
    }
    r_w = sl_client.post("/api/library/agent/export", json={"format": "docx", "spec": wspec})
    assert r_w.status_code == 200
    dl_w = sl_client.get(r_w.json()["download_url"])
    d = docx.Document(BytesIO(dl_w.content))
    texts = [p.text for p in d.paragraphs]
    assert any("车架疲劳白话解读" in t for t in texts)
    assert any("避坑提示" in t for t in texts)
    assert any("管状轮胎" in t for t in texts)
    assert len(d.tables) == 1 and d.tables[0].style.name == "Table Grid"
    footer_text = "\n".join(p.text for s in d.sections for p in s.footer.paragraphs)
    assert "ISO 4210-6" in footer_text

    # 传 message_id 不传 spec：mock LLM 返回 JSON spec，再验证 meta 缓存与下载卡片持久化
    from modules.standard_library.services import standard_agent as sa

    sess = sa.create_session("导出测试", "hop")
    amsg = sa.add_message(sess["id"], "assistant", "| 项目 | 力值 |\n| --- | --- |\n| 疲劳 | 1200 N |", "hop", {})

    def mock_chat_with_reasoning(cfg, model, messages, temperature=0.1):
        payload = {
            "title": "LLM整理参数表",
            "headers": ["项目", "力值"],
            "rows": [{"cells": ["疲劳", "1200 N"], "level": "strict", "source": "ISO 4210-6 P.8"}],
            "sources": ["ISO 4210-6:2014"],
        }
        return json.dumps(payload, ensure_ascii=False), ""

    monkeypatch.setattr(llm_gateway, "chat_with_reasoning", mock_chat_with_reasoning)
    r_msg_x = sl_client.post("/api/library/agent/export", json={"format": "xlsx", "message_id": amsg["id"]})
    assert r_msg_x.status_code == 200, r_msg_x.text
    fetched = sa.get_message(amsg["id"])
    assert any(a["file_id"] == r_msg_x.json()["file_id"] for a in fetched["artifacts"])

    # LLM 返回坏文本时确定性兜底仍可导出
    monkeypatch.setattr(llm_gateway, "chat_with_reasoning", lambda *a, **kw: ("不是JSON", ""))
    r_fallback = sl_client.post("/api/library/agent/export", json={"format": "xlsx", "message_id": amsg["id"]})
    assert r_fallback.status_code == 200 and r_fallback.json()["download_url"]
