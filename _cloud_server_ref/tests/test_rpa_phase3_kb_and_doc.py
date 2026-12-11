# -*- coding: utf-8 -*-
"""单元测试：Phase 3 RPA 知识库（L1~L4 脱敏、门禁、版本 Diff、混合检索、旧项目导入）与 Flow-to-Doc / .docx 生成。"""

import io
import json
from pathlib import Path
import sqlite3
import sys
import unittest
import xml.etree.ElementTree as ET
import zipfile

REPO_ROOT = Path(__file__).resolve().parents[2]
CLOUD_ROOT = REPO_ROOT / "_cloud_server_ref"
if str(CLOUD_ROOT) not in sys.path:
    sys.path.insert(0, str(CLOUD_ROOT))

from app.rpa.db import init_rpa_tables
from app.rpa.doc_generator import (
    VALID_MANUAL_TYPES,
    build_minimal_docx_bytes,
    build_sit_report_xlsx_bytes,
    generate_project_manual,
)
from app.rpa.kb_engine import (
    STAGE_KB_LAYERS,
    bump_kb_version,
    diff_kb_versions,
    evaluate_kb_quality_gate,
    extract_component_spec_from_flow_copy,
    extract_legacy_project_candidates,
    format_kb_rag_context,
    parse_python_module_header,
    sanitize_kb_content,
    search_kb_assets,
)
from app.rpa.prompts import build_rpa_chat_prompt
from app.rpa.skeleton import build_default_main_flow, build_default_skeleton

VALID_6_ELEMENT_MODULE = '''"""
1. 模块概述与路径: modules/email_fetcher.py - 自动收取日报邮件并保存到工作区
2. 依赖包: imaplib, email (Python 标准库)
3. 入口函数与 importlib 示例:
   import importlib
   mod = importlib.import_module("modules.email_fetcher")
   self.mail_result = mod.start_task({})
4. 入参说明: params (dict) - {"save_dir": str}
5. 出参说明: {"status": bool, "msg": str, "data": dict | None}
6. 对接注意事项: 严禁硬编码邮箱密码，统一由云端资产变量注入
"""


class TaskProcessor:
    def execute(self, params):
        return {"status": True, "msg": "ok", "data": params}


def start_task(params):
    return TaskProcessor().execute(params or {})
'''


