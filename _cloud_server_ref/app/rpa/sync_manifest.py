# -*- coding: utf-8 -*-
"""确定性项目变更快照、《设计器同步修改清单》Diff 引擎与一键撤销/还原/去重引擎（Python 3.8 兼容，纯标准库）。"""

import difflib
import json
from typing import Any, Dict, List, Optional, Set, Tuple
import uuid


def _safe_json_loads(raw: Any, default: Any) -> Any:
    if isinstance(raw, (dict, list)):
        return raw
    if not raw or not isinstance(raw, str):
        return default
    try:
        return json.loads(raw)
    except Exception:
        return default


def _norm_mod_name(filename: str) -> str:
    clean = str(filename or "").strip().replace("\\", "/")
    if clean.startswith("./"):
        clean = clean[2:]
    clean = clean.lstrip("/")
    if clean and not clean.startswith("modules/"):
        clean = f"modules/{clean}"
    if clean and not clean.endswith(".py"):
        clean = f"{clean}.py"
    return clean


def _bare_mod_name(filename: str) -> str:
    norm = _norm_mod_name(filename)
    if norm.startswith("modules/"):
        norm = norm[len("modules/") :]
    if norm.endswith(".py"):
        norm = norm[:-3]
    return norm


def capture_project_snapshot(conn: Any, project_id: str) -> Dict[str, Any]:
    """采集落库前/后的无损完整项目快照（主画布、子流程含顺序与验收态、Python 模块、双层参数账本）。"""
    cur = conn.cursor()
    proj_row = cur.execute(
        "SELECT id, stage, requirements_ledger_json, main_flow_json FROM rpa_projects WHERE id = ?",
        (project_id,),
    ).fetchone()
    main_flow = (
        _safe_json_loads(proj_row["main_flow_json"], {"nodes": [], "edges": []})
        if proj_row
        else {"nodes": [], "edges": []}
    )
    if not isinstance(main_flow, dict):
        main_flow = {"nodes": [], "edges": []}

    ledger = (
        _safe_json_loads(proj_row["requirements_ledger_json"], {"checklist": []})
        if proj_row
        else {"checklist": []}
    )
    stage = str(proj_row["stage"] or "development") if proj_row else "development"

    sf_rows = cur.execute(
        "SELECT id, name, layer_code, description, inputs_json, outputs_json, "
        "sort_order, flow_ir_json, acceptance_status "
        "FROM rpa_subflows WHERE project_id = ? ORDER BY sort_order ASC, updated_at ASC",
        (project_id,),
    ).fetchall()
    subflows: Dict[str, Dict[str, Any]] = {}
    for idx, r in enumerate(sf_rows):
        sid = str(r["id"])
        subflows[sid] = {
            "id": sid,
            "name": str(r["name"] or ""),
            "layer_code": str(r["layer_code"] or "02"),
            "description": str(r["description"] or ""),
            "inputs": _safe_json_loads(r["inputs_json"], []),
            "outputs": _safe_json_loads(r["outputs_json"], []),
            "sort_order": int(r["sort_order"] if r["sort_order"] is not None else idx),
            "acceptance_status": str(r["acceptance_status"] or "draft"),
            "flow_ir": _safe_json_loads(r["flow_ir_json"], {"nodes": [], "edges": []}),
        }

    mod_rows = cur.execute(
        "SELECT id, filename, summary, code FROM rpa_modules WHERE project_id = ? ORDER BY filename ASC",
        (project_id,),
    ).fetchall()
    modules: Dict[str, Dict[str, str]] = {}
    for r in mod_rows:
        fname = _norm_mod_name(str(r["filename"] or ""))
        if not fname:
            continue
        modules[fname] = {
            "id": str(r["id"] or f"rpa_mod_{uuid.uuid4().hex[:12]}"),
            "filename": fname,
            "summary": str(r["summary"] or ""),
            "code": str(r["code"] or ""),
        }

    cfg_rows = cur.execute(
        "SELECT id, kind, section, key_name, default_value, var_type, description "
        "FROM rpa_configs WHERE project_id = ? ORDER BY kind ASC, section ASC, key_name ASC",
        (project_id,),
    ).fetchall()
    configs: Dict[Tuple[str, str, str], Dict[str, str]] = {}
    configs_list: List[Dict[str, str]] = []
    for r in cfg_rows:
        k = (str(r["kind"] or ""), str(r["section"] or ""), str(r["key_name"] or ""))
        item = {
            "id": str(r["id"] or f"rpa_cfg_{uuid.uuid4().hex[:12]}"),
            "kind": k[0],
            "section": k[1],
            "key_name": k[2],
            "default_value": str(r["default_value"] or ""),
            "var_type": str(r["var_type"] or "string"),
            "description": str(r["description"] or ""),
        }
        configs[k] = item
        configs_list.append(item)

    return {
        "stage": stage,
        "requirements_ledger": ledger,
        "main_flow": main_flow,
        "subflows": subflows,
        "modules": modules,
        "configs": configs,
        "configs_list": configs_list,
    }


