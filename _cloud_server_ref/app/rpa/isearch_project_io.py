# -*- coding: utf-8 -*-
"""艺赛旗（i-Search Studio 2025.2.0.163）原生工程读写与导出引擎（Python 3.8 兼容，纯标准库）。

严格对标实机验证样本 `Net_down-1.0.0.30` 目录结构：
- `Project.pro` / `Project.inf` / `Project.int`
- `Main.seq` + `<subflow_ascii>.seq`（含真实 `EnumWidget_Begin` 开始节点与连线）
- `codes/GlobalFun.py` + `codes/modules/__init__.py` + `codes/modules/*.py` + `codes/modules/resources/elements.json`
- `conf/config.ini`
"""

import ast
from datetime import datetime
import io
import json
import re
from typing import Any, Dict, List, Optional, Set, Tuple
import zipfile

from app.rpa.component_registry import (
    COMPONENT_SPECS,
    VIRTUAL_ENTRY_TYPES,
    _build_default_module_call_code,
    _normalize_conditions,
    _normalize_log_outputs,
    build_isearch_node,
    ensure_python_expr_or_literal,
    extract_ret_var,
    format_coord,
    get_pin_offset,
    make_ep_gen,
)
from app.rpa.flow_patcher import prune_redundant_subflow_exception_edges
from app.rpa.skeleton import (
    lift_diamond_convergences,
    normalize_config_filename,
    normalize_flow_edges_pins,
    normalize_subflow_name,
)

STUDIO_VERSION = "2025.2.0.163"
_CANVAS_OFFSET_X = 2300.0
_CANVAS_OFFSET_Y = 2300.0

_GLOBAL_FUN_PY = """# coding=utf-8
# 版权所有：www.i-search.com.cn


if __name__ == '__main__':
    pass
"""

_MODULES_INIT_PY = """# coding: utf8
\"\"\"
Python模块脚本
\"\"\"

import os

# 项目路径、资源库元素文件（建议其他元素库文件路径在此处声明）
ProjectPath = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
CodePath = os.path.join(ProjectPath, "codes")
ModulePath = os.path.join(CodePath, "modules")
ElementFile = os.path.join(ModulePath, "resources", "elements.json")
"""


def _make_tag_counter(base_ts: Optional[str] = None) -> Tuple[str, List[int]]:
    prefix = (
        base_ts
        if base_ts and len(base_ts) == 14 and base_ts.isdigit()
        else datetime.now().strftime("%Y%m%d%H%M%S")
    )
    return prefix, [100000]


def _next_tag(prefix: str, counter: List[int]) -> str:
    counter[0] += 1
    return f"{prefix}{counter[0]}"


def _sanitize_project_dirname(name: str) -> str:
    raw = str(name or "RPA_Project").strip()
    cleaned = "".join(ch if ch not in '<>:"/\\|?*\r\n\t' else "_" for ch in raw).strip(". ")
    return cleaned or "RPA_Project"


def _norm_module_stem(filename: str) -> str:
    clean = str(filename or "").strip().replace("\\", "/")
    if clean.startswith("./"):
        clean = clean[2:]
    clean = clean.lstrip("/")
    if clean.startswith("modules/"):
        clean = clean[len("modules/") :]
    if clean.endswith(".py"):
        clean = clean[:-3]
    clean = "".join(ch if (ch.isalnum() or ch == "_") else "_" for ch in clean).strip("_")
    if clean and clean[0].isdigit():
        clean = f"m_{clean}"
    return clean


_IR_TYPE_ALIASES: Dict[str, str] = {
    "custom_code": "code",
    "python": "code",
    "python_code": "code",
    "delay": "wait",
    "sleep": "wait",
    "print": "log",
    "elif": "if",
    "try_catch": "try",
}


def _resolve_ir_type(raw_type: Any) -> str:
    t = str(raw_type or "").strip()
    if t in COMPONENT_SPECS:
        return t
    low = t.lower()
    if low in COMPONENT_SPECS:
        return low
    return _IR_TYPE_ALIASES.get(low, "")


def _to_studio_coords(
    pos: Optional[Dict[str, Any]],
    default_x: float = 0.0,
    default_y: float = 0.0,
) -> Tuple[float, float]:
    p = pos if isinstance(pos, dict) else {}
    raw_x = float(p.get("x", default_x))
    raw_y = float(p.get("y", default_y))
    sx = raw_x + _CANVAS_OFFSET_X if raw_x < 2250 else raw_x
    sy = raw_y + _CANVAS_OFFSET_Y if raw_y < 2250 else raw_y
    return sx, sy


def _normalize_studio_source_pin(
    s_type: str,
    raw_pin: str,
    edge_kind: str = "flow",
    seq_counters: Optional[Dict[str, int]] = None,
    src_key: str = "",
    try_has_out1: bool = False,
) -> str:
    pin = str(raw_pin or "").strip()
    kind = str(edge_kind or "flow").strip().lower()
    st = str(s_type or "").strip().lower()

    if st == "try":
        if pin in ("EPin_Flow_Out1", "EPin_Flow_Out2", "EPin_Flow_Out3"):
            return pin
        if kind == "exception":
            return "EPin_Flow_Out2"
        if pin == "EPin_Flow_Out" and try_has_out1:
            return "EPin_Flow_Out"
        if pin in ("EPin_Sub_Out|1", "1", "true", "try", "normal"):
            return "EPin_Flow_Out1"
        if pin in ("EPin_Sub_Out|2", "2", "false", "catch", "exception"):
            return "EPin_Flow_Out2"
        if pin in ("EPin_Sub_Out|3", "3", "finally"):
            return "EPin_Flow_Out3"
        return "EPin_Flow_Out1"

    if st == "if":
        if pin.startswith("EPin_Sub_Out|") or pin == "EPin_Flow_Out":
            return pin
        if pin in ("EPin_Sub_Out1", "EPin_Flow_Out1", "true", "True", "1"):
            return "EPin_Sub_Out|1"
        if pin in ("EPin_Sub_Out2", "EPin_Flow_Out2", "false", "False", "2"):
            return "EPin_Sub_Out|2"
        return "EPin_Sub_Out|2" if kind == "exception" else "EPin_Sub_Out|1"

    if st in ("for", "while"):
        if pin in ("EPin_Sub_Out1", "EPin_Sub_Out2", "EPin_Flow_Out"):
            return pin
        if pin in ("EPin_Sub_Out|1", "EPin_Flow_Out1", "1", "loop", "body"):
            return "EPin_Sub_Out1"
        if pin in ("EPin_Sub_Out|2", "EPin_Flow_Out2", "2", "done", "after"):
            return "EPin_Sub_Out2"
        return "EPin_Sub_Out1"

    if st == "sequence":
        if pin.startswith("EPin_Flow_Out|"):
            return pin
        if seq_counters is not None and src_key:
            nxt = seq_counters.get(src_key, 0) + 1
            seq_counters[src_key] = nxt
            return f"EPin_Flow_Out|{nxt}"
        return "EPin_Flow_Out|1"

    # 单流出口节点（开始/子流程/代码块/等待/日志等）
    if not pin or pin.startswith("EPin_Flow_Out") or pin.startswith("EPin_Sub_Out"):
        return "EPin_Flow_Out"
    return pin


def _normalize_studio_target_pin(raw_pin: str) -> str:
    pin = str(raw_pin or "").strip()
    if not pin or pin.lower() in ("in", "flow_in"):
        return "EPin_Flow_In"
    return pin


def _get_seq_pin_offset(
    ir_type: str,
    pin_name: str,
    params: Optional[Dict[str, Any]] = None,
) -> Tuple[float, float]:
    if ir_type == "start":
        if pin_name == "EPin_Flow_Out":
            return (127.0, 16.0)
        return (127.0, 16.0)
    return get_pin_offset(ir_type, pin_name, params)


def build_begin_node(
    node_tag: str,
    px: float = 2306.0,
    py: float = 2330.0,
) -> Dict[str, Any]:
    """构造艺赛旗设计器实机兼容的「开始」(EnumWidget_Begin) 节点。"""
    return {
        "NodePanelData": {
            "ExpandedGroups": [],
            "InputProperty": {"mouse_x": 0, "mouse_y": 0},
            "PubProperty": "",
            "RetPins": [],
        },
        "NodeProperty": "",
        "NodeUI": {
            "NodeElementID": "",
            "NodeModel": "2",
            "NodePropErr": False,
            "NodePx": format_coord(px),
            "NodePy": format_coord(py),
            "NodeSubType": "EnumWidget_Begin",
            "NodeTag": node_tag,
            "NodeTitle": "开始",
        },
    }


