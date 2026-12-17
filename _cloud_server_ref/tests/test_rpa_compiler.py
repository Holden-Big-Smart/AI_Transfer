# -*- coding: utf-8 -*-
"""单元测试：艺赛旗 26 类组件编解码、黄金样本往返、硬编码扫描与故障局部切片。"""

import json
from pathlib import Path
import sys
import unittest

CLOUD_ROOT = Path(__file__).resolve().parents[1]
if str(CLOUD_ROOT) not in sys.path:
    sys.path.insert(0, str(CLOUD_ROOT))

from app.rpa.component_registry import (
    COMPONENT_SPECS,
    b64_decode,
    get_pin_offset,
    unwrap_triple_nested,
    unwrap_val,
)
from app.rpa.debug_slicer import slice_debug_context
from app.rpa.flow_builder import (
    HardcodeBlockedError,
    compile_flow_ir,
    compile_main_selection,
)
from app.rpa.flow_decompiler import decompile_flow_copy, scan_hardcodes

FIXTURE_PATH = Path(__file__).resolve().parent / "fixtures" / "golden_unlock_screen_flow_copy.json"


class TestRPACompilerAndSlicer(unittest.TestCase):
    def test_compile_all_26_component_types(self) -> None:
        nodes = [
            {"id": "n1", "type": "code", "title": "代码块", "note": "自定义代码", "params": {"code": "x = 1"}, "pos": {"x": 100, "y": 100}},
            {"id": "n2", "type": "module_call", "title": "调用邮件", "note": "收邮件", "params": {"module_name": "mail_fetch", "result_var": "mail_res"}, "pos": {"x": 300, "y": 100}},
            {"id": "n3", "type": "if", "title": "IF分支", "params": {"conditions": [{"value": "self.mail_res['status']", "mode": 2}, {"value": "True", "mode": 1}]}, "pos": {"x": 500, "y": 100}},
            {"id": "n4", "type": "for", "title": "For", "params": {"array_item": "range(1,4,1)", "item": "idx"}, "pos": {"x": 700, "y": 100}},
            {"id": "n5", "type": "while", "title": "While", "params": {"condition": "retry < 3", "mode": 2}, "pos": {"x": 900, "y": 100}},
            {"id": "n6", "type": "try", "title": "Try", "params": {}, "pos": {"x": 1100, "y": 100}},
            {"id": "n7", "type": "raise", "title": "Raise", "params": {"raise_content": "业务中断"}, "pos": {"x": 1300, "y": 100}},
            {"id": "n8", "type": "break", "title": "Break", "params": {}, "pos": {"x": 1500, "y": 100}},
            {"id": "n9", "type": "continue", "title": "Continue", "params": {}, "pos": {"x": 1700, "y": 100}},
            {"id": "n10", "type": "sequence", "title": "序列", "params": {"count": 3}, "pos": {"x": 100, "y": 300}},
            {"id": "n11", "type": "wait", "title": "等待", "params": {"wait_time": "3"}, "pos": {"x": 300, "y": 300}},
            {"id": "n12", "type": "log", "title": "日志", "params": {"outputs": [{"value": '"hello"', "mode": 2}]}, "pos": {"x": 500, "y": 300}},
            {"id": "n13", "type": "subflow", "title": "子流程", "params": {"node_ptag": "ptag_sf_01"}, "pos": {"x": 700, "y": 300}},
            {"id": "n14", "type": "cloud_get_var", "title": "获取变量", "params": {"var_name": "PC_Password_KYB", "timeout": "5"}, "pos": {"x": 900, "y": 300}},
            {"id": "n15", "type": "get_screen_lock", "title": "是否锁屏", "params": {}, "pos": {"x": 1100, "y": 300}},
            {"id": "n16", "type": "driver_input", "title": "驱动输入", "params": {"text": "{Alt+Ctrl+Delete}", "interval_time": "500"}, "pos": {"x": 1300, "y": 300}},
            {"id": "n17", "type": "unlock_screen", "title": "解锁屏", "params": {"try_times": "3"}, "pos": {"x": 1500, "y": 300}},
            {"id": "n18", "type": "keyboard", "title": "模拟按键", "params": {"text": "{Enter}", "escape": "false"}, "pos": {"x": 1700, "y": 300}},
            {"id": "n19", "type": "ui_click_placeholder", "title": "点击提交", "params": {}, "pos": {"x": 100, "y": 500}},
            {"id": "n20", "type": "ui_gettext_placeholder", "title": "读取金额", "params": {}, "pos": {"x": 300, "y": 500}},
            {"id": "n21", "type": "ui_settext_placeholder", "title": "输入账号", "params": {}, "pos": {"x": 500, "y": 500}},
            {"id": "n22", "type": "uia_click", "title": "UIA点击", "params": {"control_path": [{"name": "确定"}]}, "pos": {"x": 700, "y": 500}},
            {"id": "n23", "type": "uia_gettext", "title": "UIA取文本", "params": {"control_path": [{"name": "标题"}]}, "pos": {"x": 900, "y": 500}},
            {"id": "n24", "type": "var_get", "title": "读全局变量", "params": {"scope": "global", "node_ptag": "ptag_g1"}, "pos": {"x": 1100, "y": 500}},
            {"id": "n25", "type": "var_set", "title": "写流程变量", "params": {"scope": "bv", "node_ptag": "ptag_v1"}, "pos": {"x": 1300, "y": 500}},
            {"id": "n26", "type": "set_val", "title": "赋值", "params": {"value": "100"}, "pos": {"x": 1500, "y": 500}},
            {"id": "n27", "type": "cloud_download_file", "title": "下载文件", "params": {"file_name": "demo_config.ini", "down_path": "D:/RPA/Project/Demo/conf"}, "pos": {"x": 1700, "y": 500}},
        ]
        self.assertEqual(len(nodes), len(COMPONENT_SPECS))

        edges = [
            {"source": "n1", "source_pin": "EPin_Flow_Out", "target": "n2", "target_pin": "EPin_Flow_In", "kind": "flow"},
            {"source": "n3", "source_pin": "EPin_Sub_Out|1", "target": "n4", "target_pin": "EPin_Flow_In", "kind": "flow"},
            {"source": "n3", "source_pin": "EPin_Sub_Out|3", "target": "n5", "target_pin": "EPin_Flow_In", "kind": "flow"},
            {"source": "n3", "source_pin": "EPin_Sub_Out|2", "target": "n12", "target_pin": "EPin_Flow_In", "kind": "flow"},
            {"source": "n24", "source_pin": "EPin_Ret", "target": "n25", "target_pin": "EPin_Par", "kind": "data"},
        ]

        compiled = compile_flow_ir({"nodes": nodes, "edges": edges}, pro_dir="D:/RPA/Project/Demo", tag_timestamp="20261207140000")
        fc = compiled["flow_copy"]
        self.assertEqual(fc["type"], "flow_copy")
        self.assertEqual(len(fc["data"]["NodeList"]), 27)
        self.assertEqual(len(fc["data"]["LineList"]), 5)

        # 校验 NodeSubType 与 NodeModel
        node_by_title = {n["NodeUI"]["NodeTitle"]: n for n in fc["data"]["NodeList"]}
        self.assertEqual(node_by_title["鼠标点击(待拾取)" if "鼠标点击(待拾取)" in node_by_title else "点击提交"]["NodeUI"]["NodeModel"], "1")
        self.assertEqual(node_by_title["点击提交"]["NodeProperty"], "")
        self.assertEqual(node_by_title["读全局变量"]["NodeUI"]["NodeSubType"], "VarGGet")
        self.assertEqual(node_by_title["写流程变量"]["NodeUI"]["NodeSubType"], "VarBVSet")

        # 校验 IF 分支 2 个条件的动态引脚和固定 Else=EPin_Sub_Out|2 坐标
        if_node = node_by_title["IF分支"]
        self.assertEqual(if_node["NodeUI"]["NodePinsDynamicCount"], "2")
        self.assertEqual(get_pin_offset("if", "EPin_Par|2", {"conditions": [1, 2]}), (-4, 92))
        self.assertEqual(get_pin_offset("if", "EPin_Sub_Out|3", {"conditions": [1, 2]}), (127, 116))
        self.assertEqual(get_pin_offset("if", "EPin_Sub_Out|2", {"conditions": [1, 2]}), (127, 140))

        # 校验变量读写小数偏移 (-10.5) 坐标生成
        var_line = fc["data"]["LineList"][-1]
        self.assertEqual(var_line["LineStart"]["Px"], "1212")
        self.assertEqual(var_line["LineStart"]["Py"], "489.5")
        self.assertEqual(var_line["LineEnd"]["Px"], "1312")
        self.assertEqual(var_line["LineEnd"]["Py"], "489.5")

        # 校验人工补线清单包含 3 个待拾取节点与 IF 的 mode=1 未接数据口
        kinds = {item["kind"] for item in compiled["manual_checklist"]}
        self.assertIn("ui_pickup", kinds)
        self.assertIn("connect_data_pin", kinds)

    def test_golden_sample_decompile_and_roundtrip_coords(self) -> None:
        golden = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
        decompiled = decompile_flow_copy(golden)

        self.assertEqual(decompiled["pro_dir"], "D:/RPA/Project/net_down-1.0.0.4")
        self.assertEqual(decompiled["stats"]["node_count"], 9)
        self.assertEqual(decompiled["stats"]["edge_count"], 10)
        self.assertEqual(decompiled["stats"]["external_edge_count"], 1)
        # 压缩率在黄金样本上应远高于 60%（真实超大型流程通常 85%~95%）
        self.assertGreater(decompiled["stats"]["compression_ratio"], 60.0)

        nodes = decompiled["subflow"]["nodes"]
        self.assertEqual(nodes[0]["type"], "start")
        self.assertEqual(nodes[0]["title"], "开始")
        by_tag = {n["original_tag"]: n for n in nodes if n.get("original_tag")}

        # 解码内容断言
        self.assertEqual(by_tag["20261117154451702473"]["type"], "cloud_get_var")
        self.assertEqual(by_tag["20261117154451702473"]["params"]["var_name"], "'PC_Password_KYB'")
        self.assertEqual(by_tag["20261117154451702478"]["params"]["text"], "'{Alt+Ctrl+Delete}'")
        self.assertEqual(
            by_tag["20261117154451702474"]["params"]["outputs"][0]["value"],
            '"Current PC is not Loked"',
        )
        self.assertEqual(
            by_tag["20261117154451702475"]["params"]["conditions"][0]["value"],
            "True",
        )

        # 往返重编译坐标与真实黄金样本 LineList 100% 一致
        recompiled = compile_flow_ir(
            {"subflow": decompiled["subflow"]},
            pro_dir=decompiled["pro_dir"],
            tag_timestamp="20261207140500",
        )
        new_fc = recompiled["flow_copy"]
        self.assertEqual(len(new_fc["data"]["NodeList"]), 9)
        self.assertEqual(len(new_fc["data"]["LineList"]), 10)

        golden_coords = {
            (
                line["LineStart"]["Px"],
                line["LineStart"]["Py"],
                line["LineEnd"]["Px"],
                line["LineEnd"]["Py"],
            )
            for line in golden["data"]["LineList"]
            if not line["LineStart"]["Pidx"].startswith("20261117154451702481/")
        }
        recompiled_coords = {
            (
                line["LineStart"]["Px"],
                line["LineStart"]["Py"],
                line["LineEnd"]["Px"],
                line["LineEnd"]["Py"],
            )
            for line in new_fc["data"]["LineList"]
        }
        self.assertEqual(recompiled_coords, golden_coords)

        # 校验三层嵌套输出日志节点编码解码一致
        log_node = [n for n in new_fc["data"]["NodeList"] if n["NodeUI"]["NodeSubType"] == "EnumWidget_Win_IPrint"][0]
        decoded_out = unwrap_triple_nested(log_node["NodeProperty"]["EP_INPUT"]["EP_NOUTPUTINFO"])
        self.assertEqual(decoded_out[0]["value"], '"Current PC is not Loked"')
        self.assertEqual(decoded_out[0]["mode"], 2)

    def test_partial_selection_and_hardcode_blocking(self) -> None:
        ir = {
            "subflow": {
                "nodes": [
                    {
                        "id": "n1",
                        "type": "code",
                        "title": "写死路径和密钥",
                        "params": {
                            "code": 'p = "D:\\\\ClientSecret\\\\data.xlsx"\npassword = "MySecretPassword123"'
                        },
                        "pos": {"x": 100, "y": 100},
                    },
                    {
                        "id": "n2",
                        "type": "wait",
                        "title": "等待",
                        "params": {"wait_time": "2"},
                        "pos": {"x": 300, "y": 100},
                    },
                ],
                "edges": [
                    {"source": "n1", "source_pin": "EPin_Flow_Out", "target": "n2", "target_pin": "EPin_Flow_In", "kind": "flow"}
                ],
            }
        }
        # 严格模式拦截明文密码
        with self.assertRaises(HardcodeBlockedError) as ctx:
            compile_flow_ir(ir, strict_hardcode=True)
        rules = {w["rule"] for w in ctx.exception.warnings}
        self.assertIn("hardcoded_secret", rules)
        self.assertIn("hardcoded_windows_path", rules)

        # 局部框选仅编译 n2，检查跨选区断线进入人工补线清单
        partial = compile_flow_ir(ir, selected_node_ids=["n2"])
        self.assertEqual(partial["stats"]["compiled_nodes"], 1)
        self.assertEqual(partial["stats"]["compiled_edges"], 0)
        self.assertEqual(partial["manual_checklist"][0]["kind"], "reconnect_edge")

    def test_debug_slicer_2_up_1_down_and_module_configs(self) -> None:
        # 构造 5 节点链式图：n1 -> n2 -> n3 -> n4(报错) -> n5 -> n6
        nodes = [
            {"id": "n1", "type": "wait", "title": "最远上游", "params": {"wait_time": "1"}, "pos": {"x": 0, "y": 0}},
            {"id": "n2", "type": "cloud_get_var", "title": "取账号", "params": {"var_name": "'ERP_PWD'"}, "pos": {"x": 200, "y": 0}},
            {"id": "n3", "type": "code", "title": "准备路径", "params": {"code": "self.dayend_dir = config['dir_dayend']"}, "pos": {"x": 400, "y": 0}},
            {
                "id": "n4",
                "type": "module_call",
                "title": "执行Access导入",
                "params": {
                    "module_name": "access_importer",
                    "code": 'mod = importlib.import_module("modules.access_importer")\nself.import_result = mod.start_task({})',
                },
                "pos": {"x": 600, "y": 0},
            },
            {"id": "n5", "type": "log", "title": "下游日志", "params": {"outputs": [{"value": "self.import_result"}]}, "pos": {"x": 800, "y": 0}},
            {"id": "n6", "type": "wait", "title": "远端下游", "params": {"wait_time": "5"}, "pos": {"x": 1000, "y": 0}},
        ]
        edges = [
            {"source": f"n{i}", "source_pin": "EPin_Flow_Out", "target": f"n{i+1}", "target_pin": "EPin_Flow_In", "kind": "flow"}
            for i in range(1, 6)
        ]
        modules = [
            {"filename": "modules/access_importer.py", "summary": "Access 导入", "code": "def start_task(params):\n    raise RuntimeError('Access Lock')"},
            {"filename": "modules/unused_helper.py", "summary": "无关模块", "code": "def noop(): pass"},
        ]
        configs = [
            {"kind": "config_ini", "section": "paths", "key": "dir_dayend", "default": "D:/dayend", "desc": "日终目录"},
            {"kind": "cloud_var", "section": "", "key": "ERP_PWD", "default": "", "desc": "ERP 密码"},
            {"kind": "config_ini", "section": "other", "key": "unused_key", "default": "1", "desc": "无关配置"},
        ]

        res = slice_debug_context(
            flow_ir={"nodes": nodes, "edges": edges},
            error_node_id="n4",
            error_traceback="Traceback...\nRuntimeError: Access Lock",
            python_modules=modules,
            configs=configs,
            upstream_hops=2,
            downstream_hops=1,
            max_tokens_budget=2000,
        )
        sliced_ids = {n["id"] for n in res["sliced_nodes"]}
        # n4 上游2跳=n3,n2；下游1跳=n5；n1 与 n6 应被裁掉
        self.assertEqual(sliced_ids, {"n2", "n3", "n4", "n5"})
        self.assertEqual(len(res["related_modules"]), 1)
        self.assertEqual(res["related_modules"][0]["filename"], "modules/access_importer.py")
        cfg_keys = {c["key"] for c in res["related_configs"]}
        self.assertEqual(cfg_keys, {"dir_dayend", "ERP_PWD"})
        self.assertLessEqual(res["estimated_tokens"], 2000)

    def test_start_node_skipped_and_main_batch_compile(self) -> None:
        # 1) start + 可执行节点编译时：自动跳过 start，不写入 NodeList，并输出 connect_start 指引
        sf_ir = {
            "subflow": {
                "nodes": [
                    {"id": "start", "type": "start", "title": "开始", "params": {}, "pos": {"x": 40, "y": 140}},
                    {"id": "n1", "type": "wait", "title": "等待1秒", "params": {"wait_time": "1"}, "pos": {"x": 240, "y": 140}},
                    {"id": "n2", "type": "log", "title": "日志", "params": {"outputs": [{"value": '"ok"', "mode": 2}]}, "pos": {"x": 480, "y": 140}},
                ],
                "edges": [
                    {"source": "start", "source_pin": "EPin_Flow_Out", "target": "n1", "target_pin": "EPin_Flow_In", "kind": "flow"},
                    {"source": "n1", "source_pin": "EPin_Flow_Out", "target": "n2", "target_pin": "EPin_Flow_In", "kind": "flow"},
                ],
            }
        }
        res = compile_flow_ir(sf_ir, pro_dir="D:/RPA/Bot")
        self.assertEqual(res["stats"]["compiled_nodes"], 2)
        self.assertEqual(res["stats"]["compiled_edges"], 1)
        self.assertTrue(any(c["kind"] == "connect_start" for c in res["manual_checklist"]))

        # 2) 仅选中 start 节点时：返回合法空 flow_copy（NodeList=[], LineList=[]），匹配艺赛旗设计器行为
        start_only = compile_flow_ir(sf_ir, pro_dir="D:/RPA/Bot", selected_node_ids=["start"])
        self.assertEqual(start_only["flow_copy"]["type"], "flow_copy")
        self.assertEqual(start_only["flow_copy"]["data"]["NodeList"], [])
        self.assertEqual(start_only["flow_copy"]["data"]["LineList"], [])
        self.assertTrue(any(c["kind"] == "connect_start" for c in start_only["manual_checklist"]))

        # 3) Main 画布批量编译（含 Main 逻辑节点 + 框选子流程展开内部组件）
        main_flow = {
            "nodes": [
                {"id": "start", "node_kind": "start", "type": "start", "title": "开始", "pos": {"x": 40, "y": 200}},
                {
                    "id": "logic_if",
                    "node_kind": "logic",
                    "type": "if",
                    "title": "是否执行初始化",
                    "params": {"conditions": [{"value": "True", "mode": 2, "name": "C1"}]},
                    "pos": {"x": 240, "y": 200},
                },
                {
                    "id": "card_sf00",
                    "node_kind": "subflow",
                    "subflow_id": "sf_00",
                    "layer_code": "00",
                    "title": "00_初始化",
                    "pos": {"x": 520, "y": 200},
                },
            ],
            "edges": [
                {"source": "start", "target": "logic_if", "kind": "normal"},
                {"source": "logic_if", "source_pin": "EPin_Flow_True", "target": "card_sf00", "target_pin": "EPin_Flow_In", "kind": "normal"},
            ],
        }
        subflows = [
            {
                "id": "sf_00",
                "layer_code": "00",
                "name": "00_初始化",
                "flow_ir": sf_ir["subflow"],
            }
        ]
        batch = compile_main_selection(
            main_flow=main_flow,
            subflows=subflows,
            python_modules=[],
            pro_dir="D:/RPA/Bot",
            selected_node_ids=["logic_if", "card_sf00"],
        )
        # logic_if(1) + sf_00 内部可执行节点(n1, n2) = 3 个节点
        self.assertEqual(batch["stats"]["compiled_nodes"], 3)
        self.assertEqual(len(batch["subflow_exports"]), 1)
        self.assertEqual(batch["subflow_exports"][0]["subflow_id"], "sf_00")

    def test_ep_ret_output_var_roundtrip_and_unbound_checklist(self) -> None:
        # 1. 使用用户提供的真实「是否锁屏」flow_copy 验证 EP_RET.EPin_Ret1 反编译与重编译无损往返
        sample_lock_fc = {
            "data": {
                "LineList": [],
                "NodeList": [
                    {
                        "NodePanelData": {
                            "ExpandedGroups": [],
                            "InputProperty": {"mouse_x": 0, "mouse_y": 0},
                            "PubProperty": "",
                            "RetPins": [{"Pin_EnumID": "EPin_Ret1", "Pin_TVarName": "tvar_2026121113213930122"}],
                        },
                        "NodeProperty": {
                            "EP_Gen": {
                                "EP_Gen_AFTERDELAY": '{\n    "val": "MA=="\n}\n',
                                "EP_Gen_BEFOREDELAY": '{\n    "val": "MA=="\n}\n',
                                "EP_Gen_NOTE": '{\n    "val": "5qOA5p+l5b2T5YmN5qGM6Z2i5piv5ZCm5aSE5LqO6ZSB5bGP54q25oCB"\n}\n',
                            },
                            "EP_RET": {
                                "EPin_Ret1": '{\n    "val": "aXNfc2NyZWVuX2xvY2tlZA=="\n}\n',
                            },
                        },
                        "NodeUI": {
                            "NodeElementID": "",
                            "NodeModel": "2",
                            "NodePropErr": False,
                            "NodePx": "2733",
                            "NodePy": "2419",
                            "NodeSubType": "EnumWidget_Program_GetScreenLock",
                            "NodeTag": "2026121113213930121",
                            "NodeTitle": "是否锁屏",
                        },
                    }
                ],
                "ProDir": "D:/Program Files (x86)/ISRPA-Projects/自定义邮箱",
            },
            "name": "2026121113213567515",
            "type": "flow_copy",
        }
        decomp = decompile_flow_copy(sample_lock_fc)
        non_start_nodes = [n for n in decomp["subflow"]["nodes"] if n.get("type") != "start"]
        self.assertEqual(len(non_start_nodes), 1)
        lock_node = non_start_nodes[0]
        self.assertEqual(lock_node["type"], "get_screen_lock")
        self.assertEqual(lock_node["params"].get("output_var"), "is_screen_locked")

        recompiled = compile_flow_ir(decomp["subflow"], pro_dir="D:/RPA/Bot")
        re_node = recompiled["flow_copy"]["data"]["NodeList"][0]
        ep_ret_raw = re_node["NodeProperty"]["EP_RET"]["EPin_Ret1"]
        self.assertEqual(json.loads(ep_ret_raw)["val"], "aXNfc2NyZWVuX2xvY2tlZA==")
        self.assertFalse(any(c["kind"] == "bind_output_var" for c in recompiled["manual_checklist"]))

        # 2. 验证 cloud_get_var / uia_gettext / wait 均正确写入 EP_RET.EPin_Ret1
        multi_ret_ir = {
            "nodes": [
                {"id": "n1", "type": "cloud_get_var", "title": "获取变量", "params": {"var_name": "'ERP_PWD'", "output_var": "erp_pwd"}, "pos": {"x": 0, "y": 0}},
                {"id": "n2", "type": "uia_gettext", "title": "取文本", "params": {"control_path": [{"name": "A"}], "output_var": "txt_val"}, "pos": {"x": 200, "y": 0}},
                {"id": "n3", "type": "wait", "title": "等待", "params": {"wait_time": "2", "ret_var": "wait_ok"}, "pos": {"x": 400, "y": 0}},
            ],
            "edges": [],
        }
        multi_res = compile_flow_ir(multi_ret_ir, pro_dir="D:/RPA/Bot")
        nlist = multi_res["flow_copy"]["data"]["NodeList"]
        self.assertEqual(unwrap_val(nlist[0]["NodeProperty"]["EP_RET"]["EPin_Ret1"]), "erp_pwd")
        self.assertEqual(unwrap_val(nlist[1]["NodeProperty"]["EP_RET"]["EPin_Ret1"]), "txt_val")
        self.assertEqual(unwrap_val(nlist[2]["NodeProperty"]["EP_RET"]["EPin_Ret1"]), "wait_ok")

        # 3. get_screen_lock 未填 output_var 且未连 EPin_Ret1 -> 提示 bind_output_var；连上蓝色数据线后提醒消失
        unbound_ir = {
            "nodes": [
                {"id": "n1", "type": "get_screen_lock", "title": "是否锁屏", "params": {}, "pos": {"x": 100, "y": 100}},
                {"id": "n2", "type": "if", "title": "判断锁屏", "params": {"conditions": [{"value": "", "mode": 1, "name": "Condition 1"}]}, "pos": {"x": 360, "y": 100}},
            ],
            "edges": [
                {"source": "n1", "source_pin": "EPin_Flow_Out", "target": "n2", "target_pin": "EPin_Flow_In", "kind": "flow"},
            ],
        }
        unbound_res = compile_flow_ir(unbound_ir, pro_dir="D:/RPA/Bot")
        self.assertTrue(any(c["kind"] == "bind_output_var" for c in unbound_res["manual_checklist"]))

        data_wired_ir = {
            "nodes": unbound_ir["nodes"],
            "edges": [
                {"source": "n1", "source_pin": "EPin_Flow_Out", "target": "n2", "target_pin": "EPin_Flow_In", "kind": "flow"},
                {"source": "n1", "source_pin": "EPin_Ret1", "target": "n2", "target_pin": "EPin_Par|1", "kind": "data"},
            ],
        }
        wired_res = compile_flow_ir(data_wired_ir, pro_dir="D:/RPA/Bot")
        self.assertFalse(any(c["kind"] == "bind_output_var" for c in wired_res["manual_checklist"]))


if __name__ == "__main__":
    unittest.main()
