# -*- coding: utf-8 -*-
"""RPA 桥接网关、编译/反编译内核、故障切片与服务日志路由（Python 3.8 兼容）。"""

import hmac
import json
import time
from typing import Any, AsyncIterator, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket
from fastapi.responses import Response, StreamingResponse

from app.config import get_rpa_bridge_token
from app.database import get_db
from app.rpa.agy_parser import export_flow_ir_json_schema
from app.rpa.client_agent_hub import build_client_agent_package_zip, client_agent_hub
from app.rpa.debug_slicer import slice_debug_context
from app.rpa.flow_builder import HardcodeBlockedError, compile_flow_ir
from app.rpa.flow_decompiler import decompile_flow_copy
from app.rpa.kb_engine import search_kb_assets
from app.rpa.redis_bridge import bridge_hub
from app.rpa.routers.common import _is_agy_only_model, _load_kb_assets
from app.rpa.schemas import (
    BridgeTestStreamRequest,
    ClientAgentRpcRequest,
    ClipboardQueueRequest,
    CompileRequest,
    DecompileRequest,
    SliceDebugRequest,
)
from app.rpa.service_log import clear_service_logs, log_service_event, query_service_logs
from app.utils.security import require_member

bridge_router = APIRouter()
ws_alias_router = APIRouter(tags=["RPA-Bridge-Alias"])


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


@bridge_router.websocket("/ws/bridge")
async def rpa_bridge_ws(websocket: WebSocket) -> None:
    """随身笔记本 agy_bridge.py 主反向 WebSocket 端点。"""
    await _handle_bridge_ws(websocket)


@ws_alias_router.websocket("/ws/rpa-bridge")
async def rpa_bridge_ws_alias(websocket: WebSocket) -> None:
    """兼容开发手册第 4.3 节路径的反向 WebSocket 别名端点。"""
    await _handle_bridge_ws(websocket)


@bridge_router.websocket("/ws/client-agent")
async def rpa_client_agent_ws(websocket: WebSocket) -> None:
    """M2 客户机免安装绿色代理反向 WebSocket 端点。"""
    expected = get_rpa_bridge_token()
    if not expected:
        await websocket.close(code=4003, reason="Server RPA_BRIDGE_TOKEN is not configured")
        return

    provided = _extract_ws_bearer_token(websocket)
    if not provided or not hmac.compare_digest(provided, expected):
        await websocket.close(code=4001, reason="Invalid client agent token")
        return

    await websocket.accept()
    meta = {
        "agent_id": (websocket.query_params.get("agent_id") or "").strip(),
        "hostname": (websocket.query_params.get("hostname") or "").strip(),
        "os_user": (websocket.query_params.get("os_user") or "").strip(),
        "isrpa_dir": (websocket.query_params.get("isrpa_dir") or "").strip(),
        "python_version": (websocket.query_params.get("python_version") or "").strip(),
    }
    await client_agent_hub.handle_agent_websocket(websocket, agent_meta=meta)


@bridge_router.get("/client-agents")
async def list_rpa_client_agents(
    _: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """查询当前在线的目标客户机绿色代理列表。"""
    agents = await client_agent_hub.list_agents()
    return {"agents": agents}


@bridge_router.get("/client-agents/download-package")
async def download_client_agent_package(
    request: Request,
    _: Dict[str, Any] = Depends(require_member),
) -> Response:
    """打包可直接在客户机解压双击启动的免安装绿色代理压缩包 (.zip)。"""
    token = get_rpa_bridge_token()
    if not token:
        raise HTTPException(status_code=503, detail="服务端未配置 RPA_BRIDGE_TOKEN")
    proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "https").lower()
    ws_scheme = "wss" if proto == "https" else "ws"
    host = (request.headers.get("host") or request.url.netloc or "www.dacsmy.online:8443").strip()
    server_ws_url = f"{ws_scheme}://{host}/api/rpa/ws/client-agent"
    zip_bytes = build_client_agent_package_zip(server_ws_url=server_ws_url, token=token)
    return Response(
        content=zip_bytes,
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="DCM_ClientAgent.zip"'},
    )