def _snapshot_to_serializable(snapshot: Dict[str, Any]) -> Dict[str, Any]:
    """将含 tuple 键 configs 的快照转换为纯 JSON 可序列化结构。"""
    cfg_list = snapshot.get("configs_list")
    if not isinstance(cfg_list, list):
        cfg_list = [dict(v) for v in (snapshot.get("configs") or {}).values() if isinstance(v, dict)]
    return {
        "stage": str(snapshot.get("stage") or "development"),
        "requirements_ledger": snapshot.get("requirements_ledger") or {"checklist": []},
        "main_flow": snapshot.get("main_flow") or {"nodes": [], "edges": []},
        "subflows": snapshot.get("subflows") or {},
        "modules": snapshot.get("modules") or {},
        "configs_list": cfg_list,
    }


def save_project_snapshot(
    conn: Any,
    project_id: str,
    snapshot: Dict[str, Any],
    message_id: str = "",
    kind: str = "before_ai_apply",
    label: str = "",
    max_keep: int = 30,
) -> str:
    """持久化保存一条项目完整快照，并自动裁剪超出上限的历史快照。"""
    snap_id = f"rpa_snap_{uuid.uuid4().hex[:12]}"
    payload = _snapshot_to_serializable(snapshot)
    clean_label = (label or "变更前状态快照").strip()[:120]
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO rpa_project_snapshots (id, project_id, message_id, kind, label, snapshot_json)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            snap_id,
            project_id,
            str(message_id or ""),
            str(kind or "before_ai_apply"),
            clean_label,
            json.dumps(payload, ensure_ascii=False),
        ),
    )
    if max_keep > 0:
        old_rows = cur.execute(
            "SELECT id FROM rpa_project_snapshots WHERE project_id = ? "
            "ORDER BY created_at DESC, rowid DESC LIMIT -1 OFFSET ?",
            (project_id, int(max_keep)),
        ).fetchall()
        for r in old_rows:
            cur.execute("DELETE FROM rpa_project_snapshots WHERE id = ?", (r["id"],))
    conn.commit()
    return snap_id


def list_project_snapshots(
    conn: Any,
    project_id: str,
    limit: int = 20,
) -> List[Dict[str, Any]]:
    """查询项目近期可用快照摘要列表（按时间倒序）。"""
    rows = conn.execute(
        """
        SELECT id, project_id, message_id, kind, label, snapshot_json, created_at
        FROM rpa_project_snapshots
        WHERE project_id = ?
        ORDER BY created_at DESC, rowid DESC
        LIMIT ?
        """,
        (project_id, max(1, min(100, int(limit)))),
    ).fetchall()
    out: List[Dict[str, Any]] = []
    for r in rows:
        snap = _safe_json_loads(r["snapshot_json"], {})
        mf = snap.get("main_flow") if isinstance(snap.get("main_flow"), dict) else {}
        sfs = snap.get("subflows") if isinstance(snap.get("subflows"), dict) else {}
        mods = snap.get("modules") if isinstance(snap.get("modules"), dict) else {}
        out.append(
            {
                "id": str(r["id"]),
                "message_id": str(r["message_id"] or ""),
                "kind": str(r["kind"] or "before_ai_apply"),
                "label": str(r["label"] or ""),
                "created_at": str(r["created_at"] or ""),
                "subflow_count": len(sfs),
                "module_count": len(mods),
                "main_node_count": len(mf.get("nodes") or []) if isinstance(mf, dict) else 0,
            }
        )
    return out