def _build_line_dict(
    src_tag: str,
    src_pin: str,
    src_x: float,
    src_y: float,
    dst_tag: str,
    dst_pin: str,
    dst_x: float,
    dst_y: float,
    line_tag: str,
    line_type: int = 0,
) -> Dict[str, Any]:
    return {
        "LineColor": "255, 255, 255",
        "LineEnd": {
            "Pidx": f"{dst_tag}/{dst_pin}",
            "Px": format_coord(dst_x),
            "Py": format_coord(dst_y),
        },
        "LineNote": "",
        "LineSplit": {"Px": "", "Py": ""},
        "LineStart": {
            "Pidx": f"{src_tag}/{src_pin}",
            "Px": format_coord(src_x),
            "Py": format_coord(src_y),
        },
        "LineTag": line_tag,
        "LineType": line_type,
    }


def compile_subflow_to_seq(
    subflow: Dict[str, Any],
    modules: Optional[List[Dict[str, Any]]] = None,
    pro_dir: str = "",
    seq_tag_name: Optional[str] = None,
    base_ts: Optional[str] = None,
    tag_counter: Optional[Tuple[str, List[int]]] = None,
) -> Dict[str, Any]:
    """将单个子流程 Flow IR 编译为原生 `.seq` JSON（含真实 `EnumWidget_Begin` 开始节点与连线）。"""
    _ = modules
    _ = pro_dir
    prefix, counter = tag_counter if tag_counter is not None else _make_tag_counter(base_ts)

    ir = subflow.get("flow_ir") if isinstance(subflow.get("flow_ir"), dict) else subflow
    raw_nodes = [n for n in (ir.get("nodes") or []) if isinstance(n, dict)]
    raw_edges = lift_diamond_convergences(
        raw_nodes,
        normalize_flow_edges_pins(
            raw_nodes,
            [e for e in (ir.get("edges") or []) if isinstance(e, dict)],
        ),
    )

    start_ir_nodes = [
        n for n in raw_nodes if str(n.get("type") or "").strip().lower() in VIRTUAL_ENTRY_TYPES
    ]
    biz_ir_nodes = [
        n for n in raw_nodes if str(n.get("type") or "").strip().lower() not in VIRTUAL_ENTRY_TYPES
    ]

    begin_pos = start_ir_nodes[0].get("pos") if start_ir_nodes else {"x": 20, "y": 140}
    bx, by = _to_studio_coords(begin_pos, 20.0, 140.0)
    begin_tag = _next_tag(prefix, counter)
    begin_node = build_begin_node(begin_tag, px=bx, py=by)

    node_list: List[Dict[str, Any]] = []
    line_list: List[Dict[str, Any]] = []
    id_to_tag: Dict[str, str] = {}
    id_to_node_meta: Dict[str, Tuple[str, Dict[str, Any], float, float]] = {}

    start_ids: Set[str] = {str(n.get("id") or "start") for n in start_ir_nodes}
    if not start_ids:
        start_ids = {"start"}

    for idx, n in enumerate(biz_ir_nodes, start=1):
        nid = str(n.get("id") or f"n{idx}")
        ir_type = _resolve_ir_type(n.get("type"))
        if not ir_type:
            continue
        nx, ny = _to_studio_coords(n.get("pos"), 180.0 + (idx - 1) * 240.0, 140.0)
        shifted_node = dict(n)
        shifted_node["type"] = ir_type
        shifted_node["pos"] = {"x": nx, "y": ny}
        seq_idx = counter[0] + 1
        node_tag = _next_tag(prefix, counter)
        tvar_seed = f"tvar_{prefix}{seq_idx:07d}"
        compiled = build_isearch_node(shifted_node, node_tag=node_tag, tvar_seed=tvar_seed)
        node_list.append(compiled)
        id_to_tag[nid] = node_tag
        id_to_node_meta[nid] = (ir_type, dict(n.get("params") or {}), nx, ny)

    node_list.append(begin_node)

    has_start_edge = False
    inbound_biz_ids: Set[str] = set()
    seen_line_keys: Set[Tuple[str, str, str, str]] = set()
    seq_counters: Dict[str, int] = {}
    try_nodes_with_out1: Set[str] = {
        id_to_tag[str(e.get("source") or "")]
        for e in raw_edges
        if str(e.get("source") or "") in id_to_tag
        and id_to_node_meta[str(e.get("source") or "")][0] == "try"
        and str(e.get("kind") or "flow").strip().lower() == "flow"
        and str(e.get("source_pin") or "").strip() in ("EPin_Flow_Out1", "EPin_Sub_Out|1", "1", "true", "try", "normal")
    }

    for e in raw_edges:
        src = str(e.get("source") or "")
        dst = str(e.get("target") or "")
        e_kind = str(e.get("kind") or "flow")
        raw_src_pin = str(e.get("source_pin") or "EPin_Flow_Out")
        dst_pin = _normalize_studio_target_pin(str(e.get("target_pin") or "EPin_Flow_In"))

        if src in start_ids and dst in id_to_tag:
            has_start_edge = True
            d_type, d_params, dx, dy = id_to_node_meta[dst]
            sox, soy = _get_seq_pin_offset("start", "EPin_Flow_Out", {})
            dox, doy = _get_seq_pin_offset(d_type, dst_pin, d_params)
            lkey = (begin_tag, "EPin_Flow_Out", id_to_tag[dst], dst_pin)
            if lkey not in seen_line_keys:
                seen_line_keys.add(lkey)
                line_list.append(
                    _build_line_dict(
                        begin_tag,
                        "EPin_Flow_Out",
                        bx + sox,
                        by + soy,
                        id_to_tag[dst],
                        dst_pin,
                        dx + dox,
                        dy + doy,
                        _next_tag(prefix, counter),
                        line_type=0,
                    )
                )
            inbound_biz_ids.add(dst)
            continue

        if src in id_to_tag and dst in id_to_tag and id_to_tag[src] != id_to_tag[dst]:
            s_type, s_params, sx, sy = id_to_node_meta[src]
            d_type, d_params, dx, dy = id_to_node_meta[dst]
            src_pin = _normalize_studio_source_pin(
                s_type,
                raw_src_pin,
                edge_kind=e_kind,
                seq_counters=seq_counters,
                src_key=src,
                try_has_out1=(id_to_tag[src] in try_nodes_with_out1),
            )
            sox, soy = _get_seq_pin_offset(s_type, src_pin, s_params)
            dox, doy = _get_seq_pin_offset(d_type, dst_pin, d_params)
            lkey = (id_to_tag[src], src_pin, id_to_tag[dst], dst_pin)
            if lkey not in seen_line_keys:
                seen_line_keys.add(lkey)
                line_list.append(
                    _build_line_dict(
                        id_to_tag[src],
                        src_pin,
                        sx + sox,
                        sy + soy,
                        id_to_tag[dst],
                        dst_pin,
                        dx + dox,
                        dy + doy,
                        _next_tag(prefix, counter),
                        line_type=0,
                    )
                )
            inbound_biz_ids.add(dst)

    # 若 IR 中缺失 start -> 首节点边，则自动从 EnumWidget_Begin 连入首个无入度的业务节点
    if not has_start_edge and biz_ir_nodes:
        first_target_id: Optional[str] = None
        for n in biz_ir_nodes:
            nid = str(n.get("id") or "")
            if nid in id_to_tag and nid not in inbound_biz_ids:
                first_target_id = nid
                break
        if first_target_id is None:
            for n in biz_ir_nodes:
                nid = str(n.get("id") or "")
                if nid in id_to_tag:
                    first_target_id = nid
                    break
        if first_target_id is not None:
            d_type, d_params, dx, dy = id_to_node_meta[first_target_id]
            sox, soy = _get_seq_pin_offset("start", "EPin_Flow_Out", {})
            dox, doy = _get_seq_pin_offset(d_type, "EPin_Flow_In", d_params)
            line_list.insert(
                0,
                _build_line_dict(
                    begin_tag,
                    "EPin_Flow_Out",
                    bx + sox,
                    by + soy,
                    id_to_tag[first_target_id],
                    "EPin_Flow_In",
                    dx + dox,
                    dy + doy,
                    _next_tag(prefix, counter),
                    line_type=0,
                ),
            )

    cx = format_coord(bx + 260.0)
    cy = format_coord(by + 160.0)
    return {
        "LineList": line_list,
        "NodeList": node_list,
        "SeqTag": str(seq_tag_name or subflow.get("name") or "Subflow"),
        "ViewCenterPx": cx,
        "ViewCenterPy": cy,
        "ViewScaling": "1",
    }


def _build_main_subflow_call_node(
    sf: Dict[str, Any],
    node_tag: str,
    target_seqtag: str,
    nx: float,
    ny: float,
) -> Dict[str, Any]:
    sf_name = str(sf.get("name") or "subflow")
    sf_desc = str(sf.get("description") or "").strip()
    note_txt = f"{sf_name}: {sf_desc}" if sf_desc else sf_name
    return {
        "NodePanelData": {
            "ExpandedGroups": [],
            "InputProperty": {"mouse_x": 0, "mouse_y": 0},
            "PubProperty": "",
            "RetPins": [],
        },
        "NodeProperty": {
            "EP_FUN_OUTPUT_PARAM": {"EP_FLOW_OUTPUT": "[\n]\n"},
            "EP_FUN_PARAM": {"EP_FLOW": "[\n]\n"},
            "EP_Gen": make_ep_gen(note=note_txt),
        },
        "NodeUI": {
            "NodeElementID": "",
            "NodeModel": "2",
            "NodePTag": target_seqtag,
            "NodePropErr": False,
            "NodePx": format_coord(nx),
            "NodePy": format_coord(ny),
            "NodeSubType": "EnumWidget_Program_subflow",
            "NodeTag": node_tag,
            "NodeTitle": "子流程",
        },
    }


