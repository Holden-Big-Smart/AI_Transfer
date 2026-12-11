# -*- coding: utf-8 -*-
"""单元测试：Phase 2 SQLite 建表、5 层骨架、敏感扫描、分阶段 Prompt 及附件文档解析。"""

import ast
import base64
import builtins
import io
import json
from pathlib import Path
import re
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

from app.rpa.attachment_parser import (
    extract_docx_text,
    extract_xlsx_text,
    process_attachments,
)
from app.rpa.db import init_rpa_tables
from app.rpa.flow_builder import compile_flow_ir
from app.rpa.prompts import build_rpa_chat_prompt
from app.rpa.sensitive_scanner import scan_sensitive_prompt
from app.rpa.skeleton import build_default_main_flow, build_default_skeleton, normalize_subflow_name
import agy_bridge


def _make_sample_docx_bytes() -> bytes:
    doc_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:body>
    <w:p><w:r><w:t>RPA 需求说明书：每日对账</w:t></w:r></w:p>
    <w:tbl>
      <w:tr>
        <w:tc><w:p><w:r><w:t>字段</w:t></w:r></w:p></w:tc>
        <w:tc><w:p><w:r><w:t>规则</w:t></w:r></w:p></w:tc>
      </w:tr>
      <w:tr>
        <w:tc><w:p><w:r><w:t>金额</w:t></w:r></w:p></w:tc>
        <w:tc><w:p><w:r><w:t>保留两位小数</w:t></w:r></w:p></w:tc>
      </w:tr>
    </w:tbl>
  </w:body>
</w:document>"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", doc_xml.encode("utf-8"))
    return buf.getvalue()


def _make_sample_xlsx_bytes() -> bytes:
    ss_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" count="2" uniqueCount="2">
  <si><t>模块名</t></si>
  <si><t>mail_fetch</t></si>
