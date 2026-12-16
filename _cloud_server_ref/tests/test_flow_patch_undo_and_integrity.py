# -*- coding: utf-8 -*-
"""单元测试：原地增量补丁(main_flow_patch/subflow_patch)、防重防覆盖安全合并、快照撤销还原与图拓扑完整性自检。"""

import json
from pathlib import Path
import sqlite3
import sys
import unittest
import uuid

REPO_ROOT = Path(__file__).resolve().parents[2]
CLOUD_ROOT = REPO_ROOT / "_cloud_server_ref"
if str(CLOUD_ROOT) not in sys.path:
    sys.path.insert(0, str(CLOUD_ROOT))

from app.rpa.agy_parser import extract_json_from_response, format_assistant_display_text
from app.rpa.db import init_rpa_tables
from app.rpa.flow_patcher import (
    apply_main_flow_patch,
    apply_subflow_patch,
    match_existing_subflow_id,
    merge_main_architecture_safely,
    merge_subflow_ir_safely,
    prune_redundant_subflow_exception_edges,
)
from app.rpa.prompts import build_compact_planner_context, build_rpa_chat_prompt
from app.rpa.quality_checker import check_graph_integrity, run_post_apply_quality_check
from app.rpa.skeleton import build_default_main_flow, build_default_skeleton
from app.rpa.sync_manifest import (
    capture_project_snapshot,
    deduplicate_project_subflows,
    list_project_snapshots,
    restore_project_snapshot,
    save_project_snapshot,
)


