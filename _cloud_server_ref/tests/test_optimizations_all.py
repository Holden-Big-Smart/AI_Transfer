# -*- coding: utf-8 -*-
"""8 项工作台全面优化的单元测试（加密存储、静态自检、Token 压缩、内置 L5 种子、交付包 ZIP、UIA 加固与路由拆分）。"""

import ast
import io
from pathlib import Path
import sqlite3
import sys
import unittest
import zipfile

REPO_ROOT = Path(__file__).resolve().parents[2]
CLOUD_ROOT = REPO_ROOT / "_cloud_server_ref"
TOOLS_ROOT = REPO_ROOT / "tools"
for p in (str(CLOUD_ROOT), str(TOOLS_ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

from app.rpa.db import init_rpa_tables  # noqa: E402
from app.rpa.doc_generator import build_delivery_zip_bytes  # noqa: E402
from app.rpa.kb_engine import BUILTIN_L5_SEED_COMPONENTS  # noqa: E402
from app.rpa.orchestrator import build_orchestrator_planner_prompt  # noqa: E402
from app.rpa.prompts import build_compact_planner_context, build_rpa_chat_prompt  # noqa: E402
from app.rpa.quality_checker import run_post_apply_quality_check  # noqa: E402
from app.rpa.secret_crypto import decrypt_secret, encrypt_secret, is_encrypted_secret  # noqa: E402
from app.rpa.skeleton import build_default_main_flow, build_default_skeleton  # noqa: E402
import uia_capturer  # noqa: E402


class TestAllOptimizations(unittest.TestCase):
    def test_secret_crypto_roundtrip_and_legacy_plaintext(self) -> None:
        raw_key = "sk-test-1234567890abcdef"
        cipher = encrypt_secret(raw_key, master_key="unit_test_secret_key")
        self.assertTrue(is_encrypted_secret(cipher))
        self.assertNotIn(raw_key, cipher)
        self.assertEqual(decrypt_secret(cipher, master_key="unit_test_secret_key"), raw_key)

        # 幂等加密同一密文不二次套娃
        self.assertEqual(encrypt_secret(cipher, master_key="unit_test_secret_key"), cipher)

        # 篡改后必须拒绝解密
        tampered = cipher[:-2] + ("AA" if not cipher.endswith("AA") else "BB")
        with self.assertRaises(ValueError):
            decrypt_secret(tampered, master_key="unit_test_secret_key")

        # 历史明文透明直返
        self.assertEqual(decrypt_secret("legacy-plain-key"), "legacy-plain-key")

    def test_quality_checker_catches_errors_and_passes_valid_code(self) -> None:
        bad_mod = {
            "filename": "modules/bad_mod.py",
            "code": (
                "def run_only():\n"
                "    items: list[str] = []\n"
                "    p = 'C:\\\\Users\\\\secret\\\\data.xlsx'\n"
                "    return items\n"
            ),
        }
        bad_ir = {
            "subflow_id": "sf_02",
            "name": "sf_02_core_business",
            "nodes": [
                {"id": "start", "type": "start", "title": "开始", "params": {}, "pos": {"x": 0, "y": 0}},
                {"id": "n1", "type": "get_screen_lock", "title": "是否锁屏", "params": {}, "pos": {"x": 200, "y": 0}},
                {
                    "id": "n2",
                    "type": "module_call",
                    "title": "调用缺失模块",
                    "params": {"module_name": "missing_helper"},
                    "pos": {"x": 400, "y": 0},
                },
            ],
            "edges": [],
        }
        res_bad = run_post_apply_quality_check(bad_ir, [bad_mod], updated_module_names=["modules/bad_mod.py"])
        self.assertFalse(res_bad["passed"])
        self.assertGreaterEqual(res_bad["error_count"], 2)
        self.assertGreaterEqual(res_bad["warning_count"], 2)
        rules = {it["rule"] for it in res_bad["issues"]}
        self.assertIn("py38_syntax", rules)
        self.assertIn("missing_start_task", rules)
        self.assertIn("missing_module_ref", rules)
        self.assertIn("unbound_return_value", rules)
        self.assertIn("流式" if False else "Flow IR 1.0", res_bad["fix_prompt"])

        good_mod = {
            "filename": "modules/good_mod.py",
            "code": (
                '"""\n'
                "1. 模块概述与路径: modules/good_mod.py - 正常业务处理\n"
                "2. 依赖包: Python 标准库\n"
                "3. 入口函数与 importlib 示例: importlib.import_module('modules.good_mod')\n"
                "4. 入参说明: params (dict)\n"
                "5. 出参说明: dict\n"
                "6. 对接注意事项: 禁止硬编码\n"
                '"""\n'
                "from typing import Any, Dict\n\n"
                "def start_task(params: Dict[str, Any]) -> Dict[str, Any]:\n"
                '    return {"status": True, "msg": "ok", "data": params}\n'
            ),
        }
        good_ir = {
            "subflow_id": "sf_02",
            "name": "sf_02_core_business",
            "nodes": [
                {"id": "start", "type": "start", "title": "开始", "params": {}, "pos": {"x": 0, "y": 0}},
                {
                    "id": "n1",
                    "type": "get_screen_lock",
                    "title": "是否锁屏",
                    "params": {"output_var": "is_screen_locked"},
                    "pos": {"x": 200, "y": 0},
                },
                {
                    "id": "n2",
                    "type": "module_call",
                    "title": "调用正常模块",
                    "params": {"module_name": "good_mod"},
                    "pos": {"x": 400, "y": 0},
                },
            ],
            "edges": [],
        }
        res_good = run_post_apply_quality_check(good_ir, [good_mod], updated_module_names=["modules/good_mod.py"])
        self.assertTrue(res_good["passed"], f"预期通过，实际发现问题: {res_good['issues']}")
        self.assertEqual(res_good["fix_prompt"], "")

    def test_incremental_and_compact_planner_prompts(self) -> None:
        sk = build_default_skeleton("Token优化测试")
        sf0 = {
            "id": "sf_00",
            "layer_code": "00",
            "name": sk["subflows"][0]["name"],
            "description": sk["subflows"][0]["description"],
            "inputs": sk["subflows"][0]["inputs"],
            "outputs": sk["subflows"][0]["outputs"],
            "flow_ir": sk["subflows"][0]["flow_ir"],
        }
        full_p = build_rpa_chat_prompt(
            stage="development",
            user_message="给 00 层加上锁屏检查",
            project={"name": "Token优化测试", "pro_dir": "D:/RPA/Project/Tok"},
            active_subflow=sf0,
            configs=sk["configs"],
            modules=sk["modules"],
            recent_messages=[{"role": "user", "content": "hi"}, {"role": "assistant", "content": "ok"}],
            incremental=False,
        )
        inc_p = build_rpa_chat_prompt(
            stage="development",
            user_message="给 00 层加上锁屏检查",
            project={"name": "Token优化测试", "pro_dir": "D:/RPA/Project/Tok"},
            active_subflow=sf0,
            configs=sk["configs"],
            modules=sk["modules"],
            recent_messages=[{"role": "user", "content": "hi"}, {"role": "assistant", "content": "ok"}],
            incremental=True,
        )
        self.assertLess(len(inc_p), len(full_p) - 1000)
        self.assertIn("增量续聊提示", inc_p)

        compact_ctx = build_compact_planner_context(
            stage="development",
            user_message="给 00 层加上锁屏检查",
            project={"name": "Token优化测试", "pro_dir": "D:/RPA/Project/Tok"},
            active_subflow=sf0,
            configs=sk["configs"],
            modules=sk["modules"],
            canvas_scope="subflow",
            all_subflows=[sf0],
            main_flow=build_default_main_flow([sf0]),
        )
        self.assertLess(len(compact_ctx), len(full_p) * 0.65)
        self.assertIn("给 00 层加上锁屏检查", compact_ctx)
        planner_p = build_orchestrator_planner_prompt(full_p, "development", "subflow", compact_context=compact_ctx)
        self.assertIn("精简工程上下文", planner_p)
        self.assertNotIn("6 要素中文文档字符串", planner_p)

    def test_builtin_l5_seeds_idempotent_in_init_rpa_tables(self) -> None:
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        try:
            init_rpa_tables(conn)
            init_rpa_tables(conn)
            rows = conn.execute(
                "SELECT id, layer, name, status FROM rpa_kb_assets WHERE layer = 'L5' ORDER BY id"
            ).fetchall()
            self.assertEqual(len(rows), len(BUILTIN_L5_SEED_COMPONENTS))
            names = [r["name"] for r in rows]
            self.assertTrue(any("get_screen_lock" in n for n in names))
            self.assertTrue(all(r["status"] == "verified" for r in rows))
        finally:
            conn.close()

    def test_build_delivery_zip_bytes_contents(self) -> None:
        sk = build_default_skeleton("光大日结交付")
        subflows = []
        for idx, sf in enumerate(sk["subflows"]):
            subflows.append(
                {
                    "id": f"rpa_sf_{idx}",
                    "layer_code": sf["layer_code"],
                    "name": sf["name"],
                    "description": sf.get("description") or "",
                    "inputs": sf.get("inputs") or [],
                    "outputs": sf.get("outputs") or [],
                    "flow_ir": sf["flow_ir"],
                    "acceptance_status": sf["acceptance_status"],
                }
            )
        project = {
            "name": "光大日结交付",
            "description": "自动化日结报平仓流程",
            "pro_dir": "D:/RPA/Project/Everbright",
            "stage": "delivery",
            "requirements_ledger": sk["requirements_ledger"],
            "main_flow": build_default_main_flow(subflows),
        }
        zip_bytes = build_delivery_zip_bytes(
            project=project,
            subflows=subflows,
            configs=sk["configs"],
            modules=sk["modules"],
            ui_elements=[],
            kb_pitfalls=[],
        )
        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            names = set(zf.namelist())
            self.assertTrue(any(n.startswith("conf/") and n.endswith("_config.ini") for n in names))
            self.assertIn("CONSOLE_ASSETS_TODO.md", names)
            self.assertIn("README_DELIVERY.txt", names)
            self.assertIn("modules/config_loader.py", names)
            self.assertIn("flows/project_bundle.rpa-project.json", names)
            flow_jsons = [n for n in names if n.startswith("flows/sf_") and n.endswith(".flow_copy.json")]
            self.assertEqual(len(flow_jsons), len(subflows))
            for fn in flow_jsons:
                # 确保子流程文件名纯 ASCII，杜绝跨环境解压乱码
                self.assertTrue(all(ord(ch) < 128 for ch in fn), f"子流程文件含非 ASCII 字符: {fn}")
            self.assertIn("docs/光大日结交付_用户使用手册.docx", names)
            self.assertIn("docs/光大日结交付_测试手册.docx", names)
            self.assertIn("docs/光大日结交付_运维手册.docx", names)
            self.assertIn("docs/光大日结交付_SIT测试报告.xlsx", names)

    def test_uia_capturer_dpi_and_elevation_helpers(self) -> None:
        dpi_mode = uia_capturer.enable_windows_dpi_awareness()
        self.assertIsInstance(dpi_mode, str)
        self.assertTrue(len(dpi_mode) > 0)
        elev = uia_capturer.check_target_process_elevation(0)
        self.assertIn("agent_elevated", elev)
        self.assertIn("elevation_warning" if False else "warning", elev)
        payload = uia_capturer.format_captured_payload(
            chain=[{"ControlType": "Window", "ClassName": "Notepad", "AutomationId": "", "Name": "Demo", "Index": 0}],
            process_name="notepad.exe",
            window_class="Notepad",
            window_title="Demo",
            dpi_awareness=dpi_mode,
            agent_elevated=False,
            elevation_warning="目标窗口为管理员权限",
        )
        self.assertEqual(payload["dpi_awareness"], dpi_mode)
        self.assertIn("权限提示", payload["notes"])

    def test_rpa_router_aggregator_structure(self) -> None:
        agg_path = CLOUD_ROOT / "app" / "routers" / "rpa.py"
        src = agg_path.read_text(encoding="utf-8")
        tree = ast.parse(src, filename=str(agg_path))
        self.assertIn("ws_alias_router", src)
        included = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "include_router":
                if node.args and isinstance(node.args[0], ast.Name):
                    included.append(node.args[0].id)
        self.assertEqual(
            set(included),
            {"bridge_router", "models_router", "kb_router", "projects_router", "chat_router"},
        )


if __name__ == "__main__":
    unittest.main()
