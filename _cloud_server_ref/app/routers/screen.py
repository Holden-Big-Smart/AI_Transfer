import asyncio
import base64
import hashlib
import hmac
import json
import secrets
import time
from datetime import datetime
from typing import Dict, List, Optional

import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

from app.config import BASE_DIR
from app.utils.security import get_optional_user

router = APIRouter(prefix="/api/screen", tags=["ScreenShare"])

REDIS_URL = "redis://127.0.0.1:6379/0"
TURN_SECRET_FILE = BASE_DIR / ".turn_secret"
TURN_DOMAIN = "dacsmy.online"
ROOM_TTL_SECONDS = 7200
TICKET_TTL_SECONDS = 180
HOST_RECONNECT_GRACE_SECONDS = 15

_redis_client: Optional[aioredis.Redis] = None
_pending_close_tasks: Dict[str, asyncio.Task] = {}


def get_redis() -> aioredis.Redis:
    global _redis_client
    if _redis_client is None:
        _redis_client = aioredis.from_url(
            REDIS_URL,
            decode_responses=True,
            health_check_interval=30,
            socket_keepalive=True,
        )
    return _redis_client


def _build_ice_servers(user_tag: str) -> List[dict]:
    # 优先本机 STUN + 国内可用 STUN，移除海外 Google STUN 避免跨境超时拖慢握手
    servers: List[dict] = [
        {"urls": [f"stun:{TURN_DOMAIN}:3478", "stun:stun.miwifi.com:3478"]},
    ]
    if TURN_SECRET_FILE.exists():
        secret = TURN_SECRET_FILE.read_text(encoding="utf-8").strip()
        if secret:
            expiry = int(time.time()) + 12 * 3600
            username = f"{expiry}:{user_tag}"
            digest = hmac.new(
                secret.encode("utf-8"),
                username.encode("utf-8"),
                hashlib.sha1,
            ).digest()
            credential = base64.b64encode(digest).decode("utf-8")
            servers.append(
                {
                    "urls": [
                        f"turn:{TURN_DOMAIN}:3478?transport=udp",
                        f"turn:{TURN_DOMAIN}:3478?transport=tcp",
                    ],
                    "username": username,
                    "credential": credential,
                }
            )
    return servers


class CreateRoomReq(BaseModel):
    allow_mode: str = "code"
    allowed_user_ids: List[str] = []
    quality_label: str = "1080p 清晰文档"


async def _destroy_room_and_notify(r: aioredis.Redis, room_id: str, reason: str) -> None:
    await r.delete(
        f"screen:room:{room_id}",
        f"screen:room:{room_id}:viewers",
        f"screen:room:{room_id}:host_epoch",
    )
    await r.srem("screen:rooms", room_id)
    await r.publish(
        f"screen:signal:{room_id}",
        json.dumps(
            {
                "target_client_id": None,
                "sender_client_id": "system",
                "payload": {"type": "room_closed", "reason": reason},
            },
            ensure_ascii=False,
        ),
    )


async def _delayed_room_cleanup(room_id: str, expected_epoch: str) -> None:
    try:
        await asyncio.sleep(HOST_RECONNECT_GRACE_SECONDS)
        r = get_redis()
        current_epoch = await r.get(f"screen:room:{room_id}:host_epoch")
        if current_epoch == expected_epoch:
            await _destroy_room_and_notify(r, room_id, "共享方连接超时断开，房间已结束")
    except asyncio.CancelledError:
        pass
    except Exception:
        pass
    finally:
        _pending_close_tasks.pop(room_id, None)


@router.get("/ice-config")
async def get_ice_config(current_user: dict = Depends(get_optional_user)):
    tag = current_user.get("username") or current_user.get("id") or "guest"
    return {"iceServers": _build_ice_servers(tag)}


@router.get("/rooms")
async def list_visible_rooms(current_user: dict = Depends(get_optional_user)):
    r = get_redis()
    role = current_user.get("role", "guest")
    user_id = current_user.get("id", "guest")

    if role == "guest":
        return []

    room_ids = await r.smembers("screen:rooms")
    visible = []
    for rid in room_ids:
        raw = await r.get(f"screen:room:{rid}")
        if not raw:
            await r.srem("screen:rooms", rid)
            continue
        try:
            room = json.loads(raw)
        except Exception:
            continue

        is_self = room.get("host_user_id") == user_id
        is_invited = user_id in (room.get("allowed_user_ids") or [])
        if is_self or is_invited:
            viewer_count = await r.hlen(f"screen:room:{rid}:viewers")
            visible.append(
                {
                    "roomId": room["room_id"],
                    "hostName": room.get("host_name", "未知用户"),
                    "hostUsername": room.get("host_username", ""),
                    "allowMode": room.get("allow_mode", "code"),
                    "qualityLabel": room.get("quality_label", ""),
                    "createdAt": room.get("created_at", ""),
                    "isSelfDevice": is_self,
                    "viewerCount": viewer_count,
                }
            )

    visible.sort(key=lambda x: x["createdAt"], reverse=True)
    return visible


