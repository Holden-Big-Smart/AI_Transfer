# -*- coding: utf-8 -*-
"""Milestone 4 单元测试：客户机 SIT 证据采集、SIT .xlsx 自动回填（含 COUNTIFS & BUG 行）、含证据交付包 .zip 与 DB 持久化。"""

import base64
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

from app.rpa.client_agent_hub import ALLOWED_RPC_ACTIONS
from app.rpa.db import init_rpa_tables
from app.rpa.doc_generator import build_delivery_zip_bytes, build_sit_report_xlsx_bytes, generate_project_manual
import dcm_client_agent

# 最小 1x1 合法 PNG 字节
_MINI_PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


class TestMilestone4SitAndEvidence(unittest.TestCase):
    def test_collect_sit_evidence_categorizes_files_and_excerpts(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            proj_dir = Path(tmpdir) / "M4SitDemo"
            (proj_dir / "sit_evidence").mkdir(parents=True, exist_ok=True)
            (proj_dir / "work_data").mkdir(parents=True, exist_ok=True)
            (proj_dir / "output").mkdir(parents=True, exist_ok=True)

            (proj_dir / "sit_evidence" / "snap.png").write_bytes(_MINI_PNG_BYTES)
            (proj_dir / "work_data" / "run.log").write_text(
                "line1 start\n[AUDIT] M4_LOG_EVIDENCE_OK\n", encoding="utf-8"
            )
            (proj_dir / "sit_evidence" / "sample.eml").write_text(
                "Subject: SIT Draft Check\nTo: EB.DEMO@ebhk.com\n\nBody check", encoding="utf-8"
            )
            (proj_dir / "output" / "res.csv").write_text("col1,col2\nA,100\n", encoding="utf-8")

            res = dcm_client_agent.collect_sit_evidence(
                {
                    "target_dir": str(proj_dir),
                    "since_ts": 0,
                    "include_outlook_drafts": False,
                    "capture_final_screenshot": False,
                    "max_files": 20,
                }
            )
            self.assertTrue(res.get("ok"), res)
            summary = res.get("summary") or {}
            self.assertEqual(summary.get("total"), 4)
            self.assertEqual(summary.get("screenshot"), 1)
            self.assertEqual(summary.get("log"), 1)
            self.assertEqual(summary.get("mail_msg"), 1)
            self.assertEqual(summary.get("data"), 1)

            items_by_name = {it["name"]: it for it in (res.get("items") or [])}
            self.assertTrue(items_by_name["snap.png"].get("preview_b64"))
            self.assertIn("M4_LOG_EVIDENCE_OK", items_by_name["run.log"].get("excerpt") or "")
            self.assertIn("SIT Draft Check", items_by_name["sample.eml"].get("excerpt") or "")
            self.assertIn("A,100", items_by_name["res.csv"].get("excerpt") or "")

    def test_sit_xlsx_backfill_and_delivery_zip_with_evidence(self) -> None:
        project = {
            "id": "proj_m4_test",
            "owner_user_id": "u_m4",
            "owner_name": "SIT_Tester",
            "name": "M4DeliveryDemo",
            "description": "M4 自动回填与取证打包验证",
            "pro_dir": "D:/RPA/Project/M4DeliveryDemo",
            "stage": "delivery",
            "env_probe_report": {
                "probed_at": "2026-12-17 11:00:00",
                "host": {"hostname": "CLIENT-PC-01"},
                "pro_dir_check": {"writable": True},
            },
        }
        subflows = [
            {
                "id": "sf_00",
                "project_id": "proj_m4_test",
                "layer_code": "00",
                "name": "sf_00_init_env",
                "description": "初始化",
                "inputs": [],
                "outputs": [],
                "flow_ir": {
                    "subflow_id": "sf_00",
                    "name": "sf_00_init_env",
                    "nodes": [{"id": "start", "type": "start", "title": "开始", "params": {}, "pos": {"x": 20, "y": 100}}],
                    "edges": [],
                },
            },
            {
                "id": "sf_02",
                "project_id": "proj_m4_test",
                "layer_code": "02",
                "name": "sf_02_core_business",
                "description": "核心发信草稿测试",
                "inputs": [],
                "outputs": [],
                "flow_ir": {
                    "subflow_id": "sf_02",
                    "name": "sf_02_core_business",
                    "nodes": [{"id": "start", "type": "start", "title": "开始", "params": {}, "pos": {"x": 20, "y": 100}}],
                    "edges": [],
                },
            },
        ]
        configs = [
            {
                "id": "cfg_mail",
                "kind": "config_ini",
                "section": "mail",
                "key_name": "send_mode",
                "default_value": "draft",
                "var_type": "string",
                "description": "测试模式",
            }
        ]
        modules = [
            {
                "id": "mod_m4",
                "filename": "modules/helper.py",
                "summary": "辅助模块",
                "code": (
                    "# -*- coding: utf-8 -*-\n"
                    '"""1. 模块概述: 辅助; 2. 依赖: os; 3. 入口: start_task; 4. 入参: params; 5. 出参: dict; 6. 注意: 无"""\n'
                    "def start_task(params=None):\n"
                    "    return {'ok': True}\n"
                ),
            }
        ]

        sit_exec = {
            "id": "rpa_sit_demo01",
            "agent_id": "agent_client01",
            "status": "failed",
            "total_cases": 3,
            "passed_cases": 2,
            "failed_cases": 1,
            "blocked_cases": 0,
            "created_at": "2026-12-17 11:15:00",
            "results": [
                {
                    "case_no": "SIT-RUN-01",
                    "flow_name": "sf_00_init_env",
                    "spec_ref": "sf_00_init_env 主干流程",
                    "status": "Pass",
                    "actual_result": "无头执行通过 (180ms)",
                    "executor": "AI-Agent(agent_client01)",
                    "executed_at": "2026-12-17",
                    "evidence_names": ["snap.png", "run.log"],
                },
                {
                    "case_no": "SIT-RUN-02",
                    "flow_name": "sf_02_core_business",
                    "spec_ref": "sf_02_core_business 主干流程",
                    "status": "Fail",
                    "actual_result": "执行失败于 sf_02_core_business/n_mail：Outlook 草稿超时",
                    "error_summary": "Outlook TimeoutError",
                    "executor": "AI-Agent(agent_client01)",
                    "executed_at": "2026-12-17",
                    "evidence_names": ["sit_desktop_final.jpg"],
                },
                {
                    "case_no": "NFR-01",
                    "flow_name": "非功能、安全合规与幂等验证",
                    "spec_ref": "NFR-01",
                    "status": "Pass",
                    "actual_result": "静态合规检查全部通过",
                    "executor": "AI-Agent(agent_client01)",
                    "executed_at": "2026-12-17",
                    "evidence_names": [],
                },
            ],
            "evidence": {
                "ok": True,
                "collected_at": "2026-12-17 11:15:02",
                "summary": {"total": 2, "screenshot": 1, "log": 1},
                "final_screenshot_b64": base64.b64encode(_MINI_PNG_BYTES).decode("ascii"),
                "items": [
                    {
                        "name": "snap.png",
                        "rel_path": "sit_evidence/snap.png",
                        "kind": "screenshot",
                        "size": len(_MINI_PNG_BYTES),
                        "preview_b64": base64.b64encode(_MINI_PNG_BYTES).decode("ascii"),
                    },
                    {
                        "name": "run.log",
                        "rel_path": "work_data/run.log",
                        "kind": "log",
                        "size": 32,
                        "excerpt": "[AUDIT] LOG_LINE_1",
                    },
                ],
                "outlook_drafts_note": "已采集 1 封草稿",
                "outlook_drafts": [{"subject": "SIT 测试草稿", "to": "EB.DEMO@ebhk.com"}],
            },
        }

        sit_bundle = generate_project_manual(
            project=project,
            subflows=subflows,
            configs=configs,
            modules=modules,
            ui_elements=[],
            manual_type="sit",
            sit_execution=sit_exec,
        )
        xlsx_bytes = build_sit_report_xlsx_bytes(sit_bundle["sit_data"])
        with zipfile.ZipFile(io.BytesIO(xlsx_bytes), "r") as xzf:
            sheet2_xml = xzf.read("xl/worksheets/sheet2.xml").decode("utf-8")
            sheet4_xml = xzf.read("xl/worksheets/sheet4.xml").decode("utf-8")
            sheet5_xml = xzf.read("xl/worksheets/sheet5.xml").decode("utf-8")

        self.assertIn("CLIENT-PC-01", sheet2_xml)
        self.assertIn("Pass", sheet4_xml)
        self.assertIn("Fail", sheet4_xml)
        self.assertIn("BUG-01", sheet4_xml)
        self.assertIn("snap.png", sheet4_xml)
        self.assertIn("Outlook TimeoutError", sheet5_xml)

        zip_bytes = build_delivery_zip_bytes(
            project=project,
            subflows=subflows,
            configs=configs,
            modules=modules,
            ui_elements=[],
            sit_execution=sit_exec,
        )
        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as dzf:
            names = set(dzf.namelist())
            self.assertIn("sit_evidence/SIT_EVIDENCE_MANIFEST.json", names)
            self.assertIn("sit_evidence/sit_desktop_final.jpg", names)
            self.assertIn("sit_evidence/snap.png", names)
            self.assertIn("sit_evidence/run.log.excerpt.txt", names)
            readme_txt = dzf.read("README_DELIVERY.txt").decode("utf-8")
            self.assertIn("rpa_sit_demo01", readme_txt)

    def test_rpa_sit_executions_db_table_and_m4_agent_sync(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            conn = sqlite3.connect(str(Path(tmpdir) / "m4.db"))
            conn.row_factory = sqlite3.Row
            init_rpa_tables(conn)
            init_rpa_tables(conn)
            conn.execute(
                """
                INSERT INTO rpa_sit_executions (
                    id, project_id, agent_id, status, total_cases, passed_cases, failed_cases, blocked_cases, results_json, evidence_json
                )
                VALUES ('sit_1', 'p_1', 'ag_1', 'passed', 2, 2, 0, 0, '[]', '{}')
                """
            )
            conn.commit()
            row = conn.execute("SELECT * FROM rpa_sit_executions WHERE id = 'sit_1'").fetchone()
            self.assertEqual(row["status"], "passed")
            self.assertEqual(row["passed_cases"], 2)
            conn.close()

        self.assertIn("collect_sit_evidence", ALLOWED_RPC_ACTIONS)
        tools_bytes = (TOOLS_ROOT / "dcm_client_agent.py").read_bytes()
        asset_bytes = (CLOUD_ROOT / "app" / "rpa" / "assets" / "dcm_client_agent.py").read_bytes()
        self.assertEqual(tools_bytes, asset_bytes)
        self.assertIn('"collect_sit_evidence"', tools_bytes.decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
