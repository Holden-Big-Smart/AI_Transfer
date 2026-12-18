# -*- coding: utf-8 -*-
"""RPA 项目、5 层子流程、双层参数账本、Python 模块、元素库、交付包 ZIP 与手册导出路由（Python 3.8 兼容）。"""

import base64
import datetime
import json
import re
import time
import urllib.parse
import uuid
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response, StreamingResponse

from app.database import get_db
from app.routers.audit import record_audit_log
from app.rpa.agy_parser import (
    extract_json_from_response,
    extract_python_modules_from_response,
    format_assistant_display_text,
)
from app.rpa.client_agent_hub import client_agent_hub
from app.rpa.debug_slicer import slice_debug_context
from app.rpa.doc_generator import (
    VALID_MANUAL_TYPES,
    build_console_assets_todo_md,
    build_delivery_zip_bytes,
    build_minimal_docx_bytes,
    build_sit_report_xlsx_bytes,
    generate_project_manual,
)
from app.rpa.flow_builder import HardcodeBlockedError, compile_main_selection
from app.rpa.isearch_project_io import build_native_isearch_project_zip_bytes
from app.rpa.kb_engine import search_kb_assets
from app.rpa.llm_providers import parse_model_ref, stream_custom_provider
from app.rpa.prompts import build_rpa_chat_prompt
from app.rpa.quality_checker import run_post_apply_quality_check
from app.rpa.redis_bridge import bridge_hub
from app.rpa.routers.common import (
    _VALID_ACCEPTANCE,
    _VALID_CONFIG_KINDS,
    _VALID_STAGES,
    _apply_flow_ir_updates,
    _ensure_main_flow,
    _get_project_or_404,
    _is_agy_only_model,
    _load_kb_assets,
    _load_user_model_provider,
    _normalize_module_filename,
    _row_to_config,
    _row_to_message,
    _row_to_module,
    _row_to_project,
    _row_to_run_record,
    _row_to_sit_execution,
    _row_to_subflow,
    _row_to_ui_element,
)
from app.rpa.schemas import (
    CompileMainRequest,
    CreateProjectRequest,
    CreateSubflowRequest,
    ExportManualRequest,
    FetchStudioLogRequest,
    ImportProjectBundleRequest,
    ProjectEnvProbeRequest,
    ReactAutoFixRequest,
    RunProjectOnAgentRequest,
    RunSitSuiteRequest,
    StopAgentRunRequest,
    SyncProjectToAgentRequest,
    UpdateProjectRequest,
    UpdateSubflowRequest,
    UpsertConfigRequest,
    UpsertModuleRequest,
    UpsertUiElementRequest,
    VerifyRequirementsRequest,
)
from app.rpa.service_log import log_service_event
from app.rpa.skeleton import (
    build_default_main_flow,
    build_default_skeleton,
    ensure_subflow_start_node,
    normalize_config_filename,
    normalize_subflow_name,
)
from app.rpa.sync_manifest import (
    capture_project_snapshot,
    compute_sync_manifest,
    deduplicate_project_subflows,
    list_project_snapshots,
    restore_project_snapshot,
    save_project_snapshot,
)
from app.utils.security import is_any_admin, require_member

projects_router = APIRouter()
VALID_AUTONOMY_MODES = {"segmented", "full_auto"}
VALID_RUN_ENGINES = {"studio", "headless"}
VALID_RELOAD_MODES = {"manual_prompt", "auto_reload"}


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
    cfg_fname = normalize_config_filename(proj_name, getattr(req, "config_filename", "") or "")
    skeleton = build_default_skeleton(proj_name, config_filename=cfg_fname)

    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO rpa_projects (
                id, owner_user_id, owner_name, name, description, pro_dir,
                stage, agy_conversation_id, requirements_ledger_json,
                config_filename, run_engine, studio_reload_mode
            )
            VALUES (?, ?, ?, ?, ?, ?, 'requirements', '', ?, ?, 'studio', 'manual_prompt')
            """,
            (
                proj_id,
                current_user["id"],
                owner_name,
                proj_name,
                req.description.strip(),
                (req.pro_dir or "D:/RPA/Project/default").strip(),
                json.dumps(skeleton["requirements_ledger"], ensure_ascii=False),
                cfg_fname,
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
        next_autonomy = (
            req.autonomy_mode.strip()
            if req.autonomy_mode is not None
            else (
                str(proj_row["autonomy_mode"] or "segmented")
                if "autonomy_mode" in proj_row.keys()
                else "segmented"
            )
        )
        if next_autonomy not in VALID_AUTONOMY_MODES:
            raise HTTPException(status_code=400, detail=f"无效自主模式: {next_autonomy}")

        cur_cfg_fname = (
            str(proj_row["config_filename"] or "")
            if "config_filename" in proj_row.keys()
            else ""
        )
        next_cfg_fname = (
            normalize_config_filename(next_name, req.config_filename)
            if req.config_filename is not None
            else (cur_cfg_fname or normalize_config_filename(next_name, ""))
        )

        cur_run_engine = (
            str(proj_row["run_engine"] or "studio")
            if "run_engine" in proj_row.keys()
            else "studio"
        )
        next_run_engine = (
            req.run_engine.strip().lower()
            if req.run_engine is not None
            else cur_run_engine
        )
        if next_run_engine not in VALID_RUN_ENGINES:
            raise HTTPException(status_code=400, detail=f"无效执行引擎: {next_run_engine}")

        cur_reload_mode = (
            str(proj_row["studio_reload_mode"] or "manual_prompt")
            if "studio_reload_mode" in proj_row.keys()
            else "manual_prompt"
        )
        next_reload_mode = (
            req.studio_reload_mode.strip().lower()
            if req.studio_reload_mode is not None
            else cur_reload_mode
        )
        if next_reload_mode not in VALID_RELOAD_MODES:
            raise HTTPException(status_code=400, detail=f"无效设计器重载模式: {next_reload_mode}")

        cur.execute(
            """
            UPDATE rpa_projects
            SET name = ?, description = ?, pro_dir = ?, stage = ?,
                requirements_ledger_json = ?, main_flow_json = ?, agy_conversation_id = ?,
                target_agent_id = ?, autonomy_mode = ?, config_filename = ?,
                run_engine = ?, studio_reload_mode = ?, updated_at = CURRENT_TIMESTAMP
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
                next_autonomy,
                next_cfg_fname,
                next_run_engine,
                next_reload_mode,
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
        latest_sit = _load_latest_sit_execution(conn, project_id)
        return {
            "project": proj_dict,
            "subflows": subflows,
            "configs": configs,
            "modules": modules,
            "ui_elements": ui_elements,
            "kb_pitfalls": kb_pitfalls,
            "latest_sit_execution": latest_sit,
        }
    finally:
        conn.close()


def _load_latest_sit_execution(conn: Any, project_id: str) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        """
        SELECT * FROM rpa_sit_executions
        WHERE project_id = ?
        ORDER BY created_at DESC, rowid DESC
        LIMIT 1
        """,
        (project_id,),
    ).fetchone()
    return _row_to_sit_execution(row) if row else None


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
        sit_execution=entities.get("latest_sit_execution"),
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

    eff_auto_reload = (
        bool(req.auto_reload_studio)
        if req.auto_reload_studio is not None
        else (str(proj_dict.get("studio_reload_mode") or "manual_prompt") == "auto_reload")
    )
    try:
        sync_res = await client_agent_hub.call_agent(
            agent_id=agent_id,
            action="sync_project",
            params={
                "zip_base64": base64.b64encode(zip_bytes).decode("ascii"),
                "target_dir": target_dir,
                "preserve_config": bool(req.preserve_config),
                "force_when_studio_running": bool(req.force_when_studio_running),
                "auto_reload_studio": eff_auto_reload,
            },
            timeout=90,
        )
    except TimeoutError as exc:
        raise HTTPException(status_code=504, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    studio_opened = bool(sync_res.get("studio_reopened"))
    if (
        sync_res.get("ok")
        and req.open_studio_after
        and sync_res.get("project_pro_path")
        and not sync_res.get("studio_reopened")
        and not sync_res.get("studio_running")
    ):
        try:
            open_res = await client_agent_hub.call_agent(
                agent_id=agent_id,
                action="open_studio",
                params={"project_pro_path": sync_res["project_pro_path"]},
                timeout=30,
            )
            studio_opened = bool(open_res.get("launched") or open_res.get("already_running"))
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

        latest_sit = _load_latest_sit_execution(conn, project_id)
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
            sit_execution=latest_sit,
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
                    sit_execution=latest_sit,
                )
                sit_data_obj = sit_bundle.get("sit_data")
            if isinstance(sit_data_obj, dict):
                xlsx_bytes = build_sit_report_xlsx_bytes(sit_data_obj)
                resp["xlsx_base64"] = base64.b64encode(xlsx_bytes).decode("ascii")
                resp["xlsx_filename"] = f"{safe_fname}.xlsx"
        return resp
    finally:
        conn.close()


# ---------- Milestone 3：客户机试跑、运行记录与 AI ReAct 自动修复闭环 ----------