def restore_project_snapshot(
    conn: Any,
    project_id: str,
    snapshot_id: str,
) -> Dict[str, Any]:
    """原子还原项目至指定快照，并在还原前自动保存一份现状备份以便反悔重做。"""
    cur = conn.cursor()
    row = cur.execute(
        "SELECT * FROM rpa_project_snapshots WHERE id = ? AND project_id = ? LIMIT 1",
        (snapshot_id, project_id),
    ).fetchone()
    if not row:
        raise ValueError("未找到对应的项目历史快照")

    target_snap = _safe_json_loads(row["snapshot_json"], {})
    if not isinstance(target_snap, dict) or not isinstance(target_snap.get("subflows"), dict):
        raise ValueError("快照数据已损坏，无法还原")

    # 1. 还原前自动留档当前状态，支持再次撤销
    current_snap = capture_project_snapshot(conn, project_id)
    backup_id = save_project_snapshot(
        conn,
        project_id=project_id,
        snapshot=current_snap,
        kind="before_restore",
        label=f"还原前自动备份（目标：{str(row['label'] or '')[:40]}）",
    )

    # 2. 在同一事务内无损恢复 main_flow、subflows、modules、configs
    main_flow = target_snap.get("main_flow") if isinstance(target_snap.get("main_flow"), dict) else {"nodes": [], "edges": []}
    cur.execute(
        "UPDATE rpa_projects SET main_flow_json = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        (json.dumps(main_flow, ensure_ascii=False), project_id),
    )

    cur.execute("DELETE FROM rpa_subflows WHERE project_id = ?", (project_id,))
    sfs_dict: Dict[str, Any] = target_snap.get("subflows") or {}
    restored_sf_cnt = 0
    for idx, (sid, sf) in enumerate(sfs_dict.items()):
        if not isinstance(sf, dict):
            continue
        cur.execute(
            """
            INSERT INTO rpa_subflows (
                id, project_id, layer_code, name, description, inputs_json, outputs_json,
                sort_order, flow_ir_json, acceptance_status, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            """,
            (
                str(sf.get("id") or sid),
                project_id,
                str(sf.get("layer_code") or "02"),
                str(sf.get("name") or f"sf_restored_{idx}"),
                str(sf.get("description") or ""),
                json.dumps(sf.get("inputs") or [], ensure_ascii=False),
                json.dumps(sf.get("outputs") or [], ensure_ascii=False),
                int(sf.get("sort_order") if sf.get("sort_order") is not None else idx),
                json.dumps(sf.get("flow_ir") or {"nodes": [], "edges": []}, ensure_ascii=False),
                str(sf.get("acceptance_status") or "draft"),
            ),
        )
        restored_sf_cnt += 1

    cur.execute("DELETE FROM rpa_modules WHERE project_id = ?", (project_id,))
    mods_dict: Dict[str, Any] = target_snap.get("modules") or {}
    restored_mod_cnt = 0
    for fname, m in mods_dict.items():
        if not isinstance(m, dict):
            continue
        cur.execute(
            """
            INSERT INTO rpa_modules (id, project_id, filename, summary, code, updated_at)
            VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            """,
            (
                str(m.get("id") or f"rpa_mod_{uuid.uuid4().hex[:12]}"),
                project_id,
                str(m.get("filename") or fname),
                str(m.get("summary") or ""),
                str(m.get("code") or ""),
            ),
        )
        restored_mod_cnt += 1

    cur.execute("DELETE FROM rpa_configs WHERE project_id = ?", (project_id,))
    cfgs_list = target_snap.get("configs_list")
    if not isinstance(cfgs_list, list):
        cfgs_list = list((target_snap.get("configs") or {}).values())
    restored_cfg_cnt = 0
    for c in cfgs_list:
        if not isinstance(c, dict) or not c.get("key_name"):
            continue
        cur.execute(
            """
            INSERT OR IGNORE INTO rpa_configs (id, project_id, kind, section, key_name, default_value, var_type, description, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            """,
            (
                str(c.get("id") or f"rpa_cfg_{uuid.uuid4().hex[:12]}"),
                project_id,
                str(c.get("kind") or "config_ini"),
                str(c.get("section") or "general"),
                str(c.get("key_name") or ""),
                str(c.get("default_value") or ""),
                str(c.get("var_type") or "string"),
                str(c.get("description") or ""),
            ),
        )
        restored_cfg_cnt += 1

    conn.commit()
    return {
        "restored_snapshot_id": snapshot_id,
        "backup_snapshot_id": backup_id,
        "label": str(row["label"] or ""),
        "subflow_count": restored_sf_cnt,
        "module_count": restored_mod_cnt,
        "config_count": restored_cfg_cnt,
    }