def compile_main_flow_to_seq(
    main_flow: Dict[str, Any],
    subflows: List[Dict[str, Any]],
    sf_seqtag_map: Dict[str, str],
    pro_dir: str = "",
    base_ts: Optional[str] = None,
    tag_counter: Optional[Tuple[str, List[int]]] = None,
) -> Dict[str, Any]:
    """将工作台 Main 主编排画布编译为原生 `Main.seq`（subflow 节点 NodePTag 精确绑定 Project.pro seqtag）。"""
    _ = pro_dir
    prefix, counter = tag_counter if tag_counter is not None else _make_tag_counter(base_ts)
    mf = main_flow if isinstance(main_flow, dict) else {"nodes": [], "edges": []}
    raw_nodes = [n for n in (mf.get("nodes") or []) if isinstance(n, dict)]
    raw_edges = lift_diamond_convergences(
        raw_nodes,
        prune_redundant_subflow_exception_edges(
            raw_nodes,
            [e for e in (mf.get("edges") or []) if isinstance(e, dict)],
        ),
    )

    sf_by_id: Dict[str, Dict[str, Any]] = {
        str(s.get("id") or ""): s for s in subflows if isinstance(s, dict) and s.get("id")
    }

    start_nodes = [
        n
        for n in raw_nodes
        if str(n.get("node_kind") or "").lower() == "start"
        or str(n.get("type") or "").lower() in VIRTUAL_ENTRY_TYPES
    ]
    begin_pos = start_nodes[0].get("pos") if start_nodes else {"x": 20, "y": 145}
    bx, by = _to_studio_coords(begin_pos, 20.0, 145.0)
    begin_tag = _next_tag(prefix, counter)
    begin_node = build_begin_node(begin_tag, px=bx, py=by)

    node_list: List[Dict[str, Any]] = []
    line_list: List[Dict[str, Any]] = []
    id_to_tag: Dict[str, str] = {}
    id_to_meta: Dict[str, Tuple[str, Dict[str, Any], float, float]] = {}
    start_ids: Set[str] = {str(n.get("id") or "start") for n in start_nodes} or {"start"}

    for idx, mn in enumerate(raw_nodes, start=1):
        nid = str(mn.get("id") or "")
        n_kind = str(mn.get("node_kind") or "").lower()
        ntype = str(mn.get("type") or "").lower()
        if n_kind == "start" or ntype in VIRTUAL_ENTRY_TYPES:
            if nid:
                start_ids.add(nid)
            continue

        nx, ny = _to_studio_coords(mn.get("pos"), 220.0 + idx * 280.0, 130.0)
        sid = str(mn.get("subflow_id") or "")

        if n_kind == "subflow" or (sid and sid in sf_by_id):
            sf_obj = sf_by_id.get(sid) or {"id": sid, "name": mn.get("title") or sid, "description": ""}
            target_seqtag = sf_seqtag_map.get(sid, "")
            node_tag = _next_tag(prefix, counter)
            compiled_sf_node = _build_main_subflow_call_node(
                sf=sf_obj,
                node_tag=node_tag,
                target_seqtag=target_seqtag,
                nx=nx,
                ny=ny,
            )
            node_list.append(compiled_sf_node)
            map_key = nid or sid
            id_to_tag[map_key] = node_tag
            id_to_meta[map_key] = ("subflow", {}, nx, ny)
            if sid:
                id_to_tag[sid] = node_tag
                id_to_meta[sid] = ("subflow", {}, nx, ny)
                id_to_tag.setdefault(f"m_{sid}", node_tag)
                id_to_meta.setdefault(f"m_{sid}", ("subflow", {}, nx, ny))
            sf_raw_name = str(sf_obj.get("name") or "").strip()
            if sf_raw_name:
                id_to_tag.setdefault(sf_raw_name, node_tag)
                id_to_meta.setdefault(sf_raw_name, ("subflow", {}, nx, ny))
            continue

        resolved_logic = _resolve_ir_type(mn.get("type"))
        if n_kind == "logic" or resolved_logic:
            ir_type = resolved_logic or "if"
            logic_ir = dict(mn)
            logic_ir["type"] = ir_type
            logic_ir["pos"] = {"x": nx, "y": ny}
            seq_idx = counter[0] + 1
            node_tag = _next_tag(prefix, counter)
            tvar_seed = f"tvar_{prefix}{seq_idx:07d}"
            node_list.append(build_isearch_node(logic_ir, node_tag=node_tag, tvar_seed=tvar_seed))
            map_key = nid or f"logic_{idx}"
            id_to_tag[map_key] = node_tag
            id_to_meta[map_key] = (ir_type, dict(mn.get("params") or {}), nx, ny)

    node_list.append(begin_node)

    has_start_edge = False
    inbound_ids: Set[str] = set()
    seen_line_keys: Set[Tuple[str, str, str, str]] = set()
    seq_counters: Dict[str, int] = {}
    try_main_with_out1: Set[str] = {
        id_to_tag[str(e.get("source") or e.get("source_subflow_id") or "")]
        for e in raw_edges
        if str(e.get("source") or e.get("source_subflow_id") or "") in id_to_tag
        and id_to_meta[str(e.get("source") or e.get("source_subflow_id") or "")][0] == "try"
        and str(e.get("kind") or "flow").strip().lower() == "flow"
        and str(e.get("source_pin") or "").strip() in ("EPin_Flow_Out1", "EPin_Sub_Out|1", "1", "true", "try", "normal")
    }

    for e in raw_edges:
        src = str(e.get("source") or e.get("source_subflow_id") or "")
        dst = str(e.get("target") or e.get("target_subflow_id") or "")
        e_kind = str(e.get("kind") or "flow")
        raw_src_pin = str(e.get("source_pin") or "EPin_Flow_Out")
        dst_pin = _normalize_studio_target_pin(str(e.get("target_pin") or "EPin_Flow_In"))

        if src in start_ids and dst in id_to_tag:
            has_start_edge = True
            d_type, d_params, dx, dy = id_to_meta[dst]
            sox, soy = _get_seq_pin_offset("start", "EPin_Flow_Out", {})
            dox, doy = _get_seq_pin_offset(d_type, dst_pin, d_params)
            lkey = (begin_tag, "EPin_Flow_Out", id_to_tag[dst], dst_pin)
            if lkey not in seen_line_keys:
                seen_line_keys.add(lkey)
                line_list.append(
                    _build_line_dict(
                        begin_tag,
                        "EPin_Flow_Out",
                        bx + sox,
                        by + soy,
                        id_to_tag[dst],
                        dst_pin,
                        dx + dox,
                        dy + doy,
                        _next_tag(prefix, counter),
                        line_type=0,
                    )
                )
            inbound_ids.add(dst)
            continue

        if src in id_to_tag and dst in id_to_tag and id_to_tag[src] != id_to_tag[dst]:
            s_type, s_params, sx, sy = id_to_meta[src]
            d_type, d_params, dx, dy = id_to_meta[dst]
            src_pin = _normalize_studio_source_pin(
                s_type,
                raw_src_pin,
                edge_kind=e_kind,
                seq_counters=seq_counters,
                src_key=id_to_tag[src],
                try_has_out1=(id_to_tag[src] in try_main_with_out1),
            )
            sox, soy = _get_seq_pin_offset(s_type, src_pin, s_params)
            dox, doy = _get_seq_pin_offset(d_type, dst_pin, d_params)
            lkey = (id_to_tag[src], src_pin, id_to_tag[dst], dst_pin)
            if lkey not in seen_line_keys:
                seen_line_keys.add(lkey)
                line_list.append(
                    _build_line_dict(
                        id_to_tag[src],
                        src_pin,
                        sx + sox,
                        sy + soy,
                        id_to_tag[dst],
                        dst_pin,
                        dx + dox,
                        dy + doy,
                        _next_tag(prefix, counter),
                        line_type=0,
                    )
                )
            inbound_ids.add(dst)

    if not has_start_edge and id_to_tag:
        first_key = next((k for k in id_to_tag if k not in inbound_ids), next(iter(id_to_tag)))
        d_type, d_params, dx, dy = id_to_meta[first_key]
        sox, soy = _get_seq_pin_offset("start", "EPin_Flow_Out", {})
        dox, doy = _get_seq_pin_offset(d_type, "EPin_Flow_In", d_params)
        line_list.insert(
            0,
            _build_line_dict(
                begin_tag,
                "EPin_Flow_Out",
                bx + sox,
                by + soy,
                id_to_tag[first_key],
                "EPin_Flow_In",
                dx + dox,
                dy + doy,
                _next_tag(prefix, counter),
                line_type=0,
            ),
        )

    return {
        "LineList": line_list,
        "NodeList": node_list,
        "SeqTag": "Main",
        "ViewCenterPx": format_coord(bx + 360.0),
        "ViewCenterPy": format_coord(by + 140.0),
        "ViewScaling": "0.85",
    }