def _persist_run_record(
    project_id: str,
    agent_id: str,
    entry_flow: str,
    autonomy_mode: str,
    round_no: int,
    run_res: Dict[str, Any],
) -> Dict[str, Any]:
    """将一次客户机试跑结果持久化到 rpa_run_records，并保留最近 50 条记录。"""
    rec_id = f"rpa_run_{uuid.uuid4().hex[:12]}"
    ok = bool(run_res.get("ok")) and int(run_res.get("returncode", -1)) == 0
    if run_res.get("code") == "MAIL_SEND_MODE_BLOCKED":
        status = "blocked"
    elif run_res.get("code") == "CANCELLED" or run_res.get("cancelled"):
        status = "cancelled"
    elif ok:
        status = "success"
    elif run_res.get("timed_out"):
        status = "timeout"
    else:
        status = "error"

    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO rpa_run_records (
                id, project_id, agent_id, entry_flow, autonomy_mode, round_no,
                status, returncode, last_step_json, stdout_text, stderr_text,
                traceback_text, screenshot_b64, evidence_files_json, main_py_excerpt, duration_ms
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                rec_id,
                project_id,
                agent_id,
                str(entry_flow or "Main"),
                str(autonomy_mode or "segmented"),
                int(round_no or 1),
                status,
                int(run_res.get("returncode", -1)),
                json.dumps(run_res.get("last_step") or {}, ensure_ascii=False),
                str(run_res.get("stdout") or "")[:30000],
                str(run_res.get("stderr") or "")[:20000],
                str(run_res.get("traceback") or "")[:12000],
                str(run_res.get("screenshot_b64") or (run_res.get("screenshot") or {}).get("image_base64") or ""),
                json.dumps(run_res.get("evidence_files") or [], ensure_ascii=False),
                str(run_res.get("main_py_excerpt") or "")[:20000],
                float(run_res.get("duration_ms") or 0.0),
            ),
        )
        # 仅保留最近 50 条试跑记录，避免截图 Base64 无限膨胀
        old_rows = cur.execute(
            """
            SELECT id FROM rpa_run_records
            WHERE project_id = ?
            ORDER BY created_at DESC, rowid DESC
            LIMIT -1 OFFSET 50
            """,
            (project_id,),
        ).fetchall()
        for r in old_rows:
            cur.execute("DELETE FROM rpa_run_records WHERE id = ?", (r["id"],))
        conn.commit()
        row = cur.execute("SELECT * FROM rpa_run_records WHERE id = ?", (rec_id,)).fetchone()
        return _row_to_run_record(row) if row else {"id": rec_id, "status": status}
    finally:
        conn.close()


