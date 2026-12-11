# -*- coding: utf-8 -*-
"""随身笔记本 agy CLI 反向 WebSocket 桥接进程。

功能：
1. 主动反向连接云端 wss://<domain>/api/rpa/ws/bridge（携带 Authorization: Bearer <token>），
   每 20 秒发送心跳，断线 5 秒自动重连。
2. 本地通过 asyncio.Lock() 串行拉起 agy.exe（使用 asyncio.create_subprocess_exec，不经过 Shell）。
3. 将 --json-schema 写入临时文件传参并在结束后清理；实时转发 stream-json NDJSON 行；
   收到 cancel_task 指令立即 proc.terminate()（超时后 proc.kill()）。

严格兼容 Python 3.8+。
"""

import argparse
import asyncio
import base64
import ctypes
from ctypes import wintypes
import inspect
import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlencode, urlparse, urlunparse

try:
    from service_logger import DailyServiceLogger  # type: ignore
except Exception:
    _TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
    if _TOOLS_DIR not in sys.path:
        sys.path.insert(0, _TOOLS_DIR)
    from service_logger import DailyServiceLogger  # type: ignore

DEFAULT_BRIDGE_URL = "wss://www.dacsmy.online:8443/api/rpa/ws/bridge"
DEFAULT_PRINT_TIMEOUT = "300s"
HEARTBEAT_INTERVAL_SEC = 20
RECONNECT_DELAY_SEC = 5


def _win_subprocess_kwargs() -> Dict[str, Any]:
    """Windows 下强制附加 CREATE_NO_WINDOW，彻底杜绝后台调用 agy.exe 闪过黑框。"""
    if sys.platform == "win32":
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)}
    return {}


_CLIPBOARD_LOCK = threading.Lock()


def set_windows_clipboard_text(text: str) -> bool:
    """使用 ctypes 原生 Win32 API 将 UTF-16 文本安全写入系统剪贴板（Python 3.8 64-bit 安全）。"""
    if sys.platform != "win32":
        return False
    kernel32 = ctypes.windll.kernel32
    user32 = ctypes.windll.user32

    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalUnlock.restype = wintypes.BOOL
    kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
    kernel32.GlobalFree.restype = ctypes.c_void_p

    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.EmptyClipboard.argtypes = []
    user32.EmptyClipboard.restype = wintypes.BOOL
    user32.SetClipboardData.argtypes = [wintypes.UINT, ctypes.c_void_p]
    user32.SetClipboardData.restype = ctypes.c_void_p
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = wintypes.BOOL

    raw = (text or "").encode("utf-16-le") + b"\x00\x00"
    with _CLIPBOARD_LOCK:
        opened = False
        for _ in range(12):
            if user32.OpenClipboard(None):
                opened = True
                break
            time.sleep(0.025)
        if not opened:
            return False
        hglobal = None
        try:
            user32.EmptyClipboard()
            hglobal = kernel32.GlobalAlloc(0x0002, len(raw))
            if not hglobal:
                return False
            ptr = kernel32.GlobalLock(hglobal)
            if not ptr:
                kernel32.GlobalFree(hglobal)
                return False
            ctypes.memmove(ptr, raw, len(raw))
            kernel32.GlobalUnlock(hglobal)
            res = user32.SetClipboardData(13, hglobal)
            if not res:
                kernel32.GlobalFree(hglobal)
                return False
            return True
        finally:
            user32.CloseClipboard()


def _default_ctrl_v_pressed() -> bool:
    """检测当前 Windows 前台是否同时按下了 Ctrl + V。"""
    if sys.platform != "win32":
        return False
    user32 = ctypes.windll.user32
    ctrl = user32.GetAsyncKeyState(0x11) & 0x8000
    v_key = user32.GetAsyncKeyState(0x56) & 0x8000
    return bool(ctrl and v_key)