def _render_config_ini(configs: List[Dict[str, Any]]) -> str:
    sections: Dict[str, List[Dict[str, Any]]] = {}
    cloud_vars: List[Dict[str, Any]] = []
    for c in configs or []:
        if not isinstance(c, dict):
            continue
        kind = str(c.get("kind") or "")
        if kind == "config_ini":
            sec = str(c.get("section") or "general").strip() or "general"
            sections.setdefault(sec, []).append(c)
        elif kind == "cloud_var":
            cloud_vars.append(c)

    lines: List[str] = [
        "# DCM RPA 项目配置文件（请按目标运行机环境核对路径与收件人白名单）",
    ]
    if cloud_vars:
        var_names = ", ".join(str(v.get("key_name") or "") for v in cloud_vars if v.get("key_name"))
        lines.append(f"# 云端资产变量（严禁明文落盘，请在 i-Search 控制台配置）: {var_names}")
    lines.append("")

    for sec, items in sections.items():
        lines.append(f"[{sec}]")
        for it in items:
            desc = str(it.get("description") or "").strip()
            if desc:
                lines.append(f"# {desc}")
            kname = str(it.get("key_name") or "").strip()
            dval = str(it.get("default_value") or "")
            if kname:
                lines.append(f"{kname} = {dval}")
        lines.append("")
    return "\n".join(lines)


def build_native_isearch_project_files(
    project: Dict[str, Any],
    subflows: List[Dict[str, Any]],
    configs: List[Dict[str, Any]],
    modules: List[Dict[str, Any]],
    ui_elements: Optional[List[Dict[str, Any]]] = None,
    base_ts: Optional[str] = None,
) -> Dict[str, bytes]:
    """生成完整、可直接用 i-Search Studio 2025.2.0.163 打开的原生工程相对路径 -> UTF-8 字节映射。"""
    _ = ui_elements
    prefix, counter = _make_tag_counter(base_ts)
    now_dt = datetime.now()
    now_slash = now_dt.strftime("%Y/%m/%d %H:%M:%S")

    raw_proj_name = str(project.get("name") or "RPA_Project").strip()
    safe_proj = _sanitize_project_dirname(raw_proj_name)
    pro_dir = str(project.get("pro_dir") or f"D:/RPA/Project/{safe_proj}").strip()
    proj_desc = str(project.get("description") or "").strip()

    pro_tag = _next_tag(prefix, counter)
    main_seqtag = _next_tag(prefix, counter)

    # 1. 为所有子流程分配纯英文 ASCII seq 名（防中文解压乱码）与唯一 seqtag
    used_seq_names: Set[str] = {"Main"}
    sf_ascii_names: Dict[str, str] = {}
    sf_seqtag_map: Dict[str, str] = {}
    sequence_list: List[Dict[str, Any]] = []

    for idx, sf in enumerate(subflows or [], start=1):
        sf_id = str(sf.get("id") or f"sf_{idx}")
        layer_code = str(sf.get("layer_code") or "02")
        base_name = normalize_subflow_name(str(sf.get("name") or f"subflow_{idx}"), layer_code)
        cand = base_name
        dup_idx = 2
        while cand in used_seq_names:
            cand = f"{base_name}_{dup_idx}"
            dup_idx += 1
        used_seq_names.add(cand)

        sf_seqtag = _next_tag(prefix, counter)
        sf_ascii_names[sf_id] = cand
        sf_seqtag_map[sf_id] = sf_seqtag

        sequence_list.append(
            {
                "sdc": str(sf.get("description") or "")[:300],
                "seq": cand,
                "seqptag": "",
                "seqret": "1",
                "seqtag": sf_seqtag,
                "spr": [],
                "spv": [],
            }
        )

    sequence_list.append(
        {
            "sdc": "",
            "seq": "Main",
            "seqptag": "",
            "seqret": "1",
            "seqtag": main_seqtag,
            "spr": [],
            "spv": [],
        }
    )

    # 2. 注册 Python 模块至 SeqPythonModuleList 与 codes/modules/<name>.py
    files: Dict[str, bytes] = {}
    seq_python_module_list: List[Dict[str, str]] = []
    seen_stems: Set[str] = set()

    for mod in modules or []:
        stem = _norm_module_stem(str(mod.get("filename") or ""))
        if not stem or stem == "__init__" or stem in seen_stems:
            continue
        seen_stems.add(stem)
        mod_tag = _next_tag(prefix, counter)
        seq_python_module_list.append(
            {
                "grouptag": "",
                "name": stem,
                "tag": mod_tag,
            }
        )
        files[f"codes/modules/{stem}.py"] = str(mod.get("code") or "").encode("utf-8")

    # 3. 编译 Main.seq 与全部子流程 .seq（共享全局 tag_counter，杜绝跨文件 NodeTag/NodePTag 碰撞）
    shared_counter: Tuple[str, List[int]] = (prefix, counter)
    main_flow = project.get("main_flow") if isinstance(project.get("main_flow"), dict) else {"nodes": [], "edges": []}
    main_seq_obj = compile_main_flow_to_seq(
        main_flow=main_flow,
        subflows=subflows or [],
        sf_seqtag_map=sf_seqtag_map,
        pro_dir=pro_dir,
        base_ts=base_ts,
        tag_counter=shared_counter,
    )
    files["Main.seq"] = json.dumps(main_seq_obj, indent=4, ensure_ascii=False).encode("utf-8")

    open_tabs: List[Dict[str, str]] = [
        {
            "current-tab": "true",
            "seq": "Main",
            "tag": main_seqtag,
            "title": "Main",
            "type": "bp",
        }
    ]
    for sf in subflows or []:
        sf_id = str(sf.get("id") or "")
        ascii_name = sf_ascii_names[sf_id]
        sf_seq_obj = compile_subflow_to_seq(
            subflow=sf,
            modules=modules,
            pro_dir=pro_dir,
            seq_tag_name=ascii_name,
            base_ts=base_ts,
            tag_counter=shared_counter,
        )
        files[f"{ascii_name}.seq"] = json.dumps(sf_seq_obj, indent=4, ensure_ascii=False).encode("utf-8")
        if len(open_tabs) < 4:
            open_tabs.append(
                {
                    "seq": ascii_name,
                    "tag": sf_seqtag_map[sf_id],
                    "title": ascii_name,
                    "type": "bp",
                }
            )

    # 4. Project.pro / Project.inf / Project.int
    cfg_fname = normalize_config_filename(raw_proj_name, str(project.get("config_filename") or ""))
    global_vars: List[Dict[str, Any]] = [
        {
            "vardef": "False",
            "vardefPwdShow": "",
            "vardesc": "是否调用控制平台数据开关（False=本地开发测试，True=从控制台下载配置与密码）",
            "varname": "use_console_data",
            "vartag": _next_tag(prefix, counter),
            "vartype": "EIT_ProVar_Var",
        },
        {
            "vardef": repr(f"{pro_dir.rstrip('/')}/conf/{cfg_fname}"),
            "vardefPwdShow": "",
            "vardesc": f"项目定制英文配置文件路径 ({cfg_fname})",
            "varname": "config_path",
            "vartag": _next_tag(prefix, counter),
            "vartype": "EIT_ProVar_Var",
        },
        {
            "vardef": "''",
            "vardefPwdShow": "",
            "vardesc": "全局错误信息",
            "varname": "err_message",
            "vartag": _next_tag(prefix, counter),
            "vartype": "EIT_ProVar_Var",
        },
    ]
    seen_gv: Set[str] = {"use_console_data", "config_path", "err_message"}
    for cfg in configs or []:
        if not isinstance(cfg, dict) or str(cfg.get("kind") or "") != "self_var":
            continue
        raw_kn = str(cfg.get("key_name") or "").strip()
        vname = raw_kn[5:].strip() if raw_kn.startswith("self.") else raw_kn
        if not vname or vname in seen_gv:
            continue
        seen_gv.add(vname)
        vtype = str(cfg.get("var_type") or "").lower()
        dval = str(cfg.get("default_value") or "").strip()
        if vtype == "object" or dval.lower() == "dict":
            vdef = "{}"
        elif vtype == "bool":
            vdef = "True" if dval.lower() == "true" else "False"
        else:
            vdef = repr(dval) if dval else "''"
        global_vars.append(
            {
                "vardef": vdef,
                "vardefPwdShow": "",
                "vardesc": str(cfg.get("description") or "")[:120],
                "varname": vname,
                "vartag": _next_tag(prefix, counter),
                "vartype": "EIT_ProVar_Var",
            }
        )

    project_pro = {
        "GlobalVar": global_vars,
        "OpenFlow": json.dumps(open_tabs, indent=4, ensure_ascii=False) + "\n",
        "ProInfo": {
            "CodeCustomCount": "0",
            "ProAbsolutePath": pro_dir,
            "ProChange": now_slash,
            "ProColorRef": "3",
            "ProCreate": now_slash,
            "ProDesc": proj_desc,
            "ProDocVersion": "1.0.0.1",
            "ProImports": "",
            "ProIsAdminRun": "0",
            "ProIsNewReturn": "1",
            "ProName": safe_proj,
            "ProStudio": STUDIO_VERSION,
            "ProTag": pro_tag,
            "ProTheme": "light",
            "ProUIADeepMatch": "1",
            "ProUserID": "",
            "ProUserName": "",
            "ProVersion": "1.0.0.1",
            "operatingSystem": 0,
            "releaseUserName": "",
        },
        "SeqGroupList": [],
        "SeqPythonModuleList": seq_python_module_list,
        "SeqTextFileList": [],
        "SequenceList": sequence_list,
    }
    files["Project.pro"] = json.dumps(project_pro, indent=4, ensure_ascii=False).encode("utf-8")

    project_inf = {
        "Cus": {
            "AppID": "",
            "EndData": "2126-12-31",
            "Price": "0.0",
            "ProClass": "",
            "ProDesc": proj_desc,
            "ProName": safe_proj,
            "ProVer": "1.0.0.1",
            "UserID": "",
        },
        "Dev": {
            "Developer": "",
            "IDEVer": "2025.2.0",
            "ProDesc": proj_desc,
            "ProEDType": "2",
            "ProName": safe_proj,
            "ProVer": "1.0.0.1",
            "RPath": "",
            "UserID": "",
        },
    }
    files["Project.inf"] = json.dumps(project_inf, indent=4, ensure_ascii=False).encode("utf-8")

    project_int = {
        "IDEVersion": STUDIO_VERSION,
        "Inputs": [],
    }
    files["Project.int"] = json.dumps(project_int, indent=4, ensure_ascii=False).encode("utf-8")

    # 5. 标准代码脚手架、Executable codes/Main.py 与 config.ini
    files["codes/GlobalFun.py"] = _GLOBAL_FUN_PY.encode("utf-8")
    files["codes/modules/__init__.py"] = _MODULES_INIT_PY.encode("utf-8")
    files["codes/modules/resources/elements.json"] = json.dumps(
        {"version": "2.0"}, indent=4, ensure_ascii=False
    ).encode("utf-8")
    files[f"conf/{cfg_fname}"] = _render_config_ini(configs).encode("utf-8")
    files["codes/Main.py"] = compile_project_to_main_py(
        project=project,
        subflows=subflows or [],
        configs=configs or [],
        modules=modules or [],
        sf_ascii_names=sf_ascii_names,
    ).encode("utf-8")

    return files


