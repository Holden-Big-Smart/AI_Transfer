# -*- coding: utf-8 -*-
"""基于 Redis 的跨 Worker agy 反向桥接中转层（兼容 Uvicorn --workers 2 & Python 3.8）。

所有桥接在线状态、串行任务队列、流式事件与跨进程取消指令均通过 Redis 中转，
单进程内存仅保存当前 Worker 持有的活跃 WebSocket 句柄。
"""

import asyncio
import json
import os
import time
import uuid
from typing import Any, AsyncIterator, Callable, Dict, List, Optional

from app.config import REDIS_URL, get_rpa_fallback_llm_config
from app.rpa.agy_parser import AgyStreamAccumulator, extract_json_from_response
from app.rpa.service_log import log_service_event

RPA_BRIDGE_ACTIVE_KEY = "rpa:bridge:active"
RPA_BRIDGE_QUEUE_KEY = "rpa:bridge:queue"
RPA_BRIDGE_CONTROL_CHANNEL = "rpa:bridge:control"

BRIDGE_STATE_TTL_SECONDS = 45
TASK_META_TTL_SECONDS = 600
TASK_CANCEL_TTL_SECONDS = 300
PROJECT_TASK_TTL_SECONDS = 900


def _task_meta_key(task_id: str) -> str:
    return f"rpa:task:{task_id}:meta"


def _task_cancelled_key(task_id: str) -> str:
    return f"rpa:task:{task_id}:cancelled"


def _task_events_channel(task_id: str) -> str:
    return f"rpa:task:{task_id}:events"


def _project_active_task_key(project_id: str) -> str:
    return f"rpa:project:{project_id}:active_task"


def _project_chat_events_channel(task_id: str) -> str:
    return f"rpa:chat:{task_id}:events"


_default_redis_client: Any = None


def get_default_redis() -> Any:
    """延迟获取 redis.asyncio 客户端，便于无 Redis 依赖的本地单测注入假实现。"""
    global _default_redis_client
    if _default_redis_client is None:
        import redis.asyncio as aioredis

        _default_redis_client = aioredis.from_url(
            REDIS_URL,
            decode_responses=True,
            health_check_interval=30,
            socket_keepalive=True,
        )
    return _default_redis_client