def deduplicate_project_subflows(conn: Any, project_id: str) -> Dict[str, Any]:
    """一键合并清理项目内同名重复子流程（含中文旧名映射冲突）并清理冗余双线（先自动存快照可撤销）。"""
    from app.rpa.flow_patcher import prune_redundant_subflow_exception_edges
    from app.rpa.skeleton import normalize_subflow_name

    before_snap = capture_project_snapshot(conn, project_id)
    cur = conn.cursor()
    rows = cur.execute(
        "SELECT * FROM rpa_subflows WHERE project_id = ? ORDER BY sort_order ASC, updated_at ASC",
        (project_id,),
    ).fetchall()

    groups: Dict[str, List[Any]] = {}
    unnormalized_rows: List[Tuple[str, str]] = []
    for r in rows:
        layer_code = str(r["layer_code"] or "02")
        raw_name = str(r["name"] or "")
        ascii_name = normalize_subflow_name(raw_name, layer_code)
        if ascii_name != raw_name.strip():
            unnormalized_rows.append((str(r["id"]), ascii_name))
        norm_key = ascii_name.strip().lower()
        groups.setdefault(norm_key, []).append(r)

    dup_groups = {k: v for k, v in groups.items() if len(v) > 1}
    mf_raw = before_snap.get("main_flow") if isinstance(before_snap.get("main_flow"), dict) else {"nodes": [], "edges": []}
    raw_mf_nodes = [n for n in (mf_raw.get("nodes") or []) if isinstance(n, dict)]
    raw_mf_edges = [e for e in (mf_raw.get("edges") or []) if isinstance(e, dict)]
    pruned_raw_edges = prune_redundant_subflow_exception_edges(raw_mf_nodes, raw_mf_edges)
    has_edge_bloat = len(pruned_raw_edges) < len(raw_mf_edges)
    raw_eids = [str(e.get("id") or "") for e in raw_mf_edges if e.get("id")]
    has_dup_edge_ids = len(raw_eids) > len(set(raw_eids))

    if not dup_groups and not has_edge_bloat and not unnormalized_rows and not has_dup_edge_ids:
        return {
            "removed_count": 0,
            "kept_count": len(rows),
            "backup_snapshot_id": None,
            "removed_names": [],
        }

    backup_id = save_project_snapshot(
        conn,
        project_id=project_id,
        snapshot=before_snap,
        kind="before_dedup",
        label="一键去重与连线规范化前备份",
    )

    wired_ids: Set[str] = set()
    for me in raw_mf_edges:
        for fk in ("source", "source_subflow_id", "target", "target_subflow_id"):
            val = str(me.get(fk) or "").strip()
            if val and val != "start":
                wired_ids.add(val)

    id_remap: Dict[str, str] = {}
    removed_ids: List[str] = []
    removed_names: List[str] = []

    for _norm_name, items in dup_groups.items():
        # 选择保留对象：已验收 > 内部可执行节点最多者（防止误留空壳） > 已在主画布有连线者 > 排序最前
        def _richness_score(row_obj: Any) -> Tuple[int, int]:
            rid = str(row_obj["id"])
            ir = _safe_json_loads(row_obj["flow_ir_json"], {})
            nodes = ir.get("nodes") if isinstance(ir, dict) else []
            non_start = sum(
                1 for n in (nodes or [])
                if isinstance(n, dict) and str(n.get("type") or "").lower() != "start"
            )
            is_verified = 1 if str(row_obj["acceptance_status"] or "") == "verified" else 0
            is_wired = 1 if rid in wired_ids else 0
            return (is_verified * 10000 + non_start * 100 + is_wired, -int(row_obj["sort_order"] or 0))

        keeper = max(items, key=_richness_score)
        keeper_id = str(keeper["id"])
        for it in items:
            it_id = str(it["id"])
            if it_id != keeper_id:
                id_remap[it_id] = keeper_id
                removed_ids.append(it_id)
                removed_names.append(str(it["name"] or it_id))

    for rem_id in removed_ids:
        cur.execute("DELETE FROM rpa_subflows WHERE id = ? AND project_id = ?", (rem_id, project_id))

    removed_set = set(removed_ids)
    for sf_id_u, ascii_name in unnormalized_rows:
        if sf_id_u not in removed_set:
            cur.execute(
                "UPDATE rpa_subflows SET name = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ? AND project_id = ?",
                (ascii_name, sf_id_u, project_id),
            )

    # 重映射 main_flow 节点与连线，并去重同一 subflow_id 节点与重复边
    mf = before_snap.get("main_flow") if isinstance(before_snap.get("main_flow"), dict) else {"nodes": [], "edges": []}
    raw_nodes = [n for n in (mf.get("nodes") or []) if isinstance(n, dict)]
    raw_edges = [e for e in (mf.get("edges") or []) if isinstance(e, dict)]

    node_id_remap: Dict[str, str] = dict(id_remap)
    new_nodes: List[Dict[str, Any]] = []
    seen_sf_ids: Set[str] = set()
    seen_node_ids: Set[str] = set()

    for mn in raw_nodes:
        nid = str(mn.get("id") or "")
        sid = str(mn.get("subflow_id") or "")
        n_kind = str(mn.get("node_kind") or ("subflow" if sid else "logic"))
        if n_kind == "subflow" or sid:
            mapped_sid = id_remap.get(sid or nid, sid or nid)
            if mapped_sid in seen_sf_ids:
                if nid:
                    node_id_remap[nid] = mapped_sid
                continue
            seen_sf_ids.add(mapped_sid)
            mn_copy = dict(mn)
            mn_copy["id"] = mapped_sid
            mn_copy["subflow_id"] = mapped_sid
            mn_copy["node_kind"] = "subflow"
            if nid:
                node_id_remap[nid] = mapped_sid
            new_nodes.append(mn_copy)
            seen_node_ids.add(mapped_sid)
        else:
            if nid in seen_node_ids:
                continue
            seen_node_ids.add(nid)
            new_nodes.append(dict(mn))

    new_edges: List[Dict[str, Any]] = []
    seen_edge_keys: Set[Tuple[str, str, str, str]] = set()
    used_edge_ids: Set[str] = set()
    for e_idx, me in enumerate(raw_edges, start=1):
        s = node_id_remap.get(str(me.get("source") or me.get("source_subflow_id") or ""), str(me.get("source") or me.get("source_subflow_id") or ""))
        t = node_id_remap.get(str(me.get("target") or me.get("target_subflow_id") or ""), str(me.get("target") or me.get("target_subflow_id") or ""))
        spin = str(me.get("source_pin") or "EPin_Flow_Out")
        tpin = str(me.get("target_pin") or "EPin_Flow_In")
        if not s or not t or s == t or s not in seen_node_ids or t not in seen_node_ids:
            continue
        ekey = (s, t, spin, tpin)
        if ekey in seen_edge_keys:
            continue
        seen_edge_keys.add(ekey)
        me_copy = dict(me)
        base_eid = str(me_copy.get("id") or f"me_{e_idx}")
        cand_eid = base_eid
        dup_seq = 2
        while cand_eid in used_edge_ids:
            cand_eid = f"{base_eid}_{dup_seq}"
            dup_seq += 1
        used_edge_ids.add(cand_eid)
        me_copy["id"] = cand_eid
        me_copy["source"] = s
        me_copy["target"] = t
        me_copy["source_subflow_id"] = s
        me_copy["target_subflow_id"] = t
        new_edges.append(me_copy)

    new_edges = prune_redundant_subflow_exception_edges(new_nodes, new_edges)

    cur.execute(
        "UPDATE rpa_projects SET main_flow_json = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        (json.dumps({"nodes": new_nodes, "edges": new_edges}, ensure_ascii=False), project_id),
    )
    conn.commit()
    return {
        "removed_count": len(removed_ids),
        "kept_count": len(rows) - len(removed_ids),
        "backup_snapshot_id": backup_id,
        "removed_names": removed_names,
    }


