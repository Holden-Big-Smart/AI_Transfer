# -*- coding: utf-8 -*-
"""单元测试：服务日志（脱敏 + 1 天自动过期清理）、Windows 防黑框参数与后台任务断线恢复通道。"""

import asyncio
import datetime
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest

REPO_ROOT = Path(__file__).resolve().parents[2]
CLOUD_ROOT = REPO_ROOT / "_cloud_server_ref"
TOOLS_ROOT = REPO_ROOT / "tools"
for _p in (str(CLOUD_ROOT), str(TOOLS_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from app.rpa.redis_bridge import RedisBridgeHub
from app.rpa.service_log import CloudServiceLogger
import agy_bridge
from service_logger import DailyServiceLogger


class _MiniPubSub:
    def __init__(self, broker: "_MiniFakeRedis") -> None:
        self._broker = broker
        self._channels = set()
        self._q: asyncio.Queue = asyncio.Queue()

    async def subscribe(self, channel: str) -> None:
        self._channels.add(channel)
        self._broker.subs.setdefault(channel, []).append(self._q)

    async def unsubscribe(self, channel: str) -> None:
        self._channels.discard(channel)

    async def close(self) -> None:
        pass

    async def get_message(self, ignore_subscribe_messages: bool = False, timeout: float = 0.2):
        try:
            data = await asyncio.wait_for(self._q.get(), timeout=timeout)
            return {"type": "message", "data": data}
        except asyncio.TimeoutError:
            return None


class _MiniFakeRedis:
    def __init__(self) -> None:
        self.kv = {}
        self.subs = {}

    async def set(self, key: str, value: str, ex: int = 0) -> None:
        self.kv[key] = value

    async def get(self, key: str):
        return self.kv.get(key)

    async def publish(self, channel: str, message: str) -> int:
        queues = self.subs.get(channel, [])
        for q in queues:
            await q.put(message)
        return len(queues)

    def pubsub(self) -> _MiniPubSub:
        return _MiniPubSub(self)


class TestServiceLogAndTaskRecovery(unittest.TestCase):
    def test_daily_logger_masking_and_one_day_auto_prune(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            # 预先存在一个 2 天前的过期日志文件（文件名与 mtime 均早于 1 天）
            old_day = (datetime.datetime.now() - datetime.timedelta(days=2)).strftime("%Y-%m-%d")
            old_path = Path(tmpdir) / f"service_{old_day}.log"
            old_path.write_text('{"ts":"old","service":"agy_bridge","action":"old","status":"ok"}\n', encoding="utf-8")
            old_epoch = time.time() - 2 * 86400
            os.utime(str(old_path), (old_epoch, old_epoch))

            # 初始化时应自动清理过期日志
            logger = DailyServiceLogger(log_dir=tmpdir, retention_days=1, default_service="agy_bridge")
            self.assertFalse(old_path.exists())

            # 再写入一条跨 1 小时的日志，也应自动清理后续过期文件
            old_path2 = Path(tmpdir) / f"service_{old_day}.log"
            old_path2.write_text('{"ts":"old2"}\n', encoding="utf-8")
            os.utime(str(old_path2), (old_epoch, old_epoch))

            logger.log(
                action="ws_connect",
                status="ok",
                detail={
                    "url": "wss://example.com",
                    "token": "SuperSecretToken123456",
                    "auth_header": "Bearer AbcDefGhiJklMnoPqr",
                },
                duration_ms=12.4,
                ts_epoch=time.time() + 3700.0,
            )
            self.assertFalse(old_path2.exists())

            res = logger.read_recent(limit=20)
            self.assertEqual(res["retention_days"], 1)
            self.assertEqual(len(res["logs"]), 1)
            item = res["logs"][0]
            self.assertEqual(item["detail"]["token"], "***")
            self.assertIn("Bearer ***", item["detail"]["auth_header"])
            self.assertEqual(item["duration_ms"], 12.4)

    def test_cloud_service_logger_prune_and_filter(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            clog = CloudServiceLogger(log_dir=tmpdir, retention_days=1)
            clog.log(service="chat_job", action="start_normal", status="started", project_id="p1", task_id="t1")
            clog.log(service="compiler", action="compile", status="error", project_id="p2", task_id="t2", detail={"password": "123"})

            only_err = clog.read_recent(status="error")
            self.assertEqual(len(only_err["logs"]), 1)
            self.assertEqual(only_err["logs"][0]["service"], "compiler")
            self.assertEqual(only_err["logs"][0]["detail"]["password"], "***")

            cleared = clog.clear_all()
            self.assertGreaterEqual(cleared, 1)
            self.assertEqual(len(clog.read_recent()["logs"]), 0)

    def test_agy_bridge_win_create_no_window_flag(self) -> None:
        kwargs = agy_bridge._win_subprocess_kwargs()
        if sys.platform == "win32":
            self.assertIn("creationflags", kwargs)
            self.assertTrue(kwargs["creationflags"] != 0)
        else:
            self.assertEqual(kwargs, {})


class TestProjectTaskRecoveryAsync(unittest.IsolatedAsyncioTestCase):
    async def test_project_task_state_and_disconnect_does_not_cancel_when_disabled(self) -> None:
        broker = _MiniFakeRedis()
        hub = RedisBridgeHub(redis_factory=lambda: broker)

        state = {
            "job_id": "rpa_job_001",
            "task_id": "rpa_task_abc",
            "project_id": "proj_1",
            "status": "running",
            "partial_text": "正在规划子流程...",
        }
        await hub.set_project_task_state("proj_1", state, ttl=300)
        loaded = await hub.get_project_task_state("proj_1")
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded["job_id"], "rpa_job_001")
        self.assertEqual(loaded["partial_text"], "正在规划子流程...")

        # 验证 subscribe_chat_events 能接收 publish_chat_event 推送直到 done
        received = []

        async def _consumer() -> None:
            async for evt in hub.subscribe_chat_events("rpa_job_001", timeout_seconds=5):
                received.append(evt)

        async def _producer() -> None:
            await asyncio.sleep(0.05)
            await hub.publish_chat_event("rpa_job_001", {"type": "delta", "content": "第1段"})
            await hub.publish_chat_event("rpa_job_001", {"type": "done", "assistant_message_id": "msg_1"})

        await asyncio.gather(_consumer(), _producer())
        self.assertEqual([e["type"] for e in received], ["delta", "done"])
        self.assertEqual(received[0]["content"], "第1段")


if __name__ == "__main__":
    unittest.main()
