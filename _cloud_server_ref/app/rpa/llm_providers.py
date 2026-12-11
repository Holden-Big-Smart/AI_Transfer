# -*- coding: utf-8 -*-
"""自定义外部模型 API 调用器（支持 OpenAI 兼容与 Anthropic 原生流式协议）。

严格兼容 Python 3.8（仅使用 typing 泛型，按需延迟导入 httpx，严禁泄露 API Key）。
"""

import json
import time
import uuid
from typing import Any, AsyncIterator, Callable, Dict, List, Optional, Tuple

from app.rpa.agy_parser import extract_json_from_response

VALID_PROTOCOLS: Tuple[str, ...] = ("openai", "anthropic")
VALID_ROLE_HINTS: Tuple[str, ...] = ("any", "planner", "worker")


def mask_api_key(raw: str) -> str:
    """将 API Key 脱敏为前 4 + *** + 后 4 格式。"""
    s = (raw or "").strip()
    if not s:
        return ""
    if len(s) <= 8:
        return s[:2] + "***"
    return f"{s[:4]}***{s[-4:]}"


def _scrub_secret(text: str, api_key: str) -> str:
    if not text:
        return ""
    out = str(text)
    key = (api_key or "").strip()
    if key and key in out:
        out = out.replace(key, mask_api_key(key))
    return out


def parse_model_ref(raw_ref: Optional[str]) -> Tuple[str, str]:
    """解析统一模型标识：api:<provider_id> | agy:<model_id> | fallback:<model_id> | 裸 model_id。"""
    clean = (raw_ref or "").strip()
    if not clean or clean.lower() in ("default", "auto"):
        return "default", ""
    low = clean.lower()
    if low.startswith("api:"):
        return "api", clean[4:].strip()
    if low.startswith("agy:"):
        return "agy", clean[4:].strip()
    if low.startswith("fallback:"):
        return "fallback", clean[9:].strip()
    return "raw", clean


def resolve_provider_endpoint(protocol: str, base_url: str) -> str:
    """根据协议自动补齐聊天补全端点路径。"""
    proto = (protocol or "openai").strip().lower()
    base = (base_url or "").strip().rstrip("/")
    if not base:
        return ""
    if proto == "anthropic":
        if base.endswith("/messages"):
            return base
        if base.endswith("/v1"):
            return f"{base}/messages"
        return f"{base}/v1/messages"
    if base.endswith("/chat/completions"):
        return base
    return f"{base}/chat/completions"


def build_openai_payload(
    model_id: str,
    prompt: str,
    images: Optional[List[Dict[str, str]]] = None,
    temperature: float = 0.2,
    stream: bool = True,
    max_tokens: Optional[int] = None,
) -> Dict[str, Any]:
    """构造 OpenAI 兼容 /chat/completions 请求体（支持多模态图片）。"""
    if images:
        content: Any = [{"type": "text", "text": prompt}]
        for img in images:
            mime = str(img.get("mime_type") or "image/png")
            b64 = str(img.get("content_base64") or "")
            if b64:
                content.append(
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:{mime};base64,{b64}"},
                    }
                )
    else:
        content = prompt

    payload: Dict[str, Any] = {
        "model": model_id,
        "messages": [{"role": "user", "content": content}],
        "temperature": temperature,
        "stream": stream,
    }
    if max_tokens is not None and int(max_tokens) > 0:
        payload["max_tokens"] = int(max_tokens)
    return payload


def build_anthropic_payload(
    model_id: str,
    prompt: str,
    images: Optional[List[Dict[str, str]]] = None,
    temperature: float = 0.2,
    stream: bool = True,
    max_tokens: int = 8192,
) -> Dict[str, Any]:
    """构造 Anthropic 原生 /v1/messages 请求体（支持多模态图片）。"""
    blocks: List[Dict[str, Any]] = []
    if images:
        for img in images:
            mime = str(img.get("mime_type") or "image/png")
            b64 = str(img.get("content_base64") or "")
            if b64:
                blocks.append(
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": mime,
                            "data": b64,
                        },
                    }
                )
    blocks.append({"type": "text", "text": prompt})
    return {
        "model": model_id,
        "max_tokens": max(16, int(max_tokens)),
        "temperature": temperature,
        "stream": stream,
        "messages": [{"role": "user", "content": blocks}],
    }


