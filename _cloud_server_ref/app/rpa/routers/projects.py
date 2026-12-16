# -*- coding: utf-8 -*-
"""RPA 项目、5 层子流程、双层参数账本、Python 模块、元素库、交付包 ZIP 与手册导出路由（Python 3.8 兼容）。"""

import base64
import datetime
import json
import time
import urllib.parse
import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response

from app.database import get_db
from app.routers.audit import record_audit_log
from app.rpa.client_agent_hub import client_agent_hub
from app.rpa.doc_generator import (
    VALID_MANUAL_TYPES,
    build_delivery_zip_bytes,
    build_minimal_docx_bytes,
    build_sit_report_xlsx_bytes,
    generate_project_manual,
)
from app.rpa.flow_builder import HardcodeBlockedError, compile_main_selection
from app.rpa.isearch_project_io import build_native_isearch_project_zip_bytes
from app.rpa.kb_engine import search_kb_assets
from app.rpa.routers.common import (
    _VALID_ACCEPTANCE,
    _VALID_CONFIG_KINDS,
    _VALID_STAGES,
    _ensure_main_flow,
    _get_project_or_404,
    _load_kb_assets,
    _normalize_module_filename,
    _row_to_config,
    _row_to_message,
    _row_to_module,
    _row_to_project,
    _row_to_subflow,
    _row_to_ui_element,
)
from app.rpa.schemas import (
    CompileMainRequest,
    CreateProjectRequest,
    CreateSubflowRequest,
    ExportManualRequest,
    ImportProjectBundleRequest,
    ProjectEnvProbeRequest,
    SyncProjectToAgentRequest,
    UpdateProjectRequest,
    UpdateSubflowRequest,
    UpsertConfigRequest,
    UpsertModuleRequest,
    UpsertUiElementRequest,
)
from app.rpa.service_log import log_service_event
from app.rpa.skeleton import (
    build_default_main_flow,
    build_default_skeleton,
    ensure_subflow_start_node,
    normalize_subflow_name,
)
from app.rpa.sync_manifest import (
    deduplicate_project_subflows,
    list_project_snapshots,
    restore_project_snapshot,
)
from app.utils.security import is_any_admin, require_member

projects_router = APIRouter()


@projects_router.get("/projects")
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


@projects_router.post("/projects")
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


@projects_router.get("/projects/{project_id}")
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