def _sanitize_python_ident(raw: str, fallback: str = "RpaFlowProject") -> str:
    clean = re.sub(r"[^A-Za-z0-9_]+", "_", str(raw or "").strip()).strip("_")
    if not clean or clean[0].isdigit():
        clean = f"P_{clean}" if clean else fallback
    return clean


def _indent_code_block(code_text: str, pad: str) -> List[str]:
    out: List[str] = []
    normalized = str(code_text or "").replace("\r\n", "\n").replace("\r", "\n")
    for ln in normalized.splitlines():
        if ln.strip():
            out.append(f"{pad}{ln}")
        else:
            out.append("")
    while out and not out[-1].strip():
        out.pop()
    return out


def _emit_flow_body_lines(
    flow_name: str,
    raw_nodes: List[Dict[str, Any]],
    raw_edges: List[Dict[str, Any]],
    sf_name_by_id: Dict[str, str],
    base_indent: str = "        ",
) -> List[str]:
    nodes_by_id: Dict[str, Dict[str, Any]] = {}
    start_ids: Set[str] = set()
    for n in raw_nodes:
        if not isinstance(n, dict):
            continue
        nid = str(n.get("id") or "").strip()
        if not nid:
            continue
        nodes_by_id[nid] = n
        if str(n.get("node_kind") or "").lower() == "start" or str(n.get("type") or "").lower() in VIRTUAL_ENTRY_TYPES:
            start_ids.add(nid)

    edges_by_src: Dict[str, List[Dict[str, Any]]] = {}
    inbound_targets: Set[str] = set()
    for e in raw_edges:
        if not isinstance(e, dict):
            continue
        src = str(e.get("source") or e.get("source_subflow_id") or "").strip()
        tgt = str(e.get("target") or e.get("target_subflow_id") or "").strip()
        if not src or not tgt or tgt not in nodes_by_id:
            continue
        edges_by_src.setdefault(src, []).append(e)
        if src not in start_ids:
            inbound_targets.add(tgt)

    entry_targets: List[str] = []
    for sid in sorted(start_ids):
        for e in edges_by_src.get(sid) or []:
            tgt = str(e.get("target") or e.get("target_subflow_id") or "").strip()
            if tgt and tgt not in start_ids and tgt not in entry_targets:
                entry_targets.append(tgt)
    if not entry_targets:
        for nid in nodes_by_id:
            if nid not in start_ids and nid not in inbound_targets:
                entry_targets.append(nid)
                break

    lines: List[str] = []

    def _next_for_pin(nid: str, accepted_pins: Tuple[str, ...], fallback_kind: str = "") -> List[str]:
        matched: List[str] = []
        for e in edges_by_src.get(nid) or []:
            spin = str(e.get("source_pin") or "EPin_Flow_Out").strip()
            ekind = str(e.get("kind") or "flow").strip().lower()
            tgt = str(e.get("target") or e.get("target_subflow_id") or "").strip()
            if not tgt or tgt in start_ids or tgt not in nodes_by_id:
                continue
            if spin in accepted_pins or (fallback_kind and ekind == fallback_kind):
                if tgt not in matched:
                    matched.append(tgt)
        return matched

    def _emit_chain(start_nid: str, pad: str, visited: Set[str], depth: int = 0) -> None:
        if depth > 80 or not start_nid or start_nid in start_ids:
            return
        cur_nid = start_nid
        while cur_nid and cur_nid in nodes_by_id and cur_nid not in start_ids:
            if cur_nid in visited:
                lines.append(f"{pad}# 跳过已遍历环路节点: {cur_nid}")
                break
            visited.add(cur_nid)
            node = nodes_by_id[cur_nid]
            n_kind = str(node.get("node_kind") or "").strip().lower()
            params = node.get("params") if isinstance(node.get("params"), dict) else {}
            title = str(node.get("title") or cur_nid)
            lines.append(
                f"{pad}print({repr(f'[DCM_STEP] Flow:{flow_name},Node:{cur_nid},Title:{title}')}, flush=True)"
            )

            sid_ref = str(node.get("subflow_id") or cur_nid)
            if n_kind == "subflow" or (not n_kind and node.get("subflow_id")):
                target_fn = sf_name_by_id.get(sid_ref) or _sanitize_python_ident(sid_ref, "subflow_step")
                lines.append(f"{pad}self.{target_fn}()")
                nexts = _next_for_pin(cur_nid, ("EPin_Flow_Out", ""), fallback_kind="flow")
                cur_nid = nexts[0] if nexts else ""
                continue

            ir_type = _resolve_ir_type(node.get("type"))
            if ir_type in ("code", "module_call"):
                code_text = str(params.get("code") or "")
                if not code_text.strip() and ir_type == "module_call":
                    code_text = _build_default_module_call_code(params)
                block = _indent_code_block(code_text, pad)
                if block:
                    lines.extend(block)
                else:
                    lines.append(f"{pad}pass")
                nexts = _next_for_pin(cur_nid, ("EPin_Flow_Out", ""), fallback_kind="flow")
                cur_nid = nexts[0] if nexts else ""
                continue

            if ir_type == "log":
                outs = _normalize_log_outputs(params)
                for it in outs:
                    lines.append(f"{pad}rpa_str.iprints({it['value']})")
                nexts = _next_for_pin(cur_nid, ("EPin_Flow_Out", ""), fallback_kind="flow")
                cur_nid = nexts[0] if nexts else ""
                continue

            if ir_type == "wait":
                raw_wait = params.get("wait_time")
                if raw_wait is None:
                    raw_wait = params.get("seconds")
                wait_expr = str(raw_wait if raw_wait is not None else "1").strip() or "1"
                try:
                    float(wait_expr)
                    sleep_arg = wait_expr
                except Exception:
                    sleep_arg = f"float({wait_expr})"
                lines.append(f"{pad}rpa_time.sleep({sleep_arg})")
                out_v = extract_ret_var(params)
                if out_v and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", out_v):
                    lines.append(f"{pad}{out_v} = True")
                nexts = _next_for_pin(cur_nid, ("EPin_Flow_Out", ""), fallback_kind="flow")
                cur_nid = nexts[0] if nexts else ""
                continue

            if ir_type == "raise":
                raise_expr = ensure_python_expr_or_literal(
                    str(params.get("raise_content") or params.get("message") or "流程异常中断")
                )
                lines.append(f"{pad}raise RuntimeError({raise_expr})")
                break

            if ir_type == "break":
                lines.append(f"{pad}break")
                break

            if ir_type == "continue":
                lines.append(f"{pad}continue")
                break

            if ir_type == "set_val":
                val_expr = str(params.get("value") if params.get("value") is not None else "None").strip() or "None"
                out_v = extract_ret_var(params)
                if out_v and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", out_v):
                    lines.append(f"{pad}{out_v} = {val_expr}")
                else:
                    lines.append(f"{pad}_ = {val_expr}")
                nexts = _next_for_pin(cur_nid, ("EPin_Flow_Out", ""), fallback_kind="flow")
                cur_nid = nexts[0] if nexts else ""
                continue

            if ir_type == "get_screen_lock":
                out_v = extract_ret_var(params) or "is_screen_locked"
                if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", out_v):
                    lines.append(f"{pad}{out_v} = _check_screen_locked()")
                nexts = _next_for_pin(cur_nid, ("EPin_Flow_Out", ""), fallback_kind="flow")
                cur_nid = nexts[0] if nexts else ""
                continue

            if ir_type == "cloud_get_var":
                var_name = str(params.get("var_name") or "").strip()
                out_v = extract_ret_var(params) or "cloud_var_value"
                if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", out_v):
                    lines.append(f"{pad}{out_v} = os.environ.get({repr(var_name)}, '')")
                nexts = _next_for_pin(cur_nid, ("EPin_Flow_Out", ""), fallback_kind="flow")
                cur_nid = nexts[0] if nexts else ""
                continue

            if ir_type == "cloud_download_file":
                fname_p = str(params.get("file_name") or params.get("path") or "config.ini").strip()
                out_v = extract_ret_var(params) or "downloaded_cfg_path"
                if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", out_v):
                    lines.append(f"{pad}{out_v} = os.path.join(_PROJECT_ROOT, 'conf', os.path.basename({repr(fname_p)}))")
                nexts = _next_for_pin(cur_nid, ("EPin_Flow_Out", ""), fallback_kind="flow")
                cur_nid = nexts[0] if nexts else ""
                continue

            if ir_type == "if":
                conds = _normalize_conditions(params)
                c1_expr = str(conds[0].get("value") or "True").strip() or "True"
                lines.append(f"{pad}if bool({c1_expr}):")
                t_targets = _next_for_pin(cur_nid, ("EPin_Sub_Out|1", "EPin_Flow_Out1", "EPin_Sub_Out1", "true"))
                before_cnt = len(lines)
                for tt in t_targets:
                    _emit_chain(tt, pad + "    ", set(visited), depth + 1)
                if len(lines) == before_cnt:
                    lines.append(f"{pad}    pass")

                for idx_c in range(1, len(conds)):
                    ck_expr = str(conds[idx_c].get("value") or "False").strip() or "False"
                    lines.append(f"{pad}elif bool({ck_expr}):")
                    ek_targets = _next_for_pin(cur_nid, (f"EPin_Sub_Out|{idx_c + 2}",))
                    b_cnt = len(lines)
                    for et in ek_targets:
                        _emit_chain(et, pad + "    ", set(visited), depth + 1)
                    if len(lines) == b_cnt:
                        lines.append(f"{pad}    pass")

                f_targets = _next_for_pin(cur_nid, ("EPin_Sub_Out|2", "EPin_Flow_Out2", "EPin_Sub_Out2", "false"))
                if f_targets:
                    lines.append(f"{pad}else:")
                    fb_cnt = len(lines)
                    for ft in f_targets:
                        _emit_chain(ft, pad + "    ", set(visited), depth + 1)
                    if len(lines) == fb_cnt:
                        lines.append(f"{pad}    pass")

                nexts = _next_for_pin(cur_nid, ("EPin_Flow_Out",))
                cur_nid = nexts[0] if nexts else ""
                continue

            if ir_type == "try":
                lines.append(f"{pad}try:")
                try_targets = _next_for_pin(cur_nid, ("EPin_Flow_Out1", "EPin_Sub_Out|1"))
                if not try_targets:
                    try_targets = _next_for_pin(cur_nid, ("EPin_Flow_Out",), fallback_kind="flow")
                t_cnt = len(lines)
                for tt in try_targets:
                    _emit_chain(tt, pad + "    ", set(visited), depth + 1)
                if len(lines) == t_cnt:
                    lines.append(f"{pad}    pass")

                lines.append(f"{pad}except Exception as e:")
                lines.append(f"{pad}    self.error_msg = str(e)")
                exc_targets = _next_for_pin(cur_nid, ("EPin_Flow_Out2", "EPin_Sub_Out|2"), fallback_kind="exception")
                if exc_targets:
                    e_cnt = len(lines)
                    for et in exc_targets:
                        _emit_chain(et, pad + "    ", set(visited), depth + 1)
                    if len(lines) == e_cnt:
                        lines.append(f"{pad}    raise")
                else:
                    lines.append(f"{pad}    raise")

                fin_targets = _next_for_pin(cur_nid, ("EPin_Flow_Out3", "EPin_Sub_Out|3"))
                if fin_targets:
                    lines.append(f"{pad}finally:")
                    fn_cnt = len(lines)
                    for ft in fin_targets:
                        _emit_chain(ft, pad + "    ", set(visited), depth + 1)
                    if len(lines) == fn_cnt:
                        lines.append(f"{pad}    pass")

                nexts = _next_for_pin(cur_nid, ("EPin_Flow_Out",))
                cur_nid = nexts[0] if nexts else ""
                continue

            if ir_type == "for":
                arr_expr = str(params.get("array_item") or "range(1, 4, 1)").strip() or "range(1, 4, 1)"
                item_var = str(params.get("item") or "item").strip() or "item"
                if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", item_var):
                    item_var = "item"
                lines.append(f"{pad}for {item_var} in {arr_expr}:")
                body_targets = _next_for_pin(cur_nid, ("EPin_Sub_Out1", "EPin_Sub_Out|1"))
                b_cnt = len(lines)
                for bt in body_targets:
                    _emit_chain(bt, pad + "    ", set(visited), depth + 1)
                if len(lines) == b_cnt:
                    lines.append(f"{pad}    pass")
                nexts = _next_for_pin(cur_nid, ("EPin_Sub_Out2", "EPin_Sub_Out|2", "EPin_Flow_Out"))
                cur_nid = nexts[0] if nexts else ""
                continue

            if ir_type == "while":
                cond_expr = str(params.get("condition") or "False").strip() or "False"
                lines.append(f"{pad}_while_guard_{cur_nid} = 0")
                lines.append(f"{pad}while bool({cond_expr}) and _while_guard_{cur_nid} < 1000:")
                lines.append(f"{pad}    _while_guard_{cur_nid} += 1")
                body_targets = _next_for_pin(cur_nid, ("EPin_Sub_Out1", "EPin_Sub_Out|1"))
                b_cnt = len(lines)
                for bt in body_targets:
                    _emit_chain(bt, pad + "    ", set(visited), depth + 1)
                if len(lines) == b_cnt:
                    lines.append(f"{pad}    pass")
                nexts = _next_for_pin(cur_nid, ("EPin_Sub_Out2", "EPin_Sub_Out|2", "EPin_Flow_Out"))
                cur_nid = nexts[0] if nexts else ""
                continue

            if ir_type == "sequence":
                seq_edges = [
                    e
                    for e in (edges_by_src.get(cur_nid) or [])
                    if str(e.get("target") or e.get("target_subflow_id") or "").strip() in nodes_by_id
                ]

                def _seq_rank(edge_obj: Dict[str, Any]) -> int:
                    sp = str(edge_obj.get("source_pin") or "")
                    if "|" in sp:
                        try:
                            return int(sp.split("|", 1)[1])
                        except Exception:
                            return 999
                    return 999

                seq_edges.sort(key=_seq_rank)
                for se in seq_edges:
                    stgt = str(se.get("target") or se.get("target_subflow_id") or "").strip()
                    _emit_chain(stgt, pad, set(visited), depth + 1)
                break

            # UI 占位或未实现无头动作的安全占位
            lines.append(f"{pad}print({repr(f'[DCM_NODE] 跳过或占位节点 {ir_type or cur_nid}: {title}')}, flush=True)")
            out_v = extract_ret_var(params)
            if out_v and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", out_v):
                lines.append(f"{pad}{out_v} = ''")
            nexts = _next_for_pin(cur_nid, ("EPin_Flow_Out", ""), fallback_kind="flow")
            cur_nid = nexts[0] if nexts else ""

    for ent in entry_targets:
        _emit_chain(ent, base_indent, set(), 0)

    if not any(ln.strip() and not ln.strip().startswith("#") for ln in lines):
        lines.append(f"{base_indent}pass")
    return lines


