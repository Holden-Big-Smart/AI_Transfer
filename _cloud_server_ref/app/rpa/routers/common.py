# -*- coding: utf-8 -*-
"""RPA 子路由公共数据映射、权限校验、Flow IR 落库与密钥解密辅助模块（Python 3.8 兼容）。"""

import json
import sqlite3
import uuid
from typing import Any, Dict, List, Optional, Set, Tuple

from fastapi import HTTPException

from app.database import get_db
from app.rpa.agy_parser import extract_python_modules_from_response
from app.rpa.component_registry import COMPONENT_SPECS
from app.rpa.flow_patcher import (
    apply_main_flow_patch,
    apply_subflow_patch,
    match_existing_subflow_id,
    merge_main_architecture_safely,
    merge_subflow_ir_safely,
)
from app.rpa.kb_engine import (
    VALID_KB_LAYERS,
    VALID_KB_STATUSES,
    bump_kb_version,
    evaluate_kb_quality_gate,
    sanitize_kb_content,
)
from app.rpa.llm_providers import mask_api_key
from app.rpa.prompts import STAGE_LABELS
from app.rpa.secret_crypto import decrypt_secret
from app.rpa.skeleton import (
    build_default_main_flow,
    ensure_subflow_start_node,
    normalize_config_filename,
    normalize_flow_edges_pins,
    normalize_subflow_name,
)
from app.utils.security import is_any_admin

_VALID_STAGES: Set[str] = set(STAGE_LABELS.keys())
_VALID_CONFIG_KINDS: Set[str] = {"config_ini", "cloud_var", "node_ptag", "self_var"}
_VALID_ACCEPTANCE: Set[str] = {"draft", "verified"}


