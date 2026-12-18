# -*- coding: utf-8 -*-
"""针对试跑强制停止、设计器防双开、Main.py 提取、确定性预编译校验与交互式需求表单的单元测试。"""

import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

_REPO_ROOT = Path(__file__).resolve().parents[2]
_CLOUD_ROOT = _REPO_ROOT / "_cloud_server_ref"
_TOOLS_DIR = _REPO_ROOT / "tools"
for _p in (str(_CLOUD_ROOT), str(_TOOLS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)


def _ensure_fastapi_stub() -> None:
    if "fastapi" in sys.modules:
        return
    try:
        import fastapi  # type: ignore  # noqa: F401
        return
    except Exception:
        pass
    fa = types.ModuleType("fastapi")

    class _DummyRouter:
        def get(self, *a, **kw):
            return lambda fn: fn

        def post(self, *a, **kw):
            return lambda fn: fn

        def put(self, *a, **kw):
            return lambda fn: fn

        def delete(self, *a, **kw):
            return lambda fn: fn

        def patch(self, *a, **kw):
            return lambda fn: fn

    class _HTTPException(Exception):
        def __init__(self, status_code: int = 400, detail: str = ""):
            super().__init__(detail)
            self.status_code = status_code
            self.detail = detail

    fa.APIRouter = _DummyRouter  # type: ignore[attr-defined]
    fa.Depends = lambda fn=None: fn  # type: ignore[attr-defined]
    fa.HTTPException = _HTTPException  # type: ignore[attr-defined]
    fa.Header = lambda *a, **kw: None  # type: ignore[attr-defined]
    fa.Query = lambda *a, **kw: None  # type: ignore[attr-defined]
    fa.WebSocket = object  # type: ignore[attr-defined]
    fa.WebSocketDisconnect = Exception  # type: ignore[attr-defined]

    fa_resp = types.ModuleType("fastapi.responses")
    fa_resp.Response = object  # type: ignore[attr-defined]
    fa_resp.StreamingResponse = object  # type: ignore[attr-defined]

    sys.modules["fastapi"] = fa
    sys.modules["fastapi.responses"] = fa_resp

    try:
        import jose  # type: ignore  # noqa: F401
    except Exception:
        jose_mod = types.ModuleType("jose")
        jose_mod.JWTError = Exception  # type: ignore[attr-defined]
        jose_mod.jwt = types.SimpleNamespace(encode=lambda *a, **kw: "", decode=lambda *a, **kw: {})  # type: ignore[attr-defined]
        sys.modules["jose"] = jose_mod

        sec_mod = types.ModuleType("app.utils.security")
        sec_mod.require_member = lambda *a, **kw: {"id": "u1", "role": "member"}  # type: ignore[attr-defined]
        sec_mod.require_admin = lambda *a, **kw: {"id": "u1", "role": "admin"}  # type: ignore[attr-defined]
        sec_mod.get_current_user = lambda *a, **kw: {"id": "u1", "role": "member"}  # type: ignore[attr-defined]
        sec_mod.decode_access_token = lambda *a, **kw: {}  # type: ignore[attr-defined]
        sec_mod.is_any_admin = lambda *a, **kw: True  # type: ignore[attr-defined]
        sys.modules["app.utils.security"] = sec_mod

        audit_mod = types.ModuleType("app.routers.audit")
        audit_mod.record_audit_log = lambda *a, **kw: None  # type: ignore[attr-defined]
        sys.modules["app.routers.audit"] = audit_mod

    try:
        import pydantic  # type: ignore  # noqa: F401
    except Exception:
        pyd_mod = types.ModuleType("pydantic")

        class _BaseModel:
            def __init__(self, **kw):
                for k, v in kw.items():
                    setattr(self, k, v)

        pyd_mod.BaseModel = _BaseModel  # type: ignore[attr-defined]
        pyd_mod.Field = lambda default=None, **kw: default  # type: ignore[attr-defined]
        sys.modules["pydantic"] = pyd_mod


_ensure_fastapi_stub()

import dcm_client_agent  # noqa: E402
from app.rpa.agy_parser import (  # noqa: E402
    extract_clarification_form_from_response,
    strip_clarification_form_blocks,
)
from app.rpa.db import init_rpa_tables  # noqa: E402
from app.rpa.debug_slicer import slice_debug_context  # noqa: E402
from app.rpa.isearch_project_io import precompile_and_validate_project  # noqa: E402
from app.rpa.routers.projects import (  # noqa: E402
    _build_react_diagnostic_prompt,
    _collect_requirements_baseline,
    _insert_react_chat_message,
    _match_subflow_for_last_step,
    _parse_requirement_audit_result,
)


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

    def test_debug_slicer_handles_studio_sntag_with_fallback_and_module_match(self) -> None:
        flow_ir = {
            "nodes": [
                {"id": "start", "type": "start", "title": "开始", "params": {}},
                {"id": "n_cfg", "type": "module_call", "title": "读取配置", "params": {"module_name": "modules.config_loader"}},
                {"id": "n_mail", "type": "module_call", "title": "读取邮件", "params": {"module_name": "modules.mail_reader"}},
            ],
            "edges": [
                {"source": "start", "target": "n_cfg"},
                {"source": "n_cfg", "target": "n_mail"},
            ],
        }
        modules = [
            {"filename": "modules/config_loader.py", "summary": "cfg", "code": "def start_task(p): return p"},
            {"filename": "modules/mail_reader.py", "summary": "mail", "code": "def start_task(p): raise RuntimeError('bad')"},
        ]

        # 1) 不匹配的 Studio SNTag 通过 traceback 中的 modules.mail_reader 精准定位到 n_mail
        res_mod = slice_debug_context(
            flow_ir=flow_ir,
            error_node_id="20261217214116100087",
            error_traceback='File "codes/modules/mail_reader.py", line 10\nRuntimeError: bad',
            python_modules=modules,
            error_node_title="",
            allow_fallback=True,
        )
        self.assertEqual(res_mod["error_node_id"], "n_mail")
        self.assertFalse(res_mod.get("fallback_used", False))

        # 2) 完全未知 SNTag + 无模块线索时，allow_fallback=True 不抛 ValueError 并返回子流程切片
        res_fb = slice_debug_context(
            flow_ir=flow_ir,
            error_node_id="20261217214116100087",
            error_traceback="Unknown studio runtime failure",
            python_modules=modules,
            error_node_title="未知设计器标题",
            allow_fallback=True,
        )
        self.assertTrue(res_fb.get("fallback_used"))
        self.assertEqual({n["id"] for n in res_fb["sliced_nodes"]}, {"n_cfg", "n_mail"})

        # 3) allow_fallback=False 保持向后兼容抛 ValueError
        with self.assertRaises(ValueError):
            slice_debug_context(
                flow_ir=flow_ir,
                error_node_id="20261217214116100087",
                error_traceback="Unknown studio runtime failure",
                allow_fallback=False,
            )

    def test_match_subflow_for_last_step_uses_traceback_and_main_py_hints(self) -> None:
        subflows = [
            {
                "id": "sf_0",
                "name": "sf_00_init_env",
                "flow_ir": {"nodes": [{"id": "n0", "type": "module_call", "params": {"module_name": "modules.config_loader"}}]},
            },
            {
                "id": "sf_2",
                "name": "sf_02_core_business",
                "flow_ir": {"nodes": [{"id": "n2", "type": "module_call", "params": {"module_name": "modules.mail_forwarder"}}]},
            },
        ]
        # last_step.flow 为空或 Main 时，通过 traceback / Main.py 中的模块名匹配到 sf_02_core_business
        matched = _match_subflow_for_last_step(
            subflows,
            {"flow": "Main", "node_id": "20261217214116100087"},
            run_info={"main_py_excerpt": "self.mod = importlib.import_module('modules.mail_forwarder')"},
        )
        self.assertIsNotNone(matched)
        self.assertEqual(matched["id"], "sf_2")

    def test_build_react_diagnostic_prompt_never_crashes_on_studio_sntag(self) -> None:
        entities = {
            "project": {"id": "p1", "name": "DemoBot", "pro_dir": "D:/RPA/DemoBot", "main_flow": {}},
            "subflows": [
                {
                    "id": "sf_1",
                    "name": "sf_02_core",
                    "layer_code": "02",
                    "flow_ir": {
                        "nodes": [
                            {"id": "start", "type": "start", "title": "开始", "params": {}},
                            {"id": "n1", "type": "code", "title": "执行核心", "params": {"code": "x = 1"}},
                        ],
                        "edges": [{"source": "start", "target": "n1"}],
                    },
                }
            ],
            "modules": [],
            "configs": [],
        }
        run_res = {
            "run": {
                "entry_flow": "Main",
                "returncode": -1,
                "last_step": {"flow": "Main", "node_id": "20261217214116100087", "title": "不存在的SNTag"},
                "traceback": "RuntimeError: studio boom",
                "stderr": "",
                "stdout": "",
                "main_py_excerpt": "10: raise RuntimeError('studio boom')",
            }
        }
        prompt = _build_react_diagnostic_prompt(entities, run_res, round_no=1, target_subflow=entities["subflows"][0])
        self.assertIn("20261217214116100087", prompt)
        self.assertIn("sf_02_core", prompt)

    def test_insert_react_chat_message_persists_summary_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "test_react.db"

            def _open_conn() -> sqlite3.Connection:
                c = sqlite3.connect(str(db_path))
                c.row_factory = sqlite3.Row
                return c

            conn0 = _open_conn()
            conn0.execute("CREATE TABLE IF NOT EXISTS users (id TEXT PRIMARY KEY)")
            conn0.execute("INSERT INTO users (id) VALUES ('u1')")
            conn0.commit()
            init_rpa_tables(conn0)
            conn0.execute(
                "INSERT INTO rpa_projects (id, owner_user_id, name, pro_dir) VALUES ('p1', 'u1', 'Demo', 'D:/RPA/Demo')"
            )
            conn0.commit()
            conn0.close()

            with mock.patch("app.rpa.routers.projects.get_db", side_effect=_open_conn):
                msg_id = _insert_react_chat_message(
                    "p1",
                    "u1",
                    "### ✅ ReAct 自动修复完成",
                    {"react_summary": True, "react_status": "SUCCESS", "react_round": 2},
                )
                self.assertTrue(msg_id.startswith("rpa_msg_"))

            conn1 = _open_conn()
            row = conn1.execute("SELECT * FROM rpa_messages WHERE id = ?", (msg_id,)).fetchone()
            conn1.close()
            self.assertIsNotNone(row)
            self.assertEqual(row["stage"], "debugging")
            meta = json.loads(row["meta_json"])
            self.assertTrue(meta["react_summary"])
            self.assertEqual(meta["react_status"], "SUCCESS")

    def test_collect_requirements_baseline_aggregates_ledger_and_messages(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "test_req_base.db"
            conn = sqlite3.connect(str(db_path))
            conn.row_factory = sqlite3.Row
            conn.execute("CREATE TABLE IF NOT EXISTS users (id TEXT PRIMARY KEY)")
            conn.execute("INSERT INTO users (id) VALUES ('u1')")
            init_rpa_tables(conn)
            conn.execute(
                "INSERT INTO rpa_projects (id, owner_user_id, name, description, pro_dir) VALUES ('p1', 'u1', 'MailBot', '自动转发邮件', 'D:/RPA/MailBot')"
            )
            conn.execute(
                "INSERT INTO rpa_messages (id, project_id, user_id, stage, role, content, meta_json, seq_no) VALUES ('m1', 'p1', 'u1', 'requirements', 'user', '必须仅存草稿并跳过已读', '{\"attachments\":[{\"name\":\"需求规格.docx\"}]}', 1)"
            )
            conn.commit()
            proj_dict = {
                "name": "MailBot",
                "description": "自动转发邮件",
                "requirements_ledger": {"checklist": [{"label": "C2: send_mode=draft", "checked": True}]},
            }
            baseline = _collect_requirements_baseline(conn, "p1", proj_dict, user_note="额外核对附件数量")
            conn.close()
            self.assertIn("MailBot", baseline)
            self.assertIn("send_mode=draft", baseline)
            self.assertIn("需求规格.docx", baseline)
            self.assertIn("额外核对附件数量", baseline)

    def test_parse_requirement_audit_result_handles_json_and_fallback(self) -> None:
        raw_gap = (
            "### 核对明细\n- ❌ 缺少草稿校验\n\n"
            "```json\n"
            '{"overall_passed": true, "summary": "有缺口", "items": [{"req": "草稿模式", "status": "gap", "evidence": "未调用", "fix_suggestion": "改为draft"}], "gap_fix_prompt": "请修复send_mode"}\n'
            "```\n"
        )
        parsed = _parse_requirement_audit_result(raw_gap)
        self.assertFalse(parsed["overall_passed"])
        self.assertEqual(parsed["gap_count"], 1)
        self.assertEqual(parsed["gap_fix_prompt"], "请修复send_mode")

        fallback_ok = _parse_requirement_audit_result("✅ 所有需求均已满足并实测通过。")
        self.assertTrue(fallback_ok["overall_passed"])
        self.assertEqual(fallback_ok["gap_count"], 0)


if __name__ == "__main__":
    unittest.main()