def compile_project_to_main_py(
    project: Dict[str, Any],
    subflows: List[Dict[str, Any]],
    configs: List[Dict[str, Any]],
    modules: Optional[List[Dict[str, Any]]] = None,
    sf_ascii_names: Optional[Dict[str, str]] = None,
) -> str:
    """将工作台 Main + 全量子流程 Flow IR 确定性编译为可独立无头运行的 `codes/Main.py`（Python 3.8）。"""
    _ = modules
    proj_name = str(project.get("name") or "RpaFlowProject")
    cls_name = _sanitize_python_ident(proj_name, "RpaFlowProject")

    name_map: Dict[str, str] = {}
    used_names: Set[str] = {"Main"}
    for idx, sf in enumerate(subflows or [], start=1):
        sf_id = str(sf.get("id") or f"sf_{idx}")
        if sf_ascii_names and sf_id in sf_ascii_names:
            cand = _sanitize_python_ident(sf_ascii_names[sf_id], f"sf_{idx}")
        else:
            cand = _sanitize_python_ident(
                normalize_subflow_name(str(sf.get("name") or f"sf_{idx}"), str(sf.get("layer_code") or "02")),
                f"sf_{idx}",
            )
        base_c = cand
        dup = 2
        while cand in used_names:
            cand = f"{base_c}_{dup}"
            dup += 1
        used_names.add(cand)
        name_map[sf_id] = cand

    cfg_fname = normalize_config_filename(proj_name, str(project.get("config_filename") or ""))
    self_var_inits: List[str] = [
        f'        self.config_path = os.path.join(_PROJECT_ROOT, "conf", "{cfg_fname}")',
        '        self.error_msg = ""',
        '        self.use_console_data = False',
    ]
    seen_self_attrs: Set[str] = {"config_path", "error_msg", "use_console_data"}
    for cfg in configs or []:
        if not isinstance(cfg, dict) or str(cfg.get("kind") or "") != "self_var":
            continue
        kname = str(cfg.get("key_name") or "").strip()
        if kname.startswith("self."):
            attr = kname[5:].strip()
        else:
            attr = kname
        if not attr or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", attr) or attr in seen_self_attrs:
            continue
        seen_self_attrs.add(attr)
        vtype = str(cfg.get("var_type") or "").lower()
        dval = str(cfg.get("default_value") or "").strip()
        if vtype == "object" or dval.lower() == "dict":
            init_expr = "{}"
        elif vtype == "bool":
            init_expr = "True" if dval.lower() == "true" else "False"
        else:
            init_expr = "None"
        self_var_inits.append(f"        self.{attr} = {init_expr}")

    header_lines: List[str] = [
        "# coding=utf-8",
        f"# 自动编译自 DCM RPA 工作台项目: {proj_name}",
        "import argparse",
        "import ctypes",
        "import importlib",
        "import os",
        "import sys",
        "import time",
        "import traceback",
        "",
        "_CODES_DIR = os.path.dirname(os.path.abspath(__file__))",
        "_PROJECT_ROOT = os.path.dirname(_CODES_DIR)",
        "if _CODES_DIR not in sys.path:",
        "    sys.path.insert(0, _CODES_DIR)",
        "",
        "try:",
        "    import ubpa.itools.rpa_str as rpa_str",
        "    import ubpa.itools.rpa_time as rpa_time",
        "except Exception:",
        "    class _FallbackRpaStr:",
        "        @staticmethod",
        "        def iprints(*args, **kwargs):",
        "            _ = kwargs",
        "            print(*args, flush=True)",
        "    class _FallbackRpaTime:",
        "        @staticmethod",
        "        def sleep(sec):",
        "            time.sleep(float(sec or 0))",
        "    rpa_str = _FallbackRpaStr()",
        "    rpa_time = _FallbackRpaTime()",
        "",
        "def _check_screen_locked():",
        "    if sys.platform != 'win32':",
        "        return 0",
        "    try:",
        "        hdesk = ctypes.windll.user32.OpenInputDesktop(0, False, 0x0001)",
        "        if not hdesk:",
        "            return 1",
        "        ctypes.windll.user32.CloseDesktop(hdesk)",
        "        return 0",
        "    except Exception:",
        "        return 0",
        "",
        f"class {cls_name}:",
        "    def __init__(self, **kwargs):",
        "        _ = kwargs",
        *self_var_inits,
        "",
    ]

    method_lines: List[str] = []
    for sf in subflows or []:
        sf_id = str(sf.get("id") or "")
        fn_name = name_map.get(sf_id, "subflow_step")
        desc = str(sf.get("description") or "").replace('"""', "'''")
        ir = sf.get("flow_ir") if isinstance(sf.get("flow_ir"), dict) else {}
        sf_nodes = [n for n in (ir.get("nodes") or []) if isinstance(n, dict)]
        sf_edges = [e for e in (ir.get("edges") or []) if isinstance(e, dict)]
        method_lines.append(f"    def {fn_name}(self):")
        if desc:
            method_lines.append(f'        """{desc}"""')
        method_lines.extend(
            _emit_flow_body_lines(fn_name, sf_nodes, sf_edges, name_map, base_indent="        ")
        )
        method_lines.append("")

    mf = project.get("main_flow") if isinstance(project.get("main_flow"), dict) else {"nodes": [], "edges": []}
    mf_nodes = [n for n in (mf.get("nodes") or []) if isinstance(n, dict)]
    mf_edges = prune_redundant_subflow_exception_edges(
        mf_nodes,
        [e for e in (mf.get("edges") or []) if isinstance(e, dict)],
    )
    method_lines.append("    def Main(self):")
    method_lines.extend(
        _emit_flow_body_lines("Main", mf_nodes, mf_edges, name_map, base_indent="        ")
    )
    method_lines.append("")

    footer_lines: List[str] = [
        'if __name__ == "__main__":',
        "    if os.path.isdir(_PROJECT_ROOT):",
        "        os.chdir(_PROJECT_ROOT)",
        '    parser = argparse.ArgumentParser(description="DCM RPA Headless Runner")',
        '    parser.add_argument("--flow", default="Main", help="执行入口方法名（Main 或子流程名）")',
        '    parser.add_argument("-p", "--proc", default="", help="兼容艺赛旗运行参数")',
        '    parser.add_argument("-r", "--robot", default="")',
        '    parser.add_argument("-j", "--job", default="")',
        "    args, _unknown = parser.parse_known_args()",
        f"    _runner = {cls_name}()",
        '    _target_fn = (args.flow or "Main").strip()',
        "    if not hasattr(_runner, _target_fn):",
        '        print(f"[DCM_ERROR] 未找到流程入口方法: {_target_fn}", file=sys.stderr, flush=True)',
        "        sys.exit(2)",
        "    try:",
        "        getattr(_runner, _target_fn)()",
        "    except Exception as _exc:",
        "        traceback.print_exc()",
        "        sys.exit(1)",
        "",
    ]

    compiled_src = "\n".join(header_lines + method_lines + footer_lines)
    # 若某自定义代码块自身语法错误，仅记录语法校验兜底（保证整个文件结构可用）
    try:
        ast.parse(compiled_src, feature_version=(3, 8))
    except SyntaxError:
        pass
    return compiled_src