@router.post("/rooms")
async def create_room(req: CreateRoomReq, current_user: dict = Depends(get_optional_user)):
    r = get_redis()
    role = current_user.get("role", "guest")
    user_id = current_user.get("id", "guest")
    display_name = current_user.get("name") or ("访客" if role == "guest" else "成员")
    username = current_user.get("username") or "guest"

    room_id = ""
    for _ in range(20):
        candidate = f"{secrets.randbelow(900000) + 100000}"
        if not await r.exists(f"screen:room:{candidate}"):
            room_id = candidate
            break
    if not room_id:
        raise HTTPException(status_code=503, detail="当前活跃房间过多，请稍后重试")

    allow_mode = "code" if role == "guest" else (req.allow_mode if req.allow_mode in {"code", "users"} else "code")
    allowed_ids = list({uid for uid in req.allowed_user_ids if uid})
    if role != "guest" and user_id not in allowed_ids:
        allowed_ids.append(user_id)

    client_id = f"host_{secrets.token_hex(6)}"
    ws_ticket = secrets.token_urlsafe(24)
    now_str = datetime.now().strftime("%H:%M:%S")

    room_meta = {
        "room_id": room_id,
        "host_client_id": client_id,
        "host_user_id": user_id,
        "host_name": display_name,
        "host_username": username,
        "host_role": role,
        "allow_mode": allow_mode,
        "allowed_user_ids": allowed_ids,
        "quality_label": req.quality_label,
        "created_at": now_str,
    }

    ticket_payload = {
        "room_id": room_id,
        "role": "host",
        "client_id": client_id,
        "user_id": user_id,
        "name": display_name,
        "username": username,
        "user_role": role,
    }

    await r.set(f"screen:room:{room_id}", json.dumps(room_meta, ensure_ascii=False), ex=ROOM_TTL_SECONDS)
    await r.sadd("screen:rooms", room_id)
    await r.set(f"screen:ticket:{ws_ticket}", json.dumps(ticket_payload, ensure_ascii=False), ex=TICKET_TTL_SECONDS)

    return {
        "roomId": room_id,
        "clientId": client_id,
        "wsTicket": ws_ticket,
        "allowMode": allow_mode,
        "qualityLabel": req.quality_label,
        "createdAt": now_str,
    }


@router.post("/rooms/{room_id}/host-reconnect")
async def reconnect_host_room(room_id: str, current_user: dict = Depends(get_optional_user)):
    """Host 信令 WebSocket 偶发闪断时申请新票据无缝续接原房间"""
    clean_id = room_id.strip()
    r = get_redis()
    raw = await r.get(f"screen:room:{clean_id}")
    if not raw:
        raise HTTPException(status_code=404, detail="房间已关闭或不存在")

    room = json.loads(raw)
    if room.get("host_user_id") != current_user.get("id"):
        raise HTTPException(status_code=403, detail="无权接管该房间信令")

    ws_ticket = secrets.token_urlsafe(24)
    ticket_payload = {
        "room_id": clean_id,
        "role": "host",
        "client_id": room["host_client_id"],
        "user_id": room["host_user_id"],
        "name": room.get("host_name", "成员"),
        "username": room.get("host_username", ""),
        "user_role": room.get("host_role", "user"),
    }
    await r.set(f"screen:ticket:{ws_ticket}", json.dumps(ticket_payload, ensure_ascii=False), ex=TICKET_TTL_SECONDS)
    return {"roomId": clean_id, "clientId": room["host_client_id"], "wsTicket": ws_ticket}


