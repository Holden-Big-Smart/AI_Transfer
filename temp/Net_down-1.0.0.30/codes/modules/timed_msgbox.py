"""
================================================================================
模块名称：timed_msgbox.py
存放路径：modules/timed_msgbox.py
功能概述：为 RPA 流程提供高可靠、带实时倒计时与进度条的定时自动关闭消息框。
          采用“自举式独立子进程”架构，彻底解决进程内 tkinter 闪退、事件循环冲突
          及流程结束强杀后台弹窗的问题。完整支持两种业务模式：
          1. sync（同步阻塞模式）：弹窗显示并倒计时 5 秒，关闭后 RPA 流程继续运行；
          2. async（异步脱离模式）：弹窗弹出后 RPA 流程立刻继续运行，弹窗独立倒计时
             5 秒后自行关闭（不受 RPA 流程提前结束影响）。
依赖包：None（仅使用 Python 标准库，兼容 Python 3.7+）

【调用方式】
    import importlib
    sdk = importlib.import_module("modules.timed_msgbox")
    result = sdk.start_task(params)

【入参说明 (params: dict)】
    - message (str, 必填): 弹窗显示的正文内容，如 "数据校验完成，即将进入下一步。"
    - title (str, 可选): 弹窗标题，默认 "RPA 流程提示"
    - timeout (int/float, 可选): 自动关闭倒计时（秒），必须大于 0，默认 5
    - mode (str, 可选): 运行模式，支持：
        * "sync"  - 需求1：弹出消息窗 -> 5 秒后自动关闭（或手动点击） -> 流程继续
        * "async" - 需求2：弹出消息窗 -> 流程立刻继续 -> 消息窗独立倒计时 5 秒后关闭
        默认 "sync"
    - msg_type (str, 可选): 提示类型，支持 "info" | "warning" | "error"，默认 "info"
    - engine (str, 可选): 弹窗渲染引擎，支持 "auto" | "tkinter" | "win32" | "winforms"，
                          默认 "auto"（优先独立进程 tkinter，异常自动降级）
    - topmost (bool, 可选): 窗口是否强制置顶显示，默认 True
    - confirm_text (str, 可选): 确认按钮文字（tkinter/winforms 生效），默认 "确定"
    - show_cancel (bool, 可选): 是否显示“取消”按钮（适合同步人工介入场景），默认 False
    - cancel_text (str, 可选): 取消按钮文字（tkinter/winforms 生效），默认 "取消"
    - width (int, 可选): 弹窗宽度像素，范围 280~1000，默认 440
    - silent_mode (bool, 可选): 静默开关。True 时跳过弹窗直接返回成功，适用于无人值守
                               场景一键关闭所有提示框，默认 False

【出参说明 (return: dict)】
    标准返回结构：{"status": bool, "msg": str, "data": dict | None}
    - status (bool): True 表示执行成功，False 表示参数非法或弹窗执行异常
    - msg (str): 执行状态描述或具体报错信息
    - data (dict | None): 成功时返回业务数据，失败时为 None。包含字段：
        * mode (str): 实际运行的模式（"sync" | "async"）
        * action (str): 结束或派发状态，取值如下：
            - "timeout": 倒计时结束自动关闭
            - "user_confirm": 用户点击“确定”或按回车键
            - "user_cancel": 用户点击“取消”
            - "user_closed": 用户点击右上角关闭或按 Esc 键
            - "async_dispatched": 异步独立弹窗已启动，流程已放行
            - "skipped_silent": 静默模式已跳过
        * launch_mode (str): 执行载体（"subprocess_python" | "subprocess_powershell" | "in_process" | "none"）
        * engine_used (str): 渲染引擎（"tkinter" | "win32" | "winforms" | "none"）
        * elapsed_seconds (float): 本节点实际耗时（秒，async 模式通常 < 0.2s）
        * worker_pid (int | None): 独立弹窗子进程 PID（便于排查）
        * fallback_reason (str | None): 若触发了降级，记录具体原因；否则为 None

【对接注意事项】
    1. 首次在目标 RPA 机器部署时，建议观察打印结果中的 launch_mode、engine_used 和
       fallback_reason 字段，确认是否命中最优引擎。
    2. 严禁修改文件末尾的 `if __name__ == "__main__":` 入口，模块自举子进程依赖该入口
       响应 `--worker` 参数。
    3. 无人值守或锁屏运行时，建议通过流程全局变量统一控制 silent_mode=True。
================================================================================
"""

import base64
import ctypes
import json
import math
import os
import platform
import shutil
import subprocess
import sys
import threading
import time
import traceback
from typing import Any, Dict, Optional, Tuple


