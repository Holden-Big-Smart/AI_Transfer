# -*- coding: utf-8 -*-
"""单元测试：自定义外部模型 API 调用器（OpenAI / Anthropic）、编排器提示词与 SQLite 持久化表。"""

import json
from pathlib import Path
import sqlite3
import sys
from typing import Any, AsyncIterator, Dict, List
import unittest

REPO_ROOT = Path(__file__).resolve().parents[2]
CLOUD_ROOT = REPO_ROOT / "_cloud_server_ref"
if str(CLOUD_ROOT) not in sys.path:
    sys.path.insert(0, str(CLOUD_ROOT))

from app.rpa.db import init_rpa_tables
from app.rpa.llm_providers import (
    build_anthropic_payload,
    build_openai_payload,
    mask_api_key,
    parse_model_ref,
    resolve_provider_endpoint,
    stream_custom_provider,
    test_custom_provider_connection,
)
from app.rpa.orchestrator import (
    DIRECT_REPLY_TAG,
    build_orchestrator_planner_prompt,
    build_orchestrator_worker_prompt,
    merge_orchestrator_display_text,
    parse_planner_output,
)


class _FakeStreamResponse:
    def __init__(self, status_code: int, lines: List[str], body_bytes: bytes = b"") -> None:
        self.status_code = status_code
        self._lines = lines
        self._body = body_bytes

    async def __aenter__(self) -> "_FakeStreamResponse":
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        return None

    async def aread(self) -> bytes:
        return self._body

    async def aiter_lines(self) -> AsyncIterator[str]:
        for ln in self._lines:
            yield ln


class _FakePostResponse:
    def __init__(self, status_code: int, json_obj: Dict[str, Any], text: str = "") -> None:
        self.status_code = status_code
        self._json_obj = json_obj
        self.text = text or json.dumps(json_obj, ensure_ascii=False)

    def json(self) -> Dict[str, Any]:
        return self._json_obj


class _FakeAsyncClient:
    def __init__(
        self,
        stream_resp: Any = None,
        post_resp: Any = None,
    ) -> None:
        self._stream_resp = stream_resp
        self._post_resp = post_resp
        self.calls: List[Dict[str, Any]] = []

    async def __aenter__(self) -> "_FakeAsyncClient":
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        return None

    def stream(self, method: str, url: str, headers: Dict[str, str], json: Dict[str, Any]) -> Any:
        self.calls.append({"kind": "stream", "method": method, "url": url, "headers": headers, "json": json})
        return self._stream_resp

    async def post(self, url: str, headers: Dict[str, str], json: Dict[str, Any]) -> Any:
        self.calls.append({"kind": "post", "url": url, "headers": headers, "json": json})
        return self._post_resp


class TestOrchestratorAndProvidersSync(unittest.TestCase):
    def test_db_model_providers_table_idempotent(self) -> None:
        conn = sqlite3.connect(":memory:")
        init_rpa_tables(conn)
        init_rpa_tables(conn)
        conn.execute(
            """
            INSERT INTO rpa_model_providers (id, owner_user_id, name, protocol, base_url, api_key, model_id, role_hint)
            VALUES ('rpa_mp_demo', 'u1', 'DeepSeek-V3', 'openai', 'https://api.deepseek.com/v1', 'sk-demo-12345678', 'deepseek-chat', 'worker')
            """
        )
        conn.commit()
        row = conn.execute("SELECT name, model_id, role_hint FROM rpa_model_providers WHERE id = 'rpa_mp_demo'").fetchone()
        self.assertEqual(row, ("DeepSeek-V3", "deepseek-chat", "worker"))
        conn.close()

    def test_helpers_and_payload_builders(self) -> None:
        self.assertEqual(mask_api_key("sk-1234567890abcd"), "sk-1***abcd")
        self.assertEqual(mask_api_key("short"), "sh***")
        self.assertEqual(parse_model_ref("api:rpa_mp_123"), ("api", "rpa_mp_123"))
        self.assertEqual(parse_model_ref("agy:gemini-4-neon-high"), ("agy", "gemini-4-neon-high"))
        self.assertEqual(parse_model_ref("fallback:qwen-plus"), ("fallback", "qwen-plus"))
        self.assertEqual(parse_model_ref("gemini-3-flash"), ("raw", "gemini-3-flash"))
        self.assertEqual(parse_model_ref(""), ("default", ""))

        self.assertEqual(
            resolve_provider_endpoint("openai", "https://api.deepseek.com/v1"),
            "https://api.deepseek.com/v1/chat/completions",
        )
        self.assertEqual(
            resolve_provider_endpoint("anthropic", "https://api.anthropic.com"),
            "https://api.anthropic.com/v1/messages",
        )

        img = [{"mime_type": "image/png", "content_base64": "AAAA"}]
        oa_payload = build_openai_payload("deepseek-chat", "你好", images=img, stream=True)
        self.assertEqual(oa_payload["model"], "deepseek-chat")
        self.assertIsInstance(oa_payload["messages"][0]["content"], list)
        self.assertEqual(oa_payload["messages"][0]["content"][1]["type"], "image_url")

        an_payload = build_anthropic_payload("claude-sonnet-4", "你好", images=img, stream=True)
        self.assertEqual(an_payload["messages"][0]["content"][0]["type"], "image")
        self.assertEqual(an_payload["messages"][0]["content"][1]["type"], "text")

    def test_orchestrator_prompt_and_parser(self) -> None:
        planner_p = build_orchestrator_planner_prompt("原始上下文", "development", "subflow")
        self.assertIn(DIRECT_REPLY_TAG, planner_p)
        self.assertIn("严禁输出完整 Python 源码", planner_p)

        direct_parsed = parse_planner_output(f"{DIRECT_REPLY_TAG}\n请先确认以下 3 项业务规则。")
        self.assertTrue(direct_parsed["is_direct_reply"])
        self.assertEqual(direct_parsed["brief"], "请先确认以下 3 项业务规则。")

        brief_parsed = parse_planner_output("1. 目标子流程 sf_01_prepare_data\n2. 新增 modules/mail_prep.py")
        self.assertFalse(brief_parsed["is_direct_reply"])
        self.assertIn("sf_01_prepare_data", brief_parsed["brief"])

        worker_p = build_orchestrator_worker_prompt("原始上下文", brief_parsed["brief"], force_flow_ir=False)
        self.assertIn("指挥官执行工单", worker_p)
        self.assertIn("sf_01_prepare_data", worker_p)

        merged = merge_orchestrator_display_text(
            brief_parsed["brief"],
            "已按工单完成模块与画布更新。",
            "gemini-4-neon-high",
            "DeepSeek-V3",
        )
        self.assertIn("🎯 指挥官指令（gemini-4-neon-high）", merged)
        self.assertIn("⚙️ 执行落地（DeepSeek-V3）", merged)
        self.assertIn("已按工单完成模块与画布更新。", merged)


