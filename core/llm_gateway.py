"""core.llm_gateway：统一 OpenAI / Magpie 兼容网关（融合 compliance 与 standard-diff 最佳实践）。

支持：
- Magpie `provider/model` 与 `group/provider/model` 路由模型名剥离标准化
- `text_only` 纯文本配置与模型判定
- 推理模型（deepseek-reasoner / r1 / o1 / o3 / o4）自动省略 temperature
- `extract_delta_parts` 同时提取正文与 reasoning_content
- `extract_json` / `extract_generic_json` 剥离 `<think>`、代码围栏与尾随逗号
- `openai >= 2.x/3.x`（`httpx2`）流式超时对象自适应兜底
"""
from __future__ import annotations

import json
import re
import time
from typing import Any, Iterator

import httpx

try:
    import openai
    from openai import OpenAI
except Exception:  # pragma: no cover - optional fallback if openai SDK not installed
    openai = None  # type: ignore[assignment]
    OpenAI = None  # type: ignore[assignment]

LLM_TIMEOUT = 600
BATCH_STALL_TIMEOUT = 45.0


class CheckAbortedError(Exception):
    """任务被用户主动中止。"""


class BatchStallTimeoutError(Exception):
    """单批连续无新数据超时。"""


class LLMConfigError(Exception):
    """API 配置缺失或上游返回可操作错误。"""


def normalize_base_url(base_url: str) -> str:
    return str(base_url or "").strip().rstrip("/")


def normalize_model_name(model: str) -> str:
    """标准化网关模型名，剥离 provider/ 或 group/provider/ 等前缀。"""
    m = (model or "").strip().lower()
    if not m:
        return ""
    if "/" in m:
        m = m.rsplit("/", 1)[-1].strip()
    return m


def is_text_only_model(
    base_url: str = "",
    model: str = "",
    config_flags: dict[str, Any] | None = None,
) -> bool:
    """判断当前配置/模型是否为纯文本（无视觉）模型。"""
    if isinstance(config_flags, dict) and config_flags.get("text_only"):
        return True
    base = (base_url or (config_flags or {}).get("base_url") or "").strip().lower()
    if "api.deepseek.com" in base:
        return True
    raw_m = (model or (config_flags or {}).get("model") or "").strip().lower()
    m = normalize_model_name(raw_m)
    if not m:
        return False
    if m in ("deepseek-chat", "deepseek-reasoner", "deepseek-r1"):
        return True
    if m.startswith(("deepseek-chat-", "deepseek-reasoner-", "deepseek-r1-")):
        return True
    return False


def is_reasoner_model(model: str) -> bool:
    """判断是否为推理模型（deepseek-reasoner / r1 / o1 / o3 / o4）。"""
    m = normalize_model_name(model)
    if not m:
        return False
    return (
        "reasoner" in m
        or "deepseek-r1" in m
        or m.endswith("-r1")
        or m in ("o1", "o3", "o4-mini")
        or m.startswith(("o1-", "o3-", "o4-"))
    )


def build_chat_kwargs(
    cfg: dict[str, Any] | None,
    model: str,
    messages: list[dict[str, Any]],
    stream: bool = False,
    temperature: float | None = 0.1,
) -> dict[str, Any]:
    """构造 OpenAI 兼容请求参数，推理模型自动省略受限参数。"""
    kw: dict[str, Any] = {"model": str(model or "").strip(), "messages": messages, "stream": bool(stream)}
    if not is_reasoner_model(model) and temperature is not None:
        kw["temperature"] = temperature
    return kw


def extract_delta_parts(delta: Any) -> tuple[str, str]:
    """从流式 delta 对象或 dict 中同时提取 (content, reasoning_content)。"""
    if delta is None:
        return "", ""
    if isinstance(delta, dict):
        content = delta.get("content") or ""
        if isinstance(content, list):
            content = "".join(
                str(b.get("text") or "") if isinstance(b, dict) else str(b or "")
                for b in content
            )
        reasoning = delta.get("reasoning_content") or delta.get("reasoning") or ""
        return str(content), str(reasoning)
    content = getattr(delta, "content", None) or ""
    if isinstance(content, list):
        content = "".join(
            str(b.get("text") or "") if isinstance(b, dict) else str(b or "")
            for b in content
        )
    reasoning = getattr(delta, "reasoning_content", None) or getattr(delta, "reasoning", None) or ""
    if not reasoning:
        extra = getattr(delta, "model_extra", None) or {}
        if isinstance(extra, dict):
            reasoning = extra.get("reasoning_content") or extra.get("reasoning") or ""
    return str(content), str(reasoning)


def extract_message_parts(message: Any) -> tuple[str, str]:
    """从非流式 message 对象或 dict 中同时提取 (content, reasoning_content)。"""
    return extract_delta_parts(message)


