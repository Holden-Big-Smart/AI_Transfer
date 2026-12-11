# -*- coding: utf-8 -*-
"""Windows UIA 元素拾取与艺赛旗 EP_CONTROL_PATH 转换引擎（Phase 4）。

支持：
1. comtypes 内存模式加载 UIAutomationCore.dll（设置 comtypes.client.gen_dir = None，兼容 PyInstaller 单文件 exe 与只读环境）；
2. 自动兼容后台工作线程 COM 初始化（CoInitialize / CoUninitialize）；
3. 当 UIA COM 不可用时自动降级为 Win32 ctypes (WindowFromPoint + GetAncestor + GetClassNameW + GetWindowTextW)；
4. 自动对窗口标题与控件名称中的邮箱、长数字账号、盘符路径、密码片段做脱敏，生成安全可入库的艺赛旗 control_path 结构。
"""

import ctypes
from ctypes import wintypes
import os
import re
import sys
from typing import Any, Dict, List, Optional, Tuple


UIA_CONTROL_TYPE_MAP: Dict[int, str] = {
    50000: "Button",
    50001: "Calendar",
    50002: "CheckBox",
    50003: "ComboBox",
    50004: "Edit",
    50005: "Hyperlink",
    50006: "Image",
    50007: "ListItem",
    50008: "List",
    50009: "Menu",
    50010: "MenuBar",
    50011: "MenuItem",
    50012: "ProgressBar",
    50013: "RadioButton",
    50014: "ScrollBar",
    50015: "Slider",
    50016: "Spinner",
    50017: "StatusBar",
    50018: "Tab",
    50019: "TabItem",
    50020: "Text",
    50021: "ToolBar",
    50022: "ToolTip",
    50023: "Tree",
    50024: "TreeItem",
    50025: "Custom",
    50026: "Group",
    50027: "Thumb",
    50028: "DataGrid",
    50029: "DataItem",
    50030: "Document",
    50031: "SplitButton",
    50032: "Window",
    50033: "Pane",
    50034: "Header",
    50035: "HeaderItem",
    50036: "Table",
    50037: "TitleBar",
    50038: "Separator",
}


_RE_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_RE_LONG_DIGITS = re.compile(r"(?<!\d)\d{10,}(?!\d)")
_RE_WIN_PATH = re.compile(r"[A-Za-z]:\\(?:[^\s\\/:*?\"<>|]+\\)*[^\s\\/:*?\"<>|]*")
_RE_SECRET_KV = re.compile(r"(?i)(password|passwd|pwd|secret|token)\s*([:=])\s*\S+")

_DPI_MODE_CACHE: Optional[str] = None


def enable_windows_dpi_awareness() -> str:
    """启用 Windows Per-Monitor DPI 感知，避免高分屏 125%/150%/200% 缩放导致拾取偏移。"""
    global _DPI_MODE_CACHE
    if _DPI_MODE_CACHE is not None:
        return _DPI_MODE_CACHE
    if sys.platform != "win32":
        _DPI_MODE_CACHE = "non_windows"
        return _DPI_MODE_CACHE

    # 1) Windows 10 1703+: SetProcessDpiAwarenessContext(-4) == PER_MONITOR_AWARE_V2
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        if hasattr(user32, "SetProcessDpiAwarenessContext"):
            if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
                _DPI_MODE_CACHE = "per_monitor_v2"
                return _DPI_MODE_CACHE
    except Exception:
        pass

    # 2) Windows 8.1+: shcore.SetProcessDpiAwareness(2) == PROCESS_PER_MONITOR_DPI_AWARE
    try:
        shcore = ctypes.WinDLL("shcore", use_last_error=True)
        if hasattr(shcore, "SetProcessDpiAwareness"):
            hr = shcore.SetProcessDpiAwareness(2)
            # S_OK (0) 或 E_ACCESSDENIED (-2147024891 / 0x80070005 表示已设置过)
            if hr == 0 or hr == -2147024891:
                _DPI_MODE_CACHE = "per_monitor_v1"
                return _DPI_MODE_CACHE
    except Exception:
        pass

    # 3) Vista+ fallback: SetProcessDPIAware
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.SetProcessDPIAware()
        _DPI_MODE_CACHE = "system_dpi"
        return _DPI_MODE_CACHE
    except Exception:
        _DPI_MODE_CACHE = "unknown"
        return _DPI_MODE_CACHE