class TestCustomProviderStreamingAsync(unittest.IsolatedAsyncioTestCase):
    async def test_openai_and_anthropic_sse_and_secret_scrubbing(self) -> None:
        # 1. OpenAI SSE 正常流式 + Flow IR 自动提取
        oa_lines = [
            'data: {"choices":[{"delta":{"content":"已完成模块编写。\\n```json\\n{\\"schema_version\\":\\"1.0\\",\\"assistant_reply\\":\\"ok\\"}"}}]}',
            'data: {"choices":[{"delta":{"content":"\\n```"}}],"usage":{"prompt_tokens":120,"completion_tokens":45}}',
            "data: [DONE]",
        ]
        oa_client = _FakeAsyncClient(stream_resp=_FakeStreamResponse(200, oa_lines))
        oa_events: List[Dict[str, Any]] = []
        async for evt in stream_custom_provider(
            provider={
                "name": "DeepSeek-V3",
                "protocol": "openai",
                "base_url": "https://api.deepseek.com/v1",
                "api_key": "sk-secret-openai-9999",
                "model_id": "deepseek-chat",
            },
            prompt="生成代码",
            client_factory=lambda _t: oa_client,
        ):
            oa_events.append(evt)

        self.assertEqual(oa_events[0]["type"], "init")
        self.assertEqual(oa_events[-1]["type"], "done")
        self.assertEqual(oa_events[-1]["flow_ir"]["assistant_reply"], "ok")
        self.assertEqual(oa_events[-1]["usage"]["completion_tokens"], 45)

        # 2. Anthropic SSE 正常流式
        an_lines = [
            'data: {"type":"message_start","message":{"usage":{"input_tokens":80}}}',
            'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"收到指令，"}}',
            'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"开始执行。"}}',
            'data: {"type":"message_delta","usage":{"output_tokens":12}}',
        ]
        an_client = _FakeAsyncClient(stream_resp=_FakeStreamResponse(200, an_lines))
        an_events: List[Dict[str, Any]] = []
        async for evt in stream_custom_provider(
            provider={
                "name": "Claude-API",
                "protocol": "anthropic",
                "base_url": "https://api.anthropic.com",
                "api_key": "sk-ant-secret-8888",
                "model_id": "claude-sonnet-4",
            },
            prompt="你好",
            client_factory=lambda _t: an_client,
        ):
            an_events.append(evt)
        self.assertEqual(an_events[-1]["type"], "done")
        self.assertEqual(an_events[-1]["response"], "收到指令，开始执行。")
        self.assertEqual(an_events[-1]["usage"]["output_tokens"], 12)

        # 3. HTTP 401 报错自动脱敏 API Key
        err_client = _FakeAsyncClient(
            stream_resp=_FakeStreamResponse(401, [], body_bytes=b"Invalid key sk-secret-leak-7777 rejected")
        )
        err_events: List[Dict[str, Any]] = []
        async for evt in stream_custom_provider(
            provider={
                "name": "BadKey",
                "protocol": "openai",
                "base_url": "https://api.deepseek.com/v1",
                "api_key": "sk-secret-leak-7777",
                "model_id": "deepseek-chat",
            },
            prompt="test",
            client_factory=lambda _t: err_client,
        ):
            err_events.append(evt)
        self.assertEqual(err_events[-1]["type"], "error")
        self.assertNotIn("sk-secret-leak-7777", err_events[-1]["message"])
        self.assertIn("sk-s***7777", err_events[-1]["message"])

        # 4. 连通性探测接口测试
        probe_client = _FakeAsyncClient(
            post_resp=_FakePostResponse(200, {"choices": [{"message": {"content": "OK"}}]})
        )
        probe_res = await test_custom_provider_connection(
            protocol="openai",
            base_url="https://api.deepseek.com/v1",
            api_key="sk-probe-123456",
            model_id="deepseek-chat",
            client_factory=lambda _t: probe_client,
        )
        self.assertTrue(probe_res["ok"])
        self.assertEqual(probe_res["reply_preview"], "OK")


if __name__ == "__main__":
    unittest.main()
