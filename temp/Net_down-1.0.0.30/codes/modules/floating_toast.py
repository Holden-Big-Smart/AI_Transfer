"""
================================================================================
模块名称：floating_toast.py
存放路径：modules/floating_toast.py
功能概述：在 RPA 流程运行期间，于屏幕右下角（自动避让任务栏）弹出半透明置顶悬浮提示窗，
          支持倒计时/正计时动态时间刷新、底部平滑进度条、主题切换以及阻塞/非阻塞双模式。
依赖包：None（纯 Python 标准库 tkinter / threading / ctypes 实现，兼容 Python 3.7+）

【调用方式】
    import importlib
    sdk = importlib.import_module("modules.floating_toast")
    result = sdk.start_task(params)

【入参说明 (params: dict)】
    - title (str, 可选): 窗口标题，默认 "RPA 运行提示"
    - content (str, 必填): 窗口正文内容，支持动态占位符：
        * {remaining}      -> 剩余整数秒数（如 30）
        * {remaining_mmss} -> 剩余分:秒格式（如 00:30）
        * {elapsed}        -> 已运行整数秒数（如 5）
        * {duration}       -> 总持续秒数（如 30）
        示例："系统冷却中，请勿操作鼠标键盘（剩余 {remaining} 秒）..."
    - duration (int | float, 可选): 浮窗持续显示时间（秒），默认 30
    - mode (str, 可选): 时间变化模式，可选 "countdown"（倒计时，默认）、
                        "countup"（正计时）、"static"（仅定时关闭，不显示计时角标）
    - blocking (bool, 可选): 是否阻塞当前 RPA 节点直到浮窗结束。
                             True 表示同步等待倒计时结束再往下执行（默认）；
                             False 表示后台异步弹窗，RPA 立即继续执行后续节点。
    - alpha (float, 可选): 窗口不透明度，范围 0.2 ~ 1.0，默认 0.88
    - theme (str, 可选): 视觉主题，可选 "dark"（深色科技风，默认）、
                         "light"（浅色商务风）、"warning"（橙红警示风）
    - width (int, 可选): 浮窗固定宽度（像素），默认 360
    - closable (bool, 可选): 右上角是否显示手动关闭按钮 "×"，默认 True
    - show_progress (bool, 可选): 底部是否显示动态时间进度条，默认 True

【出参说明 (return: dict)】
    标准返回结构：{"status": bool, "msg": str, "data": dict | None}
    - status (bool): True 表示弹窗启动或执行成功，False 表示参数校验失败或异常
    - msg (str): 执行状态描述或具体报错信息
    - data (dict | None): 成功时返回执行明细，失败时为 None。包含字段：
        * mode (str): 实际运行模式（"blocking" 或 "non_blocking"）
        * duration (float): 设定的持续时间（秒）
        * actual_elapsed (float): 实际展示耗时（秒，仅 blocking=True 时统计完整耗时）
        * closed_early (bool): 是否被用户点击 "×" 或新弹窗提前关闭（仅 blocking=True 有效）

【对接注意事项】
    1. 必须在具备桌面会话（GUI Session）的 Windows/Linux 环境下运行；若远程桌面断开导致
       会话锁定（无桌面句柄），系统可能无法创建窗口并返回 status=False。
    2. 在非阻塞模式（blocking=False）下，若需在后续节点提前关闭浮窗，可调用：
       sdk.close_active_toast()
    3. 同一时刻仅允许存在一个活动浮窗；当新浮窗启动时，会自动关闭尚未结束的旧浮窗。
================================================================================
"""

import ctypes
import math
import platform
import threading
import time
import tkinter as tk
from typing import Any, Dict, Optional, Tuple

# 模块级线程锁与活动窗口停止信号，确保多节点连续调用时不发生窗口重叠
_INSTANCE_LOCK = threading.Lock()
_ACTIVE_STOP_EVENT: Optional[threading.Event] = None


def close_active_toast() -> bool:
    """外部主动关闭当前正在显示的活动浮窗。"""
    global _ACTIVE_STOP_EVENT
    with _INSTANCE_LOCK:
        if _ACTIVE_STOP_EVENT is not None and not _ACTIVE_STOP_EVENT.is_set():
            _ACTIVE_STOP_EVENT.set()
            return True
    return False


