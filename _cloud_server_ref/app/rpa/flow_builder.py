# -*- coding: utf-8 -*-
"""确定性 Flow IR -> 艺赛旗 flow_copy JSON 编译器与《人工补线清单》生成器。

严禁执行 AI 生成代码（无 exec/eval），严格兼容 Python 3.8。
"""

from datetime import datetime
from typing import Any, Dict, List, Optional, Set, Tuple

from app.rpa.component_registry import (
    COMPONENT_SPECS,
    UI_PLACEHOLDER_TYPES,
    build_isearch_node,
    format_coord,
    get_pin_offset,
)
from app.rpa.flow_decompiler import scan_hardcodes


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

    selected_set: Optional[Set[str]] = None
    if selected_node_ids is not None and len(selected_node_ids) > 0:
        selected_set = {str(nid) for nid in selected_node_ids}

    filtered_nodes: List[Dict[str, Any]] = []
    for n in nodes:
        if not isinstance(n, dict):
            continue
        nid = str(n.get("id") or "")
        if selected_set is not None and nid not in selected_set:
            continue
        filtered_nodes.append(n)

    if not filtered_nodes:
        raise ValueError("筛选后无可编译节点")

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
    ts_prefix = _generate_tag_prefix(tag_timestamp)
    seq = 100000
    flow_name = f"{ts_prefix}{seq}"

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

    # 3. 编译连线并识别选区切断边 / IF 模式 1 未接线参数
    line_list: List[Dict[str, Any]] = []
    connected_inputs: Set[Tuple[str, str]] = set()

    for edge in edges:
        if not isinstance(edge, dict):
            continue
        src = str(edge.get("source") or "")
        dst = str(edge.get("target") or "")
        src_pin = str(edge.get("source_pin") or "EPin_Flow_Out")
        dst_pin = str(edge.get("target_pin") or "EPin_Flow_In")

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