def _build_request_headers(
    protocol: str,
    api_key: str,
    extra_headers: Optional[Dict[str, Any]] = None,
) -> Dict[str, str]:
    proto = (protocol or "openai").strip().lower()
    headers: Dict[str, str] = {"Content-Type": "application/json"}
    if proto == "anthropic":
        headers["x-api-key"] = api_key
        headers["anthropic-version"] = "2023-06-01"
    else:
        headers["Authorization"] = f"Bearer {api_key}"
    if isinstance(extra_headers, dict):
        for k, v in extra_headers.items():
            ks = str(k or "").strip()
            vs = str(v or "").strip()
            if ks and vs and ks.lower() not in ("authorization", "x-api-key", "content-type"):
                headers[ks] = vs
    return headers


def _default_httpx_client_factory(timeout_seconds: float) -> Any:
    import httpx

    return httpx.AsyncClient(timeout=timeout_seconds)


async def stream_custom_provider(
    provider: Dict[str, Any],
    prompt: str,
    images: Optional[List[Dict[str, str]]] = None,
    temperature: float = 0.2,
    timeout_seconds: float = 300.0,
    client_factory: Optional[Callable[[float], Any]] = None,
) -> AsyncIterator[Dict[str, Any]]:
    """流式调用用户配置的外部模型 API，产出与 bridge_hub 一致的 SSE 事件流。"""
    protocol = str(provider.get("protocol") or "openai").strip().lower()
    base_url = str(provider.get("base_url") or "").strip()
    api_key = str(provider.get("api_key") or "").strip()
    model_id = str(provider.get("model_id") or "").strip()
    display_name = str(provider.get("name") or model_id or "custom-api").strip()
    extra_headers = provider.get("extra_headers") if isinstance(provider.get("extra_headers"), dict) else {}

    task_id = f"rpa_api_{uuid.uuid4().hex[:10]}"
    if not base_url or not api_key or not model_id:
        yield {
            "type": "error",
            "task_id": task_id,
            "message": f"自定义模型「{display_name}」缺少 Base URL / API Key / Model ID",
        }
        return

    endpoint = resolve_provider_endpoint(protocol, base_url)
    headers = _build_request_headers(protocol, api_key, extra_headers)
    if protocol == "anthropic":
        payload = build_anthropic_payload(model_id, prompt, images=images, temperature=temperature, stream=True)
    else:
        payload = build_openai_payload(model_id, prompt, images=images, temperature=temperature, stream=True)

    yield {
        "type": "init",
        "task_id": task_id,
        "engine": "custom_api",
        "model": f"{display_name} ({model_id})",
    }

    factory = client_factory or _default_httpx_client_factory
    chunks: List[str] = []
    usage_out: Dict[str, Any] = {}
    started_at = time.monotonic()

    try:
        async with factory(timeout_seconds) as client:
            async with client.stream("POST", endpoint, headers=headers, json=payload) as resp:
                if resp.status_code >= 400:
                    body = await resp.aread()
                    body_txt = _scrub_secret(body.decode("utf-8", errors="replace")[:320], api_key)
                    yield {
                        "type": "error",
                        "task_id": task_id,
                        "message": f"外部模型「{display_name}」请求失败 (HTTP {resp.status_code}): {body_txt}",
                    }
                    return

                async for raw_line in resp.aiter_lines():
                    line = (raw_line or "").strip()
                    if not line or not line.startswith("data:"):
                        continue
                    data_part = line[5:].strip()
                    if not data_part or data_part == "[DONE]":
                        if data_part == "[DONE]":
                            break
                        continue
                    try:
                        obj = json.loads(data_part)
                    except Exception:
                        continue
                    if not isinstance(obj, dict):
                        continue

                    if protocol == "anthropic":
                        ev_type = str(obj.get("type") or "")
                        if ev_type == "content_block_delta":
                            delta_obj = obj.get("delta") if isinstance(obj.get("delta"), dict) else {}
                            if delta_obj.get("type") == "text_delta":
                                txt = str(delta_obj.get("text") or "")
                                if txt:
                                    chunks.append(txt)
                                    yield {"type": "delta", "task_id": task_id, "content": txt}
                        elif ev_type == "message_start":
                            msg_obj = obj.get("message") if isinstance(obj.get("message"), dict) else {}
                            if isinstance(msg_obj.get("usage"), dict):
                                usage_out.update(msg_obj["usage"])
                        elif ev_type == "message_delta":
                            if isinstance(obj.get("usage"), dict):
                                usage_out.update(obj["usage"])
                        elif ev_type == "error":
                            err_obj = obj.get("error") if isinstance(obj.get("error"), dict) else {}
                            err_msg = _scrub_secret(str(err_obj.get("message") or obj), api_key)
                            yield {"type": "error", "task_id": task_id, "message": f"外部模型返回错误: {err_msg}"}
                            return
                    else:
                        if isinstance(obj.get("usage"), dict):
                            usage_out.update(obj["usage"])
                        choices = obj.get("choices") or []
                        if not choices or not isinstance(choices[0], dict):
                            continue
                        delta_obj = choices[0].get("delta") if isinstance(choices[0].get("delta"), dict) else {}
                        txt = str(delta_obj.get("content") or "")
                        if txt:
                            chunks.append(txt)
                            yield {"type": "delta", "task_id": task_id, "content": txt}

        full_text = "".join(chunks)
        yield {
            "type": "done",
            "task_id": task_id,
            "engine": "custom_api",
            "status": "SUCCESS",
            "response": full_text,
            "flow_ir": extract_json_from_response(full_text),
            "usage": usage_out,
            "duration_seconds": round(time.monotonic() - started_at, 3),
        }
    except Exception as exc:
        yield {
            "type": "error",
            "task_id": task_id,
            "message": f"外部模型「{display_name}」调用异常: {_scrub_secret(str(exc), api_key)}",
        }


