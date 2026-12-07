# -*- coding: utf-8 -*-
"""单元测试：Phase 2 SQLite 建表、5 层骨架、敏感扫描、分阶段 Prompt 及附件文档解析。"""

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

from app.rpa.attachment_parser import (
    extract_docx_text,
    extract_xlsx_text,
    process_attachments,
)
from app.rpa.db import init_rpa_tables
from app.rpa.flow_builder import compile_flow_ir
from app.rpa.prompts import build_rpa_chat_prompt
from app.rpa.sensitive_scanner import scan_sensitive_prompt
from app.rpa.skeleton import build_default_skeleton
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


if __name__ == "__main__":
    unittest.main()
