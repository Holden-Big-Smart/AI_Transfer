# -*- coding: utf-8 -*-
"""基于 Redis 的跨 Worker 客户机绿色代理网关中转层（兼容 Uvicorn --workers 2 & Python 3.8）。"""

import asyncio
import io
import json
import os
from pathlib import Path
import time
from typing import Any, Callable, Dict, List, Mapping, Optional
from urllib.parse import urlparse
import uuid
import zipfile

from app.rpa.redis_bridge import get_default_redis
from app.rpa.service_log import log_service_event

CLIENT_AGENTS_SET_KEY = "rpa:client_agents:ids"
AGENT_STATE_TTL_SECONDS = 45
ALLOWED_RPC_ACTIONS = {
    "env_probe",
    "screenshot",
    "inspect_windows",
    "studio_status",
    "open_studio",
    "sync_project",
    "run_project",
    "run_in_studio",
    "stop_run",
    "fetch_latest_studio_log",
    "collect_sit_evidence",
    "list_dir",
    "run_python",
}


def _agent_state_key(agent_id: str) -> str:
    return f"rpa:client_agent:{agent_id}:state"


def _agent_cmd_channel(agent_id: str) -> str:
    return f"rpa:client_agent:{agent_id}:cmd"


def _agent_rpc_result_channel(req_id: str) -> str:
    return f"rpa:client_agent:rpc:{req_id}:result"


def _safe_json_loads(raw: Any) -> Dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if not raw or not isinstance(raw, str):
        return {}
    try:
        obj = json.loads(raw)
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


