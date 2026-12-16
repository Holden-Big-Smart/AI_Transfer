# 依赖包: None
# 鼠标与键盘模拟点击模块：基于 Windows 原生 SendInput API，支持单次/多次点击、自定义间隔、键盘组合键、修饰键+鼠标组合点击及多步动作编排

import ctypes
import platform
import time
import traceback
from ctypes import wintypes
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple, Union


# ==================== Windows SendInput 底层结构体定义 ====================
INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002

ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32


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
    _fields_ = [
        ("type", wintypes.DWORD),
        ("_input", _INPUT_UNION),
    ]


# ==================== 常用虚拟键码 (VK Code) 映射表 ====================
VK_CODE_MAP: Dict[str, int] = {
    # 修饰键
    "ctrl": 0x11,
    "control": 0x11,
    "lctrl": 0xA2,
    "rctrl": 0xA3,
    "shift": 0x10,
    "lshift": 0xA0,
    "rshift": 0xA1,
    "alt": 0x12,
    "menu": 0x12,
    "lalt": 0xA4,
    "ralt": 0xA5,
    "win": 0x5B,
    "lwin": 0x5B,
    "rwin": 0x5C,
    # 控制与导航键
    "backspace": 0x08,
    "back": 0x08,
    "tab": 0x09,
    "enter": 0x0D,
    "return": 0x0D,
    "pause": 0x13,
    "capslock": 0x14,
    "esc": 0x1B,
    "escape": 0x1B,
    "space": 0x20,
    "pageup": 0x21,
    "pgup": 0x21,
    "pagedown": 0x22,
    "pgdn": 0x22,
    "end": 0x23,
    "home": 0x24,
    "left": 0x25,
    "up": 0x26,
    "right": 0x27,
    "down": 0x28,
    "printscreen": 0x2C,
    "prtsc": 0x2C,
    "insert": 0x2D,
    "ins": 0x2D,
    "delete": 0x2E,
    "del": 0x2E,
    "numlock": 0x90,
    "scrolllock": 0x91,
    # 功能键 F1 - F12
    **{f"f{i}": 0x6F + i for i in range(1, 13)},
    # 数字键 0 - 9
    **{str(i): 0x30 + i for i in range(10)},
    # 字母键 a - z
    **{chr(c): c - 32 for c in range(ord("a"), ord("z") + 1)},
    # 常用符号键
    ";": 0xBA,
    "semicolon": 0xBA,
    "=": 0xBB,
    "equal": 0xBB,
    "plus": 0xBB,
    ",": 0xBC,
    "comma": 0xBC,
    "-": 0xBD,
    "minus": 0xBD,
    ".": 0xBE,
    "period": 0xBE,
    "/": 0xBF,
    "slash": 0xBF,
    "`": 0xC0,
    "grave": 0xC0,
    "[": 0xDB,
    "lbracket": 0xDB,
    "\\": 0xDC,
    "backslash": 0xDC,
    "]": 0xDD,
    "rbracket": 0xDD,
    "'": 0xDE,
    "quote": 0xDE,
}

# 需要附加 KEYEVENTF_EXTENDEDKEY 标志的扩展键（兼容远程桌面/ERP客户端）
EXTENDED_KEYS = {
    "rctrl", "ralt", "win", "lwin", "rwin",
    "insert", "ins", "delete", "del",
    "home", "end", "pageup", "pgup", "pagedown", "pgdn",
    "left", "up", "right", "down",
    "printscreen", "prtsc", "numlock",
}

MOUSE_BUTTON_FLAGS: Dict[str, Tuple[int, int]] = {
    "left": (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP),
    "right": (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP),
    "middle": (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP),
}


