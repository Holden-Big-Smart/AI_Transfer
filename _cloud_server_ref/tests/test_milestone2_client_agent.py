# -*- coding: utf-8 -*-
"""Milestone 2 单元测试：日志裸文本自动加引号、零安装客户机绿色代理 RPC/工程直推/备份、跨 Worker 网关与 6 阶段 Prompt。"""

import asyncio
import base64
import io
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from typing import Any, Dict, List, Optional
import zipfile

REPO_ROOT = Path(__file__).resolve().parents[2]
CLOUD_ROOT = REPO_ROOT / "_cloud_server_ref"
TOOLS_ROOT = REPO_ROOT / "tools"
for p in (str(CLOUD_ROOT), str(TOOLS_ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

from app.rpa.client_agent_hub import ClientAgentHub, build_client_agent_package_zip
from app.rpa.component_registry import build_isearch_node, ensure_python_expr_or_literal, unwrap_triple_nested
from app.rpa.db import init_rpa_tables
from app.rpa.prompts import STAGE_LABELS, build_compact_planner_context, build_rpa_chat_prompt
import dcm_client_agent


class _M2FakePubSub:
    def __init__(self, broker: "_M2FakeRedis") -> None:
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

    async def get_message(self, ignore_subscribe_messages: bool = True, timeout: float = 0.5) -> Optional[Dict[str, Any]]:
        _ = ignore_subscribe_messages
        try:
            return await asyncio.wait_for(self._queue.get(), timeout=timeout)
        except asyncio.TimeoutError:
            return None


class _M2FakeRedis:
    def __init__(self) -> None:
        self._kv: Dict[str, str] = {}
        self._sets: Dict[str, set] = {}
        self._subs: Dict[str, set] = {}

    async def get(self, key: str) -> Optional[str]:
        return self._kv.get(key)

    async def set(self, key: str, val: str, ex: Optional[int] = None) -> bool:
        _ = ex
        self._kv[key] = str(val)
        return True

    async def delete(self, *keys: str) -> int:
        cnt = 0
        for k in keys:
            if k in self._kv:
                del self._kv[k]
                cnt += 1
        return cnt

    async def sadd(self, key: str, *vals: str) -> int:
        s = self._sets.setdefault(key, set())
        before = len(s)
        for v in vals:
            s.add(str(v))
        return len(s) - before

    async def smembers(self, key: str) -> set:
        return set(self._sets.get(key) or set())

    async def srem(self, key: str, *vals: str) -> int:
        s = self._sets.get(key)
        if not s:
            return 0
        removed = 0
        for v in vals:
            if str(v) in s:
                s.remove(str(v))
                removed += 1
        return removed

    async def publish(self, channel: str, data: str) -> int:
        subs = list(self._subs.get(channel) or [])
        for sub in subs:
            await sub._queue.put({"type": "message", "channel": channel, "data": data})
        return len(subs)

    def pubsub(self) -> _M2FakePubSub:
        return _M2FakePubSub(self)


class _FakeWebSocket:
    def __init__(self, handler) -> None:
        self.in_queue: asyncio.Queue = asyncio.Queue()
        self.sent: List[Dict[str, Any]] = []
        self.closed_code: Optional[int] = None
        self._handler = handler

    async def receive_text(self) -> str:
        item = await self.in_queue.get()
        if item is None:
            raise RuntimeError("ws closed")
        return item

    async def send_text(self, raw: str) -> None:
        msg = json.loads(raw)
        self.sent.append(msg)
        if msg.get("type") == "rpc_call":
            reply = await self._handler(msg)
            await self.in_queue.put(json.dumps(reply, ensure_ascii=False))

    async def close(self, code: int = 1000, reason: str = "") -> None:
        _ = reason
        self.closed_code = code
        await self.in_queue.put(None)


class TestMilestone2ClientAgent(unittest.TestCase):
    def test_log_auto_quotes_bare_text_and_preserves_valid_expressions(self) -> None:
        # 1. 裸中文文本自动用引号包裹，防艺赛旗 rpa_str.iprints(...) SyntaxError
        bare = "[Main] 用户在「流程即将启动」弹窗点击取消，流程优雅结束"
        quoted = ensure_python_expr_or_literal(bare)
        self.assertEqual(quoted, repr(bare))

        # 2. 合法 Python 表达式保持原样
        self.assertEqual(ensure_python_expr_or_literal('"[Main] ok"'), '"[Main] ok"')
        self.assertEqual(ensure_python_expr_or_literal("f'[Main] {self.msg}'"), "f'[Main] {self.msg}'")
        self.assertEqual(ensure_python_expr_or_literal("self.init_result"), "self.init_result")

        # 3. 节点编译后 EP_NOUTPUTINFO 内值已被安全加引号
        node = build_isearch_node(
            {
                "id": "log_cancel",
                "type": "log",
                "title": "输出日志",
                "params": {"outputs": [{"value": bare, "mode": 2, "name": "Output"}]},
                "pos": {"x": 100, "y": 100},
            },
            node_tag="20261216175000100001",
            tvar_seed="tvar_20261216175000100002",
        )
        parsed_outs = unwrap_triple_nested(node["NodeProperty"]["EP_INPUT"]["EP_NOUTPUTINFO"])
        self.assertEqual(parsed_outs[0]["value"], repr(bare))

    def test_embedded_asset_byte_identical_and_package_zip_valid(self) -> None:
        src_tools = (REPO_ROOT / "tools" / "dcm_client_agent.py").read_bytes()
        src_asset = (CLOUD_ROOT / "app" / "rpa" / "assets" / "dcm_client_agent.py").read_bytes()
        self.assertEqual(src_tools, src_asset, "assets/dcm_client_agent.py 必须与 tools/dcm_client_agent.py 字节一致")

        pkg_bytes = build_client_agent_package_zip(
            server_ws_url="wss://www.dacsmy.online:8443/api/rpa/ws/client-agent",
            token="TEST_SECRET_TOKEN",
        )
        with zipfile.ZipFile(io.BytesIO(pkg_bytes), "r") as zf:
            names = set(zf.namelist())
            self.assertIn("DCM_ClientAgent/dcm_client_agent.py", names)
            self.assertIn("DCM_ClientAgent/启动客户机代理.bat", names)
            self.assertIn("DCM_ClientAgent/使用说明.txt", names)
            bat_txt = zf.read("DCM_ClientAgent/启动客户机代理.bat").decode("utf-8")
            self.assertIn("ISRPA\\Python\\pythons.exe", bat_txt)
            self.assertIn("TEST_SECRET_TOKEN", bat_txt)

    def test_client_agent_env_probe_sync_backup_and_preserve_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            proj_dir = Path(tmpdir) / "MyMailBot"
            conf_dir = proj_dir / "conf"
            conf_dir.mkdir(parents=True, exist_ok=True)
            (conf_dir / "config.ini").write_text("[mail]\nsend_mode = send\n", encoding="utf-8")
            (proj_dir / "Project.pro").write_text("{}", encoding="utf-8")

            probe = dcm_client_agent.run_env_probe(
                {
                    "pro_dir": str(proj_dir),
                    "target_apps": ["NON_EXISTENT_APP_XYZ"],
                    "target_paths": [str(proj_dir)],
                }
            )
            self.assertTrue(probe["ok"])
            self.assertIn("host", probe)
            self.assertIn("isrpa", probe)
            self.assertTrue(probe["pro_dir_check"]["writable"])
            self.assertTrue(probe["pro_dir_check"]["has_project_pro"])

            # 构造测试原生工程 ZIP（单根目录包裹）
            zbuf = io.BytesIO()
            with zipfile.ZipFile(zbuf, "w") as zf:
                zf.writestr("NewMailProj/Project.pro", '{"ProInfo":{"ProName":"NewMailProj"}}')
                zf.writestr("NewMailProj/Main.seq", '{"LineList":[],"NodeList":[]}')
                zf.writestr("NewMailProj/conf/config.ini", "[mail]\nsend_mode = draft\n")
            zip_b64 = base64.b64encode(zbuf.getvalue()).decode("ascii")

            # 模拟 Studio 未运行时覆盖（自动备份 + 保留本地 config.ini）
            orig_detect = dcm_client_agent.detect_isrpa_installation
            dcm_client_agent.detect_isrpa_installation = lambda custom_dir="": {
                "installed": True,
                "root_dir": r"D:\Program Files (x86)\ISRPA",
                "studio_exe": "",
                "player_exe": "",
                "python_exe": sys.executable,
                "studio_running": False,
                "player_running": False,
                "packages": {},
            }
            try:
                sync_res = dcm_client_agent.sync_native_project_zip(
                    {
                        "zip_base64": zip_b64,
                        "target_dir": str(proj_dir),
                        "preserve_config": True,
                    }
                )
                self.assertTrue(sync_res["ok"], sync_res)
                self.assertTrue(sync_res["config_preserved"])
                self.assertTrue(Path(sync_res["backup_zip"]).exists())
                # 本地原 config.ini 必须未被覆盖，新配置写入 config.ini.latest
                self.assertIn("send_mode = send", (conf_dir / "config.ini").read_text(encoding="utf-8"))
                self.assertIn("send_mode = draft", (conf_dir / "config.ini.latest").read_text(encoding="utf-8"))
                self.assertTrue((proj_dir / "Main.seq").exists())

                # 若 Studio 运行中则安全阻断
                dcm_client_agent.detect_isrpa_installation = lambda custom_dir="": {"studio_running": True}
                blocked = dcm_client_agent.sync_native_project_zip(
                    {"zip_base64": zip_b64, "target_dir": str(proj_dir)}
                )
                self.assertFalse(blocked["ok"])
                self.assertEqual(blocked["code"], "STUDIO_RUNNING")
            finally:
                dcm_client_agent.detect_isrpa_installation = orig_detect

    def test_client_agent_hub_cross_worker_rpc_and_6stage_prompt(self) -> None:
        async def _scenario() -> None:
            broker = _M2FakeRedis()
            hub_worker1 = ClientAgentHub(redis_factory=lambda: broker)
            hub_worker2 = ClientAgentHub(redis_factory=lambda: broker)

            async def _on_rpc(call_msg: Dict[str, Any]) -> Dict[str, Any]:
                return {
                    "type": "rpc_result",
                    "req_id": call_msg["req_id"],
                    "action": call_msg["action"],
                    "result": dcm_client_agent.execute_rpc_action(call_msg["action"], call_msg.get("params")),
                }

            ws = _FakeWebSocket(_on_rpc)
            ws_task = asyncio.ensure_future(
                hub_worker1.handle_agent_websocket(
                    ws,
                    agent_meta={
                        "agent_id": "agent_adsr_01",
                        "hostname": "CUSTOMER-PC-01",
                        "os_user": "eb_ops",
                        "isrpa_dir": r"D:\Program Files (x86)\ISRPA",
                    },
                )
            )
            await asyncio.sleep(0.05)

            agents = await hub_worker2.list_agents()
            self.assertEqual(len(agents), 1)
            self.assertEqual(agents[0]["agent_id"], "agent_adsr_01")

            rpc_res = await hub_worker2.call_agent(
                "agent_adsr_01",
                "env_probe",
                {"target_apps": ["ADSR"]},
                timeout=15,
            )
            self.assertTrue(rpc_res["ok"])
            self.assertEqual(rpc_res["office_and_apps"]["target_apps"][0]["name"], "ADSR")

            await ws.close()
            await ws_task

        asyncio.run(_scenario())

        # 验证 DB 迁移列 + 6 阶段 Prompt 注入实机环境探测摘要
        conn = sqlite3.connect(":memory:")
        init_rpa_tables(conn)
        cols = {row[1] for row in conn.execute("PRAGMA table_info(rpa_projects)").fetchall()}
        self.assertIn("env_probe_report_json", cols)
        self.assertIn("target_agent_id", cols)
        conn.close()

        self.assertIn("env_probe", STAGE_LABELS)
        self.assertEqual(list(STAGE_LABELS.keys())[:3], ["requirements", "env_probe", "planning"])

        fake_proj = {
            "name": "ADSRAuto",
            "pro_dir": "D:/RPA/Project/ADSRAuto",
            "env_probe_report": {
                "probed_at": "2026-12-16 17:50:00",
                "host": {"hostname": "CUSTOMER-PC-01", "os": "Windows", "os_release": "10", "username": "ops"},
                "isrpa": {"installed": True, "root_dir": r"D:\Program Files (x86)\ISRPA", "studio_running": False},
                "office_and_apps": {"target_apps": [{"name": "ADSR", "running": True, "matched_processes": ["ADSR.exe"]}]},
                "summary_checks": [{"status": "ok", "title": "ADSR 就绪", "detail": "运行中"}],
            },
        }
        p_txt = build_rpa_chat_prompt(
            stage="env_probe",
            user_message="评估环境",
            project=fake_proj,
            active_subflow=None,
            configs=[],
            modules=[],
            canvas_scope="main",
        )
        self.assertIn("CUSTOMER-PC-01", p_txt)
        self.assertIn("ADSR.exe", p_txt)

        c_txt = build_compact_planner_context(
            stage="env_probe",
            user_message="评估环境",
            project=fake_proj,
            active_subflow=None,
            configs=[],
            modules=[],
            canvas_scope="main",
        )
        self.assertIn("CUSTOMER-PC-01", c_txt)


if __name__ == "__main__":
    unittest.main()
