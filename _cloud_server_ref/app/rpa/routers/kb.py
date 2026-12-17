# -*- coding: utf-8 -*-
"""RPA 知识库（L1~L5）CRUD、版本 Diff、项目沉淀与一键复用路由（Python 3.8 兼容）。"""

import base64
import json
import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException

from app.database import get_db
from app.rpa.kb_engine import (
    VALID_KB_LAYERS,
    VALID_KB_STATUSES,
    bump_kb_version,
    diff_kb_versions,
    evaluate_kb_quality_gate,
    extract_component_spec_from_flow_copy,
    extract_legacy_project_candidates,
    sanitize_kb_content,
    search_kb_assets,
)
from app.rpa.routers.common import (
    _get_project_or_404,
    _load_kb_assets,
    _normalize_module_filename,
    _row_to_kb_asset,
    _row_to_kb_version,
    _row_to_module,
    _row_to_subflow,
    _row_to_ui_element,
    _upsert_kb_asset_record,
)
from app.rpa.ref_knowledge import (
    delete_ref_doc,
    list_ref_docs,
    parse_docx_to_ref_chunks,
    parse_markdown_to_ref_chunks,
    parse_ubpa_catalog_to_ref_chunks,
    search_ref_chunks,
    upsert_ref_doc,
)
from app.rpa.schemas import (
    ApplyKbAssetRequest,
    CreateKbAssetRequest,
    ImportLegacyKbRequest,
    ImportRefDocRequest,
    ParseComponentFlowCopyRequest,
    PromoteProjectToKbRequest,
    UpdateKbAssetRequest,
)
from app.utils.security import is_any_admin, require_member

kb_router = APIRouter()


@kb_router.get("/kb/assets")
def list_kb_assets(
    layer: Optional[str] = None,
    status: Optional[str] = None,
    q: str = "",
    limit: int = 50,
    _: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """检索或列出 RPA 知识库资产（L1~L5）。"""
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


@kb_router.post("/kb/assets")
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


@kb_router.get("/kb/assets/{asset_id}")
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


@kb_router.put("/kb/assets/{asset_id}")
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


@kb_router.delete("/kb/assets/{asset_id}")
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


@kb_router.get("/kb/assets/{asset_id}/diff")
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


@kb_router.post("/kb/promote-from-project")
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


@kb_router.post("/kb/import-legacy")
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


@kb_router.post("/kb/parse-component")
def parse_kb_component_from_flow_copy(
    req: ParseComponentFlowCopyRequest,
    _: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """解析艺赛旗设计器复制的 flow_copy JSON，抽取 L5 组件规格卡字段预览。"""
    try:
        return extract_component_spec_from_flow_copy(req.flow_copy)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"组件 JSON 解析失败: {exc}") from exc


@kb_router.post("/kb/assets/{asset_id}/apply")
def apply_kb_asset_to_project(
    asset_id: str,
    req: ApplyKbAssetRequest,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """将知识库 L1~L5 资产一键复用到指定 RPA 项目（并递增 use_count）。"""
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
        elif layer == "L5":
            applied_detail["component_tip"] = (
                f"【{content.get('component_name') or asset['name']}】返回值：{content.get('return_spec', '')}；接收方式：{content.get('binding_guide', '')}"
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


# ---------- M5：官方参考手册 & ubpa SDK 扩展知识库 ----------


@kb_router.get("/kb/ref-docs")
def list_kb_ref_docs(
    _: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """列出已入库的官方参考文档（APAStudio 手册、ubpa SDK 字典等）。"""
    conn = get_db()
    try:
        return {"docs": list_ref_docs(conn)}
    finally:
        conn.close()


@kb_router.get("/kb/ref-docs/search")
def search_kb_ref_docs(
    q: str = "",
    doc_type: str = "",
    top_k: int = 8,
    _: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """检索官方参考文档与 ubpa SDK 接口切片。"""
    conn = get_db()
    try:
        hits = search_ref_chunks(conn, query=q, doc_type_filter=doc_type, top_k=top_k)
        return {"hits": hits, "total": len(hits)}
    finally:
        conn.close()


@kb_router.post("/kb/ref-docs/import")
def import_kb_ref_doc(
    req: ImportRefDocRequest,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """上传并切片入库（或按 source_key 覆盖更新）官方 .docx 手册、ubpa_sdk_catalog.json 或 .md/.txt 文档。"""
    fname = (req.filename or req.title or "reference").strip()
    lower_fn = fname.lower()
    raw_bytes: Optional[bytes] = None
    if req.content_base64:
        b64_clean = req.content_base64.strip()
        if "," in b64_clean and b64_clean.startswith("data:"):
            b64_clean = b64_clean.split(",", 1)[1]
        try:
            raw_bytes = base64.b64decode(b64_clean)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Base64 解码失败: {exc}")

    chunks: List[Dict[str, Any]] = []
    detected_type = (req.doc_type or "docx_manual").strip()

    if lower_fn.endswith(".docx") or (detected_type == "docx_manual" and raw_bytes is not None and not lower_fn.endswith((".md", ".txt", ".json"))):
        if raw_bytes is None:
            raise HTTPException(status_code=400, detail="导入 .docx 需要提供 content_base64")
        try:
            chunks = parse_docx_to_ref_chunks(raw_bytes, source_name=req.title)
            detected_type = "docx_manual"
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"解析 .docx 失败: {exc}")
    elif lower_fn.endswith(".json") or detected_type == "ubpa_sdk":
        json_text = req.content_text or (raw_bytes.decode("utf-8", errors="replace") if raw_bytes is not None else "")
        if not json_text.strip():
            raise HTTPException(status_code=400, detail="导入 ubpa SDK JSON 内容不能为空")
        try:
            parsed_obj = json.loads(json_text)
            chunks = parse_ubpa_catalog_to_ref_chunks(parsed_obj, source_name=req.title)
            detected_type = "ubpa_sdk"
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"解析 ubpa SDK JSON 失败: {exc}")
    else:
        md_text = req.content_text or (raw_bytes.decode("utf-8", errors="replace") if raw_bytes is not None else "")
        if not md_text.strip():
            raise HTTPException(status_code=400, detail="导入文本内容不能为空")
        chunks = parse_markdown_to_ref_chunks(md_text, source_name=req.title)
        detected_type = "markdown"

    if not chunks:
        raise HTTPException(status_code=400, detail="未能从文档中解析出有效文本切片")

    skey = (req.source_key or "").strip() or (
        "ubpa_sdk_catalog"
        if detected_type == "ubpa_sdk"
        else ("apa_studio_manual" if detected_type == "docx_manual" and "apa" in fname.lower() else fname)
    )
    operator = str(current_user.get("name") or current_user.get("username") or "")
    conn = get_db()
    try:
        doc = upsert_ref_doc(
            conn=conn,
            source_key=skey,
            title=req.title.strip(),
            doc_type=detected_type,
            version=req.version.strip() or "1.0",
            chunks=chunks,
            updated_by=operator,
        )
        return {"ok": True, "doc": doc}
    finally:
        conn.close()


@kb_router.delete("/kb/ref-docs/{doc_id}")
def remove_kb_ref_doc(
    doc_id: str,
    _: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """删除指定的官方参考文档及其检索切片。"""
    conn = get_db()
    try:
        deleted = delete_ref_doc(conn, doc_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="参考文档不存在")
        return {"ok": True}
    finally:
        conn.close()