class ClientAgentHub:
    """跨 Worker 客户机免安装绿色代理注册、心跳保活与 RPC 调度中枢。"""

    def __init__(self, redis_factory: Optional[Callable[[], Any]] = None) -> None:
        self._redis_factory = redis_factory or get_default_redis

    def _redis(self) -> Any:
        return self._redis_factory()

    async def handle_agent_websocket(
        self,
        websocket: Any,
        agent_meta: Optional[Dict[str, Any]] = None,
    ) -> None:
        """接管客户机代理 WebSocket 全双工连接（跨 Worker 唯一连接接管 + 心跳 + RPC 转发）。"""
        meta = agent_meta or {}
        agent_id = str(meta.get("agent_id") or meta.get("hostname") or "").strip()
        if not agent_id:
            agent_id = f"agent_{uuid.uuid4().hex[:8]}"
        connection_id = uuid.uuid4().hex
        now_ts = int(time.time())

        r = self._redis()
        state_obj: Dict[str, Any] = {
            "agent_id": agent_id,
            "connection_id": connection_id,
            "hostname": str(meta.get("hostname") or ""),
            "os_user": str(meta.get("os_user") or ""),
            "isrpa_dir": str(meta.get("isrpa_dir") or ""),
            "python_version": str(meta.get("python_version") or ""),
            "studio_running": bool(meta.get("studio_running", False)),
            "capabilities": list(meta.get("capabilities") or []),
            "worker_pid": os.getpid(),
            "connected_at": now_ts,
            "last_seen": now_ts,
        }

        # 通知可能存在于另一 Worker 上的同 agent_id 旧连接优雅让位
        cmd_channel = _agent_cmd_channel(agent_id)
        await r.publish(
            cmd_channel,
            json.dumps({"type": "replaced", "connection_id": connection_id}, ensure_ascii=False),
        )
        await r.sadd(CLIENT_AGENTS_SET_KEY, agent_id)
        await r.set(
            _agent_state_key(agent_id),
            json.dumps(state_obj, ensure_ascii=False),
            ex=AGENT_STATE_TTL_SECONDS,
        )

        pubsub = r.pubsub()
        await pubsub.subscribe(cmd_channel)
        await asyncio.sleep(0)

        log_service_event(
            service="client_agent_ws",
            action="connected",
            status="ok",
            detail={"agent_id": agent_id, "hostname": state_obj["hostname"], "isrpa_dir": state_obj["isrpa_dir"]},
        )

        stop_event = asyncio.Event()

        async def _ws_reader() -> None:
            try:
                while not stop_event.is_set():
                    raw_msg = await websocket.receive_text()
                    msg = _safe_json_loads(raw_msg)
                    if not msg:
                        continue
                    mtype = str(msg.get("type") or "")
                    if mtype in ("hello", "heartbeat"):
                        state_obj["last_seen"] = int(time.time())
                        if msg.get("hostname"):
                            state_obj["hostname"] = str(msg["hostname"])
                        if msg.get("os_user"):
                            state_obj["os_user"] = str(msg["os_user"])
                        if "isrpa_dir" in msg:
                            state_obj["isrpa_dir"] = str(msg.get("isrpa_dir") or "")
                        if msg.get("python_version"):
                            state_obj["python_version"] = str(msg["python_version"])
                        if "studio_running" in msg:
                            state_obj["studio_running"] = bool(msg.get("studio_running"))
                        if isinstance(msg.get("capabilities"), list):
                            state_obj["capabilities"] = list(msg["capabilities"])
                        await r.sadd(CLIENT_AGENTS_SET_KEY, agent_id)
                        await r.set(
                            _agent_state_key(agent_id),
                            json.dumps(state_obj, ensure_ascii=False),
                            ex=AGENT_STATE_TTL_SECONDS,
                        )
                    elif mtype == "rpc_result":
                        req_id = str(msg.get("req_id") or "").strip()
                        if req_id:
                            await r.publish(
                                _agent_rpc_result_channel(req_id),
                                json.dumps(
                                    {
                                        "req_id": req_id,
                                        "action": str(msg.get("action") or ""),
                                        "result": msg.get("result") if isinstance(msg.get("result"), dict) else {},
                                    },
                                    ensure_ascii=False,
                                ),
                            )
            except Exception:
                stop_event.set()

        async def _cmd_reader() -> None:
            try:
                while not stop_event.is_set():
                    message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.5)
                    if not message:
                        await asyncio.sleep(0.05)
                        continue
                    data = _safe_json_loads(message.get("data"))
                    if not data:
                        continue
                    dtype = str(data.get("type") or "")
                    if dtype == "replaced" and str(data.get("connection_id") or "") != connection_id:
                        try:
                            await websocket.close(code=4009, reason="Replaced by newer client agent connection")
                        except Exception:
                            pass
                        stop_event.set()
                        break
                    if dtype == "rpc_call":
                        await websocket.send_text(json.dumps(data, ensure_ascii=False))
            except Exception:
                stop_event.set()

        t_ws = asyncio.ensure_future(_ws_reader())
        t_cmd = asyncio.ensure_future(_cmd_reader())
        try:
            await asyncio.wait([t_ws, t_cmd], return_when=asyncio.FIRST_COMPLETED)
        finally:
            stop_event.set()
            for task in (t_ws, t_cmd):
                task.cancel()
                try:
                    await task
                except BaseException:
                    pass
            try:
                await pubsub.unsubscribe(cmd_channel)
                await pubsub.close()
            except Exception:
                pass
            # 仅当当前 Redis 中的 connection_id 仍归属本连接时才删除状态，避免误删新连接
            try:
                cur_raw = await r.get(_agent_state_key(agent_id))
                cur_obj = _safe_json_loads(cur_raw)
                if cur_obj.get("connection_id") == connection_id:
                    await r.delete(_agent_state_key(agent_id))
            except Exception:
                pass
            log_service_event(
                service="client_agent_ws",
                action="disconnected",
                status="warn",
                level="warn",
                detail={"agent_id": agent_id, "hostname": state_obj.get("hostname", "")},
            )

    async def get_agent(self, agent_id: str) -> Optional[Dict[str, Any]]:
        clean = (agent_id or "").strip()
        if not clean:
            return None
        r = self._redis()
        raw = await r.get(_agent_state_key(clean))
        if not raw:
            return None
        obj = _safe_json_loads(raw)
        if not obj:
            return None
        return {
            "agent_id": str(obj.get("agent_id") or clean),
            "hostname": str(obj.get("hostname") or ""),
            "os_user": str(obj.get("os_user") or ""),
            "isrpa_dir": str(obj.get("isrpa_dir") or ""),
            "python_version": str(obj.get("python_version") or ""),
            "studio_running": bool(obj.get("studio_running")),
            "capabilities": list(obj.get("capabilities") or []),
            "worker_pid": obj.get("worker_pid"),
            "connected_at": obj.get("connected_at"),
            "last_seen": obj.get("last_seen"),
            "online": True,
        }

    async def list_agents(self) -> List[Dict[str, Any]]:
        r = self._redis()
        members = await r.smembers(CLIENT_AGENTS_SET_KEY)
        online_list: List[Dict[str, Any]] = []
        for aid in sorted(str(x) for x in (members or [])):
            info = await self.get_agent(aid)
            if info:
                online_list.append(info)
            else:
                try:
                    await r.srem(CLIENT_AGENTS_SET_KEY, aid)
                except Exception:
                    pass
        online_list.sort(key=lambda item: int(item.get("last_seen") or 0), reverse=True)
        return online_list

    async def call_agent(
        self,
        agent_id: str,
        action: str,
        params: Optional[Dict[str, Any]] = None,
        timeout: int = 60,
    ) -> Dict[str, Any]:
        """跨 Worker 向指定在线客户机代理发送一次同步 RPC 调用并等待结果。"""
        act = (action or "").strip().lower()
        if act not in ALLOWED_RPC_ACTIONS:
            raise ValueError(f"不支持的客户机 RPC 动作: {action}")
        info = await self.get_agent(agent_id)
        if not info:
            raise RuntimeError(f"客户机代理 {agent_id} 当前未在线，请先在客户机启动绿色代理脚本")

        req_id = f"rpc_{uuid.uuid4().hex[:12]}"
        r = self._redis()
        res_channel = _agent_rpc_result_channel(req_id)
        pubsub = r.pubsub()
        await pubsub.subscribe(res_channel)
        await asyncio.sleep(0)

        try:
            await r.publish(
                _agent_cmd_channel(agent_id),
                json.dumps(
                    {
                        "type": "rpc_call",
                        "req_id": req_id,
                        "action": act,
                        "params": params if isinstance(params, dict) else {},
                    },
                    ensure_ascii=False,
                ),
            )
            deadline = time.monotonic() + max(5, min(int(timeout or 60), 330))
            while time.monotonic() < deadline:
                msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.5)
                if not msg:
                    await asyncio.sleep(0.05)
                    continue
                payload = _safe_json_loads(msg.get("data"))
                if payload and str(payload.get("req_id") or "") == req_id:
                    res_obj = payload.get("result")
                    return res_obj if isinstance(res_obj, dict) else {"ok": True, "data": res_obj}
            raise TimeoutError(f"等待客户机代理 {agent_id} 执行 {act} 超时（>{timeout}s）")
        finally:
            try:
                await pubsub.unsubscribe(res_channel)
                await pubsub.close()
            except Exception:
                pass