def is_process_elevated() -> bool:
    """检测当前拾取代理是否以管理员权限运行（仅 Windows 有效）。"""
    if sys.platform != "win32":
        return False
    try:
        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        return bool(shell32.IsUserAnAdmin())
    except Exception:
        return False


def check_target_process_elevation(pid: int) -> Dict[str, Any]:
    """检测目标进程是否高权限运行，预判 Windows UIPI 跨权限拾取阻断并生成友好告警。"""
    agent_elevated = is_process_elevated()
    result: Dict[str, Any] = {
        "agent_elevated": agent_elevated,
        "target_elevated": None,
        "uipi_blocked": False,
        "warning": "",
    }
    if sys.platform != "win32" or not pid or pid <= 0 or agent_elevated:
        return result

    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    TOKEN_QUERY = 0x0008
    TOKEN_ELEVATION = 20
    ERROR_ACCESS_DENIED = 5

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)

    proc_handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, wintypes.DWORD(pid))
    if not proc_handle:
        last_err = ctypes.get_last_error()
        if last_err == ERROR_ACCESS_DENIED:
            result["target_elevated"] = True
            result["uipi_blocked"] = True
            result["warning"] = (
                "目标窗口以管理员权限（或受保护进程）运行，当前普通权限拾取器受 Windows UIPI 隔离限制，"
                "建议右键「以管理员身份运行」DCM_RemoteAgent 后重新拾取。"
            )
        return result

    token_handle = wintypes.HANDLE()
    try:
        if not advapi32.OpenProcessToken(proc_handle, TOKEN_QUERY, ctypes.byref(token_handle)):
            return result
        try:
            elevation = wintypes.DWORD(0)
            ret_len = wintypes.DWORD(0)
            ok = advapi32.GetTokenInformation(
                token_handle,
                TOKEN_ELEVATION,
                ctypes.byref(elevation),
                ctypes.sizeof(elevation),
                ctypes.byref(ret_len),
            )
            if ok:
                target_high = bool(elevation.value)
                result["target_elevated"] = target_high
                if target_high and not agent_elevated:
                    result["uipi_blocked"] = True
                    result["warning"] = (
                        "目标窗口处于管理员提权状态，当前拾取器为普通权限（受 Windows UIPI 限制可能无法写入或深度取树），"
                        "建议「以管理员身份运行」DCM_RemoteAgent。"
                    )
        finally:
            kernel32.CloseHandle(token_handle)
    except Exception:
        pass
    finally:
        kernel32.CloseHandle(proc_handle)

    return result


def sanitize_text_for_uia(text: str) -> Tuple[str, List[str]]:
    """对拾取到的窗口标题/控件文本执行轻量敏感信息脱敏。"""
    raw = str(text or "")
    if not raw:
        return "", []

    warnings: List[str] = []
    out = raw

    if _RE_SECRET_KV.search(out):
        out = _RE_SECRET_KV.sub(r"\1\2{{secret}}", out)
        warnings.append("密码/Token 片段已替换为 {{secret}}")

    if _RE_EMAIL.search(out):
        out = _RE_EMAIL.sub("{{email}}", out)
        warnings.append("邮箱地址已替换为 {{email}}")

    if _RE_WIN_PATH.search(out):
        out = _RE_WIN_PATH.sub("{{path}}", out)
        warnings.append("本地盘符路径已替换为 {{path}}")

    if _RE_LONG_DIGITS.search(out):
        out = _RE_LONG_DIGITS.sub("{{account}}", out)
        warnings.append("长数字账号/证件号已替换为 {{account}}")

    return out, warnings


def normalize_control_type(raw_type: Any) -> str:
    if isinstance(raw_type, int):
        return UIA_CONTROL_TYPE_MAP.get(raw_type, f"Control_{raw_type}")
    s = str(raw_type or "").strip()
    if s.isdigit():
        return UIA_CONTROL_TYPE_MAP.get(int(s), f"Control_{s}")
    return s or "Custom"


