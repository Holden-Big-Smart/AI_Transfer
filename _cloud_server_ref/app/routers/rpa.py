# -*- coding: utf-8 -*-
"""RPA 自动化工作台 FastAPI 路由（Phase 1 + Phase 2）。

严格兼容 Python 3.8 与 Uvicorn --workers 2（经 Redis 中转桥接状态与任务）。
"""

import base64
import datetime
import hmac
import json
import sqlite3
import uuid
from typing import Any, AsyncIterator, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, WebSocket
from fastapi.responses import JSONResponse, StreamingResponse

from app.config import get_rpa_bridge_token
from app.database import get_db
from app.routers.audit import record_audit_log
from app.rpa.agy_parser import export_flow_ir_json_schema
from app.rpa.attachment_parser import process_attachments
from app.rpa.debug_slicer import slice_debug_context
from app.rpa.doc_generator import (
    VALID_MANUAL_TYPES,
    build_minimal_docx_bytes,
    build_sit_report_xlsx_bytes,
    generate_project_manual,
)
from app.rpa.flow_builder import HardcodeBlockedError, compile_flow_ir
from app.rpa.flow_decompiler import decompile_flow_copy
from app.rpa.kb_engine import (
    STAGE_KB_LAYERS,
    VALID_KB_LAYERS,
    VALID_KB_STATUSES,
    bump_kb_version,
    diff_kb_versions,
    evaluate_kb_quality_gate,
    extract_legacy_project_candidates,
    format_kb_rag_context,
    sanitize_kb_content,
    search_kb_assets,
)
from app.rpa.prompts import STAGE_LABELS, build_rpa_chat_prompt
from app.rpa.redis_bridge import bridge_hub
from app.rpa.schemas import (
    ApplyKbAssetRequest,
    BridgeTestStreamRequest,
    CompileRequest,
    CreateKbAssetRequest,
    CreateProjectRequest,
    CreateSubflowRequest,
    DecompileRequest,
    ExportManualRequest,
    ImportLegacyKbRequest,
    ProjectChatRequest,
    PromoteProjectToKbRequest,
    SliceDebugRequest,
    UpdateKbAssetRequest,
    UpdateProjectRequest,
    UpdateSubflowRequest,
    UpsertConfigRequest,
    UpsertModuleRequest,
    UpsertUiElementRequest,
)
from app.rpa.sensitive_scanner import scan_sensitive_prompt
from app.rpa.skeleton import build_default_main_flow, build_default_skeleton
from app.utils.security import is_any_admin, require_member

router = APIRouter(prefix="/api/rpa", tags=["RPA"])
ws_alias_router = APIRouter(tags=["RPA-Bridge-Alias"])

_VALID_STAGES = set(STAGE_LABELS.keys())
_VALID_CONFIG_KINDS = {"config_ini", "cloud_var", "node_ptag", "self_var"}
_VALID_ACCEPTANCE = {"draft", "verified"}


# ==============================================================================
# 内部数据映射与权限校验辅助函数
# ==============================================================================


def _row_to_project(row: sqlite3.Row) -> Dict[str, Any]:
    try:
        ledger = json.loads(row["requirements_ledger_json"] or "{}")
    except Exception:
        ledger = {}
    try:
        raw_mf = row["main_flow_json"] if "main_flow_json" in row.keys() else "{}"
        main_flow = json.loads(raw_mf or "{}")
    except Exception:
        main_flow = {}
    return {
        "id": row["id"],
        "owner_user_id": row["owner_user_id"],
        "owner_name": row["owner_name"],
        "name": row["name"],
        "description": row["description"],
        "pro_dir": row["pro_dir"],
        "stage": row["stage"],
        "agy_conversation_id": row["agy_conversation_id"],
        "requirements_ledger": ledger,
        "main_flow": main_flow if isinstance(main_flow, dict) else {},
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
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
    return {
        "id": row["id"],
        "project_id": row["project_id"],
        "layer_code": row["layer_code"],
        "name": row["name"],
        "description": desc,
        "inputs": inputs if isinstance(inputs, list) else [],
        "outputs": outputs if isinstance(outputs, list) else [],
        "sort_order": row["sort_order"],
        "flow_ir": ir,
        "acceptance_status": row["acceptance_status"],
        "updated_at": row["updated_at"],
    }


def _ensure_main_flow(
    raw_main_flow: Optional[Dict[str, Any]],
    subflows: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """确保顶层 Main 主编排画布节点与当前项目子流程列表同步且不丢失连线。"""
    if not isinstance(raw_main_flow, dict) or not isinstance(raw_main_flow.get("nodes"), list) or len(raw_main_flow["nodes"]) == 0:
        return build_default_main_flow(subflows)

    valid_ids = {str(s["id"]) for s in subflows}
    nodes: List[Dict[str, Any]] = []
    seen_sf: set = set()
    for n in raw_main_flow.get("nodes") or []:
        if not isinstance(n, dict):
            continue
        sf_id = str(n.get("subflow_id") or "")
        if sf_id not in valid_ids or sf_id in seen_sf:
            continue
        seen_sf.add(sf_id)
        pos = n.get("pos") if isinstance(n.get("pos"), dict) else {}
        nodes.append(
            {
                "id": str(n.get("id") or f"m_{sf_id}"),
                "subflow_id": sf_id,
                "pos": {"x": float(pos.get("x") or 120), "y": float(pos.get("y") or 140)},
            }
        )

    for idx, sf in enumerate(subflows):
        sf_id = str(sf["id"])
        if sf_id not in seen_sf:
            nodes.append(
                {
                    "id": f"m_{sf_id}",
                    "subflow_id": sf_id,
                    "pos": {"x": 100 + (len(nodes) + idx) * 280, "y": 140},
                }
            )
            seen_sf.add(sf_id)

    edges: List[Dict[str, Any]] = []
    for idx, e in enumerate(raw_main_flow.get("edges") or []):
        if not isinstance(e, dict):
            continue
        src = str(e.get("source_subflow_id") or "")
        tgt = str(e.get("target_subflow_id") or "")
        if src in valid_ids and tgt in valid_ids and src != tgt:
            edges.append(
                {
                    "id": str(e.get("id") or f"me_{idx + 1}"),
                    "source_subflow_id": src,
                    "target_subflow_id": tgt,
                    "kind": str(e.get("kind") or "flow"),
                    "data_contract": str(e.get("data_contract") or ""),
                }
            )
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
) -> Dict[str, Any]:
    """将 AI 输出的 Flow IR 自动应用到子流程画布、Python 模块与双层参数账本。"""
    cur = conn.cursor()
    updated_subflow_id: Optional[str] = None
    upserted_modules: List[str] = []
    upserted_configs: List[str] = []

    subflow_data = flow_ir_payload.get("subflow")
    if isinstance(subflow_data, dict) and isinstance(subflow_data.get("nodes"), list):
        sf_row = None
        if target_subflow_id:
            sf_row = cur.execute(
                "SELECT id FROM rpa_subflows WHERE id = ? AND project_id = ?",
                (target_subflow_id, project_id),
            ).fetchone()
        if not sf_row:
            sf_row = cur.execute(
                "SELECT id FROM rpa_subflows WHERE project_id = ? ORDER BY sort_order ASC LIMIT 1",
                (project_id,),
            ).fetchone()
        if sf_row:
            cur.execute(
                "UPDATE rpa_subflows SET flow_ir_json = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (json.dumps(subflow_data, ensure_ascii=False), sf_row["id"]),
            )
            updated_subflow_id = sf_row["id"]

    py_modules = flow_ir_payload.get("python_modules")
    if isinstance(py_modules, list):
        for mod in py_modules:
            if not isinstance(mod, dict) or not mod.get("filename"):
                continue
            try:
                fname = _normalize_module_filename(str(mod.get("filename")))
            except HTTPException:
                continue
            summary = str(mod.get("summary") or "")[:300]
            code = str(mod.get("code") or "")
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

    main_arch = flow_ir_payload.get("main_architecture")
    if isinstance(main_arch, dict) and isinstance(main_arch.get("subflows"), list):
        name_to_id: Dict[str, str] = {}
        existing_rows = cur.execute("SELECT id, name FROM rpa_subflows WHERE project_id = ?", (project_id,)).fetchall()
        for r in existing_rows:
            name_to_id[str(r["name"])] = str(r["id"])

        for idx, sf_spec in enumerate(main_arch.get("subflows") or []):
            if not isinstance(sf_spec, dict) or not sf_spec.get("name"):
                continue
            sf_name = str(sf_spec.get("name")).strip()[:64]
            layer_code = str(sf_spec.get("layer_code") or "02").strip()[:8]
            desc = str(sf_spec.get("description") or "").strip()[:500]
            ins = sf_spec.get("inputs") if isinstance(sf_spec.get("inputs"), list) else []
            outs = sf_spec.get("outputs") if isinstance(sf_spec.get("outputs"), list) else []
            if sf_name in name_to_id:
                cur.execute(
                    """
                    UPDATE rpa_subflows
                    SET layer_code = ?, description = ?, inputs_json = ?, outputs_json = ?, updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                    """,
                    (
                        layer_code,
                        desc,
                        json.dumps(ins, ensure_ascii=False),
                        json.dumps(outs, ensure_ascii=False),
                        name_to_id[sf_name],
                    ),
                )
            else:
                new_sf_id = f"rpa_sf_{uuid.uuid4().hex[:12]}"
                init_ir = {"subflow_id": new_sf_id, "name": sf_name, "nodes": [], "edges": []}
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
                        10 + idx,
                        json.dumps(init_ir, ensure_ascii=False),
                    ),
                )
                name_to_id[sf_name] = new_sf_id

        all_sf_rows = cur.execute(
            "SELECT * FROM rpa_subflows WHERE project_id = ? ORDER BY sort_order ASC, updated_at ASC",
            (project_id,),
        ).fetchall()
        all_sfs = [_row_to_subflow(r) for r in all_sf_rows]
        mf_obj = build_default_main_flow(all_sfs)
        arch_edges = main_arch.get("edges")
        if isinstance(arch_edges, list) and arch_edges:
            custom_edges: List[Dict[str, Any]] = []
            for e_idx, ae in enumerate(arch_edges, start=1):
                if not isinstance(ae, dict):
                    continue
                s_id = name_to_id.get(str(ae.get("source_name") or "").strip())
                t_id = name_to_id.get(str(ae.get("target_name") or "").strip())
                if s_id and t_id and s_id != t_id:
                    custom_edges.append(
                        {
                            "id": f"me_ai_{e_idx}",
                            "source_subflow_id": s_id,
                            "target_subflow_id": t_id,
                            "kind": str(ae.get("kind") or "flow"),
                            "data_contract": str(ae.get("data_contract") or ""),
                        }
                    )
            if custom_edges:
                mf_obj["edges"] = custom_edges
        cur.execute(
            "UPDATE rpa_projects SET main_flow_json = ? WHERE id = ?",
            (json.dumps(mf_obj, ensure_ascii=False), project_id),
        )

    cur.execute(
        "UPDATE rpa_projects SET updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        (project_id,),
    )
    conn.commit()
    return {
        "subflow_id": updated_subflow_id,
        "modules": upserted_modules,
        "configs": upserted_configs,
    }


