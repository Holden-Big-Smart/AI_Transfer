# -*- coding: utf-8 -*-
"""原地增量 JSON 修改引擎（防 AI 局部输出覆盖/冲乱原画布，防重复创建子流程，Python 3.8 兼容）。"""

import copy
from typing import Any, Dict, List, Optional, Set, Tuple

from app.rpa.skeleton import (
    build_default_main_flow,
    ensure_subflow_start_node,
    normalize_subflow_name,
)


def match_existing_subflow_id(
    raw_name: str,
    layer_code: str,
    existing_subflows: List[Dict[str, Any]],
    explicit_id: str = "",
) -> Optional[str]:
    """按 ID、精确名、小写名与规范化名精准匹配已有子流程，杜绝重复插入同名子流程。"""
    clean_eid = (explicit_id or "").strip()
    by_id: Dict[str, str] = {}
    by_exact: Dict[str, str] = {}
    by_lower: Dict[str, str] = {}
    by_norm: Dict[str, str] = {}
    by_bare: Dict[str, str] = {}

    for sf in existing_subflows or []:
        if not isinstance(sf, dict):
            continue
        sid = str(sf.get("id") or "").strip()
        sname = str(sf.get("name") or "").strip()
        slayer = str(sf.get("layer_code") or "02").strip()
        if not sid:
            continue
        by_id[sid] = sid
        if sname:
            by_exact[sname] = sid
            by_lower[sname.lower()] = sid
            snorm = normalize_subflow_name(sname, slayer).lower()
            by_norm[snorm] = sid
            bare = sname[3:] if sname.lower().startswith("sf_") else sname
            by_bare[bare.lower()] = sid

    if clean_eid and clean_eid in by_id:
        return by_id[clean_eid]

    clean_name = (raw_name or "").strip()
    if not clean_name:
        return None
    if clean_name in by_exact:
        return by_exact[clean_name]
    low = clean_name.lower()
    if low in by_lower:
        return by_lower[low]
    cand_norm = normalize_subflow_name(clean_name, layer_code or "02").lower()
    if cand_norm in by_norm:
        return by_norm[cand_norm]
    cand_bare = clean_name[3:] if low.startswith("sf_") else clean_name
    if cand_bare.lower() in by_bare:
        return by_bare[cand_bare.lower()]
    return None


def _edge_key(edge: Dict[str, Any]) -> Tuple[str, str, str, str]:
    src = str(edge.get("source") or edge.get("source_subflow_id") or "")
    tgt = str(edge.get("target") or edge.get("target_subflow_id") or "")
    spin = str(edge.get("source_pin") or "EPin_Flow_Out")
    tpin = str(edge.get("target_pin") or "EPin_Flow_In")
    return (src, tgt, spin, tpin)


def _dedup_edges(edges: List[Dict[str, Any]], valid_ids: Set[str]) -> List[Dict[str, Any]]:
    seen: Set[Tuple[str, str, str, str]] = set()
    used_ids: Set[str] = set()
    cleaned: List[Dict[str, Any]] = []
    for idx, e in enumerate(edges):
        if not isinstance(e, dict):
            continue
        src = str(e.get("source") or e.get("source_subflow_id") or "").strip()
        tgt = str(e.get("target") or e.get("target_subflow_id") or "").strip()
        if not src or not tgt or src == tgt or src not in valid_ids or tgt not in valid_ids:
            continue
        spin = str(e.get("source_pin") or "EPin_Flow_Out")
        tpin = str(e.get("target_pin") or "EPin_Flow_In")
        ekey = (src, tgt, spin, tpin)
        if ekey in seen:
            continue
        seen.add(ekey)
        e_copy = copy.deepcopy(e)
        base_id = str(e.get("id") or f"e_{idx + 1}").strip() or f"e_{idx + 1}"
        cand_id = base_id
        if cand_id in used_ids:
            pin_slug = "".join(ch if ch.isalnum() else "_" for ch in spin).strip("_")
            if pin_slug and pin_slug != "EPin_Flow_Out":
                cand_id = f"{base_id}_{pin_slug}"
        dup_seq = 2
        while cand_id in used_ids:
            cand_id = f"{base_id}_{dup_seq}"
            dup_seq += 1
        used_ids.add(cand_id)
        e_copy["id"] = cand_id
        e_copy["source"] = src
        e_copy["target"] = tgt
        e_copy["source_pin"] = spin
        e_copy["target_pin"] = tpin
        cleaned.append(e_copy)
    return cleaned