</sst>"""
    sheet1_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <sheetData>
    <row r="1">
      <c r="A1" t="s"><v>0</v></c>
      <c r="B1" t="inlineStr"><is><t>说明</t></is></c>
    </row>
    <row r="2">
      <c r="A2" t="s"><v>1</v></c>
      <c r="B2" t="inlineStr"><is><t>收取每日邮件</t></is></c>
    </row>
  </sheetData>
</worksheet>"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("xl/sharedStrings.xml", ss_xml.encode("utf-8"))
        zf.writestr("xl/worksheets/sheet1.xml", sheet1_xml.encode("utf-8"))
    return buf.getvalue()


class TestRPAPhase2Backend(unittest.TestCase):
    def test_init_rpa_tables_idempotent(self) -> None:
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        init_rpa_tables(conn)
        init_rpa_tables(conn)
        tables = {
            r["name"]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        expected = {
            "rpa_projects",
            "rpa_configs",
            "rpa_subflows",
            "rpa_modules",
            "rpa_ui_elements",
            "rpa_messages",
            "rpa_kb_assets",
            "rpa_kb_versions",
        }
        self.assertTrue(expected.issubset(tables))
        conn.close()

    def test_default_5_layer_skeleton_compiles_cleanly(self) -> None:
        sk = build_default_skeleton("测试项目")
        self.assertEqual([s["layer_code"] for s in sk["subflows"]], ["00", "01", "02", "98", "99"])
        self.assertGreaterEqual(len(sk["configs"]), 5)
        self.assertEqual(len(sk["modules"]), 2)
        for sf in sk["subflows"]:
            self.assertFalse(sf["name"][0].isdigit(), f"子流程不能数字开头: {sf['name']}")
            self.assertTrue(sf["name"].startswith("sf_"))
            self.assertRegex(sf["name"], r"^[a-z][a-z0-9_]*$", f"子流程必须为纯英文小写蛇形命名: {sf['name']}")

        self.assertEqual(normalize_subflow_name("02_登录系统"), "sf_02_login")
        self.assertEqual(normalize_subflow_name("sf_02_登录系统"), "sf_02_login")
        self.assertEqual(normalize_subflow_name("00_初始化与环境校验"), "sf_00_init_env")
        self.assertEqual(normalize_subflow_name("", "01"), "sf_01_subflow")
        self.assertEqual(normalize_subflow_name("sf_03_batch_forward"), "sf_03_batch_forward")
        self.assertEqual(normalize_subflow_name("02_login_export"), "sf_02_login_export")
        self.assertEqual(normalize_subflow_name("outlook_prepare"), "outlook_prepare")

        # 验证历史数字开头子流程在 init_rpa_tables 时自动迁移加 sf_ 前缀
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        init_rpa_tables(conn)
        conn.execute(
            "INSERT INTO rpa_subflows (id, project_id, layer_code, name) VALUES ('sf_legacy_1', 'p1', '02', '02_历史旧子流程')"
        )
        conn.commit()
        init_rpa_tables(conn)
        migrated_name = conn.execute("SELECT name FROM rpa_subflows WHERE id = 'sf_legacy_1'").fetchone()["name"]
        self.assertEqual(migrated_name, "sf_02_历史旧子流程")
        conn.close()

        for sf in sk["subflows"]:
            res = compile_flow_ir({"subflow": sf["flow_ir"]}, pro_dir="D:/RPA/Project/Test", strict_hardcode=True)
            self.assertEqual(res["flow_copy"]["type"], "flow_copy")
            self.assertGreaterEqual(res["stats"]["compiled_nodes"], 1)

    def test_sensitive_scanner_detects_and_masks(self) -> None:
        text = (
            "客户文件夹在 D:\\Finance\\SecretData\\2026，联系人 ops@example.com，"
            "手机 13812345678，password='SuperSecret123'，服务器 10.20.30.40"
        )
        findings = scan_sensitive_prompt(text)
        categories = {f["category"] for f in findings}
        self.assertIn("win_path", categories)
        self.assertIn("email", categories)
        self.assertIn("phone_cn", categories)
        self.assertIn("secret_assignment", categories)
        self.assertIn("ipv4", categories)
        joined = json.dumps(findings, ensure_ascii=False)
        self.assertNotIn("SuperSecret123", joined)
        self.assertNotIn("13812345678", joined)

        safe_findings = scan_sensitive_prompt("请在 02_核心业务流程 中使用 {{config.dir_work}} 与 127.0.0.1")
        self.assertEqual(safe_findings, [])

    def test_stage_prompt_builder(self) -> None:
        sk = build_default_skeleton("电网对账")
        prompt = build_rpa_chat_prompt(
            stage="development",
            user_message="请帮我增加 Excel 清洗节点",
            project={"name": "电网对账", "pro_dir": "D:/RPA/Project/Grid"},
            active_subflow={"id": "sf_02", "layer_code": "02", "name": "02_核心业务流程", "flow_ir": sk["subflows"][2]["flow_ir"]},
            configs=sk["configs"],
            modules=sk["modules"],
            force_flow_ir=True,
            inline_docs=[{"name": "需求手册.docx", "text": "步骤1：登录系统", "truncated": False}],
            bridge_file_names=["screenshot_01.png"],
        )
        self.assertIn("_attachments", prompt)
        self.assertIn("需求手册.docx", prompt)
        self.assertIn("6 要素中文文档字符串", prompt)
        self.assertIn("Flow IR 1.0", prompt)

    def test_selection_scoped_prompt_builder(self) -> None:
        sk = build_default_skeleton("框选定向测试")
        sf0 = {
            "id": "rpa_sf_00",
            "layer_code": "00",
            "name": sk["subflows"][0]["name"],
            "description": sk["subflows"][0]["description"],
            "inputs": sk["subflows"][0]["inputs"],
            "outputs": sk["subflows"][0]["outputs"],
            "flow_ir": sk["subflows"][0]["flow_ir"],
        }
        sub_prompt = build_rpa_chat_prompt(
            stage="development",
            user_message="给这个加载配置节点加个重试逻辑",
            project={"name": "框选定向测试", "pro_dir": "D:/RPA/Project/Sel"},
            active_subflow=sf0,
            configs=sk["configs"],
            modules=sk["modules"],
            canvas_scope="subflow",
            selected_node_ids=["start", "n1"],
        )
        self.assertIn("用户框选定向修改目标", sub_prompt)
        self.assertIn("加载配置并校验环境", sub_prompt)
        self.assertIn("modules/config_loader.py", sub_prompt)

        main_flow = build_default_main_flow([sf0])
        main_prompt = build_rpa_chat_prompt(
            stage="development",
            user_message="调整这个子流程的输出字段",
            project={"name": "框选定向测试", "pro_dir": "D:/RPA/Project/Sel"},
            active_subflow=sf0,
            configs=sk["configs"],
            modules=sk["modules"],
            canvas_scope="main",
            all_subflows=[sf0],
            main_flow=main_flow,
            selected_node_ids=["rpa_sf_00"],
        )
        self.assertIn("Main 画布框选定向修改目标", main_prompt)
        self.assertIn(sf0["name"], main_prompt)

    def test_docx_xlsx_and_image_attachment_processing(self) -> None:
        docx_bytes = _make_sample_docx_bytes()
        xlsx_bytes = _make_sample_xlsx_bytes()

        self.assertIn("RPA 需求说明书：每日对账", extract_docx_text(docx_bytes))
        self.assertIn("金额 | 保留两位小数", extract_docx_text(docx_bytes))
        self.assertIn("mail_fetch | 收取每日邮件", extract_xlsx_text(xlsx_bytes))

        fake_png = b"\x89PNG\r\n\x1a\nfake"
        res = process_attachments(
            [
                {
                    "name": "需求手册.docx",
                    "mime_type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    "content_base64": base64.b64encode(docx_bytes).decode("ascii"),
                },
                {
                    "name": "参数表.xlsx",
                    "mime_type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    "content_base64": base64.b64encode(xlsx_bytes).decode("ascii"),
                },
                {
                    "name": "报错截图.png",
                    "mime_type": "image/png",
                    "content_base64": base64.b64encode(fake_png).decode("ascii"),
                },
            ]
        )
        self.assertEqual(len(res["inline_docs"]), 2)
        self.assertEqual(len(res["bridge_files"]), 1)
        self.assertEqual(res["bridge_files"][0]["name"], "报错截图.png")
        self.assertEqual(len(res["fallback_images"]), 1)
        self.assertEqual(len(res["meta_list"]), 3)

        # 超出 5 个附件应拦截
        with self.assertRaises(ValueError):
            process_attachments(
                [{"name": f"f{i}.txt", "mime_type": "text/plain", "content_base64": "YQ=="} for i in range(6)]
            )

    def test_agy_bridge_attachment_sandbox_and_overflow_cleanup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            long_prompt = "需求正文\n" + ("A" * 25000)
            att = [
                {
                    "name": "ui_error.png",
                    "mime_type": "image/png",
                    "content_base64": base64.b64encode(b"pngbytes").decode("ascii"),
                    "is_image": True,
                }
            ]
            eff_prompt, attach_dir = agy_bridge.prepare_task_attachments(
                sandbox_cwd=tmp_dir,
                task_id="rpa_task_demo01",
                prompt=long_prompt,
                attachments=att,
            )
            self.assertIsNotNone(attach_dir)
            self.assertLess(len(eff_prompt), 1000)
            self.assertIn("_full_prompt.md", eff_prompt)
            self.assertTrue((Path(attach_dir) / "_full_prompt.md").exists())
            self.assertEqual((Path(attach_dir) / "ui_error.png").read_bytes(), b"pngbytes")

            agy_bridge.cleanup_task_attachments(attach_dir)
            self.assertFalse(Path(attach_dir).exists())

    def test_export_bundle_route_has_no_undefined_symbols(self) -> None:
        rpa_router_path = CLOUD_ROOT / "app" / "rpa" / "routers" / "projects.py"
        src = rpa_router_path.read_text(encoding="utf-8")
        tree = ast.parse(src, filename=str(rpa_router_path))

        module_defs = set(dir(builtins))
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                module_defs.add(node.name)
            elif isinstance(node, ast.Assign):
                for t in node.targets:
                    if isinstance(t, ast.Name):
                        module_defs.add(t.id)
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                module_defs.add(node.target.id)
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                for alias in node.names:
                    module_defs.add(alias.asname or alias.name.split(".")[0])

        target_fn = None
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name == "export_rpa_project_bundle":
                target_fn = node
                break
        self.assertIsNotNone(target_fn)
        assert target_fn is not None

        local_defs = {arg.arg for arg in target_fn.args.args}
        for sub in ast.walk(target_fn):
            if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Store):
                local_defs.add(sub.id)
            elif isinstance(sub, ast.comprehension):
                for tgt in ast.walk(sub.target):
                    if isinstance(tgt, ast.Name):
                        local_defs.add(tgt.id)

        known = module_defs | local_defs
        loaded_names = {
            sub.id for sub in ast.walk(target_fn) if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Load)
        }
        missing = sorted(loaded_names - known)
        self.assertEqual(missing, [], f"export_rpa_project_bundle 存在未定义变量: {missing}")
        self.assertNotIn("req", loaded_names)
        self.assertNotIn("project_dict", loaded_names)
        self.assertNotIn("active_subflow", loaded_names)

    def test_split_rpa_routers_have_no_undefined_symbols(self) -> None:
        router_files = sorted((CLOUD_ROOT / "app" / "rpa" / "routers").glob("*.py"))
        self.assertGreaterEqual(len(router_files), 6)
        for rf in router_files:
            src = rf.read_text(encoding="utf-8")
            tree = ast.parse(src, filename=str(rf))
            module_defs = set(dir(builtins))
            for node in tree.body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    module_defs.add(node.name)
                elif isinstance(node, ast.Assign):
                    for t in node.targets:
                        if isinstance(t, ast.Name):
                            module_defs.add(t.id)
                elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                    module_defs.add(node.target.id)
                elif isinstance(node, (ast.Import, ast.ImportFrom)):
                    for alias in node.names:
                        module_defs.add(alias.asname or alias.name.split(".")[0])

            for fn in tree.body:
                if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                local_defs = set()
                for sub in ast.walk(fn):
                    if isinstance(sub, ast.arg):
                        local_defs.add(sub.arg)
                    elif isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                        local_defs.add(sub.name)
                    elif isinstance(sub, ast.ExceptHandler) and sub.name:
                        local_defs.add(sub.name)
                    elif isinstance(sub, (ast.Import, ast.ImportFrom)):
                        for alias in sub.names:
                            local_defs.add(alias.asname or alias.name.split(".")[0])
                    elif isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Store):
                        local_defs.add(sub.id)
                    elif isinstance(sub, ast.comprehension):
                        for tgt in ast.walk(sub.target):
                            if isinstance(tgt, ast.Name):
                                local_defs.add(tgt.id)
                known = module_defs | local_defs
                loaded_names = {
                    sub.id for sub in ast.walk(fn) if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Load)
                }
                missing = sorted(loaded_names - known)
                self.assertEqual(missing, [], f"{rf.name}:{fn.name} 存在未定义变量: {missing}")


if __name__ == "__main__":
    unittest.main()