def build_isearch_control_path(
    chain: List[Dict[str, Any]],
    process_name: str = "",
) -> Tuple[List[Dict[str, Any]], List[str]]:
    """将从顶层窗口到目标控件的节点链清洗为艺赛旗 EP_CONTROL_PATH 标准列表。"""
    path_nodes: List[Dict[str, Any]] = []
    all_warnings: List[str] = []

    for idx, node in enumerate(chain):
        if not isinstance(node, dict):
            continue
        raw_name = str(node.get("Name") or node.get("name") or "")
        safe_name, warns = sanitize_text_for_uia(raw_name)
        for w in warns:
            if w not in all_warnings:
                all_warnings.append(w)

        entry: Dict[str, Any] = {
            "ControlType": normalize_control_type(node.get("ControlType") or node.get("control_type")),
            "ClassName": str(node.get("ClassName") or node.get("class_name") or "").strip(),
            "AutomationId": str(node.get("AutomationId") or node.get("automation_id") or "").strip(),
            "Name": safe_name.strip()[:120],
            "FrameworkId": str(node.get("FrameworkId") or node.get("framework_id") or "").strip(),
            "Index": int(node.get("Index") if node.get("Index") is not None else 0),
        }
        if idx == 0 and process_name:
            entry["ProcessName"] = process_name.strip()
        path_nodes.append(entry)

    return path_nodes, all_warnings


def format_captured_payload(
    *,
    chain: List[Dict[str, Any]],
    process_name: str,
    window_class: str,
    window_title: str,
    bounding_rect: Optional[Dict[str, int]] = None,
    capture_backend: str = "uia",
    dpi_awareness: str = "",
    agent_elevated: bool = False,
    elevation_warning: str = "",
) -> Dict[str, Any]:
    """将采集的控件树格式化为前后端通用 Element Payload。"""
    safe_win_title, win_warns = sanitize_text_for_uia(window_title)
    control_path, node_warns = build_isearch_control_path(chain, process_name=process_name)
    warnings: List[str] = []
    for w in win_warns + node_warns:
        if w not in warnings:
            warnings.append(w)

    leaf = control_path[-1] if control_path else {
        "ControlType": "Custom",
        "ClassName": window_class,
        "AutomationId": "",
        "Name": safe_win_title,
        "FrameworkId": "",
        "Index": 0,
    }
    ctrl_type = str(leaf.get("ControlType") or "Custom")
    leaf_label = str(leaf.get("Name") or leaf.get("AutomationId") or leaf.get("ClassName") or ctrl_type).strip()
    leaf_label_clean = re.sub(r"[\r\n\t]+", " ", leaf_label)[:28]
    el_name = f"{ctrl_type}_{leaf_label_clean}" if leaf_label_clean else f"{ctrl_type}_控件"

    notes_parts = [f"拾取引擎: {capture_backend}", f"控件类型: {ctrl_type}"]
    if dpi_awareness:
        notes_parts.append(f"DPI: {dpi_awareness}")
    if leaf.get("AutomationId"):
        notes_parts.append(f"AutomationId: {leaf['AutomationId']}")
    if leaf.get("ClassName"):
        notes_parts.append(f"ClassName: {leaf['ClassName']}")
    if elevation_warning:
        notes_parts.append(f"权限提示: {elevation_warning}")
    if warnings:
        notes_parts.append("已脱敏: " + "；".join(warnings))

    return {
        "name": el_name[:100],
        "process_name": (process_name or "")[:100],
        "window_class": (window_class or "")[:120],
        "window_title": safe_win_title[:200],
        "control_type": ctrl_type,
        "automation_id": str(leaf.get("AutomationId") or ""),
        "framework_id": str(leaf.get("FrameworkId") or ""),
        "bounding_rect": bounding_rect or {"left": 0, "top": 0, "right": 0, "bottom": 0},
        "control_path": control_path,
        "notes": " | ".join(notes_parts)[:500],
        "sanitized_warnings": warnings,
        "capture_backend": capture_backend,
        "dpi_awareness": dpi_awareness,
        "agent_elevated": agent_elevated,
        "elevation_warning": elevation_warning,
    }


