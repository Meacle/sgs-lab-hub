"""core 共享底座基础验收测试（core.db / Magpie 网关兼容 / 文件上传与 PDF 物理卡尺 / 单号聚合）。"""
from __future__ import annotations

import json
import os
from pathlib import Path

import fitz
import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def isolated_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SGS_HUB_DATA_DIR", str(tmp_path / "data"))
    import app_main
    from core import db

    db.init_db()
    app = app_main.create_app()
    return TestClient(app)


def _make_sample_pdf_bytes(width_mm: float = 210.0, height_mm: float = 297.0, text: str = "WARNING: Keep away from fire.") -> bytes:
    w_pt = width_mm * 72.0 / 25.4
    h_pt = height_mm * 72.0 / 25.4
    doc = fitz.open()
    page = doc.new_page(width=w_pt, height=h_pt)
    page.insert_text((72, 100), text, fontsize=14)
    pdf_bytes = doc.tobytes()
    doc.close()
    return pdf_bytes


def test_core_db_tables_and_api_configs(isolated_app: TestClient) -> None:
    resp = isolated_app.get("/api/core/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert body["version"] == "1.0.0-alpha.0"
    assert set(body["modules"]) >= {"standard_library", "compliance_audit", "lab_report"}

    # 保存 Magpie 风格纯文本配置
    r_save = isolated_app.post(
        "/api/core/configs",
        json={
            "name": "Magpie DeepSeek",
            "provider": "magpie",
            "base_url": "http://127.0.0.1:8080/v1",
            "api_key": "sk-test-1234567890",
            "model": "deepseek/deepseek-reasoner",
            "route_group": "reasoner",
            "text_only": True,
            "is_active": True,
        },
    )
    assert r_save.status_code == 200
    item = r_save.json()["item"]
    assert item["text_only"] is True
    assert item["is_active"] is True
    assert item["route_group"] == "reasoner"
    assert "api_key" not in item

    r_list = isolated_app.get("/api/core/configs")
    assert r_list.status_code == 200
    cfgs = r_list.json()["items"]
    assert len(cfgs) == 1
    assert cfgs[0]["has_api_key"] is True


def test_llm_gateway_magpie_compatibility() -> None:
    from core import llm_gateway as gw

    assert gw.normalize_model_name("deepseek/deepseek-chat") == "deepseek-chat"
    assert gw.normalize_model_name("group/ds/deepseek-reasoner") == "deepseek-reasoner"
    assert gw.is_text_only_model("", "deepseek/deepseek-chat") is True
    assert gw.is_text_only_model("", "openai/gpt-4o", {"text_only": True}) is True
    assert gw.is_text_only_model("https://api.deepseek.com", "any-model") is True
    assert gw.is_text_only_model("", "openai/gpt-4o") is False

    assert gw.is_reasoner_model("deepseek/deepseek-reasoner") is True
    assert gw.is_reasoner_model("openai/o3-mini") is True
    assert gw.is_reasoner_model("openai/gpt-4o") is False

    kw_r = gw.build_chat_kwargs({}, "deepseek/deepseek-reasoner", [{"role": "user", "content": "hi"}])
    assert "temperature" not in kw_r
    kw_c = gw.build_chat_kwargs({}, "openai/gpt-4o", [{"role": "user", "content": "hi"}])
    assert kw_c["temperature"] == 0.1

    c, r = gw.extract_delta_parts({"content": "answer", "reasoning_content": "thinking"})
    assert (c, r) == ("answer", "thinking")

    raw = '<think>internal</think>\n```json\n{"ok": true, "items": [1, 2,],}\n```'
    parsed = gw.extract_json(raw)
    assert parsed == {"ok": True, "items": [1, 2]}


def test_file_vault_pdf_meta_crop_and_highlight(isolated_app: TestClient) -> None:
    pdf_bytes = _make_sample_pdf_bytes(210.0, 297.0, "WARNING: Keep away from fire. Only for indoor use.")
    r_up = isolated_app.post(
        "/api/core/files/upload",
        files={"file": ("manual_en.pdf", pdf_bytes, "application/pdf")},
        data={"order_no": "SHHL260001", "module": "compliance_audit"},
    )
    assert r_up.status_code == 200
    f = r_up.json()["file"]
    assert len(f["id"]) == 32
    assert len(f["sha256"]) == 64
    assert f["page_count"] == 1
    assert f["meta"]["type"] == "pdf"

    # /meta 物理尺寸换算
    r_meta = isolated_app.get(f"/api/core/files/{f['id']}/page/1/meta")
    assert r_meta.status_code == 200
    meta = r_meta.json()
    assert abs(meta["width_mm"] - 210.0) < 0.2
    assert abs(meta["height_mm"] - 297.0) < 0.2
    assert meta["is_vector"] is True

    # /crop 选区物理尺寸换算（裁取 50% × 20%）
    r_crop = isolated_app.get(
        f"/api/core/files/{f['id']}/page/1/crop",
        params={"x0": 0.1, "y0": 0.1, "x1": 0.6, "y1": 0.3},
    )
    assert r_crop.status_code == 200
    assert r_crop.headers["content-type"] == "image/png"
    crop_meta = json.loads(r_crop.headers["x-crop-meta"])
    assert abs(crop_meta["crop_width_mm"] - 105.0) < 0.3
    assert abs(crop_meta["crop_height_mm"] - 59.4) < 0.3

    # /render 带红框高亮
    r_render = isolated_app.get(
        f"/api/core/files/{f['id']}/page/1/render",
        params={"dpi": 120, "highlight": "WARNING: Keep away"},
    )
    assert r_render.status_code == 200
    assert r_render.content.startswith(b"\x89PNG")


def test_unified_orders_aggregation(isolated_app: TestClient) -> None:
    r_create = isolated_app.post(
        "/api/core/orders",
        json={"order_no": "SHHL260088", "product_name": "户外折叠椅", "customer": "Acme"},
    )
    assert r_create.status_code == 200
    created = r_create.json()["item"]
    assert created["order_no"] == "SHHL260088"
    assert set(created["modules"].keys()) == {"standard_library", "compliance_audit", "lab_report"}

    r_list = isolated_app.get("/api/core/orders", params={"q": "折叠椅"})
    assert r_list.status_code == 200
    items = r_list.json()["items"]
    assert len(items) == 1
    assert items[0]["modules"]["standard_library"]["status"] in ("ok", "empty")

    r_detail = isolated_app.get("/api/core/orders/SHHL260088")
    assert r_detail.status_code == 200
    assert r_detail.json()["item"]["order_no"] == "SHHL260088"


def test_sse_runner_done_and_retry() -> None:
    import time
    from core.sse_runner import SSERunner

    sr = SSERunner()
    calls = {"n": 0}

    def flaky(emit, cancel):
        calls["n"] += 1
        emit(30, f"try {calls['n']}", None)
        if calls["n"] == 1:
            raise RuntimeError("transient error")
        emit(90, "recovering", None)
        return {"ok": True}

    rec = sr.start_task("flaky-test", flaky, timeout_sec=10, max_retries=1)
    deadline = time.time() + 5
    while time.time() < deadline and rec.status in ("pending", "running"):
        time.sleep(0.05)
    assert rec.status == "done"
    assert rec.attempts == 2
    assert rec.result == {"ok": True}