@router.post("/rooms/{room_id}/join")
async def join_room(room_id: str, current_user: dict = Depends(get_optional_user)):
    clean_id = room_id.strip()
    r = get_redis()
    raw = await r.get(f"screen:room:{clean_id}")
    if not raw:
        raise HTTPException(status_code=404, detail="房间不存在或共享已结束")

    room = json.loads(raw)
    role = current_user.get("role", "guest")
    user_id = current_user.get("id", "guest")
    display_name = current_user.get("name") or ("访客" if role == "guest" else "成员")
    username = current_user.get("username") or "guest"

    allow_mode = room.get("allow_mode", "code")
    is_same_account = (role != "guest") and (room.get("host_user_id") == user_id)
    is_invited = (role != "guest") and (user_id in (room.get("allowed_user_ids") or []))

    if allow_mode == "users" and not (is_same_account or is_invited):
        raise HTTPException(status_code=403, detail="该共享房间仅限指定成员或发起者本人设备观看")

    client_id = f"viewer_{secrets.token_hex(6)}"
    ws_ticket = secrets.token_urlsafe(24)

    ticket_payload = {
        "room_id": clean_id,
        "role": "viewer",
        "client_id": client_id,
        "user_id": user_id,
        "name": display_name,
        "username": username,
        "user_role": role,
    }
    await r.set(f"screen:ticket:{ws_ticket}", json.dumps(ticket_payload, ensure_ascii=False), ex=TICKET_TTL_SECONDS)

    return {
        "roomId": clean_id,
        "clientId": client_id,
        "wsTicket": ws_ticket,
        "hostClientId": room["host_client_id"],
        "hostName": room.get("host_name", "未知用户"),
        "hostUsername": room.get("host_username", ""),
        "qualityLabel": room.get("quality_label", ""),
    }


@router.delete("/rooms/{room_id}")
async def close_room(room_id: str, current_user: dict = Depends(get_optional_user)):
    clean_id = room_id.strip()
    r = get_redis()
    raw = await r.get(f"screen:room:{clean_id}")
    if not raw:
        return {"message": "房间已关闭"}

    room = json.loads(raw)
    if (current_user.get("role") or "").lower() not in ("admin", "sub_admin") and room.get("host_user_id") != current_user.get("id"):
        raise HTTPException(status_code=403, detail="无权关闭他人创建的共享房间")

    pending = _pending_close_tasks.pop(clean_id, None)
    if pending:
        pending.cancel()

    await _destroy_room_and_notify(r, clean_id, "共享方已停止共享")
    return {"message": "已关闭共享房间"}