class FloatingToastWindow:
    """右下角半透明动态悬浮窗核心控制器。"""

    THEMES: Dict[str, Dict[str, str]] = {
        "dark": {
            "bg": "#1E222A",
            "header_bg": "#282D37",
            "border": "#3A4150",
            "title_fg": "#F3F4F6",
            "body_fg": "#D1D5DB",
            "badge_bg": "#2563EB",
            "badge_fg": "#FFFFFF",
            "progress_bg": "#2E3440",
            "progress_fg": "#3B82F6",
            "close_fg": "#9CA3AF",
        },
        "light": {
            "bg": "#FFFFFF",
            "header_bg": "#F3F4F6",
            "border": "#D1D5DB",
            "title_fg": "#111827",
            "body_fg": "#374151",
            "badge_bg": "#2563EB",
            "badge_fg": "#FFFFFF",
            "progress_bg": "#E5E7EB",
            "progress_fg": "#2563EB",
            "close_fg": "#6B7280",
        },
        "warning": {
            "bg": "#2A1B18",
            "header_bg": "#3B231E",
            "border": "#7C2D12",
            "title_fg": "#FEF2F2",
            "body_fg": "#FECACA",
            "badge_bg": "#DC2626",
            "badge_fg": "#FFFFFF",
            "progress_bg": "#451A17",
            "progress_fg": "#EF4444",
            "close_fg": "#FCA5A5",
        },
    }

    def __init__(self, config: Dict[str, Any], stop_event: threading.Event):
        self.title: str = str(config.get("title", "RPA 运行提示"))
        self.raw_content: str = str(config.get("content", ""))
        self.duration: float = float(config.get("duration", 30))
        self.mode: str = str(config.get("mode", "countdown")).lower()
        self.alpha: float = max(0.2, min(1.0, float(config.get("alpha", 0.88))))
        self.theme_name: str = str(config.get("theme", "dark")).lower()
        self.width: int = max(240, int(config.get("width", 360)))
        self.closable: bool = bool(config.get("closable", True))
        self.show_progress: bool = bool(config.get("show_progress", True))

        self.palette = self.THEMES.get(self.theme_name, self.THEMES["dark"])
        self.stop_event = stop_event
        self.closed_early: bool = False
        self.actual_elapsed: float = 0.0

        self.root: Optional[tk.Tk] = None
        self.lbl_body: Optional[tk.Label] = None
        self.lbl_badge: Optional[tk.Label] = None
        self.progress_canvas: Optional[tk.Canvas] = None
        self.progress_rect: Optional[int] = None
        self._start_mono: float = 0.0

    def _get_work_area(self, root: tk.Tk) -> Tuple[int, int]:
        """获取去除系统任务栏后的屏幕右下角基准坐标 (right, bottom)。"""
        if platform.system().lower() == "windows":
            try:
                class RECT(ctypes.Structure):
                    _fields_ = [
                        ("left", ctypes.c_long),
                        ("top", ctypes.c_long),
                        ("right", ctypes.c_long),
                        ("bottom", ctypes.c_long),
                    ]

                rect = RECT()
                # SPI_GETWORKAREA = 0x0030 (48)
                res = ctypes.windll.user32.SystemParametersInfoW(
                    48, 0, ctypes.byref(rect), 0
                )
                if res and rect.right > 0 and rect.bottom > 0:
                    return int(rect.right), int(rect.bottom)
            except Exception:
                pass

        # 非 Windows 或 API 回退方案：预留底部 48px 任务栏空间
        return root.winfo_screenwidth(), max(200, root.winfo_screenheight() - 48)

    def _render_dynamic_text(self, elapsed: float, remaining: float) -> str:
        """安全替换动态时间占位符，避免文本含花括号时触发格式化异常。"""
        rem_int = max(0, int(math.ceil(remaining)))
        elap_int = max(0, int(math.floor(elapsed)))
        dur_int = max(0, int(round(self.duration)))
        mmss = f"{rem_int // 60:02d}:{rem_int % 60:02d}"

        text = self.raw_content
        text = text.replace("{remaining}", str(rem_int))
        text = text.replace("{remaining_mmss}", mmss)
        text = text.replace("{elapsed}", str(elap_int))
        text = text.replace("{duration}", str(dur_int))
        return text

    def _format_badge_text(self, elapsed: float, remaining: float) -> str:
        """生成右上角时间角标文字。"""
        if self.mode == "countup":
            elap_int = min(int(round(self.duration)), max(0, int(math.floor(elapsed))))
            return f"已运行 {elap_int}s"
        rem_int = max(0, int(math.ceil(remaining)))
        return f"倒计时 {rem_int}s"

    def _on_manual_close(self) -> None:
        """用户手动点击关闭按钮回调。"""
        self.closed_early = True
        self.stop_event.set()
        if self.root is not None:
            try:
                self.root.destroy()
            except Exception:
                pass

    def _build_ui(self) -> None:
        """构建无边框半透明卡片界面并定位至屏幕右下角。"""
        p = self.palette
        self.root = tk.Tk()
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.attributes("-alpha", self.alpha)
        self.root.configure(bg=p["border"])

        # 外层 1px 边框容器
        container = tk.Frame(self.root, bg=p["bg"])
        container.pack(fill="both", expand=True, padx=1, pady=1)

        # 1. 顶部标题栏
        header = tk.Frame(container, bg=p["header_bg"], height=34)
        header.pack(fill="x", side="top")
        header.pack_propagate(False)

        lbl_title = tk.Label(
            header,
            text=self.title,
            bg=p["header_bg"],
            fg=p["title_fg"],
            font=("Microsoft YaHei UI", 10, "bold"),
            anchor="w",
        )
        lbl_title.pack(side="left", padx=(12, 6), fill="y")

        if self.closable:
            btn_close = tk.Label(
                header,
                text="×",
                bg=p["header_bg"],
                fg=p["close_fg"],
                font=("Microsoft YaHei UI", 13, "bold"),
                cursor="hand2",
                padx=8,
            )
            btn_close.pack(side="right", fill="y")
            btn_close.bind("<Button-1>", lambda _e: self._on_manual_close())

        if self.mode in ("countdown", "countup"):
            self.lbl_badge = tk.Label(
                header,
                text=self._format_badge_text(0.0, self.duration),
                bg=p["badge_bg"],
                fg=p["badge_fg"],
                font=("Microsoft YaHei UI", 8, "bold"),
                padx=7,
                pady=2,
            )
            self.lbl_badge.pack(side="right", padx=(0, 8), pady=6)

        # 2. 中部动态内容区
        body_frame = tk.Frame(container, bg=p["bg"])
        body_frame.pack(fill="both", expand=True, padx=14, pady=(10, 12))

        self.lbl_body = tk.Label(
            body_frame,
            text=self._render_dynamic_text(0.0, self.duration),
            bg=p["bg"],
            fg=p["body_fg"],
            font=("Microsoft YaHei UI", 9),
            justify="left",
            anchor="nw",
            wraplength=self.width - 30,
        )
        self.lbl_body.pack(fill="both", expand=True)

        # 3. 底部动态进度条
        if self.show_progress:
            self.progress_canvas = tk.Canvas(
                container,
                height=4,
                bg=p["progress_bg"],
                highlightthickness=0,
                bd=0,
            )
            self.progress_canvas.pack(fill="x", side="bottom")
            init_width = self.width if self.mode != "countup" else 0
            self.progress_rect = self.progress_canvas.create_rectangle(
                0, 0, init_width, 4, fill=p["progress_fg"], width=0
            )

        # 计算精确渲染高度并定位至屏幕右下角（边距 16px）
        self.root.update_idletasks()
        win_height = max(84, self.root.winfo_reqheight())
        work_right, work_bottom = self._get_work_area(self.root)
        pos_x = max(0, work_right - self.width - 16)
        pos_y = max(0, work_bottom - win_height - 16)
        self.root.geometry(f"{self.width}x{win_height}+{pos_x}+{pos_y}")

    def _tick(self) -> None:
        """定时刷新循环（100ms 周期）。"""
        if self.root is None:
            return

        elapsed = time.monotonic() - self._start_mono
        self.actual_elapsed = round(elapsed, 2)
        remaining = max(0.0, self.duration - elapsed)

        # 检查外部关闭信号或倒计时结束
        if self.stop_event.is_set() or elapsed >= self.duration:
            try:
                self.root.destroy()
            except Exception:
                pass
            return

        # 更新动态正文
        if self.lbl_body is not None:
            self.lbl_body.config(text=self._render_dynamic_text(elapsed, remaining))

        # 更新右上角计时角标
        if self.lbl_badge is not None:
            self.lbl_badge.config(text=self._format_badge_text(elapsed, remaining))

        # 更新底部进度条长度
        if self.progress_canvas is not None and self.progress_rect is not None and self.duration > 0:
            ratio = (elapsed / self.duration) if self.mode == "countup" else (remaining / self.duration)
            bar_w = max(0, int(self.width * max(0.0, min(1.0, ratio))))
            self.progress_canvas.coords(self.progress_rect, 0, 0, bar_w, 4)

        self.root.after(100, self._tick)

    def run(self) -> None:
        """启动窗口主事件循环（必须在创建 Tk 的同一线程内执行）。"""
        self._build_ui()
        self._start_mono = time.monotonic()
        if self.root is not None:
            self.root.after(100, self._tick)
            self.root.mainloop()