def _http_timeout(stall_timeout: float) -> Any:
    """构造与当前 openai SDK 内部 HTTP 客户端匹配的 Timeout 对象（兼容 openai 3.x httpx2）。"""
    try:
        import openai._base_client as _bc  # type: ignore[import-not-found]

        mod = getattr(_bc, "httpx2", None) or getattr(_bc, "httpx", None)
        if mod is not None and hasattr(mod, "Timeout"):
            return mod.Timeout(connect=20.0, read=float(stall_timeout), write=30.0, pool=10.0)
    except Exception:
        pass
    try:
        return httpx.Timeout(connect=20.0, read=float(stall_timeout), write=30.0, pool=10.0)
    except Exception:
        return float(stall_timeout)


def _timeout_error_types() -> tuple[type[BaseException], ...]:
    types: list[type[BaseException]] = [httpx.ReadTimeout, httpx.TimeoutException]
    if openai is not None and hasattr(openai, "APITimeoutError"):
        types.insert(0, openai.APITimeoutError)
    try:
        import httpx2  # type: ignore[import-not-found]

        types.extend([httpx2.ReadTimeout, httpx2.TimeoutException])
    except Exception:
        pass
    return tuple(types)


def make_client(cfg: dict[str, Any], timeout: Any = LLM_TIMEOUT, max_retries: int = 1) -> Any:
    if OpenAI is None:
        raise LLMConfigError("未安装 openai SDK，请先执行 pip install -r requirements.txt")
    return OpenAI(
        base_url=normalize_base_url(cfg.get("base_url", "")),
        api_key=cfg.get("api_key") or "sk-no-key",
        timeout=timeout,
        max_retries=max_retries,
    )


def translate_http_error(exc_or_status: Any, body: str = "") -> str:
    """将 HTTP 状态码或异常转为中文可操作提示。"""
    if isinstance(exc_or_status, int):
        code = exc_or_status
        detail = ""
        if body:
            try:
                parsed = json.loads(body)
                msg = (parsed.get("error") or {}).get("message") or parsed.get("message") or ""
                if msg:
                    detail = f"（{str(msg)[:140]}）"
            except Exception:
                pass
        if code in (401, 403):
            return f"API Key 无效或无权访问该模型，请在【全局设置】检查密钥{detail}"
        if code == 404:
            return f"接口地址或所选模型不存在，请检查 Base URL（通常以 /v1 结尾）与模型 ID{detail}"
        if code == 429:
            return f"API 请求频率超限或额度不足（429），请稍后重试{detail}"
        if code >= 500:
            return f"上游大模型服务暂时不可用（HTTP {code}），请稍后重试{detail}"
        return f"API 请求被拒绝（HTTP {code}）{detail}"
    return friendly_error(exc_or_status)


def friendly_error(e: Exception) -> str:
    msg = str(e)[:600]
    if isinstance(e, BatchStallTimeoutError):
        return str(e)
    if isinstance(e, _timeout_error_types()):
        return "请求超时：模型长时间未返回新数据。建议重试失败批次或缩小页码范围。"
    if openai is not None:
        if isinstance(e, openai.APIConnectionError):
            return "无法连接到 API 服务：请检查 Base URL、网络/代理或本地 Magpie 服务是否已启动。"
        if isinstance(e, openai.AuthenticationError):
            return "API Key 无效或已过期（401），请到【全局设置】中检查。"
        if isinstance(e, openai.PermissionDeniedError):
            return f"无权限访问（403）：{msg}"
        if isinstance(e, openai.NotFoundError):
            return f"地址或模型不存在（404）：Base URL 通常需以 /v1 结尾。原始信息：{msg}"
        if isinstance(e, openai.RateLimitError):
            return f"请求过于频繁或额度不足（429）：{msg}"
        if isinstance(e, openai.BadRequestError):
            return f"请求被模型服务拒绝（400）：可能是纯文本模型收到图片或超出上下文长度。原始信息：{msg}"
        if isinstance(e, openai.APIStatusError):
            return f"API 服务返回错误（{e.status_code}）：{msg}"
    if isinstance(e, httpx.ConnectError):
        return "无法连接到 API 服务器，请检查 Base URL 或本地网关服务。"
    return f"调用失败：{msg}"


def _build_headers(api_key: str) -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    key = str(api_key or "").strip()
    if key:
        headers["Authorization"] = f"Bearer {key}"
    return headers


def list_models(cfg: dict[str, Any]) -> list[str]:
    base_url = normalize_base_url(cfg.get("base_url", ""))
    if not base_url:
        raise LLMConfigError("Base URL 不能为空")
    if OpenAI is not None:
        try:
            return sorted({m.id for m in make_client(cfg, timeout=30).models.list() if getattr(m, "id", None)})
        except Exception:
            pass
    # httpx 兜底（兼容部分仅实现 /models 的自定义网关）
    with httpx.Client(timeout=20.0) as client:
        resp = client.get(f"{base_url}/models", headers=_build_headers(cfg.get("api_key", "")))
        if resp.status_code >= 400:
            raise LLMConfigError(translate_http_error(resp.status_code, resp.text))
        payload = resp.json()
    data = payload.get("data") if isinstance(payload, dict) else payload
    if not isinstance(data, list):
        return []
    return sorted({str(m.get("id")).strip() for m in data if isinstance(m, dict) and m.get("id")})


