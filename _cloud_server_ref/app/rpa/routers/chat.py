# -*- coding: utf-8 -*-
"""RPA 项目 AI 对话（直接/双模型编排、增量压缩、工单审核门控、落库静态自检与断线恢复）路由（Python 3.8 兼容）。"""

import asyncio
import json
import time
import uuid
from typing import Any, AsyncIterator, Dict, List, Optional, Set

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse, StreamingResponse

from app.database import get_db
from app.rpa.agy_parser import (
    export_flow_ir_json_schema,
    extract_clarification_form_from_response,
    extract_python_modules_from_response,
    format_assistant_display_text,
    strip_clarification_form_blocks,
)
from app.rpa.attachment_parser import process_attachments
from app.rpa.kb_engine import (
    STAGE_KB_LAYERS,
    format_kb_rag_context,
    search_kb_assets,
)
from app.rpa.llm_providers import parse_model_ref, stream_custom_provider
from app.rpa.ref_knowledge import format_ref_rag_context, search_ref_chunks
from app.rpa.orchestrator import (
    build_orchestrator_planner_prompt,
    build_orchestrator_worker_prompt,
    merge_orchestrator_display_text,
    parse_planner_output,
)
from app.rpa.prompts import build_compact_planner_context, build_rpa_chat_prompt
from app.rpa.quality_checker import run_post_apply_quality_check
from app.rpa.redis_bridge import bridge_hub
from app.rpa.routers.common import (
    _VALID_STAGES,
    _apply_flow_ir_updates,
    _ensure_main_flow,
    _get_project_or_404,
    _is_agy_only_model,
    _load_kb_assets,
    _load_user_model_provider,
    _row_to_config,
    _row_to_message,
    _row_to_module,
    _row_to_project,
    _row_to_subflow,
)
from app.rpa.schemas import ProjectChatRequest
from app.rpa.sensitive_scanner import scan_sensitive_prompt
from app.rpa.service_log import log_service_event
from app.rpa.sync_manifest import (
    capture_project_snapshot,
    compute_sync_manifest,
    save_project_snapshot,
)
from app.utils.security import require_member

chat_router = APIRouter()
_BACKGROUND_CHAT_JOBS: Set[Any] = set()


