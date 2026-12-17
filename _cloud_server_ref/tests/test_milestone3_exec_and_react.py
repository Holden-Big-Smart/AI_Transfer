# -*- coding: utf-8 -*-
"""Milestone 3 单元测试：Flow IR -> codes/Main.py 确定性编译、客户机 pythons.exe 无头试跑、last_step/Traceback 定位、邮件草稿门控与 DB 持久化。"""

import io
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
import zipfile

REPO_ROOT = Path(__file__).resolve().parents[2]
CLOUD_ROOT = REPO_ROOT / "_cloud_server_ref"
TOOLS_ROOT = REPO_ROOT / "tools"
for p in (str(CLOUD_ROOT), str(TOOLS_ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

from app.rpa.db import init_rpa_tables
from app.rpa.isearch_project_io import build_native_isearch_project_zip_bytes
import dcm_client_agent


def _build_sample_project_fixtures(boom: bool = False):
    project = {
        "id": "proj_m3_test",
        "owner_user_id": "u_test",
        "owner_name": "tester",
        "name": "M3HeadlessDemo",
        "description": "Milestone 3 无头执行校验工程",
        "pro_dir": "D:/RPA/Project/M3HeadlessDemo",
        "stage": "debugging",
        "autonomy_mode": "segmented",
        "main_flow": {
            "nodes": [
                {"id": "start", "node_kind": "start", "type": "start", "title": "开始", "pos": {"x": 20, "y": 140}},
                {"id": "sf_00", "node_kind": "subflow", "subflow_id": "sf_00", "pos": {"x": 240, "y": 140}},
                {"id": "sf_01", "node_kind": "subflow", "subflow_id": "sf_01", "pos": {"x": 500, "y": 140}},
            ],
            "edges": [
                {"id": "me_1", "source": "start", "target": "sf_00", "source_subflow_id": "start", "target_subflow_id": "sf_00", "kind": "flow"},
                {"id": "me_2", "source": "sf_00", "target": "sf_01", "source_subflow_id": "sf_00", "target_subflow_id": "sf_01", "kind": "flow"},
            ],
        },
    }

    sf_00 = {
        "id": "sf_00",
        "project_id": "proj_m3_test",
        "layer_code": "00",
        "name": "sf_00_init_env",
        "description": "初始化环境并调用 helper 模块",
        "flow_ir": {
            "subflow_id": "sf_00",
            "name": "sf_00_init_env",
            "nodes": [
                {"id": "start", "type": "start", "title": "开始", "params": {}, "pos": {"x": 40, "y": 120}},
                {"id": "n_log_0", "type": "log", "title": "打印初始化日志", "params": {"text": "'INIT_STEP_REACHED'"}, "pos": {"x": 220, "y": 120}},
                {
                    "id": "n_mod_call",
                    "type": "module_call",
                    "title": "调用Helper模块",
                    "params": {
                        "module_name": "helper",
                        "code": "import modules.helper as _mod_helper\nhelper_res = _mod_helper.start_task({'tag': 'M3_TAG'})",
                        "output_var": "helper_res",
                    },
                    "pos": {"x": 440, "y": 120},
                },
            ],
            "edges": [
                {"source": "start", "source_pin": "EPin_Flow_Out", "target": "n_log_0", "target_pin": "EPin_Flow_In", "kind": "flow"},
                {"source": "n_log_0", "source_pin": "EPin_Flow_Out", "target": "n_mod_call", "target_pin": "EPin_Flow_In", "kind": "flow"},
            ],
        },
    }

    sf_01_nodes = [
        {"id": "start", "type": "start", "title": "开始", "params": {}, "pos": {"x": 40, "y": 120}},
        {"id": "n_ok", "type": "set_val", "title": "计算正常变量", "params": {"output_var": "x_val", "value": "42"}, "pos": {"x": 220, "y": 120}},
    ]
    sf_01_edges = [
        {"source": "start", "source_pin": "EPin_Flow_Out", "target": "n_ok", "target_pin": "EPin_Flow_In", "kind": "flow"},
    ]
    if boom:
        sf_01_nodes.append(
            {
                "id": "n_boom",
                "type": "python_code",
                "title": "触发除零异常节点",
                "params": {"code": "bad = 1 / 0"},
                "pos": {"x": 440, "y": 120},
            }
        )
        sf_01_edges.append(
            {"source": "n_ok", "source_pin": "EPin_Flow_Out", "target": "n_boom", "target_pin": "EPin_Flow_In", "kind": "flow"}
        )

    sf_01 = {
        "id": "sf_01",
        "project_id": "proj_m3_test",
        "layer_code": "01",
        "name": "sf_01_core_step",
        "description": "核心测试节点",
        "flow_ir": {
            "subflow_id": "sf_01",
            "name": "sf_01_core_step",
            "nodes": sf_01_nodes,
            "edges": sf_01_edges,
        },
    }

    configs = [
        {
            "id": "cfg_mail_mode",
            "kind": "config_ini",
            "section": "mail",
            "key_name": "send_mode",
            "default_value": "draft",
            "var_type": "string",
            "description": "测试期邮件模式",
        },
        {
            "id": "cfg_sit",
            "kind": "config_ini",
            "section": "sit",
            "key_name": "enable_evidence",
            "default_value": "true",
            "var_type": "bool",
            "description": "开启取证",
        },
    ]

    modules = [
        {
            "id": "mod_helper",
            "filename": "modules/helper.py",
            "summary": "测试辅助模块",
            "code": (
                "# -*- coding: utf-8 -*-\n"
                "def start_task(params=None):\n"
                "    p = params if isinstance(params, dict) else {}\n"
                "    print('HELPER_START_TASK_OK:' + str(p.get('tag', '')), flush=True)\n"
                "    return {'ok': True, 'tag': p.get('tag', '')}\n"
            ),
        }
    ]
    return project, [sf_00, sf_01], configs, modules


def _sync_zip_into_dir(zip_bytes: bytes, proj_dir: Path) -> None:
    import base64
    res = dcm_client_agent.sync_native_project_zip(
        {
            "zip_base64": base64.b64encode(zip_bytes).decode("ascii"),
            "target_dir": str(proj_dir),
            "preserve_config": False,
            "force_when_studio_running": True,
        }
    )
    if not res.get("ok"):
        raise AssertionError(f"sync_native_project_zip 失败: {res}")


class TestMilestone3ExecAndReact(unittest.TestCase):
    def test_compile_main_py_and_real_pythons_execution(self) -> None:
        project, subflows, configs, modules = _build_sample_project_fixtures(boom=False)
        zip_bytes, _ = build_native_isearch_project_zip_bytes(
            project=project,
            subflows=subflows,
            configs=configs,
            modules=modules,
            ui_elements=[],
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            proj_dir = Path(tmpdir) / "M3HeadlessDemo"
            with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
                names = set(zf.namelist())
                self.assertTrue(any(n.endswith("/codes/Main.py") or n == "codes/Main.py" for n in names))
                self.assertTrue(any(n.endswith("/codes/modules/helper.py") or n == "codes/modules/helper.py" for n in names))
                self.assertTrue(any(n.endswith("/conf/config.ini") or n == "conf/config.ini" for n in names))
            _sync_zip_into_dir(zip_bytes, proj_dir)

            # 1) 全流程 Main 无头运行
            res_main = dcm_client_agent.run_project_on_client(
                {
                    "target_dir": str(proj_dir),
                    "entry_flow": "Main",
                    "timeout_seconds": 30,
                    "require_draft_mail": True,
                    "capture_screenshot_on_fail": False,
                }
            )
            self.assertTrue(res_main.get("ok"), msg=f"Main 试跑失败: {res_main}")
            self.assertEqual(res_main.get("returncode"), 0)
            self.assertIn("HELPER_START_TASK_OK:M3_TAG", res_main.get("stdout") or "")
            self.assertIn("INIT_STEP_REACHED", res_main.get("stdout") or "")
            self.assertIsInstance(res_main.get("last_step"), dict)
            self.assertEqual(res_main["last_step"].get("node_id"), "n_ok")

            # 2) 单子流程分段试跑
            res_sf0 = dcm_client_agent.run_project_on_client(
                {
                    "target_dir": str(proj_dir),
                    "entry_flow": "sf_00_init_env",
                    "timeout_seconds": 30,
                    "require_draft_mail": True,
                    "capture_screenshot_on_fail": False,
                }
            )
            self.assertTrue(res_sf0.get("ok"), msg=f"sf_00 试跑失败: {res_sf0}")
            self.assertEqual(res_sf0.get("returncode"), 0)
            self.assertIn("HELPER_START_TASK_OK:M3_TAG", res_sf0.get("stdout") or "")
            self.assertEqual(res_sf0["last_step"].get("node_id"), "n_mod_call")

    def test_run_project_error_traceback_and_last_step_localization(self) -> None:
        project, subflows, configs, modules = _build_sample_project_fixtures(boom=True)
        zip_bytes, _ = build_native_isearch_project_zip_bytes(
            project=project,
            subflows=subflows,
            configs=configs,
            modules=modules,
            ui_elements=[],
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            proj_dir = Path(tmpdir) / "M3BoomDemo"
            _sync_zip_into_dir(zip_bytes, proj_dir)

            res = dcm_client_agent.run_project_on_client(
                {
                    "target_dir": str(proj_dir),
                    "entry_flow": "Main",
                    "timeout_seconds": 30,
                    "require_draft_mail": True,
                    "capture_screenshot_on_fail": False,
                }
            )
            self.assertFalse(res.get("ok"))
            self.assertNotEqual(res.get("returncode"), 0)
            self.assertIn("ZeroDivisionError", res.get("traceback") or "")
            last_step = res.get("last_step") or {}
            self.assertEqual(last_step.get("flow"), "sf_01_core_step")
            self.assertEqual(last_step.get("node_id"), "n_boom")

    def test_mail_send_mode_draft_safety_guard_blocks_send(self) -> None:
        project, subflows, configs, modules = _build_sample_project_fixtures(boom=False)
        for c in configs:
            if c["section"] == "mail" and c["key_name"] == "send_mode":
                c["default_value"] = "send"
        zip_bytes, _ = build_native_isearch_project_zip_bytes(
            project=project,
            subflows=subflows,
            configs=configs,
            modules=modules,
            ui_elements=[],
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            proj_dir = Path(tmpdir) / "M3BlockedMail"
            _sync_zip_into_dir(zip_bytes, proj_dir)
            res = dcm_client_agent.run_project_on_client(
                {
                    "target_dir": str(proj_dir),
                    "entry_flow": "Main",
                    "require_draft_mail": True,
                    "capture_screenshot_on_fail": False,
                }
            )
            self.assertFalse(res.get("ok"))
            self.assertEqual(res.get("code"), "MAIL_SEND_MODE_BLOCKED")

    def test_rpa_run_records_and_autonomy_mode_db_and_react_message_insert(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "test_m3.db"
            conn = sqlite3.connect(str(db_path))
            conn.row_factory = sqlite3.Row
            init_rpa_tables(conn)
            # 再次执行确保幂等
            init_rpa_tables(conn)

            conn.execute(
                """
                INSERT INTO rpa_projects (id, owner_user_id, owner_name, name, description, pro_dir, stage)
                VALUES ('p_m3', 'u1', 'tester', 'M3DBTest', '', 'D:/RPA/M3', 'debugging')
                """
            )
            conn.execute(
                """
                INSERT INTO rpa_modules (id, project_id, filename, summary, code)
                VALUES ('m_1', 'p_m3', 'modules/helper.py', 'helper', 'def start_task(params=None): return {}')
                """
            )
            conn.execute(
                """
                INSERT INTO rpa_run_records (
                    id, project_id, agent_id, entry_flow, autonomy_mode, round_no,
                    status, returncode, last_step_json, stdout_text, stderr_text,
                    traceback_text, screenshot_b64, evidence_files_json, duration_ms
                )
                VALUES (
                    'run_1', 'p_m3', 'ca_1', 'Main', 'segmented', 1,
                    'error', 1, '{"flow":"sf_01","node_id":"n_boom","title":"Boom"}',
                    'out', 'err', 'ZeroDivisionError', '', '[{"name":"audit.log","path":"work_data/audit.log","size":12}]', 321.5
                )
                """
            )
            # 验证 ReAct 助手消息落库与 projects.py 中完全一致的表结构
            next_seq = int(
                (conn.execute("SELECT COALESCE(MAX(seq_no), 0) FROM rpa_messages WHERE project_id = 'p_m3'").fetchone()[0] or 0)
            ) + 1
            conn.execute(
                """
                INSERT INTO rpa_messages (id, project_id, user_id, stage, role, content, meta_json, seq_no)
                VALUES ('msg_react_1', 'p_m3', 'u1', 'debugging', 'assistant', 'patched', ?, ?)
                """,
                (json.dumps({"react_round": 1, "snapshot_id": "snap_1"}, ensure_ascii=False), next_seq),
            )
            conn.commit()

            proj_row = conn.execute("SELECT * FROM rpa_projects WHERE id = 'p_m3'").fetchone()
            self.assertEqual(proj_row["autonomy_mode"], "segmented")

            mod_rows = conn.execute("SELECT * FROM rpa_modules WHERE project_id = 'p_m3'").fetchall()
            self.assertEqual(len(mod_rows), 1)

            rec_row = conn.execute("SELECT * FROM rpa_run_records WHERE id = 'run_1'").fetchone()
            self.assertEqual(rec_row["status"], "error")
            self.assertEqual(json.loads(rec_row["last_step_json"]).get("node_id"), "n_boom")
            self.assertEqual(len(json.loads(rec_row["evidence_files_json"])), 1)

            # 校验 projects.py 不再误用 rpa_python_modules 或旧 rpa_messages 列名
            projects_src = (CLOUD_ROOT / "app" / "rpa" / "routers" / "projects.py").read_text(encoding="utf-8")
            self.assertNotIn("rpa_python_modules", projects_src)
            self.assertIn("FROM rpa_modules WHERE project_id", projects_src)
            self.assertIn("INSERT INTO rpa_messages", projects_src)
            common_src = (CLOUD_ROOT / "app" / "rpa" / "routers" / "common.py").read_text(encoding="utf-8")
            self.assertIn("def _row_to_run_record", common_src)
            self.assertIn("autonomy_mode", common_src)
            conn.close()

    def test_dcm_client_agent_still_byte_identical_after_m3(self) -> None:
        tools_file = TOOLS_ROOT / "dcm_client_agent.py"
        asset_file = CLOUD_ROOT / "app" / "rpa" / "assets" / "dcm_client_agent.py"
        self.assertTrue(tools_file.exists())
        self.assertTrue(asset_file.exists())
        self.assertEqual(tools_file.read_bytes(), asset_file.read_bytes())
        text = tools_file.read_text(encoding="utf-8")
        self.assertIn('"run_project"', text)


if __name__ == "__main__":
    unittest.main()
