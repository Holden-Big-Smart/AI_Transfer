# -*- coding: utf-8 -*-
"""单元测试：agy stream-json 解析、Redis 跨 Worker 桥接队列/取消/断开兜底、agy_bridge 命令构造。"""

import asyncio
import json
import os
from pathlib import Path
import sys
import unittest
from typing import Any, Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parents[2]
CLOUD_ROOT = REPO_ROOT / "_cloud_server_ref"
TOOLS_ROOT = REPO_ROOT / "tools"
for p in (str(CLOUD_ROOT), str(TOOLS_ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

from app.rpa.agy_parser import AgyStreamAccumulator, export_flow_ir_json_schema, parse_agy_ndjson_line
from app.rpa.redis_bridge import RPA_BRIDGE_ACTIVE_KEY, RedisBridgeHub
import agy_bridge


class _FakePubSub:
    def __init__(self, broker: "_FakeRedis") -> None:
        self._broker = broker
        self._channels: set = set()
        self._queue: asyncio.Queue = asyncio.Queue()

    async def subscribe(self, *channels: str) -> None:
        for ch in channels:
            self._channels.add(ch)
            self._broker._subs.setdefault(ch, set()).add(self)

    async def unsubscribe(self, *channels: str) -> None:
        for ch in channels:
            self._channels.discard(ch)
            subs = self._broker._subs.get(ch)
            if subs:
                subs.discard(self)

    async def close(self) -> None:
        for ch in list(self._channels):
            await self.unsubscribe(ch)

    async def listen(self):
        while True:
            item = await self._queue.get()
            yield item

    async def get_message(self, ignore_subscribe_messages: bool = True, timeout: float = 1.0) -> Optional[Dict[str, Any]]:
        try:
            return await asyncio.wait_for(self._queue.get(), timeout=timeout)
        except asyncio.TimeoutError:
            return None


class _FakeRedis:
    """进程内异步 FakeRedis，模拟多 Uvicorn Worker 共享同一个 Redis 实例。"""

    def __init__(self) -> None:
        self._kv: Dict[str, str] = {}
        self._lists: Dict[str, List[str]] = {}
        self._subs: Dict[str, set] = {}

    async def get(self, key: str) -> Optional[str]:
        return self._kv.get(key)

    async def set(self, key: str, val: str, ex: Optional[int] = None) -> bool:
        self._kv[key] = str(val)
        return True

    async def delete(self, *keys: str) -> int:
        cnt = 0
        for k in keys:
            if k in self._kv:
                del self._kv[k]
                cnt += 1
        return cnt

    async def rpush(self, key: str, val: str) -> int:
        lst = self._lists.setdefault(key, [])
        lst.append(str(val))
        return len(lst)

    async def lpop(self, key: str) -> Optional[str]:
        lst = self._lists.get(key)
        if not lst:
            return None
        return lst.pop(0)

    async def llen(self, key: str) -> int:
        return len(self._lists.get(key) or [])

    async def publish(self, channel: str, data: str) -> int:
        subs = list(self._subs.get(channel) or [])
        for ps in subs:
            await ps._queue.put({"type": "message", "channel": channel, "data": data})
        return len(subs)

    def pubsub(self) -> _FakePubSub:
        return _FakePubSub(self)


class _FakeWebSocket:
    """模拟笔记本与 Worker A 之间的 WebSocket 双向通道。"""

    def __init__(self) -> None:
        self.to_server: asyncio.Queue = asyncio.Queue()
        self.to_client: asyncio.Queue = asyncio.Queue()
        self.closed = False

    async def receive_json(self) -> Dict[str, Any]:
        item = await self.to_server.get()
        if item is None:
            raise RuntimeError("WebSocket closed")
        return item

    async def send_json(self, data: Dict[str, Any]) -> None:
        if self.closed:
            raise RuntimeError("WebSocket closed")
        await self.to_client.put(data)

    async def close(self, code: int = 1000, reason: str = "") -> None:
        if not self.closed:
            self.closed = True
            await self.to_server.put(None)
            await self.to_client.put(None)


class TestAgyParserSync(unittest.TestCase):
    def test_agy_ndjson_4_events_and_accumulator(self) -> None:
        lines = [
            '{"event":"init","conversation_id":"1dc7873e-0001","init":{"cwd":"D:/work","tools":["read"],"permission_mode":"request-review"}}',
            '{"event":"step_update","step_update":{"conversation_id":"1dc7873e-0001","step_index":1,"state":"ACTIVE","step_type":"agent_response","text_delta":"{\\"schema_version\\":\\"1.0\\""}}',
            '{"event":"step_update","step_update":{"conversation_id":"1dc7873e-0001","step_index":1,"state":"DONE","step_type":"agent_response","text_delta":"\\n","duration_seconds":4.89,"usage":{"total_tokens":10542}}}',
            '{"event":"result","result":{"conversation_id":"1dc7873e-0001","status":"SUCCESS","response":"{\\"schema_version\\":\\"1.0\\",\\"assistant_reply\\":\\"ok\\",\\"subflow\\":{\\"subflow_id\\":\\"sf_00\\",\\"name\\":\\"00\\",\\"nodes\\":[],\\"edges\\":[]}}","duration_seconds":4.93,"num_turns":1,"usage":{"total_tokens":10542}}}',
        ]
        self.assertIsNone(parse_agy_ndjson_line("   "))
        self.assertIsNone(parse_agy_ndjson_line("not-json-warning"))

        acc = AgyStreamAccumulator()
        all_events: List[Dict[str, Any]] = []
        for ln in lines:
            all_events.extend(acc.feed_line(ln, task_id="t1"))

        types = [e["type"] for e in all_events]
        self.assertEqual(types, ["init", "delta", "delta", "step_done", "done"])
        self.assertEqual(acc.conversation_id, "1dc7873e-0001")
        done_evt = all_events[-1]
        self.assertEqual(done_evt["flow_ir"]["schema_version"], "1.0")
        self.assertEqual(done_evt["usage"]["total_tokens"], 10542)

    def test_agy_bridge_command_and_schema_tempfile(self) -> None:
        schema = export_flow_ir_json_schema()
        tmp_path = agy_bridge.write_temp_schema_file(schema)
        try:
            self.assertTrue(os.path.exists(tmp_path))
            loaded = json.loads(Path(tmp_path).read_text(encoding="utf-8"))
            self.assertEqual(loaded["title"], "RPAFlowIR_v1")

            cmd = agy_bridge.build_agy_command(
                agy_bin="agy.exe",
                prompt="测试生成",
                conversation_id="conv_123",
                schema_file_path=tmp_path,
                print_timeout="300s",
                model="gemini-4-neon-high",
            )
            self.assertEqual(cmd[0], "agy.exe")
            self.assertIn("--sandbox", cmd)
            self.assertNotIn("--dangerously-skip-permissions", cmd)
            self.assertIn("--model", cmd)
            self.assertIn("gemini-4-neon-high", cmd)
            self.assertIn("--json-schema", cmd)
            self.assertIn(tmp_path, cmd)
            self.assertIn("--conversation", cmd)
            self.assertIn("conv_123", cmd)

            cmd_default = agy_bridge.build_agy_command(
                agy_bin="agy.exe",
                prompt="测试默认",
                model="default",
            )
            self.assertNotIn("--model", cmd_default)
        finally:
            agy_bridge.remove_temp_file(tmp_path)
            self.assertFalse(os.path.exists(tmp_path))

    def test_parse_agy_models_and_usage_output(self) -> None:
        raw_models = (
            "Fetching available models...\n"
            "gemini-4-neon-high\tGemini 4 Neon (High)\n"
            "gemini-pro-orchestrator\tOrchestrator (Carbon)\n"
            "claude-sonnet-5-5-high\tClaude Sonnet 5.5 (High)\n"
            "gemini-4-neon-high\tGemini 4 Neon (High)\n"
        )
        models = agy_bridge.parse_agy_models_output(raw_models)
        self.assertEqual(len(models), 3)
        self.assertEqual(models[0], {"id": "gemini-4-neon-high", "label": "Gemini 4 Neon (High)", "family": "gemini"})
        self.assertEqual(models[1]["family"], "gemini")
        self.assertEqual(models[2]["family"], "claude")

        raw_usage = (
            "Gemini Models\tWeekly Limit Remaining\t88%\t2026-12-14T01:37:51Z\n"
            "Gemini Models\tFive Hour Limit Remaining\t79%\t2026-12-07T11:37:51Z\n"
            "Claude and GPT models\tWeekly Limit Remaining\t100%\t1970-01-01T00:00:00Z\n"
        )
        usage = agy_bridge.parse_agy_usage_output(raw_usage)
        self.assertEqual(len(usage), 3)
        self.assertEqual(usage[0]["family"], "gemini")
        self.assertEqual(usage[0]["window_key"], "weekly")
        self.assertEqual(usage[0]["remaining_pct"], 88)
        self.assertEqual(usage[0]["reset_at"], "2026-12-14T01:37:51Z")
        self.assertEqual(usage[1]["window_key"], "five_hour")
        self.assertEqual(usage[1]["remaining_pct"], 79)
        self.assertEqual(usage[2]["family"], "claude")
        self.assertEqual(usage[2]["reset_at"], "")

    def test_bridge_close_error_classifiers_and_binary_resolution(self) -> None:
        class _FakeWsErr(Exception):
            def __init__(self, code: int, msg: str) -> None:
                super().__init__(msg)
                self.code = code

        self.assertTrue(
            agy_bridge._is_replaced_close_error(
                _FakeWsErr(4009, "received 4009 (private use) Replaced by newer bridge connection")
            )
        )
        self.assertTrue(
            agy_bridge._is_replaced_close_error(
                RuntimeError("received 4009 (private use) Replaced by newer bridge connection")
            )
        )
        self.assertFalse(agy_bridge._is_replaced_close_error(RuntimeError("connection reset by peer")))

        self.assertTrue(agy_bridge._is_auth_close_error(_FakeWsErr(4001, "Invalid bridge token")))
        self.assertTrue(agy_bridge._is_auth_close_error(_FakeWsErr(4003, "not configured")))
        self.assertFalse(agy_bridge._is_auth_close_error(_FakeWsErr(4009, "replaced")))

        self.assertEqual(agy_bridge.resolve_agy_binary("C:/custom/agy.exe"), "C:/custom/agy.exe")
        old_env = os.environ.get("AGY_BIN")
        try:
            os.environ["AGY_BIN"] = "D:/tools/agy.exe"
            self.assertEqual(agy_bridge.resolve_agy_binary(None), "D:/tools/agy.exe")
        finally:
            if old_env is None:
                os.environ.pop("AGY_BIN", None)
            else:
                os.environ["AGY_BIN"] = old_env


class TestAgyParserAndRedisBridge(unittest.IsolatedAsyncioTestCase):

    async def test_cross_worker_dispatch_queue_cancel_and_disconnect(self) -> None:
        shared_redis = _FakeRedis()
        # 模拟两个独立进程内的 RedisBridgeHub（Worker A 持有 WS，Worker B 处理 HTTP/SSE）
        worker_a = RedisBridgeHub(redis_factory=lambda: shared_redis)
        worker_b = RedisBridgeHub(redis_factory=lambda: shared_redis)

        # 未连时 Worker B 查询状态应离线
        st0 = await worker_b.get_status()
        self.assertFalse(st0["online"])

        ws = _FakeWebSocket()
        ws_task = asyncio.create_task(
            worker_a.handle_bridge_websocket(ws, bridge_meta={"hostname": "laptop-1", "agy_version": "1.5.25"})
        )
        await asyncio.sleep(0.05)

        st1 = await worker_b.get_status()
        self.assertTrue(st1["online"])
        self.assertEqual(st1["bridge"]["hostname"], "laptop-1")

        # Worker B 发起任务 1（Worker A 经 Redis 接单并发往笔记本 WS）
        collected_1: List[Dict[str, Any]] = []

        async def run_sse_1() -> None:
            async for evt in worker_b.dispatch_and_stream(prompt="生成子流程", user_id="u1"):
                collected_1.append(evt)

        sse_task_1 = asyncio.create_task(run_sse_1())
        ws_msg = await asyncio.wait_for(ws.to_client.get(), timeout=2.0)
        self.assertEqual(ws_msg["type"], "run_task")
        tid1 = ws_msg["task_id"]

        # 在任务 1 运行期间，Worker B 再发任务 2 -> 验证 Option A 串行排队
        collected_2: List[Dict[str, Any]] = []

        async def run_sse_2() -> None:
            async for evt in worker_b.dispatch_and_stream(prompt="排队任务2", user_id="u2"):
                collected_2.append(evt)

        sse_task_2 = asyncio.create_task(run_sse_2())
        await asyncio.sleep(0.05)
        self.assertEqual(collected_2[0]["type"], "queued")
        self.assertEqual(collected_2[0]["position"], 1)
        tid2 = collected_2[0]["task_id"]

        # Worker B 跨进程取消正在排队的任务 2
        cancel_res = await worker_b.cancel_task(tid2, requester_user={"id": "u2", "role": "user"})
        self.assertTrue(cancel_res["ok"])
        await asyncio.wait_for(sse_task_2, timeout=2.0)
        self.assertEqual(collected_2[-1]["type"], "cancelled")

        # 笔记本回传任务 1 的 stream-json 行与 task_done
        await ws.to_server.put(
            {
                "type": "agy_line",
                "task_id": tid1,
                "line": '{"event":"init","conversation_id":"conv_99","init":{"permission_mode":"request-review"}}',
            }
        )
        await ws.to_server.put(
            {
                "type": "agy_line",
                "task_id": tid1,
                "line": '{"event":"result","result":{"conversation_id":"conv_99","status":"SUCCESS","response":"{\\"schema_version\\":\\"1.0\\",\\"assistant_reply\\":\\"完成\\",\\"subflow\\":{\\"subflow_id\\":\\"sf_00\\",\\"name\\":\\"00\\",\\"nodes\\":[],\\"edges\\":[]}}"}}',
            }
        )
        await ws.to_server.put({"type": "task_done", "task_id": tid1})
        await asyncio.wait_for(sse_task_1, timeout=2.0)

        self.assertEqual([e["type"] for e in collected_1], ["queued", "started", "init", "done"])
        self.assertEqual(collected_1[-1]["conversation_id"], "conv_99")

        # 测试执行中跨 Worker 取消 + 桥接断开防误删新连接
        collected_3: List[Dict[str, Any]] = []

        async def run_sse_3() -> None:
            async for evt in worker_b.dispatch_and_stream(prompt="任务3", user_id="u1"):
                collected_3.append(evt)

        sse_task_3 = asyncio.create_task(run_sse_3())
        ws_msg3 = await asyncio.wait_for(ws.to_client.get(), timeout=2.0)
        tid3 = ws_msg3["task_id"]

        await worker_b.cancel_task(tid3, requester_user={"id": "u1", "role": "user"})
        cancel_ws_cmd = await asyncio.wait_for(ws.to_client.get(), timeout=2.0)
        self.assertEqual(cancel_ws_cmd["type"], "cancel_task")
        self.assertEqual(cancel_ws_cmd["task_id"], tid3)

        # 模拟笔记本断线前未发送 task_cancelled -> Worker B 的 SSE 必须收到离线中止错误而不挂死
        await ws.close()
        await asyncio.wait_for(ws_task, timeout=2.0)
        await asyncio.wait_for(sse_task_3, timeout=2.0)
        self.assertEqual(collected_3[-1]["type"], "error")
        self.assertTrue(collected_3[-1]["offline"])
        self.assertIsNone(await shared_redis.get(RPA_BRIDGE_ACTIVE_KEY))

    async def test_old_bridge_close_does_not_delete_new_bridge_key(self) -> None:
        shared_redis = _FakeRedis()
        worker_a = RedisBridgeHub(redis_factory=lambda: shared_redis)
        worker_b = RedisBridgeHub(redis_factory=lambda: shared_redis)

        ws_old = _FakeWebSocket()
        t_old = asyncio.create_task(worker_a.handle_bridge_websocket(ws_old, {"hostname": "old"}))
        await asyncio.sleep(0.03)

        ws_new = _FakeWebSocket()
        t_new = asyncio.create_task(worker_b.handle_bridge_websocket(ws_new, {"hostname": "new"}))
        await asyncio.sleep(0.05)

        # old 被踢下线后，Redis 中仍应保留 new 的活跃记录
        await asyncio.wait_for(t_old, timeout=2.0)
        st = await worker_a.get_status()
        self.assertTrue(st["online"])
        self.assertEqual(st["bridge"]["hostname"], "new")

        await ws_new.close()
        await asyncio.wait_for(t_new, timeout=2.0)

    async def test_heartbeat_models_quota_and_model_forwarding(self) -> None:
        shared_redis = _FakeRedis()
        worker_a = RedisBridgeHub(redis_factory=lambda: shared_redis)
        worker_b = RedisBridgeHub(redis_factory=lambda: shared_redis)

        ws = _FakeWebSocket()
        ws_task = asyncio.create_task(
            worker_a.handle_bridge_websocket(ws, bridge_meta={"hostname": "laptop-q", "agy_version": "1.5.25"})
        )
        await asyncio.sleep(0.05)

        await ws.to_server.put(
            {
                "type": "heartbeat",
                "hostname": "laptop-q",
                "agy_version": "1.5.25",
                "available_models": [
                    {"id": "gemini-4-neon-high", "label": "Gemini 4 Neon (High)", "family": "gemini"}
                ],
                "quota": [
                    {
                        "group": "Gemini Models",
                        "family": "gemini",
                        "window_key": "five_hour",
                        "window_label": "Five Hour Limit Remaining",
                        "remaining_pct": 79,
                        "reset_at": "2026-12-07T11:37:51Z",
                    }
                ],
                "quota_updated_at": 1796630000,
            }
        )
        pong_msg = await asyncio.wait_for(ws.to_client.get(), timeout=2.0)
        self.assertEqual(pong_msg["type"], "pong")

        status = await worker_b.get_status()
        self.assertEqual(len(status["available_models"]), 1)
        self.assertEqual(status["available_models"][0]["id"], "gemini-4-neon-high")
        self.assertEqual(status["quota"][0]["remaining_pct"], 79)
        self.assertEqual(status["quota_updated_at"], 1796630000)

        await worker_b.request_meta_refresh()
        refresh_cmd = await asyncio.wait_for(ws.to_client.get(), timeout=2.0)
        self.assertEqual(refresh_cmd["type"], "refresh_meta")

        collected: List[Dict[str, Any]] = []

        async def run_sse() -> None:
            async for evt in worker_b.dispatch_and_stream(
                prompt="测试模型透传",
                user_id="u1",
                model="gemini-4-neon-high",
            ):
                collected.append(evt)

        sse_task = asyncio.create_task(run_sse())
        run_cmd = await asyncio.wait_for(ws.to_client.get(), timeout=2.0)
        self.assertEqual(run_cmd["type"], "run_task")
        self.assertEqual(run_cmd["model"], "gemini-4-neon-high")
        await ws.to_server.put({"type": "task_done", "task_id": run_cmd["task_id"]})
        await asyncio.wait_for(sse_task, timeout=2.0)

        await ws.close()
        await asyncio.wait_for(ws_task, timeout=2.0)


if __name__ == "__main__":
    unittest.main()
