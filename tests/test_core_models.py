"""core 模型拉取、纯文本识别与视觉 400 自动降级测试（全部 mock，不访问真实网络）。"""
from __future__ import annotations

import copy
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from core import llm_gateway as gw


@pytest.fixture()
def isolated_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SGS_HUB_DATA_DIR", str(tmp_path / "data"))
    import app_main
    from core import db

    db.init_db()
    gw.drain_notices()
    yield TestClient(app_main.create_app())
    gw.drain_notices()


def _vision_400() -> Exception:
    class FakeBadRequest(Exception):
        status_code = 400

    return FakeBadRequest("Error code: 400 - model does not support image input")


def _fake_client(create_fn: Any) -> Any:
    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create_fn)))


def test_fetch_models_success_and_failure(isolated_app: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gw, "list_models", lambda cfg: ["m-b", "m-a"])
    r = isolated_app.post("/api/core/configs/fetch-models", json={"base_url": "http://x/v1", "api_key": "sk-1"})
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True and body["models"] == ["m-a", "m-b"]
    assert "2" in body["message"] and isinstance(body["latency_ms"], int)

    def boom(cfg: dict[str, Any]) -> list[str]:
        raise RuntimeError("connection refused")

    monkeypatch.setattr(gw, "list_models", boom)
    r2 = isolated_app.post("/api/core/configs/fetch-models", json={"base_url": "http://x/v1"})
    assert r2.status_code == 200
    b2 = r2.json()
    assert b2["ok"] is False and b2["models"] == [] and b2["message"]
    assert isinstance(b2["latency_ms"], int)


def test_fetch_models_empty_base_and_saved_config(isolated_app: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    assert isolated_app.post("/api/core/configs/fetch-models", json={}).status_code == 400
    saved = isolated_app.post(
        "/api/core/configs",
        json={"name": "saved", "base_url": "http://saved/v1", "api_key": "sk-secret", "model": "deepseek-chat"},
    )
    assert saved.status_code == 200
    cid = saved.json()["item"]["id"]
    seen: list[dict[str, Any]] = []

    def spy(cfg: dict[str, Any]) -> list[str]:
        seen.append(cfg)
        return ["deepseek-chat"]

    monkeypatch.setattr(gw, "list_models", spy)
    r = isolated_app.post(
        "/api/core/configs/fetch-models",
        json={"config_id": cid, "api_key": "sk-****abcd"},
    )
    assert r.status_code == 200 and r.json()["ok"] is True
    assert seen == [{"base_url": "http://saved/v1", "api_key": "sk-secret"}]


def test_list_models_httpx_payload_variants(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gw, "OpenAI", None)

    class Resp:
        status_code = 200
        text = ""

        def json(self) -> Any:
            return {"data": {"data": [" m2 ", {"id": "m1"}, {"model": "m2"}, {"name": "m3"}, ""]}}

    class Client:
        def __init__(self, timeout: Any) -> None:
            pass

        def __enter__(self) -> "Client":
            return self

        def __exit__(self, *args: Any) -> None:
            pass

        def get(self, url: str, headers: dict[str, str]) -> Resp:
            return Resp()

    monkeypatch.setattr(gw.httpx, "Client", Client)
    assert gw.list_models({"base_url": "http://x/v1"}) == ["m1", "m2", "m3"]


def test_is_text_only_model_variants() -> None:
    for model in ("deepseek/deepseek-chat", "group/p/deepseek-reasoner", "openrouter/deepseek/deepseek-r1",
                  "deepseek-r1-0528", "deepseek-v3.2", "deepseek-chat-v3-0324"):
        assert gw.is_text_only_model("", model) is True, model
    for model in ("gpt-4o", "qwen-vl-max", "deepseek-vl2", "gemini-2.5-pro"):
        assert gw.is_text_only_model("", model) is False, model


def test_chat_with_reasoning_vision_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    gw.drain_notices()
    calls: list[dict[str, Any]] = []

    def create(**kw: Any) -> Any:
        calls.append(copy.deepcopy(kw))
        if any(isinstance(m["content"], list) for m in kw["messages"]):
            raise _vision_400()
        return SimpleNamespace(choices=[SimpleNamespace(message={"content": "ok", "reasoning_content": "think"})])

    monkeypatch.setattr(gw, "make_client", lambda cfg: _fake_client(create))
    messages = [{"role": "user", "content": [{"type": "text", "text": "看这里"}, {"type": "image_url", "image_url": {"url": "data:x"}}]}]
    original = copy.deepcopy(messages)
    assert gw.chat_with_reasoning({}, "m", messages) == ("ok", "think")
    assert messages == original and len(calls) == 2
    assert isinstance(calls[1]["messages"][0]["content"], str) and "image_url" not in str(calls[1]["messages"])
    assert gw.drain_notices()


@pytest.mark.parametrize("err_text", ["Error code: 400 context length exceeded", "Error code: 400 invalid temperature"])
def test_non_vision_400_does_not_strip_images(monkeypatch: pytest.MonkeyPatch, err_text: str) -> None:
    class Bad(Exception):
        status_code = 400

    calls: list[dict[str, Any]] = []

    def create(**kw: Any) -> Any:
        calls.append(kw)
        if len(calls) == 1:
            raise Bad(err_text)
        return SimpleNamespace(choices=[SimpleNamespace(message={"content": "ok"})])

    monkeypatch.setattr(gw, "make_client", lambda cfg: _fake_client(create))
    messages = [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": "x"}}]}]
    if "context length" in err_text:
        with pytest.raises(Bad):
            gw.chat_with_reasoning({}, "m", messages)
        assert len(calls) == 1
    else:
        assert gw.chat_with_reasoning({}, "m", messages) == ("ok", "")
        assert len(calls) == 2 and _has_image_part(calls[1]["messages"])
    assert gw.drain_notices() == []


def _has_image_part(messages: list[dict[str, Any]]) -> bool:
    return any(isinstance(m["content"], list) for m in messages)


def test_chat_stream_vision_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    gw.drain_notices()
    seen: list[list[dict[str, Any]]] = []

    def create(**kw: Any) -> Any:
        seen.append(kw["messages"])
        if len(seen) == 1:
            raise _vision_400()
        return [
            SimpleNamespace(choices=[SimpleNamespace(delta={"content": "你", "reasoning_content": ""})]),
            SimpleNamespace(choices=[SimpleNamespace(delta={"content": "好", "reasoning_content": ""})]),
        ]

    monkeypatch.setattr(gw, "make_client", lambda *a, **kw: _fake_client(create))
    msgs = [{"role": "user", "content": [{"type": "text", "text": "hi"}, {"type": "image_url", "image_url": {}}]}]
    events = list(gw.chat_stream({}, "m", msgs))
    assert "".join(e["delta"] for e in events if e["type"] == "content") == "你好"
    assert len(seen) == 2 and not _has_image_part(seen[1])
    assert gw.drain_notices()


def test_notices_endpoint_drains(isolated_app: TestClient) -> None:
    gw.record_notice("测试提示")
    assert "测试提示" in gw.recent_notices()
    r = isolated_app.get("/api/core/notices")
    assert r.status_code == 200 and r.json() == {"ok": True, "items": ["测试提示"]}
    assert isolated_app.get("/api/core/notices").json()["items"] == []
