# tools/remote_control_agent.py
# DCM 远程控制与 RPA UIA 元素拾取本机代理（纯 Python 标准库 + Win32/UIA，支持 PyInstaller 打包为独立 exe）
import asyncio
import base64
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
import struct
import sys
import threading
import time
import tkinter as tk
from tkinter import ttk
from typing import Any, Dict, Optional, Set, Tuple
from urllib.parse import parse_qs, urlparse

try:
    from . import uia_capturer  # type: ignore
except Exception:
    _TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
    if _TOOLS_DIR not in sys.path:
        sys.path.insert(0, _TOOLS_DIR)
    import uia_capturer  # type: ignore

AGENT_VERSION = "2.0"

# ================= 默认配置 =================
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 19876
DEFAULT_TOKEN = "dcm_remote_2026"
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
# ============================================

# ================= Win32 API 结构体定义（兼容 32/64 位） =================
if sys.platform != "win32":
    raise RuntimeError("此本地远控代理仅支持 Windows 系统")

user32 = ctypes.WinDLL("user32", use_last_error=True)

# 声明 DPI 感知，防止 125%/150%/200% 缩放导致鼠标坐标偏移
try:
    user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # PER_MONITOR_AWARE_V2
except Exception:
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass

ULONG_PTR = ctypes.c_ulonglong if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_ulong

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_HWHEEL = 0x1000
MOUSEEVENTF_ABSOLUTE = 0x8000

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312
VK_Q = 0x51
VK_C = 0x43
HOTKEY_ID_EMERGENCY = 1
HOTKEY_ID_CAPTURE = 2


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", MOUSEINPUT),
        ("ki", KEYBDINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [
        ("type", wintypes.DWORD),
        ("u", _INPUT_UNION),
    ]


user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
user32.SendInput.restype = wintypes.UINT


# 浏览器 KeyboardEvent.code -> Windows Virtual-Key 映射表
CODE_TO_VK: Dict[str, int] = {
    "Backspace": 0x08,
    "Tab": 0x09,
    "Enter": 0x0D,
    "NumpadEnter": 0x0D,
    "ShiftLeft": 0xA0,
    "ShiftRight": 0xA1,
    "ControlLeft": 0xA2,
    "ControlRight": 0xA3,
    "AltLeft": 0xA4,
    "AltRight": 0xA5,
    "Pause": 0x13,
    "CapsLock": 0x14,
    "Escape": 0x1B,
    "Space": 0x20,
    "PageUp": 0x21,
    "PageDown": 0x22,
    "End": 0x23,
    "Home": 0x24,
    "ArrowLeft": 0x25,
    "ArrowUp": 0x26,
    "ArrowRight": 0x27,
    "ArrowDown": 0x28,
    "PrintScreen": 0x2C,
    "Insert": 0x2D,
    "Delete": 0x2E,
    "MetaLeft": 0x5B,
    "MetaRight": 0x5C,
    "ContextMenu": 0x5D,
    "NumLock": 0x90,
    "ScrollLock": 0x91,
    "Semicolon": 0xBA,
    "Equal": 0xBB,
    "Comma": 0xBC,
    "Minus": 0xBD,
    "Period": 0xBE,
    "Slash": 0xBF,
    "Backquote": 0xC0,
    "BracketLeft": 0xDB,
    "Backslash": 0xDC,
    "BracketRight": 0xDD,
    "Quote": 0xDE,
    "NumpadMultiply": 0x6A,
    "NumpadAdd": 0x6B,
    "NumpadSubtract": 0x6D,
    "NumpadDecimal": 0x6E,
    "NumpadDivide": 0x6F,
}

for _i in range(26):
    CODE_TO_VK[f"Key{chr(65 + _i)}"] = 0x41 + _i
for _i in range(10):
    CODE_TO_VK[f"Digit{_i}"] = 0x30 + _i
    CODE_TO_VK[f"Numpad{_i}"] = 0x60 + _i
for _i in range(1, 13):
    CODE_TO_VK[f"F{_i}"] = 0x6F + _i

EXTENDED_CODES = {
    "ArrowLeft", "ArrowUp", "ArrowRight", "ArrowDown",
    "Insert", "Delete", "Home", "End", "PageUp", "PageDown",
    "ControlRight", "AltRight", "NumpadEnter", "NumpadDivide",
    "MetaLeft", "MetaRight", "ContextMenu", "PrintScreen",
}


class WinInputInjector:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._pressed_keys: Set[Tuple[int, bool]] = set()
        self._pressed_buttons: Set[int] = set()

    @staticmethod
    def _send(inp: INPUT) -> None:
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

    @staticmethod
    def _norm_to_abs(x: float, y: float) -> Tuple[int, int]:
        cx = max(0.0, min(1.0, float(x)))
        cy = max(0.0, min(1.0, float(y)))
        return int(cx * 65535), int(cy * 65535)

    def move(self, x: float, y: float) -> None:
        ax, ay = self._norm_to_abs(x, y)
        inp = INPUT(
            type=INPUT_MOUSE,
            mi=MOUSEINPUT(
                dx=ax,
                dy=ay,
                mouseData=0,
                dwFlags=MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE,
                time=0,
                dwExtraInfo=0,
            ),
        )
        with self._lock:
            self._send(inp)

    def mouse_button(self, btn: int, down: bool, x: float, y: float) -> None:
        ax, ay = self._norm_to_abs(x, y)
        if btn == 0:
            flag = MOUSEEVENTF_LEFTDOWN if down else MOUSEEVENTF_LEFTUP
        elif btn == 1:
            flag = MOUSEEVENTF_MIDDLEDOWN if down else MOUSEEVENTF_MIDDLEUP
        elif btn == 2:
            flag = MOUSEEVENTF_RIGHTDOWN if down else MOUSEEVENTF_RIGHTUP
        else:
            return

        inp = INPUT(
            type=INPUT_MOUSE,
            mi=MOUSEINPUT(
                dx=ax,
                dy=ay,
                mouseData=0,
                dwFlags=MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | flag,
                time=0,
                dwExtraInfo=0,
            ),
        )
        with self._lock:
            self._send(inp)
            if down:
                self._pressed_buttons.add(btn)
            else:
                self._pressed_buttons.discard(btn)

    def wheel(self, dx: int, dy: int, x: float, y: float) -> None:
        self.move(x, y)
        with self._lock:
            if dy:
                # 浏览器 deltaY > 0 为向下滚，Windows WHEEL_DELTA < 0 为向下滚
                step = -120 if dy > 0 else 120
                if abs(dy) > 120:
                    step = max(-360, min(360, -int(dy)))
                inp = INPUT(
                    type=INPUT_MOUSE,
                    mi=MOUSEINPUT(
                        dx=0,
                        dy=0,
                        mouseData=ctypes.c_uint32(step).value,
                        dwFlags=MOUSEEVENTF_WHEEL,
                        time=0,
                        dwExtraInfo=0,
                    ),
                )
                self._send(inp)
            if dx:
                hstep = 120 if dx > 0 else -120
                inp = INPUT(
                    type=INPUT_MOUSE,
                    mi=MOUSEINPUT(
                        dx=0,
                        dy=0,
                        mouseData=ctypes.c_uint32(hstep).value,
                        dwFlags=MOUSEEVENTF_HWHEEL,
                        time=0,
                        dwExtraInfo=0,
                    ),
                )
                self._send(inp)

    def key(self, code: str, down: bool) -> None:
        vk = CODE_TO_VK.get(code)
        if vk is None:
            return
        is_ext = code in EXTENDED_CODES
        flags = 0
        if is_ext:
            flags |= KEYEVENTF_EXTENDEDKEY
        if not down:
            flags |= KEYEVENTF_KEYUP

        inp = INPUT(
            type=INPUT_KEYBOARD,
            ki=KEYBDINPUT(wVk=vk, wScan=0, dwFlags=flags, time=0, dwExtraInfo=0),
        )
        with self._lock:
            self._send(inp)
            if down:
                self._pressed_keys.add((vk, is_ext))
            else:
                self._pressed_keys.discard((vk, is_ext))

    def release_all(self) -> None:
        with self._lock:
            for vk, is_ext in list(self._pressed_keys):
                flags = KEYEVENTF_KEYUP | (KEYEVENTF_EXTENDEDKEY if is_ext else 0)
                inp = INPUT(
                    type=INPUT_KEYBOARD,
                    ki=KEYBDINPUT(wVk=vk, wScan=0, dwFlags=flags, time=0, dwExtraInfo=0),
                )
                self._send(inp)
            self._pressed_keys.clear()

            for btn in list(self._pressed_buttons):
                flag = (
                    MOUSEEVENTF_LEFTUP
                    if btn == 0
                    else MOUSEEVENTF_MIDDLEUP
                    if btn == 1
                    else MOUSEEVENTF_RIGHTUP
                )
                inp = INPUT(
                    type=INPUT_MOUSE,
                    mi=MOUSEINPUT(dx=0, dy=0, mouseData=0, dwFlags=flag, time=0, dwExtraInfo=0),
                )
                self._send(inp)
            self._pressed_buttons.clear()


# ================= 纯标准库 RFC6455 本地 WebSocket 服务端 =================
def _build_ws_frame(payload: bytes, opcode: int = 0x1) -> bytes:
    header = bytearray([0x80 | (opcode & 0x0F)])
    length = len(payload)
    if length < 126:
        header.append(length)
    elif length < 65536:
        header.append(126)
        header.extend(struct.pack("!H", length))
    else:
        header.append(127)
        header.extend(struct.pack("!Q", length))
    return bytes(header) + payload


async def _read_ws_frame(reader: asyncio.StreamReader) -> Tuple[int, bytes]:
    hdr = await reader.readexactly(2)
    opcode = hdr[0] & 0x0F
    masked = (hdr[1] & 0x80) != 0
    length = hdr[1] & 0x7F
    if length == 126:
        length = struct.unpack("!H", await reader.readexactly(2))[0]
    elif length == 127:
        length = struct.unpack("!Q", await reader.readexactly(8))[0]
    if length > 256 * 1024:
        raise ValueError("WebSocket frame too large")
    mask_key = await reader.readexactly(4) if masked else None
    payload = bytearray(await reader.readexactly(length))
    if mask_key:
        for i in range(length):
            payload[i] ^= mask_key[i & 3]
    return opcode, bytes(payload)


class LocalControlServer:
    def __init__(self, injector: WinInputInjector, on_log, on_conn_change, on_capture_result=None) -> None:
        self.injector = injector
        self.on_log = on_log
        self.on_conn_change = on_conn_change
        self.on_capture_result = on_capture_result
        self.port = DEFAULT_PORT
        self.token = DEFAULT_TOKEN
        self.capture_mode_enabled = True
        self._capture_lock = threading.Lock()
        self.loop: Optional[asyncio.AbstractEventLoop] = None
        self.server: Optional[asyncio.base_events.Server] = None
        self.clients: Set[asyncio.StreamWriter] = set()
        self._thread: Optional[threading.Thread] = None

    def start(self, port: int, token: str) -> None:
        self.stop()
        self.port = port
        self.token = token.strip()
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()

    def _run_loop(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self.loop = loop
        try:
            loop.run_until_complete(self._serve())
            loop.run_forever()
        except OSError as exc:
            self.on_log(f"启动失败（端口 {self.port} 可能已被占用）: {exc}")
        finally:
            try:
                loop.close()
            except Exception:
                pass
            self.loop = None

    async def _serve(self) -> None:
        self.server = await asyncio.start_server(self._handle_client, DEFAULT_HOST, self.port)
        self.on_log(f"代理已就绪：ws://{DEFAULT_HOST}:{self.port}（仅本机可访问）")

    async def _handle_client(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        registered = False
        try:
            raw_req = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=5.0)
            lines = raw_req.decode("utf-8", errors="ignore").split("\r\n")
            req_line = lines[0] if lines else ""
            parts = req_line.split(" ")
            path = parts[1] if len(parts) >= 2 else "/"

            headers: Dict[str, str] = {}
            for line in lines[1:]:
                if ":" in line:
                    k, v = line.split(":", 1)
                    headers[k.strip().lower()] = v.strip()

            # 校验配对口令
            parsed = urlparse(path)
            qs = parse_qs(parsed.query)
            req_token = (qs.get("token", [""])[0] or "").strip()
            if self.token and req_token != self.token:
                writer.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
                await writer.drain()
                self.on_log("拒绝了一个口令不匹配的本地连接请求")
                return

            ws_key = headers.get("sec-websocket-key", "")
            if not ws_key:
                writer.write(b"HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\n\r\n")
                await writer.drain()
                return

            accept_key = base64.b64encode(
                hashlib.sha1((ws_key + WS_GUID).encode("utf-8")).digest()
            ).decode("ascii")
            handshake_resp = (
                "HTTP/1.1 101 Switching Protocols\r\n"
                "Upgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                f"Sec-WebSocket-Accept: {accept_key}\r\n\r\n"
            )
            writer.write(handshake_resp.encode("ascii"))
            await writer.drain()

            self.clients.add(writer)
            registered = True
            self.on_conn_change(len(self.clients))
            self.on_log("浏览器客户端已接入本地代理")
            await self._send_json(writer, self._capabilities_payload())

            while True:
                opcode, payload = await _read_ws_frame(reader)
                if opcode == 0x8:  # Close
                    writer.write(_build_ws_frame(b"", opcode=0x8))
                    await writer.drain()
                    break
                if opcode == 0x9:  # Ping
                    writer.write(_build_ws_frame(payload, opcode=0xA))
                    await writer.drain()
                    continue
                if opcode == 0x1:  # Text
                    self._dispatch_command(payload.decode("utf-8", errors="ignore"), writer=writer)
        except (asyncio.IncompleteReadError, ConnectionError, asyncio.TimeoutError):
            pass
        except Exception as exc:
            self.on_log(f"连接异常: {exc}")
        finally:
            if registered:
                self.clients.discard(writer)
                self.injector.release_all()
                self.on_conn_change(len(self.clients))
                self.on_log("浏览器连接已断开，已自动释放全部按键")
            try:
                writer.close()
            except Exception:
                pass

    def _capabilities_payload(self) -> Dict[str, Any]:
        return {
            "type": "capabilities",
            "version": AGENT_VERSION,
            "uia_supported": True,
            "capture_mode": self.capture_mode_enabled,
            "capture_hotkey": "Ctrl+Alt+Shift+C",
            "emergency_hotkey": "Ctrl+Alt+Shift+Q",
        }

    async def _send_json(self, writer: asyncio.StreamWriter, payload: Dict[str, Any]) -> None:
        frame = _build_ws_frame(json.dumps(payload, ensure_ascii=False).encode("utf-8"), opcode=0x1)
        try:
            writer.write(frame)
            await writer.drain()
        except Exception:
            pass

    def broadcast_json(self, payload: Dict[str, Any]) -> None:
        if self.loop and self.loop.is_running():
            asyncio.run_coroutine_threadsafe(self._broadcast_json_async(payload), self.loop)

    async def _broadcast_json_async(self, payload: Dict[str, Any]) -> None:
        frame = _build_ws_frame(json.dumps(payload, ensure_ascii=False).encode("utf-8"), opcode=0x1)
        for w in list(self.clients):
            try:
                w.write(frame)
                await w.drain()
            except Exception:
                pass

    def _reply_to(self, writer: Optional[asyncio.StreamWriter], payload: Dict[str, Any]) -> None:
        if writer is not None and self.loop and self.loop.is_running():
            asyncio.run_coroutine_threadsafe(self._send_json(writer, payload), self.loop)
        else:
            self.broadcast_json(payload)

    def _dispatch_command(self, text: str, writer: Optional[asyncio.StreamWriter] = None) -> None:
        try:
            cmd = json.loads(text)
        except Exception:
            return
        t = cmd.get("t")
        if t == "move":
            self.injector.move(cmd.get("x", 0.0), cmd.get("y", 0.0))
        elif t == "down":
            self.injector.mouse_button(int(cmd.get("btn", 0)), True, cmd.get("x", 0.0), cmd.get("y", 0.0))
        elif t == "up":
            self.injector.mouse_button(int(cmd.get("btn", 0)), False, cmd.get("x", 0.0), cmd.get("y", 0.0))
        elif t == "wheel":
            self.injector.wheel(
                int(cmd.get("dx", 0)),
                int(cmd.get("dy", 0)),
                cmd.get("x", 0.0),
                cmd.get("y", 0.0),
            )
        elif t == "key":
            self.injector.key(str(cmd.get("code", "")), cmd.get("action") == "down")
        elif t == "release_all":
            self.injector.release_all()
        elif t == "ping":
            self._reply_to(
                writer,
                {
                    "type": "pong",
                    "version": AGENT_VERSION,
                    "uia_supported": True,
                    "capture_mode": self.capture_mode_enabled,
                },
            )
        elif t == "get_capabilities":
            self._reply_to(writer, self._capabilities_payload())
        elif t == "set_capture_mode":
            self.capture_mode_enabled = bool(cmd.get("enabled", True))
            self.broadcast_json(
                {"type": "capture_mode_changed", "enabled": self.capture_mode_enabled}
            )
            self.on_log(f"UIA 拾取热键已{'启用' if self.capture_mode_enabled else '暂停'}")
        elif t == "capture_now":
            delay_ms = int(cmd.get("delay_ms") or 0)
            self.trigger_capture(delay_ms=delay_ms)

    def trigger_capture(self, delay_ms: int = 0) -> None:
        clamped_delay = max(0, min(10000, int(delay_ms)))

        def _worker() -> None:
            if not self._capture_lock.acquire(blocking=False):
                self.broadcast_json({"type": "uia_error", "message": "上一次控件拾取尚未完成"})
                return
            try:
                if clamped_delay > 0:
                    self.on_log(f"将在 {clamped_delay / 1000:.1f}s 后拾取鼠标处 UI 控件，请将鼠标移到目标上...")
                    time.sleep(clamped_delay / 1000.0)
                element = uia_capturer.capture_element_at_cursor()
                self.broadcast_json({"type": "uia_captured", "element": element})
                self.on_log(
                    f"已拾取控件: {element.get('name')} ({element.get('process_name') or '未知进程'})"
                )
                if self.on_capture_result:
                    self.on_capture_result(element, None)
            except Exception as exc:
                err_txt = str(exc)
                self.broadcast_json({"type": "uia_error", "message": err_txt})
                self.on_log(f"UIA 控件拾取失败: {err_txt}")
                if self.on_capture_result:
                    self.on_capture_result(None, err_txt)
            finally:
                self._capture_lock.release()

        threading.Thread(target=_worker, daemon=True).start()

    def trigger_emergency_stop(self) -> None:
        self.injector.release_all()
        self.broadcast_json({"type": "emergency_stop"})

    def stop(self) -> None:
        self.injector.release_all()
        if self.loop and self.loop.is_running():
            async def _shutdown():
                for w in list(self.clients):
                    try:
                        w.close()
                    except Exception:
                        pass
                self.clients.clear()
                if self.server:
                    self.server.close()
                    await self.server.wait_closed()
                self.loop.stop()

            try:
                asyncio.run_coroutine_threadsafe(_shutdown(), self.loop).result(timeout=2.0)
            except Exception:
                pass


# ================= 全局热键监听线程 (Ctrl+Alt+Shift+Q 急停 / Ctrl+Alt+Shift+C UIA 拾取) =================
class GlobalHotkeyWatcher:
    def __init__(self, on_trigger, on_capture=None) -> None:
        self.on_trigger = on_trigger
        self.on_capture = on_capture
        self._thread_id: Optional[int] = None
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def _run(self) -> None:
        self._thread_id = ctypes.windll.kernel32.GetCurrentThreadId()
        mods = MOD_CONTROL | MOD_ALT | MOD_SHIFT | MOD_NOREPEAT
        ok_q = user32.RegisterHotKey(None, HOTKEY_ID_EMERGENCY, mods, VK_Q)
        ok_c = user32.RegisterHotKey(None, HOTKEY_ID_CAPTURE, mods, VK_C)
        if not ok_q and not ok_c:
            return
        msg = wintypes.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_HOTKEY:
                    if msg.wParam == HOTKEY_ID_EMERGENCY and self.on_trigger:
                        self.on_trigger()
                    elif msg.wParam == HOTKEY_ID_CAPTURE and self.on_capture:
                        self.on_capture()
        finally:
            if ok_q:
                user32.UnregisterHotKey(None, HOTKEY_ID_EMERGENCY)
            if ok_c:
                user32.UnregisterHotKey(None, HOTKEY_ID_CAPTURE)

    def stop(self) -> None:
        if self._thread_id:
            try:
                user32.PostThreadMessageW(self._thread_id, 0x0012, 0, 0)  # WM_QUIT
            except Exception:
                pass


# ================= 桌面图形控制窗口 =================
class AgentApp:
    def __init__(self) -> None:
        self.root = tk.Tk()
        self.root.title(f"DCM 远程控制与 RPA UIA 拾取代理 v{AGENT_VERSION}")
        self.root.geometry("480x470")
        self.root.resizable(False, False)

        self.injector = WinInputInjector()
        self.server = LocalControlServer(
            self.injector,
            self._log_safe,
            self._conn_change_safe,
            on_capture_result=self._on_capture_result_safe,
        )
        self.hotkey = GlobalHotkeyWatcher(self._on_emergency_stop_safe, self._on_capture_hotkey_safe)

        self.port_var = tk.StringVar(value=str(DEFAULT_PORT))
        self.token_var = tk.StringVar(value=DEFAULT_TOKEN)
        self.status_var = tk.StringVar(value="状态：等待浏览器投屏页 / RPA 工作台连接...")
        self.capture_enabled_var = tk.BooleanVar(value=True)
        self.last_capture_var = tk.StringVar(value="最近拾取：暂无（悬停目标按 Ctrl+Alt+Shift+C）")

        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        self.hotkey.start()
        self._restart_server()

    def _build_ui(self) -> None:
        pad = {"padx": 12, "pady": 6}

        cfg_frame = ttk.LabelFrame(self.root, text="本机代理配置（与网页端右侧保持一致）")
        cfg_frame.pack(fill="x", **pad)

        row1 = ttk.Frame(cfg_frame)
        row1.pack(fill="x", padx=8, pady=6)
        ttk.Label(row1, text="端口:").pack(side="left")
        ttk.Entry(row1, textvariable=self.port_var, width=8).pack(side="left", padx=(4, 12))
        ttk.Label(row1, text="配对口令:").pack(side="left")
        ttk.Entry(row1, textvariable=self.token_var, width=18).pack(side="left", padx=(4, 8))
        ttk.Button(row1, text="应用重启", command=self._restart_server).pack(side="right")

        status_frame = ttk.Frame(self.root)
        status_frame.pack(fill="x", padx=12, pady=(2, 4))
        self.status_label = ttk.Label(status_frame, textvariable=self.status_var, foreground="#2563eb")
        self.status_label.pack(side="left")

        stop_btn = tk.Button(
            self.root,
            text="紧急停止远程控制  (全局热键: Ctrl + Alt + Shift + Q)",
            bg="#dc2626",
            fg="#ffffff",
            activebackground="#b91c1c",
            activeforeground="#ffffff",
            font=("Microsoft YaHei UI", 10, "bold"),
            relief="flat",
            pady=8,
            cursor="hand2",
            command=self._on_emergency_stop_safe,
        )
        stop_btn.pack(fill="x", padx=12, pady=6)

        uia_frame = ttk.LabelFrame(self.root, text="RPA UIA 元素拾取（Phase 4）")
        uia_frame.pack(fill="x", padx=12, pady=4)

        uia_row = ttk.Frame(uia_frame)
        uia_row.pack(fill="x", padx=8, pady=4)
        ttk.Checkbutton(
            uia_row,
            text="启用热键 (Ctrl+Alt+Shift+C)",
            variable=self.capture_enabled_var,
            command=self._toggle_capture_mode,
        ).pack(side="left")
        ttk.Button(
            uia_row,
            text="3 秒延迟拾取光标控件",
            command=self._on_capture_delayed_safe,
        ).pack(side="right")

        ttk.Label(
            uia_frame,
            textvariable=self.last_capture_var,
            foreground="#0f766e",
            wraplength=440,
        ).pack(fill="x", padx=8, pady=(0, 6))

        tip = ttk.Label(
            self.root,
            text="使用提示：支持投屏远程控屏与 RPA 工作台右抽屉「元素库」实时 UIA 拾取。",
            foreground="#6b7280",
            wraplength=450,
        )
        tip.pack(fill="x", padx=12, pady=(0, 4))

        log_frame = ttk.LabelFrame(self.root, text="运行日志")
        log_frame.pack(fill="both", expand=True, padx=12, pady=(4, 12))

        self.log_text = tk.Text(
            log_frame,
            height=8,
            state="disabled",
            font=("Consolas", 9),
            bg="#111318",
            fg="#e5e7eb",
            relief="flat",
        )
        self.log_text.pack(fill="both", expand=True, padx=6, pady=6)

    def _append_log(self, msg: str) -> None:
        ts = time.strftime("%H:%M:%S")
        self.log_text.configure(state="normal")
        self.log_text.insert("end", f"[{ts}] {msg}\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _log_safe(self, msg: str) -> None:
        try:
            self.root.after(0, self._append_log, msg)
        except Exception:
            pass

    def _conn_change_safe(self, count: int) -> None:
        def _update():
            if count > 0:
                self.status_var.set(f"状态：已连接网页端（{count} 个会话），可由网页端授权控屏")
                self.status_label.configure(foreground="#15803d")
            else:
                self.status_var.set("状态：等待浏览器投屏页连接...")
                self.status_label.configure(foreground="#2563eb")
        try:
            self.root.after(0, _update)
        except Exception:
            pass

    def _on_emergency_stop_safe(self) -> None:
        self.server.trigger_emergency_stop()
        self._log_safe("⚠️ 已触发紧急急停：已释放所有按键并通知网页端收回远程控制权")

    def _toggle_capture_mode(self) -> None:
        enabled = bool(self.capture_enabled_var.get())
        self.server.capture_mode_enabled = enabled
        self.server.broadcast_json({"type": "capture_mode_changed", "enabled": enabled})
        self._log_safe(f"UIA 拾取热键已{'启用' if enabled else '暂停'}")

    def _on_capture_hotkey_safe(self) -> None:
        if not self.server.capture_mode_enabled:
            return
        self.server.trigger_capture(delay_ms=0)

    def _on_capture_delayed_safe(self) -> None:
        self.server.trigger_capture(delay_ms=3000)

    def _on_capture_result_safe(self, element: Optional[Dict[str, Any]], err: Optional[str]) -> None:
        def _update() -> None:
            if err:
                self.last_capture_var.set(f"拾取失败：{err}")
            elif element:
                proc = element.get("process_name") or "未知进程"
                ctype = element.get("control_type") or "Custom"
                name = element.get("name") or ""
                self.last_capture_var.set(f"最近拾取：{proc} · {ctype} · {name}")
        try:
            self.root.after(0, _update)
        except Exception:
            pass

    def _restart_server(self) -> None:
        raw_port = self.port_var.get().strip()
        if not raw_port.isdigit() or not (1024 <= int(raw_port) <= 65535):
            self._append_log("端口无效，请输入 1024~65535 之间的数字")
            return
        self.server.start(int(raw_port), self.token_var.get())

    def _on_close(self) -> None:
        self.hotkey.stop()
        self.server.stop()
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()


if __name__ == "__main__":
    AgentApp().run()