class SequentialClipboardManager:
    """顺序剪贴板控制器：第 1 次 Ctrl+V 粘贴模块名，松手后自动切换为第 2 次 Ctrl+V 的代码内容。"""

    def __init__(
        self,
        writer: Optional[Callable[[str], bool]] = None,
        key_checker: Optional[Callable[[], bool]] = None,
        poll_interval: float = 0.02,
        advance_delay: float = 0.09,
        seed_history_delay: float = 0.22,
    ) -> None:
        self._lock = threading.Lock()
        self._generation = 0
        self._writer = writer or set_windows_clipboard_text
        self._key_checker = key_checker or _default_ctrl_v_pressed
        self._poll_interval = poll_interval
        self._advance_delay = advance_delay
        self._seed_history_delay = seed_history_delay

    def cancel(self) -> None:
        with self._lock:
            self._generation += 1

    def enqueue(self, items: List[str], timeout_sec: float = 180.0) -> bool:
        clean = [str(x) for x in (items or []) if x is not None and str(x) != ""]
        if not clean:
            return False

        with self._lock:
            self._generation += 1
            gen = self._generation

        if len(clean) == 1:
            return bool(self._writer(clean[0]))

        # 先写入代码再覆写名称：既确保 Windows Win+V 历史同时存有两项，又让第 1 次 Ctrl+V 默认贴出名称
        self._writer(clean[1])
        if self._seed_history_delay > 0:
            time.sleep(self._seed_history_delay)
        with self._lock:
            if self._generation != gen:
                return False
        ok_first = bool(self._writer(clean[0]))
        if not ok_first:
            return False

        t = threading.Thread(
            target=self._watch_pastes,
            args=(gen, clean[1:], float(timeout_sec)),
            daemon=True,
        )
        t.start()
        return True

    def _watch_pastes(self, gen: int, remaining: List[str], timeout_sec: float) -> None:
        deadline = time.monotonic() + max(5.0, timeout_sec)
        idx = 0
        saw_down = False
        down_at = 0.0
        was_down = bool(self._key_checker())

        while idx < len(remaining) and time.monotonic() < deadline:
            with self._lock:
                if self._generation != gen:
                    return
            pressed = bool(self._key_checker())
            if not was_down and pressed:
                saw_down = True
                down_at = time.monotonic()
            elif saw_down and (not pressed or (time.monotonic() - down_at) >= 0.16):
                saw_down = False
                if self._advance_delay > 0:
                    time.sleep(self._advance_delay)
                with self._lock:
                    if self._generation != gen:
                        return
                self._writer(remaining[idx])
                idx += 1
                # 防长按连跳：若此时键仍按着，等待其释放
                while idx < len(remaining) and self._key_checker() and time.monotonic() < deadline:
                    with self._lock:
                        if self._generation != gen:
                            return
                    time.sleep(self._poll_interval)
                pressed = bool(self._key_checker())
            was_down = pressed
            time.sleep(self._poll_interval)


def resolve_agy_binary(explicit_bin: Optional[str] = None) -> str:
    """解析本机 agy 可执行文件路径（支持 Windows 默认安装目录探测）。"""
    if explicit_bin and explicit_bin.strip():
        return explicit_bin.strip()
    env_bin = os.environ.get("AGY_BIN", "").strip()
    if env_bin:
        return env_bin
    for candidate in ("agy.exe", "agy"):
        found = shutil.which(candidate)
        if found:
            return found
    if sys.platform == "win32":
        win_candidates = [
            os.path.join(os.environ.get("LOCALAPPDATA", ""), "agy", "bin", "agy.exe"),
            os.path.join(os.environ.get("USERPROFILE", ""), "AppData", "Local", "agy", "bin", "agy.exe"),
            os.path.join(os.path.expanduser("~"), "AppData", "Local", "agy", "bin", "agy.exe"),
        ]
        for path in win_candidates:
            if path and os.path.isfile(path):
                return path
    return "agy.exe" if sys.platform == "win32" else "agy"


def _extract_ws_close_code(exc: BaseException) -> Optional[int]:
    code = getattr(exc, "code", None)
    if isinstance(code, int):
        return code
    rcvd = getattr(exc, "rcvd", None)
    rcvd_code = getattr(rcvd, "code", None)
    if isinstance(rcvd_code, int):
        return rcvd_code
    return None


def _is_replaced_close_error(exc: BaseException) -> bool:
    code = _extract_ws_close_code(exc)
    if code == 4009:
        return True
    msg = str(exc or "")
    return "4009" in msg and "Replaced by newer bridge connection" in msg


def _is_auth_close_error(exc: BaseException) -> bool:
    code = _extract_ws_close_code(exc)
    if code in (4001, 4003):
        return True
    msg = str(exc or "")
    return "4001" in msg or "Invalid bridge token" in msg or "4003" in msg