def _get_process_name_by_pid(pid: int) -> str:
    if sys.platform != "win32" or not pid or pid <= 0:
        return ""
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, wintypes.DWORD(pid))
    if not handle:
        return ""
    try:
        buf_len = wintypes.DWORD(512)
        buf = ctypes.create_unicode_buffer(512)
        ok = kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(buf_len))
        if ok and buf.value:
            return os.path.basename(buf.value)
        return ""
    finally:
        kernel32.CloseHandle(handle)


def _compute_sibling_index(walker: Any, parent: Any, target_el: Any, cli: Any, target_ctype: Any) -> int:
    if parent is None:
        return 0
    try:
        child = walker.GetFirstChildElement(parent)
        idx = 0
        while child is not None:
            try:
                if cli.CompareElements(child, target_el):
                    return idx
            except Exception:
                pass
            try:
                if child.CurrentControlType == target_ctype:
                    idx += 1
            except Exception:
                pass
            child = walker.GetNextSiblingElement(child)
    except Exception:
        return 0
    return 0


def _capture_via_uia_com(x: int, y: int) -> Dict[str, Any]:
    import comtypes
    import comtypes.client

    # 关键：禁用磁盘 codegen，防止冻结 exe 或只读 site-packages 目录报 PermissionError
    comtypes.client.gen_dir = None
    comtypes.CoInitialize()
    try:
        uia = comtypes.client.GetModule("UIAutomationCore.dll")
        cli = comtypes.client.CreateObject(
            "{ff48dba4-60ef-4201-aa87-54103eef594e}",
            interface=uia.IUIAutomation,
        )
        root = cli.GetRootElement()
        walker = cli.ControlViewWalker

        el = cli.ElementFromPoint(wintypes.POINT(int(x), int(y)))
        if el is None:
            raise RuntimeError("UIA ElementFromPoint 返回空控件")

        chain_bottom_up: List[Dict[str, Any]] = []
        raw_elements: List[Any] = []
        cur = el
        max_depth = 16

        for _ in range(max_depth):
            if cur is None:
                break
            try:
                is_root = cli.CompareElements(cur, root)
            except Exception:
                is_root = False
            cls_name = ""
            try:
                cls_name = cur.CurrentClassName or ""
            except Exception:
                cls_name = ""
            if (is_root or cls_name == "#32769") and len(chain_bottom_up) > 0:
                break

            try:
                name_val = cur.CurrentName or ""
            except Exception:
                name_val = ""
            try:
                aid_val = cur.CurrentAutomationId or ""
            except Exception:
                aid_val = ""
            try:
                ctype_val = cur.CurrentControlType
            except Exception:
                ctype_val = 50025
            try:
                fw_val = cur.CurrentFrameworkId or ""
            except Exception:
                fw_val = ""
            try:
                pid_val = int(cur.CurrentProcessId or 0)
            except Exception:
                pid_val = 0

            raw_elements.append(cur)
            chain_bottom_up.append(
                {
                    "ControlType": ctype_val,
                    "ClassName": cls_name,
                    "AutomationId": aid_val,
                    "Name": name_val or ("桌面" if (is_root or cls_name == "#32769") else ""),
                    "FrameworkId": fw_val,
                    "ProcessId": pid_val,
                    "Index": 0,
                }
            )

            if is_root or cls_name == "#32769":
                break

            try:
                parent = walker.GetParentElement(cur)
            except Exception:
                parent = None
            cur = parent

        if not chain_bottom_up:
            raise RuntimeError("未能回溯到有效桌面窗口节点")

        # 为节点计算同类型兄弟下标（提升定位精准度）
        for i, item in enumerate(chain_bottom_up):
            parent_el = raw_elements[i + 1] if (i + 1) < len(raw_elements) else root
            if parent_el is not None:
                try:
                    if cli.CompareElements(raw_elements[i], root):
                        item["Index"] = 0
                        continue
                except Exception:
                    pass
            item["Index"] = _compute_sibling_index(
                walker, parent_el, raw_elements[i], cli, item["ControlType"]
            )

        chain_top_down = list(reversed(chain_bottom_up))
        top_win = chain_top_down[0]
        leaf_pid = int(chain_bottom_up[0].get("ProcessId") or top_win.get("ProcessId") or 0)
        process_name = _get_process_name_by_pid(leaf_pid)
        elev_info = check_target_process_elevation(leaf_pid)

        rect_obj = {"left": 0, "top": 0, "right": 0, "bottom": 0}
        try:
            r = el.CurrentBoundingRectangle
            rect_obj = {
                "left": int(r.left),
                "top": int(r.top),
                "right": int(r.right),
                "bottom": int(r.bottom),
            }
        except Exception:
            pass

        return format_captured_payload(
            chain=chain_top_down,
            process_name=process_name,
            window_class=str(top_win.get("ClassName") or ""),
            window_title=str(top_win.get("Name") or ""),
            bounding_rect=rect_obj,
            capture_backend="UIA COM",
            dpi_awareness=enable_windows_dpi_awareness(),
            agent_elevated=bool(elev_info.get("agent_elevated")),
            elevation_warning=str(elev_info.get("warning") or ""),
        )
    finally:
        try:
            comtypes.CoUninitialize()
        except Exception:
            pass