# ==============================================================================
# Phase 1：桥接网关 + 编译/反编译内核 + 故障切片
# ==============================================================================


def _extract_ws_bearer_token(websocket: WebSocket) -> str:
    auth_header = (websocket.headers.get("authorization") or "").strip()
    if auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip()
    query_token = (websocket.query_params.get("token") or "").strip()
    return query_token


async def _handle_bridge_ws(websocket: WebSocket) -> None:
    expected = get_rpa_bridge_token()
    if not expected:
        await websocket.close(code=4003, reason="Server RPA_BRIDGE_TOKEN is not configured")
        return

    provided = _extract_ws_bearer_token(websocket)
    if not provided or not hmac.compare_digest(provided, expected):
        await websocket.close(code=4001, reason="Invalid bridge token")
        return

    await websocket.accept()
    meta = {
        "hostname": (websocket.query_params.get("hostname") or "").strip(),
        "agy_version": (websocket.query_params.get("agy_version") or "").strip(),
    }
    await bridge_hub.handle_bridge_websocket(websocket, bridge_meta=meta)


@router.websocket("/ws/bridge")
async def rpa_bridge_ws(websocket: WebSocket) -> None:
    """随身笔记本 agy_bridge.py 主反向 WebSocket 端点。"""
    await _handle_bridge_ws(websocket)


@ws_alias_router.websocket("/ws/rpa-bridge")
async def rpa_bridge_ws_alias(websocket: WebSocket) -> None:
    """兼容开发手册第 4.3 节路径的反向 WebSocket 别名端点。"""
    await _handle_bridge_ws(websocket)


def _is_agy_only_model(model_name: Optional[str]) -> bool:
    low = (model_name or "").strip().lower()
    if not low:
        return False
    return (
        low.startswith("gemini-")
        or low.startswith("claude-")
        or "orchestrator" in low
    )


