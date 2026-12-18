# -*- coding: utf-8 -*-
"""Milestone 5 单元测试：纯英文配置命名与双模式开关、下载文件组件往返、控制台上线清单、官方参考知识库与 APAStudio 日志解析。"""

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

from app.rpa.client_agent_hub import (
    ALLOWED_RPC_ACTIONS,
    resolve_public_client_agent_ws_url,
)
from app.rpa.component_registry import unwrap_val
from app.rpa.db import init_rpa_tables
from app.rpa.doc_generator import build_console_assets_todo_md, build_delivery_zip_bytes
from app.rpa.flow_builder import compile_flow_ir
from app.rpa.flow_decompiler import decompile_flow_copy
from app.rpa.isearch_project_io import build_native_isearch_project_zip_bytes, compile_subflow_to_seq
from app.rpa.quality_checker import check_graph_integrity
from app.rpa.ref_knowledge import list_ref_docs, search_ref_chunks
from app.rpa.skeleton import (
    build_default_main_flow,
    build_default_skeleton,
    ensure_subflow_start_node,
    lift_diamond_convergences,
    normalize_config_filename,
    normalize_edge_pin,
)
import dcm_client_agent


class TestMilestone5StudioRefKbAndConfig(unittest.TestCase):
    def test_normalize_config_filename_and_dual_mode_skeleton(self) -> None:
        cfg_cn = normalize_config_filename("日结上手报平仓")
        self.assertTrue(cfg_cn.isascii())
        self.assertTrue(cfg_cn.endswith("_config.ini"))

        cfg_custom = normalize_config_filename("任意项目", "Net_Down_v2.ini")
        self.assertEqual(cfg_custom, "net_down_v2_config.ini")

        cfg_explicit = normalize_config_filename("任意项目", "net_down_config.ini")
        self.assertEqual(cfg_explicit, "net_down_config.ini")

        skel = build_default_skeleton("Net Down", config_filename="net_down_config.ini")
        configs = skel["configs"]
        self.assertTrue(
            any(
                c.get("kind") == "self_var"
                and c.get("key_name") == "self.use_console_data"
                and str(c.get("default_value")).lower() == "false"
                for c in configs
            )
        )
        sf_init = next(sf for sf in skel["subflows"] if sf["name"] == "sf_00_init_env")
        node_types = {n.get("type") for n in sf_init["flow_ir"]["nodes"]}
        self.assertIn("if", node_types)
        self.assertIn("cloud_download_file", node_types)
        self.assertIn("cloud_get_var", node_types)

    def test_cloud_download_file_roundtrip_and_project_pro_global_vars(self) -> None:
        flow_ir = {
            "nodes": [
                {
                    "id": "dl_1",
                    "type": "cloud_download_file",
                    "title": "下载文件",
                    "params": {
                        "file_name": "net_down_config.ini",
                        "down_path": "D:/RPA/Project/Net_down/conf",
                        "is_lasted": True,
                        "is_overwrite": "user",
                        "whether_overwrite": True,
                        "output_var": "dl_ok",
                    },
                    "pos": {"x": 320, "y": 240},
                }
            ],
            "edges": [],
        }
        compiled = compile_flow_ir(flow_ir, pro_dir="D:/RPA/Project/Net_down", tag_timestamp="20261217140000")
        fc = compiled["flow_copy"]
        self.assertEqual(fc["data"]["NodeList"][0]["NodeUI"]["NodeSubType"], "EnumWidget_Cloud_DownloadFile")

        decomp = decompile_flow_copy(fc)
        dl_nodes = [n for n in decomp["subflow"]["nodes"] if n.get("type") == "cloud_download_file"]
        self.assertEqual(len(dl_nodes), 1)
        node0 = dl_nodes[0]
        self.assertIn("net_down_config.ini", str(node0["params"]["file_name"]))
        self.assertIn("D:/RPA/Project/Net_down/conf", str(node0["params"]["down_path"]))
        self.assertEqual(node0["params"]["output_var"], "dl_ok")

        skel = build_default_skeleton("Net Down", config_filename="net_down_config.ini")
        sf_with_ids = [{"id": f"sf_{i}", **sf} for i, sf in enumerate(skel["subflows"])]
        main_flow = build_default_main_flow(sf_with_ids)
        project = {
            "id": "proj_m5",
            "name": "Net Down",
            "description": "M5 Test",
            "pro_dir": "D:/RPA/Project/Net_down",
            "config_filename": "net_down_config.ini",
            "main_flow": main_flow,
        }
        zip_bytes, _ = build_native_isearch_project_zip_bytes(
            project=project,
            subflows=sf_with_ids,
            configs=skel["configs"],
            modules=skel["modules"],
            ui_elements=[],
        )
        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            names = zf.namelist()
            self.assertIn("Net Down/conf/net_down_config.ini", names)
            self.assertNotIn("Net Down/conf/config.ini", names)
            pro_json = json.loads(zf.read("Net Down/Project.pro").decode("utf-8"))
            gv_names = {g["varname"]: g for g in pro_json.get("GlobalVar") or []}
            self.assertIn("use_console_data", gv_names)
            self.assertEqual(gv_names["use_console_data"]["vardef"], "False")
            self.assertIn("config_path", gv_names)
            self.assertIn("net_down_config.ini", gv_names["config_path"]["vardef"])

    def test_console_assets_todo_and_delivery_zip(self) -> None:
        skel = build_default_skeleton("Mail Demo", config_filename="mail_demo_config.ini")
        sf_with_ids = [{"id": f"sf_{i}", **sf} for i, sf in enumerate(skel["subflows"])]
        main_flow = build_default_main_flow(sf_with_ids)
        project = {
            "id": "proj_todo",
            "name": "Mail Demo",
            "description": "Console TODO test",
            "pro_dir": "D:/RPA/Project/MailDemo",
            "config_filename": "mail_demo_config.ini",
            "main_flow": main_flow,
        }
        todo_md = build_console_assets_todo_md(project, skel["configs"])
        self.assertIn("mail_demo_config.ini", todo_md)
        self.assertIn("use_console_data", todo_md)
        self.assertIn("PC_Unlock_Password", todo_md)

        delivery_bytes = build_delivery_zip_bytes(
            project=project,
            subflows=sf_with_ids,
            configs=skel["configs"],
            modules=skel["modules"],
            ui_elements=[],
        )
        with zipfile.ZipFile(io.BytesIO(delivery_bytes), "r") as dzf:
            dnames = dzf.namelist()
            self.assertIn("conf/mail_demo_config.ini", dnames)
            self.assertIn("CONSOLE_ASSETS_TODO.md", dnames)

    def test_builtin_ref_kb_seed_and_rag_search(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "m5_ref.db"
            conn = sqlite3.connect(str(db_path))
            conn.row_factory = sqlite3.Row
            init_rpa_tables(conn)

            docs = list_ref_docs(conn)
            keys = {d["source_key"] for d in docs}
            self.assertIn("apa_studio_manual", keys)
            self.assertIn("ubpa_sdk_catalog", keys)

            sdk_hits = search_ref_chunks(conn, "ioutlook write_excel", top_k=5)
            self.assertTrue(len(sdk_hits) > 0)
            self.assertTrue(any(h["doc_type"] == "ubpa_sdk" for h in sdk_hits))

            manual_hits = search_ref_chunks(conn, "全局变量 控制台 下载文件", top_k=5)
            self.assertTrue(len(manual_hits) > 0)
            conn.close()

    def test_parse_rpa_studio_log_and_client_agent_parity(self) -> None:
        sample_log = (
            "[2026-12-17 13:48:22,822] [C:/Users/kingh/Downloads/Net_down/codes/Main.py] - "
            "[sf_02_core_business] [执行报表导出] [SNTag:20261217134816394135] []\n"
            "Traceback (most recent call last):\n"
            '  File "Main.py", line 88, in sf_02_core_business\n'
            "ValueError: demo parse error\n"
            "运行异常\n"
        )
        parsed = dcm_client_agent.parse_rpa_studio_log(
            sample_log,
            executor_exit={"cmd_code": "1", "cmd_msg": "runtime error", "task_type": "exit"},
        )
        self.assertFalse(parsed["ok"])
        self.assertEqual(parsed["cmd_code"], "1")
        self.assertEqual(parsed["last_step"]["flow"], "sf_02_core_business")
        self.assertEqual(parsed["last_step"]["node_id"], "20261217134816394135")
        self.assertIn("ValueError: demo parse error", parsed["traceback"])

        self.assertIn("run_in_studio", ALLOWED_RPC_ACTIONS)
        self.assertIn("fetch_latest_studio_log", ALLOWED_RPC_ACTIONS)
        root_bytes = (REPO_ROOT / "tools" / "dcm_client_agent.py").read_bytes()
        asset_bytes = (CLOUD_ROOT / "app" / "rpa" / "assets" / "dcm_client_agent.py").read_bytes()
        self.assertEqual(root_bytes, asset_bytes)

    def test_lift_diamond_convergences_and_cloud_string_quoting(self) -> None:
        # 1) 复现 sf_99 双线汇合：n4(if) -> n5/n6 -> n7
        sf99_bad = {
            "subflow_id": "sf_99",
            "name": "sf_99_error_cleanup",
            "nodes": [
                {"id": "start", "type": "start", "title": "开始", "pos": {"x": 20, "y": 140}},
                {"id": "n4", "type": "if", "title": "是否成功", "params": {"conditions": [{"value": "True", "mode": 2}]}, "pos": {"x": 200, "y": 140}},
                {"id": "n5", "type": "log", "title": "记录成功", "params": {"outputs": [{"value": '"ok"', "mode": 2}]}, "pos": {"x": 420, "y": 40}},
                {"id": "n6", "type": "log", "title": "记录失败", "params": {"outputs": [{"value": '"fail"', "mode": 2}]}, "pos": {"x": 420, "y": 240}},
                {"id": "n7", "type": "code", "title": "回写子流程输出 cleanup_status", "params": {"code": "self.cleanup_status = True"}, "pos": {"x": 660, "y": 140}},
            ],
            "edges": [
                {"source": "start", "source_pin": "EPin_Flow_Out", "target": "n4", "target_pin": "EPin_Flow_In", "kind": "flow"},
                {"source": "n4", "source_pin": "true", "target": "n5", "target_pin": "EPin_Flow_In", "kind": "flow"},
                {"source": "n4", "source_pin": "false", "target": "n6", "target_pin": "EPin_Flow_In", "kind": "flow"},
                {"source": "n5", "source_pin": "EPin_Flow_Out", "target": "n7", "target_pin": "EPin_Flow_In", "kind": "flow"},
                {"source": "n6", "source_pin": "EPin_Flow_Out", "target": "n7", "target_pin": "EPin_Flow_In", "kind": "flow"},
            ],
        }
        # 质量检查器应能对未修复的原始双线汇合 IR 报 error
        qc_issues = check_graph_integrity(active_subflow_ir=sf99_bad)
        self.assertTrue(
            any(i.get("rule") == "multi_flow_in_convergence" and i.get("severity") == "error" for i in qc_issues)
        )

        fixed_99 = ensure_subflow_start_node(sf99_bad)
        edges_99 = {(e["source"], e["source_pin"], e["target"], e["target_pin"]) for e in fixed_99["edges"]}
        self.assertIn(("n4", "EPin_Flow_Out", "n7", "EPin_Flow_In"), edges_99)
        self.assertNotIn(("n5", "EPin_Flow_Out", "n7", "EPin_Flow_In"), edges_99)
        self.assertNotIn(("n6", "EPin_Flow_Out", "n7", "EPin_Flow_In"), edges_99)
        self.assertEqual(check_graph_integrity(active_subflow_ir=fixed_99), [])

        # 2) 复现 sf_00 双线汇合与云端变量/文件参数加引号
        sf00_bad = {
            "subflow_id": "sf_00",
            "name": "sf_00_init_env",
            "nodes": [
                {"id": "start", "type": "start", "title": "开始", "pos": {"x": 20, "y": 140}},
                {"id": "n_if", "type": "if", "title": "是否控制台", "params": {"conditions": [{"value": "False", "mode": 2}]}, "pos": {"x": 160, "y": 140}},
                {"id": "n_dl", "type": "cloud_download_file", "title": "下载文件", "params": {"file_name": "mail_test_config.ini", "down_path": "./conf", "owner_scope": "user"}, "pos": {"x": 400, "y": 40}},
                {"id": "n_gv", "type": "cloud_get_var", "title": "获取变量", "params": {"var_name": "PC_Unlock_Password"}, "pos": {"x": 640, "y": 40}},
                {"id": "n_gv_expr", "type": "cloud_get_var", "title": "动态变量", "params": {"var_name": "self.unlock_key"}, "pos": {"x": 640, "y": 120}},
                {"id": "n_local", "type": "log", "title": "本地日志", "params": {"outputs": [{"value": '"local"', "mode": 2}]}, "pos": {"x": 400, "y": 240}},
                {"id": "n1", "type": "code", "title": "加载配置", "params": {"code": "self.init_result = {}"}, "pos": {"x": 880, "y": 140}},
            ],
            "edges": [
                {"source": "start", "source_pin": "flow_out", "target": "n_if", "target_pin": "flow_in"},
                {"source": "n_if", "source_pin": "true", "target": "n_dl", "target_pin": "flow_in"},
                {"source": "n_dl", "source_pin": "flow_out", "target": "n_gv", "target_pin": "flow_in"},
                {"source": "n_gv", "source_pin": "flow_out", "target": "n1", "target_pin": "flow_in"},
                {"source": "n_if", "source_pin": "false", "target": "n_local", "target_pin": "flow_in"},
                {"source": "n_local", "source_pin": "flow_out", "target": "n1", "target_pin": "flow_in"},
            ],
        }
        seq00 = compile_subflow_to_seq({"id": "sf_00", "name": "sf_00_init_env", "flow_ir": sf00_bad})
        in_counts = {}
        out_counts = {}
        for ln in seq00["LineList"]:
            ep = ln["LineEnd"]["Pidx"]
            sp = ln["LineStart"]["Pidx"]
            in_counts[ep] = in_counts.get(ep, 0) + 1
            out_counts[sp] = out_counts.get(sp, 0) + 1
        self.assertTrue(all(v <= 1 for v in in_counts.values()), f"存在多入度合流: {in_counts}")
        self.assertTrue(all(v <= 1 for v in out_counts.values()), f"存在单引脚多出边: {out_counts}")

        by_title = {n["NodeUI"]["NodeTitle"]: n for n in seq00["NodeList"]}
        dl_prop = by_title["下载文件"]["NodeProperty"]["EP_CONTROL"]
        self.assertEqual(unwrap_val(dl_prop["EPC_path"]), "'mail_test_config.ini'")
        self.assertEqual(unwrap_val(dl_prop["EPC_down_path"]), "'./conf'")
        self.assertEqual(unwrap_val(dl_prop["EPC_is_overwrite"]), "'user'")
        gv_prop = by_title["获取变量"]["NodeProperty"]["EP_CONTROL"]
        self.assertEqual(unwrap_val(gv_prop["EP_CONTROL_NAME"]), "'PC_Unlock_Password'")
        gv_expr_prop = by_title["动态变量"]["NodeProperty"]["EP_CONTROL"]
        self.assertEqual(unwrap_val(gv_expr_prop["EP_CONTROL_NAME"]), "self.unlock_key")

        # 3) 3 路嵌套 IF 菱形合流测试
        nested_nodes = [
            {"id": "start", "type": "start", "title": "开始"},
            {"id": "if1", "type": "if", "title": "外层IF"},
            {"id": "if2", "type": "if", "title": "内层IF"},
            {"id": "leaf_a", "type": "log", "title": "A"},
            {"id": "leaf_b", "type": "log", "title": "B"},
            {"id": "leaf_c", "type": "log", "title": "C"},
            {"id": "after", "type": "code", "title": "后续"},
        ]
        nested_edges = [
            {"source": "start", "source_pin": "EPin_Flow_Out", "target": "if1", "target_pin": "EPin_Flow_In", "kind": "flow"},
            {"source": "if1", "source_pin": "EPin_Sub_Out|1", "target": "if2", "target_pin": "EPin_Flow_In", "kind": "flow"},
            {"source": "if1", "source_pin": "EPin_Sub_Out|2", "target": "leaf_a", "target_pin": "EPin_Flow_In", "kind": "flow"},
            {"source": "if2", "source_pin": "EPin_Sub_Out|1", "target": "leaf_b", "target_pin": "EPin_Flow_In", "kind": "flow"},
            {"source": "if2", "source_pin": "EPin_Sub_Out|2", "target": "leaf_c", "target_pin": "EPin_Flow_In", "kind": "flow"},
            {"source": "leaf_a", "source_pin": "EPin_Flow_Out", "target": "after", "target_pin": "EPin_Flow_In", "kind": "flow"},
            {"source": "leaf_b", "source_pin": "EPin_Flow_Out", "target": "after", "target_pin": "EPin_Flow_In", "kind": "flow"},
            {"source": "leaf_c", "source_pin": "EPin_Flow_Out", "target": "after", "target_pin": "EPin_Flow_In", "kind": "flow"},
        ]
        lifted = lift_diamond_convergences(nested_nodes, nested_edges)
        lifted_pairs = {(e["source"], e["source_pin"], e["target"], e["target_pin"]) for e in lifted}
        self.assertIn(("if1", "EPin_Flow_Out", "after", "EPin_Flow_In"), lifted_pairs)
        self.assertEqual(sum(1 for e in lifted if e["target"] == "after"), 1)

    def test_resolve_public_client_agent_ws_url_preserves_8443_port(self) -> None:
        # 1) Nginx proxy_set_header Host $host 剥离 8443 时自动补回 :8443
        ws1 = resolve_public_client_agent_ws_url(
            headers={"host": "www.dacsmy.online", "x-forwarded-proto": "https"},
            url_scheme="http",
            url_netloc="127.0.0.1:8000",
        )
        self.assertEqual(ws1, "wss://www.dacsmy.online:8443/api/rpa/ws/client-agent")

        # 2) 前端带 origin 或浏览器带 Referer 时精准保留 :8443
        ws2 = resolve_public_client_agent_ws_url(
            headers={"host": "www.dacsmy.online", "referer": "https://www.dacsmy.online:8443/rpa"},
            origin_param="https://www.dacsmy.online:8443",
        )
        self.assertEqual(ws2, "wss://www.dacsmy.online:8443/api/rpa/ws/client-agent")

        # 3) 自定义域名与端口（忽略 localhost）正确拼接 wss://host:port
        ws3 = resolve_public_client_agent_ws_url(
            headers={"host": "www.dacsmy.online", "referer": "http://localhost:5173/"},
            origin_param="https://rpa.example.com:9443",
        )
        self.assertEqual(ws3, "wss://rpa.example.com:9443/api/rpa/ws/client-agent")

    def test_normalize_edge_pins_fixes_ai_semantic_aliases(self) -> None:
        raw_ir = {
            "subflow_id": "sf_01",
            "name": "sf_01_prepare_data",
            "nodes": [
                {"id": "start", "type": "start", "title": "开始", "pos": {"x": 20, "y": 140}},
                {"id": "n1", "type": "log", "title": "记录", "params": {"outputs": [{"value": '"hi"', "mode": 2}]}, "pos": {"x": 220, "y": 140}},
                {"id": "n2", "type": "if", "title": "条件", "params": {"conditions": [{"value": "True", "mode": 2}]}, "pos": {"x": 420, "y": 140}},
                {"id": "n3", "type": "try", "title": "Try", "params": {}, "pos": {"x": 620, "y": 140}},
                {"id": "n4", "type": "for", "title": "For", "params": {"array_item": "range(2)", "item": "i"}, "pos": {"x": 820, "y": 140}},
                {"id": "n5_false", "type": "log", "title": "假分支", "params": {"outputs": [{"value": '"false"', "mode": 2}]}, "pos": {"x": 620, "y": 280}},
                {"id": "n5_catch", "type": "log", "title": "异常分支", "params": {"outputs": [{"value": '"catch"', "mode": 2}]}, "pos": {"x": 820, "y": 280}},
                {"id": "n5_body", "type": "log", "title": "循环体", "params": {"outputs": [{"value": '"body"', "mode": 2}]}, "pos": {"x": 1020, "y": 80}},
                {"id": "n5_done", "type": "log", "title": "收尾", "params": {"outputs": [{"value": '"done"', "mode": 2}]}, "pos": {"x": 1020, "y": 220}},
            ],
            "edges": [
                {"source": "start", "source_pin": "flow_out", "target": "n1", "target_pin": "flow_in"},
                {"source": "n1", "source_pin": "flow_out", "target": "n2", "target_pin": "flow_in"},
                {"source": "n2", "source_pin": "true", "target": "n3", "target_pin": "flow_in"},
                {"source": "n2", "source_pin": "false", "target": "n5_false", "target_pin": "flow_in"},
                {"source": "n3", "source_pin": "try", "target": "n4", "target_pin": "flow_in"},
                {"source": "n3", "source_pin": "catch", "target": "n5_catch", "target_pin": "flow_in"},
                {"source": "n4", "source_pin": "body", "target": "n5_body", "target_pin": "flow_in"},
                {"source": "n4", "source_pin": "done", "target": "n5_done", "target_pin": "flow_in"},
            ],
        }
        norm_ir = ensure_subflow_start_node(raw_ir)
        pins = [(e["source"], e["source_pin"], e["target"], e["target_pin"]) for e in norm_ir["edges"]]
        self.assertEqual(
            pins,
            [
                ("start", "EPin_Flow_Out", "n1", "EPin_Flow_In"),
                ("n1", "EPin_Flow_Out", "n2", "EPin_Flow_In"),
                ("n2", "EPin_Sub_Out|1", "n3", "EPin_Flow_In"),
                ("n2", "EPin_Sub_Out|2", "n5_false", "EPin_Flow_In"),
                ("n3", "EPin_Flow_Out1", "n4", "EPin_Flow_In"),
                ("n3", "EPin_Flow_Out2", "n5_catch", "EPin_Flow_In"),
                ("n4", "EPin_Sub_Out1", "n5_body", "EPin_Flow_In"),
                ("n4", "EPin_Sub_Out2", "n5_done", "EPin_Flow_In"),
            ],
        )

        # 同时验证 compile_flow_ir 直接接收未清洗的别名也能正确编译所有 LineList 连线
        compiled = compile_flow_ir(raw_ir, pro_dir="D:/RPA/Project/Demo", tag_timestamp="20261217153500")
        lines = compiled["flow_copy"]["data"]["LineList"]
        self.assertEqual(len(lines), 7)  # start->n1 之外全部 7 条内部边完整编译
        self.assertTrue(any(ln["LineStart"]["Pidx"].endswith("/EPin_Sub_Out|1") for ln in lines))
        self.assertTrue(any(ln["LineStart"]["Pidx"].endswith("/EPin_Sub_Out|2") for ln in lines))
        self.assertTrue(any(ln["LineStart"]["Pidx"].endswith("/EPin_Flow_Out2") for ln in lines))

    def test_detect_isrpa_studio_subdir_and_shortcut_open(self) -> None:
        from unittest import mock

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir) / "ISRPA"
            (root / "Studio").mkdir(parents=True)
            (root / "Python").mkdir(parents=True)
            (root / "Robot").mkdir(parents=True)
            studio_bin = root / "Studio" / "RPAStudio.exe"
            shortcut_bin = root / "RPAShortcut.exe"
            robot_bin = root / "Robot" / "RPAAssistRobot.exe"
            py_bin = root / "Python" / "pythons.exe"
            for f in (studio_bin, shortcut_bin, robot_bin, py_bin):
                f.write_bytes(b"MZ")

            proj_dir = Path(tmpdir) / "DemoProj"
            proj_dir.mkdir(parents=True)
            pro_file = proj_dir / "Project.pro"
            pro_file.write_text("{}", encoding="utf-8")

            with mock.patch.object(dcm_client_agent, "_list_running_processes", return_value=[]):
                info = dcm_client_agent.detect_isrpa_installation(str(root))
            self.assertTrue(info["installed"])
            self.assertEqual(Path(info["studio_exe"]), studio_bin.resolve())
            self.assertEqual(Path(info["shortcut_exe"]), shortcut_bin.resolve())
            self.assertEqual(Path(info["player_exe"]), robot_bin.resolve())

            with mock.patch.object(dcm_client_agent, "_list_running_processes", return_value=[]), \
                 mock.patch.object(dcm_client_agent, "_LAST_STUDIO_LAUNCH_MONO", 0.0), \
                 mock.patch.object(dcm_client_agent.subprocess, "Popen") as mock_popen:
                res = dcm_client_agent.open_studio(
                    {"project_pro_path": str(pro_file), "bring_to_front": False},
                    custom_isrpa_dir=str(root),
                )
            self.assertTrue(res["ok"])
            self.assertEqual(res["launcher"], "RPAShortcut.exe")
            mock_popen.assert_called_once()
            called_cmd = mock_popen.call_args[0][0]
            self.assertEqual(Path(called_cmd[0]), shortcut_bin.resolve())
            self.assertEqual(Path(called_cmd[1]), pro_file.resolve())

        real_isrpa = dcm_client_agent.detect_isrpa_installation()
        if real_isrpa.get("installed"):
            self.assertTrue(bool(real_isrpa.get("studio_exe")))
            self.assertTrue(bool(real_isrpa.get("shortcut_exe")))

    def test_if_three_pin_continuation_and_error_handler_skeleton(self) -> None:
        self.assertEqual(normalize_edge_pin("if", "EPin_Flow_Out", "source"), "EPin_Flow_Out")
        self.assertEqual(normalize_edge_pin("if", "flow_out", "source"), "EPin_Flow_Out")
        self.assertEqual(normalize_edge_pin("if", "true", "source"), "EPin_Sub_Out|1")
        self.assertEqual(normalize_edge_pin("if", "false", "source"), "EPin_Sub_Out|2")

        skel = build_default_skeleton("ErrorDemo")
        sf_init = next(sf for sf in skel["subflows"] if sf["name"] == "sf_00_init_env")
        init_edges = {(e["source"], e["source_pin"], e["target"]) for e in sf_init["flow_ir"]["edges"]}
        self.assertIn(("n_if_console", "EPin_Flow_Out", "n1"), init_edges)
        self.assertIn(("n_if_console", "EPin_Sub_Out|1", "n_dl_cfg"), init_edges)
        self.assertIn(("n_if_console", "EPin_Sub_Out|2", "n_local_log"), init_edges)
        self.assertNotIn(("n_get_unlock", "EPin_Flow_Out", "n1"), init_edges)
        self.assertNotIn(("n_local_log", "EPin_Flow_Out", "n1"), init_edges)

        sf_99 = next(sf for sf in skel["subflows"] if sf["name"] == "sf_99_error_cleanup")
        self.assertTrue(
            any(n.get("type") == "module_call" and (n.get("params") or {}).get("module_name") == "error_handler" for n in sf_99["flow_ir"]["nodes"])
        )
        err_mod = next((m for m in skel["modules"] if m["filename"] == "modules/error_handler.py"), None)
        self.assertIsNotNone(err_mod)

        # 验证生成的 error_handler.py 可在临时目录安全执行并写审计日志
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            (root / "conf").mkdir(parents=True)
            (root / "codes" / "modules").mkdir(parents=True)
            (root / "conf" / "error_demo_config.ini").write_text(
                "[mail]\nsend_mode = draft\nrecipient_whitelist = EB.DEMO@ebhk.com\n[notify]\nmail_to = EB.DEMO@ebhk.com\n",
                encoding="utf-8",
            )
            mod_file = root / "codes" / "modules" / "error_handler.py"
            mod_file.write_text(err_mod["code"], encoding="utf-8")

            import importlib.util

            spec = importlib.util.spec_from_file_location("test_error_handler_mod", str(mod_file))
            loaded = importlib.util.module_from_spec(spec)
            assert spec is not None and spec.loader is not None
            spec.loader.exec_module(loaded)
            res = loaded.start_task({"err_msg": "测试异常触发", "config_path": "error_demo_config.ini"})
            self.assertTrue(res["status"])
            self.assertTrue(Path(res["data"]["log_path"]).is_file())

    def test_extract_executor_json_objects_real_multiline_and_chunked(self) -> None:
        chunk1 = (
            "2026-12-17 13:58:53,081: NOTICE [S1P18116]->RPAExecutor.exe: OnCopyData Recv CopyData: {\n"
            '    "cmd_code": "0",\n'
            '    "log_path": "D:/ISRPA/Logs/2026-12-17/RPAStudio/20261217135853020.log",\n'
            '    "proc_name": "Net_down",\n'
            '    "sessionid": "20261217135853020",\n'
            '    "task_type": "run"\n'
            "}\n"
            "2026-12-17 13:58:53,090: NOTICE [S1P18116]->RPAExecutor.exe: [PythonProManager::OnDispatch] :{\n"
            '    "cmd_code": "0",\n'
            '    "proc_name": "Net_down",\n'
            '    "sessionid": "20261217135853020",\n'
        )
        objs1, rem1 = dcm_client_agent._extract_executor_json_objects(chunk1)
        self.assertEqual(len(objs1), 1)
        self.assertEqual(objs1[0]["task_type"], "run")
        self.assertEqual(objs1[0]["sessionid"], "20261217135853020")
        self.assertTrue(rem1.startswith("{"))

        chunk2 = rem1 + (
            '    "task_type": "run"\n'
            "}\n"
            '2026-12-17 13:58:57,994: NOTICE [S1P18116]->RPAExecutor.exe: [PythonProManager::OnDispatch] :{"cmd_code":"0","cmd_msg":"success","sessionid":"20261217135853020","task_type":"exit"}\n'
        )
        objs2, rem2 = dcm_client_agent._extract_executor_json_objects(chunk2)
        self.assertEqual(len(objs2), 2)
        self.assertEqual(objs2[0]["task_type"], "run")
        self.assertEqual(objs2[1]["task_type"], "exit")
        self.assertEqual(objs2[1]["cmd_msg"], "success")
        self.assertEqual(rem2, "")

    def test_fetch_latest_studio_log_with_real_executor_format_and_rect_compat(self) -> None:
        # 1) 验证 _rect_to_tuple 同时兼容 4 元组与对象属性形式
        self.assertEqual(dcm_client_agent._rect_to_tuple((10, 20, 110, 60)), (10, 20, 110, 60))

        class _RectObj:
            left, top, right, bottom = 5, 15, 85, 45

        self.assertEqual(dcm_client_agent._rect_to_tuple(_RectObj()), (5, 15, 85, 45))
        self.assertIsNone(dcm_client_agent._rect_to_tuple(None))

        # 2) 验证真实格式 RPAExecutor.log + RPAStudio/<session>.log 端到端提取
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir) / "ISRPA"
            (root / "Studio").mkdir(parents=True)
            (root / "Python").mkdir(parents=True)
            (root / "Studio" / "RPAStudio.exe").write_bytes(b"MZ")
            (root / "Python" / "pythons.exe").write_bytes(b"MZ")

            log_day = root / "Logs" / "2026-12-17"
            studio_log_dir = log_day / "RPAStudio"
            studio_log_dir.mkdir(parents=True)
            session_log = studio_log_dir / "20261217135853020.log"
            session_log.write_text(
                "2026-12-17 13:58:53,112: INFO [S1P18116] :[RobotId]:10960,[RPACommandId]:18116\n"
                "[2026-12-17 13:58:54,693] [D:/RPA/Project/NewBot/codes/Main.py] - "
                "[Main] [初始化环境] [SNTag:20261217135853001] []\n",
                encoding="utf-8",
            )
            exec_log = log_day / "RPAExecutor.log"
            exec_log.write_text(
                "2026-12-17 13:58:53,081: NOTICE [S1P18116]->RPAExecutor.exe: [PythonProManager::OnDispatch] :{\n"
                '    "cmd_code": "0",\n'
                f'    "log_path": "{session_log.as_posix()}",\n'
                '    "proc_name": "NewBot",\n'
                '    "sessionid": "20261217135853020",\n'
                '    "task_type": "run",\n'
                '    "timeout": "0"\n'
                "}\n"
                f'2026-12-17 13:58:57,994: NOTICE [S1P18116]->RPAExecutor.exe: [PythonProManager::OnDispatch] :{{"cmd_code":"0","cmd_msg":"success","log_path":"{session_log.as_posix()}","sessionid":"20261217135853020","task_type":"exit"}}\n',
                encoding="utf-8",
            )

            res = dcm_client_agent.fetch_latest_studio_log({}, custom_isrpa_dir=str(root))
            self.assertTrue(res["ok"])
            self.assertTrue(res["run_ok"])
            self.assertEqual(res["session_id"], "20261217135853020")
            self.assertEqual(res["proc_name"], "NewBot")
            self.assertEqual(res["cmd_code"], "0")
            self.assertEqual(res["cmd_msg"], "success")
            self.assertEqual(res["steps_count"], 1)
            self.assertEqual(res["last_step"]["node_id"], "20261217135853001")

        root_bytes = (REPO_ROOT / "tools" / "dcm_client_agent.py").read_bytes()
        asset_bytes = (CLOUD_ROOT / "app" / "rpa" / "assets" / "dcm_client_agent.py").read_bytes()
        self.assertEqual(root_bytes, asset_bytes)

    def test_lift_diamond_convergences_and_cloud_string_quoting(self) -> None:
        # 1) 复现 sf_99 双线汇合：n4(if) -> n5/n6 -> n7
        sf99_bad = {
            "subflow_id": "sf_99",
            "name": "sf_99_error_cleanup",
            "nodes": [
                {"id": "start", "type": "start", "title": "开始", "pos": {"x": 20, "y": 140}},
                {"id": "n4", "type": "if", "title": "是否成功", "params": {"conditions": [{"value": "True", "mode": 2}]}, "pos": {"x": 200, "y": 140}},
                {"id": "n5", "type": "log", "title": "记录成功", "params": {"outputs": [{"value": '"ok"', "mode": 2}]}, "pos": {"x": 420, "y": 40}},
                {"id": "n6", "type": "log", "title": "记录失败", "params": {"outputs": [{"value": '"fail"', "mode": 2}]}, "pos": {"x": 420, "y": 240}},
                {"id": "n7", "type": "code", "title": "回写子流程输出 cleanup_status", "params": {"code": "self.cleanup_status = True"}, "pos": {"x": 660, "y": 140}},
            ],
            "edges": [
                {"source": "start", "source_pin": "EPin_Flow_Out", "target": "n4", "target_pin": "EPin_Flow_In", "kind": "flow"},
                {"source": "n4", "source_pin": "true", "target": "n5", "target_pin": "EPin_Flow_In", "kind": "flow"},
                {"source": "n4", "source_pin": "false", "target": "n6", "target_pin": "EPin_Flow_In", "kind": "flow"},
                {"source": "n5", "source_pin": "EPin_Flow_Out", "target": "n7", "target_pin": "EPin_Flow_In", "kind": "flow"},
                {"source": "n6", "source_pin": "EPin_Flow_Out", "target": "n7", "target_pin": "EPin_Flow_In", "kind": "flow"},
            ],
        }
        # 质量检查器应能对未修复的原始双线汇合 IR 报 error
        qc_issues = check_graph_integrity(active_subflow_ir=sf99_bad)
        self.assertTrue(
            any(i.get("rule") == "multi_flow_in_convergence" and i.get("severity") == "error" for i in qc_issues)
        )

        fixed_99 = ensure_subflow_start_node(sf99_bad)
        edges_99 = {(e["source"], e["source_pin"], e["target"], e["target_pin"]) for e in fixed_99["edges"]}
        self.assertIn(("n4", "EPin_Flow_Out", "n7", "EPin_Flow_In"), edges_99)
        self.assertNotIn(("n5", "EPin_Flow_Out", "n7", "EPin_Flow_In"), edges_99)
        self.assertNotIn(("n6", "EPin_Flow_Out", "n7", "EPin_Flow_In"), edges_99)
        self.assertEqual(check_graph_integrity(active_subflow_ir=fixed_99), [])

        # 2) 复现 sf_00 双线汇合与云端变量/文件参数加引号
        sf00_bad = {
            "subflow_id": "sf_00",
            "name": "sf_00_init_env",
            "nodes": [
                {"id": "start", "type": "start", "title": "开始", "pos": {"x": 20, "y": 140}},
                {"id": "n_if", "type": "if", "title": "是否控制台", "params": {"conditions": [{"value": "False", "mode": 2}]}, "pos": {"x": 160, "y": 140}},
                {"id": "n_dl", "type": "cloud_download_file", "title": "下载文件", "params": {"file_name": "mail_test_config.ini", "down_path": "./conf", "owner_scope": "user"}, "pos": {"x": 400, "y": 40}},
                {"id": "n_gv", "type": "cloud_get_var", "title": "获取变量", "params": {"var_name": "PC_Unlock_Password"}, "pos": {"x": 640, "y": 40}},
                {"id": "n_gv_expr", "type": "cloud_get_var", "title": "动态变量", "params": {"var_name": "self.unlock_key"}, "pos": {"x": 640, "y": 120}},
                {"id": "n_local", "type": "log", "title": "本地日志", "params": {"outputs": [{"value": '"local"', "mode": 2}]}, "pos": {"x": 400, "y": 240}},
                {"id": "n1", "type": "code", "title": "加载配置", "params": {"code": "self.init_result = {}"}, "pos": {"x": 880, "y": 140}},
            ],
            "edges": [
                {"source": "start", "source_pin": "flow_out", "target": "n_if", "target_pin": "flow_in"},
                {"source": "n_if", "source_pin": "true", "target": "n_dl", "target_pin": "flow_in"},
                {"source": "n_dl", "source_pin": "flow_out", "target": "n_gv", "target_pin": "flow_in"},
                {"source": "n_gv", "source_pin": "flow_out", "target": "n1", "target_pin": "flow_in"},
                {"source": "n_if", "source_pin": "false", "target": "n_local", "target_pin": "flow_in"},
                {"source": "n_local", "source_pin": "flow_out", "target": "n1", "target_pin": "flow_in"},
            ],
        }
        seq00 = compile_subflow_to_seq({"id": "sf_00", "name": "sf_00_init_env", "flow_ir": sf00_bad})
        in_counts = {}
        out_counts = {}
        for ln in seq00["LineList"]:
            ep = ln["LineEnd"]["Pidx"]
            sp = ln["LineStart"]["Pidx"]
            in_counts[ep] = in_counts.get(ep, 0) + 1
            out_counts[sp] = out_counts.get(sp, 0) + 1
        self.assertTrue(all(v <= 1 for v in in_counts.values()), f"存在多入度合流: {in_counts}")
        self.assertTrue(all(v <= 1 for v in out_counts.values()), f"存在单引脚多出边: {out_counts}")

        by_title = {n["NodeUI"]["NodeTitle"]: n for n in seq00["NodeList"]}
        dl_prop = by_title["下载文件"]["NodeProperty"]["EP_CONTROL"]
        self.assertEqual(unwrap_val(dl_prop["EPC_path"]), "'mail_test_config.ini'")
        self.assertEqual(unwrap_val(dl_prop["EPC_down_path"]), "'./conf'")
        self.assertEqual(unwrap_val(dl_prop["EPC_is_overwrite"]), "'user'")
        gv_prop = by_title["获取变量"]["NodeProperty"]["EP_CONTROL"]
        self.assertEqual(unwrap_val(gv_prop["EP_CONTROL_NAME"]), "'PC_Unlock_Password'")
        gv_expr_prop = by_title["动态变量"]["NodeProperty"]["EP_CONTROL"]
        self.assertEqual(unwrap_val(gv_expr_prop["EP_CONTROL_NAME"]), "self.unlock_key")

        # 3) 3 路嵌套 IF 菱形合流测试
        nested_nodes = [
            {"id": "start", "type": "start", "title": "开始"},
            {"id": "if1", "type": "if", "title": "外层IF"},
            {"id": "if2", "type": "if", "title": "内层IF"},
            {"id": "leaf_a", "type": "log", "title": "A"},
            {"id": "leaf_b", "type": "log", "title": "B"},
            {"id": "leaf_c", "type": "log", "title": "C"},
            {"id": "after", "type": "code", "title": "后续"},
        ]
        nested_edges = [
            {"source": "start", "source_pin": "EPin_Flow_Out", "target": "if1", "target_pin": "EPin_Flow_In", "kind": "flow"},
            {"source": "if1", "source_pin": "EPin_Sub_Out|1", "target": "if2", "target_pin": "EPin_Flow_In", "kind": "flow"},
            {"source": "if1", "source_pin": "EPin_Sub_Out|2", "target": "leaf_a", "target_pin": "EPin_Flow_In", "kind": "flow"},
            {"source": "if2", "source_pin": "EPin_Sub_Out|1", "target": "leaf_b", "target_pin": "EPin_Flow_In", "kind": "flow"},
            {"source": "if2", "source_pin": "EPin_Sub_Out|2", "target": "leaf_c", "target_pin": "EPin_Flow_In", "kind": "flow"},
            {"source": "leaf_a", "source_pin": "EPin_Flow_Out", "target": "after", "target_pin": "EPin_Flow_In", "kind": "flow"},
            {"source": "leaf_b", "source_pin": "EPin_Flow_Out", "target": "after", "target_pin": "EPin_Flow_In", "kind": "flow"},
            {"source": "leaf_c", "source_pin": "EPin_Flow_Out", "target": "after", "target_pin": "EPin_Flow_In", "kind": "flow"},
        ]
        lifted = lift_diamond_convergences(nested_nodes, nested_edges)
        lifted_pairs = {(e["source"], e["source_pin"], e["target"], e["target_pin"]) for e in lifted}
        self.assertIn(("if1", "EPin_Flow_Out", "after", "EPin_Flow_In"), lifted_pairs)
        self.assertEqual(sum(1 for e in lifted if e["target"] == "after"), 1)


if __name__ == "__main__":
    unittest.main()