@projects_router.get("/projects/{project_id}/snapshots")
def list_rpa_project_snapshots(
    project_id: str,
    limit: int = 20,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """列出 RPA 项目近期历史快照（支持对话内一键撤销与版本还原）。"""
    conn = get_db()
    try:
        _get_project_or_404(conn, project_id, current_user)
        snaps = list_project_snapshots(conn, project_id, limit=limit)
        return {"snapshots": snaps}
    finally:
        conn.close()


@projects_router.post("/projects/{project_id}/snapshots/{snapshot_id}/restore")
def restore_rpa_project_snapshot(
    project_id: str,
    snapshot_id: str,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """一键将项目主画布、子流程、Python 模块与配置还原至指定快照（还原前自动留档备份）。"""
    conn = get_db()
    try:
        proj_row = _get_project_or_404(conn, project_id, current_user)
        try:
            restore_res = restore_project_snapshot(conn, project_id, snapshot_id)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
    finally:
        conn.close()

    try:
        record_audit_log(
            operator_name=str(current_user.get("name") or current_user.get("username") or ""),
            operator_username=str(current_user.get("username") or ""),
            action="撤销还原 RPA 工程快照",
            target_name=str(proj_row["name"]),
            details=f"project_id={project_id}, snapshot_id={snapshot_id}",
        )
    except Exception:
        pass

    detail = get_rpa_project_detail(project_id, current_user)
    return {
        "ok": True,
        "restore": restore_res,
        "detail": detail,
    }


@projects_router.post("/projects/{project_id}/deduplicate-subflows")
def deduplicate_rpa_subflows(
    project_id: str,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """一键清理当前项目中同名重复子流程并重映射主画布连线（清理前自动保存快照支持撤销）。"""
    conn = get_db()
    try:
        _get_project_or_404(conn, project_id, current_user)
        dedup_res = deduplicate_project_subflows(conn, project_id)
    finally:
        conn.close()

    detail = get_rpa_project_detail(project_id, current_user)
    return {
        "ok": True,
        "dedup": dedup_res,
        "detail": detail,
    }


@projects_router.patch("/projects/{project_id}")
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

        returned_subflows: Optional[List[Dict[str, Any]]] = None
        if req.main_flow is not None:
            raw_mf = req.main_flow
            if req.sync_subflows:
                kept_sf_ids = {
                    str(n.get("subflow_id") or "")
                    for n in (raw_mf.get("nodes") or [])
                    if isinstance(n, dict)
                    and str(n.get("node_kind") or ("subflow" if n.get("subflow_id") else "")) == "subflow"
                    and n.get("subflow_id")
                }
                existing_sf_rows = cur.execute(
                    "SELECT id FROM rpa_subflows WHERE project_id = ?",
                    (project_id,),
                ).fetchall()
                existing_sf_ids = {str(r["id"]) for r in existing_sf_rows}
                if existing_sf_ids and not (kept_sf_ids & existing_sf_ids):
                    raise HTTPException(status_code=400, detail="主画布至少需要保留 1 个子流程")
                removed_sf_ids = [sid for sid in existing_sf_ids if sid not in kept_sf_ids]
                for rem_id in removed_sf_ids:
                    cur.execute(
                        "DELETE FROM rpa_subflows WHERE id = ? AND project_id = ?",
                        (rem_id, project_id),
                    )
            remaining_sfs = [
                _row_to_subflow(r)
                for r in cur.execute(
                    "SELECT * FROM rpa_subflows WHERE project_id = ? ORDER BY sort_order ASC, updated_at ASC",
                    (project_id,),
                ).fetchall()
            ]
            normalized_mf = _ensure_main_flow(
                raw_mf,
                remaining_sfs,
                auto_append_missing_subflows=not req.sync_subflows,
            )
            next_main_flow = json.dumps(normalized_mf, ensure_ascii=False)
            returned_subflows = remaining_sfs
        else:
            next_main_flow = (
                proj_row["main_flow_json"] if "main_flow_json" in proj_row.keys() else "{}"
            )

        next_conv = "" if req.reset_conversation else proj_row["agy_conversation_id"]
        next_target_agent = (
            req.target_agent_id.strip()
            if req.target_agent_id is not None
            else (proj_row["target_agent_id"] if "target_agent_id" in proj_row.keys() else "")
        )

        cur.execute(
            """
            UPDATE rpa_projects
            SET name = ?, description = ?, pro_dir = ?, stage = ?,
                requirements_ledger_json = ?, main_flow_json = ?, agy_conversation_id = ?,
                target_agent_id = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (
                next_name,
                next_desc,
                next_pro_dir,
                next_stage,
                next_ledger,
                next_main_flow,
                next_conv,
                next_target_agent,
                project_id,
            ),
        )
        conn.commit()
        updated = cur.execute("SELECT * FROM rpa_projects WHERE id = ?", (project_id,)).fetchone()
        resp: Dict[str, Any] = {"project": _row_to_project(updated)}
        if returned_subflows is not None:
            resp["subflows"] = returned_subflows
        return resp
    finally:
        conn.close()


@projects_router.post("/projects/{project_id}/compile-main")
def compile_main_rpa_flow(
    project_id: str,
    req: CompileMainRequest,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """批量编译主画布选中的子流程（包含其内部全部组件）与主画布逻辑组件为艺赛旗 flow_copy JSON。"""
    t0 = time.monotonic()
    conn = get_db()
    try:
        proj_row = _get_project_or_404(conn, project_id, current_user)
        proj_dict = _row_to_project(proj_row)
        cur = conn.cursor()
        subflows = [
            _row_to_subflow(r)
            for r in cur.execute(
                "SELECT * FROM rpa_subflows WHERE project_id = ? ORDER BY sort_order ASC, updated_at ASC",
                (project_id,),
            ).fetchall()
        ]
        modules = [
            _row_to_module(r)
            for r in cur.execute("SELECT * FROM rpa_modules WHERE project_id = ?", (project_id,)).fetchall()
        ]
        main_flow = _ensure_main_flow(proj_dict.get("main_flow"), subflows)
    finally:
        conn.close()

    try:
        out = compile_main_selection(
            main_flow=main_flow,
            subflows=subflows,
            python_modules=modules,
            pro_dir=proj_dict.get("pro_dir") or "",
            selected_node_ids=req.selected_node_ids,
            strict_hardcode=req.strict_hardcode,
        )
        log_service_event(
            service="compiler",
            action="compile_main",
            status="ok",
            duration_ms=(time.monotonic() - t0) * 1000.0,
            detail={
                "compiled_nodes": (out.get("stats") or {}).get("compiled_nodes", 0),
                "subflow_exports": len(out.get("subflow_exports") or []),
            },
            project_id=project_id,
            user_id=str(current_user.get("id") or ""),
        )
        return out
    except HardcodeBlockedError as exc:
        raise HTTPException(
            status_code=422,
            detail={"message": str(exc), "hardcode_warnings": exc.warnings},
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@projects_router.get("/projects/{project_id}/export-bundle")
def export_rpa_project_bundle(
    project_id: str,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """导出完整 RPA 工程包 JSON（可用于全量迁移、备份与跨环境导入，cloud_var 凭据默认清空脱敏）。"""
    conn = get_db()
    try:
        proj_row = _get_project_or_404(conn, project_id, current_user)
        proj_dict = _row_to_project(proj_row)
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
        for c in configs:
            if c.get("kind") == "cloud_var":
                c["default_value"] = ""
        modules = [
            _row_to_module(r)
            for r in cur.execute("SELECT * FROM rpa_modules WHERE project_id = ?", (project_id,)).fetchall()
        ]
        ui_elements = [
            _row_to_ui_element(r)
            for r in cur.execute("SELECT * FROM rpa_ui_elements WHERE project_id = ?", (project_id,)).fetchall()
        ]
        main_flow = _ensure_main_flow(proj_dict.get("main_flow"), subflows)
        log_service_event(
            service="rpa_api",
            action="export_bundle",
            status="ok",
            detail={"subflows": len(subflows), "modules": len(modules)},
            project_id=project_id,
            user_id=str(current_user.get("id") or ""),
        )
        return {
            "format": "dcm_rpa_project_bundle",
            "version": "1.0",
            "exported_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "project": {
                "name": proj_dict["name"],
                "description": proj_dict["description"],
                "pro_dir": proj_dict["pro_dir"],
                "stage": proj_dict["stage"],
                "requirements_ledger": proj_dict["requirements_ledger"],
            },
            "main_flow": main_flow,
            "subflows": subflows,
            "configs": configs,
            "modules": modules,
            "ui_elements": ui_elements,
        }
    finally:
        conn.close()


def _load_project_export_entities(
    project_id: str,
    current_user: Dict[str, Any],
) -> Dict[str, Any]:
    conn = get_db()
    try:
        proj_row = _get_project_or_404(conn, project_id, current_user)
        proj_dict = _row_to_project(proj_row)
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
            query=f"{proj_dict.get('name', '')} {proj_dict.get('description', '')}",
            layers=["L4"],
            status_filter="verified",
            top_k=5,
        )
        proj_dict["main_flow"] = _ensure_main_flow(proj_dict.get("main_flow"), subflows)
        return {
            "project": proj_dict,
            "subflows": subflows,
            "configs": configs,
            "modules": modules,
            "ui_elements": ui_elements,
            "kb_pitfalls": kb_pitfalls,
        }
    finally:
        conn.close()


@projects_router.get("/projects/{project_id}/export-delivery-zip")
def export_rpa_delivery_zip(
    project_id: str,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Response:
    """一键导出完整交付压缩包 (.zip)：config.ini + modules/*.py + flows/*.flow_copy.json + 4类手册/SIT报告 + 原生艺赛旗工程 + README。"""
    t0 = time.monotonic()
    entities = _load_project_export_entities(project_id, current_user)
    proj_dict = entities["project"]
    subflows = entities["subflows"]
    configs = entities["configs"]
    modules = entities["modules"]
    ui_elements = entities["ui_elements"]
    kb_pitfalls = entities["kb_pitfalls"]

    zip_bytes = build_delivery_zip_bytes(
        project=proj_dict,
        subflows=subflows,
        configs=configs,
        modules=modules,
        ui_elements=ui_elements,
        kb_pitfalls=kb_pitfalls,
    )
    raw_name = str(proj_dict.get("name") or "RPA_Project").strip()
    safe_dl = "".join(ch if ch not in '<>:"/\\|?*\r\n\t' else "_" for ch in raw_name).strip(". ") or "RPA_Project"
    utf8_fname = f"{safe_dl}_RPA交付包.zip"
    ascii_fallback = "RPA_Delivery.zip"
    quoted_fname = urllib.parse.quote(utf8_fname)

    log_service_event(
        service="rpa_api",
        action="export_delivery_zip",
        status="ok",
        duration_ms=(time.monotonic() - t0) * 1000.0,
        detail={"subflows": len(subflows), "modules": len(modules), "zip_bytes": len(zip_bytes)},
        project_id=project_id,
        user_id=str(current_user.get("id") or ""),
    )
    return Response(
        content=zip_bytes,
        media_type="application/zip",
        headers={
            "Content-Disposition": f"attachment; filename=\"{ascii_fallback}\"; filename*=UTF-8''{quoted_fname}"
        },
    )


@projects_router.get("/projects/{project_id}/export-isearch-project")
def export_rpa_isearch_project(
    project_id: str,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Response:
    """导出完整原生艺赛旗工程压缩包 (.zip)：Project.pro + Main.seq + *.seq + codes/modules/*.py + conf/config.ini。"""
    t0 = time.monotonic()
    entities = _load_project_export_entities(project_id, current_user)
    proj_dict = entities["project"]
    subflows = entities["subflows"]
    configs = entities["configs"]
    modules = entities["modules"]
    ui_elements = entities["ui_elements"]

    zip_bytes, safe_proj = build_native_isearch_project_zip_bytes(
        project=proj_dict,
        subflows=subflows,
        configs=configs,
        modules=modules,
        ui_elements=ui_elements,
    )
    utf8_fname = f"{safe_proj}_艺赛旗原生工程.zip"
    ascii_fallback = "iSearch_Project.zip"
    quoted_fname = urllib.parse.quote(utf8_fname)

    log_service_event(
        service="rpa_api",
        action="export_isearch_project",
        status="ok",
        duration_ms=(time.monotonic() - t0) * 1000.0,
        detail={"subflows": len(subflows), "modules": len(modules), "zip_bytes": len(zip_bytes)},
        project_id=project_id,
        user_id=str(current_user.get("id") or ""),
    )
    return Response(
        content=zip_bytes,
        media_type="application/zip",
        headers={
            "Content-Disposition": f"attachment; filename=\"{ascii_fallback}\"; filename*=UTF-8''{quoted_fname}"
        },
    )


async def _pick_target_agent_id(explicit_id: Optional[str], project_target_id: str = "") -> str:
    cand = (explicit_id or "").strip() or (project_target_id or "").strip()
    if cand:
        info = await client_agent_hub.get_agent(cand)
        if info:
            return cand
    agents = await client_agent_hub.list_agents()
    if agents:
        return str(agents[0]["agent_id"])
    raise HTTPException(
        status_code=404,
        detail="当前无在线客户机绿色代理，请先在客户机启动「启动客户机代理.bat」",
    )


@projects_router.post("/projects/{project_id}/env-probe")
async def probe_project_target_env(
    project_id: str,
    req: ProjectEnvProbeRequest,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """调用在线客户机代理探测目标环境（OS/ISRPA/Office/业务应用/目录与可选截图）并保存至项目。"""
    t0 = time.monotonic()
    conn = get_db()
    try:
        proj_row = _get_project_or_404(conn, project_id, current_user)
        proj_dict = _row_to_project(proj_row)
    finally:
        conn.close()

    agent_id = await _pick_target_agent_id(req.agent_id, str(proj_dict.get("target_agent_id") or ""))
    try:
        probe_res = await client_agent_hub.call_agent(
            agent_id=agent_id,
            action="env_probe",
            params={
                "pro_dir": proj_dict.get("pro_dir") or "",
                "target_apps": req.target_apps,
                "target_paths": req.target_paths,
            },
            timeout=60,
        )
    except TimeoutError as exc:
        raise HTTPException(status_code=504, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    screenshot_res: Optional[Dict[str, Any]] = None
    if req.capture_screenshot:
        try:
            screenshot_res = await client_agent_hub.call_agent(
                agent_id=agent_id,
                action="screenshot",
                params={"max_width": 1440, "quality": 75},
                timeout=30,
            )
        except Exception:
            screenshot_res = None

    conn2 = get_db()
    try:
        conn2.execute(
            "UPDATE rpa_projects SET env_probe_report_json = ?, target_agent_id = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (json.dumps(probe_res, ensure_ascii=False), agent_id, project_id),
        )
        conn2.commit()
    finally:
        conn2.close()

    log_service_event(
        service="client_agent_rpc",
        action="project_env_probe",
        status="ok",
        duration_ms=(time.monotonic() - t0) * 1000.0,
        detail={"agent_id": agent_id, "checks": len(probe_res.get("summary_checks") or [])},
        project_id=project_id,
        user_id=str(current_user.get("id") or ""),
    )
    return {
        "ok": True,
        "agent_id": agent_id,
        "report": probe_res,
        "screenshot": screenshot_res,
    }


@projects_router.post("/projects/{project_id}/sync-to-agent")
async def sync_project_native_to_client_agent(
    project_id: str,
    req: SyncProjectToAgentRequest,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """将当前项目编译为艺赛旗原生工程 ZIP，直接推送到在线客户机目标目录覆盖（含备份与 Studio 防占锁校验）。"""
    t0 = time.monotonic()
    entities = _load_project_export_entities(project_id, current_user)
    proj_dict = entities["project"]
    agent_id = await _pick_target_agent_id(req.agent_id, str(proj_dict.get("target_agent_id") or ""))

    zip_bytes, _safe_proj = build_native_isearch_project_zip_bytes(
        project=proj_dict,
        subflows=entities["subflows"],
        configs=entities["configs"],
        modules=entities["modules"],
        ui_elements=entities["ui_elements"],
    )
    target_dir = (req.target_dir or "").strip() or str(proj_dict.get("pro_dir") or "").strip()
    if not target_dir:
        raise HTTPException(status_code=400, detail="请指定目标工程目录 target_dir 或填写项目 ProDir")

    try:
        sync_res = await client_agent_hub.call_agent(
            agent_id=agent_id,
            action="sync_project",
            params={
                "zip_base64": base64.b64encode(zip_bytes).decode("ascii"),
                "target_dir": target_dir,
                "preserve_config": bool(req.preserve_config),
                "force_when_studio_running": bool(req.force_when_studio_running),
            },
            timeout=90,
        )
    except TimeoutError as exc:
        raise HTTPException(status_code=504, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    studio_opened = False
    if sync_res.get("ok") and req.open_studio_after and sync_res.get("project_pro_path"):
        try:
            open_res = await client_agent_hub.call_agent(
                agent_id=agent_id,
                action="open_studio",
                params={"project_pro_path": sync_res["project_pro_path"]},
                timeout=30,
            )
            studio_opened = bool(open_res.get("launched"))
        except Exception:
            studio_opened = False

    if sync_res.get("ok"):
        conn2 = get_db()
        try:
            conn2.execute(
                "UPDATE rpa_projects SET target_agent_id = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (agent_id, project_id),
            )
            conn2.commit()
        finally:
            conn2.close()

    log_service_event(
        service="client_agent_rpc",
        action="sync_to_agent",
        status="ok" if sync_res.get("ok") else "warn",
        duration_ms=(time.monotonic() - t0) * 1000.0,
        detail={"agent_id": agent_id, "target_dir": target_dir, "code": sync_res.get("code")},
        project_id=project_id,
        user_id=str(current_user.get("id") or ""),
    )
    return {
        **sync_res,
        "agent_id": agent_id,
        "studio_opened": studio_opened,
    }


@projects_router.post("/projects/import-bundle")
def import_rpa_project_bundle(
    req: ImportProjectBundleRequest,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """从工程包 JSON 一键导入创建新 RPA 项目（自动重映射项目 ID、子流程 ID 与主画布连线）。"""
    bundle = req.bundle
    if not isinstance(bundle, dict) or not isinstance(bundle.get("subflows"), list):
        raise HTTPException(status_code=400, detail="工程包格式无效：缺少 subflows")

    proj_meta = bundle.get("project") if isinstance(bundle.get("project"), dict) else {}
    raw_name = (req.name_override or proj_meta.get("name") or "导入工程").strip()[:64] or "导入工程"
    proj_desc = str(proj_meta.get("description") or "")[:500]
    pro_dir = str(proj_meta.get("pro_dir") or "D:/RPA/Project/Imported")[:255]
    stage = str(proj_meta.get("stage") or "development")
    if stage not in _VALID_STAGES:
        stage = "development"
    ledger = proj_meta.get("requirements_ledger") if isinstance(proj_meta.get("requirements_ledger"), dict) else {"checklist": []}

    new_proj_id = f"rpa_proj_{uuid.uuid4().hex[:12]}"
    owner_uid = str(current_user.get("id") or "")
    owner_name = str(current_user.get("name") or current_user.get("username") or "成员")

    sf_id_map: Dict[str, str] = {}
    new_subflows_for_main: List[Dict[str, Any]] = []

    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO rpa_projects (
                id, owner_user_id, owner_name, name, description, pro_dir, stage,
                agy_conversation_id, requirements_ledger_json, main_flow_json
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, '', ?, '{}')
            """,
            (
                new_proj_id,
                owner_uid,
                owner_name,
                raw_name,
                proj_desc,
                pro_dir,
                stage,
                json.dumps(ledger, ensure_ascii=False),
            ),
        )

        for idx, sf in enumerate(bundle.get("subflows") or []):
            if not isinstance(sf, dict):
                continue
            old_sf_id = str(sf.get("id") or f"old_sf_{idx}")
            new_sf_id = f"rpa_sf_{uuid.uuid4().hex[:12]}"
            sf_id_map[old_sf_id] = new_sf_id
            sf_id_map[f"m_{old_sf_id}"] = new_sf_id

            sf_layer = str(sf.get("layer_code") or "02")[:8]
            sf_name = normalize_subflow_name(str(sf.get("name") or f"sf_{idx + 1}_子流程"), sf_layer)
            layer_code = str(sf.get("layer_code") or "02")[:8]
            sf_desc = str(sf.get("description") or "")[:500]
            sf_ins = sf.get("inputs") if isinstance(sf.get("inputs"), list) else []
            sf_outs = sf.get("outputs") if isinstance(sf.get("outputs"), list) else []
            sf_ir = ensure_subflow_start_node(sf.get("flow_ir"), fallback_name=sf_name)
            sf_acc = str(sf.get("acceptance_status") or "draft")
            if sf_acc not in _VALID_ACCEPTANCE:
                sf_acc = "draft"

            cur.execute(
                """
                INSERT INTO rpa_subflows (
                    id, project_id, layer_code, name, description, inputs_json, outputs_json,
                    sort_order, flow_ir_json, acceptance_status
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    new_sf_id,
                    new_proj_id,
                    layer_code,
                    sf_name,
                    sf_desc,
                    json.dumps(sf_ins, ensure_ascii=False),
                    json.dumps(sf_outs, ensure_ascii=False),
                    int(sf.get("sort_order") if sf.get("sort_order") is not None else idx),
                    json.dumps(sf_ir, ensure_ascii=False),
                    sf_acc,
                ),
            )
            new_subflows_for_main.append(
                {
                    "id": new_sf_id,
                    "layer_code": layer_code,
                    "name": sf_name,
                    "outputs": sf_outs,
                }
            )

        raw_mf = bundle.get("main_flow") if isinstance(bundle.get("main_flow"), dict) else {}
        remapped_nodes: List[Dict[str, Any]] = []
        for mn in raw_mf.get("nodes") or []:
            if not isinstance(mn, dict):
                continue
            mn_copy = dict(mn)
            old_sid = str(mn.get("subflow_id") or "")
            if old_sid and old_sid in sf_id_map:
                new_sid = sf_id_map[old_sid]
                mn_copy["id"] = new_sid
                mn_copy["subflow_id"] = new_sid
                mn_copy["node_kind"] = "subflow"
            remapped_nodes.append(mn_copy)
        remapped_edges: List[Dict[str, Any]] = []
        for me in raw_mf.get("edges") or []:
            if not isinstance(me, dict):
                continue
            me_copy = dict(me)
            s = str(me.get("source") or me.get("source_subflow_id") or "")
            t = str(me.get("target") or me.get("target_subflow_id") or "")
            new_s = sf_id_map.get(s, s)
            new_t = sf_id_map.get(t, t)
            me_copy["source"] = new_s
            me_copy["target"] = new_t
            me_copy["source_subflow_id"] = new_s
            me_copy["target_subflow_id"] = new_t
            remapped_edges.append(me_copy)

        final_mf = _ensure_main_flow(
            {"nodes": remapped_nodes, "edges": remapped_edges} if remapped_nodes else None,
            new_subflows_for_main,
            auto_append_missing_subflows=True,
        )
        cur.execute(
            "UPDATE rpa_projects SET main_flow_json = ? WHERE id = ?",
            (json.dumps(final_mf, ensure_ascii=False), new_proj_id),
        )

        for cfg in bundle.get("configs") or []:
            if not isinstance(cfg, dict) or not cfg.get("key_name"):
                continue
            kind = str(cfg.get("kind") or "config_ini")
            if kind not in _VALID_CONFIG_KINDS:
                continue
            cur.execute(
                """
                INSERT INTO rpa_configs (id, project_id, kind, section, key_name, default_value, var_type, description)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(project_id, kind, section, key_name) DO NOTHING
                """,
                (
                    f"rpa_cfg_{uuid.uuid4().hex[:12]}",
                    new_proj_id,
                    kind,
                    str(cfg.get("section") or ""),
                    str(cfg.get("key_name")),
                    str(cfg.get("default_value") or ""),
                    str(cfg.get("var_type") or "string"),
                    str(cfg.get("description") or ""),
                ),
            )

        for mod in bundle.get("modules") or []:
            if not isinstance(mod, dict) or not mod.get("filename"):
                continue
            try:
                fname = _normalize_module_filename(str(mod.get("filename")))
            except HTTPException:
                continue
            cur.execute(
                """
                INSERT INTO rpa_modules (id, project_id, filename, summary, code)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(project_id, filename) DO UPDATE SET summary = excluded.summary, code = excluded.code
                """,
                (
                    f"rpa_mod_{uuid.uuid4().hex[:12]}",
                    new_proj_id,
                    fname,
                    str(mod.get("summary") or "")[:300],
                    str(mod.get("code") or ""),
                ),
            )

        for el in bundle.get("ui_elements") or []:
            if not isinstance(el, dict) or not el.get("name"):
                continue
            cur.execute(
                """
                INSERT INTO rpa_ui_elements (
                    id, project_id, name, process_name, window_class, window_title, control_path_json, notes
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"rpa_el_{uuid.uuid4().hex[:12]}",
                    new_proj_id,
                    str(el.get("name"))[:100],
                    str(el.get("process_name") or "")[:100],
                    str(el.get("window_class") or "")[:120],
                    str(el.get("window_title") or "")[:200],
                    json.dumps(el.get("control_path") or [], ensure_ascii=False),
                    str(el.get("notes") or "")[:500],
                ),
            )

        conn.commit()
    finally:
        conn.close()

    log_service_event(
        service="rpa_api",
        action="import_bundle",
        status="ok",
        detail={"subflows": len(new_subflows_for_main)},
        project_id=new_proj_id,
        user_id=owner_uid,
    )
    return get_rpa_project_detail(new_proj_id, current_user)


@projects_router.delete("/projects/{project_id}")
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


@projects_router.post("/projects/{project_id}/subflows")
def create_subflow(
    project_id: str,
    req: CreateSubflowRequest,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    conn = get_db()
    try:
        proj_row = _get_project_or_404(conn, project_id, current_user)
        layer_code = req.layer_code.strip()
        sf_name = normalize_subflow_name(req.name, layer_code)
        sf_id = f"rpa_sf_{uuid.uuid4().hex[:12]}"
        ir = ensure_subflow_start_node(
            req.flow_ir
            or {
                "subflow_id": sf_id,
                "name": sf_name,
                "nodes": [],
                "edges": [],
            },
            fallback_name=sf_name,
        )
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
                layer_code,
                sf_name,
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


@projects_router.put("/projects/{project_id}/subflows/{subflow_id}")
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
        next_layer = req.layer_code.strip() if req.layer_code is not None else row["layer_code"]
        next_name = (
            normalize_subflow_name(req.name, str(next_layer))
            if req.name is not None
            else normalize_subflow_name(str(row["name"]), str(next_layer))
        )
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


@projects_router.delete("/projects/{project_id}/subflows/{subflow_id}")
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
        synced_mf = _ensure_main_flow(proj_dict.get("main_flow"), all_sf, auto_append_missing_subflows=False)
        cur.execute(
            "UPDATE rpa_projects SET main_flow_json = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (json.dumps(synced_mf, ensure_ascii=False), project_id),
        )
        conn.commit()
        return {"ok": True, "main_flow": synced_mf, "subflows": all_sf}
    finally:
        conn.close()


@projects_router.post("/projects/{project_id}/configs")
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


@projects_router.put("/projects/{project_id}/configs/{config_id}")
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


@projects_router.delete("/projects/{project_id}/configs/{config_id}")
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


@projects_router.post("/projects/{project_id}/modules")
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


@projects_router.put("/projects/{project_id}/modules/{module_id}")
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


@projects_router.delete("/projects/{project_id}/modules/{module_id}")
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


@projects_router.post("/projects/{project_id}/ui-elements")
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


@projects_router.delete("/projects/{project_id}/ui-elements/{element_id}")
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


@projects_router.delete("/projects/{project_id}/messages")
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


@projects_router.post("/projects/{project_id}/export-manual")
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