client_agent_hub = ClientAgentHub()


def _load_embedded_agent_source() -> str:
    asset_path = Path(__file__).resolve().parent / "assets" / "dcm_client_agent.py"
    if asset_path.exists():
        return asset_path.read_text(encoding="utf-8")
    fallback_path = Path(__file__).resolve().parents[3] / "tools" / "dcm_client_agent.py"
    if fallback_path.exists():
        return fallback_path.read_text(encoding="utf-8")
    raise FileNotFoundError("未找到 dcm_client_agent.py 资产文件")


def resolve_public_client_agent_ws_url(
    headers: Mapping[str, str],
    url_scheme: str = "https",
    url_netloc: str = "",
    origin_param: Optional[str] = None,
) -> str:
    """解析带公网端口的客户机代理 WebSocket 地址（兼容 Nginx `Host $host` 剥离 8443 端口场景）。"""
    env_url = (os.environ.get("RPA_PUBLIC_CLIENT_AGENT_WS_URL") or "").strip()
    if env_url:
        return env_url

    lower_hdrs = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
    proto_hdr = (lower_hdrs.get("x-forwarded-proto") or url_scheme or "https").lower()

    for raw_cand in (
        origin_param,
        lower_hdrs.get("origin"),
        lower_hdrs.get("referer"),
    ):
        cand = str(raw_cand or "").strip()
        if not cand or "://" not in cand:
            continue
        parsed = urlparse(cand)
        netloc = (parsed.netloc or "").strip()
        host_only = (parsed.hostname or "").strip().lower()
        if not netloc or not host_only or host_only in ("localhost", "127.0.0.1", "0.0.0.0"):
            continue
        ws_scheme = "wss" if parsed.scheme.lower() == "https" else "ws"
        if host_only in ("www.dacsmy.online", "dacsmy.online") and ":" not in netloc:
            netloc = f"{netloc}:8443"
        return f"{ws_scheme}://{netloc}/api/rpa/ws/client-agent"

    fallback_host = (
        lower_hdrs.get("x-forwarded-host")
        or lower_hdrs.get("host")
        or url_netloc
        or "www.dacsmy.online:8443"
    ).strip()
    host_only = fallback_host.split(":")[0].strip().lower()
    if host_only in ("www.dacsmy.online", "dacsmy.online") and ":" not in fallback_host:
        fallback_host = f"{fallback_host}:8443"
    ws_scheme = "wss" if proto_hdr == "https" else "ws"
    return f"{ws_scheme}://{fallback_host}/api/rpa/ws/client-agent"