async def _sync_and_run_once(
    project_id: str,
    current_user: Dict[str, Any],
    agent_id_opt: Optional[str],
    target_dir_opt: Optional[str],
    entry_flow: str,
    timeout_seconds: int,
    preserve_config: bool,
    force_when_studio_running: bool,
    require_draft_mail: bool,
    round_no: int = 1,
    run_engine_opt: Optional[str] = None,
    studio_run_mode: str = "auto",
    auto_reload_studio_opt: Optional[bool] = None,
) -> Dict[str, Any]:
    """同步最新原生工程到客户机并触发试跑（默认走 RPAStudio 原生运行引擎，可切换 headless），返回统一结果并写库。"""
    t0 = time.monotonic()
    entities = _load_project_export_entities(project_id, current_user)
    proj_dict = entities["project"]
    agent_id = await _pick_target_agent_id(agent_id_opt, str(proj_dict.get("target_agent_id") or ""))
    target_dir = (target_dir_opt or "").strip() or str(proj_dict.get("pro_dir") or "").strip()
    if not target_dir:
        raise HTTPException(status_code=400, detail="请指定目标工程目录 target_dir 或填写项目 ProDir")

    eff_engine = (run_engine_opt or str(proj_dict.get("run_engine") or "studio")).strip().lower()
    if eff_engine not in VALID_RUN_ENGINES:
        eff_engine = "studio"
    eff_auto_reload = (
        bool(auto_reload_studio_opt)
        if auto_reload_studio_opt is not None
        else (str(proj_dict.get("studio_reload_mode") or "manual_prompt") == "auto_reload")
    )

    zip_bytes, _ = build_native_isearch_project_zip_bytes(
        project=proj_dict,
        subflows=entities["subflows"],
        configs=entities["configs"],
        modules=entities["modules"],
        ui_elements=entities["ui_elements"],
    )

    try:
        sync_res = await client_agent_hub.call_agent(
            agent_id=agent_id,
            action="sync_project",
            params={
                "zip_base64": base64.b64encode(zip_bytes).decode("ascii"),
                "target_dir": target_dir,
                "preserve_config": bool(preserve_config),
                "force_when_studio_running": bool(force_when_studio_running),
                "auto_reload_studio": eff_auto_reload,
            },
            timeout=90,
        )
    except TimeoutError as exc:
        raise HTTPException(status_code=504, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    if not sync_res.get("ok"):
        log_service_event(
            service="client_agent_rpc",
            action="run_on_agent_sync_blocked",
            status="warn",
            duration_ms=(time.monotonic() - t0) * 1000.0,
            detail={"agent_id": agent_id, "code": sync_res.get("code"), "target_dir": target_dir},
            project_id=project_id,
            user_id=str(current_user.get("id") or ""),
        )
        return {
            "ok": False,
            "phase": "sync",
            "agent_id": agent_id,
            "target_dir": target_dir,
            "code": sync_res.get("code") or "SYNC_FAILED",
            "message": sync_res.get("message") or "工程同步被阻塞",
            "sync": sync_res,
            "run": None,
            "record": None,
        }

    safe_timeout = max(15, min(300, int(timeout_seconds or 120)))
    rpc_action = "run_in_studio" if eff_engine == "studio" else "run_project"
    rpc_params: Dict[str, Any] = {
        "target_dir": target_dir,
        "entry_flow": (entry_flow or "Main").strip() or "Main",
        "timeout_seconds": safe_timeout,
        "require_draft_mail": bool(require_draft_mail),
        "capture_screenshot_on_fail": True,
    }
    if eff_engine == "studio":
        rpc_params["run_mode"] = (studio_run_mode or "auto").strip().lower() or "auto"
    try:
        run_res = await client_agent_hub.call_agent(
            agent_id=agent_id,
            action=rpc_action,
            params=rpc_params,
            timeout=min(330, safe_timeout + 30),
        )
    except TimeoutError as exc:
        raise HTTPException(status_code=504, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    autonomy = str(proj_dict.get("autonomy_mode") or "segmented")
    record = _persist_run_record(
        project_id=project_id,
        agent_id=agent_id,
        entry_flow=(entry_flow or "Main").strip() or "Main",
        autonomy_mode=autonomy,
        round_no=round_no,
        run_res=run_res,
    )

    conn_u = get_db()
    try:
        conn_u.execute(
            "UPDATE rpa_projects SET target_agent_id = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (agent_id, project_id),
        )
        conn_u.commit()
    finally:
        conn_u.close()

    log_service_event(
        service="client_agent_rpc",
        action="run_on_agent",
        status="ok" if record.get("status") == "success" else "warn",
        duration_ms=(time.monotonic() - t0) * 1000.0,
        detail={
            "agent_id": agent_id,
            "entry_flow": entry_flow,
            "round_no": round_no,
            "status": record.get("status"),
            "returncode": record.get("returncode"),
        },
        project_id=project_id,
        user_id=str(current_user.get("id") or ""),
    )
    return {
        "ok": record.get("status") == "success",
        "phase": "run",
        "agent_id": agent_id,
        "target_dir": target_dir,
        "code": run_res.get("code") or ("OK" if record.get("status") == "success" else "RUN_FAILED"),
        "message": run_res.get("message") or ("试跑通过" if record.get("status") == "success" else "试跑失败"),
        "sync": sync_res,
        "run": run_res,
        "record": record,
    }


@projects_router.get("/projects/{project_id}/run-records")
def list_project_run_records(
    project_id: str,
    limit: int = 20,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """查询指定项目的客户机历史试跑记录。"""
    safe_limit = max(1, min(50, int(limit or 20)))
    conn = get_db()
    try:
        _get_project_or_404(conn, project_id, current_user)
        rows = conn.execute(
            """
            SELECT * FROM rpa_run_records
            WHERE project_id = ?
            ORDER BY created_at DESC, rowid DESC
            LIMIT ?
            """,
            (project_id, safe_limit),
        ).fetchall()
        return {"records": [_row_to_run_record(r) for r in rows]}
    finally:
        conn.close()


@projects_router.post("/projects/{project_id}/run-on-agent")
async def run_project_on_client_agent(
    project_id: str,
    req: RunProjectOnAgentRequest,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """先将当前项目导出直推至客户机，再按执行引擎（设计器 F5~F8 / 无头）试跑一次并记录结果。"""
    eff_draft = req.require_draft_mail if req.enforce_mail_draft is None else bool(req.enforce_mail_draft)
    return await _sync_and_run_once(
        project_id=project_id,
        current_user=current_user,
        agent_id_opt=req.agent_id,
        target_dir_opt=req.target_dir,
        entry_flow=req.entry_flow,
        timeout_seconds=req.timeout_seconds,
        preserve_config=req.preserve_config,
        force_when_studio_running=req.force_when_studio_running,
        require_draft_mail=eff_draft,
        round_no=1,
        run_engine_opt=req.run_engine,
        studio_run_mode=req.studio_run_mode,
        auto_reload_studio_opt=req.auto_reload_studio,
    )


@projects_router.post("/projects/{project_id}/stop-agent-run")
async def stop_project_client_agent_run(
    project_id: str,
    req: StopAgentRunRequest,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """立即向在线客户机代理下发强制停止指令（终止无头子进程或向设计器发送 Ctrl+Shift+B / 清理 RPAExecutor）。"""
    t0 = time.monotonic()
    entities = _load_project_export_entities(project_id, current_user)
    proj_dict = entities["project"]
    agent_id = await _pick_target_agent_id(req.agent_id, str(proj_dict.get("target_agent_id") or ""))
    try:
        res = await client_agent_hub.call_agent(
            agent_id=agent_id,
            action="stop_run",
            params={"force_kill_executor": bool(req.force_kill_executor)},
            timeout=15,
        )
    except TimeoutError as exc:
        raise HTTPException(status_code=504, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    log_service_event(
        service="client_agent_rpc",
        action="stop_agent_run",
        status="ok" if res.get("ok") else "warn",
        duration_ms=(time.monotonic() - t0) * 1000.0,
        detail={"agent_id": agent_id, "actions": res.get("actions") or []},
        project_id=project_id,
        user_id=str(current_user.get("id") or ""),
    )
    return {"ok": bool(res.get("ok")), "agent_id": agent_id, **res}


@projects_router.post("/projects/{project_id}/precompile-check")
def precompile_check_rpa_project(
    project_id: str,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """对当前工程执行 0-Token 确定性预编译与静态完整性检查（含 Main + 全量子流程 + modules/*.py + codes/Main.py）。"""
    entities = _load_project_export_entities(project_id, current_user)
    proj_dict = entities["project"]
    subflows = entities["subflows"]
    modules = entities["modules"]
    configs = entities["configs"]
    q_report = run_post_apply_quality_check(
        subflow_ir=None,
        modules=modules,
        updated_module_names=None,
        main_flow=proj_dict.get("main_flow") or {},
        subflows=subflows,
        check_topology=True,
        project=proj_dict,
        configs=configs,
        run_precompile=True,
    )
    return {"ok": bool(q_report.get("passed")), "quality_check": q_report}


async def _resolve_react_model_target(
    model_ref: Optional[str],
    engine_pref: str,
    current_user: Dict[str, Any],
) -> Dict[str, Any]:
    """为 ReAct 自动诊断修复解析最终模型调度目标（支持 api:/agy/fallback）。"""
    status_info = await bridge_hub.get_status()
    engine = (engine_pref or "auto").strip().lower()
    use_agy = engine == "agy" or (engine == "auto" and status_info.get("online"))
    kind, val = parse_model_ref(model_ref)
    if kind == "api":
        prov = _load_user_model_provider(val, current_user)
        lbl = f"{prov['name']} ({prov['model_id']})" if prov else f"api:{val}"
        return {"kind": "api", "provider_id": val, "provider": prov, "label": lbl, "model": val}
    if kind == "fallback":
        return {
            "kind": "fallback",
            "model": val or None,
            "label": val or str(status_info.get("fallback_model") or "fallback"),
        }
    if use_agy:
        return {"kind": "agy", "model": val or None, "label": val or "agy-default"}
    fb_m = val if (engine == "fallback" or (val and not _is_agy_only_model(val))) else None
    return {
        "kind": "fallback",
        "model": fb_m,
        "label": fb_m or str(status_info.get("fallback_model") or "fallback"),
    }


def _match_subflow_for_last_step(
    subflows: List[Dict[str, Any]],
    last_step: Optional[Dict[str, Any]],
    run_info: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    flow_name = str((last_step or {}).get("flow") or "").strip().lower()
    if flow_name and flow_name != "main":
        for sf in subflows:
            if str(sf.get("name") or "").strip().lower() == flow_name:
                return sf
        for sf in subflows:
            if flow_name in str(sf.get("name") or "").strip().lower():
                return sf

    # 结合 traceback / codes/Main.py / stderr 定位具体子流程或调用模块所属子流程
    hint_blob = "\n".join(
        str((run_info or {}).get(k) or "")
        for k in ("traceback", "main_py_excerpt", "stderr", "stdout")
    )
    if hint_blob.strip():
        sf_by_lower = {
            str(sf.get("name") or "").strip().lower(): sf
            for sf in subflows
            if str(sf.get("name") or "").strip()
        }
        for m in re.finditer(r"\b(sf_[A-Za-z0-9_]+)\b", hint_blob):
            matched_sf = sf_by_lower.get(m.group(1).lower())
            if matched_sf:
                return matched_sf

        mod_hints = set()
        for m in re.finditer(r"modules[./\\]([A-Za-z0-9_]+)", hint_blob):
            mod_hints.add(m.group(1).lower())
        if mod_hints:
            for sf in subflows:
                nodes = ((sf.get("flow_ir") or {}).get("nodes") or []) if isinstance(sf.get("flow_ir"), dict) else []
                for n in nodes:
                    if not isinstance(n, dict):
                        continue
                    params = n.get("params") if isinstance(n.get("params"), dict) else {}
                    blob_n = (str(params.get("module_name") or "") + " " + str(params.get("code") or "")).lower()
                    if any(mh in blob_n for mh in mod_hints):
                        return sf

    for sf in subflows:
        nodes = ((sf.get("flow_ir") or {}).get("nodes") or []) if isinstance(sf.get("flow_ir"), dict) else []
        if any(isinstance(n, dict) and str(n.get("type") or "").lower() != "start" for n in nodes):
            return sf
    return subflows[0] if subflows else None


def _insert_react_chat_message(
    project_id: str,
    user_id: str,
    content: str,
    meta_obj: Optional[Dict[str, Any]] = None,
    stage: str = "debugging",
) -> str:
    """将 ReAct 每轮修复、最终汇总或需求对标验收报告持久化写入 rpa_messages 对话流。"""
    msg_id = f"rpa_msg_{uuid.uuid4().hex[:12]}"
    conn = get_db()
    try:
        next_seq = int(
            (
                conn.execute(
                    "SELECT COALESCE(MAX(seq_no), 0) FROM rpa_messages WHERE project_id = ?",
                    (project_id,),
                ).fetchone()[0]
                or 0
            )
        ) + 1
        conn.execute(
            """
            INSERT INTO rpa_messages (
                id, project_id, user_id, stage, role, content, meta_json, seq_no
            )
            VALUES (?, ?, ?, ?, 'assistant', ?, ?, ?)
            """,
            (
                msg_id,
                project_id,
                user_id,
                stage or "debugging",
                content,
                json.dumps(meta_obj or {}, ensure_ascii=False),
                next_seq,
            ),
        )
        conn.commit()
        return msg_id
    finally:
        conn.close()


def _build_react_diagnostic_prompt(
    entities: Dict[str, Any],
    run_result: Dict[str, Any],
    round_no: int,
    target_subflow: Optional[Dict[str, Any]],
) -> str:
    """结合客户机异常堆栈、last_step 与 Debug 切片器生成精准修复 Prompt。"""
    proj = entities["project"]
    subflows = entities["subflows"]
    modules = entities["modules"]
    configs = entities["configs"]
    run_info = run_result.get("run") or {}
    last_step = run_info.get("last_step") if isinstance(run_info.get("last_step"), dict) else {}
    traceback_txt = str(run_info.get("traceback") or "").strip()
    stderr_txt = str(run_info.get("stderr") or "").strip()[-2000:]
    stdout_txt = str(run_info.get("stdout") or "").strip()[-2500:]
    main_py_excerpt = str(run_info.get("main_py_excerpt") or "").strip()
    visible_wins = run_info.get("visible_windows") or []

    sliced_block = ""
    if target_subflow and isinstance(target_subflow.get("flow_ir"), dict):
        combined_tb = "\n".join(p for p in (traceback_txt, stderr_txt, main_py_excerpt[:2000]) if p)
        try:
            sliced = slice_debug_context(
                flow_ir=target_subflow["flow_ir"],
                error_node_id=str(last_step.get("node_id") or ""),
                error_traceback=combined_tb,
                python_modules=modules,
                configs=configs,
                upstream_hops=2,
                downstream_hops=1,
                max_tokens_budget=2000,
                error_node_title=str(last_step.get("title") or ""),
                allow_fallback=True,
            )
            sliced_block = json.dumps(sliced, ensure_ascii=False, indent=2)
        except Exception as slice_exc:
            log_service_event(
                service="react_loop",
                action="slice_debug_context_fallback_error",
                status="warn",
                detail={"error": str(slice_exc), "node_id": str(last_step.get("node_id") or "")},
                project_id=str(proj.get("id") or ""),
            )
            sliced_block = ""

    diag_msg = (
        f"【客户机实机试跑第 {round_no} 轮报错 — 请定位根因并直接输出修复补丁】\n"
        f"- 入口流程: {run_info.get('entry_flow') or 'Main'} | 退出码: {run_info.get('returncode')}\n"
        f"- 最后执行节点 (last_step): {json.dumps(last_step, ensure_ascii=False)}\n"
        f"- 失败时桌面可见窗口: {json.dumps(visible_wins[:15], ensure_ascii=False)}\n\n"
        f"### 异常堆栈 (Traceback)\n```text\n{traceback_txt or '(无标准 Python Traceback)'}\n```\n\n"
        f"### 标准错误输出 (stderr 末尾)\n```text\n{stderr_txt or '(空)'}\n```\n\n"
        f"### 标准输出 (stdout 末尾)\n```text\n{stdout_txt or '(空)'}\n```\n\n"
    )
    if main_py_excerpt:
        diag_msg += f"### 设计器/客户机编译生成的 codes/Main.py 报错上下文\n```python\n{main_py_excerpt[:6000]}\n```\n\n"
    if sliced_block:
        diag_msg += f"### 异常节点上下文切片 (Debug Slicer)\n```json\n{sliced_block}\n```\n\n"

    diag_msg += (
        "### 修复硬约束\n"
        "1. **必须输出可落库的 JSON 补丁**（放在 ```json ... ``` 代码块中），包含 `assistant_reply` 以及需要的 `subflow_patch` / `subflows_patch` / `python_modules` / `project_updates`。\n"
        "2. `python_modules` 必须保持 Python 3.8 兼容（禁止 `X | Y`、`list[str]` 等 3.9+ 语法），且修改模块时保留原有入口 `start_task(params)` 与健康导出。\n"
        "3. **严禁删除或绕过 `[mail] send_mode = draft` 草稿门控和白名单校验**；严禁引入硬编码路径或凭据。\n"
        "4. 修改现有画布时优先使用 `subflow_patch`（或保持所有既有无关节点和连线完整），确保 `start` 到各节点连通。\n"
    )

    return build_rpa_chat_prompt(
        stage="debugging",
        user_message=diag_msg,
        project=proj,
        active_subflow=target_subflow,
        configs=configs,
        modules=modules,
        recent_messages=[],
        force_flow_ir=False,
        kb_context="",
        canvas_scope="subflow" if target_subflow else "main",
        all_subflows=subflows,
        main_flow=proj.get("main_flow"),
        selected_node_ids=[],
        incremental=True,
    )


@projects_router.post("/projects/{project_id}/react-loop")
async def stream_react_auto_fix_loop(
    project_id: str,
    req: ReactAutoFixRequest,
    current_user: Dict[str, Any] = Depends(require_member),
) -> StreamingResponse:
    """SSE 驱动的 M3 自动化「同步 -> 无头试跑 -> 报错诊断 -> AI 打补丁 -> 复测验证」ReAct 闭环。"""
    entities = _load_project_export_entities(project_id, current_user)
    proj_dict = entities["project"]
    target = await _resolve_react_model_target(req.model, req.engine, current_user)
    if target["kind"] == "api" and not target.get("provider"):
        raise HTTPException(status_code=400, detail=f"未找到或已禁用自定义模型 API：{target.get('provider_id')}")

    max_rounds = max(1, min(5, int(req.max_rounds or 3)))
    entry_flow = (req.entry_flow or "Main").strip() or "Main"
    autonomy_mode = str(proj_dict.get("autonomy_mode") or "segmented")
    eff_engine_label = (req.run_engine or str(proj_dict.get("run_engine") or "studio")).strip().lower()
    engine_cn = "设计器原生试跑" if eff_engine_label == "studio" else "pythons 无头试跑"

    def _sse(payload: Dict[str, Any]) -> str:
        return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"

    def _compact_sse_record(rec: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        if not isinstance(rec, dict):
            return rec
        cloned = dict(rec)
        has_shot = bool(cloned.get("screenshot_b64"))
        cloned["screenshot_b64"] = ""
        cloned["has_screenshot"] = has_shot
        return cloned

    async def event_generator():
        uid_str = str(current_user.get("id") or "")
        conv_id: Optional[str] = str(proj_dict.get("agy_conversation_id") or "") or None
        round_history: List[str] = []
        current_round = 0

        yield _sse(
            {
                "type": "react_start",
                "project_id": project_id,
                "max_rounds": max_rounds,
                "entry_flow": entry_flow,
                "autonomy_mode": autonomy_mode,
                "model_label": target.get("label") or "",
            }
        )

        try:
            for round_no in range(1, max_rounds + 1):
                current_round = round_no
                yield _sse(
                    {
                        "type": "round_start",
                        "round_no": round_no,
                        "max_rounds": max_rounds,
                        "status_text": f"第 {round_no}/{max_rounds} 轮：正在同步工程并触发客户机{engine_cn}...",
                    }
                )

                eff_draft_react = req.require_draft_mail if req.enforce_mail_draft is None else bool(req.enforce_mail_draft)
                try:
                    run_res = await _sync_and_run_once(
                        project_id=project_id,
                        current_user=current_user,
                        agent_id_opt=req.agent_id,
                        target_dir_opt=req.target_dir,
                        entry_flow=entry_flow,
                        timeout_seconds=req.timeout_seconds,
                        preserve_config=req.preserve_config,
                        force_when_studio_running=req.force_when_studio_running,
                        require_draft_mail=eff_draft_react,
                        round_no=round_no,
                        run_engine_opt=req.run_engine,
                        studio_run_mode=req.studio_run_mode,
                        auto_reload_studio_opt=req.auto_reload_studio,
                    )
                except HTTPException as exc:
                    err_msg = str(exc.detail)
                    summary_msg_id = _insert_react_chat_message(
                        project_id,
                        uid_str,
                        f"### ⚠️ ReAct 第 {round_no}/{max_rounds} 轮调度失败\n\n- 入口：`{entry_flow}`\n- 原因：{err_msg}",
                        {
                            "react_summary": True,
                            "react_status": "ERROR",
                            "react_round": round_no,
                            "entry_flow": entry_flow,
                            "model_label": target.get("label") or "",
                        },
                    )
                    yield _sse(
                        {
                            "type": "react_error",
                            "round_no": round_no,
                            "message": err_msg,
                            "summary_message_id": summary_msg_id,
                        }
                    )
                    return

                rec_obj = run_res.get("record") if isinstance(run_res.get("record"), dict) else None
                yield _sse(
                    {
                        "type": "run_result",
                        "round_no": round_no,
                        "ok": bool(run_res.get("ok")),
                        "phase": run_res.get("phase"),
                        "code": run_res.get("code"),
                        "message": run_res.get("message"),
                        "record": _compact_sse_record(rec_obj),
                    }
                )

                if str(run_res.get("code") or "") == "CANCELLED" or str((rec_obj or {}).get("status") or "") == "cancelled":
                    round_history.append(f"- 第 {round_no} 轮：用户强制停止")
                    summary_msg_id = _insert_react_chat_message(
                        project_id,
                        uid_str,
                        "\n".join(
                            [
                                f"### ⏹️ ReAct 自动修复已强制停止（第 {round_no}/{max_rounds} 轮）",
                                f"- 入口流程：`{entry_flow}`",
                                *round_history,
                            ]
                        ),
                        {
                            "react_summary": True,
                            "react_status": "CANCELLED",
                            "react_round": round_no,
                            "entry_flow": entry_flow,
                            "record_id": (rec_obj or {}).get("id"),
                            "model_label": target.get("label") or "",
                        },
                    )
                    yield _sse(
                        {
                            "type": "react_done",
                            "status": "CANCELLED",
                            "round_no": round_no,
                            "message": "已收到强制停止指令，ReAct 自动修复已终止",
                            "record": _compact_sse_record(rec_obj),
                            "summary_message_id": summary_msg_id,
                        }
                    )
                    return

                if not run_res.get("ok") and (
                    run_res.get("phase") == "sync"
                    or run_res.get("code") in ("MAIL_SEND_MODE_BLOCKED", "MAIL_DRAFT_SAFETY_BLOCKED")
                ):
                    blk_msg = str(run_res.get("message") or "运行前检查未通过，已中断自动修复循环")
                    round_history.append(f"- 第 {round_no} 轮：前置阻断（{run_res.get('code') or 'BLOCKED'}）— {blk_msg}")
                    summary_msg_id = _insert_react_chat_message(
                        project_id,
                        uid_str,
                        "\n".join(
                            [
                                f"### ⛔ ReAct 自动修复被安全/同步门控阻断（第 {round_no}/{max_rounds} 轮）",
                                f"- 入口流程：`{entry_flow}` | 阻断码：`{run_res.get('code') or 'BLOCKED'}`",
                                f"- 详情：{blk_msg}",
                                *round_history,
                            ]
                        ),
                        {
                            "react_summary": True,
                            "react_status": "BLOCKED",
                            "react_round": round_no,
                            "entry_flow": entry_flow,
                            "record_id": (rec_obj or {}).get("id"),
                            "model_label": target.get("label") or "",
                        },
                    )
                    yield _sse(
                        {
                            "type": "react_blocked",
                            "round_no": round_no,
                            "code": run_res.get("code"),
                            "message": blk_msg,
                            "summary_message_id": summary_msg_id,
                        }
                    )
                    return

                if run_res.get("ok"):
                    round_history.append(f"- 第 {round_no} 轮：实机试跑通过（returncode=0）")
                    summary_msg_id = _insert_react_chat_message(
                        project_id,
                        uid_str,
                        "\n".join(
                            [
                                f"### ✅ ReAct 自动修复完成（第 {round_no}/{max_rounds} 轮验证通过）",
                                f"- 入口流程：`{entry_flow}` | 引擎：`{engine_cn}` | 修复模型：`{target.get('label') or '-'}`",
                                "",
                                "**执行与修复记录：**",
                                *round_history,
                            ]
                        ),
                        {
                            "react_summary": True,
                            "react_status": "SUCCESS",
                            "react_round": round_no,
                            "entry_flow": entry_flow,
                            "record_id": (rec_obj or {}).get("id"),
                            "model_label": target.get("label") or "",
                        },
                    )
                    yield _sse(
                        {
                            "type": "react_done",
                            "status": "SUCCESS",
                            "round_no": round_no,
                            "message": f"第 {round_no} 轮客户机实机试跑通过（returncode=0）！",
                            "record": _compact_sse_record(rec_obj),
                            "summary_message_id": summary_msg_id,
                        }
                    )
                    return

                run_payload = run_res.get("run") or {}
                rc_val = run_payload.get("returncode", (rec_obj or {}).get("returncode", -1))
                err_headline = (
                    str(run_payload.get("traceback") or "").strip().splitlines()[-1:]
                    or str(run_payload.get("stderr") or "").strip().splitlines()[-1:]
                    or [str(run_res.get("message") or "运行失败")]
                )[0][:180]

                if round_no >= max_rounds:
                    round_history.append(f"- 第 {round_no} 轮：试跑仍报错（rc={rc_val}）：{err_headline}")
                    summary_msg_id = _insert_react_chat_message(
                        project_id,
                        uid_str,
                        "\n".join(
                            [
                                f"### ⚠️ ReAct 自动修复结束（已达最大自愈轮次 {max_rounds} 轮）",
                                f"- 入口流程：`{entry_flow}` | 引擎：`{engine_cn}` | 最后退出码：`{rc_val}`",
                                f"- 最新报错摘要：`{err_headline}`",
                                "",
                                "**各轮记录：**",
                                *round_history,
                                "",
                                "可在运行记录面板查看详细 Traceback / `codes/Main.py` 上下文与失败截图，或使用「历史还原」回退。",
                            ]
                        ),
                        {
                            "react_summary": True,
                            "react_status": "MAX_ROUNDS",
                            "react_round": round_no,
                            "entry_flow": entry_flow,
                            "record_id": (rec_obj or {}).get("id"),
                            "model_label": target.get("label") or "",
                        },
                    )
                    yield _sse(
                        {
                            "type": "react_done",
                            "status": "MAX_ROUNDS",
                            "round_no": round_no,
                            "message": f"已完成 {max_rounds} 轮试跑仍存在报错，请查看对话修复记录或运行日志。",
                            "record": _compact_sse_record(rec_obj),
                            "summary_message_id": summary_msg_id,
                        }
                    )
                    return

                # 重新加载最新工程实体（包含上一轮改动），构建切片诊断 Prompt
                latest_entities = _load_project_export_entities(project_id, current_user)
                last_step = run_payload.get("last_step") if isinstance(run_payload.get("last_step"), dict) else None
                target_sf = _match_subflow_for_last_step(
                    latest_entities["subflows"],
                    last_step,
                    run_info=run_payload,
                )

                yield _sse(
                    {
                        "type": "diagnosing",
                        "round_no": round_no,
                        "target_subflow": target_sf.get("name") if target_sf else "Main",
                        "last_step": last_step,
                        "message": f"正在使用 {target.get('label')} 诊断失败节点并生成修复补丁...",
                    }
                )

                diag_prompt = _build_react_diagnostic_prompt(
                    entities=latest_entities,
                    run_result=run_res,
                    round_no=round_no,
                    target_subflow=target_sf,
                )

                img_payloads: List[Dict[str, str]] = []
                shot_b64 = str(
                    run_payload.get("screenshot_b64")
                    or (run_payload.get("screenshot") or {}).get("image_base64")
                    or ""
                ).strip()
                if shot_b64 and target["kind"] in ("api", "fallback"):
                    img_payloads.append({"mime_type": "image/jpeg", "content_base64": shot_b64})

                if target["kind"] == "api":
                    ai_iter = stream_custom_provider(
                        provider=target["provider"],
                        prompt=diag_prompt,
                        images=img_payloads or None,
                    )
                elif target["kind"] == "agy":
                    ai_iter = bridge_hub.dispatch_and_stream(
                        prompt=diag_prompt,
                        user_id=uid_str,
                        conversation_id=conv_id,
                        json_schema=None,
                        timeout_seconds=310,
                        attachments=None,
                        model=target.get("model"),
                        cancel_on_disconnect=False,
                    )
                else:
                    fb_msgs: List[Dict[str, Any]] = [{"role": "user", "content": diag_prompt}]
                    ai_iter = bridge_hub.stream_openai_fallback(
                        messages=fb_msgs,
                        model=target.get("model"),
                    )

                chunks: List[str] = []
                raw_resp = ""
                flow_ir_obj: Optional[Dict[str, Any]] = None
                ai_error = ""

                async for evt in ai_iter:
                    etype = evt.get("type")
                    if evt.get("conversation_id"):
                        conv_id = str(evt["conversation_id"])
                    if etype == "keepalive":
                        yield ": keepalive\n\n"
                    elif etype == "delta":
                        dt = str(evt.get("content") or "")
                        chunks.append(dt)
                        yield _sse({"type": "ai_delta", "round_no": round_no, "content": dt})
                    elif etype == "error":
                        ai_error = str(evt.get("message") or "AI 修复调用失败")
                        break
                    elif etype == "done":
                        raw_resp = str(evt.get("response") or "")
                        if isinstance(evt.get("flow_ir"), dict):
                            flow_ir_obj = evt["flow_ir"]

                if ai_error:
                    summary_msg_id = _insert_react_chat_message(
                        project_id,
                        uid_str,
                        f"### ⚠️ ReAct 第 {round_no}/{max_rounds} 轮 AI 诊断调用失败\n\n- 模型：`{target.get('label') or '-'}`\n- 错误：{ai_error}",
                        {
                            "react_summary": True,
                            "react_status": "ERROR",
                            "react_round": round_no,
                            "entry_flow": entry_flow,
                            "model_label": target.get("label") or "",
                        },
                    )
                    yield _sse(
                        {
                            "type": "react_error",
                            "round_no": round_no,
                            "message": ai_error,
                            "summary_message_id": summary_msg_id,
                        }
                    )
                    return

                full_text = raw_resp or "".join(chunks)
                if flow_ir_obj is None:
                    flow_ir_obj = extract_json_from_response(full_text)
                if flow_ir_obj is None:
                    fallback_mods = extract_python_modules_from_response(full_text)
                    if fallback_mods:
                        flow_ir_obj = {"python_modules": fallback_mods}

                if not isinstance(flow_ir_obj, dict):
                    round_history.append(f"- 第 {round_no} 轮：AI 未输出可落库 JSON 补丁，自动停止")
                    summary_msg_id = _insert_react_chat_message(
                        project_id,
                        uid_str,
                        "\n".join(
                            [
                                f"### ⚠️ ReAct 第 {round_no}/{max_rounds} 轮未提取到可执行 JSON 补丁",
                                f"- 入口流程：`{entry_flow}` | 模型：`{target.get('label') or '-'}`",
                                "",
                                "**AI 分析摘录：**",
                                full_text[:1200] or "(模型返回内容为空)",
                            ]
                        ),
                        {
                            "react_summary": True,
                            "react_status": "NO_PATCH",
                            "react_round": round_no,
                            "entry_flow": entry_flow,
                            "model_label": target.get("label") or "",
                        },
                    )
                    yield _sse(
                        {
                            "type": "react_done",
                            "status": "NO_PATCH",
                            "round_no": round_no,
                            "message": "AI 未返回可落库的 JSON 补丁，自动修复已停止。",
                            "summary_message_id": summary_msg_id,
                        }
                    )
                    return

                # 写入快照并应用补丁到数据库
                conn_a = get_db()
                try:
                    before_snap = capture_project_snapshot(conn_a, project_id)
                    assistant_msg_id = f"rpa_msg_{uuid.uuid4().hex[:12]}"
                    snap_id = save_project_snapshot(
                        conn_a,
                        project_id,
                        before_snap,
                        message_id=assistant_msg_id,
                        kind="before_ai_apply",
                        label=f"ReAct 第 {round_no} 轮自动修复前",
                    )
                    applied = _apply_flow_ir_updates(
                        conn=conn_a,
                        project_id=project_id,
                        target_subflow_id=(target_sf.get("id") if target_sf else None),
                        flow_ir_payload=flow_ir_obj,
                        raw_response=full_text,
                    )
                    after_snap = capture_project_snapshot(conn_a, project_id)
                    sync_manifest = compute_sync_manifest(before_snap, after_snap)

                    # 0-Token 预编译与静态自检
                    q_report: Optional[Dict[str, Any]] = None
                    chk_sf_id = applied.get("subflow_id") or (target_sf.get("id") if target_sf else None)
                    sf_rows_after = conn_a.execute(
                        "SELECT * FROM rpa_subflows WHERE project_id = ?", (project_id,)
                    ).fetchall()
                    all_sf_after = [_row_to_subflow(r) for r in sf_rows_after]
                    mod_rows = conn_a.execute(
                        "SELECT * FROM rpa_modules WHERE project_id = ?", (project_id,)
                    ).fetchall()
                    cfg_rows = conn_a.execute(
                        "SELECT * FROM rpa_configs WHERE project_id = ?", (project_id,)
                    ).fetchall()
                    proj_after_row = conn_a.execute(
                        "SELECT * FROM rpa_projects WHERE id = ?", (project_id,)
                    ).fetchone()
                    if proj_after_row:
                        proj_after_dict = _row_to_project(proj_after_row)
                        mf_after = _ensure_main_flow(
                            proj_after_dict.get("main_flow") or {},
                            all_sf_after,
                        )
                        proj_after_dict["main_flow"] = mf_after
                        chk_sf_ir = None
                        if chk_sf_id:
                            for sf_item in all_sf_after:
                                if sf_item.get("id") == chk_sf_id:
                                    chk_sf_ir = sf_item.get("flow_ir") or {}
                                    break
                        q_report = run_post_apply_quality_check(
                            subflow_ir=chk_sf_ir,
                            modules=[_row_to_module(r) for r in mod_rows],
                            updated_module_names=applied.get("modules") or [],
                            main_flow=mf_after,
                            subflows=all_sf_after,
                            check_topology=True,
                            project=proj_after_dict,
                            configs=[_row_to_config(r) for r in cfg_rows],
                            run_precompile=True,
                        )

                    target_sf_name = str((target_sf or {}).get("name") or "Main")
                    display_body = format_assistant_display_text(full_text, flow_ir_obj)
                    display_txt = (
                        f"> **🔧 ReAct 第 {round_no}/{max_rounds} 轮自动修复** · 入口 `{entry_flow}` · 目标子流程 `{target_sf_name}` · 退出码 `{rc_val}`\n"
                        f"> 报错摘要：{err_headline}\n\n"
                        f"{display_body}"
                    )
                    next_seq = int(
                        (
                            conn_a.execute(
                                "SELECT COALESCE(MAX(seq_no), 0) FROM rpa_messages WHERE project_id = ?",
                                (project_id,),
                            ).fetchone()[0]
                            or 0
                        )
                    ) + 1
                    meta_obj = {
                        "flow_ir_applied": True,
                        "applied_summary": applied,
                        "subflow_id": target_sf.get("id") if target_sf else None,
                        "react_round": round_no,
                        "entry_flow": entry_flow,
                        "snapshot_id": snap_id,
                        "sync_manifest": sync_manifest,
                        "quality_check": q_report,
                        "model_label": target.get("label") or "",
                    }
                    conn_a.execute(
                        """
                        INSERT INTO rpa_messages (
                            id, project_id, user_id, stage, role, content, meta_json, seq_no
                        )
                        VALUES (?, ?, ?, 'debugging', 'assistant', ?, ?, ?)
                        """,
                        (
                            assistant_msg_id,
                            project_id,
                            uid_str,
                            display_txt,
                            json.dumps(meta_obj, ensure_ascii=False),
                            next_seq,
                        ),
                    )
                    conn_a.commit()
                finally:
                    conn_a.close()

                mod_list_str = ", ".join(applied.get("modules") or []) or "无"
                round_history.append(
                    f"- 第 {round_no} 轮：试跑失败（rc={rc_val}），已定位 `{target_sf_name}` 并打补丁（子流程: {len(applied.get('updated_subflow_ids') or [])}，模块: {mod_list_str}）"
                )

                yield _sse(
                    {
                        "type": "patched",
                        "round_no": round_no,
                        "snapshot_id": snap_id,
                        "applied": applied,
                        "sync_manifest": sync_manifest,
                        "quality_check": q_report,
                        "message_id": assistant_msg_id,
                        "message": (
                            f"第 {round_no} 轮修复补丁已应用（子流程: {len(applied.get('updated_subflow_ids') or [])}, "
                            f"模块: {mod_list_str}），准备进入下一轮复测..."
                        ),
                    }
                )
        except Exception as exc:
            err_detail = f"ReAct 自动修复内部异常: {exc}"
            log_service_event(
                service="react_loop",
                action="react_unhandled_error",
                status="error",
                detail={"round_no": current_round, "error": str(exc)},
                project_id=project_id,
                user_id=uid_str,
            )
            summary_msg_id = _insert_react_chat_message(
                project_id,
                uid_str,
                f"### ❌ ReAct 自动修复异常中断（第 {current_round or 1}/{max_rounds} 轮）\n\n- 错误：{exc}",
                {
                    "react_summary": True,
                    "react_status": "ERROR",
                    "react_round": current_round or 1,
                    "entry_flow": entry_flow,
                    "model_label": target.get("label") or "",
                },
            )
            yield _sse(
                {
                    "type": "react_error",
                    "round_no": current_round or 1,
                    "message": err_detail,
                    "summary_message_id": summary_msg_id,
                }
            )

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ---------- Milestone 4：SIT 自动化测试套件、客户机实机取证与报告自动回填 ----------


@projects_router.get("/projects/{project_id}/sit-executions")
def list_project_sit_executions(
    project_id: str,
    limit: int = 10,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """查询指定项目的历史 SIT 自动化测试与取证归档记录。"""
    safe_limit = max(1, min(30, int(limit or 10)))
    conn = get_db()
    try:
        _get_project_or_404(conn, project_id, current_user)
        rows = conn.execute(
            """
            SELECT * FROM rpa_sit_executions
            WHERE project_id = ?
            ORDER BY created_at DESC, rowid DESC
            LIMIT ?
            """,
            (project_id, safe_limit),
        ).fetchall()
        return {"executions": [_row_to_sit_execution(r) for r in rows]}
    finally:
        conn.close()


@projects_router.post("/projects/{project_id}/run-sit-suite")
async def run_project_sit_suite(
    project_id: str,
    req: RunSitSuiteRequest,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """一键在目标客户机上执行 SIT 自动化测试套件、采集截图/日志/草稿证据并归档回填 SIT 报告。"""
    t0 = time.monotonic()
    suite_start_ts = time.time()
    entities = _load_project_export_entities(project_id, current_user)
    proj_dict = entities["project"]
    subflows = entities["subflows"]
    modules = entities["modules"]
    main_flow = proj_dict.get("main_flow") or {}

    agent_id = await _pick_target_agent_id(req.agent_id, str(proj_dict.get("target_agent_id") or ""))
    target_dir = (req.target_dir or "").strip() or str(proj_dict.get("pro_dir") or "").strip()
    if not target_dir:
        raise HTTPException(status_code=400, detail="请指定目标工程目录 target_dir 或填写项目 ProDir")

    zip_bytes, _ = build_native_isearch_project_zip_bytes(
        project=proj_dict,
        subflows=subflows,
        configs=entities["configs"],
        modules=modules,
        ui_elements=entities["ui_elements"],
    )

    sit_auto_reload = (
        bool(req.auto_reload_studio)
        if req.auto_reload_studio is not None
        else (str(proj_dict.get("studio_reload_mode") or "manual_prompt") == "auto_reload")
    )
    sit_engine = (req.run_engine or str(proj_dict.get("run_engine") or "studio")).strip().lower()
    if sit_engine not in VALID_RUN_ENGINES:
        sit_engine = "studio"
    try:
        sync_res = await client_agent_hub.call_agent(
            agent_id=agent_id,
            action="sync_project",
            params={
                "zip_base64": base64.b64encode(zip_bytes).decode("ascii"),
                "target_dir": target_dir,
                "preserve_config": True,
                "force_when_studio_running": bool(req.force_when_studio_running),
                "auto_reload_studio": sit_auto_reload,
            },
            timeout=90,
        )
    except TimeoutError as exc:
        raise HTTPException(status_code=504, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    if not sync_res.get("ok"):
        return {
            "ok": False,
            "code": sync_res.get("code") or "SYNC_FAILED",
            "message": sync_res.get("message") or "工程同步被阻塞",
            "sync": sync_res,
            "execution": None,
        }

    scope = (req.case_scope or "all_subflows").strip().lower()
    safe_timeout = max(15, min(300, int(req.timeout_seconds or 120)))
    flows_to_run: List[Tuple[str, str]] = []
    if scope == "all_subflows":
        for sf in subflows:
            sf_name = str(sf.get("name") or "").strip()
            if sf_name:
                flows_to_run.append((sf_name, f"{sf_name} 主干流程"))
    flows_to_run.append(("Main", "Main 全链路端到端试跑"))

    today_str = datetime.datetime.now().strftime("%Y-%m-%d")
    executor_name = f"AI-Agent({agent_id})"
    autonomy = str(proj_dict.get("autonomy_mode") or "segmented")

    results: List[Dict[str, Any]] = []
    blocked_all = False

    for idx_case, (entry_name, spec_ref) in enumerate(flows_to_run, start=1):
        case_no = f"SIT-RUN-{idx_case:02d}"
        if blocked_all:
            results.append(
                {
                    "case_no": case_no,
                    "flow_name": entry_name,
                    "spec_ref": spec_ref,
                    "status": "Blocked",
                    "actual_result": "前置用例触发邮件草稿安全门控阻断，本项未执行",
                    "error_summary": "MAIL_SEND_MODE_BLOCKED",
                    "duration_ms": 0.0,
                    "executor": executor_name,
                    "executed_at": today_str,
                    "evidence_names": [],
                }
            )
            continue

        sit_action = "run_in_studio" if sit_engine == "studio" else "run_project"
        sit_params: Dict[str, Any] = {
            "target_dir": target_dir,
            "entry_flow": entry_name,
            "timeout_seconds": safe_timeout,
            "require_draft_mail": bool(req.require_draft_mail),
            "capture_screenshot_on_fail": True,
        }
        if sit_engine == "studio":
            sit_params["run_mode"] = "auto"
        try:
            run_res = await client_agent_hub.call_agent(
                agent_id=agent_id,
                action=sit_action,
                params=sit_params,
                timeout=min(330, safe_timeout + 30),
            )
        except Exception as exc:
            results.append(
                {
                    "case_no": case_no,
                    "flow_name": entry_name,
                    "spec_ref": spec_ref,
                    "status": "Fail",
                    "actual_result": f"RPC 调度异常: {exc}",
                    "error_summary": str(exc)[:300],
                    "duration_ms": 0.0,
                    "executor": executor_name,
                    "executed_at": today_str,
                    "evidence_names": [],
                }
            )
            continue

        _persist_run_record(
            project_id=project_id,
            agent_id=agent_id,
            entry_flow=entry_name,
            autonomy_mode=autonomy,
            round_no=1,
            run_res=run_res,
        )

        ev_names = [
            str(ef.get("name") or ef.get("rel_path") or "")
            for ef in (run_res.get("evidence_files") or [])
            if isinstance(ef, dict)
        ]
        last_step = run_res.get("last_step") if isinstance(run_res.get("last_step"), dict) else {}
        step_desc = (
            f"{last_step.get('flow') or entry_name}/{last_step.get('node_id') or '-'}"
            if last_step
            else entry_name
        )

        if run_res.get("code") == "MAIL_SEND_MODE_BLOCKED":
            blocked_all = True
            results.append(
                {
                    "case_no": case_no,
                    "flow_name": entry_name,
                    "spec_ref": spec_ref,
                    "status": "Blocked",
                    "actual_result": str(run_res.get("message") or "邮件非 draft 模式已被安全门控拦截"),
                    "error_summary": "MAIL_SEND_MODE_BLOCKED",
                    "duration_ms": float(run_res.get("duration_ms") or 0.0),
                    "executor": executor_name,
                    "executed_at": today_str,
                    "evidence_names": ev_names,
                }
            )
        elif bool(run_res.get("ok")) and int(run_res.get("returncode", -1)) == 0:
            results.append(
                {
                    "case_no": case_no,
                    "flow_name": entry_name,
                    "spec_ref": spec_ref,
                    "status": "Pass",
                    "actual_result": (
                        f"无头执行成功（耗时 {round(float(run_res.get('duration_ms') or 0.0))}ms，"
                        f"末步 {step_desc}，证据 {len(ev_names)} 项）"
                    ),
                    "error_summary": "",
                    "duration_ms": float(run_res.get("duration_ms") or 0.0),
                    "executor": executor_name,
                    "executed_at": today_str,
                    "evidence_names": ev_names,
                }
            )
        else:
            tb_tail = str(run_res.get("traceback") or run_res.get("stderr") or run_res.get("message") or "").strip().splitlines()
            err_line = tb_tail[-1] if tb_tail else f"rc={run_res.get('returncode')}"
            results.append(
                {
                    "case_no": case_no,
                    "flow_name": entry_name,
                    "spec_ref": spec_ref,
                    "status": "Fail",
                    "actual_result": f"执行失败于 {step_desc}：{err_line[:220]}",
                    "error_summary": err_line[:300],
                    "duration_ms": float(run_res.get("duration_ms") or 0.0),
                    "executor": executor_name,
                    "executed_at": today_str,
                    "evidence_names": ev_names,
                }
            )

    # 附加 NFR-01 静态安全与零硬编码/邮件门控合规检查
    q_chk = run_post_apply_quality_check(
        subflow_ir=None,
        modules=modules,
        updated_module_names=None,
        main_flow=main_flow,
        subflows=subflows,
        check_topology=True,
    )
    q_errors = [iss for iss in (q_chk.get("issues") or []) if iss.get("severity") == "error"]
    results.append(
        {
            "case_no": "NFR-01",
            "flow_name": "非功能、安全合规与幂等验证",
            "spec_ref": "NFR-01",
            "status": "Pass" if not q_errors else "Fail",
            "actual_result": (
                "静态语法、白名单、硬编码与邮件草稿/白名单门控全通过（0 error）"
                if not q_errors
                else f"发现 {len(q_errors)} 项静态合规错误：{q_errors[0].get('message', '')[:160]}"
            ),
            "error_summary": "" if not q_errors else str(q_errors[0].get("message") or "")[:300],
            "duration_ms": 0.0,
            "executor": executor_name,
            "executed_at": today_str,
            "evidence_names": [],
        }
    )

    # 采集客户机实机证据包（截图 / 日志 / CSV 或 JSON 摘录 / Outlook 草稿）
    evidence_res: Dict[str, Any] = {}
    try:
        evidence_res = await client_agent_hub.call_agent(
            agent_id=agent_id,
            action="collect_sit_evidence",
            params={
                "target_dir": target_dir,
                "since_ts": suite_start_ts,
                "include_outlook_drafts": bool(req.collect_outlook_drafts),
                "capture_final_screenshot": bool(req.capture_final_screenshot),
                "max_files": 30,
            },
            timeout=60,
        )
    except Exception as exc:
        evidence_res = {"ok": False, "message": f"采集实机证据失败: {exc}", "items": [], "outlook_drafts": []}

    ev_file_names = [
        str(it.get("name") or it.get("rel_path") or "")
        for it in (evidence_res.get("items") or [])
        if isinstance(it, dict)
    ]
    if evidence_res.get("final_screenshot_b64") and "sit_desktop_final.jpg" not in ev_file_names:
        ev_file_names.append("sit_desktop_final.jpg")
    for r in results:
        if r.get("spec_ref") == "Main 全链路端到端试跑" and ev_file_names:
            merged = list(dict.fromkeys(list(r.get("evidence_names") or []) + ev_file_names[:8]))
            r["evidence_names"] = merged

    total_cases = len(results)
    passed_cases = sum(1 for r in results if r.get("status") == "Pass")
    failed_cases = sum(1 for r in results if r.get("status") == "Fail")
    blocked_cases = sum(1 for r in results if r.get("status") == "Blocked")
    if blocked_cases > 0 and passed_cases == 0:
        suite_status = "blocked"
    elif failed_cases > 0 or blocked_cases > 0:
        suite_status = "failed"
    else:
        suite_status = "passed"

    exec_id = f"rpa_sit_{uuid.uuid4().hex[:12]}"
    conn_s = get_db()
    try:
        cur_s = conn_s.cursor()
        cur_s.execute(
            """
            INSERT INTO rpa_sit_executions (
                id, project_id, agent_id, status,
                total_cases, passed_cases, failed_cases, blocked_cases,
                results_json, evidence_json
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                exec_id,
                project_id,
                agent_id,
                suite_status,
                total_cases,
                passed_cases,
                failed_cases,
                blocked_cases,
                json.dumps(results, ensure_ascii=False),
                json.dumps(evidence_res, ensure_ascii=False),
            ),
        )
        old_rows = cur_s.execute(
            """
            SELECT id FROM rpa_sit_executions
            WHERE project_id = ?
            ORDER BY created_at DESC, rowid DESC
            LIMIT -1 OFFSET 15
            """,
            (project_id,),
        ).fetchall()
        for old_r in old_rows:
            cur_s.execute("DELETE FROM rpa_sit_executions WHERE id = ?", (old_r["id"],))
        conn_s.commit()
        saved_row = cur_s.execute("SELECT * FROM rpa_sit_executions WHERE id = ?", (exec_id,)).fetchone()
        exec_obj = _row_to_sit_execution(saved_row) if saved_row else {"id": exec_id, "status": suite_status}
    finally:
        conn_s.close()

    log_service_event(
        service="client_agent_rpc",
        action="run_sit_suite",
        status="ok" if suite_status == "passed" else "warn",
        duration_ms=(time.monotonic() - t0) * 1000.0,
        detail={
            "agent_id": agent_id,
            "suite_status": suite_status,
            "passed": passed_cases,
            "failed": failed_cases,
            "blocked": blocked_cases,
            "total": total_cases,
        },
        project_id=project_id,
        user_id=str(current_user.get("id") or ""),
    )

    return {
        "ok": suite_status == "passed",
        "code": "OK" if suite_status == "passed" else ("BLOCKED" if suite_status == "blocked" else "SIT_FAILED"),
        "message": f"SIT 自动化测试完成：Pass {passed_cases} / Fail {failed_cases} / Blocked {blocked_cases}（共 {total_cases} 项）",
        "execution": exec_obj,
    }


@projects_router.get("/projects/{project_id}/console-assets-todo")
def get_project_console_assets_todo(
    project_id: str,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """返回《APA Console 控制平台资产创建与上线切换清单》（Markdown + 云端凭据列表）。"""
    entities = _load_project_export_entities(project_id, current_user)
    proj_dict = entities["project"]
    configs = entities["configs"]
    cfg_fname = normalize_config_filename(
        str(proj_dict.get("name") or "rpa_project"),
        str(proj_dict.get("config_filename") or ""),
    )
    proj_dict["config_filename"] = cfg_fname
    md = build_console_assets_todo_md(proj_dict, configs)
    cloud_vars = [c for c in configs if str(c.get("kind") or "") == "cloud_var"]
    return {
        "project_id": project_id,
        "config_filename": cfg_fname,
        "markdown": md,
        "cloud_vars": cloud_vars,
    }


@projects_router.post("/projects/{project_id}/fetch-studio-log")
async def fetch_project_latest_studio_log(
    project_id: str,
    req: FetchStudioLogRequest,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """拉取客户机最新一次 RPAStudio 运行日志（RPAExecutor.log + RPAStudio/<sessionid>.log）并落库供 AI 排查。"""
    t0 = time.monotonic()
    entities = _load_project_export_entities(project_id, current_user)
    proj_dict = entities["project"]
    agent_id = await _pick_target_agent_id(req.agent_id, str(proj_dict.get("target_agent_id") or ""))
    target_dir = str(proj_dict.get("pro_dir") or "").strip()

    try:
        res = await client_agent_hub.call_agent(
            agent_id=agent_id,
            action="fetch_latest_studio_log",
            params={
                "target_dir": target_dir,
                "entry_flow": (req.entry_flow or "Main").strip() or "Main",
                "capture_screenshot": bool(req.capture_screenshot),
            },
            timeout=45,
        )
    except TimeoutError as exc:
        raise HTTPException(status_code=504, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    record: Optional[Dict[str, Any]] = None
    if res.get("ok"):
        autonomy = str(proj_dict.get("autonomy_mode") or "segmented")
        run_ok = bool(res.get("run_ok"))
        record = _persist_run_record(
            project_id=project_id,
            agent_id=agent_id,
            entry_flow=(req.entry_flow or "Main").strip() or "Main",
            autonomy_mode=autonomy,
            round_no=1,
            run_res={
                "ok": run_ok,
                "returncode": 0 if run_ok else 1,
                "timed_out": False,
                "last_step": res.get("last_step") or {},
                "stdout": res.get("stdout") or "",
                "stderr": res.get("stderr") or "",
                "traceback": res.get("traceback") or "",
                "screenshot_b64": res.get("screenshot_b64") or "",
                "main_py_excerpt": res.get("main_py_excerpt") or "",
                "evidence_files": [],
                "duration_ms": 0.0,
            },
        )

    log_service_event(
        service="client_agent_rpc",
        action="fetch_latest_studio_log",
        status="ok" if res.get("ok") else "warn",
        duration_ms=(time.monotonic() - t0) * 1000.0,
        detail={"agent_id": agent_id, "session_id": res.get("session_id"), "run_ok": res.get("run_ok")},
        project_id=project_id,
        user_id=str(current_user.get("id") or ""),
    )
    return {
        "ok": bool(res.get("ok")),
        "agent_id": agent_id,
        "log": res,
        "record": record,
    }


def _collect_requirements_baseline(
    conn: Any,
    project_id: str,
    proj_dict: Dict[str, Any],
    user_note: str = "",
) -> str:
    """聚合需求台账、需求对齐阶段确认对话与附件文档摘要作为验收基线。"""
    parts: List[str] = []
    pname = str(proj_dict.get("name") or "").strip()
    pdesc = str(proj_dict.get("description") or "").strip()
    if pname:
        parts.append(f"工程名称：{pname}")
    if pdesc:
        parts.append(f"工程概述：{pdesc}")

    ledger = proj_dict.get("requirements_ledger")
    if isinstance(ledger, dict) and ledger:
        parts.append(
            "### 需求台账 (requirements_ledger)\n```json\n"
            + json.dumps(ledger, ensure_ascii=False, indent=2)[:2000]
            + "\n```"
        )

    rows = conn.execute(
        """
        SELECT stage, role, content, meta_json FROM rpa_messages
        WHERE project_id = ? AND stage = 'requirements'
        ORDER BY seq_no ASC
        LIMIT 12
        """,
        (project_id,),
    ).fetchall()
    if not rows:
        rows = conn.execute(
            """
            SELECT stage, role, content, meta_json FROM rpa_messages
            WHERE project_id = ?
            ORDER BY seq_no ASC
            LIMIT 8
            """,
            (project_id,),
        ).fetchall()

    msg_lines: List[str] = []
    for r in rows:
        role_lbl = "用户" if str(r["role"]) == "user" else "AI"
        txt = str(r["content"] or "").strip()
        if len(txt) > 600:
            txt = txt[:600] + "..."
        att_info = ""
        try:
            meta = json.loads(str(r["meta_json"] or "{}"))
            atts = meta.get("attachments") or []
            if isinstance(atts, list) and atts:
                names = [str(a.get("name") or "") for a in atts if isinstance(a, dict) and a.get("name")]
                if names:
                    att_info = f" [附件: {', '.join(names)}]"
        except Exception:
            pass
        if txt or att_info:
            msg_lines.append(f"- [{role_lbl}]{att_info}: {txt}")

    if msg_lines:
        parts.append("### 需求对齐对话与附件要点\n" + "\n".join(msg_lines))

    if user_note and user_note.strip():
        parts.append(f"### 用户本次补充验收要求\n{user_note.strip()}")

    combined = "\n\n".join(parts)
    if len(combined) > 5500:
        combined = combined[:5500] + "\n... [已按长度截断]"
    return combined


def _build_requirement_audit_prompt(
    entities: Dict[str, Any],
    baseline_text: str,
    latest_run: Optional[Dict[str, Any]],
    latest_sit: Optional[Dict[str, Any]],
    user_note: str,
    attempt: int,
) -> str:
    """构建实机运行结果对比需求基线的核对 Prompt。"""
    subflows = entities.get("subflows") or []
    modules = entities.get("modules") or []
    sf_summary: List[str] = []
    for sf in subflows:
        nodes = ((sf.get("flow_ir") or {}).get("nodes") or []) if isinstance(sf.get("flow_ir"), dict) else []
        non_start = [str(n.get("title") or n.get("type") or "") for n in nodes if isinstance(n, dict) and str(n.get("type") or "").lower() != "start"]
        sf_summary.append(
            f"- {sf.get('name')} ([{sf.get('layer_code')}] {sf.get('description') or ''}): {len(non_start)} 个业务节点 ({', '.join(non_start[:6])})"
        )
    mod_summary = [f"- {m.get('filename')}: {m.get('summary') or ''}" for m in modules[:20]]

    run_block = "(暂无客户机试跑记录)"
    if isinstance(latest_run, dict) and latest_run:
        run_block = (
            f"- 状态: {latest_run.get('status')} | 退出码: {latest_run.get('returncode')} | 入口: {latest_run.get('entry_flow')} | 耗时: {round(float(latest_run.get('duration_ms') or 0))}ms\n"
            f"- 证据文件: {json.dumps(latest_run.get('evidence_files') or [], ensure_ascii=False)}\n"
            f"- stdout 末尾:\n```text\n{str(latest_run.get('stdout_text') or '')[-2500:] or '(空)'}\n```\n"
            f"- stderr 末尾:\n```text\n{str(latest_run.get('stderr_text') or '')[-1000:] or '(空)'}\n```"
        )

    sit_block = ""
    if isinstance(latest_sit, dict) and latest_sit:
        sit_block = (
            f"\n### 最近 SIT 测试记录\n"
            f"- 状态: {latest_sit.get('status')} | 通过: {latest_sit.get('passed_cases')}/{latest_sit.get('total_cases')}\n"
        )

    return (
        f"你是资深 RPA 业务验收评审专家。请对比【需求基线】与【当前工程实现及客户机实机试跑输出】，完成第 {attempt} 轮《需求满足度核对》：\n\n"
        f"## 1. 需求基线\n{baseline_text}\n\n"
        f"## 2. 当前工程子流程与模块实现\n"
        + ("\n".join(sf_summary) or "(无子流程)")
        + "\n\nPython 模块：\n"
        + ("\n".join(mod_summary) or "(无模块)")
        + f"\n\n## 3. 最新客户机实机试跑结果\n{run_block}{sit_block}\n\n"
        + (f"## 4. 本轮重点检查\n{user_note.strip()}\n\n" if user_note and user_note.strip() else "")
        + "## 输出要求\n"
        "1. 先用简洁清晰的 Markdown 逐条输出核对结论（每条标明 ✅满足 / ⚠️部分满足 / ❌缺失 及实测证据）。\n"
        "2. 并在回复末尾附上严格的 ```json ... ``` 块，格式如下：\n"
        "```json\n"
        "{\n"
        '  "overall_passed": true,\n'
        '  "summary": "一句话验收总结",\n'
        '  "items": [\n'
        '    {"req": "需求点", "status": "pass", "evidence": "依据或日志摘要", "fix_suggestion": ""}\n'
        "  ],\n"
        '  "gap_fix_prompt": "若 overall_passed 为 false，给出明确可执行的定向补改指令；若通过则留空"\n'
        "}\n"
        "```\n"
        "注意：`status` 仅允许 `pass` / `partial` / `gap`；若存在任何核心需求未落实到画布/模块或运行未体现，必须置 `overall_passed: false`。"
    )


def _parse_requirement_audit_result(full_text: str) -> Dict[str, Any]:
    """解析需求满足度核对响应，返回规范化结构与缺口统计。"""
    parsed = extract_json_from_response(full_text)
    items_out: List[Dict[str, str]] = []
    summary = ""
    gap_fix_prompt = ""
    raw_passed: Optional[bool] = None

    if isinstance(parsed, dict):
        summary = str(parsed.get("summary") or "").strip()
        gap_fix_prompt = str(parsed.get("gap_fix_prompt") or "").strip()
        if "overall_passed" in parsed:
            raw_passed = bool(parsed.get("overall_passed"))
        raw_items = parsed.get("items")
        if isinstance(raw_items, list):
            for it in raw_items:
                if not isinstance(it, dict):
                    continue
                st = str(it.get("status") or "pass").strip().lower()
                if st not in ("pass", "partial", "gap"):
                    st = "gap" if ("缺" in st or "fail" in st or "no" in st) else "partial"
                items_out.append(
                    {
                        "req": str(it.get("req") or it.get("requirement") or "需求项"),
                        "status": st,
                        "evidence": str(it.get("evidence") or ""),
                        "fix_suggestion": str(it.get("fix_suggestion") or ""),
                    }
                )

    gap_count = sum(1 for it in items_out if it["status"] != "pass")
    if raw_passed is not None:
        overall_passed = bool(raw_passed) and gap_count == 0
    elif items_out:
        overall_passed = gap_count == 0
    else:
        overall_passed = ("❌" not in (full_text or "") and "未满足" not in (full_text or "") and "缺口" not in (full_text or ""))

    if not summary:
        summary = "需求核对全部通过" if overall_passed else f"发现 {gap_count or 1} 项需求缺口待补改"

    return {
        "overall_passed": overall_passed,
        "summary": summary,
        "items": items_out,
        "gap_count": gap_count if items_out else (0 if overall_passed else 1),
        "gap_fix_prompt": gap_fix_prompt,
    }


@projects_router.post("/projects/{project_id}/verify-requirements")
async def verify_project_requirements(
    project_id: str,
    req: VerifyRequirementsRequest,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """对比需求台账/对话基线与最新实机试跑结果，生成《需求满足度核对报告》并写入对话流。"""
    t0 = time.monotonic()
    entities = _load_project_export_entities(project_id, current_user)
    proj_dict = entities["project"]
    uid_str = str(current_user.get("id") or "")

    conn = get_db()
    try:
        baseline_text = _collect_requirements_baseline(conn, project_id, proj_dict, req.user_note)
        if req.run_record_id:
            run_row = conn.execute(
                "SELECT * FROM rpa_run_records WHERE project_id = ? AND id = ?",
                (project_id, req.run_record_id),
            ).fetchone()
        else:
            run_row = conn.execute(
                "SELECT * FROM rpa_run_records WHERE project_id = ? ORDER BY created_at DESC, rowid DESC LIMIT 1",
                (project_id,),
            ).fetchone()
        latest_run = _row_to_run_record(run_row) if run_row else None

        sit_row = conn.execute(
            "SELECT * FROM rpa_sit_executions WHERE project_id = ? ORDER BY created_at DESC, rowid DESC LIMIT 1",
            (project_id,),
        ).fetchone()
        latest_sit = _row_to_sit_execution(sit_row) if sit_row else None
    finally:
        conn.close()

    target = await _resolve_react_model_target(req.model, req.engine, current_user)
    if target["kind"] == "api" and not target.get("provider"):
        raise HTTPException(status_code=400, detail=f"未找到或已禁用自定义模型 API：{target.get('provider_id')}")

    audit_prompt = _build_requirement_audit_prompt(
        entities=entities,
        baseline_text=baseline_text,
        latest_run=latest_run,
        latest_sit=latest_sit,
        user_note=req.user_note,
        attempt=req.attempt,
    )

    conv_id: Optional[str] = str(proj_dict.get("agy_conversation_id") or "") or None
    if target["kind"] == "api":
        ai_iter = stream_custom_provider(provider=target["provider"], prompt=audit_prompt, images=None)
    elif target["kind"] == "agy":
        ai_iter = bridge_hub.dispatch_and_stream(
            prompt=audit_prompt,
            user_id=uid_str,
            conversation_id=conv_id,
            json_schema=None,
            timeout_seconds=240,
            attachments=None,
            model=target.get("model"),
            cancel_on_disconnect=False,
        )
    else:
        ai_iter = bridge_hub.stream_openai_fallback(
            messages=[{"role": "user", "content": audit_prompt}],
            model=target.get("model"),
        )

    chunks: List[str] = []
    raw_resp = ""
    ai_err = ""
    async for evt in ai_iter:
        etype = evt.get("type")
        if etype == "delta":
            chunks.append(str(evt.get("content") or ""))
        elif etype == "error":
            ai_err = str(evt.get("message") or "需求核对 AI 调用失败")
            break
        elif etype == "done":
            raw_resp = str(evt.get("response") or "")

    if ai_err:
        raise HTTPException(status_code=502, detail=ai_err)

    full_text = raw_resp or "".join(chunks)
    parsed = _parse_requirement_audit_result(full_text)
    clean_md = re.sub(r"```json\s*[\s\S]*?```", "", full_text, flags=re.IGNORECASE).strip()
    if not clean_md and parsed["items"]:
        lines = [
            f"{'✅' if it['status'] == 'pass' else '⚠️' if it['status'] == 'partial' else '❌'} **{it['req']}** — {it['evidence']}"
            for it in parsed["items"]
        ]
        clean_md = "\n".join(lines)

    status_icon = "✅" if parsed["overall_passed"] else "⚠️"
    report_md = (
        f"### {status_icon} 《需求满足度核对报告》（第 {req.attempt} 轮验收）\n"
        f"- 总结：{parsed['summary']}\n"
        f"- 评审模型：`{target.get('label') or '-'}` | 缺口数：`{parsed['gap_count']}`\n\n"
        f"{clean_md}"
    )
    msg_id = _insert_react_chat_message(
        project_id,
        uid_str,
        report_md,
        {
            "requirement_audit": True,
            "audit_passed": parsed["overall_passed"],
            "audit_attempt": req.attempt,
            "audit_summary": parsed["summary"],
            "gap_count": parsed["gap_count"],
            "record_id": (latest_run or {}).get("id"),
            "model_label": target.get("label") or "",
        },
        stage="delivery",
    )

    log_service_event(
        service="autopilot",
        action="verify_requirements",
        status="ok" if parsed["overall_passed"] else "warn",
        duration_ms=(time.monotonic() - t0) * 1000.0,
        detail={"attempt": req.attempt, "overall_passed": parsed["overall_passed"], "gap_count": parsed["gap_count"]},
        project_id=project_id,
        user_id=uid_str,
    )
    return {
        "ok": True,
        "overall_passed": parsed["overall_passed"],
        "summary": parsed["summary"],
        "items": parsed["items"],
        "gap_count": parsed["gap_count"],
        "gap_fix_prompt": parsed["gap_fix_prompt"],
        "report_markdown": report_md,
        "message_id": msg_id,
    }
