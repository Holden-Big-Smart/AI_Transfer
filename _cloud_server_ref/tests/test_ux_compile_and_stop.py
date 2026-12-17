# -*- coding: utf-8 -*-
"""针对试跑强制停止、设计器防双开、Main.py 提取、确定性预编译校验与交互式需求表单的单元测试。"""

import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

_REPO_ROOT = Path(__file__).resolve().parents[2]
_CLOUD_ROOT = _REPO_ROOT / "_cloud_server_ref"
_TOOLS_DIR = _REPO_ROOT / "tools"
for _p in (str(_CLOUD_ROOT), str(_TOOLS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import dcm_client_agent  # noqa: E402
from app.rpa.agy_parser import (  # noqa: E402
    extract_clarification_form_from_response,
    strip_clarification_form_blocks,
)
from app.rpa.isearch_project_io import precompile_and_validate_project  # noqa: E402


class TestUxCompileAndStop(unittest.TestCase):
    def test_client_agent_asset_still_byte_identical(self) -> None:
        tools_src = (_TOOLS_DIR / "dcm_client_agent.py").read_bytes()
        asset_src = (_CLOUD_ROOT / "app" / "rpa" / "assets" / "dcm_client_agent.py").read_bytes()
        self.assertEqual(tools_src, asset_src)

    def test_open_studio_deduplicates_when_running_or_in_cooldown(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            pro_file = os.path.join(tmpdir, "Project.pro")
            with open(pro_file, "w", encoding="utf-8") as wf:
                wf.write("{}")

            # 1. 已在运行时不二次启动 Popen
            with mock.patch.object(
                dcm_client_agent,
                "detect_isrpa_installation",
                return_value={
                    "installed": True,
                    "studio_exe": "C:/ISRPA/Studio/RPAStudio.exe",
                    "shortcut_exe": "C:/ISRPA/RPAShortcut.exe",
                    "studio_running": True,
                    "studio_launching": False,
                },
            ), mock.patch.object(dcm_client_agent, "_find_studio_hwnd", return_value=0), mock.patch.object(
                dcm_client_agent.subprocess, "Popen"
            ) as popen_mock:
                res1 = dcm_client_agent.open_studio({"project_pro_path": pro_file, "bring_to_front": False})
                self.assertTrue(res1["ok"])
                self.assertFalse(res1["launched"])
                self.assertTrue(res1.get("already_running"))
                popen_mock.assert_not_called()

            # 2. 15s 冷却期内不二次启动 Popen
            dcm_client_agent._LAST_STUDIO_LAUNCH_MONO = time.monotonic()
            with mock.patch.object(
                dcm_client_agent,
                "detect_isrpa_installation",
                return_value={
                    "installed": True,
                    "studio_exe": "C:/ISRPA/Studio/RPAStudio.exe",
                    "shortcut_exe": "C:/ISRPA/RPAShortcut.exe",
                    "studio_running": False,
                    "studio_launching": False,
                },
            ), mock.patch.object(dcm_client_agent, "_find_studio_hwnd", return_value=12345), mock.patch.object(
                dcm_client_agent, "_focus_hwnd", return_value=True
            ), mock.patch.object(dcm_client_agent.subprocess, "Popen") as popen_mock2:
                res2 = dcm_client_agent.open_studio({"project_pro_path": pro_file, "bring_to_front": True})
                self.assertTrue(res2["ok"])
                self.assertFalse(res2["launched"])
                self.assertTrue(res2.get("already_launching"))
                popen_mock2.assert_not_called()
            dcm_client_agent._LAST_STUDIO_LAUNCH_MONO = 0.0

    def test_stop_active_run_cancels_headless_execution(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            codes_dir = os.path.join(tmpdir, "codes")
            os.makedirs(codes_dir, exist_ok=True)
            main_py = os.path.join(codes_dir, "Main.py")
            with open(main_py, "w", encoding="utf-8") as wf:
                wf.write("import time\nprint('[DCM_STEP] Flow:Main,Node:n1,Title:等待', flush=True)\ntime.sleep(20)\n")

            result_holder = {}

            def _runner() -> None:
                with mock.patch.object(
                    dcm_client_agent,
                    "detect_isrpa_installation",
                    return_value={"python_exe": sys.executable, "studio_running": False},
                ):
                    result_holder["res"] = dcm_client_agent.run_project_on_client(
                        {
                            "target_dir": tmpdir,
                            "entry_flow": "Main",
                            "timeout_seconds": 30,
                            "require_draft_mail": False,
                            "capture_screenshot_on_fail": False,
                        }
                    )

            t = threading.Thread(target=_runner, daemon=True)
            t.start()

            # 等待子进程注册到 _ACTIVE_RUN_STATE
            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline:
                with dcm_client_agent._ACTIVE_RUN_LOCK:
                    if dcm_client_agent._ACTIVE_RUN_STATE.get("active"):
                        break
                time.sleep(0.05)

            stop_res = dcm_client_agent.stop_active_run({"force_kill_executor": False})
            self.assertTrue(stop_res["ok"])
            self.assertTrue(stop_res["stopped"])

            t.join(timeout=8.0)
            self.assertFalse(t.is_alive())
            res = result_holder.get("res") or {}
            self.assertFalse(res.get("ok"))
            self.assertEqual(res.get("code"), "CANCELLED")
            self.assertTrue(res.get("cancelled"))

    def test_extract_main_py_diagnostic_context(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            codes_dir = os.path.join(tmpdir, "codes")
            os.makedirs(codes_dir, exist_ok=True)
            main_py = os.path.join(codes_dir, "Main.py")
            lines = [f"# line {i}" for i in range(1, 35)]
            lines[19] = "    res = 1 / 0  # boom"
            with open(main_py, "w", encoding="utf-8") as wf:
                wf.write("\n".join(lines))

            tb = 'Traceback (most recent call last):\n  File "D:/RPA/Project/codes/Main.py", line 20, in Main\n    res = 1 / 0\nZeroDivisionError: division by zero'
            diag = dcm_client_agent._extract_main_py_diagnostic(tmpdir, tb)
            self.assertTrue(diag["main_py_info"]["exists"])
            self.assertEqual(diag["main_py_info"]["matched_lines"], [20])
            self.assertIn(">>>   20:     res = 1 / 0  # boom", diag["main_py_excerpt"])

    def test_precompile_and_validate_project_catches_bad_syntax_and_passes_valid(self) -> None:
        valid_proj = {
            "name": "DemoBot",
            "main_flow": {
                "nodes": [
                    {"id": "start", "node_kind": "start", "type": "start", "title": "开始", "pos": {"x": 0, "y": 0}},
                    {"id": "sf_1", "node_kind": "subflow", "subflow_id": "sf_1", "pos": {"x": 200, "y": 0}},
                ],
                "edges": [{"id": "e1", "source": "start", "target": "sf_1", "source_pin": "EPin_Flow_Out", "target_pin": "EPin_Flow_In"}],
            },
        }
        valid_sf = {
            "id": "sf_1",
            "name": "sf_02_core",
            "flow_ir": {
                "subflow_id": "sf_1",
                "name": "sf_02_core",
                "nodes": [
                    {"id": "start", "type": "start", "title": "开始", "params": {}, "pos": {"x": 0, "y": 0}},
                    {"id": "n1", "type": "if", "title": "判断", "params": {"conditions": [{"value": "1 == 1", "mode": 2, "name": "C1"}]}, "pos": {"x": 200, "y": 0}},
                ],
                "edges": [{"source": "start", "source_pin": "EPin_Flow_Out", "target": "n1", "target_pin": "EPin_Flow_In", "kind": "flow"}],
            },
        }
        ok_res = precompile_and_validate_project(valid_proj, [valid_sf], [], [])
        self.assertTrue(ok_res["passed"], f"预期通过，实际 issues: {ok_res['issues']}")

        bad_sf = {
            "id": "sf_1",
            "name": "sf_02_core",
            "flow_ir": {
                "subflow_id": "sf_1",
                "name": "sf_02_core",
                "nodes": [
                    {"id": "start", "type": "start", "title": "开始", "params": {}, "pos": {"x": 0, "y": 0}},
                    {"id": "n_bad", "type": "code", "title": "坏代码", "params": {"code": "def foo(x: list[str]):\n    return x"}, "pos": {"x": 200, "y": 0}},
                    {"id": "n_if", "type": "if", "title": "坏条件", "params": {"conditions": [{"value": "a ===", "mode": 2, "name": "C1"}]}, "pos": {"x": 400, "y": 0}},
                ],
                "edges": [],
            },
        }
        bad_res = precompile_and_validate_project(valid_proj, [bad_sf], [], [])
        self.assertFalse(bad_res["passed"])
        self.assertGreaterEqual(bad_res["error_count"], 2)
        joined = " ".join(it["message"] for it in bad_res["issues"])
        self.assertIn("Python 3.9+", joined)

    def test_extract_and_strip_clarification_form(self) -> None:
        raw = (
            "### 需求梳理\n请确认以下事项：\n\n"
            "```clarification-form\n"
            '{"title":"待确认清单","items":[{"id":"C1","question":"发送模式","type":"single","options":[{"value":"draft","label":"草稿","recommended":true},{"value":"send","label":"直发"}]},{"id":"C2","question":"覆盖范围","type":"multi","options":["主账号","共享邮箱"]}]}\n'
            "```\n"
        )
        form = extract_clarification_form_from_response(raw)
        self.assertIsNotNone(form)
        self.assertEqual(len(form["items"]), 2)
        self.assertEqual(form["items"][0]["type"], "single")
        self.assertTrue(form["items"][0]["options"][0]["recommended"])
        self.assertEqual(form["items"][1]["type"], "multi")

        stripped = strip_clarification_form_blocks(raw)
        self.assertNotIn("clarification-form", stripped)
        self.assertIn("需求梳理", stripped)


if __name__ == "__main__":
    unittest.main()