def build_agy_command(
    agy_bin: str,
    prompt: str,
    conversation_id: Optional[str] = None,
    schema_file_path: Optional[str] = None,
    print_timeout: str = DEFAULT_PRINT_TIMEOUT,
    model: Optional[str] = None,
) -> List[str]:
    """构造安全的 agy CLI 参数列表（严禁开启 --dangerously-skip-permissions）。"""
    cmd: List[str] = [
        agy_bin,
        "-p",
        prompt,
        "--output-format",
        "stream-json",
        "--sandbox",
        "--print-timeout",
        print_timeout or DEFAULT_PRINT_TIMEOUT,
    ]
    clean_model = str(model).strip() if model is not None else ""
    if clean_model and clean_model.lower() not in ("default", "auto"):
        cmd.extend(["--model", clean_model])
    if conversation_id and str(conversation_id).strip():
        cmd.extend(["--conversation", str(conversation_id).strip()])
    if schema_file_path and str(schema_file_path).strip():
        cmd.extend(["--json-schema", str(schema_file_path).strip()])
    return cmd


def write_temp_schema_file(schema_obj: Dict[str, Any]) -> str:
    """将 JSON Schema 写入临时文件并返回绝对路径。"""
    with tempfile.NamedTemporaryFile(
        mode="w",
        suffix=".json",
        prefix="agy_schema_",
        encoding="utf-8",
        delete=False,
    ) as tmp:
        json.dump(schema_obj, tmp, ensure_ascii=False, indent=2)
        return tmp.name


def remove_temp_file(path: Optional[str]) -> None:
    """安全删除临时文件。"""
    if not path:
        return
    try:
        if os.path.exists(path):
            os.remove(path)
    except Exception:
        pass


_SAFE_TASK_ID_RE = re.compile(r"[^A-Za-z0-9_-]")
_MAX_CLI_PROMPT_CHARS = 20000


def prepare_task_attachments(
    sandbox_cwd: str,
    task_id: str,
    prompt: str,
    attachments: Optional[List[Dict[str, Any]]] = None,
) -> Tuple[str, Optional[str]]:
    """将图片/二进制附件写入沙盒 _attachments/<task_id>/；超长 Prompt 自动落盘防 Windows 32KB 命令行限制。"""
    att_list = [a for a in (attachments or []) if isinstance(a, dict) and a.get("content_base64")]
    needs_overflow = len(prompt) > _MAX_CLI_PROMPT_CHARS
    if not att_list and not needs_overflow:
        return prompt, None

    safe_tid = _SAFE_TASK_ID_RE.sub("_", task_id or "task")[:64]
    attach_dir = os.path.join(sandbox_cwd, "_attachments", safe_tid)
    os.makedirs(attach_dir, exist_ok=True)

    written_rel_paths: List[str] = []
    for idx, att in enumerate(att_list, start=1):
        raw_name = os.path.basename(str(att.get("name") or f"file_{idx}").replace("\\", "/"))
        safe_name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", raw_name).strip(". ") or f"file_{idx}.bin"
        target_path = os.path.join(attach_dir, safe_name)
        b64_str = str(att.get("content_base64") or "")
        raw_bytes = base64.b64decode(b64_str)
        with open(target_path, "wb") as fh:
            fh.write(raw_bytes)
        written_rel_paths.append(f"./_attachments/{safe_tid}/{safe_name}")

    if needs_overflow:
        prompt_file = os.path.join(attach_dir, "_full_prompt.md")
        with open(prompt_file, "w", encoding="utf-8") as fh:
            fh.write(prompt)
        att_hint = (
            f"并查看以下沙盒附件（含图片/PDF/长文档）: {', '.join(written_rel_paths)}"
            if written_rel_paths
            else ""
        )
        compact_prompt = (
            f"由于上下文较长，完整工程指令已保存在 `./_attachments/{safe_tid}/_full_prompt.md`。"
            f"请立即读取该文件{att_hint}，严禁访问 `./_attachments/{safe_tid}/` 以外的目录或执行终端命令，并严格按指令格式作答。"
        )
        return compact_prompt, attach_dir

    att_lines = "\n".join(f"- {p}" for p in written_rel_paths)
    augmented_prompt = (
        f"{prompt}\n\n"
        f"【沙盒附件清单（仅可读取以下文件，禁止访问其他本地文件）】\n{att_lines}"
    )
    return augmented_prompt, attach_dir