@bridge_router.post("/client-agents/{agent_id}/rpc")
async def invoke_client_agent_rpc(
    agent_id: str,
    req: ClientAgentRpcRequest,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """向指定在线客户机代理发起一次受控 RPC 操作。"""
    t0 = time.monotonic()
    try:
        res = await client_agent_hub.call_agent(
            agent_id=agent_id,
            action=req.action,
            params=req.params,
            timeout=req.timeout_seconds,
        )
        log_service_event(
            service="client_agent_rpc",
            action=req.action,
            status="ok" if res.get("ok", True) else "warn",
            duration_ms=(time.monotonic() - t0) * 1000.0,
            detail={"agent_id": agent_id},
            user_id=str(current_user.get("id") or ""),
        )
        return {"ok": bool(res.get("ok", True)), "agent_id": agent_id, "result": res}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except TimeoutError as exc:
        raise HTTPException(status_code=504, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@bridge_router.get("/bridge/status")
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


@bridge_router.post("/bridge/clipboard-queue")
async def push_bridge_clipboard_queue(
    req: ClipboardQueueRequest,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """通过在线 agy_bridge 将[模块名, 模块代码]注入本地 Windows 顺序剪贴板。"""
    delivered = await bridge_hub.push_clipboard_queue(req.items, req.timeout_seconds)
    log_service_event(
        service="bridge_ws",
        action="clipboard_queue",
        status="ok" if delivered else "warn",
        detail={"count": len(req.items), "delivered": delivered},
        user_id=str(current_user.get("id") or ""),
    )
    return {"ok": True, "via_bridge": delivered}


@bridge_router.post("/tasks/{task_id}/cancel")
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
    log_service_event(
        service="rpa_api",
        action="cancel_task",
        status="ok",
        task_id=task_id,
        user_id=str(current_user.get("id") or ""),
    )
    return res


@bridge_router.post("/compile")
async def compile_rpa_flow(
    req: CompileRequest,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """确定性编译 Flow IR 为艺赛旗 flow_copy JSON + 《人工补线清单》。"""
    t0 = time.monotonic()
    try:
        out = compile_flow_ir(
            ir_payload=req.flow_ir,
            pro_dir=req.pro_dir,
            selected_node_ids=req.selected_node_ids,
            strict_hardcode=req.strict_hardcode,
        )
        log_service_event(
            service="compiler",
            action="compile",
            status="ok",
            duration_ms=(time.monotonic() - t0) * 1000.0,
            detail={"compiled_nodes": (out.get("stats") or {}).get("compiled_nodes", 0)},
            user_id=str(current_user.get("id") or ""),
        )
        return out
    except HardcodeBlockedError as exc:
        log_service_event(
            service="compiler",
            action="compile",
            status="warn",
            duration_ms=(time.monotonic() - t0) * 1000.0,
            detail={"blocked_warnings": len(exc.warnings)},
            user_id=str(current_user.get("id") or ""),
        )
        raise HTTPException(
            status_code=422,
            detail={
                "message": str(exc),
                "hardcode_warnings": exc.warnings,
            },
        )
    except ValueError as exc:
        log_service_event(
            service="compiler",
            action="compile",
            status="error",
            level="error",
            detail={"error": str(exc)},
            user_id=str(current_user.get("id") or ""),
        )
        raise HTTPException(status_code=400, detail=str(exc))


@bridge_router.post("/decompile")
async def decompile_rpa_flow(
    req: DecompileRequest,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """将艺赛旗 flow_copy JSON 反编译瘦身为精简 Flow IR 并返回硬编码告警。"""
    t0 = time.monotonic()
    try:
        out = decompile_flow_copy(req.flow_copy)
        log_service_event(
            service="compiler",
            action="decompile",
            status="ok",
            duration_ms=(time.monotonic() - t0) * 1000.0,
            detail={"node_count": (out.get("stats") or {}).get("node_count", 0)},
            user_id=str(current_user.get("id") or ""),
        )
        return out
    except ValueError as exc:
        log_service_event(
            service="compiler",
            action="decompile",
            status="error",
            level="error",
            detail={"error": str(exc)},
            user_id=str(current_user.get("id") or ""),
        )
        raise HTTPException(status_code=400, detail=str(exc))


@bridge_router.post("/slice-debug")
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


@bridge_router.post("/bridge/test-stream")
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


@bridge_router.get("/service-logs")
def list_rpa_service_logs(
    limit: int = 200,
    service: str = "",
    status: str = "",
    q: str = "",
    project_id: str = "",
    _: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """查询服务调用日志（默认保留 1 天自动删除旧日志）。"""
    return query_service_logs(
        limit=limit,
        service=service,
        status=status,
        q=q,
        project_id=project_id,
    )


@bridge_router.delete("/service-logs")
def purge_rpa_service_logs(
    expired_only: bool = False,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """清空服务日志或仅清理过期日志文件。"""
    res = clear_service_logs(expired_only=expired_only)
    log_service_event(
        service="rpa_api",
        action="clear_service_logs",
        status="ok",
        detail={"expired_only": expired_only, "removed_files": res.get("removed_files", 0)},
        user_id=str(current_user.get("id") or ""),
    )
    return res