@chat_router.post("/projects/{project_id}/chat")
async def rpa_project_chat(
    project_id: str,
    req: ProjectChatRequest,
    current_user: Dict[str, Any] = Depends(require_member),
):
    """RPA 工作台 AI 对话（直接/编排双模式 + 增量省额度 + 工单先审后放行 + 落库自检 + 断线续接）。"""
    engine = (req.engine or "auto").lower().strip()
    if engine not in ("auto", "agy", "fallback"):
        raise HTTPException(status_code=400, detail="engine 必须为 auto | agy | fallback")

    mode = (req.mode or "normal").lower().strip()
    if mode not in ("normal", "regenerate", "continue"):
        raise HTTPException(status_code=400, detail="mode 必须为 normal | regenerate | continue")

    approved_brief = (req.approved_plan_brief or "").strip()
    user_msg = (req.message or "").strip()
    if mode == "normal" and not user_msg and not req.attachments and not approved_brief:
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

    # 1. 敏感信息前置扫描
    if mode == "normal" and not req.confirmed and not approved_brief:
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

    # 2. 读取项目上下文并处理 normal / regenerate / continue 消息锚点
    replace_assistant_id: Optional[str] = None
    existing_partial_prefix = ""
    user_msg_id = ""
    effective_user_msg = user_msg or (
        "按已确认的指挥官执行工单落地完整 Flow IR 与 Python 模块代码" if approved_brief else ""
    )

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

        req_selected_ids: List[str] = [
            str(x).strip()
            for x in (req.selected_node_ids or [])
            if str(x).strip() and str(x).strip() != "start"
        ]
        selected_node_labels: List[str] = []
        if req_selected_ids:
            sel_set = set(req_selected_ids)
            if str(req.canvas_scope or "").lower().strip() == "main":
                mf_preview = _ensure_main_flow(project_dict.get("main_flow"), subflows)
                sf_name_by_id = {str(s["id"]): str(s["name"]) for s in subflows}
                for mn in mf_preview.get("nodes") or []:
                    if not isinstance(mn, dict):
                        continue
                    nid = str(mn.get("id") or "")
                    sid = str(mn.get("subflow_id") or "")
                    if nid in sel_set or sid in sel_set:
                        lbl = sf_name_by_id.get(sid) or str(mn.get("title") or nid)
                        if lbl:
                            selected_node_labels.append(lbl)
            elif active_subflow:
                ir_nodes = ((active_subflow.get("flow_ir") or {}).get("nodes") or []) if isinstance(active_subflow.get("flow_ir"), dict) else []
                for in_n in ir_nodes:
                    if isinstance(in_n, dict) and str(in_n.get("id") or "") in sel_set:
                        selected_node_labels.append(str(in_n.get("title") or in_n.get("id") or ""))

        if mode in ("regenerate", "continue"):
            target_asst_row = None
            if req.target_message_id:
                target_asst_row = cur.execute(
                    "SELECT * FROM rpa_messages WHERE id = ? AND project_id = ? AND role = 'assistant' LIMIT 1",
                    (req.target_message_id, project_id),
                ).fetchone()
            if target_asst_row is None:
                target_asst_row = cur.execute(
                    "SELECT * FROM rpa_messages WHERE project_id = ? AND role = 'assistant' ORDER BY seq_no DESC LIMIT 1",
                    (project_id,),
                ).fetchone()

            src_user_row = None
            if target_asst_row is not None:
                replace_assistant_id = str(target_asst_row["id"])
                existing_partial_prefix = str(target_asst_row["content"] or "")
                src_user_row = cur.execute(
                    "SELECT * FROM rpa_messages WHERE project_id = ? AND role = 'user' AND seq_no < ? ORDER BY seq_no DESC LIMIT 1",
                    (project_id, int(target_asst_row["seq_no"] or 0)),
                ).fetchone()
            if src_user_row is None:
                src_user_row = cur.execute(
                    "SELECT * FROM rpa_messages WHERE project_id = ? AND role = 'user' ORDER BY seq_no DESC LIMIT 1",
                    (project_id,),
                ).fetchone()

            orig_q = user_msg or (str(src_user_row["content"] or "").strip() if src_user_row else "")
            if src_user_row is not None:
                user_msg_id = str(src_user_row["id"])
            if not orig_q:
                raise HTTPException(status_code=400, detail="未找到可重新回答或续写的用户提问")

            if mode == "regenerate":
                effective_user_msg = (
                    f"{orig_q}\n\n"
                    "【指令说明：用户请求对上一条回答重新生成方案，请给出更清晰、完整的回答与完整 Flow IR（如涉及画布调整）。】"
                )
            else:
                tail_snippet = existing_partial_prefix[-2500:] if existing_partial_prefix else "(暂无已输出片段)"
                effective_user_msg = (
                    "【续写并恢复当前中断任务】\n"
                    f"原始请求：{orig_q}\n\n"
                    "上一次输出在下方位置中断，请从中断处无缝衔接并补全后续分析、代码及完整可解析的 "
                    "```json Flow IR 1.0``` 代码块以恢复当前工程：\n"
                    f"```text\n{tail_snippet}\n```"
                )
        else:
            max_seq_row = cur.execute(
                "SELECT COALESCE(MAX(seq_no), 0) AS m FROM rpa_messages WHERE project_id = ?",
                (project_id,),
            ).fetchone()
            next_seq = int(max_seq_row["m"] or 0) + 1

            user_msg_id = f"rpa_msg_{uuid.uuid4().hex[:12]}"
            att_names = [str(m.get("name") or "") for m in att_meta_list]
            display_user_msg = (
                user_msg
                or ("已确认执行工单，派发执行模型落地代码与画布" if approved_brief else "")
                or (f"[上传附件: {', '.join(att_names)}]" if att_names else "")
            )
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
                            **({"selected_node_ids": req_selected_ids, "selected_node_labels": selected_node_labels} if req_selected_ids else {}),
                        },
                        ensure_ascii=False,
                    ),
                    next_seq,
                ),
            )

        recent_msgs = [
            _row_to_message(r)
            for r in cur.execute(
                "SELECT * FROM rpa_messages WHERE project_id = ? ORDER BY seq_no DESC LIMIT 8",
                (project_id,),
            ).fetchall()
        ]
        recent_msgs.reverse()

        if req.reset_conversation:
            cur.execute("UPDATE rpa_projects SET agy_conversation_id = '' WHERE id = ?", (project_id,))
            project_dict["agy_conversation_id"] = ""
        if active_stage != project_dict["stage"]:
            cur.execute("UPDATE rpa_projects SET stage = ? WHERE id = ?", (active_stage, project_id))

        stage_layers = STAGE_KB_LAYERS.get(active_stage, ["L1", "L2"])
        all_verified_kb = _load_kb_assets(conn, status_filter="verified")
        sf_node_hints: List[str] = []
        if active_subflow and isinstance(active_subflow.get("flow_ir"), dict):
            for sfn in (active_subflow["flow_ir"].get("nodes") or [])[:20]:
                if isinstance(sfn, dict):
                    st_parts = [str(sfn.get("type") or "").strip(), str(sfn.get("title") or "").strip()]
                    sf_node_hints.extend(x for x in st_parts if x)
        rag_query = " ".join(
            p
            for p in (
                effective_user_msg[:400],
                str(project_dict.get("name") or ""),
                str((active_subflow or {}).get("name") or ""),
                str((active_subflow or {}).get("description") or "")[:200],
                " ".join(sf_node_hints),
            )
            if p
        )
        kb_hits = search_kb_assets(
            all_verified_kb,
            query=rag_query,
            layers=stage_layers,
            status_filter="verified",
            top_k=6,
        )
        kb_context_str = format_kb_rag_context(active_stage, kb_hits, max_chars=3200)
        if active_stage in ("planning", "development", "debugging"):
            try:
                ref_hits = search_ref_chunks(conn, query=rag_query, top_k=4)
                ref_ctx = format_ref_rag_context(ref_hits, max_chars=2000)
                if ref_ctx:
                    kb_context_str = (kb_context_str + "\n\n" + ref_ctx).strip()
            except Exception:
                pass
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
    conv_id_to_use = None if req.reset_conversation else (project_dict.get("agy_conversation_id") or None)
    schema_obj = export_flow_ir_json_schema() if req.use_flow_ir_schema else None
    target_sf_id = active_subflow["id"] if active_subflow else None
    if str(req.canvas_scope or "").lower().strip() == "main" and req_selected_ids:
        matched_sf_ids = [s["id"] for s in subflows if s["id"] in set(req_selected_ids)]
        if len(matched_sf_ids) == 1:
            target_sf_id = matched_sf_ids[0]
    req_model = (req.model or "").strip() or None
    uid_str = str(current_user.get("id") or "")

    status_info = await bridge_hub.get_status()
    use_agy = engine == "agy" or (engine == "auto" and status_info.get("online"))

    def _resolve_model_target(model_ref: Optional[str]) -> Dict[str, Any]:
        kind, val = parse_model_ref(model_ref)
        if kind == "api":
            prov = _load_user_model_provider(val, current_user)
            lbl = f"{prov['name']} ({prov['model_id']})" if prov else f"api:{val}"
            return {"kind": "api", "provider_id": val, "provider": prov, "label": lbl, "model": val}
        if kind == "fallback":
            return {"kind": "fallback", "model": val or None, "label": val or str(status_info.get("fallback_model") or "fallback")}
        if kind == "agy":
            if use_agy:
                return {"kind": "agy", "model": val or None, "label": val or "agy-default"}
            fb_m = val if (val and not _is_agy_only_model(val)) else None
            return {"kind": "fallback", "model": fb_m, "label": fb_m or str(status_info.get("fallback_model") or "fallback")}
        if use_agy:
            return {"kind": "agy", "model": val or None, "label": val or "agy-default"}
        fb_m = val if (engine == "fallback" or (val and not _is_agy_only_model(val))) else None
        return {"kind": "fallback", "model": fb_m, "label": fb_m or str(status_info.get("fallback_model") or "fallback")}

    exec_mode = "orchestrator" if str(req.execution_mode or "").lower().strip() == "orchestrator" else "direct"
    planner_ref = (req.planner_model or req_model or "").strip() or None
    worker_ref = (req.worker_model or "").strip() or None
    if exec_mode == "orchestrator" and (not worker_ref or worker_ref == planner_ref):
        exec_mode = "direct"
        req_model = planner_ref or worker_ref

    direct_target = _resolve_model_target(req_model)
    planner_target = _resolve_model_target(planner_ref) if exec_mode == "orchestrator" else direct_target
    worker_target = _resolve_model_target(worker_ref) if exec_mode == "orchestrator" else direct_target

    # Token 优化 #1：仅当复用同一 agy 会话（非首轮/非重置/非编排）时自动开启增量 Prompt
    is_incremental = (
        exec_mode == "direct"
        and direct_target["kind"] == "agy"
        and bool(conv_id_to_use)
        and mode == "normal"
        and not req.reset_conversation
        and len(recent_msgs) > 1
    )

    prompt_text = build_rpa_chat_prompt(
        stage=active_stage,
        user_message=effective_user_msg,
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
        selected_node_ids=req_selected_ids,
        incremental=is_incremental,
    )

    compact_planner_ctx = ""
    if exec_mode == "orchestrator" and not approved_brief:
        compact_planner_ctx = build_compact_planner_context(
            stage=active_stage,
            user_message=effective_user_msg,
            project=project_dict,
            active_subflow=active_subflow,
            configs=configs,
            modules=modules,
            canvas_scope=req.canvas_scope,
            all_subflows=subflows,
            main_flow=normalized_main_flow,
            selected_node_ids=req_selected_ids,
            kb_context=kb_context_str,
            inline_docs=inline_docs,
            recent_messages=recent_msgs,
        )

    used_model = (
        f"{planner_target['label']} -> {worker_target['label']}"
        if exec_mode == "orchestrator"
        else direct_target["label"]
    )

    job_id = f"rpa_job_{uuid.uuid4().hex[:12]}"
    local_queue: asyncio.Queue = asyncio.Queue()
    job_started_at = time.monotonic()

    task_state: Dict[str, Any] = {
        "job_id": job_id,
        "task_id": "",
        "project_id": project_id,
        "user_id": uid_str,
        "status": "queued",
        "mode": mode,
        "stage": active_stage,
        "subflow_id": target_sf_id or "",
        "canvas_scope": req.canvas_scope,
        "model": used_model or "",
        "status_text": "正在校验并派发任务...",
        "partial_text": existing_partial_prefix if mode == "continue" else "",
        "started_at": int(time.time()),
        "updated_at": int(time.time()),
        "user_message_id": user_msg_id,
        "assistant_message_id": replace_assistant_id or "",
        "applied_summary": None,
        "error_message": "",
    }
    try:
        await bridge_hub.set_project_task_state(project_id, task_state, ttl=900)
    except Exception:
        pass

    log_service_event(
        service="chat_job",
        action=f"start_{mode}",
        status="started",
        detail={
            "engine": "agy" if use_agy else "fallback",
            "execution_mode": exec_mode,
            "incremental_prompt": is_incremental,
            "model": used_model or "default",
            "stage": active_stage,
            "canvas_scope": req.canvas_scope,
        },
        project_id=project_id,
        task_id=job_id,
        user_id=uid_str,
    )

    def _upsert_assistant_message(
        content_text: str,
        meta_obj: Dict[str, Any],
        conv_id: str = "",
    ) -> str:
        db_conn = get_db()
        try:
            c = db_conn.cursor()
            if conv_id:
                c.execute(
                    "UPDATE rpa_projects SET agy_conversation_id = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (conv_id, project_id),
                )
            meta_json_str = json.dumps(meta_obj, ensure_ascii=False)
            if replace_assistant_id:
                row_ex = c.execute(
                    "SELECT id FROM rpa_messages WHERE id = ? AND project_id = ?",
                    (replace_assistant_id, project_id),
                ).fetchone()
                if row_ex:
                    c.execute(
                        """
                        UPDATE rpa_messages
                        SET stage = ?, content = ?, meta_json = ?
                        WHERE id = ? AND project_id = ?
                        """,
                        (active_stage, content_text, meta_json_str, replace_assistant_id, project_id),
                    )
                    db_conn.commit()
                    return replace_assistant_id

            new_asst_id = f"rpa_msg_{uuid.uuid4().hex[:12]}"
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
                    new_asst_id,
                    project_id,
                    uid_str,
                    active_stage,
                    content_text,
                    meta_json_str,
                    asst_seq,
                ),
            )
            db_conn.commit()
            return new_asst_id
        finally:
            db_conn.close()

    async def _emit_to_subscribers(payload: Dict[str, Any]) -> None:
        enriched = {**payload, "job_id": job_id}
        try:
            local_queue.put_nowait(enriched)
        except Exception:
            pass
        try:
            await bridge_hub.publish_chat_event(job_id, enriched)
        except Exception:
            pass

    async def _run_project_chat_job() -> None:
        chunks: List[str] = []
        final_response = ""
        final_flow_ir: Optional[Dict[str, Any]] = None
        final_conv_id = conv_id_to_use or ""
        final_error = ""
        final_cancelled = False
        final_usage: Dict[str, Any] = {}
        last_redis_flush = time.monotonic()

        def _open_target_stream(
            target: Dict[str, Any],
            call_prompt: str,
            call_conv_id: Optional[str],
            call_schema: Optional[Dict[str, Any]],
            allow_attachments: bool,
        ) -> AsyncIterator[Dict[str, Any]]:
            if target["kind"] == "api":
                prov = target.get("provider")
                if not prov:
                    async def _err_gen() -> AsyncIterator[Dict[str, Any]]:
                        yield {
                            "type": "error",
                            "message": f"未找到或已禁用自定义模型 API：{target.get('provider_id') or ''}",
                        }
                    return _err_gen()
                return stream_custom_provider(
                    provider=prov,
                    prompt=call_prompt,
                    images=(fallback_images if allow_attachments else None),
                )
            if target["kind"] == "agy":
                return bridge_hub.dispatch_and_stream(
                    prompt=call_prompt,
                    user_id=uid_str,
                    conversation_id=call_conv_id,
                    json_schema=call_schema,
                    timeout_seconds=310,
                    attachments=(bridge_files if allow_attachments else None),
                    model=target.get("model"),
                    cancel_on_disconnect=False,
                )
            if allow_attachments and fallback_images:
                mm_content: List[Dict[str, Any]] = [{"type": "text", "text": call_prompt}]
                for img in fallback_images:
                    mm_content.append(
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:{img['mime_type']};base64,{img['content_base64']}"
                            },
                        }
                    )
                fb_msgs: List[Dict[str, Any]] = [{"role": "user", "content": mm_content}]
            else:
                fb_msgs = [{"role": "user", "content": call_prompt}]
            return bridge_hub.stream_openai_fallback(
                messages=fb_msgs,
                model=target.get("model"),
            )

        async def _consume_target_stream(
            target: Dict[str, Any],
            call_prompt: str,
            call_conv_id: Optional[str],
            call_schema: Optional[Dict[str, Any]],
            allow_attachments: bool,
            status_prefix: str = "",
        ) -> Dict[str, Any]:
            nonlocal final_conv_id, final_error, final_cancelled, last_redis_flush
            local_chunks: List[str] = []
            local_resp = ""
            local_ir: Optional[Dict[str, Any]] = None
            local_usage: Dict[str, Any] = {}
            local_done_evt: Optional[Dict[str, Any]] = None

            stream_iter = _open_target_stream(target, call_prompt, call_conv_id, call_schema, allow_attachments)
            async for evt in stream_iter:
                etype = evt.get("type")
                if etype == "keepalive":
                    await _emit_to_subscribers({"type": "keepalive", "task_id": task_state["task_id"]})
                    continue

                if evt.get("task_id"):
                    task_state["task_id"] = str(evt["task_id"])
                if evt.get("conversation_id") and call_conv_id is not None:
                    final_conv_id = str(evt["conversation_id"])

                if etype == "queued":
                    task_state["status"] = "queued"
                    task_state["status_text"] = f"{status_prefix}排队中（第 {evt.get('position') or 1} 位）..."
                    await bridge_hub.set_project_task_state(project_id, task_state, ttl=900)
                    await _emit_to_subscribers(evt)
                elif etype == "started":
                    task_state["status"] = "running"
                    task_state["status_text"] = f"{status_prefix}已接单，正在建立上下文..."
                    await bridge_hub.set_project_task_state(project_id, task_state, ttl=900)
                    await _emit_to_subscribers(evt)
                elif etype == "init":
                    task_state["status"] = "running"
                    task_state["status_text"] = f"{status_prefix}模型推理中 ({target['label']})..."
                    await bridge_hub.set_project_task_state(project_id, task_state, ttl=900)
                    await _emit_to_subscribers(evt)
                elif etype == "step_done":
                    task_state["status_text"] = f"{status_prefix}完成第 {(evt.get('step_index') or 0) + 1} 步 ({evt.get('step_type') or 'step'})"
                    await bridge_hub.set_project_task_state(project_id, task_state, ttl=900)
                    await _emit_to_subscribers(evt)
                elif etype == "delta":
                    delta_txt = str(evt.get("content") or "")
                    local_chunks.append(delta_txt)
                    chunks.append(delta_txt)
                    task_state["status"] = "running"
                    task_state["status_text"] = f"{status_prefix}正在流式生成 ({target['label']})..."
                    task_state["partial_text"] = task_state["partial_text"] + delta_txt
                    task_state["updated_at"] = int(time.time())
                    if time.monotonic() - last_redis_flush >= 1.2:
                        last_redis_flush = time.monotonic()
                        await bridge_hub.set_project_task_state(project_id, task_state, ttl=900)
                    await _emit_to_subscribers(evt)
                elif etype == "error":
                    final_error = str(evt.get("message") or "推理出错")
                    task_state["status"] = "error"
                    task_state["error_message"] = final_error
                    task_state["updated_at"] = int(time.time())
                    break
                elif etype == "cancelled":
                    final_cancelled = True
                    final_error = str(evt.get("message") or "推理已取消")
                    task_state["status"] = "cancelled"
                    task_state["error_message"] = final_error
                    task_state["updated_at"] = int(time.time())
                    break
                elif etype == "done":
                    local_resp = str(evt.get("response") or "".join(local_chunks))
                    if isinstance(evt.get("flow_ir"), dict):
                        local_ir = evt["flow_ir"]
                    if isinstance(evt.get("usage"), dict):
                        local_usage = evt["usage"]
                    local_done_evt = evt
                    break

            return {
                "response": local_resp or "".join(local_chunks),
                "flow_ir": local_ir,
                "usage": local_usage,
                "done_evt": local_done_evt,
            }

        async def _finish_and_persist(
            asst_display_text: str,
            raw_for_ir: str,
            parsed_ir: Optional[Dict[str, Any]],
            done_evt_base: Optional[Dict[str, Any]],
            extra_meta: Optional[Dict[str, Any]] = None,
        ) -> None:
            applied_summary: Optional[Dict[str, Any]] = None
            quality_check: Optional[Dict[str, Any]] = None
            sync_manifest: Optional[Dict[str, Any]] = None
            before_snapshot_id: Optional[str] = None
            fallback_modules = (
                extract_python_modules_from_response(raw_for_ir, None)
                if (req.auto_apply_ir and not parsed_ir and raw_for_ir)
                else []
            )
            if req.auto_apply_ir and (parsed_ir or fallback_modules):
                db_conn = get_db()
                try:
                    before_snap = capture_project_snapshot(db_conn, project_id)
                    summary_res = _apply_flow_ir_updates(
                        db_conn,
                        project_id=project_id,
                        target_subflow_id=target_sf_id,
                        flow_ir_payload=parsed_ir or {},
                        raw_response=raw_for_ir,
                    )
                    if (
                        summary_res.get("subflow_id")
                        or summary_res.get("modules")
                        or summary_res.get("configs")
                        or summary_res.get("main_architecture")
                    ):
                        applied_summary = summary_res
                        after_snap = capture_project_snapshot(db_conn, project_id)
                        sync_manifest = compute_sync_manifest(before_snap, after_snap)
                        if sync_manifest.get("has_changes"):
                            snap_label = (effective_user_msg or "AI 自动调整工程").replace("\n", " ").strip()[:60]
                            before_snapshot_id = save_project_snapshot(
                                db_conn,
                                project_id=project_id,
                                snapshot=before_snap,
                                message_id=user_msg_id or "",
                                kind="before_ai_apply",
                                label=f"修改前：{snap_label}",
                            )

                        check_sf_id = summary_res.get("subflow_id") or target_sf_id
                        fresh_sf_ir: Optional[Dict[str, Any]] = None
                        if check_sf_id and (summary_res.get("subflow_id") or not summary_res.get("main_architecture")):
                            sf_r = db_conn.execute(
                                "SELECT * FROM rpa_subflows WHERE id = ? AND project_id = ?",
                                (check_sf_id, project_id),
                            ).fetchone()
                            if sf_r:
                                fresh_sf_ir = _row_to_subflow(sf_r).get("flow_ir")

                        fresh_sfs = [
                            _row_to_subflow(r)
                            for r in db_conn.execute(
                                "SELECT * FROM rpa_subflows WHERE project_id = ? ORDER BY sort_order ASC, updated_at ASC",
                                (project_id,),
                            ).fetchall()
                        ]
                        fresh_proj_r = db_conn.execute(
                            "SELECT * FROM rpa_projects WHERE id = ?",
                            (project_id,),
                        ).fetchone()
                        fresh_proj_dict = _row_to_project(fresh_proj_r) if fresh_proj_r else {}
                        fresh_mf = (
                            _ensure_main_flow(fresh_proj_dict.get("main_flow"), fresh_sfs, auto_append_missing_subflows=False)
                            if fresh_proj_r
                            else None
                        )
                        fresh_mods = [
                            _row_to_module(r)
                            for r in db_conn.execute(
                                "SELECT * FROM rpa_modules WHERE project_id = ?",
                                (project_id,),
                            ).fetchall()
                        ]
                        fresh_configs = [
                            _row_to_config(r)
                            for r in db_conn.execute(
                                "SELECT * FROM rpa_configs WHERE project_id = ?",
                                (project_id,),
                            ).fetchall()
                        ]
                        quality_check = run_post_apply_quality_check(
                            subflow_ir=fresh_sf_ir,
                            modules=fresh_mods,
                            updated_module_names=summary_res.get("modules") or None,
                            main_flow=fresh_mf,
                            subflows=fresh_sfs,
                            check_topology=True,
                            project=fresh_proj_dict,
                            configs=fresh_configs,
                            run_precompile=True,
                        )
                except Exception as apply_exc:
                    applied_summary = None
                    log_service_event(
                        service="chat_job",
                        action="apply_flow_ir_error",
                        status="error",
                        detail={"error": str(apply_exc)},
                        project_id=project_id,
                        task_id=task_state["task_id"] or job_id,
                        user_id=uid_str,
                    )
                finally:
                    db_conn.close()

            if mode == "continue" and existing_partial_prefix.strip() and asst_display_text.strip():
                combined_text = existing_partial_prefix.rstrip() + "\n\n---\n\n" + asst_display_text.lstrip()
            else:
                combined_text = asst_display_text or "(已完成)"

            clarification_form = extract_clarification_form_from_response(
                raw_for_ir or combined_text,
                parsed_ir,
            )
            if clarification_form:
                stripped = strip_clarification_form_blocks(combined_text)
                if stripped:
                    combined_text = stripped

            meta_payload: Dict[str, Any] = {
                "has_flow_ir": bool(parsed_ir),
                "applied_summary": applied_summary,
                "sync_manifest": sync_manifest,
                "before_snapshot_id": before_snapshot_id,
                "quality_check": quality_check,
                "clarification_form": clarification_form,
                "usage": final_usage,
                "model": used_model or "",
                "execution_mode": exec_mode,
                "kb_matches": kb_match_summaries,
                "mode": mode,
                "interrupted": False,
            }
            if extra_meta:
                meta_payload.update(extra_meta)

            saved_asst_id = _upsert_assistant_message(
                combined_text,
                meta_payload,
                conv_id=final_conv_id,
            )
            task_state["status"] = "done"
            task_state["status_text"] = "已完成"
            task_state["partial_text"] = combined_text
            task_state["assistant_message_id"] = saved_asst_id
            task_state["applied_summary"] = applied_summary
            task_state["sync_manifest"] = sync_manifest
            task_state["before_snapshot_id"] = before_snapshot_id
            task_state["updated_at"] = int(time.time())
            await bridge_hub.set_project_task_state(project_id, task_state, ttl=300)

            log_service_event(
                service="chat_job",
                action=f"finish_{mode}",
                status="ok",
                duration_ms=(time.monotonic() - job_started_at) * 1000.0,
                detail={
                    "execution_mode": exec_mode,
                    "model": used_model or "default",
                    "applied": bool(applied_summary),
                    "quality_passed": quality_check.get("passed") if quality_check else None,
                    "resp_chars": len(combined_text),
                },
                project_id=project_id,
                task_id=task_state["task_id"] or job_id,
                user_id=uid_str,
            )

            done_payload = {
                **(done_evt_base or {"type": "done", "status": "SUCCESS"}),
                "user_message_id": user_msg_id,
                "assistant_message_id": saved_asst_id,
                "display_content": asst_display_text or raw_for_ir,
                "applied": bool(applied_summary),
                "applied_summary": applied_summary,
                "sync_manifest": sync_manifest,
                "before_snapshot_id": before_snapshot_id,
                "quality_check": quality_check,
                "clarification_form": clarification_form,
                "awaiting_plan_approval": bool((extra_meta or {}).get("awaiting_plan_approval")),
                "kb_matches": kb_match_summaries,
            }
            await _emit_to_subscribers(done_payload)

        try:
            if exec_mode == "orchestrator":
                if approved_brief:
                    # 用户已审阅确认指挥官工单，直接派发给执行者（Worker）落地
                    plan_parsed = {"is_direct_reply": False, "brief": approved_brief}
                else:
                    # 阶段 1：高级模型（指挥官 Planner）用压缩上下文拆解工单
                    await _emit_to_subscribers(
                        {
                            "type": "orchestrator_phase",
                            "phase": "planning",
                            "planner_label": planner_target["label"],
                            "worker_label": worker_target["label"],
                        }
                    )
                    header_delta = f"### 🎯 指挥官指令（{planner_target['label']}）\n\n"
                    chunks.append(header_delta)
                    task_state["partial_text"] = task_state["partial_text"] + header_delta
                    await _emit_to_subscribers({"type": "delta", "task_id": task_state["task_id"], "content": header_delta})

                    planner_prompt = build_orchestrator_planner_prompt(
                        prompt_text,
                        active_stage,
                        req.canvas_scope,
                        compact_context=compact_planner_ctx,
                    )
                    planner_res = await _consume_target_stream(
                        planner_target,
                        call_prompt=planner_prompt,
                        call_conv_id=conv_id_to_use,
                        call_schema=None,
                        allow_attachments=True,
                        status_prefix="🎯 指挥官规划 · ",
                    )
                    if final_error or final_cancelled:
                        plan_parsed = {"is_direct_reply": False, "brief": ""}
                    else:
                        plan_parsed = parse_planner_output(planner_res["response"])
                        if isinstance(planner_res.get("usage"), dict) and planner_res["usage"]:
                            final_usage["planner"] = planner_res["usage"]

                        if plan_parsed["is_direct_reply"]:
                            await _finish_and_persist(
                                asst_display_text=plan_parsed["brief"],
                                raw_for_ir="",
                                parsed_ir=None,
                                done_evt_base=planner_res.get("done_evt"),
                                extra_meta={
                                    "planner_model": planner_target["label"],
                                    "worker_model": worker_target["label"],
                                    "worker_skipped": True,
                                },
                            )
                            return

                        # 开启「工单先审后执行」门控：暂停等待用户在工作台审核/编辑工单后再派发执行者
                        if req.orchestrator_require_confirm:
                            await _finish_and_persist(
                                asst_display_text=(
                                    f"### 🎯 指挥官执行工单（待确认 · {planner_target['label']}）\n\n"
                                    f"{plan_parsed['brief']}\n\n"
                                    "> ⏸️ 已开启「工单先审后执行」：请在下方工单框核对/微调后，点击 **确认并派发执行者落地**。"
                                ),
                                raw_for_ir="",
                                parsed_ir=None,
                                done_evt_base=planner_res.get("done_evt"),
                                extra_meta={
                                    "planner_model": planner_target["label"],
                                    "worker_model": worker_target["label"],
                                    "awaiting_plan_approval": True,
                                    "pending_plan_brief": plan_parsed["brief"],
                                },
                            )
                            return

                if not final_error and not final_cancelled:
                    # 阶段 2：低级模型（执行者 Worker）按工单落地完整 Flow IR 与代码
                    await _emit_to_subscribers(
                        {
                            "type": "orchestrator_phase",
                            "phase": "executing",
                            "planner_label": planner_target["label"],
                            "worker_label": worker_target["label"],
                        }
                    )
                    divider_delta = (
                        f"### ⚙️ 执行落地（{worker_target['label']}）\n\n"
                        if approved_brief
                        else f"\n\n---\n\n### ⚙️ 执行落地（{worker_target['label']}）\n\n"
                    )
                    chunks.append(divider_delta)
                    task_state["partial_text"] = task_state["partial_text"] + divider_delta
                    await _emit_to_subscribers({"type": "delta", "task_id": task_state["task_id"], "content": divider_delta})

                    worker_prompt = build_orchestrator_worker_prompt(
                        prompt_text,
                        plan_parsed["brief"],
                        force_flow_ir=req.use_flow_ir_schema,
                    )
                    worker_res = await _consume_target_stream(
                        worker_target,
                        call_prompt=worker_prompt,
                        call_conv_id=None,
                        call_schema=schema_obj,
                        allow_attachments=False,
                        status_prefix="⚙️ 执行者落地 · ",
                    )
                    if not final_error and not final_cancelled:
                        final_response = worker_res["response"]
                        final_flow_ir = worker_res["flow_ir"]
                        if isinstance(worker_res.get("usage"), dict) and worker_res["usage"]:
                            final_usage["worker"] = worker_res["usage"]
                        worker_display = format_assistant_display_text(final_response, final_flow_ir)
                        merged_display = (
                            f"### ⚙️ 执行落地（{worker_target['label']}）\n\n{worker_display}"
                            if approved_brief
                            else merge_orchestrator_display_text(
                                plan_parsed["brief"],
                                worker_display,
                                planner_target["label"],
                                worker_target["label"],
                            )
                        )
                        await _finish_and_persist(
                            asst_display_text=merged_display,
                            raw_for_ir=final_response,
                            parsed_ir=final_flow_ir,
                            done_evt_base=worker_res.get("done_evt"),
                            extra_meta={
                                "planner_model": planner_target["label"],
                                "worker_model": worker_target["label"],
                                **({"planner_skipped_approved": True} if approved_brief else {}),
                            },
                        )
                        return
            else:
                direct_res = await _consume_target_stream(
                    direct_target,
                    call_prompt=prompt_text,
                    call_conv_id=conv_id_to_use,
                    call_schema=schema_obj,
                    allow_attachments=True,
                )
                if not final_error and not final_cancelled:
                    final_response = direct_res["response"]
                    final_flow_ir = direct_res["flow_ir"]
                    if isinstance(direct_res.get("usage"), dict):
                        final_usage = direct_res["usage"]
                    asst_text = format_assistant_display_text(final_response, final_flow_ir)
                    await _finish_and_persist(
                        asst_display_text=asst_text,
                        raw_for_ir=final_response,
                        parsed_ir=final_flow_ir,
                        done_evt_base=direct_res.get("done_evt"),
                    )
                    return

            if final_error or final_cancelled:
                raw_partial = "".join(chunks)
                if mode == "continue" and existing_partial_prefix.strip():
                    saved_partial = (
                        existing_partial_prefix.rstrip() + ("\n\n" + raw_partial if raw_partial.strip() else "")
                    )
                else:
                    saved_partial = raw_partial or f"[{final_error}]"

                saved_asst_id = _upsert_assistant_message(
                    saved_partial,
                    {
                        "error": final_error,
                        "interrupted": True,
                        "model": used_model or "",
                        "mode": mode,
                    },
                    conv_id=final_conv_id,
                )
                task_state["status"] = "cancelled" if final_cancelled else "error"
                task_state["assistant_message_id"] = saved_asst_id
                task_state["updated_at"] = int(time.time())
                await bridge_hub.set_project_task_state(project_id, task_state, ttl=300)

                log_service_event(
                    service="chat_job",
                    action=f"finish_{mode}",
                    status="cancelled" if final_cancelled else "error",
                    level="warn" if final_cancelled else "error",
                    duration_ms=(time.monotonic() - job_started_at) * 1000.0,
                    detail={"error": final_error, "partial_chars": len(saved_partial)},
                    project_id=project_id,
                    task_id=task_state["task_id"] or job_id,
                    user_id=uid_str,
                )

                await _emit_to_subscribers(
                    {
                        "type": "cancelled" if final_cancelled else "error",
                        "task_id": task_state["task_id"] or job_id,
                        "assistant_message_id": saved_asst_id,
                        "message": final_error,
                    }
                )
        except Exception as exc:
            err_str = f"后台推理异常: {exc}"
            raw_partial = "".join(chunks)
            saved_partial = (
                (existing_partial_prefix.rstrip() + ("\n\n" + raw_partial if raw_partial.strip() else ""))
                if (mode == "continue" and existing_partial_prefix.strip())
                else (raw_partial or f"[{err_str}]")
            )
            saved_asst_id = _upsert_assistant_message(
                saved_partial,
                {"error": err_str, "interrupted": True, "model": used_model or "", "mode": mode},
                conv_id=final_conv_id,
            )
            task_state["status"] = "error"
            task_state["error_message"] = err_str
            task_state["assistant_message_id"] = saved_asst_id
            task_state["updated_at"] = int(time.time())
            try:
                await bridge_hub.set_project_task_state(project_id, task_state, ttl=300)
            except Exception:
                pass
            log_service_event(
                service="chat_job",
                action=f"finish_{mode}",
                status="error",
                level="error",
                duration_ms=(time.monotonic() - job_started_at) * 1000.0,
                detail={"error": err_str},
                project_id=project_id,
                task_id=task_state["task_id"] or job_id,
                user_id=uid_str,
            )
            await _emit_to_subscribers(
                {
                    "type": "error",
                    "task_id": task_state["task_id"] or job_id,
                    "assistant_message_id": saved_asst_id,
                    "message": err_str,
                }
            )

    bg_task = asyncio.create_task(_run_project_chat_job())
    _BACKGROUND_CHAT_JOBS.add(bg_task)
    bg_task.add_done_callback(_BACKGROUND_CHAT_JOBS.discard)

    async def sse_gen() -> AsyncIterator[str]:
        try:
            while True:
                try:
                    evt = await asyncio.wait_for(local_queue.get(), timeout=15.0)
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
                    continue
                if evt.get("type") == "keepalive":
                    yield ": keepalive\n\n"
                    continue
                yield f"data: {json.dumps(evt, ensure_ascii=False)}\n\n"
                if evt.get("type") in ("done", "error", "cancelled"):
                    break
        except asyncio.CancelledError:
            return

    return StreamingResponse(
        sse_gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@chat_router.get("/projects/{project_id}/active-task")
async def get_project_active_task(
    project_id: str,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """查询项目当前正在运行或最近完成的后台对话任务快照（用于页面刷新自动恢复）。"""
    conn = get_db()
    try:
        _get_project_or_404(conn, project_id, current_user)
    finally:
        conn.close()
    state = await bridge_hub.get_project_task_state(project_id)
    return {"active_task": state}


@chat_router.get("/projects/{project_id}/tasks/{job_or_task_id}/stream")
async def attach_project_task_stream(
    project_id: str,
    job_or_task_id: str,
    current_user: Dict[str, Any] = Depends(require_member),
):
    """刷新/断线重连后重新挂载项目后台对话 SSE 流，补齐已生成片段并继续接收实时 delta。"""
    conn = get_db()
    try:
        _get_project_or_404(conn, project_id, current_user)
    finally:
        conn.close()

    state = await bridge_hub.get_project_task_state(project_id)
    if not state or (
        state.get("job_id") != job_or_task_id and state.get("task_id") != job_or_task_id
    ):
        raise HTTPException(status_code=404, detail="未找到可恢复的活动任务")

    job_id = str(state.get("job_id") or job_or_task_id)

    async def resume_sse_gen() -> AsyncIterator[str]:
        snapshot_evt = {
            "type": "resume_snapshot",
            "job_id": job_id,
            "task_id": state.get("task_id") or "",
            "status": state.get("status") or "running",
            "status_text": state.get("status_text") or "正在恢复任务...",
            "partial_text": state.get("partial_text") or "",
            "stage": state.get("stage") or "",
            "subflow_id": state.get("subflow_id") or "",
            "canvas_scope": state.get("canvas_scope") or "subflow",
        }
        yield f"data: {json.dumps(snapshot_evt, ensure_ascii=False)}\n\n"

        cur_status = str(state.get("status") or "")
        if cur_status == "done":
            yield f"data: {json.dumps({'type': 'done', 'job_id': job_id, 'task_id': state.get('task_id') or '', 'applied': bool(state.get('applied_summary')), 'applied_summary': state.get('applied_summary'), 'sync_manifest': state.get('sync_manifest'), 'before_snapshot_id': state.get('before_snapshot_id'), 'assistant_message_id': state.get('assistant_message_id') or ''}, ensure_ascii=False)}\n\n"
            return
        if cur_status == "error":
            yield f"data: {json.dumps({'type': 'error', 'job_id': job_id, 'task_id': state.get('task_id') or '', 'message': state.get('error_message') or '任务异常结束'}, ensure_ascii=False)}\n\n"
            return
        if cur_status == "cancelled":
            yield f"data: {json.dumps({'type': 'cancelled', 'job_id': job_id, 'task_id': state.get('task_id') or '', 'message': state.get('error_message') or '任务已取消'}, ensure_ascii=False)}\n\n"
            return

        async for evt in bridge_hub.subscribe_chat_events(job_id, timeout_seconds=330):
            if evt.get("type") == "keepalive":
                yield ": keepalive\n\n"
                continue
            yield f"data: {json.dumps(evt, ensure_ascii=False)}\n\n"
            if evt.get("type") in ("done", "error", "cancelled"):
                break

    return StreamingResponse(
        resume_sse_gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