def test_connection(cfg: dict[str, Any]) -> dict[str, Any]:
    t0 = time.perf_counter()
    try:
        models = list_models(cfg)
        return {
            "ok": True,
            "latency_ms": round((time.perf_counter() - t0) * 1000),
            "models": models[:200],
            "message": f"连接成功，可用模型 {len(models)} 个",
        }
    except Exception as e:
        return {
            "ok": False,
            "latency_ms": round((time.perf_counter() - t0) * 1000),
            "models": [],
            "message": friendly_error(e),
        }


def chat_with_reasoning(
    cfg: dict[str, Any],
    model: str,
    messages: list[dict[str, Any]],
    temperature: float | None = 0.1,
) -> tuple[str, str]:
    client = make_client(cfg)
    kw = build_chat_kwargs(cfg, model, messages, stream=False, temperature=temperature)
    try:
        r = client.chat.completions.create(**kw)
    except Exception as e:
        if openai is not None and isinstance(e, openai.BadRequestError):
            if "temperature" in str(e).lower() or "response_format" in str(e).lower():
                kw.pop("temperature", None)
                kw.pop("response_format", None)
                r = client.chat.completions.create(**kw)
            else:
                raise
        else:
            raise
    if not getattr(r, "choices", None):
        return "", ""
    return extract_message_parts(r.choices[0].message)


def chat_stream(
    cfg: dict[str, Any],
    model: str,
    messages: list[dict[str, Any]],
    stall_timeout: float = BATCH_STALL_TIMEOUT,
    cancel_event: Any = None,
    temperature: float | None = 0.1,
) -> Iterator[dict[str, str]]:
    """流式调用 LLM，支持无新数据超时判定、reasoning_content 解析与主动中止。"""
    timeout = _http_timeout(stall_timeout)
    timeout_errors = _timeout_error_types()
    client = make_client(cfg, timeout=timeout, max_retries=0)
    kw = build_chat_kwargs(cfg, model, messages, stream=True, temperature=temperature)
    try:
        stream = client.chat.completions.create(**kw)
    except Exception as e:
        if isinstance(e, timeout_errors):
            raise BatchStallTimeoutError(f"单批连续 {int(stall_timeout)} 秒无响应，已自动判定超时") from e
        if openai is not None and isinstance(e, openai.BadRequestError):
            if "temperature" in str(e).lower() or "response_format" in str(e).lower():
                kw.pop("temperature", None)
                kw.pop("response_format", None)
                stream = client.chat.completions.create(**kw)
            else:
                raise
        else:
            raise

    last_data_at = time.monotonic()
    try:
        for chunk in stream:
            if cancel_event is not None and cancel_event.is_set():
                raise CheckAbortedError("用户已中止任务")
            now_t = time.monotonic()
            if now_t - last_data_at > stall_timeout:
                raise BatchStallTimeoutError(f"单批连续 {int(stall_timeout)} 秒无新数据返回，已判定超时")
            if not getattr(chunk, "choices", None):
                continue
            delta = chunk.choices[0].delta
            content, reasoning = extract_delta_parts(delta)
            if reasoning:
                last_data_at = now_t
                yield {"type": "reasoning", "delta": reasoning}
            if content:
                last_data_at = now_t
                yield {"type": "content", "delta": content}
    except timeout_errors as e:
        raise BatchStallTimeoutError(f"单批连续 {int(stall_timeout)} 秒无新数据返回，已判定超时") from e
    finally:
        try:
            stream.close()
        except Exception:
            pass


def extract_json(text: str) -> Any | None:
    """从模型输出中容错提取 JSON 对象或数组（剥离 `<think>`、代码围栏与尾随逗号）。"""
    if not text:
        return None
    t = re.sub(r"<think>.*?</think>", "", str(text), flags=re.S).strip()
    cands: list[str] = [m.group(1) for m in re.finditer(r"```(?:json|JSON)?\s*(.*?)```", t, re.S)]
    i, j = t.find("{"), t.rfind("}")
    if i != -1 and j > i:
        cands.append(t[i : j + 1])
    ai, aj = t.find("["), t.rfind("]")
    if ai != -1 and aj > ai:
        cands.append(t[ai : aj + 1])
    cands.append(t)
    for c in cands:
        for s in (c, re.sub(r",\s*([}\]])", r"\1", c)):
            try:
                parsed = json.loads(s)
            except Exception:
                continue
            if isinstance(parsed, (dict, list)):
                return parsed
    return None


def extract_generic_json(text: str) -> dict[str, Any] | None:
    """仅提取 JSON dict 对象。"""
    parsed = extract_json(text)
    return parsed if isinstance(parsed, dict) else None