async def test_custom_provider_connection(
    protocol: str,
    base_url: str,
    api_key: str,
    model_id: str,
    extra_headers: Optional[Dict[str, Any]] = None,
    timeout_seconds: float = 25.0,
    client_factory: Optional[Callable[[float], Any]] = None,
) -> Dict[str, Any]:
    """发送极短探测消息测试外部模型 API 连通性与响应延迟。"""
    proto = (protocol or "openai").strip().lower()
    if proto not in VALID_PROTOCOLS:
        return {"ok": False, "latency_ms": 0, "model_id": model_id, "reply_preview": "", "error": f"不支持的协议: {proto}"}
    endpoint = resolve_provider_endpoint(proto, base_url)
    if not endpoint or not (api_key or "").strip() or not (model_id or "").strip():
        return {
            "ok": False,
            "latency_ms": 0,
            "model_id": model_id,
            "reply_preview": "",
            "error": "请完整填写 Base URL、API Key 与 Model ID",
        }

    headers = _build_request_headers(proto, api_key.strip(), extra_headers)
    probe_prompt = "请仅回复 OK"
    if proto == "anthropic":
        payload = build_anthropic_payload(model_id.strip(), probe_prompt, stream=False, max_tokens=24)
    else:
        payload = build_openai_payload(model_id.strip(), probe_prompt, stream=False, max_tokens=24)

    factory = client_factory or _default_httpx_client_factory
    t0 = time.monotonic()
    try:
        async with factory(timeout_seconds) as client:
            resp = await client.post(endpoint, headers=headers, json=payload)
        latency_ms = int((time.monotonic() - t0) * 1000.0)
        if resp.status_code >= 400:
            err_body = _scrub_secret(resp.text[:280], api_key)
            return {
                "ok": False,
                "latency_ms": latency_ms,
                "model_id": model_id,
                "reply_preview": "",
                "error": f"HTTP {resp.status_code}: {err_body}",
            }
        data = resp.json()
        preview = ""
        if proto == "anthropic":
            blocks = data.get("content") if isinstance(data, dict) else []
            if isinstance(blocks, list):
                preview = "".join(str(b.get("text") or "") for b in blocks if isinstance(b, dict)).strip()
        else:
            choices = data.get("choices") if isinstance(data, dict) else []
            if isinstance(choices, list) and choices and isinstance(choices[0], dict):
                msg_obj = choices[0].get("message") if isinstance(choices[0].get("message"), dict) else {}
                preview = str(msg_obj.get("content") or "").strip()
        return {
            "ok": True,
            "latency_ms": latency_ms,
            "model_id": model_id,
            "reply_preview": preview[:120] or "(已连通)",
            "error": "",
        }
    except Exception as exc:
        latency_ms = int((time.monotonic() - t0) * 1000.0)
        return {
            "ok": False,
            "latency_ms": latency_ms,
            "model_id": model_id,
            "reply_preview": "",
            "error": _scrub_secret(str(exc), api_key),
        }
