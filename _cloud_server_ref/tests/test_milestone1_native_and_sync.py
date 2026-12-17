# -*- coding: utf-8 -*-
"""Milestone 1 单元测试：ISRPA 依赖白名单、邮件安全门控、同步修改清单 Diff 与原生艺赛旗工程读写。"""

import io
import json
from pathlib import Path
import sqlite3
import sys
import unittest
import zipfile

REPO_ROOT = Path(__file__).resolve().parents[2]
CLOUD_ROOT = REPO_ROOT / "_cloud_server_ref"
if str(CLOUD_ROOT) not in sys.path:
    sys.path.insert(0, str(CLOUD_ROOT))

from app.rpa.db import init_rpa_tables
from app.rpa.doc_generator import build_delivery_zip_bytes
from app.rpa.isearch_project_io import (
    STUDIO_VERSION,
    build_native_isearch_project_files,
    build_native_isearch_project_zip_bytes,
    compile_main_flow_to_seq,
    compile_subflow_to_seq,
)
from app.rpa.isearch_sdk_catalog import (
    extract_imported_top_modules,
    find_uninstalled_imports,
)
from app.rpa.quality_checker import run_post_apply_quality_check
from app.rpa.skeleton import build_default_main_flow, build_default_skeleton
from app.rpa.sync_manifest import capture_project_snapshot, compute_sync_manifest


def _compliant_doc_header(mod_name: str) -> str:
    return (
        '"""\n'
        f"1. 模块概述与路径: modules/{mod_name}.py - 测试模块\n"
        "2. 依赖包: configparser, pathlib\n"
        "3. 入口函数与 importlib 示例:\n"
        f'   import importlib; mod = importlib.import_module("modules.{mod_name}"); mod.start_task({{}})\n'
        "4. 入参说明: params (dict)\n"
        "5. 出参说明: {\"status\": bool, \"msg\": str, \"data\": dict | None}\n"
        "6. 对接注意事项: 无硬编码\n"
        '"""\n'
    )


