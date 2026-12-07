# -*- coding: utf-8 -*-
"""单元测试：Phase 4 UIA 元素拾取脱敏、艺赛旗 EP_CONTROL_PATH 编译兼容与本地代理协议。"""

import json
from pathlib import Path
import struct
import sys
import unittest
from unittest.mock import MagicMock

REPO_ROOT = Path(__file__).resolve().parents[2]
CLOUD_ROOT = REPO_ROOT / "_cloud_server_ref"
TOOLS_ROOT = REPO_ROOT / "tools"
for _p in (str(CLOUD_ROOT), str(TOOLS_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from app.rpa.flow_builder import compile_flow_ir
import uia_capturer
import remote_control_agent


class TestPhase4UiaCapturer(unittest.TestCase):
    def test_sanitize_text_for_uia_masks_sensitive_tokens(self) -> None:
        raw = r"账单 - ops@bank.com - 账号 62220210011223344 - 路径 D:\Users\Alice\secret.xlsx - password=TopSecret9"
        safe, warns = uia_capturer.sanitize_text_for_uia(raw)
        self.assertNotIn("ops@bank.com", safe)
        self.assertNotIn("62220210011223344", safe)
        self.assertNotIn(r"D:\Users\Alice\secret.xlsx", safe)
        self.assertNotIn("TopSecret9", safe)
        self.assertIn("{{email}}", safe)
        self.assertIn("{{account}}", safe)
        self.assertIn("{{path}}", safe)
        self.assertIn("{{secret}}", safe)
        self.assertGreaterEqual(len(warns), 4)

    def test_build_control_path_and_compile_uia_nodes(self) -> None:
        payload = uia_capturer.format_captured_payload(
            chain=[
                {
                    "ControlType": 50032,
                    "ClassName": "OMain",
                    "AutomationId": "",
                    "Name": r"Net_Down_Report - C:\Private\db.accdb",
                    "FrameworkId": "Win32",
                    "Index": 0,
                },
                {
                    "ControlType": 50000,
                    "ClassName": "Button",
                    "AutomationId": "btnImport",
                    "Name": "Import Interface File",
                    "FrameworkId": "Win32",
                    "Index": 1,
                },
            ],
            process_name="MSACCESS.EXE",
            window_class="OMain",
            window_title=r"Net_Down_Report - C:\Private\db.accdb",
            bounding_rect={"left": 100, "top": 200, "right": 260, "bottom": 236},
            capture_backend="UIA COM",
        )
        self.assertEqual(payload["process_name"], "MSACCESS.EXE")
        self.assertEqual(payload["control_type"], "Button")
        self.assertNotIn(r"C:\Private\db.accdb", payload["window_title"])
        self.assertEqual(len(payload["control_path"]), 2)
        self.assertEqual(payload["control_path"][0]["ProcessName"], "MSACCESS.EXE")
        self.assertEqual(payload["control_path"][1]["ControlType"], "Button")
        self.assertEqual(payload["control_path"][1]["AutomationId"], "btnImport")

        compiled = compile_flow_ir(
            {
                "subflow": {
                    "subflow_id": "sf_02_uia",
                    "name": "02_UIA交互测试",
                    "nodes": [
                        {
                            "id": "n1",
                            "type": "uia_click",
                            "title": f"UIA点击 - {payload['name']}",
                            "params": {
                                "control_path": payload["control_path"],
                                "window_class": payload["window_class"],
                                "window_title": payload["window_title"],
                            },
                            "pos": {"x": 160, "y": 140},
                        },
                        {
                            "id": "n2",
                            "type": "uia_gettext",
                            "title": "UIA获取文本",
                            "params": {
                                "control_path": payload["control_path"],
                                "window_class": payload["window_class"],
                                "window_title": payload["window_title"],
                            },
                            "pos": {"x": 380, "y": 140},
                        },
                    ],
                    "edges": [
                        {
                            "source": "n1",
                            "source_pin": "EPin_Flow_Out",
                            "target": "n2",
                            "target_pin": "EPin_Flow_In",
                            "kind": "flow",
                        }
                    ],
                }
            },
            pro_dir="D:/RPA/Project/NewBot",
        )
        nodes = compiled["flow_copy"]["data"]["NodeList"]
        self.assertEqual(len(nodes), 2)
        self.assertEqual(nodes[0]["NodeUI"]["NodeSubType"], "EnumWidget_CSUIA_MouseClick_v2")
        self.assertEqual(nodes[1]["NodeUI"]["NodeSubType"], "EnumWidget_CSUIA_GetText")
        self.assertIn("EP_CONTROL_PATH", nodes[0]["NodeProperty"]["EP_CONTROL"])

    def test_remote_agent_ws_frame_and_uia_commands(self) -> None:
        raw_msg = json.dumps({"type": "pong", "version": "2.0"}).encode("utf-8")
        frame = remote_control_agent._build_ws_frame(raw_msg, opcode=0x1)
        self.assertEqual(frame[0], 0x81)
        length_byte = frame[1]
        self.assertEqual(length_byte, len(raw_msg))
        self.assertEqual(frame[2:], raw_msg)

        # 大载荷 (>125 字节) 使用 16 位长度帧头
        long_msg = ("A" * 200).encode("utf-8")
        long_frame = remote_control_agent._build_ws_frame(long_msg, opcode=0x1)
        self.assertEqual(long_frame[1], 126)
        self.assertEqual(struct.unpack("!H", long_frame[2:4])[0], 200)

        # 验证 ping / get_capabilities / set_capture_mode 命令分发
        injector = MagicMock()
        logs = []
        server = remote_control_agent.LocalControlServer(
            injector=injector,
            on_log=logs.append,
            on_conn_change=lambda _: None,
        )
        sent_payloads = []
        server._reply_to = lambda _w, payload: sent_payloads.append(("reply", payload))
        server.broadcast_json = lambda payload: sent_payloads.append(("broadcast", payload))

        server._dispatch_command(json.dumps({"t": "ping"}))
        server._dispatch_command(json.dumps({"t": "get_capabilities"}))
        server._dispatch_command(json.dumps({"t": "set_capture_mode", "enabled": False}))

        self.assertEqual(sent_payloads[0][1]["type"], "pong")
        self.assertTrue(sent_payloads[0][1]["uia_supported"])
        self.assertEqual(sent_payloads[1][1]["type"], "capabilities")
        self.assertEqual(sent_payloads[1][1]["capture_hotkey"], "Ctrl+Alt+Shift+C")
        self.assertFalse(server.capture_mode_enabled)
        self.assertEqual(sent_payloads[2][1]["type"], "capture_mode_changed")
        self.assertFalse(sent_payloads[2][1]["enabled"])

    @unittest.skipUnless(sys.platform == "win32", "Windows-only live UIA smoke check")
    def test_live_capture_at_point_on_windows(self) -> None:
        # 即使在无交互窗体/多线程下也应稳定返回标准化结构且不崩溃
        res = uia_capturer.capture_element_at_point(10, 10)
        self.assertIsInstance(res.get("control_path"), list)
        self.assertGreaterEqual(len(res["control_path"]), 1)
        self.assertIn("capture_backend", res)


if __name__ == "__main__":
    unittest.main()