class InputSimulatorProcessor:
    """企业级 RPA 鼠标与键盘模拟点击处理器"""

    def __init__(self) -> None:
        self.logs: List[str] = []
        self.verbose: bool = True
        self._user32 = None

    def _log(self, level: str, message: str) -> None:
        """记录带时间戳的运行日志"""
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
        entry = f"[{ts}] [{level}] {message}"
        self.logs.append(entry)
        if self.verbose:
            print(entry)

    def _init_win32(self) -> None:
        """初始化 Windows API 与进程 DPI 感知（防止高分屏坐标偏移）"""
        if platform.system() != "Windows":
            raise EnvironmentError(f"当前系统为 {platform.system()}，底层硬件模拟仅支持 Windows 环境")

        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass

        self._user32 = ctypes.windll.user32

    def _send_inputs(self, inputs: List[INPUT]) -> None:
        """调用 SendInput 批量发送底层输入事件"""
        n = len(inputs)
        if n == 0:
            return
        arr = (INPUT * n)(*inputs)
        sent = self._user32.SendInput(n, arr, ctypes.sizeof(INPUT))
        if sent != n:
            err_code = ctypes.GetLastError()
            raise RuntimeError(f"SendInput 发送失败，期望 {n} 条事件，实际发送 {sent} 条（错误码: {err_code}，可能是目标窗口权限高于当前进程）")

    def _build_key_input(self, key_name: str, is_up: bool = False) -> INPUT:
        """构造单个键盘按下或抬起事件"""
        vk = VK_CODE_MAP[key_name]
        flags = KEYEVENTF_KEYUP if is_up else 0
        if key_name in EXTENDED_KEYS:
            flags |= KEYEVENTF_EXTENDEDKEY
        scan_code = self._user32.MapVirtualKeyW(vk, 0)
        return INPUT(
            type=INPUT_KEYBOARD,
            _input=_INPUT_UNION(
                ki=KEYBDINPUT(wVk=vk, wScan=scan_code, dwFlags=flags, time=0, dwExtraInfo=0)
            ),
        )

    def _build_mouse_input(self, flag: int) -> INPUT:
        """构造单个鼠标按下或抬起事件"""
        return INPUT(
            type=INPUT_MOUSE,
            _input=_INPUT_UNION(
                mi=MOUSEINPUT(dx=0, dy=0, mouseData=0, dwFlags=flag, time=0, dwExtraInfo=0)
            ),
        )

    def _parse_key_sequence(self, raw_keys: Union[str, List[str]]) -> List[str]:
        """解析并校验键位配置，支持 'ctrl+shift+s' 字符串或 ['ctrl', 'shift', 's'] 列表"""
        if isinstance(raw_keys, str):
            stripped = raw_keys.strip()
            if not stripped:
                raise ValueError("按键配置 keys 不能为空字符串")
            # 处理类似 'ctrl++' 的特殊写法，其余按 '+' 分割组合键
            if stripped == "+":
                tokens = ["plus"]
            elif stripped.endswith("++"):
                tokens = [t.strip() for t in stripped[:-2].split("+") if t.strip()] + ["plus"]
            else:
                tokens = [t.strip() for t in stripped.split("+") if t.strip()]
        elif isinstance(raw_keys, list):
            if not raw_keys:
                raise ValueError("按键列表 keys 不能为空")
            tokens = [str(k).strip() for k in raw_keys if str(k).strip()]
        else:
            raise TypeError(f"keys 仅支持 str 或 list[str]，当前类型: {type(raw_keys).__name__}")

        if not tokens:
            raise ValueError("未能解析出有效按键名称")

        normalized: List[str] = []
        for token in tokens:
            key_lower = token.lower()
            if key_lower not in VK_CODE_MAP:
                raise ValueError(f"不支持的按键名称: '{token}'，请检查拼写或使用标准键名（如 ctrl, alt, shift, enter, f5, a-z, 0-9）")
            normalized.append(key_lower)
        return normalized

    def _get_cursor_pos(self) -> Tuple[int, int]:
        """获取当前鼠标屏幕坐标"""
        pt = wintypes.POINT()
        self._user32.GetCursorPos(ctypes.byref(pt))
        return int(pt.x), int(pt.y)

    def _execute_mouse_action(self, step_idx: int, action: Dict[str, Any]) -> Dict[str, Any]:
        """执行单步鼠标点击（支持坐标定位、点击次数、间隔及修饰键组合点击）"""
        button = str(action.get("button", "left")).strip().lower()
        if button not in MOUSE_BUTTON_FLAGS:
            raise ValueError(f"步骤 #{step_idx} 不支持的鼠标按键 button='{button}'，可选值: {list(MOUSE_BUTTON_FLAGS.keys())}")

        clicks = int(action.get("clicks", 1))
        interval = float(action.get("interval", 0.1))
        hold_duration = float(action.get("hold_duration", 0.02))
        if clicks < 1:
            raise ValueError(f"步骤 #{step_idx} 点击次数 clicks 必须大于等于 1，当前传入: {clicks}")
        if interval < 0 or hold_duration < 0:
            raise ValueError(f"步骤 #{step_idx} 时间间隔不能为负数")

        x = action.get("x")
        y = action.get("y")
        if (x is None) != (y is None):
            raise ValueError(f"步骤 #{step_idx} 坐标 x 和 y 必须同时提供或同时省略")

        raw_modifiers = action.get("modifiers")
        modifiers = self._parse_key_sequence(raw_modifiers) if raw_modifiers else []

        # 1. 若指定坐标则移动鼠标
        if x is not None and y is not None:
            target_x, target_y = int(x), int(y)
            if not self._user32.SetCursorPos(target_x, target_y):
                raise RuntimeError(f"步骤 #{step_idx} 移动鼠标到 ({target_x}, {target_y}) 失败")
            time.sleep(0.01)
        else:
            target_x, target_y = self._get_cursor_pos()

        combo_desc = f"{'+'.join(modifiers)}+" if modifiers else ""
        self._log(
            "INFO",
            f"[步骤 #{step_idx}] 鼠标模拟 | 动作={combo_desc}{button}点击 | 坐标=({target_x}, {target_y}) | "
            f"次数={clicks} | 间隔={interval}s",
        )

        down_flag, up_flag = MOUSE_BUTTON_FLAGS[button]
        pressed_mods: List[str] = []

        # 2. 使用 try...finally 确保修饰键在任何异常下都能正常抬起，避免卡键
        try:
            for mod in modifiers:
                self._send_inputs([self._build_key_input(mod, is_up=False)])
                pressed_mods.append(mod)
                time.sleep(0.01)

            for i in range(clicks):
                self._send_inputs([self._build_mouse_input(down_flag)])
                if hold_duration > 0:
                    time.sleep(hold_duration)
                self._send_inputs([self._build_mouse_input(up_flag)])

                if i < clicks - 1 and interval > 0:
                    time.sleep(interval)
        finally:
            for mod in reversed(pressed_mods):
                self._send_inputs([self._build_key_input(mod, is_up=True)])
                time.sleep(0.01)

        return {
            "step": step_idx,
            "action_type": "mouse",
            "button": button,
            "modifiers": modifiers,
            "position": [target_x, target_y],
            "clicks": clicks,
            "interval": interval,
        }

    def _execute_key_action(self, step_idx: int, action: Dict[str, Any]) -> Dict[str, Any]:
        """执行单步键盘按键或组合键点击（支持次数与间隔）"""
        raw_keys = action.get("keys") or action.get("key")
        if raw_keys is None:
            raise ValueError(f"步骤 #{step_idx} 缺少按键参数 'keys'（如 'enter' 或 'ctrl+c'）")

        keys = self._parse_key_sequence(raw_keys)
        clicks = int(action.get("clicks", 1))
        interval = float(action.get("interval", 0.1))
        hold_duration = float(action.get("hold_duration", 0.02))

        if clicks < 1:
            raise ValueError(f"步骤 #{step_idx} 按键次数 clicks 必须大于等于 1，当前传入: {clicks}")
        if interval < 0 or hold_duration < 0:
            raise ValueError(f"步骤 #{step_idx} 时间间隔不能为负数")

        combo_label = "+".join(keys)
        self._log(
            "INFO",
            f"[步骤 #{step_idx}] 键盘模拟 | 按键组合='{combo_label}' | 次数={clicks} | 间隔={interval}s",
        )

        # 最后一个键作为触发主键，前面的键作为按住的组合修饰键
        modifiers = keys[:-1]
        trigger_key = keys[-1]

        for i in range(clicks):
            pressed_mods: List[str] = []
            try:
                # 1. 依次按下前置修饰键
                for mod in modifiers:
                    self._send_inputs([self._build_key_input(mod, is_up=False)])
                    pressed_mods.append(mod)
                    time.sleep(0.01)

                # 2. 按下并释放主键
                self._send_inputs([self._build_key_input(trigger_key, is_up=False)])
                if hold_duration > 0:
                    time.sleep(hold_duration)
                self._send_inputs([self._build_key_input(trigger_key, is_up=True)])
            finally:
                # 3. 逆序释放所有已按下的修饰键，防止卡键
                for mod in reversed(pressed_mods):
                    self._send_inputs([self._build_key_input(mod, is_up=True)])
                    time.sleep(0.01)

            if i < clicks - 1 and interval > 0:
                time.sleep(interval)

        return {
            "step": step_idx,
            "action_type": "key",
            "keys": keys,
            "combo": combo_label,
            "clicks": clicks,
            "interval": interval,
        }

    def execute(self, params: Dict[str, Any]) -> Dict[str, Any]:
        """
        执行模拟鼠标点击或按键操作

        :param params: 任务参数字典，支持【单动作模式】或【多动作编排模式 (actions)】
            - actions (list[dict], 可选): 动作序列列表，按顺序执行多个鼠标/键盘动作；不传则按单动作模式读取顶层参数
            - 单动作 / 每个 action 支持的字段:
                - action_type (str): "mouse"（鼠标点击）或 "key"（键盘按键/组合键），默认 "key"
                - clicks (int): 点击/触发次数，默认 1
                - interval (float): 多次点击之间的间隔秒数，默认 0.1
                - hold_duration (float): 单次按下到释放的停留秒数，默认 0.02
                - delay_before (float): 执行该动作前的等待秒数，默认 0
                - delay_after (float): 执行该动作后的等待秒数，默认 0
                - [当 action_type="mouse" 时]:
                    - button (str): "left" / "right" / "middle"，默认 "left"
                    - x (int, 可选): 目标屏幕 X 坐标（不传则在当前鼠标位置点击）
                    - y (int, 可选): 目标屏幕 Y 坐标
                    - modifiers (str | list[str], 可选): 鼠标点击时同时按住的键盘修饰键，如 "ctrl" 或 "ctrl+shift"
                - [当 action_type="key" 时]:
                    - keys (str | list[str]): 按键或组合键，如 "enter"、"f5"、"ctrl+c"、["ctrl", "shift", "s"]
            - verbose (bool): 是否在控制台实时打印运行日志，默认 True
        :return: 标准化字典 {"status": bool, "msg": str, "data": dict}
        """
        self.logs = []
        executed_records: List[Dict[str, Any]] = []

        try:
            if not isinstance(params, dict):
                raise TypeError("输入参数 params 必须为字典类型")

            self.verbose = bool(params.get("verbose", True))
            self._init_win32()

            # 统一组装待执行动作列表（兼容单动作扁平传参 与 actions 列表编排）
            if "actions" in params and params["actions"] is not None:
                action_list = params["actions"]
                if not isinstance(action_list, list) or not action_list:
                    raise ValueError("actions 必须为非空列表")
            else:
                action_list = [params]

            self._log("INFO", f"开始执行模拟输入任务，共 {len(action_list)} 个动作步骤")

            for idx, action in enumerate(action_list, start=1):
                if not isinstance(action, dict):
                    raise TypeError(f"第 {idx} 个动作配置必须为字典类型")

                delay_before = float(action.get("delay_before", 0))
                delay_after = float(action.get("delay_after", 0))
                if delay_before < 0 or delay_after < 0:
                    raise ValueError(f"步骤 #{idx} 等待时间不能为负数")

                if delay_before > 0:
                    time.sleep(delay_before)

                action_type = str(action.get("action_type", "key")).strip().lower()
                if action_type == "mouse":
                    record = self._execute_mouse_action(idx, action)
                elif action_type in {"key", "keyboard"}:
                    record = self._execute_key_action(idx, action)
                else:
                    raise ValueError(f"步骤 #{idx} 不支持的 action_type='{action_type}'，可选值: 'mouse' 或 'key'")

                executed_records.append(record)

                if delay_after > 0:
                    time.sleep(delay_after)

            self._log("INFO", f"模拟输入任务全部完成，共执行 {len(executed_records)} 步")

            return {
                "status": True,
                "msg": "success",
                "data": {
                    "executed_count": len(executed_records),
                    "records": executed_records,
                    "logs": self.logs,
                },
            }

        except Exception as e:
            self._log("ERROR", f"模拟输入中断: {str(e)}")
            return {
                "status": False,
                "msg": f"执行异常: {str(e)}",
                "data": {
                    "executed_records": executed_records,
                    "logs": self.logs,
                    "traceback": traceback.format_exc(),
                },
            }


def start_task(params: dict) -> dict:
    """RPA 平台标准入口函数"""
    processor = InputSimulatorProcessor()
    return processor.execute(params)