def _row_to_project(row: sqlite3.Row) -> Dict[str, Any]:
    keys = row.keys()
    try:
        ledger = json.loads(row["requirements_ledger_json"] or "{}")
    except Exception:
        ledger = {}
    try:
        raw_mf = row["main_flow_json"] if "main_flow_json" in keys else "{}"
        main_flow = json.loads(raw_mf or "{}")
    except Exception:
        main_flow = {}
    try:
        raw_probe = row["env_probe_report_json"] if "env_probe_report_json" in keys else "{}"
        env_probe_report = json.loads(raw_probe or "{}")
    except Exception:
        env_probe_report = {}
    raw_cfg_fname = str(row["config_filename"] or "").strip() if "config_filename" in keys else ""
    cfg_fname = normalize_config_filename(str(row["name"] or ""), raw_cfg_fname)
    return {
        "id": row["id"],
        "owner_user_id": row["owner_user_id"],
        "owner_name": row["owner_name"],
        "name": row["name"],
        "description": row["description"],
        "pro_dir": row["pro_dir"],
        "config_filename": cfg_fname,
        "stage": row["stage"],
        "agy_conversation_id": row["agy_conversation_id"],
        "requirements_ledger": ledger,
        "main_flow": main_flow if isinstance(main_flow, dict) else {},
        "env_probe_report": env_probe_report if isinstance(env_probe_report, dict) else {},
        "target_agent_id": str(row["target_agent_id"] or "") if "target_agent_id" in keys else "",
        "autonomy_mode": (
            str(row["autonomy_mode"] or "segmented") if "autonomy_mode" in keys else "segmented"
        ),
        "run_engine": (
            str(row["run_engine"] or "studio") if "run_engine" in keys else "studio"
        ),
        "studio_reload_mode": (
            str(row["studio_reload_mode"] or "manual_prompt") if "studio_reload_mode" in keys else "manual_prompt"
        ),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _row_to_run_record(row: sqlite3.Row) -> Dict[str, Any]:
    try:
        last_step = json.loads(row["last_step_json"] or "{}")
    except Exception:
        last_step = {}
    try:
        evidence_files = json.loads(row["evidence_files_json"] or "[]")
    except Exception:
        evidence_files = []
    return {
        "id": row["id"],
        "project_id": row["project_id"],
        "agent_id": row["agent_id"],
        "entry_flow": row["entry_flow"],
        "autonomy_mode": row["autonomy_mode"],
        "round_no": int(row["round_no"] or 1),
        "status": row["status"],
        "returncode": int(row["returncode"] if row["returncode"] is not None else -1),
        "last_step": last_step if isinstance(last_step, dict) else None,
        "stdout": row["stdout_text"],
        "stderr": row["stderr_text"],
        "traceback": row["traceback_text"],
        "screenshot_b64": row["screenshot_b64"],
        "evidence_files": evidence_files if isinstance(evidence_files, list) else [],
        "main_py_excerpt": (
            str(row["main_py_excerpt"] or "") if "main_py_excerpt" in row.keys() else ""
        ),
        "duration_ms": float(row["duration_ms"] or 0.0),
        "created_at": row["created_at"],
    }


def _row_to_sit_execution(row: sqlite3.Row) -> Dict[str, Any]:
    try:
        results = json.loads(row["results_json"] or "[]")
    except Exception:
        results = []
    try:
        evidence = json.loads(row["evidence_json"] or "{}")
    except Exception:
        evidence = {}
    return {
        "id": row["id"],
        "project_id": row["project_id"],
        "agent_id": row["agent_id"],
        "status": row["status"],
        "total_cases": int(row["total_cases"] or 0),
        "passed_cases": int(row["passed_cases"] or 0),
        "failed_cases": int(row["failed_cases"] or 0),
        "blocked_cases": int(row["blocked_cases"] or 0),
        "results": results if isinstance(results, list) else [],
        "evidence": evidence if isinstance(evidence, dict) else {},
        "created_at": row["created_at"],
    }


def _row_to_subflow(row: sqlite3.Row) -> Dict[str, Any]:
    try:
        ir = json.loads(row["flow_ir_json"] or "{}")
    except Exception:
        ir = {}
    keys = row.keys()
    desc = str(row["description"] or "") if "description" in keys else ""
    try:
        inputs = json.loads((row["inputs_json"] if "inputs_json" in keys else "[]") or "[]")
    except Exception:
        inputs = []
    try:
        outputs = json.loads((row["outputs_json"] if "outputs_json" in keys else "[]") or "[]")
    except Exception:
        outputs = []
    raw_name = str(row["name"] or "子流程")
    safe_name = normalize_subflow_name(raw_name, str(row["layer_code"] or "02"))
    normalized_ir = ensure_subflow_start_node(ir, fallback_name=safe_name)
    return {
        "id": row["id"],
        "project_id": row["project_id"],
        "layer_code": row["layer_code"],
        "name": safe_name,
        "description": desc,
        "inputs": inputs if isinstance(inputs, list) else [],
        "outputs": outputs if isinstance(outputs, list) else [],
        "sort_order": row["sort_order"],
        "flow_ir": normalized_ir,
        "acceptance_status": row["acceptance_status"],
        "updated_at": row["updated_at"],
    }


def _ensure_main_flow(
    raw_main_flow: Optional[Dict[str, Any]],
    subflows: List[Dict[str, Any]],
    auto_append_missing_subflows: bool = True,
) -> Dict[str, Any]:
    """规范化顶层 Main 主编排画布（保留 start 入口、subflow 卡片、logic 逻辑组件与所有连线）。"""
    if (
        not isinstance(raw_main_flow, dict)
        or not isinstance(raw_main_flow.get("nodes"), list)
        or len(raw_main_flow["nodes"]) == 0
    ):
        return build_default_main_flow(subflows)

    valid_sf_ids = {str(s["id"]) for s in subflows}
    nodes: List[Dict[str, Any]] = []
    seen_sf: set = set()
    valid_node_ids: set = set()
    alias_map: Dict[str, str] = {}
    has_start = False

    for raw_n in raw_main_flow.get("nodes") or []:
        if not isinstance(raw_n, dict):
            continue
        pos = raw_n.get("pos") if isinstance(raw_n.get("pos"), dict) else {}
        n_kind = str(raw_n.get("node_kind") or "").strip().lower()
        n_type = str(raw_n.get("type") or "").strip()
        nid = str(raw_n.get("id") or "")

        if n_kind == "start" or n_type.lower() == "start" or nid == "start":
            if has_start:
                continue
            has_start = True
            start_id = nid or "start"
            nodes.append(
                {
                    "id": start_id,
                    "node_kind": "start",
                    "type": "start",
                    "title": str(raw_n.get("title") or "开始"),
                    "pos": {
                        "x": float(pos.get("x") if pos.get("x") is not None else 20),
                        "y": float(pos.get("y") if pos.get("y") is not None else 145),
                    },
                }
            )
            valid_node_ids.add(start_id)
            alias_map["start"] = start_id
            continue

        if n_kind == "logic":
            if not nid or n_type not in COMPONENT_SPECS:
                continue
            nodes.append(
                {
                    "id": nid,
                    "node_kind": "logic",
                    "type": n_type,
                    "title": str(raw_n.get("title") or COMPONENT_SPECS[n_type]["default_title"]),
                    "note": str(raw_n.get("note") or ""),
                    "params": dict(raw_n.get("params") or {}) if isinstance(raw_n.get("params"), dict) else {},
                    "pos": {
                        "x": float(pos.get("x") if pos.get("x") is not None else 260),
                        "y": float(pos.get("y") if pos.get("y") is not None else 140),
                    },
                }
            )
            valid_node_ids.add(nid)
            alias_map[nid] = nid
            continue

        # subflow 卡片（兼容旧格式无 node_kind）
        sf_id = str(raw_n.get("subflow_id") or "")
        if sf_id not in valid_sf_ids or sf_id in seen_sf:
            continue
        seen_sf.add(sf_id)
        out_id = sf_id
        nodes.append(
            {
                "id": out_id,
                "node_kind": "subflow",
                "subflow_id": sf_id,
                "pos": {
                    "x": float(pos.get("x") if pos.get("x") is not None else 220),
                    "y": float(pos.get("y") if pos.get("y") is not None else 130),
                },
            }
        )
        valid_node_ids.add(out_id)
        alias_map[sf_id] = out_id
        alias_map[f"m_{sf_id}"] = out_id
        if nid:
            alias_map[nid] = out_id

    if not has_start:
        nodes.insert(
            0,
            {
                "id": "start",
                "node_kind": "start",
                "type": "start",
                "title": "开始",
                "pos": {"x": 20, "y": 145},
            },
        )
        valid_node_ids.add("start")
        alias_map["start"] = "start"

    if auto_append_missing_subflows:
        for idx, sf in enumerate(subflows):
            sf_id = str(sf["id"])
            if sf_id not in seen_sf:
                nodes.append(
                    {
                        "id": sf_id,
                        "node_kind": "subflow",
                        "subflow_id": sf_id,
                        "pos": {"x": 220 + (len(nodes) + idx) * 300, "y": 130},
                    }
                )
                seen_sf.add(sf_id)
                valid_node_ids.add(sf_id)
                alias_map[sf_id] = sf_id
                alias_map[f"m_{sf_id}"] = sf_id

    edges: List[Dict[str, Any]] = []
    seen_edge_keys: Set[Tuple[str, str, str, str]] = set()
    used_eids: Set[str] = set()
    for idx, e in enumerate(raw_main_flow.get("edges") or []):
        if not isinstance(e, dict):
            continue
        raw_src = str(e.get("source") or e.get("source_subflow_id") or "")
        raw_tgt = str(e.get("target") or e.get("target_subflow_id") or "")
        src = alias_map.get(raw_src, raw_src)
        tgt = alias_map.get(raw_tgt, raw_tgt)
        if src in valid_node_ids and tgt in valid_node_ids and src != tgt:
            spin = str(e.get("source_pin") or "EPin_Flow_Out")
            tpin = str(e.get("target_pin") or "EPin_Flow_In")
            ekey = (src, tgt, spin, tpin)
            if ekey in seen_edge_keys:
                continue
            seen_edge_keys.add(ekey)
            base_eid = str(e.get("id") or f"me_{idx + 1}")
            cand_eid = base_eid
            dup_seq = 2
            while cand_eid in used_eids:
                cand_eid = f"{base_eid}_{dup_seq}"
                dup_seq += 1
            used_eids.add(cand_eid)
            edges.append(
                {
                    "id": cand_eid,
                    "source": src,
                    "target": tgt,
                    "source_subflow_id": src,
                    "target_subflow_id": tgt,
                    "source_pin": spin,
                    "target_pin": tpin,
                    "kind": str(e.get("kind") or "flow"),
                    "data_contract": str(e.get("data_contract") or ""),
                }
            )
    edges = normalize_flow_edges_pins(nodes, edges)
    return {"nodes": nodes, "edges": edges}


def _row_to_config(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "project_id": row["project_id"],
        "kind": row["kind"],
        "section": row["section"],
        "key_name": row["key_name"],
        "default_value": row["default_value"],
        "var_type": row["var_type"],
        "description": row["description"],
        "updated_at": row["updated_at"],
    }


def _row_to_module(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "project_id": row["project_id"],
        "filename": row["filename"],
        "summary": row["summary"],
        "code": row["code"],
        "updated_at": row["updated_at"],
    }


def _row_to_ui_element(row: sqlite3.Row) -> Dict[str, Any]:
    try:
        ctrl_path = json.loads(row["control_path_json"] or "[]")
    except Exception:
        ctrl_path = []
    return {
        "id": row["id"],
        "project_id": row["project_id"],
        "name": row["name"],
        "process_name": row["process_name"],
        "window_class": row["window_class"],
        "window_title": row["window_title"],
        "control_path": ctrl_path,
        "notes": row["notes"],
        "updated_at": row["updated_at"],
    }


def _row_to_message(row: sqlite3.Row) -> Dict[str, Any]:
    try:
        meta = json.loads(row["meta_json"] or "{}")
    except Exception:
        meta = {}
    return {
        "id": row["id"],
        "project_id": row["project_id"],
        "user_id": row["user_id"],
        "stage": row["stage"],
        "role": row["role"],
        "content": row["content"],
        "meta": meta,
        "seq_no": row["seq_no"],
        "created_at": row["created_at"],
    }


def _row_to_kb_asset(row: sqlite3.Row) -> Dict[str, Any]:
    try:
        tags = json.loads(row["tags_json"] or "[]")
    except Exception:
        tags = []
    try:
        content = json.loads(row["content_json"] or "{}")
    except Exception:
        content = {}
    return {
        "id": row["id"],
        "layer": row["layer"],
        "name": row["name"],
        "summary": row["summary"],
        "tags": tags if isinstance(tags, list) else [],
        "content": content if isinstance(content, dict) else {},
        "status": row["status"],
        "use_count": int(row["use_count"] or 0),
        "current_version": row["current_version"],
        "owner_user_id": row["owner_user_id"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _row_to_kb_version(row: sqlite3.Row) -> Dict[str, Any]:
    try:
        content = json.loads(row["content_json"] or "{}")
    except Exception:
        content = {}
    return {
        "id": row["id"],
        "asset_id": row["asset_id"],
        "version": row["version"],
        "changelog": row["changelog"],
        "content": content if isinstance(content, dict) else {},
        "author_user_id": row["author_user_id"],
        "created_at": row["created_at"],
    }


def _load_kb_assets(
    conn: sqlite3.Connection,
    layer: Optional[str] = None,
    status_filter: Optional[str] = None,
) -> List[Dict[str, Any]]:
    cur = conn.cursor()
    clauses: List[str] = []
    params: List[Any] = []
    if layer and layer in VALID_KB_LAYERS:
        clauses.append("layer = ?")
        params.append(layer)
    if status_filter and status_filter in VALID_KB_STATUSES:
        clauses.append("status = ?")
        params.append(status_filter)
    where_sql = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    rows = cur.execute(
        f"SELECT * FROM rpa_kb_assets{where_sql} ORDER BY updated_at DESC",
        tuple(params),
    ).fetchall()
    return [_row_to_kb_asset(r) for r in rows]


def _upsert_kb_asset_record(
    conn: sqlite3.Connection,
    layer: str,
    name: str,
    summary: str,
    tags: List[str],
    content: Dict[str, Any],
    owner_user_id: str,
    user_confirmed: bool = False,
    changelog: str = "初始入库",
) -> Dict[str, Any]:
    """清洗、门禁评估并按 (layer, name) 幂等写入/递增版本至 rpa_kb_assets 与 rpa_kb_versions。"""
    sanitized, replacements = sanitize_kb_content(layer, content)
    gate = evaluate_kb_quality_gate(layer, sanitized, user_confirmed=user_confirmed)
    target_status = gate["target_status"]
    clean_tags = [str(t).strip() for t in (tags or []) if str(t).strip()][:12]
    clean_name = name.strip()
    clean_summary = (summary or "").strip()[:400]

    cur = conn.cursor()
    existing = cur.execute(
        "SELECT * FROM rpa_kb_assets WHERE layer = ? AND name = ? LIMIT 1",
        (layer, clean_name),
    ).fetchone()

    content_str = json.dumps(sanitized, ensure_ascii=False)
    tags_str = json.dumps(clean_tags, ensure_ascii=False)

    if existing:
        asset_id = existing["id"]
        next_ver = bump_kb_version(existing["current_version"])
        cur.execute(
            """
            UPDATE rpa_kb_assets
            SET summary = ?, tags_json = ?, content_json = ?, status = ?,
                current_version = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (
                clean_summary or existing["summary"],
                tags_str,
                content_str,
                target_status,
                next_ver,
                asset_id,
            ),
        )
        cur.execute(
            """
            INSERT INTO rpa_kb_versions (id, asset_id, version, changelog, content_json, author_user_id)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                f"rpa_kbv_{uuid.uuid4().hex[:12]}",
                asset_id,
                next_ver,
                changelog[:300],
                content_str,
                owner_user_id,
            ),
        )
    else:
        asset_id = f"rpa_kb_{uuid.uuid4().hex[:12]}"
        cur.execute(
            """
            INSERT INTO rpa_kb_assets (
                id, layer, name, summary, tags_json, content_json, status, use_count, current_version, owner_user_id
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, 0, '1.0', ?)
            """,
            (
                asset_id,
                layer,
                clean_name,
                clean_summary,
                tags_str,
                content_str,
                target_status,
                owner_user_id,
            ),
        )
        cur.execute(
            """
            INSERT INTO rpa_kb_versions (id, asset_id, version, changelog, content_json, author_user_id)
            VALUES (?, ?, '1.0', ?, ?, ?)
            """,
            (
                f"rpa_kbv_{uuid.uuid4().hex[:12]}",
                asset_id,
                changelog[:300],
                content_str,
                owner_user_id,
            ),
        )

    conn.commit()
    saved_row = cur.execute("SELECT * FROM rpa_kb_assets WHERE id = ?", (asset_id,)).fetchone()
    return {
        "asset": _row_to_kb_asset(saved_row),
        "sanitized_replacements": replacements,
        "quality_gate": gate,
    }


def _get_project_or_404(
    conn: sqlite3.Connection,
    project_id: str,
    current_user: Dict[str, Any],
) -> sqlite3.Row:
    cur = conn.cursor()
    row = cur.execute("SELECT * FROM rpa_projects WHERE id = ?", (project_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="RPA 项目不存在")
    if not is_any_admin(current_user) and row["owner_user_id"] != current_user.get("id"):
        raise HTTPException(status_code=403, detail="无权访问该 RPA 项目")
    return row


def _normalize_module_filename(raw: str) -> str:
    clean = (raw or "").strip().replace("\\", "/")
    while clean.startswith("./"):
        clean = clean[2:]
    clean = clean.lstrip("/")
    if not clean or ".." in clean:
        raise HTTPException(status_code=400, detail="非法模块文件名")
    if not clean.startswith("modules/"):
        clean = f"modules/{clean}"
    if not clean.endswith(".py"):
        clean = f"{clean}.py"
    return clean


def _apply_flow_ir_updates(
    conn: sqlite3.Connection,
    project_id: str,
    target_subflow_id: Optional[str],
    flow_ir_payload: Dict[str, Any],
    raw_response: str = "",
) -> Dict[str, Any]:
    """将 AI 输出的 Flow IR 自动应用到子流程画布、Python 模块与双层参数账本。"""
    cur = conn.cursor()
    updated_subflow_id: Optional[str] = None
    updated_subflow_ids: List[str] = []
    updated_main_arch: bool = False
    upserted_modules: List[str] = []
    upserted_configs: List[str] = []

    subflow_patch = flow_ir_payload.get("subflow_patch")
    subflow_data = flow_ir_payload.get("subflow")
    subflows_patch_list = flow_ir_payload.get("subflows_patch")
    subflows_list = flow_ir_payload.get("subflows")

    def _resolve_target_subflow_row(candidate_obj: Optional[Dict[str, Any]]) -> Any:
        explicit_sf_id = str((candidate_obj or {}).get("subflow_id") or "").strip()
        explicit_sf_name = str((candidate_obj or {}).get("name") or "").strip()
        all_rows = cur.execute(
            "SELECT * FROM rpa_subflows WHERE project_id = ? ORDER BY sort_order ASC",
            (project_id,),
        ).fetchall()
        all_list = [_row_to_subflow(r) for r in all_rows]
        matched_id = match_existing_subflow_id(
            explicit_sf_name,
            "",
            all_list,
            explicit_id=explicit_sf_id or (target_subflow_id or ""),
        )
        if matched_id:
            for r in all_rows:
                if str(r["id"]) == matched_id:
                    return r
        return all_rows[0] if all_rows else None

    def _apply_one_subflow_patch(patch_obj: Dict[str, Any]) -> None:
        nonlocal updated_subflow_id
        sf_row = _resolve_target_subflow_row(patch_obj)
        if not sf_row:
            return
        try:
            existing_ir = json.loads(sf_row["flow_ir_json"] or "{}")
        except Exception:
            existing_ir = {}
        patched_sf = apply_subflow_patch(
            existing_ir=existing_ir,
            patch=patch_obj,
            fallback_name=str(sf_row["name"] or "subflow"),
        )
        cur.execute(
            "UPDATE rpa_subflows SET flow_ir_json = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (json.dumps(patched_sf, ensure_ascii=False), sf_row["id"]),
        )
        sid_str = str(sf_row["id"])
        updated_subflow_id = updated_subflow_id or sid_str
        if sid_str not in updated_subflow_ids:
            updated_subflow_ids.append(sid_str)

    def _apply_one_subflow_full(sf_obj: Dict[str, Any]) -> None:
        nonlocal updated_subflow_id
        sf_row = _resolve_target_subflow_row(sf_obj)
        if not sf_row:
            return
        try:
            existing_ir = json.loads(sf_row["flow_ir_json"] or "{}")
        except Exception:
            existing_ir = {}
        normalized_sf = merge_subflow_ir_safely(
            existing_ir=existing_ir,
            incoming_ir=sf_obj,
            fallback_name=str(sf_row["name"] or "subflow"),
        )
        cur.execute(
            "UPDATE rpa_subflows SET flow_ir_json = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (json.dumps(normalized_sf, ensure_ascii=False), sf_row["id"]),
        )
        sid_str = str(sf_row["id"])
        updated_subflow_id = updated_subflow_id or sid_str
        if sid_str not in updated_subflow_ids:
            updated_subflow_ids.append(sid_str)

    if isinstance(subflow_patch, dict):
        _apply_one_subflow_patch(subflow_patch)
    elif isinstance(subflow_data, dict) and isinstance(subflow_data.get("nodes"), list):
        _apply_one_subflow_full(subflow_data)

    if isinstance(subflows_patch_list, list):
        for sp in subflows_patch_list:
            if isinstance(sp, dict):
                _apply_one_subflow_patch(sp)
    if isinstance(subflows_list, list):
        for sfull in subflows_list:
            if isinstance(sfull, dict) and isinstance(sfull.get("nodes"), list):
                _apply_one_subflow_full(sfull)

    py_modules = extract_python_modules_from_response(raw_response, flow_ir_payload)
    for mod in py_modules:
        try:
            fname = _normalize_module_filename(str(mod.get("filename") or ""))
        except HTTPException:
            continue
        code = str(mod.get("code") or "")
        if not code.strip():
            continue
        summary = str(mod.get("summary") or "")[:300]
        mod_id = f"rpa_mod_{uuid.uuid4().hex[:12]}"
        cur.execute(
            """
            INSERT INTO rpa_modules (id, project_id, filename, summary, code, updated_at)
            VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(project_id, filename) DO UPDATE SET
                summary = excluded.summary,
                code = excluded.code,
                updated_at = CURRENT_TIMESTAMP
            """,
            (mod_id, project_id, fname, summary, code),
        )
        upserted_modules.append(fname)

    proj_updates = flow_ir_payload.get("project_updates")
    if isinstance(proj_updates, dict):
        for ck in proj_updates.get("config_keys") or []:
            if not isinstance(ck, dict) or not ck.get("key"):
                continue
            sec = str(ck.get("section") or "general").strip()
            kname = str(ck.get("key")).strip()
            dval = str(ck.get("default") or "")
            desc = str(ck.get("desc") or "")
            cid = f"rpa_cfg_{uuid.uuid4().hex[:12]}"
            cur.execute(
                """
                INSERT INTO rpa_configs (id, project_id, kind, section, key_name, default_value, var_type, description, updated_at)
                VALUES (?, ?, 'config_ini', ?, ?, ?, 'string', ?, CURRENT_TIMESTAMP)
                ON CONFLICT(project_id, kind, section, key_name) DO UPDATE SET
                    default_value = CASE WHEN rpa_configs.default_value = '' THEN excluded.default_value ELSE rpa_configs.default_value END,
                    description = CASE WHEN excluded.description != '' THEN excluded.description ELSE rpa_configs.description END,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (cid, project_id, sec, kname, dval, desc),
            )
            upserted_configs.append(f"{sec}.{kname}")

        for cv in proj_updates.get("cloud_vars") or []:
            if not isinstance(cv, dict) or not cv.get("name"):
                continue
            kname = str(cv.get("name")).strip()
            vtype = str(cv.get("var_type") or "string").strip()
            desc = str(cv.get("desc") or "")
            cid = f"rpa_cfg_{uuid.uuid4().hex[:12]}"
            cur.execute(
                """
                INSERT INTO rpa_configs (id, project_id, kind, section, key_name, default_value, var_type, description, updated_at)
                VALUES (?, ?, 'cloud_var', 'credential', ?, '', ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(project_id, kind, section, key_name) DO UPDATE SET
                    var_type = excluded.var_type,
                    description = CASE WHEN excluded.description != '' THEN excluded.description ELSE rpa_configs.description END,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (cid, project_id, kname, vtype, desc),
            )
            upserted_configs.append(kname)

        for sv in proj_updates.get("self_vars") or []:
            if not isinstance(sv, dict) or not sv.get("name"):
                continue
            kname = str(sv.get("name")).strip()
            vtype = str(sv.get("var_type") or "object").strip()
            dval = str(sv.get("default") or sv.get("default_value") or "dict").strip()
            desc = str(sv.get("desc") or "").strip()
            cid = f"rpa_cfg_{uuid.uuid4().hex[:12]}"
            cur.execute(
                """
                INSERT INTO rpa_configs (id, project_id, kind, section, key_name, default_value, var_type, description, updated_at)
                VALUES (?, ?, 'self_var', 'runtime', ?, ?, ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(project_id, kind, section, key_name) DO UPDATE SET
                    var_type = excluded.var_type,
                    description = CASE WHEN excluded.description != '' THEN excluded.description ELSE rpa_configs.description END,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (cid, project_id, kname, dval, vtype, desc),
            )
            upserted_configs.append(kname)

    def _load_existing_main_and_sfs() -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
        proj_r = cur.execute(
            "SELECT main_flow_json FROM rpa_projects WHERE id = ?",
            (project_id,),
        ).fetchone()
        try:
            ex_mf = json.loads((proj_r["main_flow_json"] if proj_r else "") or "{}")
        except Exception:
            ex_mf = {}
        if not isinstance(ex_mf, dict):
            ex_mf = {}
        sf_list = [
            _row_to_subflow(r)
            for r in cur.execute(
                "SELECT * FROM rpa_subflows WHERE project_id = ? ORDER BY sort_order ASC, updated_at ASC",
                (project_id,),
            ).fetchall()
        ]
        return _ensure_main_flow(ex_mf, sf_list, auto_append_missing_subflows=False), sf_list

    main_patch = flow_ir_payload.get("main_flow_patch")
    if isinstance(main_patch, dict):
        ex_mf_before, existing_sfs = _load_existing_main_and_sfs()
        explicit_remove_ids: Set[str] = {
            str(x).strip()
            for x in (main_patch.get("remove_node_ids") or [])
            if str(x).strip()
        }
        wired_ids: Set[str] = set()
        for e in ex_mf_before.get("edges") or []:
            if isinstance(e, dict):
                for fk in ("source", "target", "source_subflow_id", "target_subflow_id"):
                    val = str(e.get(fk) or "").strip()
                    if val and val != "start":
                        wired_ids.add(val)

        def _sf_priority(sf_item: Dict[str, Any]) -> Tuple[int, int]:
            sid = str(sf_item["id"])
            not_removed = 0 if sid in explicit_remove_ids else 1
            is_wired = 1 if sid in wired_ids else 0
            is_ver = 1 if str(sf_item.get("acceptance_status") or "") == "verified" else 0
            ir_nodes = (sf_item.get("flow_ir") or {}).get("nodes") or []
            non_start = sum(1 for n in ir_nodes if isinstance(n, dict) and str(n.get("type") or "").lower() != "start")
            return (
                not_removed * 100000 + is_wired * 10000 + is_ver * 1000 + non_start,
                -int(sf_item.get("sort_order") or 0),
            )

        name_to_id: Dict[str, str] = {}
        for es in sorted(existing_sfs, key=_sf_priority, reverse=True):
            sid = str(es["id"])
            sname = str(es["name"])
            name_to_id.setdefault(sname, sid)
            norm_s = normalize_subflow_name(sname, str(es.get("layer_code") or "02"))
            name_to_id.setdefault(norm_s, sid)
            if sname.lower().startswith("sf_"):
                name_to_id.setdefault(sname[3:], sid)

        for idx, ins in enumerate(main_patch.get("insert_subflows") or []):
            if not isinstance(ins, dict) or not (ins.get("name") or ins.get("subflow_id")):
                continue
            raw_name = str(ins.get("name") or "").strip()
            layer_code = str(ins.get("layer_code") or "02").strip()[:8]
            matched_id = match_existing_subflow_id(
                raw_name,
                layer_code,
                [s for s in existing_sfs if str(s["id"]) not in explicit_remove_ids] or existing_sfs,
                explicit_id=str(ins.get("subflow_id") or ""),
            )
            if matched_id:
                if ins.get("description") or ins.get("inputs") or ins.get("outputs"):
                    cur.execute(
                        """
                        UPDATE rpa_subflows
                        SET description = CASE WHEN ? != '' THEN ? ELSE description END,
                            inputs_json = CASE WHEN ? != '[]' THEN ? ELSE inputs_json END,
                            outputs_json = CASE WHEN ? != '[]' THEN ? ELSE outputs_json END,
                            updated_at = CURRENT_TIMESTAMP
                        WHERE id = ?
                        """,
                        (
                            str(ins.get("description") or "").strip()[:500],
                            str(ins.get("description") or "").strip()[:500],
                            json.dumps(ins.get("inputs") or [], ensure_ascii=False),
                            json.dumps(ins.get("inputs") or [], ensure_ascii=False),
                            json.dumps(ins.get("outputs") or [], ensure_ascii=False),
                            json.dumps(ins.get("outputs") or [], ensure_ascii=False),
                            matched_id,
                        ),
                    )
                if raw_name:
                    name_to_id.setdefault(raw_name, matched_id)
            else:
                sf_name = normalize_subflow_name(raw_name, layer_code)
                new_sf_id = f"rpa_sf_{uuid.uuid4().hex[:12]}"
                desc = str(ins.get("description") or "").strip()[:500]
                ins_list = ins.get("inputs") if isinstance(ins.get("inputs"), list) else []
                outs_list = ins.get("outputs") if isinstance(ins.get("outputs"), list) else []
                init_ir = ensure_subflow_start_node(
                    {"subflow_id": new_sf_id, "name": sf_name, "nodes": [], "edges": []},
                    fallback_name=sf_name,
                )
                cur.execute(
                    """
                    INSERT INTO rpa_subflows (
                        id, project_id, layer_code, name, description, inputs_json, outputs_json,
                        sort_order, flow_ir_json, acceptance_status
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'draft')
                    """,
                    (
                        new_sf_id,
                        project_id,
                        layer_code,
                        sf_name,
                        desc,
                        json.dumps(ins_list, ensure_ascii=False),
                        json.dumps(outs_list, ensure_ascii=False),
                        len(existing_sfs) + idx,
                        json.dumps(init_ir, ensure_ascii=False),
                    ),
                )
                name_to_id[sf_name] = new_sf_id
                name_to_id[raw_name] = new_sf_id
                existing_sfs.append(
                    {
                        "id": new_sf_id,
                        "layer_code": layer_code,
                        "name": sf_name,
                        "description": desc,
                        "inputs": ins_list,
                        "outputs": outs_list,
                        "flow_ir": init_ir,
                    }
                )

        sf_by_id = {str(s["id"]): s for s in existing_sfs}
        patched_mf = apply_main_flow_patch(
            existing_main_flow=ex_mf_before,
            patch=main_patch,
            sf_by_id=sf_by_id,
            name_to_id=name_to_id,
        )
        # 若 remove_node_ids 中包含子流程节点，同步清理 rpa_subflows 避免后续 _ensure_main_flow 自动复活
        kept_node_ids = {str(n.get("subflow_id") or n.get("id") or "") for n in (patched_mf.get("nodes") or []) if isinstance(n, dict)}
        removed_sf_targets = [sid for sid in explicit_remove_ids if sid in sf_by_id and sid not in kept_node_ids]
        if removed_sf_targets and len(existing_sfs) - len(removed_sf_targets) >= 1:
            for rsf_id in removed_sf_targets:
                cur.execute(
                    "DELETE FROM rpa_subflows WHERE id = ? AND project_id = ?",
                    (rsf_id, project_id),
                )

        cur.execute(
            "UPDATE rpa_projects SET main_flow_json = ? WHERE id = ?",
            (json.dumps(patched_mf, ensure_ascii=False), project_id),
        )
        updated_main_arch = True

    main_arch = flow_ir_payload.get("main_architecture")
    if isinstance(main_arch, dict) and isinstance(main_arch.get("subflows"), list):
        ex_mf_before, existing_sfs = _load_existing_main_and_sfs()
        name_to_id = {str(s["name"]): str(s["id"]) for s in existing_sfs}
        newly_added_sf_ids: List[str] = []

        for idx, sf_spec in enumerate(main_arch.get("subflows") or []):
            if not isinstance(sf_spec, dict) or not sf_spec.get("name"):
                continue
            raw_sf_name = str(sf_spec.get("name")).strip()
            layer_code = str(sf_spec.get("layer_code") or "02").strip()[:8]
            sf_name = normalize_subflow_name(raw_sf_name, layer_code)
            desc = str(sf_spec.get("description") or "").strip()[:500]
            ins = sf_spec.get("inputs") if isinstance(sf_spec.get("inputs"), list) else []
            outs = sf_spec.get("outputs") if isinstance(sf_spec.get("outputs"), list) else []

            matched_sf_id = match_existing_subflow_id(
                raw_sf_name,
                layer_code,
                existing_sfs,
                explicit_id=str(sf_spec.get("subflow_id") or sf_spec.get("id") or ""),
            )
            if matched_sf_id:
                cur.execute(
                    """
                    UPDATE rpa_subflows
                    SET description = CASE WHEN ? != '' THEN ? ELSE description END,
                        inputs_json = CASE WHEN ? != '[]' THEN ? ELSE inputs_json END,
                        outputs_json = CASE WHEN ? != '[]' THEN ? ELSE outputs_json END,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                    """,
                    (
                        desc,
                        desc,
                        json.dumps(ins, ensure_ascii=False),
                        json.dumps(ins, ensure_ascii=False),
                        json.dumps(outs, ensure_ascii=False),
                        json.dumps(outs, ensure_ascii=False),
                        matched_sf_id,
                    ),
                )
                matched_row = next((s for s in existing_sfs if str(s["id"]) == matched_sf_id), None)
                if matched_row:
                    name_to_id[str(matched_row["name"])] = matched_sf_id
                name_to_id[sf_name] = matched_sf_id
                name_to_id[raw_sf_name] = matched_sf_id
            else:
                new_sf_id = f"rpa_sf_{uuid.uuid4().hex[:12]}"
                init_ir = ensure_subflow_start_node(
                    {"subflow_id": new_sf_id, "name": sf_name, "nodes": [], "edges": []},
                    fallback_name=sf_name,
                )
                cur.execute(
                    """
                    INSERT INTO rpa_subflows (
                        id, project_id, layer_code, name, description, inputs_json, outputs_json,
                        sort_order, flow_ir_json, acceptance_status
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'draft')
                    """,
                    (
                        new_sf_id,
                        project_id,
                        layer_code,
                        sf_name,
                        desc,
                        json.dumps(ins, ensure_ascii=False),
                        json.dumps(outs, ensure_ascii=False),
                        10 + len(existing_sfs) + idx,
                        json.dumps(init_ir, ensure_ascii=False),
                    ),
                )
                name_to_id[sf_name] = new_sf_id
                name_to_id[raw_sf_name] = new_sf_id
                newly_added_sf_ids.append(new_sf_id)
                existing_sfs.append(
                    {
                        "id": new_sf_id,
                        "layer_code": layer_code,
                        "name": sf_name,
                        "description": desc,
                        "inputs": ins,
                        "outputs": outs,
                        "flow_ir": init_ir,
                    }
                )

        all_sf_rows = cur.execute(
            "SELECT * FROM rpa_subflows WHERE project_id = ? ORDER BY sort_order ASC, updated_at ASC",
            (project_id,),
        ).fetchall()
        all_sfs = [_row_to_subflow(r) for r in all_sf_rows]
        mf_obj = merge_main_architecture_safely(
            existing_main_flow=ex_mf_before,
            main_arch=main_arch,
            all_subflows=all_sfs,
            name_to_id=name_to_id,
            newly_added_sf_ids=newly_added_sf_ids,
        )
        cur.execute(
            "UPDATE rpa_projects SET main_flow_json = ? WHERE id = ?",
            (json.dumps(mf_obj, ensure_ascii=False), project_id),
        )
        updated_main_arch = True

    cur.execute(
        "UPDATE rpa_projects SET updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        (project_id,),
    )
    conn.commit()
    return {
        "subflow_id": updated_subflow_id,
        "updated_subflow_ids": updated_subflow_ids,
        "modules": upserted_modules,
        "configs": upserted_configs,
        "main_architecture": updated_main_arch,
    }


def _is_agy_only_model(model_name: Optional[str]) -> bool:
    low = (model_name or "").strip().lower()
    if not low:
        return False
    return (
        low.startswith("gemini-")
        or low.startswith("claude-")
        or "orchestrator" in low
    )


def _row_to_model_provider(row: sqlite3.Row, include_secret: bool = False) -> Dict[str, Any]:
    try:
        extra_headers = json.loads(row["extra_headers_json"] or "{}")
    except Exception:
        extra_headers = {}
    if not isinstance(extra_headers, dict):
        extra_headers = {}
    stored_key = str(row["api_key"] or "")
    try:
        plain_key = decrypt_secret(stored_key)
    except ValueError:
        plain_key = stored_key
    out: Dict[str, Any] = {
        "id": row["id"],
        "owner_user_id": row["owner_user_id"],
        "name": row["name"],
        "protocol": row["protocol"],
        "base_url": row["base_url"],
        "model_id": row["model_id"],
        "role_hint": row["role_hint"],
        "extra_headers": extra_headers,
        "enabled": bool(int(row["enabled"] or 0)),
        "api_key_masked": mask_api_key(plain_key),
        "has_api_key": bool(plain_key.strip()),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }
    if include_secret:
        out["api_key"] = plain_key
    return out


def _load_user_model_provider(provider_id: str, user: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    pid = (provider_id or "").strip()
    if not pid:
        return None
    conn = get_db()
    try:
        row = conn.execute("SELECT * FROM rpa_model_providers WHERE id = ?", (pid,)).fetchone()
        if not row:
            return None
        if not int(row["enabled"] or 0):
            return None
        if not is_any_admin(user) and str(row["owner_user_id"] or "") != str(user.get("id") or ""):
            return None
        return _row_to_model_provider(row, include_secret=True)
    finally:
        conn.close()