@router.websocket("/ws/{room_id}")
async def screen_share_ws(
    websocket: WebSocket,
    room_id: str,
    ticket: str = Query(...),
):
    r = get_redis()
    ticket_key = f"screen:ticket:{ticket}"
    raw_ticket = await r.get(ticket_key)
    if not raw_ticket:
        await websocket.close(code=4001, reason="Invalid or expired ticket")
        return

    ticket_data = json.loads(raw_ticket)
    if ticket_data.get("room_id") != room_id:
        await websocket.close(code=4002, reason="Room mismatch")
        return

    await r.delete(ticket_key)
    await websocket.accept()

    role = ticket_data["role"]
    client_id = ticket_data["client_id"]
    channel = f"screen:signal:{room_id}"

    raw_room = await r.get(f"screen:room:{room_id}")
    if not raw_room:
        await websocket.send_json({"type": "room_closed", "reason": "房间不存在或已结束"})
        await websocket.close()
        return

    room_meta = json.loads(raw_room)
    host_client_id = room_meta["host_client_id"]
    explicit_stop = False
    host_epoch = ""

    if role == "host":
        # 取消可能正在倒计时的断线清理任务，并更新 Host 活跃纪元
        pending = _pending_close_tasks.pop(room_id, None)
        if pending:
            pending.cancel()
        host_epoch = secrets.token_hex(8)
        await r.set(f"screen:room:{room_id}:host_epoch", host_epoch, ex=ROOM_TTL_SECONDS)

    pubsub = r.pubsub()
    await pubsub.subscribe(channel)

    async def redis_listener():
        try:
            async for message in pubsub.listen():
                if message.get("type") != "message":
                    continue
                try:
                    envelope = json.loads(message["data"])
                except Exception:
                    continue
                target = envelope.get("target_client_id")
                sender = envelope.get("sender_client_id")
                if sender == client_id:
                    continue
                if target is None or target == client_id:
                    await websocket.send_json(envelope["payload"])
        except asyncio.CancelledError:
            pass
        except Exception:
            pass

    listener_task = asyncio.create_task(redis_listener())
    # 让出一次事件循环，确保 listener 协程已进入 listen 等待态，消除早期丢包竞态
    await asyncio.sleep(0)

    try:
        if role == "host":
            # Host 订阅就绪后，主动同步房间内已在等待的观看者（彻底消除先加房后订阅导致的失联）
            existing_viewers = await r.hgetall(f"screen:room:{room_id}:viewers")
            for raw_v in existing_viewers.values():
                try:
                    v_obj = json.loads(raw_v)
                    await websocket.send_json({"type": "viewer_joined", "viewer": v_obj})
                except Exception:
                    continue
        elif role == "viewer":
            viewer_info = {
                "clientId": client_id,
                "userId": ticket_data["user_id"],
                "name": ticket_data["name"],
                "username": ticket_data["username"],
                "role": ticket_data["user_role"],
                "joinedAt": datetime.now().strftime("%H:%M:%S"),
            }
            await r.hset(f"screen:room:{room_id}:viewers", client_id, json.dumps(viewer_info, ensure_ascii=False))
            await r.expire(f"screen:room:{room_id}:viewers", ROOM_TTL_SECONDS)

            await r.publish(
                channel,
                json.dumps(
                    {
                        "target_client_id": host_client_id,
                        "sender_client_id": client_id,
                        "payload": {"type": "viewer_joined", "viewer": viewer_info},
                    },
                    ensure_ascii=False,
                ),
            )

        while True:
            data = await websocket.receive_json()
            msg_type = data.get("type")

            if msg_type == "ping":
                await websocket.send_json({"type": "pong"})
                if role == "host":
                    await r.expire(f"screen:room:{room_id}", ROOM_TTL_SECONDS)
                    await r.expire(f"screen:room:{room_id}:host_epoch", ROOM_TTL_SECONDS)
                continue

            if msg_type in {"offer", "answer", "ice"}:
                target_id = data.get("targetClientId")
                if not target_id:
                    continue
                payload = {
                    "type": msg_type,
                    "fromClientId": client_id,
                    "sdp": data.get("sdp"),
                    "candidate": data.get("candidate"),
                }
                await r.publish(
                    channel,
                    json.dumps(
                        {
                            "target_client_id": target_id,
                            "sender_client_id": client_id,
                            "payload": payload,
                        },
                        ensure_ascii=False,
                    ),
                )
            elif msg_type == "request_offer" and role == "viewer":
                # Viewer 未收到 Offer 或需要重协商时主动触发 Host 重建连接
                raw_v = await r.hget(f"screen:room:{room_id}:viewers", client_id)
                v_info = json.loads(raw_v) if raw_v else {
                    "clientId": client_id,
                    "userId": ticket_data["user_id"],
                    "name": ticket_data["name"],
                    "username": ticket_data["username"],
                    "role": ticket_data["user_role"],
                    "joinedAt": datetime.now().strftime("%H:%M:%S"),
                }
                await r.publish(
                    channel,
                    json.dumps(
                        {
                            "target_client_id": host_client_id,
                            "sender_client_id": client_id,
                            "payload": {"type": "request_offer", "viewer": v_info},
                        },
                        ensure_ascii=False,
                    ),
                )
            elif msg_type == "control_state" and role == "host":
                # 方案 A：Host 向指定或全体观看端同步远程控制权限状态
                target_id = data.get("targetClientId")
                await r.publish(
                    channel,
                    json.dumps(
                        {
                            "target_client_id": target_id,
                            "sender_client_id": client_id,
                            "payload": {
                                "type": "control_state",
                                "enabled": bool(data.get("enabled")),
                                "agentConnected": bool(data.get("agentConnected")),
                            },
                        },
                        ensure_ascii=False,
                    ),
                )
            elif msg_type == "host_paused" and role == "host":
                await r.publish(
                    channel,
                    json.dumps(
                        {
                            "target_client_id": None,
                            "sender_client_id": client_id,
                            "payload": {"type": "host_paused", "paused": bool(data.get("paused"))},
                        },
                        ensure_ascii=False,
                    ),
                )
            elif msg_type == "kick" and role == "host":
                target_id = data.get("targetClientId")
                if target_id:
                    await r.hdel(f"screen:room:{room_id}:viewers", target_id)
                    await r.publish(
                        channel,
                        json.dumps(
                            {
                                "target_client_id": target_id,
                                "sender_client_id": client_id,
                                "payload": {"type": "kicked", "reason": "共享方已将您移出观看房间"},
                            },
                            ensure_ascii=False,
                        ),
                    )
            elif msg_type == "stop_share" and role == "host":
                explicit_stop = True
                break

    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        listener_task.cancel()
        try:
            await pubsub.unsubscribe(channel)
            await pubsub.close()
        except Exception:
            pass

        if role == "host":
            if explicit_stop:
                await _destroy_room_and_notify(r, room_id, "共享方已结束投屏")
            else:
                # 异常断线给予 15 秒宽限期，若 Host 自动重连成功则房间不中断
                prev = _pending_close_tasks.pop(room_id, None)
                if prev:
                    prev.cancel()
                _pending_close_tasks[room_id] = asyncio.create_task(
                    _delayed_room_cleanup(room_id, host_epoch)
                )
        else:
            await r.hdel(f"screen:room:{room_id}:viewers", client_id)
            await r.publish(
                channel,
                json.dumps(
                    {
                        "target_client_id": host_client_id,
                        "sender_client_id": client_id,
                        "payload": {"type": "viewer_left", "clientId": client_id},
                    },
                    ensure_ascii=False,
                ),
            )