def _check_node_py38_syntax(
    node: Dict[str, Any],
    flow_label: str,
    issues: List[Dict[str, str]],
) -> None:
    """对画布单个节点的内嵌 Python 代码、条件表达式、循环/变量赋值做 Python 3.8 AST 校验。"""
    nid = str(node.get("id") or "")
    ir_type = str(node.get("type") or "").strip().lower()
    if ir_type == "start" or str(node.get("node_kind") or "").lower() == "subflow":
        return
    title = str(node.get("title") or nid or ir_type)
    loc = f"{flow_label}.{title}({nid})" if nid else f"{flow_label}.{title}"
    params = node.get("params") if isinstance(node.get("params"), dict) else {}

    def _check_py39_features(tree: ast.AST, ctx_label: str) -> None:
        for sub in ast.walk(tree):
            if isinstance(sub, ast.Subscript) and isinstance(sub.value, ast.Name):
                if sub.value.id in ("list", "dict", "set", "tuple"):
                    issues.append(
                        {
                            "severity": "error",
                            "rule": "precompile_py38_syntax",
                            "location": ctx_label,
                            "message": f"第 {getattr(sub, 'lineno', 1)} 行使用了 Python 3.9+ 内置泛型 `{sub.value.id}[...]`，客户机 Python 3.8 无法运行",
                        }
                    )
                    return

    if ir_type in ("code", "module_call"):
        code_src = str(params.get("code") or "").strip()
        if not code_src and ir_type == "module_call":
            mod_name = _norm_module_stem(str(params.get("module_name") or ""))
            if mod_name:
                code_src = _build_default_module_call_code(params)
        if code_src:
            try:
                tree = ast.parse(code_src, filename=loc, feature_version=(3, 8))
                _check_py39_features(tree, loc)
            except SyntaxError as exc:
                issues.append(
                    {
                        "severity": "error",
                        "rule": "precompile_node_syntax",
                        "location": loc,
                        "message": f"节点 Python 代码语法错误 (L{exc.lineno or 1}): {exc.msg}",
                    }
                )
    elif ir_type == "if":
        conds = _normalize_conditions(params)
        for idx, c in enumerate(conds, start=1):
            expr = str((c or {}).get("value") or "").strip()
            if not expr:
                continue
            try:
                ast.parse(f"bool({expr})", mode="eval", feature_version=(3, 8))
            except SyntaxError as exc:
                issues.append(
                    {
                        "severity": "error",
                        "rule": "precompile_expr_syntax",
                        "location": loc,
                        "message": f"IF 条件 #{idx} `{expr}` 不是合法 Python 3.8 表达式: {exc.msg}",
                    }
                )
    elif ir_type == "while":
        expr = str(params.get("condition") or "").strip()
        if expr:
            try:
                ast.parse(f"bool({expr})", mode="eval", feature_version=(3, 8))
            except SyntaxError as exc:
                issues.append(
                    {
                        "severity": "error",
                        "rule": "precompile_expr_syntax",
                        "location": loc,
                        "message": f"While 条件 `{expr}` 不是合法 Python 3.8 表达式: {exc.msg}",
                    }
                )
    elif ir_type == "for":
        arr_expr = str(params.get("array_item") or "").strip()
        item_var = str(params.get("item") or "item").strip()
        if item_var and not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", item_var):
            issues.append(
                {
                    "severity": "error",
                    "rule": "precompile_expr_syntax",
                    "location": loc,
                    "message": f"For 循环变量名 `{item_var}` 不是合法 Python 标识符",
                }
            )
        if arr_expr:
            try:
                ast.parse(arr_expr, mode="eval", feature_version=(3, 8))
            except SyntaxError as exc:
                issues.append(
                    {
                        "severity": "error",
                        "rule": "precompile_expr_syntax",
                        "location": loc,
                        "message": f"For 遍历对象 `{arr_expr}` 不是合法 Python 3.8 表达式: {exc.msg}",
                    }
                )
    elif ir_type == "log":
        for idx, item in enumerate(_normalize_log_outputs(params), start=1):
            raw_v = str((item or {}).get("value") or "").strip()
            if not raw_v:
                continue
            expr = ensure_python_expr_or_literal(raw_v)
            try:
                ast.parse(expr, mode="eval", feature_version=(3, 8))
            except SyntaxError as exc:
                issues.append(
                    {
                        "severity": "error",
                        "rule": "precompile_expr_syntax",
                        "location": loc,
                        "message": f"日志输出 #{idx} 表达式语法错误: {exc.msg}",
                    }
                )
    elif ir_type == "var_set":
        vname = str(params.get("var_name") or "").strip()
        vval = str(params.get("var_value") or "").strip()
        if vname and not re.fullmatch(r"(?:self\.)?[A-Za-z_][A-Za-z0-9_]*", vname):
            issues.append(
                {
                    "severity": "error",
                    "rule": "precompile_expr_syntax",
                    "location": loc,
                    "message": f"赋值变量名 `{vname}` 不是合法 Python 标识符",
                }
            )
        if vval:
            try:
                ast.parse(vval, mode="eval", feature_version=(3, 8))
            except SyntaxError as exc:
                issues.append(
                    {
                        "severity": "error",
                        "rule": "precompile_expr_syntax",
                        "location": loc,
                        "message": f"赋值表达式 `{vval}` 语法错误: {exc.msg}",
                    }
                )