@router.get("/bridge/status")
async def get_bridge_status(
    refresh: bool = False,
    _: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """查询随身笔记本 agy 桥接在线状态、可用模型、实时额度与队列深度。"""
    if refresh:
        try:
            await bridge_hub.request_meta_refresh()
        except Exception:
            pass
    return await bridge_hub.get_status()


@router.post("/tasks/{task_id}/cancel")
async def cancel_rpa_task(
    task_id: str,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """跨 Worker 取消排队中或正在执行中的 agy 任务。"""
    try:
        res = await bridge_hub.cancel_task(task_id, requester_user=current_user)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    if not res.get("found"):
        raise HTTPException(status_code=404, detail=res.get("message") or "任务不存在")
    return res


@router.post("/compile")
async def compile_rpa_flow(
    req: CompileRequest,
    _: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """确定性编译 Flow IR 为艺赛旗 flow_copy JSON + 《人工补线清单》。"""
    try:
        return compile_flow_ir(
            ir_payload=req.flow_ir,
            pro_dir=req.pro_dir,
            selected_node_ids=req.selected_node_ids,
            strict_hardcode=req.strict_hardcode,
        )
    except HardcodeBlockedError as exc:
        raise HTTPException(
            status_code=422,
            detail={
                "message": str(exc),
                "hardcode_warnings": exc.warnings,
            },
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/decompile")
async def decompile_rpa_flow(
    req: DecompileRequest,
    _: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """将艺赛旗 flow_copy JSON 反编译瘦身为精简 Flow IR 并返回硬编码告警。"""
    try:
        return decompile_flow_copy(req.flow_copy)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/slice-debug")
async def slice_rpa_debug(
    req: SliceDebugRequest,
    _: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """故障局部切片：切出报错节点上游 2 跳 + 下游 1 跳及关联模块/参数，并检索 L4 历史排错经验。"""
    try:
        res = slice_debug_context(
            flow_ir=req.flow_ir,
            error_node_id=req.error_node_id,
            error_traceback=req.error_traceback,
            python_modules=req.python_modules,
            configs=req.configs,
            upstream_hops=req.upstream_hops,
            downstream_hops=req.downstream_hops,
            max_tokens_budget=req.max_tokens_budget,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    matched_cases: List[Dict[str, Any]] = []
    if (req.error_traceback or "").strip():
        conn = get_db()
        try:
            l4_assets = _load_kb_assets(conn, layer="L4", status_filter="verified")
            hits = search_kb_assets(
                l4_assets,
                query=req.error_traceback,
                layers=["L4"],
                status_filter="verified",
                top_k=3,
            )
            for h in hits:
                c = h.get("content") if isinstance(h.get("content"), dict) else {}
                matched_cases.append(
                    {
                        "id": h["id"],
                        "name": h["name"],
                        "current_version": h["current_version"],
                        "summary": h.get("summary") or "",
                        "root_cause": str(c.get("root_cause") or ""),
                        "fix_solution": str(c.get("fix_solution") or ""),
                        "match_reason": str(h.get("_match_reason") or ""),
                    }
                )
        finally:
            conn.close()

    if matched_cases:
        kb_lines = ["\n### 命中历史 L4 排错经验库案例（优先参考以下已知解法）"]
        for mc in matched_cases:
            kb_lines.append(
                f"- **{mc['name']}** (v{mc['current_version']}): 根因={mc['root_cause']} | 方案={mc['fix_solution']}"
            )
        res["diagnostic_prompt"] = str(res.get("diagnostic_prompt") or "") + "\n" + "\n".join(kb_lines)
    res["matched_kb_cases"] = matched_cases
    return res


@router.post("/bridge/test-stream")
async def bridge_test_stream(
    req: BridgeTestStreamRequest,
    current_user: Dict[str, Any] = Depends(require_member),
) -> StreamingResponse:
    """Phase 1 联调 SSE 端点：验证经 Redis 中转的 agy 流式输出或降级大模型转发。"""
    engine = (req.engine or "auto").lower().strip()
    if engine not in ("auto", "agy", "fallback"):
        raise HTTPException(status_code=400, detail="engine 必须为 auto | agy | fallback")

    schema_obj: Optional[Dict[str, Any]] = (
        export_flow_ir_json_schema() if req.use_flow_ir_schema else None
    )

    req_model = (req.model or "").strip() or None

    async def sse_gen() -> AsyncIterator[str]:
        status_info = await bridge_hub.get_status()
        use_agy = engine == "agy" or (engine == "auto" and status_info.get("online"))

        if use_agy:
            async for evt in bridge_hub.dispatch_and_stream(
                prompt=req.prompt,
                user_id=str(current_user.get("id") or ""),
                conversation_id=req.conversation_id,
                json_schema=schema_obj,
                timeout_seconds=req.timeout_seconds,
                model=req_model,
            ):
                if evt.get("type") == "keepalive":
                    yield ": keepalive\n\n"
                    continue
                yield f"data: {json.dumps(evt, ensure_ascii=False)}\n\n"
            return

        messages = [{"role": "user", "content": req.prompt}]
        fallback_override = (
            req_model
            if (engine == "fallback" or (req_model and not _is_agy_only_model(req_model)))
            else None
        )
        async for evt in bridge_hub.stream_openai_fallback(
            messages=messages, model=fallback_override
        ):
            yield f"data: {json.dumps(evt, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        sse_gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


# ==============================================================================
# Phase 2：项目 CRUD、5 层骨架、双层参数账本、Python 模块、元素库与 SSE 对话
# ==============================================================================


@router.get("/projects")
def list_rpa_projects(current_user: Dict[str, Any] = Depends(require_member)) -> Dict[str, Any]:
    """列出当前成员可见的 RPA 项目（管理员可见全量）。"""
    conn = get_db()
    try:
        cur = conn.cursor()
        if is_any_admin(current_user):
            rows = cur.execute(
                """
                SELECT p.*,
                    (SELECT COUNT(*) FROM rpa_subflows s WHERE s.project_id = p.id) AS subflow_count,
                    (SELECT COUNT(*) FROM rpa_modules m WHERE m.project_id = p.id) AS module_count
                FROM rpa_projects p
                ORDER BY p.updated_at DESC
                """
            ).fetchall()
        else:
            rows = cur.execute(
                """
                SELECT p.*,
                    (SELECT COUNT(*) FROM rpa_subflows s WHERE s.project_id = p.id) AS subflow_count,
                    (SELECT COUNT(*) FROM rpa_modules m WHERE m.project_id = p.id) AS module_count
                FROM rpa_projects p
                WHERE p.owner_user_id = ?
                ORDER BY p.updated_at DESC
                """,
                (current_user["id"],),
            ).fetchall()
        items: List[Dict[str, Any]] = []
        for r in rows:
            item = _row_to_project(r)
            item["subflow_count"] = int(r["subflow_count"] or 0)
            item["module_count"] = int(r["module_count"] or 0)
            items.append(item)
        return {"projects": items}
    finally:
        conn.close()


@router.post("/projects")
def create_rpa_project(
    req: CreateProjectRequest,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """新建 RPA 项目并自动注入标准 5 层生命周期骨架、默认参数账本与模块模板。"""
    proj_name = req.name.strip()
    if not proj_name:
        raise HTTPException(status_code=400, detail="项目名称不能为空")

    proj_id = f"rpa_proj_{uuid.uuid4().hex[:12]}"
    owner_name = current_user.get("name") or current_user.get("username") or "成员"
    skeleton = build_default_skeleton(proj_name)

    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO rpa_projects (
                id, owner_user_id, owner_name, name, description, pro_dir,
                stage, agy_conversation_id, requirements_ledger_json
            )
            VALUES (?, ?, ?, ?, ?, ?, 'requirements', '', ?)
            """,
            (
                proj_id,
                current_user["id"],
                owner_name,
                proj_name,
                req.description.strip(),
                (req.pro_dir or "D:/RPA/Project/default").strip(),
                json.dumps(skeleton["requirements_ledger"], ensure_ascii=False),
            ),
        )

        inserted_sfs: List[Dict[str, Any]] = []
        for sf in skeleton["subflows"]:
            sf_id = f"rpa_sf_{uuid.uuid4().hex[:12]}"
            cur.execute(
                """
                INSERT INTO rpa_subflows (
                    id, project_id, layer_code, name, description, inputs_json, outputs_json,
                    sort_order, flow_ir_json, acceptance_status
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sf_id,
                    proj_id,
                    sf["layer_code"],
                    sf["name"],
                    sf.get("description", ""),
                    json.dumps(sf.get("inputs") or [], ensure_ascii=False),
                    json.dumps(sf.get("outputs") or [], ensure_ascii=False),
                    sf["sort_order"],
                    json.dumps(sf["flow_ir"], ensure_ascii=False),
                    sf["acceptance_status"],
                ),
            )
            inserted_sfs.append(
                {
                    "id": sf_id,
                    "layer_code": sf["layer_code"],
                    "name": sf["name"],
                    "outputs": sf.get("outputs") or [],
                }
            )

        init_main_flow = build_default_main_flow(inserted_sfs)
        cur.execute(
            "UPDATE rpa_projects SET main_flow_json = ? WHERE id = ?",
            (json.dumps(init_main_flow, ensure_ascii=False), proj_id),
        )

        for cfg in skeleton["configs"]:
            cur.execute(
                """
                INSERT INTO rpa_configs (id, project_id, kind, section, key_name, default_value, var_type, description)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"rpa_cfg_{uuid.uuid4().hex[:12]}",
                    proj_id,
                    cfg["kind"],
                    cfg["section"],
                    cfg["key_name"],
                    cfg["default_value"],
                    cfg["var_type"],
                    cfg["description"],
                ),
            )

        for mod in skeleton["modules"]:
            cur.execute(
                """
                INSERT INTO rpa_modules (id, project_id, filename, summary, code)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    f"rpa_mod_{uuid.uuid4().hex[:12]}",
                    proj_id,
                    mod["filename"],
                    mod["summary"],
                    mod["code"],
                ),
            )

        conn.commit()
    finally:
        conn.close()

    try:
        record_audit_log(
            operator_name=owner_name,
            operator_username=str(current_user.get("username") or ""),
            action="创建 RPA 项目",
            target_name=proj_name,
            details=f"project_id={proj_id}, 已注入 5 层标准骨架",
        )
    except Exception:
        pass

    return get_rpa_project_detail(proj_id, current_user)


@router.get("/projects/{project_id}")
def get_rpa_project_detail(
    project_id: str,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """读取 RPA 项目完整详情（含 5 层子流程、参数账本、Python 模块、元素库、对话记录）。"""
    conn = get_db()
    try:
        proj_row = _get_project_or_404(conn, project_id, current_user)
        cur = conn.cursor()
        sf_rows = cur.execute(
            "SELECT * FROM rpa_subflows WHERE project_id = ? ORDER BY sort_order ASC, updated_at ASC",
            (project_id,),
        ).fetchall()
        cfg_rows = cur.execute(
            "SELECT * FROM rpa_configs WHERE project_id = ? ORDER BY kind ASC, section ASC, key_name ASC",
            (project_id,),
        ).fetchall()
        mod_rows = cur.execute(
            "SELECT * FROM rpa_modules WHERE project_id = ? ORDER BY filename ASC",
            (project_id,),
        ).fetchall()
        el_rows = cur.execute(
            "SELECT * FROM rpa_ui_elements WHERE project_id = ? ORDER BY updated_at DESC",
            (project_id,),
        ).fetchall()
        msg_rows = cur.execute(
            "SELECT * FROM rpa_messages WHERE project_id = ? ORDER BY seq_no ASC, created_at ASC",
            (project_id,),
        ).fetchall()

        subflows_list = [_row_to_subflow(r) for r in sf_rows]
        project_obj = _row_to_project(proj_row)
        project_obj["main_flow"] = _ensure_main_flow(project_obj.get("main_flow"), subflows_list)

        return {
            "project": project_obj,
            "subflows": subflows_list,
            "configs": [_row_to_config(r) for r in cfg_rows],
            "modules": [_row_to_module(r) for r in mod_rows],
            "ui_elements": [_row_to_ui_element(r) for r in el_rows],
            "messages": [_row_to_message(r) for r in msg_rows],
        }
    finally:
        conn.close()


@router.patch("/projects/{project_id}")
def update_rpa_project(
    project_id: str,
    req: UpdateProjectRequest,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    conn = get_db()
    try:
        proj_row = _get_project_or_404(conn, project_id, current_user)
        cur = conn.cursor()

        next_name = req.name.strip() if req.name is not None else proj_row["name"]
        next_desc = req.description.strip() if req.description is not None else proj_row["description"]
        next_pro_dir = req.pro_dir.strip() if req.pro_dir is not None else proj_row["pro_dir"]
        next_stage = req.stage.strip() if req.stage is not None else proj_row["stage"]
        if next_stage not in _VALID_STAGES:
            raise HTTPException(status_code=400, detail=f"无效阶段: {next_stage}")

        next_ledger = (
            json.dumps(req.requirements_ledger, ensure_ascii=False)
            if req.requirements_ledger is not None
            else proj_row["requirements_ledger_json"]
        )
        next_main_flow = (
            json.dumps(req.main_flow, ensure_ascii=False)
            if req.main_flow is not None
            else (proj_row["main_flow_json"] if "main_flow_json" in proj_row.keys() else "{}")
        )
        next_conv = "" if req.reset_conversation else proj_row["agy_conversation_id"]

        cur.execute(
            """
            UPDATE rpa_projects
            SET name = ?, description = ?, pro_dir = ?, stage = ?,
                requirements_ledger_json = ?, main_flow_json = ?, agy_conversation_id = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (next_name, next_desc, next_pro_dir, next_stage, next_ledger, next_main_flow, next_conv, project_id),
        )
        conn.commit()
        updated = cur.execute("SELECT * FROM rpa_projects WHERE id = ?", (project_id,)).fetchone()
        return {"project": _row_to_project(updated)}
    finally:
        conn.close()


@router.delete("/projects/{project_id}")
def delete_rpa_project(
    project_id: str,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    conn = get_db()
    try:
        proj_row = _get_project_or_404(conn, project_id, current_user)
        cur = conn.cursor()
        for tbl in ("rpa_subflows", "rpa_configs", "rpa_modules", "rpa_ui_elements", "rpa_messages"):
            cur.execute(f"DELETE FROM {tbl} WHERE project_id = ?", (project_id,))
        cur.execute("DELETE FROM rpa_projects WHERE id = ?", (project_id,))
        conn.commit()
    finally:
        conn.close()

    try:
        record_audit_log(
            operator_name=str(current_user.get("name") or current_user.get("username") or ""),
            operator_username=str(current_user.get("username") or ""),
            action="删除 RPA 项目",
            target_name=str(proj_row["name"]),
            details=f"project_id={project_id}",
        )
    except Exception:
        pass

    return {"ok": True, "message": "RPA 项目已删除"}


# ---------- 子流程 CRUD ----------


@router.post("/projects/{project_id}/subflows")
def create_subflow(
    project_id: str,
    req: CreateSubflowRequest,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    conn = get_db()
    try:
        proj_row = _get_project_or_404(conn, project_id, current_user)
        sf_id = f"rpa_sf_{uuid.uuid4().hex[:12]}"
        ir = req.flow_ir or {
            "subflow_id": sf_id,
            "name": req.name.strip(),
            "nodes": [],
            "edges": [],
        }
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO rpa_subflows (
                id, project_id, layer_code, name, description, inputs_json, outputs_json,
                sort_order, flow_ir_json, acceptance_status
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'draft')
            """,
            (
                sf_id,
                project_id,
                req.layer_code.strip(),
                req.name.strip(),
                req.description.strip(),
                json.dumps(req.inputs or [], ensure_ascii=False),
                json.dumps(req.outputs or [], ensure_ascii=False),
                req.sort_order,
                json.dumps(ir, ensure_ascii=False),
            ),
        )
        all_sf = [_row_to_subflow(r) for r in cur.execute("SELECT * FROM rpa_subflows WHERE project_id = ? ORDER BY sort_order ASC", (project_id,)).fetchall()]
        proj_dict = _row_to_project(proj_row)
        synced_mf = _ensure_main_flow(proj_dict.get("main_flow"), all_sf)
        cur.execute(
            "UPDATE rpa_projects SET main_flow_json = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (json.dumps(synced_mf, ensure_ascii=False), project_id),
        )
        conn.commit()
        row = cur.execute("SELECT * FROM rpa_subflows WHERE id = ?", (sf_id,)).fetchone()
        return {"subflow": _row_to_subflow(row), "main_flow": synced_mf}
    finally:
        conn.close()


@router.put("/projects/{project_id}/subflows/{subflow_id}")
def update_subflow(
    project_id: str,
    subflow_id: str,
    req: UpdateSubflowRequest,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    conn = get_db()
    try:
        _get_project_or_404(conn, project_id, current_user)
        cur = conn.cursor()
        row = cur.execute(
            "SELECT * FROM rpa_subflows WHERE id = ? AND project_id = ?",
            (subflow_id, project_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="子流程不存在")

        keys = row.keys()
        next_name = req.name.strip() if req.name is not None else row["name"]
        next_layer = req.layer_code.strip() if req.layer_code is not None else row["layer_code"]
        next_desc = req.description.strip() if req.description is not None else (row["description"] if "description" in keys else "")
        next_inputs = json.dumps(req.inputs, ensure_ascii=False) if req.inputs is not None else (row["inputs_json"] if "inputs_json" in keys else "[]")
        next_outputs = json.dumps(req.outputs, ensure_ascii=False) if req.outputs is not None else (row["outputs_json"] if "outputs_json" in keys else "[]")
        next_ir = json.dumps(req.flow_ir, ensure_ascii=False) if req.flow_ir is not None else row["flow_ir_json"]
        next_acc = req.acceptance_status.strip() if req.acceptance_status is not None else row["acceptance_status"]
        if next_acc not in _VALID_ACCEPTANCE:
            raise HTTPException(status_code=400, detail="acceptance_status 必须为 draft | verified")

        cur.execute(
            """
            UPDATE rpa_subflows
            SET name = ?, layer_code = ?, description = ?, inputs_json = ?, outputs_json = ?,
                flow_ir_json = ?, acceptance_status = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (next_name, next_layer, next_desc, next_inputs, next_outputs, next_ir, next_acc, subflow_id),
        )
        cur.execute("UPDATE rpa_projects SET updated_at = CURRENT_TIMESTAMP WHERE id = ?", (project_id,))
        conn.commit()
        updated = cur.execute("SELECT * FROM rpa_subflows WHERE id = ?", (subflow_id,)).fetchone()
        return {"subflow": _row_to_subflow(updated)}
    finally:
        conn.close()


@router.delete("/projects/{project_id}/subflows/{subflow_id}")
def delete_subflow(
    project_id: str,
    subflow_id: str,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    conn = get_db()
    try:
        proj_row = _get_project_or_404(conn, project_id, current_user)
        cur = conn.cursor()
        cnt = cur.execute("SELECT COUNT(*) AS c FROM rpa_subflows WHERE project_id = ?", (project_id,)).fetchone()["c"]
        if cnt <= 1:
            raise HTTPException(status_code=400, detail="项目至少需要保留 1 个子流程")
        cur.execute("DELETE FROM rpa_subflows WHERE id = ? AND project_id = ?", (subflow_id, project_id))
        all_sf = [_row_to_subflow(r) for r in cur.execute("SELECT * FROM rpa_subflows WHERE project_id = ? ORDER BY sort_order ASC", (project_id,)).fetchall()]
        proj_dict = _row_to_project(proj_row)
        synced_mf = _ensure_main_flow(proj_dict.get("main_flow"), all_sf)
        cur.execute(
            "UPDATE rpa_projects SET main_flow_json = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (json.dumps(synced_mf, ensure_ascii=False), project_id),
        )
        conn.commit()
        return {"ok": True}
    finally:
        conn.close()


# ---------- 双层参数账本 CRUD ----------


@router.post("/projects/{project_id}/configs")
def upsert_config_item(
    project_id: str,
    req: UpsertConfigRequest,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    if req.kind not in _VALID_CONFIG_KINDS:
        raise HTTPException(status_code=400, detail=f"kind 必须为 {_VALID_CONFIG_KINDS}")
    conn = get_db()
    try:
        _get_project_or_404(conn, project_id, current_user)
        cur = conn.cursor()
        cid = f"rpa_cfg_{uuid.uuid4().hex[:12]}"
        sec = req.section.strip()
        kname = req.key_name.strip()
        cur.execute(
            """
            INSERT INTO rpa_configs (id, project_id, kind, section, key_name, default_value, var_type, description, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(project_id, kind, section, key_name) DO UPDATE SET
                default_value = excluded.default_value,
                var_type = excluded.var_type,
                description = excluded.description,
                updated_at = CURRENT_TIMESTAMP
            """,
            (cid, project_id, req.kind, sec, kname, req.default_value, req.var_type.strip(), req.description.strip()),
        )
        conn.commit()
        row = cur.execute(
            "SELECT * FROM rpa_configs WHERE project_id = ? AND kind = ? AND section = ? AND key_name = ?",
            (project_id, req.kind, sec, kname),
        ).fetchone()
        return {"config": _row_to_config(row)}
    finally:
        conn.close()


@router.put("/projects/{project_id}/configs/{config_id}")
def update_config_item(
    project_id: str,
    config_id: str,
    req: UpsertConfigRequest,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    if req.kind not in _VALID_CONFIG_KINDS:
        raise HTTPException(status_code=400, detail=f"kind 必须为 {_VALID_CONFIG_KINDS}")
    conn = get_db()
    try:
        _get_project_or_404(conn, project_id, current_user)
        cur = conn.cursor()
        row = cur.execute("SELECT * FROM rpa_configs WHERE id = ? AND project_id = ?", (config_id, project_id)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="参数条目不存在")
        cur.execute(
            """
            UPDATE rpa_configs
            SET kind = ?, section = ?, key_name = ?, default_value = ?, var_type = ?, description = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (req.kind, req.section.strip(), req.key_name.strip(), req.default_value, req.var_type.strip(), req.description.strip(), config_id),
        )
        conn.commit()
        updated = cur.execute("SELECT * FROM rpa_configs WHERE id = ?", (config_id,)).fetchone()
        return {"config": _row_to_config(updated)}
    finally:
        conn.close()


@router.delete("/projects/{project_id}/configs/{config_id}")
def delete_config_item(
    project_id: str,
    config_id: str,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    conn = get_db()
    try:
        _get_project_or_404(conn, project_id, current_user)
        cur = conn.cursor()
        cur.execute("DELETE FROM rpa_configs WHERE id = ? AND project_id = ?", (config_id, project_id))
        conn.commit()
        return {"ok": True}
    finally:
        conn.close()


# ---------- Python 模块 CRUD ----------


@router.post("/projects/{project_id}/modules")
def upsert_module_item(
    project_id: str,
    req: UpsertModuleRequest,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    fname = _normalize_module_filename(req.filename)
    conn = get_db()
    try:
        _get_project_or_404(conn, project_id, current_user)
        cur = conn.cursor()
        mid = f"rpa_mod_{uuid.uuid4().hex[:12]}"
        cur.execute(
            """
            INSERT INTO rpa_modules (id, project_id, filename, summary, code, updated_at)
            VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(project_id, filename) DO UPDATE SET
                summary = excluded.summary,
                code = excluded.code,
                updated_at = CURRENT_TIMESTAMP
            """,
            (mid, project_id, fname, req.summary.strip(), req.code),
        )
        conn.commit()
        row = cur.execute(
            "SELECT * FROM rpa_modules WHERE project_id = ? AND filename = ?",
            (project_id, fname),
        ).fetchone()
        return {"module": _row_to_module(row)}
    finally:
        conn.close()


@router.put("/projects/{project_id}/modules/{module_id}")
def update_module_item(
    project_id: str,
    module_id: str,
    req: UpsertModuleRequest,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    fname = _normalize_module_filename(req.filename)
    conn = get_db()
    try:
        _get_project_or_404(conn, project_id, current_user)
        cur = conn.cursor()
        row = cur.execute("SELECT * FROM rpa_modules WHERE id = ? AND project_id = ?", (module_id, project_id)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Python 模块不存在")
        cur.execute(
            """
            UPDATE rpa_modules
            SET filename = ?, summary = ?, code = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (fname, req.summary.strip(), req.code, module_id),
        )
        conn.commit()
        updated = cur.execute("SELECT * FROM rpa_modules WHERE id = ?", (module_id,)).fetchone()
        return {"module": _row_to_module(updated)}
    finally:
        conn.close()


@router.delete("/projects/{project_id}/modules/{module_id}")
def delete_module_item(
    project_id: str,
    module_id: str,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    conn = get_db()
    try:
        _get_project_or_404(conn, project_id, current_user)
        cur = conn.cursor()
        cur.execute("DELETE FROM rpa_modules WHERE id = ? AND project_id = ?", (module_id, project_id))
        conn.commit()
        return {"ok": True}
    finally:
        conn.close()


# ---------- UI 元素库 CRUD ----------


@router.post("/projects/{project_id}/ui-elements")
def create_ui_element(
    project_id: str,
    req: UpsertUiElementRequest,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    conn = get_db()
    try:
        _get_project_or_404(conn, project_id, current_user)
        el_id = f"rpa_el_{uuid.uuid4().hex[:12]}"
        ctrl_json = (
            req.control_path
            if isinstance(req.control_path, str)
            else json.dumps(req.control_path, ensure_ascii=False)
        )
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO rpa_ui_elements (
                id, project_id, name, process_name, window_class, window_title, control_path_json, notes
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                el_id,
                project_id,
                req.name.strip(),
                req.process_name.strip(),
                req.window_class.strip(),
                req.window_title.strip(),
                ctrl_json,
                req.notes.strip(),
            ),
        )
        conn.commit()
        row = cur.execute("SELECT * FROM rpa_ui_elements WHERE id = ?", (el_id,)).fetchone()
        return {"ui_element": _row_to_ui_element(row)}
    finally:
        conn.close()


@router.delete("/projects/{project_id}/ui-elements/{element_id}")
def delete_ui_element(
    project_id: str,
    element_id: str,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    conn = get_db()
    try:
        _get_project_or_404(conn, project_id, current_user)
        cur = conn.cursor()
        cur.execute("DELETE FROM rpa_ui_elements WHERE id = ? AND project_id = ?", (element_id, project_id))
        conn.commit()
        return {"ok": True}
    finally:
        conn.close()


# ---------- 项目对话记录与敏感扫描拦截 SSE ----------


@router.delete("/projects/{project_id}/messages")
def clear_rpa_messages(
    project_id: str,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    conn = get_db()
    try:
        _get_project_or_404(conn, project_id, current_user)
        cur = conn.cursor()
        cur.execute("DELETE FROM rpa_messages WHERE project_id = ?", (project_id,))
        cur.execute(
            "UPDATE rpa_projects SET agy_conversation_id = '', updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (project_id,),
        )
        conn.commit()
        return {"ok": True}
    finally:
        conn.close()


@router.post("/projects/{project_id}/chat")
async def rpa_project_chat(
    project_id: str,
    req: ProjectChatRequest,
    current_user: Dict[str, Any] = Depends(require_member),
):
    """RPA 工作台 AI 对话：前置敏感扫描 -> 经 Redis 中转 agy（或降级 API）-> SSE 流式回传并自动落库 Flow IR。"""
    engine = (req.engine or "auto").lower().strip()
    if engine not in ("auto", "agy", "fallback"):
        raise HTTPException(status_code=400, detail="engine 必须为 auto | agy | fallback")

    user_msg = (req.message or "").strip()
    if not user_msg and not req.attachments:
        raise HTTPException(status_code=400, detail="消息内容或附件不能同时为空")

    try:
        processed_att = process_attachments(
            [
                {"name": a.name, "mime_type": a.mime_type, "content_base64": a.content_base64}
                for a in req.attachments
            ]
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    inline_docs: List[Dict[str, Any]] = processed_att["inline_docs"]
    bridge_files: List[Dict[str, Any]] = processed_att["bridge_files"]
    fallback_images: List[Dict[str, Any]] = processed_att["fallback_images"]
    att_meta_list: List[Dict[str, Any]] = processed_att["meta_list"]

    # 1. 敏感信息前置扫描（覆盖文本消息 + 提取出的文档正文）
    if not req.confirmed:
        scan_targets = [user_msg] + [str(d.get("full_text") or d.get("text") or "") for d in inline_docs]
        findings = scan_sensitive_prompt("\n\n".join(t for t in scan_targets if t))
        if findings:
            return JSONResponse(
                status_code=200,
                content={
                    "need_confirm": True,
                    "findings": findings,
                    "message": "检测到潜在敏感信息（路径/凭据/邮箱/手机号等），请确认脱敏或点击放行后再发送。",
                },
            )

    # 2. 读取项目完整上下文并落库本轮用户消息
    conn = get_db()
    try:
        proj_row = _get_project_or_404(conn, project_id, current_user)
        project_dict = _row_to_project(proj_row)
        cur = conn.cursor()

        active_stage = (req.stage or project_dict["stage"] or "development").strip()
        if active_stage not in _VALID_STAGES:
            active_stage = "development"

        sf_rows = cur.execute(
            "SELECT * FROM rpa_subflows WHERE project_id = ? ORDER BY sort_order ASC",
            (project_id,),
        ).fetchall()
        subflows = [_row_to_subflow(r) for r in sf_rows]
        active_subflow = None
        if req.subflow_id:
            active_subflow = next((s for s in subflows if s["id"] == req.subflow_id), None)
        if active_subflow is None and subflows:
            active_subflow = subflows[0]

        configs = [
            _row_to_config(r)
            for r in cur.execute("SELECT * FROM rpa_configs WHERE project_id = ?", (project_id,)).fetchall()
        ]
        modules = [
            _row_to_module(r)
            for r in cur.execute("SELECT * FROM rpa_modules WHERE project_id = ?", (project_id,)).fetchall()
        ]
        recent_msgs = [
            _row_to_message(r)
            for r in cur.execute(
                "SELECT * FROM rpa_messages WHERE project_id = ? ORDER BY seq_no DESC LIMIT 8",
                (project_id,),
            ).fetchall()
        ]
        recent_msgs.reverse()

        max_seq_row = cur.execute(
            "SELECT COALESCE(MAX(seq_no), 0) AS m FROM rpa_messages WHERE project_id = ?",
            (project_id,),
        ).fetchone()
        next_seq = int(max_seq_row["m"] or 0) + 1

        user_msg_id = f"rpa_msg_{uuid.uuid4().hex[:12]}"
        att_names = [str(m.get("name") or "") for m in att_meta_list]
        display_user_msg = user_msg or (f"[上传附件: {', '.join(att_names)}]" if att_names else "")
        cur.execute(
            """
            INSERT INTO rpa_messages (id, project_id, user_id, stage, role, content, meta_json, seq_no)
            VALUES (?, ?, ?, ?, 'user', ?, ?, ?)
            """,
            (
                user_msg_id,
                project_id,
                str(current_user.get("id") or ""),
                active_stage,
                display_user_msg,
                json.dumps(
                    {
                        "subflow_id": active_subflow["id"] if active_subflow else None,
                        "attachments": att_meta_list,
                    },
                    ensure_ascii=False,
                ),
                next_seq,
            ),
        )
        if req.reset_conversation:
            cur.execute("UPDATE rpa_projects SET agy_conversation_id = '' WHERE id = ?", (project_id,))
            project_dict["agy_conversation_id"] = ""
        if active_stage != project_dict["stage"]:
            cur.execute("UPDATE rpa_projects SET stage = ? WHERE id = ?", (active_stage, project_id))

        # 检索当前开发阶段匹配的已验证知识库资产（RAG 注入）
        stage_layers = STAGE_KB_LAYERS.get(active_stage, ["L1", "L2"])
        all_verified_kb = _load_kb_assets(conn, status_filter="verified")
        rag_query = " ".join(
            p
            for p in (
                user_msg,
                str(project_dict.get("name") or ""),
                str((active_subflow or {}).get("name") or ""),
            )
            if p
        )
        kb_hits = search_kb_assets(
            all_verified_kb,
            query=rag_query,
            layers=stage_layers,
            status_filter="verified",
            top_k=4,
        )
        kb_context_str = format_kb_rag_context(active_stage, kb_hits)
        kb_match_summaries = [
            {
                "id": h["id"],
                "layer": h["layer"],
                "name": h["name"],
                "current_version": h["current_version"],
                "match_reason": h.get("_match_reason") or "",
            }
            for h in kb_hits
        ]
        conn.commit()
    finally:
        conn.close()

    normalized_main_flow = _ensure_main_flow(project_dict.get("main_flow"), subflows)
    prompt_text = build_rpa_chat_prompt(
        stage=active_stage,
        user_message=user_msg,
        project=project_dict,
        active_subflow=active_subflow,
        configs=configs,
        modules=modules,
        recent_messages=recent_msgs,
        force_flow_ir=req.use_flow_ir_schema,
        inline_docs=inline_docs,
        bridge_file_names=[str(f.get("name") or "") for f in bridge_files],
        kb_context=kb_context_str,
        canvas_scope=req.canvas_scope,
        all_subflows=subflows,
        main_flow=normalized_main_flow,
    )
    conv_id_to_use = None if req.reset_conversation else (project_dict.get("agy_conversation_id") or None)
    schema_obj = export_flow_ir_json_schema() if req.use_flow_ir_schema else None
    target_sf_id = active_subflow["id"] if active_subflow else None
    req_model = (req.model or "").strip() or None

    async def sse_gen() -> AsyncIterator[str]:
        status_info = await bridge_hub.get_status()
        use_agy = engine == "agy" or (engine == "auto" and status_info.get("online"))
        used_model = (
            req_model
            if use_agy
            else (
                req_model
                if (engine == "fallback" or (req_model and not _is_agy_only_model(req_model)))
                else str(status_info.get("fallback_model") or "")
            )
        )

        chunks: List[str] = []
        final_response = ""
        final_flow_ir: Optional[Dict[str, Any]] = None
        final_conv_id = conv_id_to_use or ""
        final_error = ""
        final_usage: Dict[str, Any] = {}

        if use_agy:
            stream_iter = bridge_hub.dispatch_and_stream(
                prompt=prompt_text,
                user_id=str(current_user.get("id") or ""),
                conversation_id=conv_id_to_use,
                json_schema=schema_obj,
                timeout_seconds=310,
                attachments=bridge_files,
                model=req_model,
            )
        else:
            if fallback_images:
                mm_content: List[Dict[str, Any]] = [{"type": "text", "text": prompt_text}]
                for img in fallback_images:
                    mm_content.append(
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:{img['mime_type']};base64,{img['content_base64']}"
                            },
                        }
                    )
                fallback_messages: List[Dict[str, Any]] = [{"role": "user", "content": mm_content}]
            else:
                fallback_messages = [{"role": "user", "content": prompt_text}]
            fallback_override = (
                req_model
                if (engine == "fallback" or (req_model and not _is_agy_only_model(req_model)))
                else None
            )
            stream_iter = bridge_hub.stream_openai_fallback(
                messages=fallback_messages,
                model=fallback_override,
            )

        async for evt in stream_iter:
            etype = evt.get("type")
            if etype == "keepalive":
                yield ": keepalive\n\n"
                continue
            if evt.get("conversation_id"):
                final_conv_id = str(evt["conversation_id"])
            if etype == "delta":
                chunks.append(str(evt.get("content") or ""))
                yield f"data: {json.dumps(evt, ensure_ascii=False)}\n\n"
                continue
            if etype == "error":
                final_error = str(evt.get("message") or "推理出错")
                yield f"data: {json.dumps(evt, ensure_ascii=False)}\n\n"
                continue
            if etype == "cancelled":
                final_error = str(evt.get("message") or "推理已取消")
                yield f"data: {json.dumps(evt, ensure_ascii=False)}\n\n"
                continue
            if etype == "done":
                final_response = str(evt.get("response") or "".join(chunks))
                if isinstance(evt.get("flow_ir"), dict):
                    final_flow_ir = evt["flow_ir"]
                if isinstance(evt.get("usage"), dict):
                    final_usage = evt["usage"]

                applied_summary: Optional[Dict[str, Any]] = None
                if req.auto_apply_ir and final_flow_ir:
                    db_conn = get_db()
                    try:
                        applied_summary = _apply_flow_ir_updates(
                            db_conn,
                            project_id=project_id,
                            target_subflow_id=target_sf_id,
                            flow_ir_payload=final_flow_ir,
                        )
                    except Exception:
                        applied_summary = None
                    finally:
                        db_conn.close()

                # 落库助手回答与最新 agy conversation_id
                asst_text = final_response
                if final_flow_ir and isinstance(final_flow_ir.get("assistant_reply"), str):
                    reply_head = final_flow_ir["assistant_reply"].strip()
                    if reply_head and not asst_text.strip().startswith(reply_head):
                        asst_text = reply_head

                asst_msg_id = f"rpa_msg_{uuid.uuid4().hex[:12]}"
                db_conn = get_db()
                try:
                    c = db_conn.cursor()
                    if final_conv_id:
                        c.execute(
                            "UPDATE rpa_projects SET agy_conversation_id = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                            (final_conv_id, project_id),
                        )
                    m_seq = c.execute(
                        "SELECT COALESCE(MAX(seq_no), 0) AS m FROM rpa_messages WHERE project_id = ?",
                        (project_id,),
                    ).fetchone()
                    asst_seq = int(m_seq["m"] or 0) + 1
                    c.execute(
                        """
                        INSERT INTO rpa_messages (id, project_id, user_id, stage, role, content, meta_json, seq_no)
                        VALUES (?, ?, ?, ?, 'assistant', ?, ?, ?)
                        """,
                        (
                            asst_msg_id,
                            project_id,
                            str(current_user.get("id") or ""),
                            active_stage,
                            asst_text or "(已完成)",
                            json.dumps(
                                {
                                    "has_flow_ir": bool(final_flow_ir),
                                    "applied_summary": applied_summary,
                                    "usage": final_usage,
                                    "model": used_model or "",
                                    "kb_matches": kb_match_summaries,
                                },
                                ensure_ascii=False,
                            ),
                            asst_seq,
                        ),
                    )
                    db_conn.commit()
                finally:
                    db_conn.close()

                done_payload = {
                    **evt,
                    "user_message_id": user_msg_id,
                    "assistant_message_id": asst_msg_id,
                    "display_content": asst_text or final_response,
                    "applied": bool(applied_summary),
                    "applied_summary": applied_summary,
                    "kb_matches": kb_match_summaries,
                }
                yield f"data: {json.dumps(done_payload, ensure_ascii=False)}\n\n"
                continue

            yield f"data: {json.dumps(evt, ensure_ascii=False)}\n\n"

        # 若因异常/取消退出且尚未落库助手消息，记录错误摘要保持问答配对
        if final_error and not final_response:
            db_conn = get_db()
            try:
                c = db_conn.cursor()
                m_seq = c.execute(
                    "SELECT COALESCE(MAX(seq_no), 0) AS m FROM rpa_messages WHERE project_id = ?",
                    (project_id,),
                ).fetchone()
                asst_seq = int(m_seq["m"] or 0) + 1
                c.execute(
                    """
                    INSERT INTO rpa_messages (id, project_id, user_id, stage, role, content, meta_json, seq_no)
                    VALUES (?, ?, ?, ?, 'assistant', ?, ?, ?)
                    """,
                    (
                        f"rpa_msg_{uuid.uuid4().hex[:12]}",
                        project_id,
                        str(current_user.get("id") or ""),
                        active_stage,
                        f"[{final_error}]",
                        json.dumps({"error": final_error}, ensure_ascii=False),
                        asst_seq,
                    ),
                )
                db_conn.commit()
            finally:
                db_conn.close()

    return StreamingResponse(
        sse_gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


# ==============================================================================
# Phase 3：RPA 知识库（L1~L4）与 Flow-to-Doc 交付手册 / 云端笔记对接
# ==============================================================================


@router.get("/kb/assets")
def list_kb_assets(
    layer: Optional[str] = None,
    status: Optional[str] = None,
    q: str = "",
    limit: int = 50,
    _: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """检索或列出 RPA 知识库资产（L1~L4）。"""
    conn = get_db()
    try:
        assets = _load_kb_assets(conn, layer=layer, status_filter=status)
        if q and q.strip():
            matched = search_kb_assets(
                assets,
                query=q.strip(),
                layers=[layer] if (layer and layer in VALID_KB_LAYERS) else None,
                status_filter=status if (status and status in VALID_KB_STATUSES) else None,
                top_k=max(1, min(100, limit)),
            )
            return {"assets": matched, "total": len(matched)}
        capped = assets[: max(1, min(100, limit))]
        return {"assets": capped, "total": len(assets)}
    finally:
        conn.close()


@router.post("/kb/assets")
def create_kb_asset(
    req: CreateKbAssetRequest,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """新建 RPA 知识库资产（自动泛化脱敏 + 质量门禁）。"""
    layer = req.layer.strip().upper()
    if layer not in VALID_KB_LAYERS:
        raise HTTPException(status_code=400, detail=f"layer 必须为 {VALID_KB_LAYERS}")

    conn = get_db()
    try:
        res = _upsert_kb_asset_record(
            conn,
            layer=layer,
            name=req.name,
            summary=req.summary,
            tags=req.tags,
            content=req.content,
            owner_user_id=str(current_user.get("id") or ""),
            user_confirmed=req.user_confirmed,
            changelog=req.changelog or "初始入库",
        )
        return res
    finally:
        conn.close()


@router.get("/kb/assets/{asset_id}")
def get_kb_asset_detail(
    asset_id: str,
    _: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """获取单条知识库资产详情及其历史版本链。"""
    conn = get_db()
    try:
        cur = conn.cursor()
        row = cur.execute("SELECT * FROM rpa_kb_assets WHERE id = ?", (asset_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="知识库资产不存在")
        ver_rows = cur.execute(
            "SELECT * FROM rpa_kb_versions WHERE asset_id = ? ORDER BY created_at DESC, rowid DESC",
            (asset_id,),
        ).fetchall()
        return {
            "asset": _row_to_kb_asset(row),
            "versions": [_row_to_kb_version(v) for v in ver_rows],
        }
    finally:
        conn.close()


@router.put("/kb/assets/{asset_id}")
def update_kb_asset(
    asset_id: str,
    req: UpdateKbAssetRequest,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """迭代更新知识库资产，自动生成新版本号并保留版本历史。"""
    conn = get_db()
    try:
        cur = conn.cursor()
        row = cur.execute("SELECT * FROM rpa_kb_assets WHERE id = ?", (asset_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="知识库资产不存在")
        if (
            not is_any_admin(current_user)
            and row["owner_user_id"]
            and row["owner_user_id"] != current_user.get("id")
        ):
            raise HTTPException(status_code=403, detail="无权修改他人创建的知识库资产")

        existing_asset = _row_to_kb_asset(row)
        layer = existing_asset["layer"]
        next_name = req.name.strip() if req.name is not None else existing_asset["name"]
        next_summary = req.summary.strip() if req.summary is not None else existing_asset["summary"]
        next_tags = req.tags if req.tags is not None else existing_asset["tags"]
        raw_content = req.content if req.content is not None else existing_asset["content"]

        sanitized, replacements = sanitize_kb_content(layer, raw_content)
        gate = evaluate_kb_quality_gate(
            layer,
            sanitized,
            user_confirmed=(req.user_confirmed or req.force_status == "verified"),
        )
        next_status = gate["target_status"]
        if req.force_status in VALID_KB_STATUSES:
            if req.force_status == "verified" and not gate["passed"]:
                raise HTTPException(
                    status_code=400,
                    detail="质量门禁未通过，无法标记为 verified: " + "；".join(gate["issues"]),
                )
            next_status = req.force_status

        content_changed = sanitized != existing_asset["content"]
        next_ver = bump_kb_version(existing_asset["current_version"]) if content_changed else existing_asset["current_version"]
        content_str = json.dumps(sanitized, ensure_ascii=False)
        tags_str = json.dumps([str(t).strip() for t in next_tags if str(t).strip()][:12], ensure_ascii=False)

        cur.execute(
            """
            UPDATE rpa_kb_assets
            SET name = ?, summary = ?, tags_json = ?, content_json = ?,
                status = ?, current_version = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (next_name, next_summary, tags_str, content_str, next_status, next_ver, asset_id),
        )
        if content_changed:
            cur.execute(
                """
                INSERT INTO rpa_kb_versions (id, asset_id, version, changelog, content_json, author_user_id)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    f"rpa_kbv_{uuid.uuid4().hex[:12]}",
                    asset_id,
                    next_ver,
                    (req.changelog or "迭代更新")[:300],
                    content_str,
                    str(current_user.get("id") or ""),
                ),
            )
        conn.commit()
        updated_row = cur.execute("SELECT * FROM rpa_kb_assets WHERE id = ?", (asset_id,)).fetchone()
        ver_rows = cur.execute(
            "SELECT * FROM rpa_kb_versions WHERE asset_id = ? ORDER BY created_at DESC, rowid DESC",
            (asset_id,),
        ).fetchall()
        return {
            "asset": _row_to_kb_asset(updated_row),
            "versions": [_row_to_kb_version(v) for v in ver_rows],
            "sanitized_replacements": replacements,
            "quality_gate": gate,
        }
    finally:
        conn.close()


@router.delete("/kb/assets/{asset_id}")
def delete_kb_asset(
    asset_id: str,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    conn = get_db()
    try:
        cur = conn.cursor()
        row = cur.execute("SELECT * FROM rpa_kb_assets WHERE id = ?", (asset_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="知识库资产不存在")
        if (
            not is_any_admin(current_user)
            and row["owner_user_id"]
            and row["owner_user_id"] != current_user.get("id")
        ):
            raise HTTPException(status_code=403, detail="无权删除他人创建的知识库资产")
        cur.execute("DELETE FROM rpa_kb_versions WHERE asset_id = ?", (asset_id,))
        cur.execute("DELETE FROM rpa_kb_assets WHERE id = ?", (asset_id,))
        conn.commit()
        return {"ok": True}
    finally:
        conn.close()


@router.get("/kb/assets/{asset_id}/diff")
def diff_kb_asset_versions(
    asset_id: str,
    from_version: str,
    to_version: str,
    _: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """对比指定知识库资产的两个历史版本差异（Unified Diff）。"""
    conn = get_db()
    try:
        cur = conn.cursor()
        asset_row = cur.execute("SELECT * FROM rpa_kb_assets WHERE id = ?", (asset_id,)).fetchone()
        if not asset_row:
            raise HTTPException(status_code=404, detail="知识库资产不存在")
        v_from = cur.execute(
            "SELECT * FROM rpa_kb_versions WHERE asset_id = ? AND version = ? LIMIT 1",
            (asset_id, from_version.strip()),
        ).fetchone()
        v_to = cur.execute(
            "SELECT * FROM rpa_kb_versions WHERE asset_id = ? AND version = ? LIMIT 1",
            (asset_id, to_version.strip()),
        ).fetchone()
        if not v_from or not v_to:
            raise HTTPException(status_code=404, detail="指定的历史版本号不存在")
        from_obj = _row_to_kb_version(v_from)
        to_obj = _row_to_kb_version(v_to)
        diff_text = diff_kb_versions(
            from_obj["content"],
            to_obj["content"],
            layer=asset_row["layer"],
            from_label=from_obj["version"],
            to_label=to_obj["version"],
        )
        return {
            "asset_id": asset_id,
            "from_version": from_obj["version"],
            "to_version": to_obj["version"],
            "diff": diff_text,
        }
    finally:
        conn.close()


@router.post("/kb/promote-from-project")
def promote_project_assets_to_kb(
    req: PromoteProjectToKbRequest,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """从项目中一键沉淀已验收子流程（L2）、Python 模块（L1）与 UI 元素（L3）至知识库。"""
    conn = get_db()
    try:
        proj_row = _get_project_or_404(conn, req.project_id, current_user)
        cur = conn.cursor()
        candidates: List[Dict[str, Any]] = []
        base_tags = [str(t).strip() for t in (req.tags or []) if str(t).strip()]
        if proj_row["name"]:
            base_tags.append(str(proj_row["name"]))

        if req.subflow_id:
            sf_row = cur.execute(
                "SELECT * FROM rpa_subflows WHERE id = ? AND project_id = ?",
                (req.subflow_id, req.project_id),
            ).fetchone()
            if not sf_row:
                raise HTTPException(status_code=404, detail="子流程不存在")
            sf_dict = _row_to_subflow(sf_row)
            sanitized_l2, repl_l2 = sanitize_kb_content("L2", {"flow_ir": sf_dict["flow_ir"]})
            gate_l2 = evaluate_kb_quality_gate("L2", sanitized_l2, user_confirmed=req.user_confirmed)
            candidates.append(
                {
                    "layer": "L2",
                    "name": f"{proj_row['name']}::{sf_dict['name']}",
                    "summary": f"来源于项目「{proj_row['name']}」{sf_dict['layer_code']}层子流程模式",
                    "tags": list(dict.fromkeys(base_tags + ["L2", sf_dict["layer_code"]])),
                    "content": sanitized_l2,
                    "sanitized_replacements": repl_l2,
                    "quality_gate": gate_l2,
                }
            )

        mod_rows = cur.execute("SELECT * FROM rpa_modules WHERE project_id = ?", (req.project_id,)).fetchall()
        selected_mids = set(req.module_ids or [])
        for mr in mod_rows:
            if selected_mids and mr["id"] not in selected_mids:
                continue
            if not selected_mids and not req.subflow_id:
                continue
            mod_dict = _row_to_module(mr)
            sanitized_l1, repl_l1 = sanitize_kb_content(
                "L1",
                {"filename": mod_dict["filename"], "code": mod_dict["code"]},
            )
            gate_l1 = evaluate_kb_quality_gate("L1", sanitized_l1, user_confirmed=req.user_confirmed)
            candidates.append(
                {
                    "layer": "L1",
                    "name": mod_dict["filename"],
                    "summary": mod_dict["summary"] or f"项目模块 {mod_dict['filename']}",
                    "tags": list(dict.fromkeys(base_tags + ["L1"])),
                    "content": sanitized_l1,
                    "sanitized_replacements": repl_l1,
                    "quality_gate": gate_l1,
                }
            )

        if req.ui_element_ids:
            el_rows = cur.execute("SELECT * FROM rpa_ui_elements WHERE project_id = ?", (req.project_id,)).fetchall()
            el_set = set(req.ui_element_ids)
            for er in el_rows:
                if er["id"] not in el_set:
                    continue
                el_dict = _row_to_ui_element(er)
                sanitized_l3, repl_l3 = sanitize_kb_content(
                    "L3",
                    {
                        "process_name": el_dict["process_name"],
                        "window_class": el_dict["window_class"],
                        "window_title": el_dict["window_title"],
                        "control_path": el_dict["control_path"],
                    },
                )
                gate_l3 = evaluate_kb_quality_gate("L3", sanitized_l3, user_confirmed=req.user_confirmed)
                candidates.append(
                    {
                        "layer": "L3",
                        "name": el_dict["name"],
                        "summary": el_dict["notes"] or el_dict["window_title"] or el_dict["name"],
                        "tags": list(dict.fromkeys(base_tags + ["L3"])),
                        "content": sanitized_l3,
                        "sanitized_replacements": repl_l3,
                        "quality_gate": gate_l3,
                    }
                )

        if req.dry_run:
            return {"dry_run": True, "candidates": candidates}

        saved_items: List[Dict[str, Any]] = []
        owner_uid = str(current_user.get("id") or "")
        for cand in candidates:
            saved = _upsert_kb_asset_record(
                conn,
                layer=cand["layer"],
                name=cand["name"],
                summary=cand["summary"],
                tags=cand["tags"],
                content=cand["content"],
                owner_user_id=owner_uid,
                user_confirmed=req.user_confirmed,
                changelog=f"从项目「{proj_row['name']}」验收沉淀",
            )
            saved_items.append(saved["asset"])

        return {"dry_run": False, "saved_count": len(saved_items), "assets": saved_items, "candidates": candidates}
    finally:
        conn.close()


@router.post("/kb/import-legacy")
def import_legacy_project_to_kb(
    req: ImportLegacyKbRequest,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """批量导入历史成熟项目的 flow_copy JSON 与 modules/*.py 并拆解为 L1/L2/L3 知识库资产。"""
    candidates = extract_legacy_project_candidates(
        flow_copies=req.flow_copies,
        py_modules=req.python_modules,
    )
    extra_tags = [str(t).strip() for t in (req.tags or []) if str(t).strip()]
    for c in candidates:
        if extra_tags:
            c["tags"] = list(dict.fromkeys((c.get("tags") or []) + extra_tags))
        c["quality_gate"] = evaluate_kb_quality_gate(
            c["layer"],
            c["content"],
            user_confirmed=req.user_confirmed,
        )

    if req.dry_run:
        return {"dry_run": True, "candidates": candidates}

    conn = get_db()
    try:
        owner_uid = str(current_user.get("id") or "")
        saved_assets: List[Dict[str, Any]] = []
        for c in candidates:
            saved = _upsert_kb_asset_record(
                conn,
                layer=c["layer"],
                name=c["name"],
                summary=c["summary"],
                tags=c.get("tags") or [],
                content=c["content"],
                owner_user_id=owner_uid,
                user_confirmed=req.user_confirmed,
                changelog="历史成熟项目反向导入学习",
            )
            saved_assets.append(saved["asset"])
        return {"dry_run": False, "saved_count": len(saved_assets), "assets": saved_assets}
    finally:
        conn.close()


@router.post("/kb/assets/{asset_id}/apply")
def apply_kb_asset_to_project(
    asset_id: str,
    req: ApplyKbAssetRequest,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """将知识库 L1/L2/L3 资产一键复用到指定 RPA 项目（并递增 use_count）。"""
    conn = get_db()
    try:
        _get_project_or_404(conn, req.project_id, current_user)
        cur = conn.cursor()
        row = cur.execute("SELECT * FROM rpa_kb_assets WHERE id = ?", (asset_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="知识库资产不存在")

        asset = _row_to_kb_asset(row)
        layer = asset["layer"]
        content = asset["content"]
        applied_detail: Dict[str, Any] = {"layer": layer, "asset_name": asset["name"]}

        if layer == "L1":
            fname = _normalize_module_filename(str(content.get("filename") or asset["name"]))
            code = str(content.get("code") or "")
            mid = f"rpa_mod_{uuid.uuid4().hex[:12]}"
            cur.execute(
                """
                INSERT INTO rpa_modules (id, project_id, filename, summary, code, updated_at)
                VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(project_id, filename) DO UPDATE SET
                    summary = excluded.summary,
                    code = excluded.code,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (mid, req.project_id, fname, asset["summary"][:300], code),
            )
            applied_detail["module_filename"] = fname
        elif layer == "L2":
            ir = content.get("flow_ir")
            if not isinstance(ir, dict):
                raise HTTPException(status_code=400, detail="L2 资产缺少 flow_ir 结构")
            ir_json = json.dumps(ir, ensure_ascii=False)
            if req.create_new_subflow or not req.target_subflow_id:
                new_sf_id = f"rpa_sf_{uuid.uuid4().hex[:12]}"
                sf_name = str(ir.get("name") or asset["name"]).split("::")[-1][:64]
                cur.execute(
                    """
                    INSERT INTO rpa_subflows (id, project_id, layer_code, name, sort_order, flow_ir_json, acceptance_status)
                    VALUES (?, ?, '02', ?, 25, ?, 'draft')
                    """,
                    (new_sf_id, req.project_id, sf_name, ir_json),
                )
                applied_detail["subflow_id"] = new_sf_id
                applied_detail["subflow_name"] = sf_name
            else:
                sf_row = cur.execute(
                    "SELECT * FROM rpa_subflows WHERE id = ? AND project_id = ?",
                    (req.target_subflow_id, req.project_id),
                ).fetchone()
                if not sf_row:
                    raise HTTPException(status_code=404, detail="目标子流程不存在")
                cur.execute(
                    "UPDATE rpa_subflows SET flow_ir_json = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (ir_json, req.target_subflow_id),
                )
                applied_detail["subflow_id"] = req.target_subflow_id
                applied_detail["subflow_name"] = sf_row["name"]

            # 同步补齐依赖的 config.ini / cloud_var 占位键
            added_cfgs: List[str] = []
            for ck in content.get("required_configs") or []:
                key_name = str(ck).strip()
                if not key_name:
                    continue
                cur.execute(
                    """
                    INSERT INTO rpa_configs (id, project_id, kind, section, key_name, default_value, var_type, description)
                    VALUES (?, ?, 'config_ini', 'general', ?, '', 'string', ?)
                    ON CONFLICT(project_id, kind, section, key_name) DO NOTHING
                    """,
                    (f"rpa_cfg_{uuid.uuid4().hex[:12]}", req.project_id, key_name, f"复用 L2 模式「{asset['name']}」自动注入"),
                )
                added_cfgs.append(key_name)
            for cv in content.get("required_cloud_vars") or []:
                key_name = str(cv).strip()
                if not key_name:
                    continue
                cur.execute(
                    """
                    INSERT INTO rpa_configs (id, project_id, kind, section, key_name, default_value, var_type, description)
                    VALUES (?, ?, 'cloud_var', 'credential', ?, '', 'password', ?)
                    ON CONFLICT(project_id, kind, section, key_name) DO NOTHING
                    """,
                    (f"rpa_cfg_{uuid.uuid4().hex[:12]}", req.project_id, key_name, f"复用 L2 模式「{asset['name']}」所需云端变量"),
                )
                added_cfgs.append(key_name)
            applied_detail["added_configs"] = added_cfgs
        elif layer == "L3":
            el_id = f"rpa_el_{uuid.uuid4().hex[:12]}"
            ctrl_json = json.dumps(content.get("control_path") or [], ensure_ascii=False)
            cur.execute(
                """
                INSERT INTO rpa_ui_elements (id, project_id, name, process_name, window_class, window_title, control_path_json, notes)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    el_id,
                    req.project_id,
                    asset["name"][:100],
                    str(content.get("process_name") or "")[:100],
                    str(content.get("window_class") or "")[:120],
                    str(content.get("window_title") or "")[:200],
                    ctrl_json,
                    asset["summary"][:500],
                ),
            )
            applied_detail["ui_element_id"] = el_id
        elif layer == "L4":
            applied_detail["diagnostic_tip"] = (
                f"【{asset['name']}】根因：{content.get('root_cause', '')}；修复方案：{content.get('fix_solution', '')}"
            )

        cur.execute(
            "UPDATE rpa_kb_assets SET use_count = use_count + 1 WHERE id = ?",
            (asset_id,),
        )
        cur.execute(
            "UPDATE rpa_projects SET updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (req.project_id,),
        )
        conn.commit()
        return {"ok": True, "applied": applied_detail}
    finally:
        conn.close()


@router.post("/projects/{project_id}/export-manual")
def export_rpa_project_manual(
    project_id: str,
    req: ExportManualRequest,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """Flow-to-Doc：将项目 Flow IR + Python 模块 + 双层参数账本生成分受众交付手册/SIT 报告，支持写入云端笔记、导出 .docx 与 .xlsx。"""
    mtype = (req.manual_type or "user").strip().lower()
    if mtype == "all":
        mtype = "test"
    if mtype not in VALID_MANUAL_TYPES:
        raise HTTPException(status_code=400, detail=f"manual_type 必须为 {VALID_MANUAL_TYPES}")

    conn = get_db()
    try:
        proj_row = _get_project_or_404(conn, project_id, current_user)
        project_dict = _row_to_project(proj_row)
        cur = conn.cursor()

        subflows = [
            _row_to_subflow(r)
            for r in cur.execute(
                "SELECT * FROM rpa_subflows WHERE project_id = ? ORDER BY sort_order ASC, updated_at ASC",
                (project_id,),
            ).fetchall()
        ]
        configs = [
            _row_to_config(r)
            for r in cur.execute(
                "SELECT * FROM rpa_configs WHERE project_id = ? ORDER BY kind ASC, section ASC, key_name ASC",
                (project_id,),
            ).fetchall()
        ]
        modules = [
            _row_to_module(r)
            for r in cur.execute(
                "SELECT * FROM rpa_modules WHERE project_id = ? ORDER BY filename ASC",
                (project_id,),
            ).fetchall()
        ]
        ui_elements = [
            _row_to_ui_element(r)
            for r in cur.execute(
                "SELECT * FROM rpa_ui_elements WHERE project_id = ? ORDER BY updated_at DESC",
                (project_id,),
            ).fetchall()
        ]
        l4_assets = _load_kb_assets(conn, layer="L4", status_filter="verified")
        kb_pitfalls = search_kb_assets(
            l4_assets,
            query=f"{project_dict.get('name', '')} {project_dict.get('description', '')}",
            layers=["L4"],
            status_filter="verified",
            top_k=5,
        )

        doc_bundle = generate_project_manual(
            project=project_dict,
            subflows=subflows,
            configs=configs,
            modules=modules,
            ui_elements=ui_elements,
            kb_pitfalls=kb_pitfalls,
            include_module_code_pages=req.include_module_code_pages,
            custom_title=req.title,
            manual_type=mtype,
        )

        saved_note_info: Optional[Dict[str, Any]] = None
        if req.save_to_notes:
            uid = str(current_user.get("id") or "")
            author_name = str(current_user.get("name") or current_user.get("username") or "成员")
            folder_name = (req.folder_name or "RPA 交付手册").strip()[:80] or "RPA 交付手册"
            now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

            folder_row = cur.execute(
                "SELECT id, name FROM note_folders WHERE user_id = ? AND name = ? LIMIT 1",
                (uid, folder_name),
            ).fetchone()
            if folder_row:
                folder_id = folder_row["id"]
            else:
                folder_id = f"folder_rpa_{uuid.uuid4().hex[:10]}"
                cur.execute(
                    "INSERT INTO note_folders (id, user_id, name, created_at) VALUES (?, ?, ?, ?)",
                    (folder_id, uid, folder_name, now_str),
                )

            note_id = f"note_rpa_{uuid.uuid4().hex[:12]}"
            code_pages_json = json.dumps(doc_bundle["code_pages"], ensure_ascii=False)
            cur.execute(
                """
                INSERT INTO notes (
                    id, user_id, folder_id, title, content, code_pages,
                    updated_at, is_public, author_name, revision
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, 1)
                """,
                (
                    note_id,
                    uid,
                    folder_id,
                    doc_bundle["title"],
                    doc_bundle["manual_markdown"],
                    code_pages_json,
                    now_str,
                    author_name,
                ),
            )
            cur.execute(
                """
                INSERT INTO note_snapshots (
                    id, note_id, user_id, author_name, message, title, code_pages, revision, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (
                    f"snap_rpa_{uuid.uuid4().hex[:10]}",
                    note_id,
                    uid,
                    author_name,
                    "Flow-to-Doc 自动生成初始交付手册",
                    doc_bundle["title"],
                    code_pages_json,
                    now_str,
                ),
            )
            conn.commit()
            saved_note_info = {
                "id": note_id,
                "title": doc_bundle["title"],
                "folder_id": folder_id,
                "folder_name": folder_name,
            }
            try:
                record_audit_log(
                    operator_name=author_name,
                    operator_username=str(current_user.get("username") or ""),
                    action="RPA 手册归档云端笔记",
                    target_name=doc_bundle["title"],
                    details=f"project_id={project_id}, manual_type={mtype}, note_id={note_id}",
                )
            except Exception:
                pass

        sit_data_obj = doc_bundle.pop("sit_data", None)
        resp: Dict[str, Any] = {
            **doc_bundle,
            "saved_note": saved_note_info,
        }
        safe_fname = "".join(
            ch if ch not in '<>:"/\\|?*' else "_" for ch in doc_bundle["title"]
        ).strip(". ") or "RPA_Manual"
        if req.include_docx:
            docx_bytes = build_minimal_docx_bytes(doc_bundle["title"], doc_bundle["manual_markdown"])
            resp["docx_base64"] = base64.b64encode(docx_bytes).decode("ascii")
            resp["docx_filename"] = f"{safe_fname}.docx"
        if req.include_xlsx:
            if sit_data_obj is None:
                sit_bundle = generate_project_manual(
                    project=project_dict,
                    subflows=subflows,
                    configs=configs,
                    modules=modules,
                    ui_elements=ui_elements,
                    kb_pitfalls=kb_pitfalls,
                    include_module_code_pages=False,
                    custom_title=req.title,
                    manual_type="sit",
                )
                sit_data_obj = sit_bundle.get("sit_data")
            if isinstance(sit_data_obj, dict):
                xlsx_bytes = build_sit_report_xlsx_bytes(sit_data_obj)
                resp["xlsx_base64"] = base64.b64encode(xlsx_bytes).decode("ascii")
                resp["xlsx_filename"] = f"{safe_fname}.xlsx"
        return resp
    finally:
        conn.close()