class RedisBridgeHub:
    """跨 Uvicorn Worker 的 agy 桥接调度与流式事件中转中心。"""

    def __init__(self, redis_factory: Optional[Callable[[], Any]] = None) -> None:
        self._redis_factory = redis_factory or get_default_redis

    def _redis(self) -> Any:
        return self._redis_factory()

    async def get_status(self) -> Dict[str, Any]:
        """从 Redis 读取全局桥接状态与排队深度（任意 Worker 调用一致）。"""
        r = self._redis()
        raw_active = await r.get(RPA_BRIDGE_ACTIVE_KEY)
        queue_length = int(await r.llen(RPA_BRIDGE_QUEUE_KEY) or 0)
        fallback_cfg = get_rpa_fallback_llm_config()
        fallback_configured = bool(
            fallback_cfg.get("base_url") and fallback_cfg.get("api_key")
        )

        if not raw_active:
            return {
                "online": False,
                "busy": False,
                "queue_length": queue_length,
                "bridge": None,
                "available_models": [],
                "quota": [],
                "quota_updated_at": 0,
                "fallback_configured": fallback_configured,
                "fallback_model": fallback_cfg.get("model", ""),
            }

        try:
            active_info = json.loads(raw_active)
        except Exception:
            active_info = {}

        return {
            "online": True,
            "busy": bool(active_info.get("busy")),
            "current_task_id": active_info.get("current_task_id"),
            "queue_length": queue_length,
            "bridge": {
                "bridge_id": active_info.get("bridge_id"),
                "hostname": active_info.get("hostname", ""),
                "agy_version": active_info.get("agy_version", ""),
                "worker_pid": active_info.get("worker_pid"),
                "connected_at": active_info.get("connected_at"),
                "last_seen": active_info.get("last_seen"),
            },
            "available_models": active_info.get("available_models") or [],
            "quota": active_info.get("quota") or [],
            "quota_updated_at": int(active_info.get("quota_updated_at") or 0),
            "fallback_configured": fallback_configured,
            "fallback_model": fallback_cfg.get("model", ""),
        }

    async def request_meta_refresh(self) -> None:
        """通过 Redis 控制通道请求在线桥接节点刷新模型列表与实时额度。"""
        r = self._redis()
        await r.publish(
            RPA_BRIDGE_CONTROL_CHANNEL,
            json.dumps({"type": "refresh_meta"}),
        )

    async def push_clipboard_queue(
        self,
        items: List[str],
        timeout_seconds: int = 180,
    ) -> bool:
        """向在线的本机 agy_bridge 下发顺序剪贴板队列（第1次 Ctrl+V 贴名称，第2次 Ctrl+V 自动贴代码）。"""
        clean_items = [str(x) for x in (items or []) if x is not None and str(x) != ""]
        if not clean_items:
            return False
        status = await self.get_status()
        if not status.get("online"):
            return False
        r = self._redis()
        await r.publish(
            RPA_BRIDGE_CONTROL_CHANNEL,
            json.dumps(
                {
                    "type": "clipboard_queue",
                    "items": clean_items,
                    "timeout_seconds": int(timeout_seconds),
                },
                ensure_ascii=False,
            ),
        )
        return True

    async def set_project_task_state(
        self,
        project_id: str,
        state: Dict[str, Any],
        ttl: int = PROJECT_TASK_TTL_SECONDS,
    ) -> None:
        r = self._redis()
        await r.set(
            _project_active_task_key(project_id),
            json.dumps(state, ensure_ascii=False),
            ex=ttl,
        )

    async def get_project_task_state(self, project_id: str) -> Optional[Dict[str, Any]]:
        r = self._redis()
        raw = await r.get(_project_active_task_key(project_id))
        if not raw:
            return None
        try:
            obj = json.loads(raw)
            return obj if isinstance(obj, dict) else None
        except Exception:
            return None

    async def publish_chat_event(self, task_id: str, event: Dict[str, Any]) -> None:
        r = self._redis()
        await r.publish(
            _project_chat_events_channel(task_id),
            json.dumps(event, ensure_ascii=False),
        )

    async def subscribe_chat_events(
        self,
        task_id: str,
        timeout_seconds: int = 330,
    ) -> AsyncIterator[Dict[str, Any]]:
        """订阅项目后台对话任务通道（用于刷新页面/断线重连后恢复流式输出，断开不会取消任务）。"""
        r = self._redis()
        channel = _project_chat_events_channel(task_id)
        pubsub = r.pubsub()
        await pubsub.subscribe(channel)
        await asyncio.sleep(0)
        try:
            deadline = time.monotonic() + float(timeout_seconds)
            last_emit = time.monotonic()
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    yield {"type": "error", "task_id": task_id, "message": "恢复流式订阅超时"}
                    break
                since_last = time.monotonic() - last_emit
                wait_slice = min(max(0.2, 15.0 - since_last), remaining)
                msg = await pubsub.get_message(ignore_subscribe_messages=False, timeout=wait_slice)
                if msg is None:
                    if time.monotonic() - last_emit >= 15.0:
                        last_emit = time.monotonic()
                        yield {"type": "keepalive", "task_id": task_id}
                    continue
                if msg.get("type") != "message":
                    continue
                try:
                    evt = json.loads(msg["data"])
                except Exception:
                    continue
                last_emit = time.monotonic()
                yield evt
                if evt.get("type") in ("done", "error", "cancelled"):
                    break
        finally:
            try:
                await pubsub.unsubscribe(channel)
                await pubsub.close()
            except Exception:
                pass

    async def _set_active_state(
        self,
        r: Any,
        state: Dict[str, Any],
    ) -> None:
        state["last_seen"] = int(time.time())
        await r.set(
            RPA_BRIDGE_ACTIVE_KEY,
            json.dumps(state, ensure_ascii=False),
            ex=BRIDGE_STATE_TTL_SECONDS,
        )

    async def _clear_active_if_owner(self, r: Any, bridge_id: str) -> None:
        """仅当 Redis 中的活跃记录仍属于当前 bridge_id 时才删除，防止旧连接误删新连接。"""
        raw = await r.get(RPA_BRIDGE_ACTIVE_KEY)
        if not raw:
            return
        try:
            obj = json.loads(raw)
        except Exception:
            return
        if obj.get("bridge_id") == bridge_id:
            await r.delete(RPA_BRIDGE_ACTIVE_KEY)

    async def handle_bridge_websocket(
        self,
        websocket: Any,
        bridge_meta: Optional[Dict[str, Any]] = None,
    ) -> None:
        """管理随身笔记本 agy_bridge.py 的反向 WebSocket 长连接与 Redis 任务分发。"""
        r = self._redis()
        meta = bridge_meta or {}
        bridge_id = f"br_{uuid.uuid4().hex[:10]}"
        now_ts = int(time.time())

        active_state: Dict[str, Any] = {
            "bridge_id": bridge_id,
            "worker_pid": os.getpid(),
            "hostname": str(meta.get("hostname") or ""),
            "agy_version": str(meta.get("agy_version") or ""),
            "connected_at": now_ts,
            "last_seen": now_ts,
            "busy": False,
            "current_task_id": None,
            "available_models": [],
            "quota": [],
            "quota_updated_at": 0,
        }

        # 通知跨 Worker 可能残留的旧桥接下线，并写入新的活跃租约
        await r.publish(
            RPA_BRIDGE_CONTROL_CHANNEL,
            json.dumps({"type": "kick_old_bridge", "new_bridge_id": bridge_id}),
        )
        await self._set_active_state(r, active_state)
        log_service_event(
            service="bridge_ws",
            action="connect",
            status="ok",
            detail={
                "bridge_id": bridge_id,
                "hostname": active_state["hostname"],
                "agy_version": active_state["agy_version"],
            },
        )

        pubsub = r.pubsub()
        await pubsub.subscribe(RPA_BRIDGE_CONTROL_CHANNEL)
        await asyncio.sleep(0)

        state_lock = asyncio.Lock()
        current_task: Dict[str, Any] = {
            "task_id": None,
            "acc": None,
            "terminal_sent": False,
        }
        closed_flag = {"closed": False}

        async def _update_task_meta(task_id: str, patch: Dict[str, Any]) -> None:
            key = _task_meta_key(task_id)
            raw_m = await r.get(key)
            base: Dict[str, Any] = {}
            if raw_m:
                try:
                    base = json.loads(raw_m)
                except Exception:
                    base = {}
            base.update(patch)
            await r.set(key, json.dumps(base, ensure_ascii=False), ex=TASK_META_TTL_SECONDS)

        async def _dispatch_next_if_idle() -> None:
            async with state_lock:
                if closed_flag["closed"] or current_task["task_id"] is not None:
                    return
                while True:
                    raw_item = await r.lpop(RPA_BRIDGE_QUEUE_KEY)
                    if not raw_item:
                        return
                    try:
                        task_payload = json.loads(raw_item)
                    except Exception:
                        continue
                    tid = str(task_payload.get("task_id") or "")
                    if not tid:
                        continue

                    if await r.get(_task_cancelled_key(tid)):
                        await _update_task_meta(tid, {"status": "cancelled"})
                        await r.publish(
                            _task_events_channel(tid),
                            json.dumps(
                                {"type": "cancelled", "task_id": tid, "message": "任务在排队期间已取消"},
                                ensure_ascii=False,
                            ),
                        )
                        continue

                    current_task["task_id"] = tid
                    current_task["acc"] = AgyStreamAccumulator()
                    current_task["terminal_sent"] = False
                    active_state["busy"] = True
                    active_state["current_task_id"] = tid
                    await self._set_active_state(r, active_state)
                    await _update_task_meta(tid, {"status": "running", "bridge_id": bridge_id})
                    await r.publish(
                        _task_events_channel(tid),
                        json.dumps({"type": "started", "task_id": tid}, ensure_ascii=False),
                    )
                    await websocket.send_json({"type": "run_task", **task_payload})
                    return

        async def _finish_current_task(tid: str, final_status: str) -> None:
            async with state_lock:
                if current_task["task_id"] != tid:
                    return
                current_task["task_id"] = None
                current_task["acc"] = None
                current_task["terminal_sent"] = False
                active_state["busy"] = False
                active_state["current_task_id"] = None
                await self._set_active_state(r, active_state)
            await _update_task_meta(tid, {"status": final_status})
            await _dispatch_next_if_idle()

        async def control_listener() -> None:
            try:
                async for message in pubsub.listen():
                    if message.get("type") != "message":
                        continue
                    try:
                        cmd = json.loads(message["data"])
                    except Exception:
                        continue
                    ctype = cmd.get("type")
                    if ctype == "kick_old_bridge":
                        if cmd.get("new_bridge_id") != bridge_id:
                            closed_flag["closed"] = True
                            try:
                                await websocket.close(code=4009, reason="Replaced by newer bridge connection")
                            except Exception:
                                pass
                            return
                    elif ctype == "wakeup":
                        await _dispatch_next_if_idle()
                    elif ctype == "refresh_meta":
                        try:
                            await websocket.send_json({"type": "refresh_meta"})
                        except Exception:
                            pass
                    elif ctype == "clipboard_queue":
                        try:
                            await websocket.send_json(
                                {
                                    "type": "clipboard_queue",
                                    "items": cmd.get("items") or [],
                                    "timeout_seconds": int(cmd.get("timeout_seconds") or 180),
                                }
                            )
                        except Exception:
                            pass
                    elif ctype == "cancel_task":
                        target_tid = str(cmd.get("task_id") or "")
                        if target_tid and target_tid == current_task["task_id"]:
                            try:
                                await websocket.send_json({"type": "cancel_task", "task_id": target_tid})
                            except Exception:
                                pass
            except asyncio.CancelledError:
                pass
            except Exception:
                pass

        ctrl_task = asyncio.create_task(control_listener())
        # 启动后立即检查队列，消化断线重连瞬间已排入的任务
        await _dispatch_next_if_idle()

        try:
            while not closed_flag["closed"]:
                msg = await websocket.receive_json()
                mtype = str(msg.get("type") or "")

                if mtype == "heartbeat":
                    if msg.get("hostname"):
                        active_state["hostname"] = str(msg.get("hostname"))
                    if msg.get("agy_version"):
                        active_state["agy_version"] = str(msg.get("agy_version"))
                    if isinstance(msg.get("available_models"), list) and len(msg["available_models"]) > 0:
                        active_state["available_models"] = msg["available_models"]
                    if isinstance(msg.get("quota"), list):
                        active_state["quota"] = msg["quota"]
                    if msg.get("quota_updated_at"):
                        try:
                            active_state["quota_updated_at"] = int(msg["quota_updated_at"])
                        except Exception:
                            pass
                    await self._set_active_state(r, active_state)
                    await websocket.send_json({"type": "pong", "ts": int(time.time())})
                    continue

                if mtype == "service_log":
                    entry = msg.get("entry") if isinstance(msg.get("entry"), dict) else {}
                    log_service_event(
                        service=str(entry.get("service") or "agy_bridge"),
                        action=str(entry.get("action") or "bridge_event"),
                        status=str(entry.get("status") or "ok"),
                        level=str(entry.get("level") or "info"),
                        duration_ms=entry.get("duration_ms"),
                        detail=entry.get("detail"),
                        task_id=str(entry.get("task_id") or ""),
                    )
                    continue

                if mtype == "agy_line":
                    tid = str(msg.get("task_id") or current_task["task_id"] or "")
                    line = str(msg.get("line") or "")
                    if not tid or tid != current_task["task_id"] or current_task["acc"] is None:
                        continue
                    acc: AgyStreamAccumulator = current_task["acc"]
                    events = acc.feed_line(line, task_id=tid)
                    for evt in events:
                        if evt.get("conversation_id"):
                            await _update_task_meta(tid, {"conversation_id": evt["conversation_id"]})
                        if evt.get("type") in ("done", "error"):
                            current_task["terminal_sent"] = True
                        await r.publish(_task_events_channel(tid), json.dumps(evt, ensure_ascii=False))
                    continue

                if mtype == "task_done":
                    tid = str(msg.get("task_id") or current_task["task_id"] or "")
                    if not tid or tid != current_task["task_id"]:
                        continue
                    acc_done: Optional[AgyStreamAccumulator] = current_task["acc"]
                    if not current_task["terminal_sent"]:
                        resp_text = (
                            (acc_done.final_response if acc_done else "")
                            or ("".join(acc_done.text_chunks) if acc_done else "")
                            or str(msg.get("response") or "")
                        )
                        conv_id = acc_done.conversation_id if acc_done else ""
                        payload = {
                            "type": "done",
                            "task_id": tid,
                            "conversation_id": conv_id,
                            "status": "SUCCESS",
                            "response": resp_text,
                            "flow_ir": extract_json_from_response(resp_text),
                            "usage": acc_done.usage if acc_done else {},
                        }
                        await r.publish(_task_events_channel(tid), json.dumps(payload, ensure_ascii=False))
                    await _finish_current_task(tid, "done")
                    continue

                if mtype == "task_cancelled":
                    tid = str(msg.get("task_id") or current_task["task_id"] or "")
                    if not tid or tid != current_task["task_id"]:
                        continue
                    if not current_task["terminal_sent"]:
                        await r.publish(
                            _task_events_channel(tid),
                            json.dumps(
                                {
                                    "type": "cancelled",
                                    "task_id": tid,
                                    "message": str(msg.get("message") or "任务已中止"),
                                },
                                ensure_ascii=False,
                            ),
                        )
                    await _finish_current_task(tid, "cancelled")
                    continue

                if mtype == "task_error":
                    tid = str(msg.get("task_id") or current_task["task_id"] or "")
                    if not tid or tid != current_task["task_id"]:
                        continue
                    if not current_task["terminal_sent"]:
                        await r.publish(
                            _task_events_channel(tid),
                            json.dumps(
                                {
                                    "type": "error",
                                    "task_id": tid,
                                    "message": str(msg.get("message") or "agy 执行异常"),
                                },
                                ensure_ascii=False,
                            ),
                        )
                    await _finish_current_task(tid, "error")
                    continue

        except Exception:
            pass
        finally:
            closed_flag["closed"] = True
            ctrl_task.cancel()
            try:
                await pubsub.unsubscribe(RPA_BRIDGE_CONTROL_CHANNEL)
                await pubsub.close()
            except Exception:
                pass

            dangling_tid = current_task["task_id"]
            if dangling_tid and not current_task["terminal_sent"]:
                try:
                    await _update_task_meta(dangling_tid, {"status": "error"})
                    await r.publish(
                        _task_events_channel(dangling_tid),
                        json.dumps(
                            {
                                "type": "error",
                                "task_id": dangling_tid,
                                "offline": True,
                                "message": "agy 桥接连接中断，本次推理已中止",
                            },
                            ensure_ascii=False,
                        ),
                    )
                except Exception:
                    pass

            try:
                await self._clear_active_if_owner(r, bridge_id)
            except Exception:
                pass
            log_service_event(
                service="bridge_ws",
                action="disconnect",
                status="warn" if dangling_tid else "ok",
                detail={"bridge_id": bridge_id, "dangling_task_id": dangling_tid or ""},
                task_id=str(dangling_tid or ""),
            )

    async def cancel_task(
        self,
        task_id: str,
        requester_user: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """跨 Worker 取消指定任务（排队中或执行中均有效）。"""
        r = self._redis()
        raw_meta = await r.get(_task_meta_key(task_id))
        if not raw_meta:
            return {"ok": False, "found": False, "message": "任务不存在或已过期"}

        try:
            meta = json.loads(raw_meta)
        except Exception:
            meta = {}

        if requester_user is not None:
            role = str(requester_user.get("role") or "").lower()
            if role not in ("admin", "sub_admin") and meta.get("user_id") != requester_user.get("id"):
                raise PermissionError("无权取消他人发起的 RPA 任务")

        await r.set(_task_cancelled_key(task_id), "1", ex=TASK_CANCEL_TTL_SECONDS)
        await r.publish(
            RPA_BRIDGE_CONTROL_CHANNEL,
            json.dumps({"type": "cancel_task", "task_id": task_id}),
        )

        # 若任务尚在排队中，立即向订阅该任务的 SSE 通道广播取消事件
        if meta.get("status") == "queued":
            meta["status"] = "cancelled"
            await r.set(_task_meta_key(task_id), json.dumps(meta, ensure_ascii=False), ex=TASK_META_TTL_SECONDS)
            await r.publish(
                _task_events_channel(task_id),
                json.dumps(
                    {"type": "cancelled", "task_id": task_id, "message": "任务已在排队队列中取消"},
                    ensure_ascii=False,
                ),
            )

        return {"ok": True, "found": True, "task_id": task_id, "status": "cancelling"}

    async def dispatch_and_stream(
        self,
        prompt: str,
        user_id: str,
        conversation_id: Optional[str] = None,
        json_schema: Optional[Dict[str, Any]] = None,
        timeout_seconds: int = 310,
        attachments: Optional[List[Dict[str, Any]]] = None,
        model: Optional[str] = None,
        cancel_on_disconnect: bool = True,
    ) -> AsyncIterator[Dict[str, Any]]:
        """任意 Worker 发起推理：先订阅事件通道再入队，流式产出标准化 SSE 事件。"""
        r = self._redis()
        raw_active = await r.get(RPA_BRIDGE_ACTIVE_KEY)
        if not raw_active:
            yield {
                "type": "error",
                "offline": True,
                "message": "随身笔记本 agy 桥接当前离线",
            }
            return

        task_id = f"rpa_task_{uuid.uuid4().hex[:12]}"
        meta = {
            "task_id": task_id,
            "user_id": user_id,
            "status": "queued",
            "created_at": int(time.time()),
        }
        await r.set(_task_meta_key(task_id), json.dumps(meta, ensure_ascii=False), ex=TASK_META_TTL_SECONDS)

        channel = _task_events_channel(task_id)
        pubsub = r.pubsub()
        await pubsub.subscribe(channel)
        await asyncio.sleep(0)

        reached_terminal = False
        try:
            clean_model = str(model).strip() if model is not None else ""
            task_payload = {
                "task_id": task_id,
                "prompt": prompt,
                "conversation_id": conversation_id,
                "json_schema": json_schema,
                "attachments": attachments or [],
                "model": clean_model or None,
            }
            queue_len = int(await r.rpush(RPA_BRIDGE_QUEUE_KEY, json.dumps(task_payload, ensure_ascii=False)) or 1)
            await r.publish(
                RPA_BRIDGE_CONTROL_CHANNEL,
                json.dumps({"type": "wakeup", "task_id": task_id}),
            )
            yield {
                "type": "queued",
                "task_id": task_id,
                "position": queue_len,
            }

            deadline = time.monotonic() + float(timeout_seconds)
            last_emit = time.monotonic()
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    yield {
                        "type": "error",
                        "task_id": task_id,
                        "message": f"agy 推理等待超时（>{timeout_seconds}s）",
                    }
                    break

                since_last = time.monotonic() - last_emit
                wait_slice = min(max(0.2, 15.0 - since_last), remaining)
                msg = await pubsub.get_message(ignore_subscribe_messages=False, timeout=wait_slice)
                if msg is None:
                    if time.monotonic() - last_emit >= 15.0:
                        last_emit = time.monotonic()
                        yield {"type": "keepalive", "task_id": task_id}
                    continue
                if msg.get("type") != "message":
                    continue
                try:
                    evt = json.loads(msg["data"])
                except Exception:
                    continue
                last_emit = time.monotonic()
                yield evt
                if evt.get("type") in ("done", "error", "cancelled"):
                    reached_terminal = True
                    break
        finally:
            try:
                await pubsub.unsubscribe(channel)
                await pubsub.close()
            except Exception:
                pass
            if not reached_terminal and cancel_on_disconnect:
                try:
                    await self.cancel_task(task_id)
                except Exception:
                    pass

    async def stream_openai_fallback(
        self,
        messages: List[Dict[str, Any]],
        temperature: float = 0.2,
        model: Optional[str] = None,
    ) -> AsyncIterator[Dict[str, Any]]:
        """当 agy 桥接离线或主动选择降级时，调用大陆直连 OpenAI 兼容接口流式返回。"""
        import httpx

        cfg = get_rpa_fallback_llm_config()
        base_url = (cfg.get("base_url") or "").rstrip("/")
        api_key = cfg.get("api_key") or ""
        override_model = str(model).strip() if model is not None else ""
        if override_model.lower() in ("default", "auto"):
            override_model = ""
        resolved_model = override_model or (cfg.get("model") or "qwen-plus")

        if not base_url or not api_key:
            yield {
                "type": "error",
                "offline": True,
                "message": "agy 桥接离线且未配置降级 OpenAI 兼容 API（RPA_FALLBACK_BASE_URL / RPA_FALLBACK_API_KEY）",
            }
            return

        endpoint = base_url if base_url.endswith("/chat/completions") else f"{base_url}/chat/completions"
        task_id = f"rpa_fb_{uuid.uuid4().hex[:10]}"
        yield {"type": "init", "task_id": task_id, "engine": "fallback", "model": resolved_model}

        chunks: List[str] = []
        try:
            async with httpx.AsyncClient(timeout=300.0) as client:
                async with client.stream(
                    "POST",
                    endpoint,
                    headers={
                        "Authorization": f"Bearer {api_key}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": resolved_model,
                        "messages": messages,
                        "temperature": temperature,
                        "stream": True,
                    },
                ) as resp:
                    if resp.status_code >= 400:
                        body = await resp.aread()
                        yield {
                            "type": "error",
                            "task_id": task_id,
                            "message": f"降级模型请求失败 (HTTP {resp.status_code}): {body.decode('utf-8', errors='replace')[:300]}",
                        }
                        return

                    async for line in resp.aiter_lines():
                        if not line or not line.startswith("data:"):
                            continue
                        data_part = line[5:].strip()
                        if data_part == "[DONE]":
                            break
                        try:
                            chunk_obj = json.loads(data_part)
                            choices = chunk_obj.get("choices") or []
                            if not choices:
                                continue
                            delta_obj = choices[0].get("delta") or {}
                            delta_txt = delta_obj.get("content") or ""
                            if delta_txt:
                                chunks.append(delta_txt)
                                yield {"type": "delta", "task_id": task_id, "content": delta_txt}
                        except Exception:
                            continue

            full_text = "".join(chunks)
            yield {
                "type": "done",
                "task_id": task_id,
                "engine": "fallback",
                "status": "SUCCESS",
                "response": full_text,
                "flow_ir": extract_json_from_response(full_text),
            }
        except Exception as exc:
            yield {
                "type": "error",
                "task_id": task_id,
                "message": f"降级模型调用异常: {exc}",
            }


bridge_hub = RedisBridgeHub()