class FloatingToastProcessor:
    """业务校验与阻塞/非阻塞调度封装类。"""

    def execute(self, params: dict) -> dict:
        global _ACTIVE_STOP_EVENT
        try:
            if not isinstance(params, dict):
                return {"status": False, "msg": "参数错误：params 必须为字典类型", "data": None}

            content = params.get("content")
            if content is None or str(content).strip() == "":
                return {"status": False, "msg": "参数错误：content（窗口内容）不能为空", "data": None}

            duration = float(params.get("duration", 30))
            if duration <= 0:
                return {"status": False, "msg": "参数错误：duration（持续时间）必须大于 0 秒", "data": None}

            blocking = bool(params.get("blocking", True))

            # 若已有旧浮窗正在运行，发送停止信号将其关闭，防止叠窗
            stop_event = threading.Event()
            with _INSTANCE_LOCK:
                if _ACTIVE_STOP_EVENT is not None and not _ACTIVE_STOP_EVENT.is_set():
                    _ACTIVE_STOP_EVENT.set()
                _ACTIVE_STOP_EVENT = stop_event

            toast = FloatingToastWindow(params, stop_event)

            if blocking:
                toast.run()
                return {
                    "status": True,
                    "msg": "浮窗已关闭（用户提前关闭）" if toast.closed_early else "浮窗倒计时执行完成",
                    "data": {
                        "mode": "blocking",
                        "duration": duration,
                        "actual_elapsed": toast.actual_elapsed,
                        "closed_early": toast.closed_early,
                    },
                }
            else:
                # 非阻塞模式：在独立守护线程中创建并运行 Tk 实例，保证线程亲和性安全
                ready_event = threading.Event()
                thread_error: Dict[str, str] = {}

                def _worker() -> None:
                    try:
                        toast._build_ui()
                        toast._start_mono = time.monotonic()
                        ready_event.set()
                        if toast.root is not None:
                            toast.root.after(100, toast._tick)
                            toast.root.mainloop()
                    except Exception as exc:
                        thread_error["err"] = str(exc)
                        ready_event.set()

                ui_thread = threading.Thread(
                    target=_worker, name="RPA-FloatingToast-UI", daemon=True
                )
                ui_thread.start()
                ready_event.wait(timeout=3.0)

                if "err" in thread_error:
                    return {
                        "status": False,
                        "msg": f"异步浮窗启动失败: {thread_error['err']}",
                        "data": None,
                    }

                return {
                    "status": True,
                    "msg": "非阻塞浮窗已成功弹出，RPA 流程继续执行",
                    "data": {
                        "mode": "non_blocking",
                        "duration": duration,
                        "actual_elapsed": 0.0,
                        "closed_early": False,
                    },
                }

        except Exception as e:
            return {"status": False, "msg": f"浮窗模块执行异常: {str(e)}", "data": None}


def start_task(params: dict) -> dict:
    """RPA 节点标准统一入口函数。"""
    processor = FloatingToastProcessor()
    return processor.execute(params)


if __name__ == "__main__":
    # 本地独立调试：测试 10 秒倒计时阻塞模式
    res = start_task(
        {
            "title": "RPA 自动化执行提示",
            "content": "正在等待网银页面安全控件加载，请勿移动鼠标。\n预计将在 {remaining} 秒（{remaining_mmss}）后自动继续...",
            "duration": 10,
            "mode": "countdown",
            "blocking": True,
            "alpha": 0.90,
            "theme": "dark",
        }
    )
    print("本地测试输出:", res)