def _count_line_diff(old_code: str, new_code: str) -> Tuple[int, int]:
    old_lines = old_code.splitlines()
    new_lines = new_code.splitlines()
    matcher = difflib.SequenceMatcher(None, old_lines, new_lines)
    added = 0
    removed = 0
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "insert":
            added += j2 - j1
        elif tag == "delete":
            removed += i2 - i1
        elif tag == "replace":
            removed += i2 - i1
            added += j2 - j1
    return added, removed


def _diff_subflow_ir(
    before_ir: Dict[str, Any],
    after_ir: Dict[str, Any],
) -> Dict[str, Any]:
    b_nodes_raw = [n for n in (before_ir.get("nodes") or []) if isinstance(n, dict)]
    a_nodes_raw = [n for n in (after_ir.get("nodes") or []) if isinstance(n, dict)]

    b_map: Dict[str, Dict[str, Any]] = {str(n.get("id") or ""): n for n in b_nodes_raw if n.get("id")}
    a_map: Dict[str, Dict[str, Any]] = {str(n.get("id") or ""): n for n in a_nodes_raw if n.get("id")}

    added_nodes: List[Dict[str, str]] = []
    modified_nodes: List[Dict[str, Any]] = []
    removed_nodes: List[Dict[str, str]] = []

    for nid, an in a_map.items():
        if nid not in b_map:
            added_nodes.append(
                {
                    "id": nid,
                    "title": str(an.get("title") or nid),
                    "type": str(an.get("type") or ""),
                }
            )
            continue
        bn = b_map[nid]
        changed_fields: List[str] = []
        if str(bn.get("type") or "") != str(an.get("type") or ""):
            changed_fields.append("组件类型")
        if str(bn.get("title") or "") != str(an.get("title") or ""):
            changed_fields.append("标题")
        if str(bn.get("note") or "") != str(an.get("note") or ""):
            changed_fields.append("备注")
        if (bn.get("params") or {}) != (an.get("params") or {}):
            changed_fields.append("参数/代码")
        if changed_fields:
            modified_nodes.append(
                {
                    "id": nid,
                    "title": str(an.get("title") or nid),
                    "changed_fields": changed_fields,
                }
            )

    for nid, bn in b_map.items():
        if nid not in a_map:
            removed_nodes.append(
                {
                    "id": nid,
                    "title": str(bn.get("title") or nid),
                }
            )

    b_edges = [
        (
            str(e.get("source") or ""),
            str(e.get("target") or ""),
            str(e.get("source_pin") or ""),
            str(e.get("target_pin") or ""),
            str(e.get("kind") or "flow"),
        )
        for e in (before_ir.get("edges") or [])
        if isinstance(e, dict)
    ]
    a_edges = [
        (
            str(e.get("source") or ""),
            str(e.get("target") or ""),
            str(e.get("source_pin") or ""),
            str(e.get("target_pin") or ""),
            str(e.get("kind") or "flow"),
        )
        for e in (after_ir.get("edges") or [])
        if isinstance(e, dict)
    ]
    edges_changed = sorted(b_edges) != sorted(a_edges)

    return {
        "added_nodes": added_nodes,
        "modified_nodes": modified_nodes,
        "removed_nodes": removed_nodes,
        "edges_changed": edges_changed,
    }