def build_client_agent_package_zip(server_ws_url: str, token: str) -> bytes:
    """打包零安装客户机绿色代理 ZIP（含 pythons.exe 自动探测批处理与预填云端地址/Token）。"""
    agent_src = _load_embedded_agent_source()
    ws_clean = (server_ws_url or "wss://www.dacsmy.online:8443/api/rpa/ws/client-agent").strip()
    tok_clean = (token or "").strip()

    bat_lines = [
        "@echo off",
        "chcp 65001 >nul",
        "setlocal",
        "",
        'set "PY_BIN="',
        "for %%P in (",
        '    "D:\\Program Files (x86)\\ISRPA\\Python\\pythons.exe"',
        '    "C:\\Program Files (x86)\\ISRPA\\Python\\pythons.exe"',
        '    "D:\\Program Files\\ISRPA\\Python\\pythons.exe"',
        '    "C:\\Program Files\\ISRPA\\Python\\pythons.exe"',
        '    "D:\\ISRPA\\Python\\pythons.exe"',
        '    "C:\\ISRPA\\Python\\pythons.exe"',
        ") do (",
        "    if exist %%P (",
        '        set "PY_BIN=%%~P"',
        "        goto :found_py",
        "    )",
        ")",
        "where python >nul 2>nul",
        'if %ERRORLEVEL%==0 set "PY_BIN=python"',
        "",
        ":found_py",
        'if "%PY_BIN%"=="" (',
        "    echo [ERROR] 未找到艺赛旗 ISRPA\\Python\\pythons.exe 或系统 Python，请先确认艺赛旗客户端路径。",
        "    pause",
        "    exit /b 1",
        ")",
        'echo [DCM Client Agent] Python: "%PY_BIN%"',
        f'echo [DCM Client Agent] Server: {ws_clean}',
        f'"%PY_BIN%" -u "%~dp0dcm_client_agent.py" --server "{ws_clean}" --token "{tok_clean}" %*',
        "pause",
        "",
    ]
    bat_bytes = "\r\n".join(bat_lines).encode("utf-8")

    readme_txt = (
        "DCM 客户机免安装绿色代理使用说明\r\n"
        "====================================\r\n"
        "1. 本压缩包无需安装任何软件，直接解压到客户机任意目录。\r\n"
        "2. 双击运行「启动客户机代理.bat」即可自动调用艺赛旗自带的 ISRPA\\Python\\pythons.exe 接入云端工作台。\r\n"
        "3. 若艺赛旗安装在非常规目录，请在命令行附加参数：\r\n"
        "   --isrpa-dir \"E:\\Custom\\ISRPA\"\r\n"
        "4. 关闭命令行窗口即立即停止代理，不会在客户机注册后台服务或写入系统注册表。\r\n"
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("DCM_ClientAgent/dcm_client_agent.py", agent_src.encode("utf-8"))
        zf.writestr("DCM_ClientAgent/启动客户机代理.bat", bat_bytes)
        zf.writestr("DCM_ClientAgent/使用说明.txt", readme_txt.encode("utf-8"))
    return buf.getvalue()
