# -*- coding: utf-8 -*-
"""艺赛旗（i-Search Studio 2025.2.0.163）原生工程读写与导出引擎（Python 3.8 兼容，纯标准库）。

严格对标实机验证样本 `Net_down-1.0.0.30` 目录结构：
- `Project.pro` / `Project.inf` / `Project.int`
- `Main.seq` + `<subflow_ascii>.seq`（含真实 `EnumWidget_Begin` 开始节点与连线）
- `codes/GlobalFun.py` + `codes/modules/__init__.py` + `codes/modules/*.py` + `codes/modules/resources/elements.json`
- `conf/config.ini`
"""

from datetime import datetime
import io
import json
from typing import Any, Dict, List, Optional, Set, Tuple
import zipfile

from app.rpa.component_registry import (
    COMPONENT_SPECS,
    VIRTUAL_ENTRY_TYPES,
    build_isearch_node,
    format_coord,
    get_pin_offset,
    make_ep_gen,
)
from app.rpa.flow_patcher import prune_redundant_subflow_exception_edges
from app.rpa.skeleton import normalize_subflow_name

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
) -> str:
    pin = str(raw_pin or "").strip()
    kind = str(edge_kind or "flow").strip().lower()
    st = str(s_type or "").strip().lower()

    if st == "try":
        if pin in ("EPin_Flow_Out1", "EPin_Flow_Out2", "EPin_Flow_Out3"):
            return pin
        if pin in ("EPin_Sub_Out|1", "1", "true", "try", "normal"):
            return "EPin_Flow_Out1"
        if pin in ("EPin_Sub_Out|2", "2", "false", "catch", "exception"):
            return "EPin_Flow_Out2"
        if pin in ("EPin_Sub_Out|3", "3", "finally"):
            return "EPin_Flow_Out3"
        return "EPin_Flow_Out2" if kind == "exception" else "EPin_Flow_Out1"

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
    raw_edges = [e for e in (ir.get("edges") or []) if isinstance(e, dict)]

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
    raw_edges = prune_redundant_subflow_exception_edges(
        raw_nodes,
        [e for e in (mf.get("edges") or []) if isinstance(e, dict)],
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
    project_pro = {
        "GlobalVar": [],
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

    # 5. 标准代码脚手架与 config.ini
    files["codes/GlobalFun.py"] = _GLOBAL_FUN_PY.encode("utf-8")
    files["codes/modules/__init__.py"] = _MODULES_INIT_PY.encode("utf-8")
    files["codes/modules/resources/elements.json"] = json.dumps(
        {"version": "2.0"}, indent=4, ensure_ascii=False
    ).encode("utf-8")
    files["conf/config.ini"] = _render_config_ini(configs).encode("utf-8")

    return files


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