def _locate_compiled_line_owner(compiled_lines: List[str], err_lineno: int) -> str:
    """根据编译后 codes/Main.py 的报错行号向上回溯最近的 [DCM_STEP] 或 def 方法名。"""
    if err_lineno <= 0 or not compiled_lines:
        return "codes/Main.py"
    idx = min(len(compiled_lines) - 1, max(0, err_lineno - 1))
    step_re = re.compile(r"\[DCM_STEP\]\s*Flow:([^,\s'\"]+),\s*Node:([^,\s'\"]+),\s*Title:([^'\"]+)")
    def_re = re.compile(r"^\s*def\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(self")
    for cur in range(idx, max(-1, idx - 60), -1):
        line = compiled_lines[cur]
        m_step = step_re.search(line)
        if m_step:
            return f"{m_step.group(1)}.{m_step.group(3).strip()}({m_step.group(2)})"
        m_def = def_re.match(line)
        if m_def:
            return f"codes/Main.py:{m_def.group(1)}()"
    return f"codes/Main.py:L{err_lineno}"


def precompile_and_validate_project(
    project: Dict[str, Any],
    subflows: List[Dict[str, Any]],
    configs: List[Dict[str, Any]],
    modules: List[Dict[str, Any]],
    ui_elements: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """画布渲染/落库后确定性预编译：校验全量节点表达式、原生工程打包与 codes/Main.py Python 3.8 AST 合法性。"""
    issues: List[Dict[str, str]] = []

    # 1. 节点级表达式与内嵌代码 Python 3.8 校验
    mf = project.get("main_flow") if isinstance(project.get("main_flow"), dict) else {}
    for mn in mf.get("nodes") or []:
        if isinstance(mn, dict):
            _check_node_py38_syntax(mn, "Main", issues)

    for sf in subflows or []:
        if not isinstance(sf, dict):
            continue
        sf_name = str(sf.get("name") or sf.get("id") or "subflow")
        ir = sf.get("flow_ir") if isinstance(sf.get("flow_ir"), dict) else {}
        for sn in ir.get("nodes") or []:
            if isinstance(sn, dict):
                _check_node_py38_syntax(sn, sf_name, issues)

    # 2. 尝试完整原生工程文件编译（.seq / Project.pro / conf）
    try:
        build_native_isearch_project_files(
            project=project,
            subflows=subflows,
            configs=configs,
            modules=modules,
            ui_elements=ui_elements,
        )
    except Exception as exc:
        issues.append(
            {
                "severity": "error",
                "rule": "precompile_seq_error",
                "location": "原生工程编译器",
                "message": f"艺赛旗原生 .seq/.pro 编译失败: {exc}",
            }
        )

    # 3. 编译生成 codes/Main.py 并做严格 Python 3.8 AST 校验
    compiled_src = ""
    try:
        compiled_src = compile_project_to_main_py(
            project=project,
            subflows=subflows,
            configs=configs,
            modules=modules,
        )
        ast.parse(compiled_src, filename="codes/Main.py", feature_version=(3, 8))
    except SyntaxError as exc:
        err_ln = int(exc.lineno or 1)
        lines = compiled_src.splitlines()
        owner_loc = _locate_compiled_line_owner(lines, err_ln)
        ctx_start = max(0, err_ln - 3)
        ctx_end = min(len(lines), err_ln + 2)
        snippet = " | ".join(
            f"L{i + 1}: {lines[i].strip()}" for i in range(ctx_start, ctx_end)
        )
        issues.append(
            {
                "severity": "error",
                "rule": "precompile_main_py_syntax",
                "location": owner_loc,
                "message": (
                    f"预编译 codes/Main.py 第 {err_ln} 行存在 Python 3.8 语法错误: {exc.msg}"
                    + (f"（附近代码: {snippet[:240]}）" if snippet else "")
                ),
            }
        )
    except Exception as exc:
        issues.append(
            {
                "severity": "error",
                "rule": "precompile_main_py_error",
                "location": "codes/Main.py",
                "message": f"预编译 codes/Main.py 失败: {exc}",
            }
        )

    error_count = sum(1 for it in issues if it.get("severity") == "error")
    warning_count = sum(1 for it in issues if it.get("severity") == "warning")
    return {
        "passed": error_count == 0,
        "error_count": error_count,
        "warning_count": warning_count,
        "issues": issues,
        "compiled_lines": len(compiled_src.splitlines()) if compiled_src else 0,
    }


def build_native_isearch_project_zip_bytes(
    project: Dict[str, Any],
    subflows: List[Dict[str, Any]],
    configs: List[Dict[str, Any]],
    modules: List[Dict[str, Any]],
    ui_elements: Optional[List[Dict[str, Any]]] = None,
    base_ts: Optional[str] = None,
) -> Tuple[bytes, str]:
    """将原生艺赛旗工程文件打包为 ZIP（解压后根目录即 `<SafeProjName>/Project.pro`）。"""
    safe_proj = _sanitize_project_dirname(str(project.get("name") or "RPA_Project"))
    file_map = build_native_isearch_project_files(
        project=project,
        subflows=subflows,
        configs=configs,
        modules=modules,
        ui_elements=ui_elements,
        base_ts=base_ts,
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel_path, content in file_map.items():
            zf.writestr(f"{safe_proj}/{rel_path}", content)
    return buf.getvalue(), safe_proj