class TestMilestone1NativeAndSync(unittest.TestCase):
    def test_sdk_catalog_whitelist_and_uninstalled_detection(self) -> None:
        code_ok = (
            "import os\n"
            "import configparser\n"
            "import openpyxl\n"
            "import win32com.client\n"
            "import uiautomation as auto\n"
            "from PIL import Image\n"
            "import cv2\n"
            "import ubpa.iexcel as iexcel\n"
            "import iresource\n"
            "from modules import config_loader\n"
        )
        imported = extract_imported_top_modules(code_ok)
        self.assertIn("openpyxl", imported)
        self.assertIn("win32com", imported)
        self.assertEqual(find_uninstalled_imports(code_ok, local_module_stems={"config_loader"}), [])

        code_bad = "import playwright\nfrom polars import DataFrame\nimport unknown_fancy_lib\n"
        unknown = find_uninstalled_imports(code_bad)
        self.assertEqual(unknown, ["playwright", "polars", "unknown_fancy_lib"])

    def test_quality_checker_dependency_and_mail_safety_gate(self) -> None:
        # 1. 默认骨架零误报，且已内置邮件与 SIT 配置
        skel = build_default_skeleton("M1TestBot")
        cfg_keys = {(c["kind"], c["section"], c["key_name"]): c["default_value"] for c in skel["configs"]}
        self.assertEqual(cfg_keys[("config_ini", "mail", "send_mode")], "draft")
        self.assertIn("EB.DEMO@ebhk.com", cfg_keys[("config_ini", "mail", "recipient_whitelist")])
        self.assertEqual(cfg_keys[("config_ini", "sit", "enable_evidence")], "true")

        res_skel = run_post_apply_quality_check(
            subflow_ir=skel["subflows"][0]["flow_ir"],
            modules=skel["modules"],
        )
        self.assertTrue(res_skel["passed"], f"骨架自检应全部通过: {res_skel['issues']}")

        # 2. 未预装依赖拦截
        bad_dep_mod = {
            "filename": "modules/web_bot.py",
            "code": _compliant_doc_header("web_bot")
            + "import playwright\n\ndef start_task(params: dict) -> dict:\n    return {'status': True, 'msg': 'ok', 'data': None}\n",
        }
        res_dep = run_post_apply_quality_check(subflow_ir=None, modules=[bad_dep_mod])
        self.assertFalse(res_dep["passed"])
        self.assertTrue(any(i["rule"] == "uninstalled_dependency" and i["severity"] == "error" for i in res_dep["issues"]))

        # 3. 邮件未做草稿与白名单门控拦截
        unsafe_mail_mod = {
            "filename": "modules/unsafe_mailer.py",
            "code": _compliant_doc_header("unsafe_mailer")
            + "import win32com.client\n"
            + "def start_task(params: dict) -> dict:\n"
            + "    ol = win32com.client.Dispatch('Outlook.Application')\n"
            + "    mail = ol.CreateItem(0)\n"
            + "    mail.To = params.get('to', '')\n"
            + "    mail.Send()\n"
            + "    return {'status': True, 'msg': 'sent', 'data': None}\n",
        }
        res_unsafe = run_post_apply_quality_check(subflow_ir=None, modules=[unsafe_mail_mod])
        self.assertTrue(any(i["rule"] == "mail_safety_gate" and i["severity"] == "error" for i in res_unsafe["issues"]))

        # 4. 合规邮件模块（draft 模式开关 + .Save() + recipient_whitelist 校验）放行
        safe_mail_mod = {
            "filename": "modules/safe_mailer.py",
            "code": _compliant_doc_header("safe_mailer")
            + "import win32com.client\n"
            + "def start_task(params: dict) -> dict:\n"
            + "    send_mode = str(params.get('send_mode') or 'draft').lower()\n"
            + "    whitelist = [x.strip().lower() for x in str(params.get('recipient_whitelist') or '').split(',') if x.strip()]\n"
            + "    target = str(params.get('to') or '').strip().lower()\n"
            + "    if target not in whitelist:\n"
            + "        return {'status': False, 'msg': '收件人不在白名单', 'data': None}\n"
            + "    ol = win32com.client.Dispatch('Outlook.Application')\n"
            + "    mail = ol.CreateItem(0)\n"
            + "    mail.To = target\n"
            + "    if send_mode == 'send':\n"
            + "        mail.Send()\n"
            + "    else:\n"
            + "        mail.Save()\n"
            + "    return {'status': True, 'msg': 'ok', 'data': None}\n",
        }
        res_safe = run_post_apply_quality_check(subflow_ir=None, modules=[safe_mail_mod])
        self.assertFalse(any(i["rule"] == "mail_safety_gate" for i in res_safe["issues"]), res_safe["issues"])

    def test_sync_manifest_filters_unchanged_and_tracks_diffs(self) -> None:
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        init_rpa_tables(conn)

        conn.execute(
            "INSERT INTO rpa_projects (id, owner_user_id, owner_name, name, main_flow_json) VALUES (?, ?, ?, ?, ?)",
            ("p1", "u1", "tester", "DemoProj", '{"nodes":[],"edges":[]}'),
        )
        conn.execute(
            "INSERT INTO rpa_subflows (id, project_id, layer_code, name, description, flow_ir_json) VALUES (?, ?, ?, ?, ?, ?)",
            (
                "sf1",
                "p1",
                "02",
                "sf_02_core",
                "核心流程",
                json.dumps(
                    {
                        "subflow_id": "sf1",
                        "name": "sf_02_core",
                        "nodes": [
                            {"id": "start", "type": "start", "title": "开始", "pos": {"x": 20, "y": 140}},
                            {"id": "n1", "type": "log", "title": "旧日志", "params": {"message": '"hi"'}, "pos": {"x": 220, "y": 140}},
                        ],
                        "edges": [{"id": "e1", "source": "start", "target": "n1"}],
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        conn.execute(
            "INSERT INTO rpa_modules (id, project_id, filename, summary, code) VALUES (?, ?, ?, ?, ?)",
            ("m1", "p1", "modules/worker.py", "worker", "def start_task(params):\n    return {'status': True}\n"),
        )
        conn.commit()

        before = capture_project_snapshot(conn, "p1")
        same_after = capture_project_snapshot(conn, "p1")
        manifest_noop = compute_sync_manifest(before, same_after)
        self.assertFalse(manifest_noop["has_changes"])
        self.assertEqual(manifest_noop["total_items"], 0)

        # 真实修改：更新模块代码 + 修改 n1 标题 + 新增 n2 + 新增 config.ini
        conn.execute(
            "UPDATE rpa_modules SET code = ? WHERE id = ?",
            ("def start_task(params):\n    x = 1\n    return {'status': True, 'data': x}\n", "m1"),
        )
        conn.execute(
            "UPDATE rpa_subflows SET flow_ir_json = ? WHERE id = ?",
            (
                json.dumps(
                    {
                        "subflow_id": "sf1",
                        "name": "sf_02_core",
                        "nodes": [
                            {"id": "start", "type": "start", "title": "开始", "pos": {"x": 20, "y": 140}},
                            {"id": "n1", "type": "log", "title": "新日志节点", "params": {"message": '"hi"'}, "pos": {"x": 220, "y": 140}},
                            {"id": "n2", "type": "wait", "title": "等待3秒", "params": {"wait_time": "3"}, "pos": {"x": 460, "y": 140}},
                        ],
                        "edges": [
                            {"id": "e1", "source": "start", "target": "n1"},
                            {"id": "e2", "source": "n1", "target": "n2"},
                        ],
                    },
                    ensure_ascii=False,
                ),
                "sf1",
            ),
        )
        conn.execute(
            "INSERT INTO rpa_configs (id, project_id, kind, section, key_name, default_value, var_type, description) "
            "VALUES ('c1', 'p1', 'config_ini', 'mail', 'send_mode', 'draft', 'string', '邮件模式')",
        )
        conn.commit()

        after = capture_project_snapshot(conn, "p1")
        manifest_changed = compute_sync_manifest(before, after)
        self.assertTrue(manifest_changed["has_changes"])
        self.assertEqual(len(manifest_changed["modules_changed"]), 1)
        self.assertEqual(manifest_changed["modules_changed"][0]["bare_name"], "worker")
        self.assertGreater(manifest_changed["modules_changed"][0]["added_lines"], 0)

        self.assertEqual(len(manifest_changed["subflows_changed"]), 1)
        sf_diff = manifest_changed["subflows_changed"][0]
        self.assertEqual([n["id"] for n in sf_diff["added_nodes"]], ["n2"])
        self.assertEqual([n["id"] for n in sf_diff["modified_nodes"]], ["n1"])
        self.assertTrue(sf_diff["edges_changed"])
        self.assertEqual(len(manifest_changed["configs_changed"]), 1)
        conn.close()

    def test_native_isearch_project_structure_and_zip(self) -> None:
        skel = build_default_skeleton("NetDownDemo")
        subflows = []
        for idx, sf in enumerate(skel["subflows"], start=1):
            sf_copy = dict(sf)
            sf_copy["id"] = f"rpa_sf_{idx}"
            subflows.append(sf_copy)

        main_flow = build_default_main_flow(subflows)
        project = {
            "id": "rpa_proj_demo",
            "name": "NetDownDemo",
            "description": "原生工程导出测试",
            "pro_dir": "D:/RPA/Project/NetDownDemo",
            "main_flow": main_flow,
        }

        files = build_native_isearch_project_files(
            project=project,
            subflows=subflows,
            configs=skel["configs"],
            modules=skel["modules"],
            base_ts="20261216140000",
        )
        self.assertIn("Project.pro", files)
        self.assertIn("Project.inf", files)
        self.assertIn("Project.int", files)
        self.assertIn("Main.seq", files)
        self.assertIn("codes/GlobalFun.py", files)
        self.assertIn("codes/modules/__init__.py", files)
        self.assertIn("codes/modules/config_loader.py", files)
        self.assertIn("codes/modules/resources/elements.json", files)
        self.assertIn("conf/netdowndemo_config.ini", files)

        pro_json = json.loads(files["Project.pro"].decode("utf-8"))
        self.assertEqual(pro_json["ProInfo"]["ProStudio"], STUDIO_VERSION)
        mod_names = {m["name"] for m in pro_json["SeqPythonModuleList"]}
        self.assertEqual(mod_names, {"config_loader", "post_hooks", "error_handler"})

        seq_tag_by_name = {s["seq"]: s["seqtag"] for s in pro_json["SequenceList"]}
        self.assertIn("Main", seq_tag_by_name)
        for sf in subflows:
            self.assertIn(sf["name"], seq_tag_by_name)
            self.assertIn(f"{sf['name']}.seq", files)
            sf_seq = json.loads(files[f"{sf['name']}.seq"].decode("utf-8"))
            begin_nodes = [n for n in sf_seq["NodeList"] if n["NodeUI"]["NodeSubType"] == "EnumWidget_Begin"]
            self.assertEqual(len(begin_nodes), 1)
            begin_tag = begin_nodes[0]["NodeUI"]["NodeTag"]
            self.assertTrue(
                any(line["LineStart"]["Pidx"].startswith(f"{begin_tag}/") for line in sf_seq["LineList"]),
                f"{sf['name']}.seq 应包含从开始节点连出的 LineList",
            )

        main_seq = json.loads(files["Main.seq"].decode("utf-8"))
        main_begins = [n for n in main_seq["NodeList"] if n["NodeUI"]["NodeSubType"] == "EnumWidget_Begin"]
        self.assertEqual(len(main_begins), 1)
        subflow_calls = [
            n for n in main_seq["NodeList"] if n["NodeUI"]["NodeSubType"] == "EnumWidget_Program_subflow"
        ]
        self.assertEqual(len(subflow_calls), len(subflows))
        all_seqtags = set(seq_tag_by_name.values())
        for call_node in subflow_calls:
            self.assertIn(call_node["NodeUI"]["NodePTag"], all_seqtags)

        ini_txt = files["conf/netdowndemo_config.ini"].decode("utf-8")
        self.assertIn("[mail]", ini_txt)
        self.assertIn("send_mode = draft", ini_txt)
        self.assertIn("EB.DEMO@ebhk.com", ini_txt)

        # 验证原生 ZIP 导出与完整交付包 ZIP 均包含有效原生工程目录
        native_zip, safe_proj = build_native_isearch_project_zip_bytes(
            project=project,
            subflows=subflows,
            configs=skel["configs"],
            modules=skel["modules"],
        )
        with zipfile.ZipFile(io.BytesIO(native_zip), "r") as zf:
            names = set(zf.namelist())
            self.assertIn(f"{safe_proj}/Project.pro", names)
            self.assertIn(f"{safe_proj}/Main.seq", names)
            self.assertIn(f"{safe_proj}/codes/modules/config_loader.py", names)

        delivery_zip = build_delivery_zip_bytes(
            project=project,
            subflows=subflows,
            configs=skel["configs"],
            modules=skel["modules"],
        )
        with zipfile.ZipFile(io.BytesIO(delivery_zip), "r") as zf:
            d_names = set(zf.namelist())
            self.assertIn(f"isearch_project/{safe_proj}/Project.pro", d_names)
            self.assertIn(f"isearch_project/{safe_proj}/Main.seq", d_names)

    def test_native_seq_lines_normalized_pins_unique_tags_and_wait_seconds(self) -> None:
        from app.rpa.component_registry import unwrap_val

        subflows = [
            {
                "id": "rpa_sf_0",
                "layer_code": "00",
                "name": "sf_00_init_env",
                "flow_ir": {
                    "subflow_id": "rpa_sf_0",
                    "name": "sf_00_init_env",
                    "nodes": [
                        {"id": "start", "type": "start", "pos": {"x": 20, "y": 140}},
                        {"id": "w1", "type": "wait", "title": "等待2秒", "params": {"seconds": 2}, "pos": {"x": 220, "y": 140}},
                    ],
                    "edges": [
                        {"source": "start", "target": "w1"},
                    ],
                },
            },
            {
                "id": "rpa_sf_98",
                "layer_code": "98",
                "name": "sf_98_post_hooks",
                "flow_ir": {"nodes": [{"id": "start", "type": "start", "pos": {"x": 20, "y": 140}}], "edges": []},
            },
        ]
        main_flow = {
            "nodes": [
                {"id": "start", "node_kind": "start", "type": "start", "pos": {"x": 20, "y": 145}},
                {"id": "logic_try", "node_kind": "logic", "type": "try", "pos": {"x": 180, "y": 145}},
                {"id": "rpa_sf_0", "node_kind": "subflow", "subflow_id": "rpa_sf_0", "pos": {"x": 420, "y": 120}},
                {"id": "rpa_sf_98", "node_kind": "subflow", "subflow_id": "rpa_sf_98", "pos": {"x": 1850, "y": 120}},
            ],
            "edges": [
                {"source": "start", "target": "logic_try"},
                # 故意传 EPin_Flow_Out 测试 try 引脚规范化
                {"source": "logic_try", "target": "rpa_sf_0", "source_pin": "EPin_Flow_Out", "kind": "flow"},
                {"source": "logic_try", "target": "rpa_sf_98", "source_pin": "EPin_Flow_Out", "kind": "exception"},
            ],
        }
        files = build_native_isearch_project_files(
            project={"id": "p_seq", "name": "SeqPinTest", "main_flow": main_flow},
            subflows=subflows,
            configs=[],
            modules=[],
            base_ts="20261216143000",
        )
        pro = json.loads(files["Project.pro"].decode("utf-8"))
        all_seqtags = {s["seqtag"] for s in pro["SequenceList"]}

        seen_node_tags = set()
        for seq_fname in ("Main.seq", "sf_00_init_env.seq", "sf_98_post_hooks.seq"):
            seq_obj = json.loads(files[seq_fname].decode("utf-8"))
            node_tags_here = set()
            for n in seq_obj["NodeList"]:
                nt = n["NodeUI"]["NodeTag"]
                self.assertNotIn(nt, seen_node_tags, f"{seq_fname} 中发现跨文件 NodeTag 碰撞: {nt}")
                self.assertNotIn(nt, all_seqtags, f"{seq_fname} NodeTag 与 SequenceList seqtag 碰撞: {nt}")
                seen_node_tags.add(nt)
                node_tags_here.add(nt)
            for ln in seq_obj["LineList"]:
                self.assertEqual(ln["LineType"], 0)
                s_tag, s_pin = ln["LineStart"]["Pidx"].split("/", 1)
                e_tag, _e_pin = ln["LineEnd"]["Pidx"].split("/", 1)
                self.assertIn(s_tag, node_tags_here)
                self.assertIn(e_tag, node_tags_here)
                self.assertNotEqual(s_pin, "")

        main_seq = json.loads(files["Main.seq"].decode("utf-8"))
        try_pins = {
            ln["LineStart"]["Pidx"].split("/", 1)[1]
            for ln in main_seq["LineList"]
            if "EPin_Flow_Out" in ln["LineStart"]["Pidx"]
        }
        self.assertIn("EPin_Flow_Out1", try_pins)
        self.assertIn("EPin_Flow_Out2", try_pins)

        # 验证 x=1850 节点已被正常偏移至 > 2300，而未倒流至 Begin 左侧
        sf98_nodes = [n for n in main_seq["NodeList"] if n["NodeUI"].get("NodeSubType") == "EnumWidget_Program_subflow"]
        self.assertTrue(all(float(n["NodeUI"]["NodePx"]) >= 2300 for n in sf98_nodes))

        # 验证 wait seconds=2 映射
        sf0_seq = json.loads(files["sf_00_init_env.seq"].decode("utf-8"))
        wait_nodes = [n for n in sf0_seq["NodeList"] if n["NodeUI"].get("NodeSubType") == "Custom_time1"]
        self.assertEqual(len(wait_nodes), 1)
        self.assertEqual(unwrap_val(wait_nodes[0]["NodeProperty"]["EP_CONTROL"]["EPC_wait_time"]), "2")


if __name__ == "__main__":
    unittest.main()