def _seed_standard_project(conn: sqlite3.Connection, proj_id: str = "p_patch_test"):
    sk = build_default_skeleton("PatchDemo")
    conn.execute(
        "INSERT INTO rpa_projects (id, owner_user_id, owner_name, name, stage, requirements_ledger_json) VALUES (?, 'u1', 'tester', 'PatchDemo', 'debugging', '{}')",
        (proj_id,),
    )
    sfs = []
    for idx, sf in enumerate(sk["subflows"]):
        sf_id = f"sf_{idx}_{uuid.uuid4().hex[:6]}"
        conn.execute(
            """
            INSERT INTO rpa_subflows (id, project_id, layer_code, name, description, inputs_json, outputs_json, sort_order, flow_ir_json, acceptance_status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                sf_id,
                proj_id,
                sf["layer_code"],
                sf["name"],
                sf.get("description") or "",
                json.dumps(sf.get("inputs") or [], ensure_ascii=False),
                json.dumps(sf.get("outputs") or [], ensure_ascii=False),
                idx,
                json.dumps(sf["flow_ir"], ensure_ascii=False),
                "draft",
            ),
        )
        sfs.append(
            {
                "id": sf_id,
                "layer_code": sf["layer_code"],
                "name": sf["name"],
                "description": sf.get("description") or "",
                "outputs": sf.get("outputs") or [],
                "flow_ir": sf["flow_ir"],
            }
        )
    mf = build_default_main_flow(sfs)
    conn.execute("UPDATE rpa_projects SET main_flow_json = ? WHERE id = ?", (json.dumps(mf, ensure_ascii=False), proj_id))
    for m in sk["modules"]:
        conn.execute(
            "INSERT INTO rpa_modules (id, project_id, filename, summary, code) VALUES (?, ?, ?, ?, ?)",
            (f"mod_{uuid.uuid4().hex[:6]}", proj_id, m["filename"], m["summary"], m["code"]),
        )
    conn.commit()
    return sfs, mf


class TestFlowPatchUndoAndIntegrity(unittest.TestCase):
    def test_main_flow_patch_insert_before_preserves_existing_and_passes_integrity(self) -> None:
        sk = build_default_skeleton("PatchDemo")
        sfs = [dict(sf, id=f"rpa_sf_{idx}") for idx, sf in enumerate(sk["subflows"])]
        mf = build_default_main_flow(sfs)

        new_sf = {
            "id": "rpa_sf_confirm",
            "layer_code": "00",
            "name": "sf_00_startup_confirm",
            "description": "启动确认弹窗",
        }
        all_sfs = sfs + [new_sf]
        sf_by_id = {s["id"]: s for s in all_sfs}
        name_to_id = {s["name"]: s["id"] for s in all_sfs}

        patched_mf = apply_main_flow_patch(
            existing_main_flow=mf,
            patch={
                "insert_subflows": [
                    {
                        "name": "sf_00_startup_confirm",
                        "insert_before": "sf_00_init_env",
                        "data_contract": "confirm_result",
                    }
                ]
            },
            sf_by_id=sf_by_id,
            name_to_id=name_to_id,
        )

        init_sf = next(s for s in sfs if s["name"] == "sf_00_init_env")
        edge_pairs = {(e["source"], e["target"], e.get("source_pin")) for e in patched_mf["edges"]}
        self.assertIn(("logic_try_main", "rpa_sf_confirm", "EPin_Flow_Out1"), edge_pairs)
        self.assertIn(("rpa_sf_confirm", init_sf["id"], "EPin_Flow_Out"), edge_pairs)
        self.assertNotIn(("logic_try_main", init_sf["id"], "EPin_Flow_Out1"), edge_pairs)

        topo_issues = check_graph_integrity(main_flow=patched_mf, subflows=all_sfs)
        errors = [i for i in topo_issues if i["severity"] == "error"]
        self.assertEqual(errors, [], f"期望零错误，实际: {errors}")

    def test_main_architecture_safe_merge_prevents_duplicates_and_broken_links(self) -> None:
        sk = build_default_skeleton("PatchDemo")
        sfs = [dict(sf, id=f"rpa_sf_{idx}") for idx, sf in enumerate(sk["subflows"])]
        mf = build_default_main_flow(sfs)

        self.assertEqual(match_existing_subflow_id("sf_00_init_env", "00", sfs), sfs[0]["id"])
        self.assertEqual(match_existing_subflow_id("01_prepare_data", "01", sfs), sfs[1]["id"])
        self.assertEqual(match_existing_subflow_id("SF_02_CORE_BUSINESS", "02", sfs), sfs[2]["id"])
        self.assertIsNone(match_existing_subflow_id("sf_00_startup_confirm", "00", sfs))

        new_sf = {"id": "rpa_sf_new_confirm", "layer_code": "00", "name": "sf_00_startup_confirm"}
        all_sfs = sfs + [new_sf]
        name_to_id = {s["name"]: s["id"] for s in all_sfs}

        merged_mf = merge_main_architecture_safely(
            existing_main_flow=mf,
            main_arch={
                "subflows": [
                    {"layer_code": "00", "name": "sf_00_startup_confirm"},
                    {"layer_code": "00", "name": "sf_00_init_env"},
                ],
                "edges": [
                    {"source_name": "sf_00_startup_confirm", "target_name": "sf_00_init_env", "data_contract": "confirm"}
                ],
            },
            all_subflows=all_sfs,
            name_to_id=name_to_id,
            newly_added_sf_ids=["rpa_sf_new_confirm"],
        )
        errors = [i for i in check_graph_integrity(main_flow=merged_mf, subflows=all_sfs) if i["severity"] == "error"]
        self.assertEqual(errors, [], f"安全合并后主画布应完全连通: {errors}")

    def test_subflow_patch_and_partial_overwrite_protection(self) -> None:
        sk = build_default_skeleton("PatchDemo")
        sf0_ir = sk["subflows"][0]["flow_ir"]

        patched = apply_subflow_patch(
            existing_ir=sf0_ir,
            patch={
                "insert_nodes": [
                    {
                        "node": {"id": "n_confirm", "type": "log", "title": "启动弹窗确认", "params": {"message": '"confirm"'}},
                        "insert_after": "n1",
                    }
                ]
            },
            fallback_name="sf_00_init_env",
        )
        ids = {n["id"] for n in patched["nodes"]}
        self.assertTrue({"start", "n1", "n_confirm", "n2", "n3", "n4"}.issubset(ids))
        edge_pairs = {(e["source"], e["target"]) for e in patched["edges"]}
        self.assertIn(("n1", "n_confirm"), edge_pairs)
        self.assertIn(("n_confirm", "n2"), edge_pairs)

        merged = merge_subflow_ir_safely(
            existing_ir=patched,
            incoming_ir={
                "subflow_id": "sf_00_init",
                "nodes": [
                    {"id": "n_extra", "type": "wait", "title": "缓冲等待", "params": {"wait_time": "1"}, "pos": {"x": 500, "y": 240}},
                ],
                "edges": [{"source": "n_confirm", "target": "n_extra"}],
            },
            fallback_name="sf_00_init_env",
        )
        ids_merged = {n["id"] for n in merged["nodes"]}
        self.assertTrue({"start", "n1", "n_confirm", "n2", "n3", "n4", "n_extra"}.issubset(ids_merged))

    def test_snapshot_undo_restore_and_deduplicate_subflows(self) -> None:
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        init_rpa_tables(conn)
        try:
            sfs, _ = _seed_standard_project(conn, "p4")
            snap_before = capture_project_snapshot(conn, "p4")
            snap_id = save_project_snapshot(conn, "p4", snap_before, message_id="m_1", label="修改前测试快照")

            for idx, sf in enumerate(sfs):
                conn.execute(
                    "INSERT INTO rpa_subflows (id, project_id, layer_code, name, sort_order, flow_ir_json) VALUES (?, 'p4', ?, ?, ?, '{\"nodes\":[],\"edges\":[]}')",
                    (f"sf_dup_{idx}", sf["layer_code"], sf["name"], 50 + idx),
                )
            conn.execute("DELETE FROM rpa_modules WHERE project_id = 'p4'")
            conn.commit()

            dedup_res = deduplicate_project_subflows(conn, "p4")
            self.assertEqual(dedup_res["removed_count"], len(sfs))
            self.assertEqual(dedup_res["kept_count"], len(sfs))

            restore_res = restore_project_snapshot(conn, "p4", snap_id)
            self.assertEqual(restore_res["subflow_count"], len(sfs))
            self.assertGreaterEqual(restore_res["module_count"], 2)
            snaps = list_project_snapshots(conn, "p4")
            self.assertTrue(any(s["kind"] == "before_restore" for s in snaps))
        finally:
            conn.close()

    def test_graph_integrity_checker_parser_and_prompt_injection(self) -> None:
        bad_mf = {
            "nodes": [
                {"id": "start", "node_kind": "start", "type": "start", "title": "开始"},
                {"id": "sf_a", "node_kind": "subflow", "subflow_id": "sf_a"},
                {"id": "sf_orphan", "node_kind": "subflow", "subflow_id": "sf_orphan"},
            ],
            "edges": [
                {"source": "start", "target": "sf_a", "source_pin": "EPin_Flow_Out", "target_pin": "EPin_Flow_In"},
                {"source": "sf_a", "target": "nonexistent_node", "source_pin": "EPin_Flow_Out", "target_pin": "EPin_Flow_In"},
            ],
        }
        dup_sfs = [
            {"id": "sf_a", "name": "sf_00_init_env"},
            {"id": "sf_orphan", "name": "sf_00_init_env"},
        ]
        res = run_post_apply_quality_check(
            subflow_ir={"name": "sf_demo", "nodes": [{"id": "start", "type": "start"}, {"id": "n1", "type": "bogus_widget"}], "edges": []},
            modules=[],
            main_flow=bad_mf,
            subflows=dup_sfs,
            check_topology=True,
        )
        rules = {i["rule"] for i in res["issues"]}
        self.assertIn("duplicate_subflow_name", rules)
        self.assertIn("dangling_edge", rules)
        self.assertIn("unreachable_node", rules)
        self.assertIn("invalid_node_type", rules)
        self.assertIn("start_disconnected", rules)

        raw_reply = '已原地插桩。\n```json\n{"main_flow_patch":{"insert_subflows":[]},"assistant_reply":"补丁应用完成"}\n```'
        parsed = extract_json_from_response(raw_reply)
        self.assertIsNotNone(parsed)
        self.assertIn("main_flow_patch", parsed)
        disp = format_assistant_display_text(raw_reply, parsed)
        self.assertNotIn("main_flow_patch", disp)

        p_txt = build_rpa_chat_prompt(
            stage="debugging",
            user_message="增加弹窗",
            project={"name": "Demo", "pro_dir": "D:/RPA"},
            active_subflow=None,
            configs=[],
            modules=[],
            canvas_scope="main",
            all_subflows=[{"id": "sf_a", "layer_code": "00", "name": "sf_00_init_env"}],
            main_flow=bad_mf,
        )
        self.assertIn("main_flow_patch", p_txt)
        self.assertIn("nonexistent_node", p_txt)

        c_txt = build_compact_planner_context(
            stage="debugging",
            user_message="增加弹窗",
            project={"name": "Demo", "pro_dir": "D:/RPA"},
            active_subflow=None,
            configs=[],
            modules=[],
            canvas_scope="main",
            all_subflows=[{"id": "sf_a", "layer_code": "00", "name": "sf_00_init_env"}],
            main_flow={"nodes": [{"id": "logic_try_main", "node_kind": "logic", "type": "try", "title": "Try"}], "edges": []},
        )
        self.assertIn("logic_try_main", c_txt)

    def test_single_flow_out_rule_and_cross_canvas_subflows_patch(self) -> None:
        sk = build_default_skeleton("SingleOutDemo")
        sfs = [dict(sf, id=f"rpa_sf_{idx}") for idx, sf in enumerate(sk["subflows"])]
        mf = build_default_main_flow(sfs)
        subflow_ids = {s["id"] for s in sfs}

        # 1. 标准骨架中每个普通子流程 EPin_Flow_Out 最多只有 1 条出边（无异常双线）
        for sid in subflow_ids:
            out_edges = [e for e in mf["edges"] if e.get("source") == sid and (e.get("source_pin") or "EPin_Flow_Out") == "EPin_Flow_Out"]
            self.assertLessEqual(len(out_edges), 1, f"子流程 {sid} 不应存在多条 EPin_Flow_Out 出边: {out_edges}")

        # 2. 对违规挂有双线的旧主画布：check_graph_integrity 准确发出 multi_flow_out_on_single_pin 告警，且 prune 可自动清除
        sf2 = next(s for s in sfs if s["layer_code"] == "02")
        sf99 = next(s for s in sfs if s["layer_code"] == "99")
        bloated_edges = list(mf["edges"]) + [
            {
                "id": "bad_exc",
                "source": sf2["id"],
                "target": sf99["id"],
                "source_subflow_id": sf2["id"],
                "target_subflow_id": sf99["id"],
                "source_pin": "EPin_Flow_Out",
                "target_pin": "EPin_Flow_In",
                "kind": "exception",
            }
        ]
        issues = check_graph_integrity(main_flow={"nodes": mf["nodes"], "edges": bloated_edges}, subflows=sfs)
        self.assertTrue(any(i["rule"] == "multi_flow_out_on_single_pin" for i in issues))

        cleaned_edges = prune_redundant_subflow_exception_edges(mf["nodes"], bloated_edges)
        self.assertEqual(len(cleaned_edges), len(mf["edges"]))

        # 3. 解析器识别跨画布 subflows_patch
        cross_reply = '跨画布更新。\n```json\n{"subflows_patch":[{"name":"sf_00_init_env","remove_node_ids":[]}],"assistant_reply":"完成"}\n```'
        parsed_cross = extract_json_from_response(cross_reply)
        self.assertIsNotNone(parsed_cross)
        self.assertIn("subflows_patch", parsed_cross)

    def test_dedup_legacy_chinese_vs_english_names_and_unique_edge_ids(self) -> None:
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        init_rpa_tables(conn)
        try:
            conn.execute(
                "INSERT INTO rpa_projects (id, owner_user_id, owner_name, name, stage, requirements_ledger_json) VALUES (?, 'u1', 'tester', 'DupLegacy', 'debugging', '{}')",
                ("p_dup_cn",),
            )
            rich_ir = json.dumps(
                {
                    "subflow_id": "sf_cn",
                    "name": "sf_00_init_env",
                    "nodes": [
                        {"id": "start", "type": "start", "pos": {"x": 20, "y": 140}},
                        {"id": "n1", "type": "log", "params": {"message": '"a"'}, "pos": {"x": 200, "y": 140}},
                        {"id": "n2", "type": "wait", "params": {"wait_time": "2"}, "pos": {"x": 400, "y": 140}},
                    ],
                    "edges": [
                        {"source": "start", "target": "n1"},
                        {"source": "n1", "target": "n2"},
                    ],
                },
                ensure_ascii=False,
            )
            conn.execute(
                "INSERT INTO rpa_subflows (id, project_id, layer_code, name, sort_order, flow_ir_json) VALUES (?, 'p_dup_cn', '00', ?, 0, ?)",
                ("sf_real_cn", "sf_00_初始化与环境校验", rich_ir),
            )
            conn.execute(
                "INSERT INTO rpa_subflows (id, project_id, layer_code, name, sort_order, flow_ir_json) VALUES (?, 'p_dup_cn', '00', ?, 10, '{\"nodes\":[],\"edges\":[]}')",
                ("sf_empty_en", "sf_00_init_env"),
            )
            conn.execute(
                "INSERT INTO rpa_subflows (id, project_id, layer_code, name, sort_order, flow_ir_json) VALUES (?, 'p_dup_cn', '01', ?, 1, '{\"nodes\":[],\"edges\":[]}')",
                ("sf_prepare", "sf_01_prepare_data"),
            )
            dirty_mf = {
                "nodes": [
                    {"id": "start", "node_kind": "start", "type": "start", "pos": {"x": 20, "y": 145}},
                    {"id": "logic_if_confirm", "node_kind": "logic", "type": "if", "title": "IF", "params": {}, "pos": {"x": 160, "y": 140}},
                    {"id": "sf_real_cn", "node_kind": "subflow", "subflow_id": "sf_real_cn", "pos": {"x": 360, "y": 120}},
                    {"id": "sf_empty_en", "node_kind": "subflow", "subflow_id": "sf_empty_en", "pos": {"x": 360, "y": 320}},
                    {"id": "sf_prepare", "node_kind": "subflow", "subflow_id": "sf_prepare", "pos": {"x": 720, "y": 120}},
                ],
                "edges": [
                    {"id": "e_s", "source": "start", "target": "logic_if_confirm"},
                    {
                        "id": "me_add_logic_if_startup_confirm_logic_log_startup_cancel",
                        "source": "logic_if_confirm",
                        "source_pin": "EPin_Sub_Out|1",
                        "target": "sf_empty_en",
                        "target_pin": "EPin_Flow_In",
                    },
                    {
                        "id": "me_add_logic_if_startup_confirm_logic_log_startup_cancel",
                        "source": "logic_if_confirm",
                        "source_pin": "EPin_Sub_Out|2",
                        "target": "sf_prepare",
                        "target_pin": "EPin_Flow_In",
                    },
                ],
            }
            conn.execute("UPDATE rpa_projects SET main_flow_json = ? WHERE id = 'p_dup_cn'", (json.dumps(dirty_mf, ensure_ascii=False),))
            conn.commit()

            res = deduplicate_project_subflows(conn, "p_dup_cn")
            self.assertEqual(res["removed_count"], 1)
            self.assertEqual(res["kept_count"], 2)

            rows = conn.execute("SELECT id, name FROM rpa_subflows WHERE project_id = 'p_dup_cn'").fetchall()
            row_map = {r["id"]: r["name"] for r in rows}
            self.assertIn("sf_real_cn", row_map)
            self.assertNotIn("sf_empty_en", row_map)
            # 历史中文名应已被同步清洗为纯英文规范名
            self.assertEqual(row_map["sf_real_cn"], "sf_00_init_env")

            mf_after = json.loads(conn.execute("SELECT main_flow_json FROM rpa_projects WHERE id = 'p_dup_cn'").fetchone()["main_flow_json"])
            edge_ids = [e["id"] for e in mf_after["edges"]]
            self.assertEqual(len(edge_ids), len(set(edge_ids)), f"edge.id 必须严格唯一: {edge_ids}")
            self.assertTrue(any(e["source"] == "logic_if_confirm" and e["target"] == "sf_real_cn" for e in mf_after["edges"]))
        finally:
            conn.close()

    def test_main_flow_patch_insert_wait_without_pos_and_unique_pin_edge_ids(self) -> None:
        sfs = [
            {"id": "rpa_sf_real0", "layer_code": "00", "name": "sf_00_init_env"},
            {"id": "rpa_sf_dup0", "layer_code": "00", "name": "sf_00_init_env"},
            {"id": "rpa_sf_real1", "layer_code": "01", "name": "sf_01_prepare_data"},
        ]
        mf = {
            "nodes": [
                {"id": "start", "node_kind": "start", "type": "start", "pos": {"x": 20, "y": 145}},
                {"id": "rpa_sf_real0", "node_kind": "subflow", "subflow_id": "rpa_sf_real0", "pos": {"x": 260, "y": 120}},
                {"id": "rpa_sf_dup0", "node_kind": "subflow", "subflow_id": "rpa_sf_dup0", "pos": {"x": 260, "y": 320}},
                {"id": "rpa_sf_real1", "node_kind": "subflow", "subflow_id": "rpa_sf_real1", "pos": {"x": 620, "y": 120}},
            ],
            "edges": [
                {"id": "e1", "source": "start", "target": "rpa_sf_real0"},
                {"id": "e2", "source": "rpa_sf_real0", "target": "rpa_sf_real1"},
            ],
        }
        sf_by_id = {s["id"]: s for s in sfs}
        name_to_id = {"sf_00_init_env": "rpa_sf_real0", "sf_01_prepare_data": "rpa_sf_real1"}

        patched = apply_main_flow_patch(
            existing_main_flow=mf,
            patch={
                "remove_node_ids": ["rpa_sf_dup0"],
                "upsert_logic_nodes": [
                    {"id": "logic_wait_after_init", "type": "wait", "title": "等待2秒", "params": {"seconds": 2}},
                ],
                "remove_edges": [
                    {"source": "sf_00_init_env", "target": "sf_01_prepare_data"},
                ],
                "add_edges": [
                    {"source": "sf_00_init_env", "target": "logic_wait_after_init"},
                    {"source": "logic_wait_after_init", "target": "sf_01_prepare_data"},
                    {"id": "me_dup_test", "source": "logic_wait_after_init", "target": "rpa_sf_real1", "source_pin": "EPin_Flow_Out"},
                    {"id": "me_dup_test", "source": "sf_00_init_env", "target": "rpa_sf_real1", "source_pin": "EPin_Sub_Out|2"},
                ],
            },
            sf_by_id=sf_by_id,
            name_to_id=name_to_id,
        )
        node_map = {n["id"]: n for n in patched["nodes"]}
        self.assertNotIn("rpa_sf_dup0", node_map)
        self.assertIn("logic_wait_after_init", node_map)
        wait_pos = node_map["logic_wait_after_init"].get("pos")
        self.assertIsInstance(wait_pos, dict)
        self.assertGreater(wait_pos["x"], 260)

        pairs = {(e["source"], e["target"], e.get("source_pin")) for e in patched["edges"]}
        self.assertIn(("rpa_sf_real0", "logic_wait_after_init", "EPin_Flow_Out"), pairs)
        self.assertIn(("logic_wait_after_init", "rpa_sf_real1", "EPin_Flow_Out"), pairs)
        self.assertNotIn(("rpa_sf_real0", "rpa_sf_real1", "EPin_Flow_Out"), pairs)
        edge_ids = [e["id"] for e in patched["edges"]]
        self.assertEqual(len(edge_ids), len(set(edge_ids)), f"edge.id 必须唯一: {edge_ids}")


if __name__ == "__main__":
    unittest.main()