# 子进程通信约定常量
_PAYLOAD_ENV_KEY = "RPA_TIMED_MSGBOX_PAYLOAD_B64"
_RESULT_MARKER = "__RPA_MSGBOX_RESULT__:"

# Windows CreateProcess 进程标志常量
_DETACHED_PROCESS = 0x00000008
_CREATE_NEW_PROCESS_GROUP = 0x00000200
_CREATE_BREAKAWAY_FROM_JOB = 0x01000000
_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)


class TimedMsgBoxProcessor:
    """定时自动关闭消息框核心处理器（支持独立子进程与多引擎降级）。"""

    # Win32 MessageBox 常量
    _MB_OK = 0x00000000
    _MB_OKCANCEL = 0x00000001
    _MB_ICONERROR = 0x00000010
    _MB_ICONWARNING = 0x00000030
    _MB_ICONINFORMATION = 0x00000040
    _MB_SETFOREGROUND = 0x00010000
    _MB_TOPMOST = 0x00040000

    # Win32 返回码
    _IDOK = 1
    _IDCANCEL = 2
    _IDTIMEOUT = 32000

    # 主题配色（提示类型 -> 主题色, 徽标文字）
    _TK_THEMES = {
        "info": ("#1677FF", "i"),
        "warning": ("#FAAD14", "!"),
        "error": ("#FF4D4F", "×"),
    }

    def __init__(self) -> None:
        self._is_windows = platform.system().lower() == "windows"

    def _validate_and_normalize(self, params: dict) -> Dict[str, Any]:
        """校验并标准化入参，兼容旧版 async_mode 参数。"""
        if not isinstance(params, dict):
            raise ValueError("入参 params 必须为字典类型 (dict)")

        raw_msg = params.get("message")
        if raw_msg is None or not str(raw_msg).strip():
            raise ValueError("必填参数 message 不能为空")

        timeout = params.get("timeout", 5)
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
            raise ValueError("参数 timeout 必须为大于 0 的数字（单位：秒）")

        # 兼容 mode 与旧版 async_mode 参数
        if "mode" in params and params["mode"] is not None:
            mode = str(params["mode"]).strip().lower()
        else:
            mode = "async" if bool(params.get("async_mode", False)) else "sync"
        if mode not in ("sync", "async"):
            raise ValueError("参数 mode 仅支持 'sync'（等待关闭后继续）或 'async'（立即继续流程）")

        msg_type = str(params.get("msg_type", "info")).strip().lower()
        if msg_type not in ("info", "warning", "error"):
            raise ValueError("参数 msg_type 仅支持 'info'、'warning'、'error'")

        engine = str(params.get("engine", "auto")).strip().lower()
        if engine not in ("auto", "tkinter", "win32", "winforms"):
            raise ValueError("参数 engine 仅支持 'auto'、'tkinter'、'win32'、'winforms'")

        width = params.get("width", 440)
        if isinstance(width, bool) or not isinstance(width, int) or not (280 <= width <= 1000):
            raise ValueError("参数 width 必须为 280 到 1000 之间的整数")

        return {
            "message": str(raw_msg),
            "title": str(params.get("title", "RPA 流程提示")),
            "timeout": float(timeout),
            "mode": mode,
            "msg_type": msg_type,
            "engine": engine,
            "topmost": bool(params.get("topmost", True)),
            "confirm_text": str(params.get("confirm_text", "确定")),
            "show_cancel": bool(params.get("show_cancel", False)),
            "cancel_text": str(params.get("cancel_text", "取消")),
            "width": width,
            "silent_mode": bool(params.get("silent_mode", False)),
        }

    # -------------------------------------------------------------------------
    # 一、进程内底层弹窗实现（在独立子进程的主线程中执行最稳定）
    # -------------------------------------------------------------------------

    def _show_win32(self, cfg: Dict[str, Any]) -> str:
        """调用 Windows 原生 MessageBoxTimeoutW 实现定时自动关闭弹窗。"""
        if not self._is_windows:
            raise RuntimeError("win32 引擎仅支持 Windows 系统")

        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        msgbox_timeout = user32.MessageBoxTimeoutW
        msgbox_timeout.argtypes = [
            wintypes.HWND,
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            wintypes.UINT,
            wintypes.WORD,
            wintypes.DWORD,
        ]
        msgbox_timeout.restype = ctypes.c_int

        icon_map = {
            "info": self._MB_ICONINFORMATION,
            "warning": self._MB_ICONWARNING,
            "error": self._MB_ICONERROR,
        }
        btn_flag = self._MB_OKCANCEL if cfg["show_cancel"] else self._MB_OK
        top_flag = (self._MB_TOPMOST | self._MB_SETFOREGROUND) if cfg["topmost"] else 0
        u_type = btn_flag | icon_map[cfg["msg_type"]] | top_flag

        sec = cfg["timeout"]
        sec_str = str(int(sec)) if sec.is_integer() else f"{sec:.1f}"
        display_text = f"{cfg['message']}\n\n（本消息框将在 {sec_str} 秒后自动关闭）"
        timeout_ms = max(100, int(sec * 1000))

        t0 = time.monotonic()
        ret = msgbox_timeout(None, display_text, cfg["title"], u_type, 0, timeout_ms)
        cost = time.monotonic() - t0

        if ret == self._IDTIMEOUT:
            return "timeout"
        if ret == self._IDOK:
            # Windows 特性：单按钮 MB_OK 超时也会返回 IDOK，结合实际耗时准确区分超时与点击
            if (not cfg["show_cancel"]) and cost >= max(0.0, cfg["timeout"] - 0.4):
                return "timeout"
            return "user_confirm"
        if ret == self._IDCANCEL:
            return "user_cancel"
        if ret == 0:
            err_code = ctypes.get_last_error()
            raise OSError(f"MessageBoxTimeoutW 返回 0，Windows 错误码: {err_code}")
        return f"unknown_{ret}"

    def _show_tkinter(self, cfg: Dict[str, Any]) -> str:
        """使用标准库 tkinter 渲染带实时数字倒计时 + 平滑进度条的弹窗。"""
        import tkinter as tk

        root = tk.Tk()
        closed_state = {"closed": False}
        timer_state: Dict[str, Optional[str]] = {"after_id": None}
        action_state = {"action": ""}

        def _safe_close(action: str) -> None:
            if closed_state["closed"]:
                return
            closed_state["closed"] = True
            action_state["action"] = action
            if timer_state["after_id"] is not None:
                try:
                    root.after_cancel(timer_state["after_id"])
                except Exception:
                    pass
            try:
                root.quit()
            except Exception:
                pass
            try:
                root.destroy()
            except Exception:
                pass

        try:
            # 先隐藏再构建，杜绝窗口跳动和闪烁
            root.withdraw()
            root.title(cfg["title"])
            root.resizable(False, False)
            root.configure(bg="#FFFFFF")

            accent_color, badge_symbol = self._TK_THEMES[cfg["msg_type"]]
            win_width = cfg["width"]
            total_timeout = float(cfg["timeout"])

            # 1. 顶部主题色条
            top_bar = tk.Frame(root, bg=accent_color, height=4)
            top_bar.pack(fill="x", side="top")

            # 2. 正文内容区
            body_frame = tk.Frame(root, bg="#FFFFFF", padx=20, pady=18)
            body_frame.pack(fill="both", expand=True)

            icon_canvas = tk.Canvas(
                body_frame, width=36, height=36, bg="#FFFFFF", highlightthickness=0
            )
            icon_canvas.create_oval(2, 2, 34, 34, fill=accent_color, outline=accent_color)
            icon_canvas.create_text(
                18, 18, text=badge_symbol, fill="#FFFFFF", font=("Microsoft YaHei UI", 14, "bold")
            )
            icon_canvas.pack(side="left", anchor="n", padx=(0, 14))

            msg_text = cfg["message"]
            is_long_text = len(msg_text) > 320 or msg_text.count("\n") >= 8

            if is_long_text:
                text_container = tk.Frame(body_frame, bg="#FFFFFF")
                text_container.pack(side="left", fill="both", expand=True)

                scrollbar = tk.Scrollbar(text_container)
                scrollbar.pack(side="right", fill="y")

                text_box = tk.Text(
                    text_container,
                    height=10,
                    wrap="word",
                    bg="#FAFAFA",
                    fg="#262626",
                    relief="solid",
                    bd=1,
                    font=("Microsoft YaHei UI", 10),
                    yscrollcommand=scrollbar.set,
                )
                text_box.insert("1.0", msg_text)
                text_box.configure(state="disabled")
                text_box.pack(side="left", fill="both", expand=True)
                scrollbar.configure(command=text_box.yview)
            else:
                msg_label = tk.Label(
                    body_frame,
                    text=msg_text,
                    bg="#FFFFFF",
                    fg="#262626",
                    justify="left",
                    anchor="w",
                    wraplength=win_width - 96,
                    font=("Microsoft YaHei UI", 10),
                )
                msg_label.pack(side="left", fill="both", expand=True)

            # 3. 实时倒计时进度条
            bar_canvas = tk.Canvas(root, height=4, bg="#F0F0F0", highlightthickness=0)
            bar_canvas.pack(fill="x", side="top")
            bar_rect = bar_canvas.create_rectangle(
                0, 0, win_width, 4, fill=accent_color, width=0
            )

            # 4. 底部倒计时提示文字 + 按钮区
            footer_frame = tk.Frame(root, bg="#FAFAFA", padx=20, pady=12)
            footer_frame.pack(fill="x", side="bottom")

            initial_sec = int(math.ceil(total_timeout))
            countdown_label = tk.Label(
                footer_frame,
                text=f"{initial_sec} 秒后自动关闭",
                bg="#FAFAFA",
                fg="#8C8C8C",
                font=("Microsoft YaHei UI", 9),
            )
            countdown_label.pack(side="left")

            confirm_btn = tk.Button(
                footer_frame,
                text=f"{cfg['confirm_text']} ({initial_sec}s)",
                command=lambda: _safe_close("user_confirm"),
                bg=accent_color,
                fg="#FFFFFF",
                activebackground=accent_color,
                activeforeground="#FFFFFF",
                relief="flat",
                cursor="hand2",
                padx=16,
                pady=5,
                font=("Microsoft YaHei UI", 9, "bold"),
            )
            confirm_btn.pack(side="right")

            if cfg["show_cancel"]:
                cancel_btn = tk.Button(
                    footer_frame,
                    text=cfg["cancel_text"],
                    command=lambda: _safe_close("user_cancel"),
                    bg="#FFFFFF",
                    fg="#595959",
                    activebackground="#F5F5F5",
                    activeforeground="#262626",
                    relief="solid",
                    bd=1,
                    cursor="hand2",
                    padx=16,
                    pady=5,
                    font=("Microsoft YaHei UI", 9),
                )
                cancel_btn.pack(side="right", padx=(0, 10))

            # 5. 计算居中位置并置顶显示
            root.update_idletasks()
            screen_w = root.winfo_screenwidth()
            screen_h = root.winfo_screenheight()
            req_h = root.winfo_reqheight()
            win_height = max(160, min(req_h + 6, int(screen_h * 0.7)))
            pos_x = max(0, (screen_w - win_width) // 2)
            pos_y = max(0, (screen_h - win_height) // 2)
            root.geometry(f"{win_width}x{win_height}+{pos_x}+{pos_y}")

            if cfg["topmost"]:
                root.attributes("-topmost", True)

            root.deiconify()
            root.lift()
            try:
                root.focus_force()
            except Exception:
                pass

            show_ts = time.monotonic()
            deadline = show_ts + total_timeout

            # 6. 绑定关闭与快捷键（0.4 秒防误触，避免启动脚本的残余按键秒关弹窗）
            root.protocol("WM_DELETE_WINDOW", lambda: _safe_close("user_closed"))

            def _on_key_confirm(_event: Any) -> None:
                if time.monotonic() - show_ts >= 0.4:
                    _safe_close("user_confirm")

            def _on_key_escape(_event: Any) -> None:
                if time.monotonic() - show_ts >= 0.4:
                    _safe_close("user_cancel" if cfg["show_cancel"] else "user_closed")

            root.bind("<Return>", _on_key_confirm)
            root.bind("<Escape>", _on_key_escape)

            # 7. 高精度单调时钟轮询刷新倒计时与进度条（每 100ms 更新一次）
            def _tick() -> None:
                if closed_state["closed"]:
                    return
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    _safe_close("timeout")
                    return
                sec_left = int(math.ceil(remaining))
                ratio = max(0.0, min(1.0, remaining / total_timeout))
                confirm_btn.configure(text=f"{cfg['confirm_text']} ({sec_left}s)")
                countdown_label.configure(text=f"{sec_left} 秒后自动关闭")
                bar_canvas.coords(bar_rect, 0, 0, int(win_width * ratio), 4)
                timer_state["after_id"] = root.after(100, _tick)

            timer_state["after_id"] = root.after(100, _tick)
            root.mainloop()

            if not closed_state["closed"] or not action_state["action"]:
                raise RuntimeError("tkinter mainloop 未正常阻塞而提前退出")
            return action_state["action"]
        finally:
            if not closed_state["closed"]:
                _safe_close("error_cleanup")

    def run_in_current_process(self, cfg: Dict[str, Any]) -> Tuple[str, str, Optional[str]]:
        """在当前进程内运行弹窗（主要用于独立 worker 子进程内部）。"""
        engine = cfg["engine"]
        if engine == "win32":
            return self._show_win32(cfg), "win32", None
        if engine == "tkinter":
            return self._show_tkinter(cfg), "tkinter", None

        # auto 模式：优先 tkinter 实时倒计时，异常自动降级 win32
        try:
            return self._show_tkinter(cfg), "tkinter", None
        except Exception as tk_err:
            if not self._is_windows:
                raise tk_err
            reason = f"tkinter 渲染失败，已自动降级 win32: {str(tk_err)}"
            return self._show_win32(cfg), "win32", reason

    # -------------------------------------------------------------------------
    # 二、独立子进程调度引擎（确保 sync 稳定倒计时 & async 脱离宿主存活）
    # -------------------------------------------------------------------------

    def _find_python_executables(self) -> Tuple[Optional[str], Optional[str]]:
        """
        安全查找当前环境的真实 python.exe 与 pythonw.exe，避免误把 RPA 宿主 exe 当作 Python 拉起。
        返回: (python_exe, pythonw_exe)
        """
        py_exe: Optional[str] = None
        pyw_exe: Optional[str] = None
        candidate_dirs = []

        exe_path = getattr(sys, "executable", "") or ""
        exe_name = os.path.basename(exe_path).lower()
        if exe_path and os.path.isfile(exe_path):
            exe_dir = os.path.dirname(exe_path)
            if exe_name in ("python.exe", "pythonw.exe", "python", "python3"):
                candidate_dirs.append(exe_dir)
                if exe_name == "pythonw.exe":
                    pyw_exe = exe_path
                else:
                    py_exe = exe_path

        for prefix in (
            getattr(sys, "exec_prefix", None),
            getattr(sys, "base_prefix", None),
            os.path.dirname(os.path.dirname(os.path.abspath(os.__file__))),
        ):
            if prefix and os.path.isdir(prefix) and prefix not in candidate_dirs:
                candidate_dirs.append(prefix)

        for d in candidate_dirs:
            if self._is_windows:
                p = os.path.join(d, "python.exe")
                pw = os.path.join(d, "pythonw.exe")
                if not py_exe and os.path.isfile(p):
                    py_exe = p
                if not pyw_exe and os.path.isfile(pw):
                    pyw_exe = pw
            else:
                for name in ("python3", "python"):
                    p = os.path.join(d, "bin", name)
                    if not py_exe and os.path.isfile(p):
                        py_exe = p

        if not py_exe:
            py_exe = shutil.which("python") or shutil.which("python3")
        if self._is_windows and not pyw_exe:
            pyw_exe = shutil.which("pythonw")

        return py_exe, pyw_exe

    def _popen_detached_windows(
        self, cmd: list, env: Dict[str, str], use_gui_exe: bool
    ) -> subprocess.Popen:
        """
        Windows 脱离模式启动子进程：
        - 优先尝试携带 CREATE_BREAKAWAY_FROM_JOB（防止 RPA 结束时 Job Object 连带杀掉异步弹窗）
        - 若权限不允许 breakaway，自动降级为常规脱离标志
        - 严格避免同时传递 DETACHED_PROCESS 与 CREATE_NO_WINDOW（二者在 Win32 中互斥）
        """
        base_flag = (
            (_CREATE_NEW_PROCESS_GROUP | _DETACHED_PROCESS)
            if use_gui_exe
            else (_CREATE_NEW_PROCESS_GROUP | _CREATE_NO_WINDOW)
        )
        try:
            return subprocess.Popen(
                cmd,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
                creationflags=base_flag | _CREATE_BREAKAWAY_FROM_JOB,
            )
        except OSError:
            return subprocess.Popen(
                cmd,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
                creationflags=base_flag,
            )

    def _run_via_python_subprocess(self, cfg: Dict[str, Any]) -> Dict[str, Any]:
        """通过自举独立 Python 子进程弹出消息框。"""
        py_exe, pyw_exe = self._find_python_executables()
        script_path = os.path.abspath(__file__)
        if not os.path.isfile(script_path):
            raise FileNotFoundError(f"无法定位模块自身路径: {script_path}")

        payload_b64 = base64.b64encode(
            json.dumps(cfg, ensure_ascii=False).encode("utf-8")
        ).decode("ascii")
        env = os.environ.copy()
        env[_PAYLOAD_ENV_KEY] = payload_b64
        env["PYTHONIOENCODING"] = "utf-8"

        # -------------------- 场景 2：异步非阻塞模式 --------------------
        if cfg["mode"] == "async":
            target_exe = pyw_exe or py_exe
            if not target_exe:
                raise RuntimeError("未找到可用的独立 Python 解释器")

            cmd = [target_exe, script_path, "--worker"]
            if self._is_windows:
                use_gui_exe = os.path.basename(target_exe).lower() == "pythonw.exe"
                proc = self._popen_detached_windows(cmd, env, use_gui_exe)
            else:
                proc = subprocess.Popen(
                    cmd,
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    close_fds=True,
                    start_new_session=True,
                )

            # 短暂健康检查（0.08s）：确认独立弹窗进程已正常拉起而非秒崩
            time.sleep(0.08)
            exit_code = proc.poll()
            if exit_code is not None and exit_code != 0:
                raise RuntimeError(f"异步弹窗子进程启动后异常退出，退出码: {exit_code}")

            return {
                "mode": "async",
                "action": "async_dispatched",
                "launch_mode": "subprocess_python",
                "engine_used": "tkinter" if cfg["engine"] in ("auto", "tkinter") else cfg["engine"],
                "worker_pid": proc.pid,
                "fallback_reason": None,
            }

        # -------------------- 场景 1：同步阻塞等待模式 --------------------
        # sync 模式优先使用 python.exe + CREATE_NO_WINDOW，确保 stdout 管道 100% 稳定且无黑框
        target_exe = py_exe or pyw_exe
        if not target_exe:
            raise RuntimeError("未找到可用的独立 Python 解释器")

        cmd = [target_exe, script_path, "--worker"]
        creationflags = _CREATE_NO_WINDOW if self._is_windows else 0
        proc = subprocess.Popen(
            cmd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=creationflags,
        )

        try:
            out_bytes, err_bytes = proc.communicate(timeout=cfg["timeout"] + 15.0)
        except subprocess.TimeoutExpired:
            try:
                proc.kill()
            except Exception:
                pass
            raise TimeoutError(f"弹窗子进程超过安全阈值 ({cfg['timeout'] + 15:.1f}s) 未退出，已强制终止")

        stdout_text = out_bytes.decode("utf-8", errors="replace")
        stderr_text = err_bytes.decode("utf-8", errors="replace").strip()

        worker_payload: Optional[Dict[str, Any]] = None
        for line in reversed(stdout_text.splitlines()):
            if line.startswith(_RESULT_MARKER):
                worker_payload = json.loads(line[len(_RESULT_MARKER):])
                break

        if not worker_payload:
            raise RuntimeError(
                f"子进程未返回有效结果 (exit={proc.returncode}): {stderr_text or stdout_text}"
            )
        if not worker_payload.get("ok"):
            raise RuntimeError(worker_payload.get("error") or "子进程弹窗执行失败")

        return {
            "mode": "sync",
            "action": worker_payload["action"],
            "launch_mode": "subprocess_python",
            "engine_used": worker_payload["engine_used"],
            "worker_pid": proc.pid,
            "fallback_reason": worker_payload.get("fallback_reason"),
        }

    def _run_via_powershell_winforms(self, cfg: Dict[str, Any]) -> Dict[str, Any]:
        """兜底引擎：通过 Windows 内置 PowerShell + .NET WinForms 渲染独立倒计时弹窗。"""
        if not self._is_windows:
            raise RuntimeError("winforms 引擎仅支持 Windows 系统")

        ps_exe = shutil.which("powershell.exe") or shutil.which("powershell")
        if not ps_exe:
            raise RuntimeError("系统未找到 powershell.exe")

        def _ps_b64(text: str) -> str:
            return base64.b64encode(text.encode("utf-8")).decode("ascii")

        accent_map = {
            "info": "22,119,255",
            "warning": "250,173,20",
            "error": "255,77,79",
        }
        rgb = accent_map[cfg["msg_type"]]
        timeout_ms = max(200, int(cfg["timeout"] * 1000))
        topmost_val = "$true" if cfg["topmost"] else "$false"
        show_cancel_val = "$true" if cfg["show_cancel"] else "$false"

        ps_script = f"""
[void][System.Reflection.Assembly]::LoadWithPartialName("System.Windows.Forms")
[void][System.Reflection.Assembly]::LoadWithPartialName("System.Drawing")
[System.Windows.Forms.Application]::EnableVisualStyles()

$title = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String("{_ps_b64(cfg['title'])}"))
$msg = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String("{_ps_b64(cfg['message'])}"))
$okText = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String("{_ps_b64(cfg['confirm_text'])}"))
$cancelText = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String("{_ps_b64(cfg['cancel_text'])}"))

$form = New-Object System.Windows.Forms.Form
$form.Text = $title
$form.Width = {cfg['width']}
$form.Height = 210
$form.StartPosition = "CenterScreen"
$form.FormBorderStyle = "FixedDialog"
$form.MaximizeBox = $false
$form.MinimizeBox = $false
$form.TopMost = {topmost_val}
$form.BackColor = [System.Drawing.Color]::White

$bar = New-Object System.Windows.Forms.Panel
$bar.Dock = "Top"
$bar.Height = 4
$bar.BackColor = [System.Drawing.Color]::FromArgb({rgb})
$form.Controls.Add($bar)

$lbl = New-Object System.Windows.Forms.Label
$lbl.Text = $msg
$lbl.Location = New-Object System.Drawing.Point(20, 22)
$lbl.Size = New-Object System.Drawing.Size({cfg['width'] - 56}, 88)
$lbl.Font = New-Object System.Drawing.Font("Microsoft YaHei UI", 10)
$form.Controls.Add($lbl)

$tip = New-Object System.Windows.Forms.Label
$tip.Location = New-Object System.Drawing.Point(20, 128)
$tip.Size = New-Object System.Drawing.Size(180, 26)
$tip.ForeColor = [System.Drawing.Color]::Gray
$tip.Font = New-Object System.Drawing.Font("Microsoft YaHei UI", 9)
$form.Controls.Add($tip)

$script:exitCode = 12
$btnOk = New-Object System.Windows.Forms.Button
$btnOk.Location = New-Object System.Drawing.Point({cfg['width'] - 135}, 122)
$btnOk.Size = New-Object System.Drawing.Size(100, 32)
$btnOk.BackColor = [System.Drawing.Color]::FromArgb({rgb})
$btnOk.ForeColor = [System.Drawing.Color]::White
$btnOk.FlatStyle = "Flat"
$btnOk.Add_Click({{ $script:exitCode = 10; $form.Close() }})
$form.Controls.Add($btnOk)

if ({show_cancel_val}) {{
    $btnCancel = New-Object System.Windows.Forms.Button
    $btnCancel.Text = $cancelText
    $btnCancel.Location = New-Object System.Drawing.Point({cfg['width'] - 230}, 122)
    $btnCancel.Size = New-Object System.Drawing.Size(85, 32)
    $btnCancel.Add_Click({{ $script:exitCode = 11; $form.Close() }})
    $form.Controls.Add($btnCancel)
}}

$deadline = [DateTime]::UtcNow.AddMilliseconds({timeout_ms})
$timer = New-Object System.Windows.Forms.Timer
$timer.Interval = 150
$updateText = {{
    $rem = ($deadline - [DateTime]::UtcNow).TotalSeconds
    if ($rem -le 0) {{
        $timer.Stop()
        $script:exitCode = 0
        $form.Close()
    }} else {{
        $sec = [int][Math]::Ceiling($rem)
        $btnOk.Text = "$okText ($sec`s)"
        $tip.Text = "$sec 秒后自动关闭"
    }}
}}
$timer.Add_Tick($updateText)
& $updateText
$timer.Start()
[void]$form.ShowDialog()
$timer.Stop()
[Environment]::Exit($script:exitCode)
"""
        encoded_cmd = base64.b64encode(ps_script.encode("utf-16-le")).decode("ascii")
        cmd = [
            ps_exe,
            "-NoProfile",
            "-NonInteractive",
            "-STA",
            "-WindowStyle",
            "Hidden",
            "-EncodedCommand",
            encoded_cmd,
        ]
        env = os.environ.copy()

        if cfg["mode"] == "async":
            proc = self._popen_detached_windows(cmd, env, use_gui_exe=False)
            time.sleep(0.08)
            return {
                "mode": "async",
                "action": "async_dispatched",
                "launch_mode": "subprocess_powershell",
                "engine_used": "winforms",
                "worker_pid": proc.pid,
                "fallback_reason": None,
            }

        proc = subprocess.Popen(
            cmd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=_CREATE_NO_WINDOW,
        )
        try:
            proc.communicate(timeout=cfg["timeout"] + 15.0)
        except subprocess.TimeoutExpired:
            proc.kill()
            raise TimeoutError("WinForms 弹窗超时未响应，已强制结束")

        code_map = {
            0: "timeout",
            10: "user_confirm",
            11: "user_cancel",
            12: "user_closed",
        }
        return {
            "mode": "sync",
            "action": code_map.get(proc.returncode, f"exit_{proc.returncode}"),
            "launch_mode": "subprocess_powershell",
            "engine_used": "winforms",
            "worker_pid": proc.pid,
            "fallback_reason": None,
        }

    # -------------------------------------------------------------------------
    # 三、统一执行入口
    # -------------------------------------------------------------------------

    def execute(self, params: dict) -> dict:
        """模块执行主逻辑。"""
        start_ts = time.monotonic()
        try:
            cfg = self._validate_and_normalize(params)

            # 1. 静默开关：无人值守一键放行
            if cfg["silent_mode"]:
                return {
                    "status": True,
                    "msg": "静默模式已启用，已跳过消息框展示",
                    "data": {
                        "mode": cfg["mode"],
                        "action": "skipped_silent",
                        "launch_mode": "none",
                        "engine_used": "none",
                        "elapsed_seconds": 0.0,
                        "worker_pid": None,
                        "fallback_reason": None,
                    },
                }

            # 2. 指定 winforms 引擎时直走 PowerShell
            if cfg["engine"] == "winforms":
                res = self._run_via_powershell_winforms(cfg)
                res["elapsed_seconds"] = round(time.monotonic() - start_ts, 2)
                return {
                    "status": True,
                    "msg": f"定时消息框执行完成（模式: {res['mode']}, 状态: {res['action']}）",
                    "data": res,
                }

            # 3. 主链路：独立 Python 子进程（sync 稳定阻塞倒计时，async 脱离宿主存活）
            fallback_notes = []
            try:
                res = self._run_via_python_subprocess(cfg)
                res["elapsed_seconds"] = round(time.monotonic() - start_ts, 2)
                return {
                    "status": True,
                    "msg": f"定时消息框执行完成（模式: {res['mode']}, 状态: {res['action']}）",
                    "data": res,
                }
            except Exception as py_sub_err:
                fallback_notes.append(f"Python子进程失败: {str(py_sub_err)}")

            # 4. 二级兜底：PowerShell WinForms 独立进程（支持倒计时 & 异步脱离）
            if self._is_windows and cfg["engine"] in ("auto", "tkinter"):
                try:
                    res = self._run_via_powershell_winforms(cfg)
                    res["fallback_reason"] = " | ".join(fallback_notes)
                    res["elapsed_seconds"] = round(time.monotonic() - start_ts, 2)
                    return {
                        "status": True,
                        "msg": f"定时消息框已通过 WinForms 兜底执行（状态: {res['action']}）",
                        "data": res,
                    }
                except Exception as ps_err:
                    fallback_notes.append(f"PowerShell兜底失败: {str(ps_err)}")

            # 5. 三级最终兜底：进程内 Win32 原生定时消息框
            if self._is_windows:
                if cfg["mode"] == "async":
                    t = threading.Thread(target=self._show_win32, args=(cfg,), daemon=False)
                    t.start()
                    action = "async_dispatched"
                else:
                    action = self._show_win32(cfg)
                return {
                    "status": True,
                    "msg": f"定时消息框已通过进程内 Win32 兜底执行（状态: {action}）",
                    "data": {
                        "mode": cfg["mode"],
                        "action": action,
                        "launch_mode": "in_process",
                        "engine_used": "win32",
                        "elapsed_seconds": round(time.monotonic() - start_ts, 2),
                        "worker_pid": os.getpid(),
                        "fallback_reason": " | ".join(fallback_notes),
                    },
                }

            raise RuntimeError(" | ".join(fallback_notes))

        except Exception as e:
            err_trace = traceback.format_exc(limit=3)
            return {
                "status": False,
                "msg": f"定时消息框执行异常: {str(e)} | {err_trace}",
                "data": None,
            }


def start_task(params: dict) -> dict:
    """RPA 统一入口函数。"""
    processor = TimedMsgBoxProcessor()
    return processor.execute(params)


def _worker_main() -> None:
    """自举子进程入口：在独立干净的主线程中展示倒计时弹窗并回传 JSON 结果。"""
    raw_b64 = os.environ.get(_PAYLOAD_ENV_KEY, "")
    if not raw_b64:
        if sys.stdout is not None:
            sys.stdout.write(
                _RESULT_MARKER + json.dumps({"ok": False, "error": "缺少弹窗配置环境变量"}, ensure_ascii=False) + "\n"
            )
            sys.stdout.flush()
        sys.exit(2)

    try:
        cfg = json.loads(base64.b64decode(raw_b64.encode("ascii")).decode("utf-8"))
        processor = TimedMsgBoxProcessor()
        action, engine_used, fallback_reason = processor.run_in_current_process(cfg)
        payload = {
            "ok": True,
            "action": action,
            "engine_used": engine_used,
            "fallback_reason": fallback_reason,
        }
        if sys.stdout is not None:
            sys.stdout.write(_RESULT_MARKER + json.dumps(payload, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    except Exception as exc:
        payload = {"ok": False, "error": f"{str(exc)} | {traceback.format_exc(limit=2)}"}
        if sys.stdout is not None:
            sys.stdout.write(_RESULT_MARKER + json.dumps(payload, ensure_ascii=False) + "\n")
            sys.stdout.flush()
        sys.exit(1)


if __name__ == "__main__":
    if "--worker" in sys.argv:
        _worker_main()
    else:
        # 本地联调：依次验证需求 1（同步 5 秒）与需求 2（异步 5 秒，主程序先退出）
        print("测试需求 1（同步等待 5 秒）...")
        r1 = start_task(
            {
                "title": "需求 1 测试（同步模式）",
                "message": "弹窗倒计时 5 秒后关闭，随后流程继续运行。",
                "timeout": 5,
                "mode": "sync",
                "msg_type": "info",
            }
        )
        print("需求 1 结果:", r1)

        print("测试需求 2（异步脱离 5 秒）...")
        r2 = start_task(
            {
                "title": "需求 2 测试（异步模式）",
                "message": "主流程已经立刻继续运行并退出，本窗口将独立倒计时 5 秒后自行关闭。",
                "timeout": 5,
                "mode": "async",
                "msg_type": "warning",
            }
        )
        print("需求 2 结果:", r2)