def compute_sync_manifest(
    before_snap: Dict[str, Any],
    after_snap: Dict[str, Any],
) -> Dict[str, Any]:
    """对比前后快照，生成过滤掉未变化重复输出项的《设计器同步修改清单》。"""
    b_mods = before_snap.get("modules") or {}
    a_mods = after_snap.get("modules") or {}
    modules_changed: List[Dict[str, Any]] = []

    for fname, amod in a_mods.items():
        new_code = str(amod.get("code") or "")
        if fname not in b_mods:
            added_lines = len(new_code.splitlines())
            modules_changed.append(
                {
                    "filename": fname,
                    "bare_name": _bare_mod_name(fname),
                    "action": "added",
                    "added_lines": added_lines,
                    "removed_lines": 0,
                    "summary": str(amod.get("summary") or ""),
                }
            )
        else:
            old_code = str(b_mods[fname].get("code") or "")
            if old_code != new_code:
                added_lines, removed_lines = _count_line_diff(old_code, new_code)
                modules_changed.append(
                    {
                        "filename": fname,
                        "bare_name": _bare_mod_name(fname),
                        "action": "modified",
                        "added_lines": added_lines,
                        "removed_lines": removed_lines,
                        "summary": str(amod.get("summary") or ""),
                    }
                )

    b_sfs = before_snap.get("subflows") or {}
    a_sfs = after_snap.get("subflows") or {}
    subflows_changed: List[Dict[str, Any]] = []

    for sid, asf in a_sfs.items():
        a_ir = asf.get("flow_ir") if isinstance(asf.get("flow_ir"), dict) else {"nodes": [], "edges": []}
        if sid not in b_sfs:
            ir_diff = _diff_subflow_ir({"nodes": [], "edges": []}, a_ir)
            non_start_cnt = sum(
                1
                for n in ir_diff["added_nodes"]
                if str(n.get("type") or "").lower() != "start"
            )
            subflows_changed.append(
                {
                    "subflow_id": sid,
                    "name": str(asf.get("name") or sid),
                    "action": "added",
                    "added_nodes": ir_diff["added_nodes"],
                    "modified_nodes": [],
                    "removed_nodes": [],
                    "edges_changed": True,
                    "sync_hint": f"新建子流程 {asf.get('name')}（含 {non_start_cnt} 个节点）",
                }
            )
        else:
            bsf = b_sfs[sid]
            b_ir = bsf.get("flow_ir") if isinstance(bsf.get("flow_ir"), dict) else {"nodes": [], "edges": []}
            ir_diff = _diff_subflow_ir(b_ir, a_ir)
            contract_changed = (
                str(bsf.get("name") or "") != str(asf.get("name") or "")
                or str(bsf.get("description") or "") != str(asf.get("description") or "")
                or (bsf.get("inputs") or []) != (asf.get("inputs") or [])
                or (bsf.get("outputs") or []) != (asf.get("outputs") or [])
            )
            if (
                ir_diff["added_nodes"]
                or ir_diff["modified_nodes"]
                or ir_diff["removed_nodes"]
                or ir_diff["edges_changed"]
                or contract_changed
            ):
                hint_parts: List[str] = []
                if ir_diff["added_nodes"]:
                    hint_parts.append(f"+{len(ir_diff['added_nodes'])}节点")
                if ir_diff["modified_nodes"]:
                    hint_parts.append(f"改{len(ir_diff['modified_nodes'])}节点")
                if ir_diff["removed_nodes"]:
                    hint_parts.append(f"-{len(ir_diff['removed_nodes'])}节点")
                if ir_diff["edges_changed"]:
                    hint_parts.append("连线调整")
                if not hint_parts and contract_changed:
                    hint_parts.append("契约/备注更新")
                subflows_changed.append(
                    {
                        "subflow_id": sid,
                        "name": str(asf.get("name") or sid),
                        "action": "modified",
                        "added_nodes": ir_diff["added_nodes"],
                        "modified_nodes": ir_diff["modified_nodes"],
                        "removed_nodes": ir_diff["removed_nodes"],
                        "edges_changed": ir_diff["edges_changed"],
                        "sync_hint": "、".join(hint_parts),
                    }
                )

    b_cfgs = before_snap.get("configs") or {}
    a_cfgs = after_snap.get("configs") or {}
    configs_changed: List[Dict[str, str]] = []
    for k, acfg in a_cfgs.items():
        if k not in b_cfgs:
            configs_changed.append(
                {
                    "kind": acfg["kind"],
                    "section": acfg["section"],
                    "key_name": acfg["key_name"],
                    "action": "added",
                    "default_value": acfg["default_value"],
                    "description": acfg["description"],
                }
            )
        else:
            bcfg = b_cfgs[k]
            if (
                bcfg.get("default_value") != acfg.get("default_value")
                or bcfg.get("description") != acfg.get("description")
            ):
                configs_changed.append(
                    {
                        "kind": acfg["kind"],
                        "section": acfg["section"],
                        "key_name": acfg["key_name"],
                        "action": "modified",
                        "default_value": acfg["default_value"],
                        "description": acfg["description"],
                    }
                )

    b_mf = before_snap.get("main_flow") or {}
    a_mf = after_snap.get("main_flow") or {}
    main_flow_changed = json.dumps(b_mf, sort_keys=True, ensure_ascii=False) != json.dumps(
        a_mf, sort_keys=True, ensure_ascii=False
    )
    main_flow_summary = ""
    if main_flow_changed:
        a_cnt = len(a_mf.get("nodes") or []) if isinstance(a_mf, dict) else 0
        e_cnt = len(a_mf.get("edges") or []) if isinstance(a_mf, dict) else 0
        main_flow_summary = f"Main 主画布架构已更新（共 {a_cnt} 个主干节点 / {e_cnt} 条连线）"

    total_items = (
        len(modules_changed)
        + len(subflows_changed)
        + len(configs_changed)
        + (1 if main_flow_changed else 0)
    )
    has_changes = total_items > 0

    parts: List[str] = []
    if modules_changed:
        parts.append(f"{len(modules_changed)} 个 Python 模块")
    if subflows_changed:
        parts.append(f"{len(subflows_changed)} 个子流程")
    if configs_changed:
        parts.append(f"{len(configs_changed)} 项配置")
    if main_flow_changed:
        parts.append("Main 主画布架构")

    summary_text = (
        f"本次实际变更：{'、'.join(parts)}，请按清单同步至艺赛旗设计器（或直接导出原生工程）"
        if has_changes
        else "本次回复未引起模块/画布代码实值变化（已自动过滤重复输出）"
    )

    return {
        "has_changes": has_changes,
        "total_items": total_items,
        "modules_changed": modules_changed,
        "subflows_changed": subflows_changed,
        "configs_changed": configs_changed,
        "main_flow_changed": main_flow_changed,
        "main_flow_summary": main_flow_summary,
        "summary_text": summary_text,
    }