def _capture_via_win32_fallback(x: int, y: int) -> Dict[str, Any]:
    if sys.platform != "win32":
        raise RuntimeError("Win32 控件拾取仅支持 Windows 系统")
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    GA_ROOT = 2

    hwnd = user32.WindowFromPoint(wintypes.POINT(int(x), int(y)))
    if not hwnd:
        hwnd = user32.GetDesktopWindow()
    if not hwnd:
        raise RuntimeError("WindowFromPoint 未命中任何窗口")

    root_hwnd = user32.GetAncestor(hwnd, GA_ROOT) or hwnd

    def _win_text(h: Any) -> str:
        buf = ctypes.create_unicode_buffer(512)
        user32.GetWindowTextW(h, buf, 512)
        return buf.value or ""

    def _win_class(h: Any) -> str:
        buf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(h, buf, 256)
        return buf.value or ""

    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    process_name = _get_process_name_by_pid(int(pid.value))
    elev_info = check_target_process_elevation(int(pid.value))

    win_class = _win_class(root_hwnd)
    win_title = _win_text(root_hwnd)
    ctrl_class = _win_class(hwnd)
    ctrl_text = _win_text(hwnd)

    rect = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    rect_obj = {
        "left": int(rect.left),
        "top": int(rect.top),
        "right": int(rect.right),
        "bottom": int(rect.bottom),
    }

    chain: List[Dict[str, Any]] = [
        {
            "ControlType": "Window",
            "ClassName": win_class,
            "AutomationId": "",
            "Name": win_title,
            "FrameworkId": "Win32",
            "Index": 0,
        }
    ]
    if hwnd != root_hwnd:
        chain.append(
            {
                "ControlType": "Pane",
                "ClassName": ctrl_class,
                "AutomationId": "",
                "Name": ctrl_text,
                "FrameworkId": "Win32",
                "Index": 0,
            }
        )

    return format_captured_payload(
        chain=chain,
        process_name=process_name,
        window_class=win_class,
        window_title=win_title,
        bounding_rect=rect_obj,
        capture_backend="Win32 Fallback",
        dpi_awareness=enable_windows_dpi_awareness(),
        agent_elevated=bool(elev_info.get("agent_elevated")),
        elevation_warning=str(elev_info.get("warning") or ""),
    )


def capture_element_at_point(x: int, y: int) -> Dict[str, Any]:
    """抓取指定屏幕物理坐标 (x, y) 处的 UI 控件信息并转为艺赛旗兼容结构。"""
    if sys.platform != "win32":
        raise RuntimeError("UIA 元素拾取仅支持 Windows 系统")
    enable_windows_dpi_awareness()
    try:
        return _capture_via_uia_com(x, y)
    except Exception:
        return _capture_via_win32_fallback(x, y)


def capture_element_at_cursor() -> Dict[str, Any]:
    """读取当前鼠标指针位置并抓取其下方的 UI 控件信息。"""
    if sys.platform != "win32":
        raise RuntimeError("UIA 元素拾取仅支持 Windows 系统")
    enable_windows_dpi_awareness()
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    pt = wintypes.POINT()
    if not user32.GetCursorPos(ctypes.byref(pt)):
        raise RuntimeError("GetCursorPos 获取鼠标坐标失败")
    payload = capture_element_at_point(int(pt.x), int(pt.y))
    payload["cursor_pos"] = {"x": int(pt.x), "y": int(pt.y)}
    return payload