def prune_redundant_subflow_exception_edges(
    nodes: List[Dict[str, Any]],
    edges: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """对齐艺赛旗设计器单流出口规范：若某子流程已有上游 Try 或同一引脚存在正常 flow 边，剔除其多余 exception 双线。"""
    subflow_node_ids: Set[str] = set()
    has_try_node = False
    for n in nodes:
        if not isinstance(n, dict):
            continue
        nid = str(n.get("id") or "").strip()
        nkind = str(n.get("node_kind") or "").lower()
        ntype = str(n.get("type") or "").lower()
        if nkind == "logic" and ntype == "try":
            has_try_node = True
        if nkind == "subflow" or n.get("subflow_id"):
            if nid:
                subflow_node_ids.add(nid)

    flow_out_pins_used: Set[Tuple[str, str]] = set()
    for e in edges:
        if not isinstance(e, dict):
            continue
        src = str(e.get("source") or e.get("source_subflow_id") or "").strip()
        spin = str(e.get("source_pin") or "EPin_Flow_Out").strip()
        kind = str(e.get("kind") or "flow").lower()
        if src in subflow_node_ids and kind == "flow":
            flow_out_pins_used.add((src, spin))

    pruned: List[Dict[str, Any]] = []
    for e in edges:
        if not isinstance(e, dict):
            continue
        src = str(e.get("source") or e.get("source_subflow_id") or "").strip()
        spin = str(e.get("source_pin") or "EPin_Flow_Out").strip()
        kind = str(e.get("kind") or "flow").lower()
        if src in subflow_node_ids and kind == "exception":
            if has_try_node or (src, spin) in flow_out_pins_used:
                continue
        pruned.append(e)
    return pruned


def apply_subflow_patch(
    existing_ir: Dict[str, Any],
    patch: Dict[str, Any],
    fallback_name: str = "",
) -> Dict[str, Any]:
    """在现有子流程 Flow IR JSON 基础上执行原地增量修改（新增/更新/前后插桩/删节点与连线）。"""
    base = ensure_subflow_start_node(copy.deepcopy(existing_ir or {}), fallback_name=fallback_name or "subflow")
    if not isinstance(patch, dict):
        return base

    nodes: List[Dict[str, Any]] = [n for n in (base.get("nodes") or []) if isinstance(n, dict)]
    edges: List[Dict[str, Any]] = [e for e in (base.get("edges") or []) if isinstance(e, dict)]

    def _find_node(nid: str) -> Optional[Dict[str, Any]]:
        for n in nodes:
            if str(n.get("id") or "") == nid:
                return n
        return None

    # 1. 删除节点（禁止删除 start；若单入单出则自动桥接前后 flow 边）
    for rem_id_raw in patch.get("remove_node_ids") or []:
        rem_id = str(rem_id_raw or "").strip()
        if not rem_id or rem_id == "start":
            continue
        in_flow = [e for e in edges if str(e.get("target") or "") == rem_id and str(e.get("kind") or "flow") == "flow"]
        out_flow = [e for e in edges if str(e.get("source") or "") == rem_id and str(e.get("kind") or "flow") == "flow"]
        nodes = [n for n in nodes if str(n.get("id") or "") != rem_id]
        edges = [e for e in edges if str(e.get("source") or "") != rem_id and str(e.get("target") or "") != rem_id]
        if len(in_flow) == 1 and len(out_flow) == 1:
            edges.append(
                {
                    "id": f"e_bridge_{in_flow[0].get('source')}_{out_flow[0].get('target')}",
                    "source": in_flow[0].get("source"),
                    "target": out_flow[0].get("target"),
                    "source_pin": in_flow[0].get("source_pin") or "EPin_Flow_Out",
                    "target_pin": out_flow[0].get("target_pin") or "EPin_Flow_In",
                    "kind": "flow",
                }
            )

    # 2. 更新或新增节点
    for up in patch.get("upsert_nodes") or []:
        if not isinstance(up, dict) or not up.get("id"):
            continue
        nid = str(up["id"]).strip()
        existing = _find_node(nid)
        if existing is not None:
            for k in ("type", "title", "note", "pos"):
                if k in up and up[k] is not None:
                    existing[k] = copy.deepcopy(up[k])
            if isinstance(up.get("params"), dict):
                merged_params = dict(existing.get("params") or {})
                merged_params.update(copy.deepcopy(up["params"]))
                existing["params"] = merged_params
        else:
            nodes.append(copy.deepcopy(up))

    # 3. 定向插桩节点（insert_before / insert_after）
    for ins in patch.get("insert_nodes") or []:
        if not isinstance(ins, dict):
            continue
        node_obj = ins.get("node") if isinstance(ins.get("node"), dict) else ins
        nid = str(node_obj.get("id") or "").strip()
        if not nid:
            continue
        new_node = copy.deepcopy(node_obj)
        existing = _find_node(nid)
        if existing is None:
            nodes.append(new_node)
        else:
            existing.update(new_node)
            new_node = existing

        before_id = str(ins.get("insert_before") or "").strip()
        after_id = str(ins.get("insert_after") or "").strip()
        spin_filter = str(ins.get("source_pin") or "").strip()

        if before_id and _find_node(before_id) is not None:
            tgt_node = _find_node(before_id)
            rewired_any = False
            for e in edges:
                if str(e.get("target") or "") == before_id and str(e.get("kind") or "flow") == "flow" and str(e.get("source") or "") != nid:
                    e["target"] = nid
                    rewired_any = True
            if "pos" not in node_obj or not node_obj.get("pos"):
                tpos = (tgt_node or {}).get("pos") or {"x": 240, "y": 140}
                new_node["pos"] = {"x": max(100, int(float(tpos.get("x", 240)) - 140)), "y": int(float(tpos.get("y", 140)))}
            if not rewired_any and _find_node("start") is not None:
                edges.append(
                    {
                        "id": f"e_start_{nid}",
                        "source": "start",
                        "target": nid,
                        "source_pin": "EPin_Flow_Out",
                        "target_pin": "EPin_Flow_In",
                        "kind": "flow",
                    }
                )
            edges.append(
                {
                    "id": f"e_ins_{nid}_{before_id}",
                    "source": nid,
                    "target": before_id,
                    "source_pin": "EPin_Flow_Out",
                    "target_pin": "EPin_Flow_In",
                    "kind": "flow",
                }
            )
        elif after_id and _find_node(after_id) is not None:
            src_node = _find_node(after_id)
            if "pos" not in node_obj or not node_obj.get("pos"):
                spos = (src_node or {}).get("pos") or {"x": 160, "y": 140}
                new_node["pos"] = {"x": int(float(spos.get("x", 160)) + 200), "y": int(float(spos.get("y", 140)))}
            for e in edges:
                if (
                    str(e.get("source") or "") == after_id
                    and str(e.get("kind") or "flow") == "flow"
                    and str(e.get("target") or "") != nid
                    and (not spin_filter or str(e.get("source_pin") or "") == spin_filter)
                ):
                    e["source"] = nid
                    e["source_pin"] = "EPin_Flow_Out"
            edges.append(
                {
                    "id": f"e_ins_{after_id}_{nid}",
                    "source": after_id,
                    "target": nid,
                    "source_pin": spin_filter or "EPin_Flow_Out",
                    "target_pin": "EPin_Flow_In",
                    "kind": "flow",
                }
            )

    # 4. 精准增删连线
    for re_edge in patch.get("remove_edges") or []:
        if not isinstance(re_edge, dict):
            continue
        rem_eid = str(re_edge.get("id") or "").strip()
        rem_src = str(re_edge.get("source") or "").strip()
        rem_tgt = str(re_edge.get("target") or "").strip()
        rem_pin = str(re_edge.get("source_pin") or "").strip()
        edges = [
            e
            for e in edges
            if not (
                (rem_eid and str(e.get("id") or "") == rem_eid)
                or (
                    rem_src
                    and rem_tgt
                    and str(e.get("source") or "") == rem_src
                    and str(e.get("target") or "") == rem_tgt
                    and (not rem_pin or str(e.get("source_pin") or "") == rem_pin)
                )
            )
        ]

    for ae in patch.get("add_edges") or []:
        if isinstance(ae, dict) and ae.get("source") and ae.get("target"):
            edges.append(copy.deepcopy(ae))

    valid_ids = {str(n.get("id") or "") for n in nodes if n.get("id")}
    base["nodes"] = nodes
    base["edges"] = _dedup_edges(edges, valid_ids)
    return ensure_subflow_start_node(base, fallback_name=fallback_name or str(base.get("name") or "subflow"))


def merge_subflow_ir_safely(
    existing_ir: Dict[str, Any],
    incoming_ir: Dict[str, Any],
    fallback_name: str = "",
) -> Dict[str, Any]:
    """保护式合并 AI 输出的完整 subflow：若原画布节点多且新包丢失过半原节点又未显式 replace_all，则转为原地增量合并。"""
    inc = copy.deepcopy(incoming_ir or {})
    if inc.get("replace_all") is True:
        return ensure_subflow_start_node(inc, fallback_name=fallback_name)

    ex = ensure_subflow_start_node(copy.deepcopy(existing_ir or {}), fallback_name=fallback_name)
    ex_biz = [n for n in (ex.get("nodes") or []) if isinstance(n, dict) and str(n.get("type") or "").lower() != "start"]
    inc_nodes = [n for n in (inc.get("nodes") or []) if isinstance(n, dict)]
    ex_biz_ids = {str(n.get("id") or "") for n in ex_biz if n.get("id")}
    inc_ids = {str(n.get("id") or "") for n in inc_nodes if n.get("id")}

    # 原画布不足 2 个业务节点，或至少保留了一半以上原有业务节点 -> 视作完整合法设计并采用
    if len(ex_biz_ids) < 2 or len(ex_biz_ids & inc_ids) * 2 >= len(ex_biz_ids):
        return ensure_subflow_start_node(inc, fallback_name=fallback_name)

    # 判定为 AI 误将增量修改写成局部 subflow -> 转用 apply_subflow_patch 原地保真合并
    inc_biz = [n for n in inc_nodes if str(n.get("type") or "").lower() != "start"]
    patch_obj = {
        "upsert_nodes": inc_biz,
        "add_edges": [
            e
            for e in (inc.get("edges") or [])
            if isinstance(e, dict) and str(e.get("source") or "") != "start"
        ],
    }
    return apply_subflow_patch(ex, patch_obj, fallback_name=fallback_name)


def apply_main_flow_patch(
    existing_main_flow: Dict[str, Any],
    patch: Dict[str, Any],
    sf_by_id: Dict[str, Dict[str, Any]],
    name_to_id: Dict[str, str],
) -> Dict[str, Any]:
    """在现有 Main 主画布 JSON 基础上原地增删改子流程节点、逻辑节点与连线。"""
    mf = copy.deepcopy(existing_main_flow if isinstance(existing_main_flow, dict) else {"nodes": [], "edges": []})
    nodes: List[Dict[str, Any]] = [n for n in (mf.get("nodes") or []) if isinstance(n, dict)]
    edges: List[Dict[str, Any]] = [e for e in (mf.get("edges") or []) if isinstance(e, dict)]

    def _find_node(nid: str) -> Optional[Dict[str, Any]]:
        for n in nodes:
            if str(n.get("id") or "") == nid:
                return n
        return None

    def _resolve_ref(ref: str) -> str:
        clean = (ref or "").strip()
        if not clean:
            return ""
        if _find_node(clean) is not None:
            return clean
        # 优先匹配当前画布上仍存活的子流程节点名称（防止被已删除的同名空壳 ID 劫持）
        low = clean.lower()
        cand_norm = normalize_subflow_name(clean, "02").lower()
        cand_bare = clean[3:].lower() if low.startswith("sf_") else low
        for n in nodes:
            sid = str(n.get("subflow_id") or n.get("id") or "").strip()
            if not sid or (str(n.get("node_kind") or "") != "subflow" and not n.get("subflow_id")):
                continue
            sf_meta = sf_by_id.get(sid) or {}
            sname = str(sf_meta.get("name") or "").strip()
            slayer = str(sf_meta.get("layer_code") or "02").strip()
            if not sname:
                continue
            snorm = normalize_subflow_name(sname, slayer).lower()
            sbare = sname[3:].lower() if sname.lower().startswith("sf_") else sname.lower()
            if sname == clean or sname.lower() == low or snorm == cand_norm or sbare == cand_bare:
                return str(n.get("id") or sid)

        if clean in name_to_id:
            return name_to_id[clean]
        for k, v in name_to_id.items():
            if k.lower() == low:
                return v
            bare = k[3:] if k.lower().startswith("sf_") else k
            if bare.lower() == low:
                return v
        return clean

    # 1. 删除节点（禁止删 start）
    for rem_raw in patch.get("remove_node_ids") or []:
        rem_id = _resolve_ref(str(rem_raw or ""))
        if not rem_id or rem_id == "start":
            continue
        in_flow = [e for e in edges if str(e.get("target") or e.get("target_subflow_id") or "") == rem_id and str(e.get("kind") or "flow") == "flow"]
        out_flow = [e for e in edges if str(e.get("source") or e.get("source_subflow_id") or "") == rem_id and str(e.get("kind") or "flow") == "flow"]
        nodes = [n for n in nodes if str(n.get("id") or "") != rem_id and str(n.get("subflow_id") or "") != rem_id]
        edges = [
            e
            for e in edges
            if str(e.get("source") or e.get("source_subflow_id") or "") != rem_id
            and str(e.get("target") or e.get("target_subflow_id") or "") != rem_id
        ]
        if len(in_flow) == 1 and len(out_flow) == 1:
            s_id = str(in_flow[0].get("source") or in_flow[0].get("source_subflow_id") or "")
            t_id = str(out_flow[0].get("target") or out_flow[0].get("target_subflow_id") or "")
            edges.append(
                {
                    "id": f"me_bridge_{s_id}_{t_id}",
                    "source": s_id,
                    "target": t_id,
                    "source_subflow_id": s_id,
                    "target_subflow_id": t_id,
                    "source_pin": in_flow[0].get("source_pin") or "EPin_Flow_Out",
                    "target_pin": out_flow[0].get("target_pin") or "EPin_Flow_In",
                    "kind": "flow",
                    "data_contract": out_flow[0].get("data_contract") or "",
                }
            )

    # 2. 更新或新增主干逻辑节点
    nodes_needing_auto_pos: List[str] = []
    for ln in patch.get("upsert_logic_nodes") or []:
        if not isinstance(ln, dict) or not ln.get("id"):
            continue
        nid = str(ln["id"]).strip()
        existing = _find_node(nid)
        has_valid_pos = (
            isinstance(ln.get("pos"), dict)
            and ln["pos"].get("x") is not None
            and ln["pos"].get("y") is not None
        )
        if existing is not None:
            for k in ("type", "title", "note", "pos"):
                if k in ln and ln[k] is not None:
                    existing[k] = copy.deepcopy(ln[k])
            if isinstance(ln.get("params"), dict):
                merged_p = dict(existing.get("params") or {})
                merged_p.update(copy.deepcopy(ln["params"]))
                existing["params"] = merged_p
        else:
            item = copy.deepcopy(ln)
            item["node_kind"] = "logic"
            if not has_valid_pos:
                nodes_needing_auto_pos.append(nid)
            nodes.append(item)

        # 可选便捷插桩字段（insert_after / insert_before）
        before_ref = str(ln.get("insert_before") or "").strip()
        after_ref = str(ln.get("insert_after") or "").strip()
        if before_ref:
            tgt_id = _resolve_ref(before_ref)
            if _find_node(tgt_id) is not None and tgt_id != nid:
                for e in edges:
                    if str(e.get("target") or e.get("target_subflow_id") or "") == tgt_id and str(e.get("source") or e.get("source_subflow_id") or "") != nid and str(e.get("kind") or "flow") == "flow":
                        e["target"] = nid
                        e["target_subflow_id"] = nid
                edges.append(
                    {
                        "id": f"me_ins_{nid}_{tgt_id}",
                        "source": nid,
                        "target": tgt_id,
                        "source_subflow_id": nid,
                        "target_subflow_id": tgt_id,
                        "source_pin": "EPin_Flow_Out",
                        "target_pin": "EPin_Flow_In",
                        "kind": "flow",
                        "data_contract": str(ln.get("data_contract") or ""),
                    }
                )
        elif after_ref:
            src_id = _resolve_ref(after_ref)
            if _find_node(src_id) is not None and src_id != nid:
                spin_filter = str(ln.get("source_pin") or "EPin_Flow_Out").strip()
                for e in edges:
                    if str(e.get("source") or e.get("source_subflow_id") or "") == src_id and str(e.get("source_pin") or "EPin_Flow_Out") == spin_filter and str(e.get("target") or e.get("target_subflow_id") or "") != nid and str(e.get("kind") or "flow") == "flow":
                        e["source"] = nid
                        e["source_subflow_id"] = nid
                        e["source_pin"] = "EPin_Flow_Out"
                edges.append(
                    {
                        "id": f"me_ins_{src_id}_{nid}",
                        "source": src_id,
                        "target": nid,
                        "source_subflow_id": src_id,
                        "target_subflow_id": nid,
                        "source_pin": spin_filter,
                        "target_pin": "EPin_Flow_In",
                        "kind": "flow",
                        "data_contract": str(ln.get("data_contract") or ""),
                    }
                )

    # 3. 定向插桩子流程（insert_before / insert_after，自动改接上下游含 logic_try_main 边）
    for ins in patch.get("insert_subflows") or []:
        if not isinstance(ins, dict):
            continue
        sf_ref = str(ins.get("subflow_id") or ins.get("name") or "").strip()
        sf_id = _resolve_ref(sf_ref)
        if not sf_id or sf_id not in sf_by_id:
            continue

        sf_node = _find_node(sf_id)
        if sf_node is None:
            sf_node = {
                "id": sf_id,
                "node_kind": "subflow",
                "subflow_id": sf_id,
                "pos": copy.deepcopy(ins.get("pos")) if isinstance(ins.get("pos"), dict) else {"x": 360, "y": 120},
            }
            nodes.append(sf_node)

        before_ref = str(ins.get("insert_before") or "").strip()
        after_ref = str(ins.get("insert_after") or "").strip()
        contract = str(ins.get("data_contract") or "")

        if before_ref:
            tgt_id = _resolve_ref(before_ref)
            if _find_node(tgt_id) is not None and tgt_id != sf_id:
                rewired = False
                for e in edges:
                    et = str(e.get("target") or e.get("target_subflow_id") or "")
                    es = str(e.get("source") or e.get("source_subflow_id") or "")
                    if et == tgt_id and es != sf_id and str(e.get("kind") or "flow") == "flow":
                        e["target"] = sf_id
                        e["target_subflow_id"] = sf_id
                        rewired = True
                if not isinstance(ins.get("pos"), dict):
                    tgt_pos = (_find_node(tgt_id) or {}).get("pos") or {"x": 420, "y": 120}
                    # 右移目标节点及同 y 轴右侧节点以免重叠，保持主画布清晰美观
                    tx = float(tgt_pos.get("x", 420))
                    sf_node["pos"] = {"x": int(tx), "y": int(float(tgt_pos.get("y", 120)))}
                    for mn in nodes:
                        mid = str(mn.get("id") or "")
                        if mid in ("start", "logic_try_main", sf_id):
                            continue
                        mpos = mn.get("pos") or {}
                        if float(mpos.get("x", 0)) >= tx and float(mpos.get("y", 0)) < 320:
                            mn["pos"] = {"x": int(float(mpos.get("x", 0)) + 320), "y": int(float(mpos.get("y", 120)))}
                if not rewired and _find_node("start") is not None:
                    edges.append(
                        {
                            "id": f"me_start_{sf_id}",
                            "source": "start",
                            "target": sf_id,
                            "source_subflow_id": "start",
                            "target_subflow_id": sf_id,
                            "source_pin": "EPin_Flow_Out",
                            "target_pin": "EPin_Flow_In",
                            "kind": "flow",
                            "data_contract": "流程启动",
                        }
                    )
                edges.append(
                    {
                        "id": f"me_ins_{sf_id}_{tgt_id}",
                        "source": sf_id,
                        "target": tgt_id,
                        "source_subflow_id": sf_id,
                        "target_subflow_id": tgt_id,
                        "source_pin": "EPin_Flow_Out",
                        "target_pin": "EPin_Flow_In",
                        "kind": "flow",
                        "data_contract": contract,
                    }
                )
        elif after_ref:
            src_id = _resolve_ref(after_ref)
            if _find_node(src_id) is not None and src_id != sf_id:
                src_node = _find_node(src_id)
                spin = str(ins.get("source_pin") or "").strip()
                if not spin:
                    stype = str((src_node or {}).get("type") or "").lower()
                    if stype == "try":
                        spin = "EPin_Flow_Out1"
                    elif stype == "if":
                        spin = "EPin_Sub_Out|1"
                    else:
                        spin = "EPin_Flow_Out"
                for e in edges:
                    es = str(e.get("source") or e.get("source_subflow_id") or "")
                    et = str(e.get("target") or e.get("target_subflow_id") or "")
                    espin = str(e.get("source_pin") or "EPin_Flow_Out")
                    if es == src_id and espin == spin and et != sf_id and str(e.get("kind") or "flow") == "flow":
                        e["source"] = sf_id
                        e["source_subflow_id"] = sf_id
                        e["source_pin"] = "EPin_Flow_Out"
                if not isinstance(ins.get("pos"), dict):
                    spos = (src_node or {}).get("pos") or {"x": 300, "y": 120}
                    sf_node["pos"] = {"x": int(float(spos.get("x", 300)) + 320), "y": int(float(spos.get("y", 120)))}
                edges.append(
                    {
                        "id": f"me_ins_{src_id}_{sf_id}",
                        "source": src_id,
                        "target": sf_id,
                        "source_subflow_id": src_id,
                        "target_subflow_id": sf_id,
                        "source_pin": spin,
                        "target_pin": "EPin_Flow_In",
                        "kind": "flow",
                        "data_contract": contract,
                    }
                )

    # 4. 增删边
    for re_edge in patch.get("remove_edges") or []:
        if not isinstance(re_edge, dict):
            continue
        rem_eid = str(re_edge.get("id") or "").strip()
        rem_s = _resolve_ref(str(re_edge.get("source") or re_edge.get("source_name") or re_edge.get("source_subflow_id") or ""))
        rem_t = _resolve_ref(str(re_edge.get("target") or re_edge.get("target_name") or re_edge.get("target_subflow_id") or ""))
        rem_spin = str(re_edge.get("source_pin") or "").strip()
        edges = [
            e
            for e in edges
            if not (
                (rem_eid and str(e.get("id") or "") == rem_eid)
                or (
                    rem_s
                    and rem_t
                    and str(e.get("source") or e.get("source_subflow_id") or "") == rem_s
                    and str(e.get("target") or e.get("target_subflow_id") or "") == rem_t
                    and (not rem_spin or str(e.get("source_pin") or "EPin_Flow_Out") == rem_spin)
                )
            )
        ]

    for ae in patch.get("add_edges") or []:
        if not isinstance(ae, dict):
            continue
        s = _resolve_ref(str(ae.get("source") or ae.get("source_name") or ae.get("source_subflow_id") or ""))
        t = _resolve_ref(str(ae.get("target") or ae.get("target_name") or ae.get("target_subflow_id") or ""))
        if s and t and s != t:
            spin = str(ae.get("source_pin") or "EPin_Flow_Out").strip() or "EPin_Flow_Out"
            tpin = str(ae.get("target_pin") or "EPin_Flow_In").strip() or "EPin_Flow_In"
            pin_slug = "".join(ch if ch.isalnum() else "_" for ch in spin).strip("_")
            default_id = f"me_add_{s}_{t}" if spin == "EPin_Flow_Out" else f"me_add_{s}_{t}_{pin_slug}"
            edges.append(
                {
                    "id": str(ae.get("id") or default_id),
                    "source": s,
                    "target": t,
                    "source_subflow_id": s,
                    "target_subflow_id": t,
                    "source_pin": spin,
                    "target_pin": tpin,
                    "kind": str(ae.get("kind") or "flow"),
                    "data_contract": str(ae.get("data_contract") or ""),
                }
            )

    # 5. 为未指定 pos 的新增逻辑节点自动计算不重叠坐标
    for nid in nodes_needing_auto_pos:
        target_node = _find_node(nid)
        if target_node is None:
            continue
        in_srcs = [str(e.get("source") or "") for e in edges if str(e.get("target") or "") == nid]
        out_tgts = [str(e.get("target") or "") for e in edges if str(e.get("source") or "") == nid]
        in_node = _find_node(in_srcs[0]) if in_srcs else None
        out_node = _find_node(out_tgts[0]) if out_tgts else None
        in_pos = (in_node or {}).get("pos") if isinstance((in_node or {}).get("pos"), dict) else None
        out_pos = (out_node or {}).get("pos") if isinstance((out_node or {}).get("pos"), dict) else None
        if in_pos and out_pos:
            ix, iy = float(in_pos.get("x", 220)), float(in_pos.get("y", 130))
            ox, oy = float(out_pos.get("x", 540)), float(out_pos.get("y", 130))
            if ox - ix < 260:
                shift = 280.0
                for mn in nodes:
                    mid = str(mn.get("id") or "")
                    if mid in ("start", "logic_try_main", nid) or (in_node and mid == str(in_node.get("id") or "")):
                        continue
                    mpos = mn.get("pos")
                    if isinstance(mpos, dict) and float(mpos.get("x", 0)) >= ox and abs(float(mpos.get("y", 0)) - iy) < 220:
                        mn["pos"] = {"x": int(float(mpos.get("x", 0)) + shift), "y": int(float(mpos.get("y", 130)))}
                ox = float((out_node.get("pos") or {}).get("x", ox + shift))
            target_node["pos"] = {"x": int((ix + ox) / 2.0), "y": int((iy + oy) / 2.0)}
        elif in_pos:
            target_node["pos"] = {"x": int(float(in_pos.get("x", 220)) + 280), "y": int(float(in_pos.get("y", 130)))}
        elif out_pos:
            target_node["pos"] = {"x": max(120, int(float(out_pos.get("x", 320)) - 260)), "y": int(float(out_pos.get("y", 130)))}
        else:
            target_node["pos"] = {"x": 280 + len(nodes) * 50, "y": 260}

    valid_ids = {str(n.get("id") or "") for n in nodes if n.get("id")}
    deduped_edges = prune_redundant_subflow_exception_edges(nodes, _dedup_edges(edges, valid_ids))
    for e in deduped_edges:
        e["source_subflow_id"] = e["source"]
        e["target_subflow_id"] = e["target"]
    return {"nodes": nodes, "edges": deduped_edges}


def merge_main_architecture_safely(
    existing_main_flow: Dict[str, Any],
    main_arch: Dict[str, Any],
    all_subflows: List[Dict[str, Any]],
    name_to_id: Dict[str, str],
    newly_added_sf_ids: List[str],
) -> Dict[str, Any]:
    """安全原地增量合并 main_architecture：保留现有节点与逻辑连线，自动桥接新插桩子流程。"""
    ex_mf = existing_main_flow if isinstance(existing_main_flow, dict) else {"nodes": [], "edges": []}
    ex_nodes = [n for n in (ex_mf.get("nodes") or []) if isinstance(n, dict)]
    ex_non_start = [n for n in ex_nodes if str(n.get("node_kind") or n.get("type") or "").lower() != "start"]

    # 首次规划或显式要求全量重置时才按全量重构处理
    if main_arch.get("replace_all") is True or len(ex_non_start) == 0:
        mf_obj = build_default_main_flow(all_subflows)
        arch_edges = main_arch.get("edges")
        if isinstance(arch_edges, list) and arch_edges:
            custom_edges: List[Dict[str, Any]] = [
                e
                for e in (mf_obj.get("edges") or [])
                if str(e.get("source") or e.get("source_subflow_id") or "") in ("start", "logic_try_main")
            ]
            for e_idx, ae in enumerate(arch_edges, start=1):
                if not isinstance(ae, dict):
                    continue
                s_id = name_to_id.get(str(ae.get("source_name") or "").strip())
                t_id = name_to_id.get(str(ae.get("target_name") or "").strip())
                if s_id and t_id and s_id != t_id:
                    custom_edges.append(
                        {
                            "id": f"me_ai_{e_idx}",
                            "source": s_id,
                            "target": t_id,
                            "source_subflow_id": s_id,
                            "target_subflow_id": t_id,
                            "source_pin": "EPin_Flow_Out",
                            "target_pin": "EPin_Flow_In",
                            "kind": str(ae.get("kind") or "flow"),
                            "data_contract": str(ae.get("data_contract") or ""),
                        }
                    )
            valid_ids = {str(mn.get("id") or "") for mn in (mf_obj.get("nodes") or []) if mn.get("id")}
            deduped = prune_redundant_subflow_exception_edges(
                mf_obj.get("nodes") or [],
                _dedup_edges(custom_edges, valid_ids),
            )
            for de in deduped:
                de["source_subflow_id"] = de["source"]
                de["target_subflow_id"] = de["target"]
            mf_obj["edges"] = deduped
        return mf_obj

    # 原地增量合并：以现有 main_flow 为底座
    sf_by_id: Dict[str, Dict[str, Any]] = {
        str(s.get("id") or ""): s for s in all_subflows if isinstance(s, dict) and s.get("id")
    }
    newly_set = {str(x) for x in (newly_added_sf_ids or []) if x}
    arch_edges = main_arch.get("edges") if isinstance(main_arch.get("edges"), list) else []

    # 识别需要以 insert_before / insert_after 方式无损插桩的新子流程边
    insert_specs: List[Dict[str, Any]] = []
    regular_add_edges: List[Dict[str, Any]] = []

    def _resolve_arch_name(raw: str) -> Optional[str]:
        clean = (raw or "").strip()
        if not clean:
            return None
        if clean in name_to_id:
            return name_to_id[clean]
        low = clean.lower()
        for k, v in name_to_id.items():
            if k.lower() == low:
                return v
        return None

    in_edges_for_new: Set[str] = set()
    for ae in arch_edges:
        if not isinstance(ae, dict):
            continue
        t_id = _resolve_arch_name(str(ae.get("target_name") or ""))
        if t_id and t_id in newly_set:
            in_edges_for_new.add(t_id)

    for ae in arch_edges:
        if not isinstance(ae, dict):
            continue
        s_id = _resolve_arch_name(str(ae.get("source_name") or ""))
        t_id = _resolve_arch_name(str(ae.get("target_name") or ""))
        if not s_id or not t_id or s_id == t_id:
            continue
        # 若 AI 声明「新子流程 -> 已有子流程」且未显式给新子流程连入前置边，则自动 insert_before 桥接原入口（如 logic_try_main）
        if s_id in newly_set and t_id not in newly_set and s_id not in in_edges_for_new:
            insert_specs.append(
                {
                    "subflow_id": s_id,
                    "insert_before": t_id,
                    "data_contract": str(ae.get("data_contract") or ""),
                }
            )
        elif t_id in newly_set and s_id not in newly_set:
            insert_specs.append(
                {
                    "subflow_id": t_id,
                    "insert_after": s_id,
                    "data_contract": str(ae.get("data_contract") or ""),
                }
            )
        else:
            regular_add_edges.append(
                {
                    "source": s_id,
                    "target": t_id,
                    "source_pin": str(ae.get("source_pin") or "EPin_Flow_Out"),
                    "target_pin": str(ae.get("target_pin") or "EPin_Flow_In"),
                    "kind": str(ae.get("kind") or "flow"),
                    "data_contract": str(ae.get("data_contract") or ""),
                }
            )

    patched = apply_main_flow_patch(
        existing_main_flow=ex_mf,
        patch={"insert_subflows": insert_specs, "add_edges": regular_add_edges},
        sf_by_id=sf_by_id,
        name_to_id=name_to_id,
    )

    # 兜底：若存在仍未挂载上 main_flow 的新增子流程（AI 未写 edges），也补入画布节点避免丢失
    existing_node_ids = {str(n.get("id") or "") for n in (patched.get("nodes") or []) if isinstance(n, dict)}
    for nsid in newly_added_sf_ids:
        if nsid and nsid not in existing_node_ids:
            patched["nodes"].append(
                {
                    "id": nsid,
                    "node_kind": "subflow",
                    "subflow_id": nsid,
                    "pos": {"x": 260 + len(patched["nodes"]) * 180, "y": 260},
                }
            )
    return patched
