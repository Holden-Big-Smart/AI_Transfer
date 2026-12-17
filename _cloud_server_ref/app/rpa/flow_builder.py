# -*- coding: utf-8 -*-
"""确定性 Flow IR -> 艺赛旗 flow_copy JSON 编译器与《人工补线清单》生成器。

严禁执行 AI 生成代码（无 exec/eval），严格兼容 Python 3.8。
"""

from datetime import datetime
from typing import Any, Dict, List, Optional, Set, Tuple

from app.rpa.component_registry import (
    COMPONENT_SPECS,
    UI_PLACEHOLDER_TYPES,
    VIRTUAL_ENTRY_TYPES,
    build_isearch_node,
    extract_ret_var,
    format_coord,
    get_pin_offset,
)
from app.rpa.flow_decompiler import scan_hardcodes
from app.rpa.skeleton import lift_diamond_convergences, normalize_edge_pin, normalize_flow_edges_pins


class HardcodeBlockedError(ValueError):
    """严格模式下检测到错误级硬编码时抛出。"""

    def __init__(self, warnings: List[Dict[str, Any]]) -> None:
        self.warnings = warnings
        super().__init__("检测到禁止的硬编码敏感信息，编译已拦截")


def _extract_subflow_parts(ir_payload: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    if not isinstance(ir_payload, dict):
        raise ValueError("ir_payload 必须为 JSON 对象")

    subflow = ir_payload.get("subflow") if isinstance(ir_payload.get("subflow"), dict) else ir_payload
    nodes = subflow.get("nodes") if isinstance(subflow.get("nodes"), list) else []
    edges = subflow.get("edges") if isinstance(subflow.get("edges"), list) else []
    py_modules = ir_payload.get("python_modules") if isinstance(ir_payload.get("python_modules"), list) else []
    return nodes, edges, py_modules


def _generate_tag_prefix(base_ts: Optional[str] = None) -> str:
    if base_ts and len(base_ts) == 14 and base_ts.isdigit():
        return base_ts
    return datetime.now().strftime("%Y%m%d%H%M%S")


def compile_flow_ir(
    ir_payload: Dict[str, Any],
    pro_dir: str = "",
    selected_node_ids: Optional[List[str]] = None,
    strict_hardcode: bool = False,
    tag_timestamp: Optional[str] = None,
) -> Dict[str, Any]:
    """将 Flow IR 编译为艺赛旗设计器可直接粘贴的 flow_copy JSON 与《人工补线清单》。"""
    nodes, edges, py_modules = _extract_subflow_parts(ir_payload)
    if not nodes:
        raise ValueError("流程节点列表为空，无法编译")
    edges = lift_diamond_convergences(nodes, normalize_flow_edges_pins(nodes, edges))

    selected_set: Optional[Set[str]] = None
    if selected_node_ids is not None and len(selected_node_ids) > 0:
        selected_set = {str(nid) for nid in selected_node_ids}

    filtered_nodes: List[Dict[str, Any]] = []
    skipped_start_ids: Set[str] = set()
    for n in nodes:
        if not isinstance(n, dict):
            continue
        nid = str(n.get("id") or "")
        ntype = str(n.get("type") or "").strip().lower()
        if selected_set is not None and nid not in selected_set:
            continue
        if ntype in VIRTUAL_ENTRY_TYPES:
            if nid:
                skipped_start_ids.add(nid)
            continue
        filtered_nodes.append(n)

    ts_prefix = _generate_tag_prefix(tag_timestamp)
    seq = 100000
    flow_name = f"{ts_prefix}{seq}"

    # 若仅选中了虚拟「开始」节点，按艺赛旗实测格式返回合法空 flow_copy（NodeList=[], LineList=[]）
    if not filtered_nodes:
        if skipped_start_ids or any(str(n.get("type") or "").strip().lower() in VIRTUAL_ENTRY_TYPES for n in nodes if isinstance(n, dict)):
            return {
                "flow_copy": {
                    "data": {
                        "LineList": [],
                        "NodeList": [],
                        "ProDir": pro_dir or "D:/RPA/Project/default",
                    },
                    "name": flow_name,
                    "type": "flow_copy",
                },
                "manual_checklist": [
                    {
                        "node_id": "start",
                        "title": "开始",
                        "kind": "connect_start",
                        "action": "艺赛旗设计器自带的「开始」节点不可复制粘贴；请框选后续业务组件或直接全选其余节点粘贴后手动从「开始」连出。",
                    }
                ],
                "hardcode_warnings": [],
                "stats": {
                    "compiled_nodes": 0,
                    "compiled_edges": 0,
                    "checklist_count": 1,
                    "warning_count": 0,
                },
            }
        raise ValueError("筛选后无可编译节点")

    # 记录所有由「开始」节点直接连入的首节点，以便生成《人工补线清单》提示
    start_node_ids = {
        str(n.get("id") or "")
        for n in nodes
        if isinstance(n, dict) and str(n.get("type") or "").strip().lower() in VIRTUAL_ENTRY_TYPES
    }
    start_target_ids: List[str] = []
    for edge in edges:
        if isinstance(edge, dict) and str(edge.get("source") or "") in start_node_ids:
            t_id = str(edge.get("target") or "")
            if t_id and t_id not in start_target_ids:
                start_target_ids.append(t_id)

    active_ids = {str(n.get("id") or "") for n in filtered_nodes}

    # 1. 硬编码扫描（节点脚本/参数 + 关联 Python 模块）
    warnings: List[Dict[str, Any]] = []
    for n in filtered_nodes:
        nid = str(n.get("id") or "")
        title = str(n.get("title") or nid)
        ir_type = str(n.get("type") or "")
        params = dict(n.get("params") or {})

        if ir_type in ("code", "module_call") and params.get("code"):
            warnings.extend(
                scan_hardcodes(
                    str(params["code"]),
                    location=f"{title} ({nid})",
                    node_id=nid,
                    ignore_comments=True,
                )
            )
        elif ir_type == "unlock_screen":
            for field in ("uname", "upass"):
                if params.get(field):
                    warnings.append(
                        {
                            "rule": "hardcoded_credential_param",
                            "severity": "error",
                            "location": f"{title}.{field} ({nid})",
                            "node_id": nid,
                            "line": 1,
                            "match": "***",
                            "suggestion": "解锁屏账号/密码禁止明文填写，请连接云端资产变量",
                        }
                    )
        else:
            for k, v in params.items():
                if isinstance(v, str) and v.strip():
                    warnings.extend(
                        scan_hardcodes(
                            v,
                            location=f"{title}.{k} ({nid})",
                            node_id=nid,
                        )
                    )

    for mod in py_modules:
        if isinstance(mod, dict) and mod.get("code"):
            fname = str(mod.get("filename") or "modules/unknown.py")
            warnings.extend(
                scan_hardcodes(
                    str(mod["code"]),
                    location=fname,
                    node_id="",
                    ignore_comments=True,
                )
            )

    if strict_hardcode:
        blocking = [w for w in warnings if w.get("severity") == "error"]
        if blocking:
            raise HardcodeBlockedError(warnings)

    # 2. 分配唯一 20 位 NodeTag 与 LineTag
    id_to_tag: Dict[str, str] = {}
    id_to_node: Dict[str, Dict[str, Any]] = {}
    node_list: List[Dict[str, Any]] = []
    manual_checklist: List[Dict[str, str]] = []

    for idx, n in enumerate(filtered_nodes, start=1):
        nid = str(n.get("id") or f"n{idx}")
        ir_type = str(n.get("type") or "").strip()
        if ir_type not in COMPONENT_SPECS:
            raise ValueError(f"节点 {nid} 使用了不支持的组件类型: {ir_type}")

        seq += 1
        node_tag = f"{ts_prefix}{seq}"
        tvar_seed = f"tvar_{ts_prefix}{seq:07d}"
        id_to_tag[nid] = node_tag
        id_to_node[nid] = n

        compiled_node = build_isearch_node(n, node_tag=node_tag, tvar_seed=tvar_seed)
        node_list.append(compiled_node)

        title = str(n.get("title") or COMPONENT_SPECS[ir_type]["default_title"])
        params = dict(n.get("params") or {})

        if ir_type in UI_PLACEHOLDER_TYPES:
            manual_checklist.append(
                {
                    "node_id": nid,
                    "title": title,
                    "kind": "ui_pickup",
                    "action": f"请在艺赛旗设计器中对节点「{title}」重新拾取目标界面控件（现有连线不会断开）",
                }
            )
        if ir_type in ("subflow", "var_get", "var_set") and not params.get("node_ptag"):
            manual_checklist.append(
                {
                    "node_id": nid,
                    "title": title,
                    "kind": "bind_ptag",
                    "action": f"节点「{title}」缺少真实 NodePTag，请在设计器中重新选择对应的子流程或变量资产",
                }
            )

    # 3. 编译连线并识别选区切断边 / IF 模式 1 未接线参数 / 返回值未绑定输出
    line_list: List[Dict[str, Any]] = []
    connected_inputs: Set[Tuple[str, str]] = set()
    connected_outputs: Set[Tuple[str, str]] = set()

    for target_tid in start_target_ids:
        if target_tid in active_ids:
            target_title = str(id_to_node[target_tid].get("title") or target_tid)
            manual_checklist.insert(
                0,
                {
                    "node_id": target_tid,
                    "title": target_title,
                    "kind": "connect_start",
                    "action": f"粘贴进艺赛旗设计器后，请将设计器自带的「开始」节点连线至首节点「{target_title}」",
                },
            )

    for edge in edges:
        if not isinstance(edge, dict):
            continue
        src = str(edge.get("source") or "")
        dst = str(edge.get("target") or "")
        edge_kind = str(edge.get("kind") or "flow")
        src_type = str((id_to_node.get(src) or {}).get("type") or "")
        dst_type = str((id_to_node.get(dst) or {}).get("type") or "")
        src_pin = normalize_edge_pin(
            src_type,
            str(edge.get("source_pin") or ""),
            direction="source",
            edge_kind=edge_kind,
        )
        dst_pin = normalize_edge_pin(
            dst_type,
            str(edge.get("target_pin") or ""),
            direction="target",
            edge_kind=edge_kind,
        )

        if src in start_node_ids or dst in start_node_ids:
            continue

        if src not in active_ids or dst not in active_ids:
            if src in active_ids or dst in active_ids:
                manual_checklist.append(
                    {
                        "node_id": src if src in active_ids else dst,
                        "title": str(id_to_node.get(src if src in active_ids else dst, {}).get("title") or ""),
                        "kind": "reconnect_edge",
                        "action": f"跨选区连线 {src}.{src_pin} -> {dst}.{dst_pin} 未包含在本次复制片段中，粘贴后请按需手动接回",
                    }
                )
            continue

        src_node = id_to_node[src]
        dst_node = id_to_node[dst]
        src_pos = src_node.get("pos") or {}
        dst_pos = dst_node.get("pos") or {}

        src_dx, src_dy = get_pin_offset(
            str(src_node.get("type") or ""),
            src_pin,
            src_node.get("params") or {},
        )
        dst_dx, dst_dy = get_pin_offset(
            str(dst_node.get("type") or ""),
            dst_pin,
            dst_node.get("params") or {},
        )

        src_x = float(src_pos.get("x", 0)) + src_dx
        src_y = float(src_pos.get("y", 0)) + src_dy
        dst_x = float(dst_pos.get("x", 0)) + dst_dx
        dst_y = float(dst_pos.get("y", 0)) + dst_dy

        seq += 1
        line_tag = f"{ts_prefix}{seq}"
        line_list.append(
            {
                "LineColor": "255, 255, 255",
                "LineEnd": {
                    "Pidx": f"{id_to_tag[dst]}/{dst_pin}",
                    "Px": format_coord(dst_x),
                    "Py": format_coord(dst_y),
                },
                "LineNote": "",
                "LineSplit": {"Px": "", "Py": ""},
                "LineStart": {
                    "Pidx": f"{id_to_tag[src]}/{src_pin}",
                    "Px": format_coord(src_x),
                    "Py": format_coord(src_y),
                },
                "LineTag": line_tag,
                "LineType": 0,
            }
        )
        connected_inputs.add((dst, dst_pin))
        connected_outputs.add((src, src_pin))

    for n in filtered_nodes:
        if str(n.get("type") or "") != "if":
            continue
        nid = str(n.get("id") or "")
        title = str(n.get("title") or "IF分支")
        conds = (n.get("params") or {}).get("conditions") or []
        if isinstance(conds, list):
            for idx, cond in enumerate(conds, start=1):
                if isinstance(cond, dict) and int(cond.get("mode", 2)) == 1:
                    pin_id = f"EPin_Par|{idx}"
                    if (nid, pin_id) not in connected_inputs:
                        manual_checklist.append(
                            {
                                "node_id": nid,
                                "title": title,
                                "kind": "connect_data_pin",
                                "action": f"IF分支「{title}」条件{idx} 为左侧连线模式(mode=1)，请连接数据输入引脚 {pin_id}",
                            }
                        )

    for n in filtered_nodes:
        ntype = str(n.get("type") or "")
        if ntype not in ("get_screen_lock", "cloud_get_var", "cloud_download_file", "uia_gettext"):
            continue
        nid = str(n.get("id") or "")
        title = str(n.get("title") or COMPONENT_SPECS.get(ntype, {}).get("default_title") or ntype)
        if not extract_ret_var(n.get("params") or {}) and (nid, "EPin_Ret1") not in connected_outputs:
            manual_checklist.append(
                {
                    "node_id": nid,
                    "title": title,
                    "kind": "bind_output_var",
                    "action": f"组件「{title}」未配置输出变量(output_var)也未连出返回值数据线(EPin_Ret1)，请在艺赛旗设计器填写「输出到变量」或连出蓝色数据线",
                }
            )

    flow_copy = {
        "data": {
            "LineList": line_list,
            "NodeList": node_list,
            "ProDir": pro_dir or "D:/RPA/Project/default",
        },
        "name": flow_name,
        "type": "flow_copy",
    }

    return {
        "flow_copy": flow_copy,
        "manual_checklist": manual_checklist,
        "hardcode_warnings": warnings,
        "stats": {
            "compiled_nodes": len(node_list),
            "compiled_edges": len(line_list),
            "checklist_count": len(manual_checklist),
            "warning_count": len(warnings),
        },
    }


def compile_main_selection(
    main_flow: Dict[str, Any],
    subflows: List[Dict[str, Any]],
    python_modules: Optional[List[Dict[str, Any]]] = None,
    pro_dir: str = "",
    selected_node_ids: Optional[List[str]] = None,
    strict_hardcode: bool = False,
    tag_timestamp: Optional[str] = None,
) -> Dict[str, Any]:
    """批量编译主画布选中的子流程（自动展开其内部全部组件）与主画布逻辑组件。"""
    py_mods = python_modules or []
    main_nodes = [n for n in (main_flow.get("nodes") or []) if isinstance(n, dict)]
    main_edges = [e for e in (main_flow.get("edges") or []) if isinstance(e, dict)]

    if selected_node_ids:
        sel_set = {str(x) for x in selected_node_ids}
        picked_nodes = [n for n in main_nodes if str(n.get("id") or "") in sel_set]
    else:
        picked_nodes = list(main_nodes)

    sf_by_id = {str(s.get("id") or ""): s for s in subflows if isinstance(s, dict) and s.get("id")}

    # 按主画布 x -> y 坐标有序展开，避免合并后位置重叠
    picked_nodes.sort(
        key=lambda n: (
            float((n.get("pos") or {}).get("x", 0)),
            float((n.get("pos") or {}).get("y", 0)),
        )
    )

    combined_nodes: List[Dict[str, Any]] = []
    combined_edges: List[Dict[str, Any]] = []
    subflow_exports: List[Dict[str, Any]] = []

    entry_map: Dict[str, List[str]] = {}
    exit_map: Dict[str, List[str]] = {}
    start_ids: Set[str] = set()

    cursor_x = 180.0
    for m_node in picked_nodes:
        m_id = str(m_node.get("id") or "")
        n_kind = str(m_node.get("node_kind") or ("start" if m_node.get("type") == "start" else "subflow")).lower()
        if n_kind == "start" or str(m_node.get("type") or "").lower() == "start":
            start_ids.add(m_id)
            combined_nodes.append(
                {
                    "id": m_id or "start",
                    "type": "start",
                    "title": "开始",
                    "pos": {"x": 20, "y": 140},
                }
            )
            continue

        if n_kind == "logic":
            l_type = str(m_node.get("type") or "if").strip()
            if l_type not in COMPONENT_SPECS:
                continue
            pos = m_node.get("pos") or {}
            l_x = max(cursor_x, float(pos.get("x", cursor_x)))
            l_y = float(pos.get("y", 140))
            flat_id = f"main__{m_id}"
            combined_nodes.append(
                {
                    "id": flat_id,
                    "type": l_type,
                    "title": str(m_node.get("title") or COMPONENT_SPECS[l_type]["default_title"]),
                    "note": str(m_node.get("note") or ""),
                    "params": dict(m_node.get("params") or {}),
                    "pos": {"x": int(l_x), "y": int(l_y)},
                }
            )
            entry_map[m_id] = [flat_id]
            exit_map[m_id] = [flat_id]
            cursor_x = l_x + 260.0
            continue

        # 子流程卡片：展开子流程内部全部可执行节点 + 记录独立编译副本
        sf_id = str(m_node.get("subflow_id") or m_id)
        sf_obj = sf_by_id.get(sf_id)
        if not sf_obj:
            continue
        sf_ir = sf_obj.get("flow_ir") if isinstance(sf_obj.get("flow_ir"), dict) else {}
        inner_nodes = [
            n
            for n in (sf_ir.get("nodes") or [])
            if isinstance(n, dict) and str(n.get("type") or "").strip().lower() not in VIRTUAL_ENTRY_TYPES
        ]
        inner_edges = [e for e in (sf_ir.get("edges") or []) if isinstance(e, dict)]

        if not inner_nodes:
            # 空子流程兜底生成一条日志节点，确保跨子流程连线不悬空
            inner_nodes = [
                {
                    "id": "n1",
                    "type": "log",
                    "title": str(sf_obj.get("name") or sf_id),
                    "note": str(sf_obj.get("description") or "子流程占位日志"),
                    "params": {"outputs": [{"value": f'"{sf_obj.get("name") or sf_id}"', "mode": 2, "name": "Output"}]},
                    "pos": {"x": 160, "y": 140},
                }
            ]

        # 独立编译当前子流程一份完整 flow_copy
        try:
            single_res = compile_flow_ir(
                {"subflow": sf_ir, "python_modules": py_mods},
                pro_dir=pro_dir,
                strict_hardcode=strict_hardcode,
                tag_timestamp=tag_timestamp,
            )
            subflow_exports.append(
                {
                    "subflow_id": sf_id,
                    "name": str(sf_obj.get("name") or sf_id),
                    "flow_copy": single_res["flow_copy"],
                    "manual_checklist": single_res["manual_checklist"],
                    "hardcode_warnings": single_res["hardcode_warnings"],
                    "stats": {
                        "compiled_nodes": single_res["stats"]["compiled_nodes"],
                        "compiled_edges": single_res["stats"]["compiled_edges"],
                    },
                }
            )
        except Exception:
            pass

        xs = [float((n.get("pos") or {}).get("x", 160)) for n in inner_nodes]
        min_ix = min(xs)
        max_ix = max(xs)
        shift_x = cursor_x - min_ix
        shift_y = float((m_node.get("pos") or {}).get("y", 140)) - 140.0

        local_id_map: Dict[str, str] = {}
        for in_n in inner_nodes:
            orig_id = str(in_n.get("id") or "")
            new_id = f"{sf_id}__{orig_id}"
            local_id_map[orig_id] = new_id
            in_pos = in_n.get("pos") or {}
            combined_nodes.append(
                {
                    "id": new_id,
                    "type": in_n.get("type"),
                    "title": in_n.get("title") or "",
                    "note": in_n.get("note") or "",
                    "params": dict(in_n.get("params") or {}),
                    "pos": {
                        "x": int(float(in_pos.get("x", 160)) + shift_x),
                        "y": int(float(in_pos.get("y", 140)) + shift_y),
                    },
                }
            )

        incoming_flow: Set[str] = set()
        outgoing_flow: Set[str] = set()
        for in_e in inner_edges:
            s_id = str(in_e.get("source") or "")
            t_id = str(in_e.get("target") or "")
            if s_id not in local_id_map or t_id not in local_id_map:
                continue
            combined_edges.append(
                {
                    "source": local_id_map[s_id],
                    "source_pin": str(in_e.get("source_pin") or "EPin_Flow_Out"),
                    "target": local_id_map[t_id],
                    "target_pin": str(in_e.get("target_pin") or "EPin_Flow_In"),
                    "kind": str(in_e.get("kind") or "flow"),
                }
            )
            if str(in_e.get("kind") or "flow") == "flow":
                incoming_flow.add(t_id)
                outgoing_flow.add(s_id)

        entries = [
            local_id_map[str(n.get("id"))]
            for n in inner_nodes
            if str(n.get("id")) not in incoming_flow and str(n.get("type")) not in ("var_get", "var_set")
        ]
        if not entries:
            entries = [local_id_map[str(inner_nodes[0].get("id"))]]
        exits = [
            local_id_map[str(n.get("id"))]
            for n in inner_nodes
            if str(n.get("id")) not in outgoing_flow and str(n.get("type")) not in ("var_get", "var_set")
        ]
        if not exits:
            exits = [local_id_map[str(inner_nodes[-1].get("id"))]]

        entry_map[m_id] = entries
        exit_map[m_id] = exits
        cursor_x = (max_ix + shift_x) + 300.0

    # 连接主画布上的跨子流程 / 逻辑节点连线（包含 start -> 首节点）
    for me in main_edges:
        src_m = str(me.get("source") or me.get("source_subflow_id") or "")
        dst_m = str(me.get("target") or me.get("target_subflow_id") or "")
        if not src_m or not dst_m or dst_m not in entry_map:
            continue
        src_pin = str(me.get("source_pin") or "EPin_Flow_Out")
        dst_pin = str(me.get("target_pin") or "EPin_Flow_In")
        if src_m in start_ids:
            for d_entry in entry_map[dst_m][:1]:
                combined_edges.append(
                    {
                        "source": src_m,
                        "source_pin": src_pin,
                        "target": d_entry,
                        "target_pin": dst_pin,
                        "kind": "flow",
                    }
                )
            continue
        if src_m in exit_map:
            for s_exit in exit_map[src_m][-1:]:
                for d_entry in entry_map[dst_m][:1]:
                    combined_edges.append(
                        {
                            "source": s_exit,
                            "source_pin": src_pin,
                            "target": d_entry,
                            "target_pin": dst_pin,
                            "kind": "flow",
                        }
                    )

    merged_res = compile_flow_ir(
        {"nodes": combined_nodes, "edges": combined_edges, "python_modules": py_mods},
        pro_dir=pro_dir,
        strict_hardcode=strict_hardcode,
        tag_timestamp=tag_timestamp,
    )
    merged_res["subflow_exports"] = subflow_exports
    return merged_res