def cleanup_task_attachments(attach_dir: Optional[str]) -> None:
    """清理单次任务的沙盒附件临时目录。"""
    if not attach_dir:
        return
    try:
        if os.path.exists(attach_dir):
            shutil.rmtree(attach_dir, ignore_errors=True)
    except Exception:
        pass


def resolve_default_sandbox_cwd(explicit_cwd: Optional[str] = None) -> str:
    """默认使用干净的空沙盒目录作为 agy --cwd，防止其扫描开发机本地无关仓库。"""
    if explicit_cwd and explicit_cwd.strip():
        target = explicit_cwd.strip()
    else:
        target = os.path.join(tempfile.gettempdir(), "agy_rpa_sandbox")
    os.makedirs(target, exist_ok=True)
    return target


def detect_agy_version(agy_bin: str) -> str:
    """同步探测一次 agy 版本号用于上报云端（失败时返回 unknown）。"""
    try:
        proc = subprocess.run(
            [agy_bin, "--version"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=5,
            check=False,
            **_win_subprocess_kwargs(),
        )
        out = (proc.stdout or proc.stderr or b"").decode("utf-8", errors="replace").strip()
        return out.splitlines()[0][:64] if out else "unknown"
    except Exception:
        return "unknown"


def _classify_model_family(model_id: str, label: str = "") -> str:
    low_id = (model_id or "").lower()
    low_label = (label or "").lower()
    if "gemini" in low_id or "orchestrator" in low_label or "orchestrator" in low_id:
        return "gemini"
    if "claude" in low_id or "claude" in low_label:
        return "claude"
    return "other"


def parse_agy_models_output(raw_text: str) -> List[Dict[str, str]]:
    """解析 `agy models` 标准 TSV 输出为模型列表。"""
    results: List[Dict[str, str]] = []
    seen: set = set()
    for raw_line in (raw_text or "").splitlines():
        line = raw_line.strip()
        if not line or "\t" not in line:
            continue
        parts = [p.strip() for p in line.split("\t", 1)]
        model_id = parts[0]
        if not model_id or model_id in seen:
            continue
        label = parts[1] if len(parts) > 1 and parts[1] else model_id
        seen.add(model_id)
        results.append(
            {
                "id": model_id,
                "label": label,
                "family": _classify_model_family(model_id, label),
            }
        )
    return results


def parse_agy_usage_output(raw_text: str) -> List[Dict[str, Any]]:
    """解析 `agy usage` 标准 TSV 输出为结构化额度条目。"""
    results: List[Dict[str, Any]] = []
    for raw_line in (raw_text or "").splitlines():
        line = raw_line.strip()
        if not line or "\t" not in line:
            continue
        parts = [p.strip() for p in line.split("\t")]
        if len(parts) < 3:
            continue
        group = parts[0]
        window_label = parts[1]
        pct_raw = parts[2].replace("%", "").strip()
        try:
            pct_val = max(0, min(100, int(float(pct_raw))))
        except Exception:
            continue
        reset_at = parts[3].strip() if len(parts) > 3 else ""
        if reset_at.startswith("1970-01-01"):
            reset_at = ""

        low_group = group.lower()
        family = "gemini" if "gemini" in low_group else ("claude" if "claude" in low_group else "other")
        low_win = window_label.lower()
        if "five hour" in low_win or "5 hour" in low_win or "5h" in low_win:
            window_key = "five_hour"
        elif "weekly" in low_win or "week" in low_win:
            window_key = "weekly"
        else:
            window_key = low_win

        results.append(
            {
                "group": group,
                "family": family,
                "window_key": window_key,
                "window_label": window_label,
                "remaining_pct": pct_val,
                "reset_at": reset_at,
            }
        )
    return results


def detect_agy_models(agy_bin: str) -> List[Dict[str, str]]:
    """调用 `agy models` 获取可用模型清单。"""
    try:
        proc = subprocess.run(
            [agy_bin, "models"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=12,
            check=False,
            **_win_subprocess_kwargs(),
        )
        out = (proc.stdout or b"").decode("utf-8", errors="replace")
        return parse_agy_models_output(out)
    except Exception:
        return []


def detect_agy_usage(agy_bin: str) -> List[Dict[str, Any]]:
    """调用 `agy usage` 获取账号当前 Gemini/Claude 额度信息。"""
    try:
        proc = subprocess.run(
            [agy_bin, "usage"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=12,
            check=False,
            **_win_subprocess_kwargs(),
        )
        out = (proc.stdout or b"").decode("utf-8", errors="replace")
        return parse_agy_usage_output(out)
    except Exception:
        return []


def _append_meta_query(url: str, hostname: str, agy_version: str) -> str:
    parsed = urlparse(url)
    extra = urlencode({"hostname": hostname, "agy_version": agy_version})
    query = f"{parsed.query}&{extra}" if parsed.query else extra
    return urlunparse(
        (parsed.scheme, parsed.netloc, parsed.path, parsed.params, query, parsed.fragment)
    )


async def _terminate_process(proc: Any) -> None:
    """温和终止子进程，3 秒未退出则强制 kill。"""
    if proc is None or proc.returncode is not None:
        return
    try:
        proc.terminate()
    except ProcessLookupError:
        return
    except Exception:
        pass
    try:
        await asyncio.wait_for(proc.wait(), timeout=3.0)
    except asyncio.TimeoutError:
        try:
            proc.kill()
        except Exception:
            pass


class AgyBridgeClient:
    """随身笔记本反向 WebSocket 桥接客户端。"""

    def __init__(
        self,
        url: str,
        token: str,
        agy_bin: str,
        cwd: Optional[str] = None,
        print_timeout: str = DEFAULT_PRINT_TIMEOUT,
        insecure: bool = False,
        log_dir: Optional[str] = None,
        log_retention_days: int = 1,
    ) -> None:
        self.url = url
        self.token = token
        self.agy_bin = agy_bin
        self.cwd = resolve_default_sandbox_cwd(cwd)
        self.print_timeout = print_timeout
        self.insecure = insecure
        self.hostname = socket.gethostname()
        default_log_dir = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "logs",
        )
        self.service_logger = DailyServiceLogger(
            log_dir=log_dir or default_log_dir,
            retention_days=log_retention_days,
            default_service="agy_bridge",
        )
        self.agy_version = detect_agy_version(agy_bin)
        self.service_logger.log(
            action="agy_version",
            status="ok" if self.agy_version != "unknown" else "warn",
            level="info",
            detail={"agy_bin": agy_bin, "agy_version": self.agy_version},
        )
        self.available_models: List[Dict[str, str]] = []
        self.quota: List[Dict[str, Any]] = []
        self.quota_updated_at: int = 0
        self._meta_refresh_lock = asyncio.Lock()
        self._exec_lock = asyncio.Lock()
        self._active_task_id: Optional[str] = None
        self._active_proc: Any = None
        self._cancelled_tasks: set = set()
        self._send_lock = asyncio.Lock()
        self._clipboard_mgr = SequentialClipboardManager()

    async def _emit_log(
        self,
        ws: Optional[Any],
        action: str,
        status: str = "ok",
        level: str = "info",
        duration_ms: Optional[float] = None,
        detail: Optional[Any] = None,
        task_id: str = "",
    ) -> None:
        entry = self.service_logger.log(
            action=action,
            status=status,
            level=level,
            duration_ms=duration_ms,
            detail=detail,
            task_id=task_id,
        )
        if ws is not None:
            try:
                await self._ws_send(ws, {"type": "service_log", "entry": entry})
            except Exception:
                pass

    async def _ws_send(self, ws: Any, payload: Dict[str, Any]) -> None:
        raw = json.dumps(payload, ensure_ascii=False)
        async with self._send_lock:
            await ws.send(raw)

    def _build_heartbeat_payload(self) -> Dict[str, Any]:
        return {
            "type": "heartbeat",
            "hostname": self.hostname,
            "agy_version": self.agy_version,
            "available_models": self.available_models,
            "quota": self.quota,
            "quota_updated_at": self.quota_updated_at,
        }

    async def _refresh_meta_and_push(self, ws: Any, include_models: bool = False) -> None:
        """探测可用模型清单与实时额度，并通过心跳消息上报云端 Redis。"""
        async with self._meta_refresh_lock:
            loop = asyncio.get_running_loop()
            if include_models or not self.available_models:
                t0 = time.monotonic()
                models = await loop.run_in_executor(None, detect_agy_models, self.agy_bin)
                dt_m = (time.monotonic() - t0) * 1000.0
                if models:
                    self.available_models = models
                await self._emit_log(
                    ws,
                    action="agy_models",
                    status="ok" if models else "warn",
                    duration_ms=dt_m,
                    detail={"count": len(models)},
                )
            t1 = time.monotonic()
            usage = await loop.run_in_executor(None, detect_agy_usage, self.agy_bin)
            dt_u = (time.monotonic() - t1) * 1000.0
            if usage:
                self.quota = usage
                self.quota_updated_at = int(time.time())
            await self._emit_log(
                ws,
                action="agy_usage",
                status="ok" if usage else "warn",
                duration_ms=dt_u,
                detail={"count": len(usage)},
            )
            try:
                await self._ws_send(ws, self._build_heartbeat_payload())
            except Exception:
                pass

    async def _run_task(self, ws: Any, task: Dict[str, Any]) -> None:
        task_id = str(task.get("task_id") or "")
        prompt = str(task.get("prompt") or "")
        conversation_id = task.get("conversation_id")
        json_schema = task.get("json_schema")
        model = task.get("model")
        attachments = task.get("attachments") if isinstance(task.get("attachments"), list) else []

        if not task_id or not prompt:
            return

        completed_ok = False
        async with self._exec_lock:
            if task_id in self._cancelled_tasks:
                self._cancelled_tasks.discard(task_id)
                await self._ws_send(
                    ws,
                    {"type": "task_cancelled", "task_id": task_id, "message": "任务已取消"},
                )
                return

            schema_path: Optional[str] = None
            attach_dir: Optional[str] = None
            proc: Any = None
            try:
                if isinstance(json_schema, dict) and json_schema:
                    schema_path = write_temp_schema_file(json_schema)

                effective_prompt, attach_dir = prepare_task_attachments(
                    sandbox_cwd=self.cwd,
                    task_id=task_id,
                    prompt=prompt,
                    attachments=attachments,
                )

                cmd = build_agy_command(
                    agy_bin=self.agy_bin,
                    prompt=effective_prompt,
                    conversation_id=conversation_id,
                    schema_file_path=schema_path,
                    print_timeout=self.print_timeout,
                    model=model,
                )

                print(f"[agy_bridge] 开始任务 {task_id}" + (f" (model={model})" if model else ""))
                t_task_start = time.monotonic()
                await self._emit_log(
                    ws,
                    action="agy_run_task",
                    status="started",
                    detail={"model": model or "default", "has_conv": bool(conversation_id)},
                    task_id=task_id,
                )
                proc = await asyncio.create_subprocess_exec(
                    *cmd,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    cwd=self.cwd,
                    limit=16 * 1024 * 1024,
                    **_win_subprocess_kwargs(),
                )
                self._active_task_id = task_id
                self._active_proc = proc

                while True:
                    line_bytes = await proc.stdout.readline()
                    if not line_bytes:
                        break
                    line_str = line_bytes.decode("utf-8", errors="replace").rstrip("\r\n")
                    if line_str.strip():
                        await self._ws_send(
                            ws,
                            {"type": "agy_line", "task_id": task_id, "line": line_str},
                        )

                stderr_bytes = await proc.stderr.read() if proc.stderr else b""
                rc = await proc.wait()
                dt_task_ms = (time.monotonic() - t_task_start) * 1000.0
                print(f"[agy_bridge] 结束任务 {task_id} (rc={rc})")

                if task_id in self._cancelled_tasks:
                    self._cancelled_tasks.discard(task_id)
                    await self._emit_log(
                        ws,
                        action="agy_run_task",
                        status="cancelled",
                        duration_ms=dt_task_ms,
                        detail={"rc": rc, "model": model or "default"},
                        task_id=task_id,
                    )
                    await self._ws_send(
                        ws,
                        {"type": "task_cancelled", "task_id": task_id, "message": "用户已中止推理"},
                    )
                elif rc != 0:
                    err_text = stderr_bytes.decode("utf-8", errors="replace").strip()
                    await self._emit_log(
                        ws,
                        action="agy_run_task",
                        status="error",
                        level="error",
                        duration_ms=dt_task_ms,
                        detail={"rc": rc, "model": model or "default", "error": err_text[:400]},
                        task_id=task_id,
                    )
                    await self._ws_send(
                        ws,
                        {
                            "type": "task_error",
                            "task_id": task_id,
                            "message": err_text or f"agy 进程退出异常 (code={rc})",
                        },
                    )
                else:
                    await self._emit_log(
                        ws,
                        action="agy_run_task",
                        status="ok",
                        duration_ms=dt_task_ms,
                        detail={"rc": rc, "model": model or "default"},
                        task_id=task_id,
                    )
                    await self._ws_send(ws, {"type": "task_done", "task_id": task_id})
                    completed_ok = True

            except FileNotFoundError:
                await self._emit_log(
                    ws,
                    action="agy_run_task",
                    status="error",
                    level="error",
                    detail={"error": f"未找到 agy 可执行文件: {self.agy_bin}"},
                    task_id=task_id,
                )
                await self._ws_send(
                    ws,
                    {
                        "type": "task_error",
                        "task_id": task_id,
                        "message": f"未找到 agy 可执行文件: {self.agy_bin}",
                    },
                )
            except Exception as exc:
                await self._emit_log(
                    ws,
                    action="agy_run_task",
                    status="error",
                    level="error",
                    detail={"error": str(exc)},
                    task_id=task_id,
                )
                await self._ws_send(
                    ws,
                    {
                        "type": "task_error",
                        "task_id": task_id,
                        "message": f"agy 桥接执行异常: {exc}",
                    },
                )
            finally:
                self._active_task_id = None
                self._active_proc = None
                remove_temp_file(schema_path)
                cleanup_task_attachments(attach_dir)

        if completed_ok:
            asyncio.create_task(self._refresh_meta_and_push(ws, include_models=False))

    async def _heartbeat_loop(self, ws: Any) -> None:
        asyncio.create_task(self._refresh_meta_and_push(ws, include_models=True))
        tick = 0
        while True:
            await asyncio.sleep(HEARTBEAT_INTERVAL_SEC)
            tick += 1
            await self._ws_send(ws, self._build_heartbeat_payload())
            # 降频后台刷新（约每 5 分钟一次），避免频繁拉起子进程；每轮对话结束与前端点击刷新均会实时触发
            if tick % 15 == 0 and not self._exec_lock.locked():
                asyncio.create_task(self._refresh_meta_and_push(ws, include_models=False))

    async def run_forever(self) -> None:
        import websockets

        target_url = _append_meta_query(self.url, self.hostname, self.agy_version)
        headers = {"Authorization": f"Bearer {self.token}"}

        ssl_ctx: Optional[ssl.SSLContext] = None
        if target_url.startswith("wss://") and self.insecure:
            ssl_ctx = ssl._create_unverified_context()

        connect_sig = inspect.signature(websockets.connect)
        header_kw = (
            "additional_headers"
            if "additional_headers" in connect_sig.parameters
            else "extra_headers"
        )

        while True:
            hb_task: Optional[asyncio.Task] = None
            worker_tasks: List[asyncio.Task] = []
            try:
                print(f"[agy_bridge] 正在连接云端网关: {self.url} (agy={self.agy_bin})")
                connect_kwargs: Dict[str, Any] = {
                    header_kw: headers,
                    "ping_interval": HEARTBEAT_INTERVAL_SEC,
                    "ping_timeout": HEARTBEAT_INTERVAL_SEC,
                    "max_size": 16 * 1024 * 1024,
                }
                if ssl_ctx is not None:
                    connect_kwargs["ssl"] = ssl_ctx

                async with websockets.connect(target_url, **connect_kwargs) as ws:
                    print(f"[agy_bridge] 已连接云端（host={self.hostname}, agy_ver={self.agy_version}）")
                    await self._emit_log(
                        ws,
                        action="ws_connect",
                        status="ok",
                        detail={"url": self.url, "hostname": self.hostname, "agy_version": self.agy_version},
                    )
                    hb_task = asyncio.create_task(self._heartbeat_loop(ws))

                    async for raw_msg in ws:
                        try:
                            msg = json.loads(raw_msg)
                        except Exception:
                            continue
                        mtype = str(msg.get("type") or "")
                        if mtype == "pong":
                            continue
                        if mtype == "run_task":
                            t = asyncio.create_task(self._run_task(ws, msg))
                            worker_tasks.append(t)
                        elif mtype == "cancel_task":
                            tid = str(msg.get("task_id") or "")
                            if tid:
                                self._cancelled_tasks.add(tid)
                                if self._active_task_id == tid and self._active_proc is not None:
                                    await _terminate_process(self._active_proc)
                        elif mtype == "refresh_meta":
                            asyncio.create_task(self._refresh_meta_and_push(ws, include_models=True))
                        elif mtype == "clipboard_queue":
                            clip_items = msg.get("items") if isinstance(msg.get("items"), list) else []
                            clip_timeout = float(msg.get("timeout_seconds") or 180)
                            loop = asyncio.get_running_loop()
                            ok_clip = await loop.run_in_executor(
                                None,
                                self._clipboard_mgr.enqueue,
                                clip_items,
                                clip_timeout,
                            )
                            await self._emit_log(
                                ws,
                                action="clipboard_queue",
                                status="ok" if ok_clip else "warn",
                                detail={"count": len(clip_items)},
                            )

            except asyncio.CancelledError:
                raise
            except Exception as exc:
                if _is_replaced_close_error(exc):
                    self.service_logger.log(
                        action="ws_disconnect",
                        status="warn",
                        level="warn",
                        detail={"code": 4009, "reason": "Replaced by newer bridge connection"},
                    )
                    print(
                        "[agy_bridge] 检测到已有更新的桥接客户端上线（4009 Replaced by newer bridge connection），"
                        "当前旧实例自动退出以避免双实例互踢。"
                    )
                    return
                if _is_auth_close_error(exc):
                    self.service_logger.log(
                        action="ws_disconnect",
                        status="error",
                        level="error",
                        detail={"reason": str(exc)},
                    )
                    print(
                        f"[agy_bridge] 桥接鉴权被云端拒绝（请核对 --token / RPA_BRIDGE_TOKEN），已停止重连: {exc}"
                    )
                    return
                self.service_logger.log(
                    action="ws_disconnect",
                    status="error",
                    level="warn",
                    detail={"reason": str(exc)},
                )
                print(f"[agy_bridge] 连接断开或异常: {exc}，{RECONNECT_DELAY_SEC}s 后自动重连...")
            finally:
                if hb_task is not None:
                    hb_task.cancel()
                if self._active_proc is not None:
                    await _terminate_process(self._active_proc)
                for wt in worker_tasks:
                    if not wt.done():
                        wt.cancel()

            await asyncio.sleep(RECONNECT_DELAY_SEC)


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="AI_Transfer 随身笔记本 agy 反向 WS 桥接器")
    parser.add_argument(
        "--url",
        default=os.environ.get("RPA_BRIDGE_URL", DEFAULT_BRIDGE_URL),
        help="云端 WebSocket 网关地址",
    )
    parser.add_argument(
        "--token",
        default=os.environ.get("RPA_BRIDGE_TOKEN", ""),
        help="云端 RPA_BRIDGE_TOKEN 鉴权密钥",
    )
    parser.add_argument(
        "--agy-bin",
        default=None,
        help="本机 agy.exe 路径（默认自动探测 PATH）",
    )
    parser.add_argument(
        "--cwd",
        default=None,
        help="agy --sandbox 运行工作目录（默认使用系统临时空沙盒目录）",
    )
    parser.add_argument(
        "--print-timeout",
        default=DEFAULT_PRINT_TIMEOUT,
        help="agy --print-timeout 参数（默认 300s）",
    )
    parser.add_argument(
        "--insecure",
        action="store_true",
        help="允许自签名 HTTPS 证书（仅开发调试使用）",
    )
    parser.add_argument(
        "--log-dir",
        default=None,
        help="服务日志输出目录（默认项目根目录 logs/）",
    )
    parser.add_argument(
        "--log-retention-days",
        type=int,
        default=1,
        help="服务日志自动保留天数（默认 1 天，超过自动删除）",
    )
    return parser.parse_args(argv)


def main() -> None:
    args = parse_args()
    if not args.token or not args.token.strip():
        print("[错误] 缺少桥接密钥：请通过 --token 或环境变量 RPA_BRIDGE_TOKEN 提供", file=sys.stderr)
        sys.exit(2)

    agy_bin = resolve_agy_binary(args.agy_bin)
    client = AgyBridgeClient(
        url=args.url.strip(),
        token=args.token.strip(),
        agy_bin=agy_bin,
        cwd=args.cwd,
        print_timeout=args.print_timeout,
        insecure=args.insecure,
        log_dir=args.log_dir,
        log_retention_days=args.log_retention_days,
    )
    try:
        asyncio.run(client.run_forever())
    except KeyboardInterrupt:
        print("\n[agy_bridge] 已手动退出")


if __name__ == "__main__":
    main()