class TestRPAPhase3KbAndDoc(unittest.TestCase):
    def test_parse_module_header_and_quality_gate(self) -> None:
        ok_header = parse_python_module_header(VALID_6_ELEMENT_MODULE)
        self.assertTrue(ok_header["valid"])
        self.assertEqual(ok_header["missing_items"], [])
        self.assertTrue(ok_header["has_start_task"])

        gate_ok = evaluate_kb_quality_gate(
            "L1",
            {"filename": "modules/email_fetcher.py", "code": VALID_6_ELEMENT_MODULE},
            user_confirmed=True,
        )
        self.assertTrue(gate_ok["passed"])
        self.assertEqual(gate_ok["target_status"], "verified")

        gate_draft = evaluate_kb_quality_gate(
            "L1",
            {"filename": "modules/email_fetcher.py", "code": VALID_6_ELEMENT_MODULE},
            user_confirmed=False,
        )
        self.assertEqual(gate_draft["target_status"], "draft")

        bad_header = parse_python_module_header("def hello():\n    return 1\n")
        self.assertFalse(bad_header["valid"])
        self.assertGreaterEqual(len(bad_header["missing_items"]), 5)

    def test_sanitize_kb_content_strips_paths_secrets_emails_and_ptags(self) -> None:
        raw_l2 = {
            "pro_dir": "D:/ClientSecretBot/Project",
            "flow_ir": {
                "subflow_id": "sf_02",
                "name": "02_邮件归档",
                "nodes": [
                    {
                        "id": "n1",
                        "original_tag": "20261117154451702475",
                        "type": "code",
                        "title": "读取本地目录",
                        "params": {
                            "node_ptag": "PTAG_REAL_999",
                            "dir": "D:\\Users\\Alice\\Dayend\\data.xlsx",
                            "mail": "ops@bank.com",
                            "host": "10.20.30.40",
                            "code": "password = 'SuperSecret123'\npath = '{{config.dir_dayend}}'",
                        },
                    }
                ],
                "edges": [],
            },
        }
        sanitized, replacements = sanitize_kb_content("L2", raw_l2)
        self.assertNotIn("pro_dir", sanitized)
        node0 = sanitized["flow_ir"]["nodes"][0]
        self.assertNotIn("original_tag", node0)
        self.assertEqual(node0["params"]["node_ptag"], "")
        self.assertIn("{{config.path}}", node0["params"]["dir"])
        self.assertIn("{{config.email}}", node0["params"]["mail"])
        self.assertIn("{{config.host}}", node0["params"]["host"])
        self.assertNotIn("SuperSecret123", node0["params"]["code"])
        self.assertIn("dir_dayend", sanitized.get("required_configs", []))
        self.assertGreaterEqual(len(replacements), 5)

    def test_version_bump_diff_and_hybrid_search(self) -> None:
        self.assertEqual(bump_kb_version("1.0"), "1.1")
        self.assertEqual(bump_kb_version("1.9"), "1.10")

        diff_txt = diff_kb_versions(
            {"code": "def f():\n    return 1\n"},
            {"code": "def f():\n    return 2\n"},
            layer="L1",
            from_label="1.0",
            to_label="1.1",
        )
        self.assertIn("-    return 1", diff_txt)
        self.assertIn("+    return 2", diff_txt)

        assets = [
            {
                "id": "kb_1",
                "layer": "L1",
                "name": "modules/email_fetcher.py",
                "summary": "日报邮件自动收取与附件落盘",
                "tags": ["邮件", "imap"],
                "content": {"filename": "modules/email_fetcher.py"},
                "status": "verified",
                "use_count": 5,
                "current_version": "1.2",
            },
            {
                "id": "kb_draft",
                "layer": "L1",
                "name": "modules/email_draft.py",
                "summary": "未审核的邮件草稿",
                "tags": ["邮件"],
                "content": {},
                "status": "draft",
                "use_count": 99,
                "current_version": "1.0",
            },
            {
                "id": "kb_l4",
                "layer": "L4",
                "name": "Excel 兼容性检查阻塞",
                "summary": "另存 xls 时弹出 Compatibility Checker 导致后续 UIA 卡死",
                "tags": ["Excel", "弹窗"],
                "content": {
                    "error_pattern": "Compatibility Checker|无法定位窗口控件",
                    "root_cause": "未关闭 Excel AlertDisplay 或格式保存选项",
                    "fix_solution": "在保存前设置 excel.DisplayAlerts = False 或另存为 xlsx",
                },
                "status": "verified",
                "use_count": 3,
                "current_version": "1.0",
            },
        ]

        hits = search_kb_assets(assets, query="收取日报邮件", layers=["L1"], status_filter="verified", top_k=3)
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["id"], "kb_1")

        l4_hits = search_kb_assets(
            assets,
            query="Traceback: RuntimeError: Compatibility Checker dialog blocked",
            layers=["L4"],
            status_filter="verified",
            top_k=3,
        )
        self.assertEqual(len(l4_hits), 1)
        self.assertEqual(l4_hits[0]["id"], "kb_l4")

        rag_ctx = format_kb_rag_context("development", hits + l4_hits)
        self.assertIn("email_fetcher.py", rag_ctx)
        self.assertIn("Compatibility Checker", rag_ctx)

        prompt = build_rpa_chat_prompt(
            stage="development",
            user_message="生成邮件收取模块",
            project={"name": "日结", "pro_dir": "D:/RPA/Bot"},
            active_subflow=None,
            configs=[],
            modules=[],
            kb_context=rag_ctx,
        )
        self.assertIn("RPA 知识库实时检索命中参考", prompt)
        self.assertIn("email_fetcher.py", prompt)

    def test_extract_legacy_project_from_golden_fixture(self) -> None:
        fixture_path = CLOUD_ROOT / "tests" / "fixtures" / "golden_unlock_screen_flow_copy.json"
        golden = json.loads(fixture_path.read_text(encoding="utf-8"))
        cands = extract_legacy_project_candidates(
            flow_copies=[{"name": "自动解锁屏", "flow_copy": golden}],
            py_modules=[{"filename": "modules/email_fetcher.py", "code": VALID_6_ELEMENT_MODULE}],
        )
        layers = [c["layer"] for c in cands]
        self.assertIn("L1", layers)
        self.assertIn("L2", layers)
        l2 = next(c for c in cands if c["layer"] == "L2")
        self.assertGreaterEqual(len(l2["content"]["flow_ir"]["nodes"]), 1)

    def test_flow_to_doc_manual_and_docx_and_kb_index(self) -> None:
        conn = sqlite3.connect(":memory:")
        init_rpa_tables(conn)
        idx_names = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'").fetchall()
        }
        self.assertIn("idx_rpa_kb_assets_layer_status", idx_names)

        skel = build_default_skeleton("日终对账")
        proj_obj = {
            "name": "日终对账",
            "pro_dir": "D:/RPA/Project/Dayend",
            "stage": "delivery",
            "description": "每日自动对账并发送汇报邮件",
            "requirements_ledger": skel["requirements_ledger"],
        }
        sf_objs = [
            {
                "id": sf.get("id") or f"sf_{sf['layer_code']}",
                "layer_code": sf["layer_code"],
                "name": sf["name"],
                "description": sf.get("description", ""),
                "inputs": sf.get("inputs", []),
                "outputs": sf.get("outputs", []),
                "flow_ir": sf["flow_ir"],
                "acceptance_status": "verified",
            }
            for sf in skel["subflows"]
        ]

        self.assertEqual(VALID_MANUAL_TYPES, ("user", "test", "ops", "sit"))

        # 验证 DB 新增主流程与子流程契约列
        proj_cols = {r[1] for r in conn.execute("PRAGMA table_info(rpa_projects)").fetchall()}
        sf_cols = {r[1] for r in conn.execute("PRAGMA table_info(rpa_subflows)").fetchall()}
        self.assertIn("main_flow_json", proj_cols)
        self.assertTrue({"description", "inputs_json", "outputs_json"}.issubset(sf_cols))

        # 验证简化版用户使用手册：5 大通俗板块、不强制带技术细节
        user_doc = generate_project_manual(
            project=proj_obj,
            subflows=sf_objs,
            configs=skel["configs"],
            modules=skel["modules"],
            ui_elements=[],
            manual_type="user",
        )
        self.assertEqual(user_doc["manual_type"], "user")
        self.assertIn("用户使用手册", user_doc["title"])
        for expected_heading in (
            "## 1. 整体运行过程",
            "## 2. 怎么用（操作步骤）",
            "## 3. 需要准备的输入材料",
            "## 4. 产出的输出材料",
            "## 5. 注意事项",
        ):
            self.assertIn(expected_heading, user_doc["manual_markdown"])

        test_doc = generate_project_manual(
            project=proj_obj,
            subflows=sf_objs,
            configs=skel["configs"],
            modules=skel["modules"],
            ui_elements=[],
            manual_type="test",
        )
        self.assertEqual(test_doc["manual_type"], "test")
        self.assertIn("自动推导测试用例矩阵", test_doc["manual_markdown"])
        self.assertIn("TC-01", test_doc["manual_markdown"])

        ops_doc = generate_project_manual(
            project=proj_obj,
            subflows=sf_objs,
            configs=skel["configs"],
            modules=skel["modules"],
            ui_elements=[],
            manual_type="ops",
        )
        self.assertEqual(ops_doc["manual_type"], "ops")
        self.assertIn("上线巡检 Checklist", ops_doc["manual_markdown"])

        # 验证 SIT 测试报告与 7 页签原生 Excel (.xlsx) 输出
        sit_doc = generate_project_manual(
            project=proj_obj,
            subflows=sf_objs,
            configs=skel["configs"],
            modules=skel["modules"],
            ui_elements=[],
            include_module_code_pages=True,
            manual_type="sit",
        )
        self.assertEqual(sit_doc["manual_type"], "sit")
        self.assertIn("SIT 测试报告", sit_doc["title"])
        self.assertIsInstance(sit_doc.get("sit_data"), dict)
        self.assertGreaterEqual(len(sit_doc["code_pages"]), 1)
        self.assertIn("<h1>", sit_doc["manual_html"])

        xlsx_bytes = build_sit_report_xlsx_bytes(sit_doc["sit_data"])
        with zipfile.ZipFile(io.BytesIO(xlsx_bytes), "r") as xzf:
            xnames = set(xzf.namelist())
            self.assertIn("[Content_Types].xml", xnames)
            self.assertIn("xl/workbook.xml", xnames)
            self.assertIn("xl/styles.xml", xnames)
            for idx in range(1, 8):
                sheet_path = f"xl/worksheets/sheet{idx}.xml"
                self.assertIn(sheet_path, xnames)
                ET.fromstring(xzf.read(sheet_path))
            wb_xml = xzf.read("xl/workbook.xml").decode("utf-8")
            for sheet_name in ("說明", "前置條件", "測試數據", "測試用例", "缺陷記錄", "結果匯總", "待確認事項"):
                self.assertIn(sheet_name, wb_xml)
            summary_xml = xzf.read("xl/worksheets/sheet6.xml").decode("utf-8")
            self.assertIn("COUNTIF(", summary_xml)
            self.assertIn("COUNTIFS(", summary_xml)
            self.assertIn("驗收簽核", summary_xml)

        docx_bytes = build_minimal_docx_bytes(test_doc["title"], test_doc["manual_markdown"])
        with zipfile.ZipFile(io.BytesIO(docx_bytes), "r") as zf:
            names = set(zf.namelist())
            self.assertIn("[Content_Types].xml", names)
            self.assertIn("word/styles.xml", names)
            self.assertIn("word/document.xml", names)
            doc_xml = zf.read("word/document.xml").decode("utf-8")
            self.assertIn("日终对账", doc_xml)
            self.assertIn("<w:tbl>", doc_xml)
            self.assertIn("<w:tblHeader/>", doc_xml)
            self.assertIn('w:val="Title"', doc_xml)
            self.assertIn('w:val="Heading2"', doc_xml)
            self.assertIn("<w:b/>", doc_xml)
            self.assertIn("Consolas", doc_xml)
            self.assertNotIn("| :--- |", doc_xml)
            self.assertNotIn("```", doc_xml)
            self.assertNotIn("**", doc_xml)
            self.assertNotIn("## ", doc_xml)

        h1_docx = build_minimal_docx_bytes("独立标题", "# 章节一\n\n正文 **加粗** 与 `code`\n")
        with zipfile.ZipFile(io.BytesIO(h1_docx), "r") as zf:
            h1_xml = zf.read("word/document.xml").decode("utf-8")
            self.assertIn('w:val="Heading1"', h1_xml)
            self.assertIn("章节一", h1_xml)
            self.assertNotIn("**", h1_xml)
            self.assertNotIn("`code`", h1_xml)

    def test_main_flow_architecture_and_segmented_prompts(self) -> None:
        skel = build_default_skeleton("资金流水归档")
        sf_rows = [
            {
                "id": f"sf_{sf['layer_code']}",
                "layer_code": sf["layer_code"],
                "name": sf["name"],
                "description": sf.get("description", ""),
                "inputs": sf.get("inputs", []),
                "outputs": sf.get("outputs", []),
                "flow_ir": sf["flow_ir"],
            }
            for sf in skel["subflows"]
        ]
        main_flow = build_default_main_flow(sf_rows)
        # start + logic_try_main + logic_if_init + logic_if_prepare + 5 个子流程卡片 = 9 个节点
        self.assertEqual(len(main_flow["nodes"]), 9)
        node_ids = {n.get("id") for n in main_flow["nodes"]}
        self.assertTrue({"start", "logic_try_main", "logic_if_init", "logic_if_prepare"}.issubset(node_ids))
        self.assertEqual(main_flow["nodes"][0]["node_kind"], "start")
        self.assertEqual(main_flow["nodes"][0]["title"], "开始")
        self.assertGreaterEqual(len(main_flow["edges"]), 10)
        src_pins = {e.get("source_pin") for e in main_flow["edges"]}
        self.assertTrue({"EPin_Flow_Out1", "EPin_Flow_Out2", "EPin_Sub_Out|1", "EPin_Sub_Out|2"}.issubset(src_pins))
        self.assertTrue(any(e.get("kind") == "exception" for e in main_flow["edges"]))
        self.assertTrue(any(e.get("data_contract") for e in main_flow["edges"]))

        main_prompt = build_rpa_chat_prompt(
            stage="planning",
            user_message="请按业务流程拆分主画布子流程并明确传参",
            project={"name": "资金流水归档", "pro_dir": "D:/RPA/Bot"},
            active_subflow=sf_rows[2],
            configs=skel["configs"],
            modules=skel["modules"],
            canvas_scope="main",
            all_subflows=sf_rows,
            main_flow=main_flow,
        )
        self.assertIn("main_architecture", main_prompt)
        self.assertIn("Main 主编排", main_prompt)

        sub_prompt = build_rpa_chat_prompt(
            stage="development",
            user_message="只开发当前子流程内部节点",
            project={"name": "资金流水归档", "pro_dir": "D:/RPA/Bot"},
            active_subflow=sf_rows[2],
            configs=skel["configs"],
            modules=skel["modules"],
            canvas_scope="subflow",
            all_subflows=sf_rows,
            main_flow=main_flow,
        )
        self.assertIn("单子流程分段开发（严禁越界修改其他子流程）", sub_prompt)
        self.assertIn(sf_rows[2]["name"], sub_prompt)

    def test_l5_component_spec_parse_gate_rag_and_prompt_discipline(self) -> None:
        sample_lock_fc = {
            "data": {
                "LineList": [
                    {
                        "LineStart": {"Pidx": "2026121113213930119/EPin_Sub_Out|1", "Px": "2620", "Py": "2511"},
                        "LineEnd": {"Pidx": "2026121113213930121/EPin_Flow_In", "Px": "2730", "Py": "2459"},
                        "LineTag": "2026121113213930136",
                        "LineType": 0,
                    }
                ],
                "NodeList": [
                    {
                        "NodePanelData": {
                            "RetPins": [{"Pin_EnumID": "EPin_Ret1", "Pin_TVarName": "tvar_1"}],
                        },
                        "NodeProperty": {
                            "EP_Gen": {"EP_Gen_NOTE": '{"val": "5qOA5p+l5b2T5YmN5qGM6Z2i5piv5ZCm5aSE5LqO6ZSB5bGP54q25oCB"}'},
                            "EP_RET": {"EPin_Ret1": '{"val": "aXNfc2NyZWVuX2xvY2tlZA=="}'},
                        },
                        "NodeUI": {
                            "NodeSubType": "EnumWidget_Program_GetScreenLock",
                            "NodeTag": "2026121113213930121",
                            "NodeTitle": "是否锁屏",
                            "NodePx": "2733",
                            "NodePy": "2419",
                        },
                    }
                ],
                "ProDir": "D:/Program Files (x86)/ISRPA-Projects/自定义邮箱",
            },
            "type": "flow_copy",
        }

        parsed = extract_component_spec_from_flow_copy(sample_lock_fc)
        self.assertEqual(parsed["node_count"], 1)
        primary = parsed["primary"]
        self.assertIsNotNone(primary)
        assert primary is not None
        self.assertEqual(primary["node_subtype"], "EnumWidget_Program_GetScreenLock")
        self.assertEqual(primary["ir_type"], "get_screen_lock")
        self.assertEqual(primary["output_var_example"], "is_screen_locked")
        self.assertIn("EPin_Ret1", primary["ret_pins"])

        l5_content = {
            "component_name": primary["title"],
            "ir_type": primary["ir_type"],
            "node_subtype": primary["node_subtype"],
            "return_spec": "int，1=锁屏，0=非锁屏（不是 True/False）",
            "binding_guide": primary["suggested_binding_guide"],
            "usage_scenarios": "无人值守前检查电脑是否锁屏",
            "caveats": "严禁写 is True，必须判断 == 1",
            "sample_flow_ir": primary["sample_flow_ir"],
        }
        sanitized_l5, _ = sanitize_kb_content("L5", l5_content)
        self.assertNotIn("original_tag", sanitized_l5["sample_flow_ir"]["nodes"][0])
        gate_l5 = evaluate_kb_quality_gate("L5", sanitized_l5, user_confirmed=True)
        self.assertTrue(gate_l5["passed"])
        self.assertEqual(gate_l5["target_status"], "verified")

        # development 阶段应同时包含 L4 避坑与 L5 组件规格卡
        self.assertIn("L4", STAGE_KB_LAYERS["development"])
        self.assertIn("L5", STAGE_KB_LAYERS["development"])

        kb_assets = [
            {
                "id": "kb_l5_lock",
                "layer": "L5",
                "name": primary["suggested_name"],
                "summary": "返回 1/0 整数而非 True/False",
                "tags": primary["suggested_tags"],
                "content": sanitized_l5,
                "status": "verified",
                "use_count": 3,
                "current_version": "1.0",
            },
            {
                "id": "kb_l4_lock",
                "layer": "L4",
                "name": "get_screen_lock 返回值误判 True/False",
                "summary": "锁屏判断走错分支",
                "tags": ["是否锁屏", "get_screen_lock"],
                "content": {
                    "error_pattern": "get_screen_lock|是否锁屏",
                    "root_cause": "误以为返回 True/False",
                    "fix_solution": "绑定 output_var 并判断 == 1",
                },
                "status": "verified",
                "use_count": 2,
                "current_version": "1.0",
            },
        ]
        hits = search_kb_assets(
            kb_assets,
            query="开发 sf_00 初始化 get_screen_lock 是否锁屏检测",
            layers=STAGE_KB_LAYERS["development"],
            status_filter="verified",
            top_k=6,
        )
        hit_layers = {h["layer"] for h in hits}
        self.assertEqual(hit_layers, {"L4", "L5"})

        rag_txt = format_kb_rag_context("development", hits)
        self.assertIn("1=锁屏，0=非锁屏", rag_txt)
        self.assertIn("params.output_var='is_screen_locked'", rag_txt)

        # Prompt 纪律检查
        prompt = build_rpa_chat_prompt(
            stage="development",
            user_message="检查当前电脑是否锁屏",
            project={"name": "测试项目", "pro_dir": "D:/RPA/Test"},
            active_subflow={"id": "sf_00", "layer_code": "00", "name": "sf_00_init", "flow_ir": {"nodes": [], "edges": []}},
            configs=[],
            modules=[],
            kb_context=rag_txt,
        )
        self.assertIn("EnumWidget_Program_GetScreenLock", prompt)
        self.assertIn("严禁猜测", prompt)
        self.assertIn("modules/*.py", prompt)


if __name__ == "__main__":
    unittest.main()
