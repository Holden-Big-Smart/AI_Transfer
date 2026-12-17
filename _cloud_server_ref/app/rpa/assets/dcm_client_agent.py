# -*- coding: utf-8 -*-
"""DCM 客户机免安装绿色代理（基于艺赛旗自带 ISRPA\\Python\\pythons.exe 3.8 运行）。

设计目标：
1. 单文件纯标准库 + ISRPA 预装库（websockets/psutil/PIL/win32gui/win32process），客户机零安装。
2. 主动反向连接云端网关 wss://<domain>/api/rpa/ws/client-agent（携带 Bearer Token）。
3. 支持能力：
   - env_probe: 目标客户机环境探测（OS/锁屏/ISRPA/预装包/Office/自定义业务应用/目录与磁盘/可见窗口）
   - screenshot: 受控桌面 JPEG 截图回传（供 AI 诊断业务界面状态）
   - inspect_windows: 可见顶层窗口与进程枚举
   - studio_status / open_studio: RPAStudio.exe 运行状态探测与受控拉起
   - sync_project: 原生 Project.pro/.seq 工程直推覆盖（Studio 运行防呆保护 + 覆盖前自动 ZIP 备份 + 保留本地 config.ini）
   - list_dir / run_python: 目录查看与基于 ISRPA pythons.exe 的受控探测脚本执行

严格兼容 Python 3.8+。
"""

import argparse
import asyncio
import base64
import configparser
import ctypes
from datetime import datetime
import getpass
import glob
import importlib.util
import inspect
import io
import json
import os
import platform
import re
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any, Dict, List, Optional, Set, Tuple
from urllib.parse import urlencode, urlparse, urlunparse
import zipfile

DEFAULT_AGENT_SERVER_URL = "wss://www.dacsmy.online:8443/api/rpa/ws/client-agent"
HEARTBEAT_INTERVAL_SEC = 15
RECONNECT_DELAY_SEC = 5

_DEFAULT_ISRPA_CANDIDATES = (
    r"D:\Program Files (x86)\ISRPA",
    r"C:\Program Files (x86)\ISRPA",
    r"D:\Program Files\ISRPA",
    r"C:\Program Files\ISRPA",
    r"D:\ISRPA",
    r"C:\ISRPA",
)

_PROBE_PACKAGES = (
    "websockets",
    "psutil",
    "PIL",
    "win32com",
    "win32gui",
    "win32process",
    "uiautomation",
    "comtypes",
    "openpyxl",
    "requests",
    "ubpa",
    "iresource",
)


def _win_subprocess_kwargs() -> Dict[str, Any]:
    if sys.platform == "win32":
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)}
    return {}


_RPC_EXEC_LOCK = threading.Lock()
_ACTIVE_RUN_LOCK = threading.Lock()
_ACTIVE_RUN_STATE: Dict[str, Any] = {
    "active": False,
    "cancel_event": threading.Event(),
    "engine": "",
    "proc": None,
    "studio_hwnd": 0,
    "target_dir": "",
}
_STUDIO_LAUNCH_LOCK = threading.Lock()
_LAST_STUDIO_LAUNCH_MONO: float = 0.0
_LAST_STUDIO_LAUNCH_PRO: str = ""


def _sanitize_agent_id(raw: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9._-]+", "_", (raw or "").strip()).strip("._-")
    return (clean or "client_host")[:64]


def _get_screen_info() -> Tuple[int, int, Optional[int]]:
    """返回 (screen_width, screen_height, is_screen_locked: 1/0/None)。"""
    if sys.platform != "win32":
        return 0, 0, None
    try:
        user32 = ctypes.windll.user32
        w = int(user32.GetSystemMetrics(0) or 0)
        h = int(user32.GetSystemMetrics(1) or 0)
        locked: Optional[int] = None
        try:
            hdesk = user32.OpenInputDesktop(0, False, 0x0001)
            if not hdesk:
                locked = 1
            else:
                user32.CloseDesktop(hdesk)
                locked = 0
        except Exception:
            locked = None
        return w, h, locked
    except Exception:
        return 0, 0, None


def _list_running_processes() -> List[Dict[str, Any]]:
    """枚举当前运行进程清单（优先 psutil，兜底 tasklist）。"""
    procs: List[Dict[str, Any]] = []
    try:
        import psutil  # type: ignore

        for proc in psutil.process_iter(["pid", "name", "exe"]):
            try:
                info = proc.info
                procs.append(
                    {
                        "pid": int(info.get("pid") or 0),
                        "name": str(info.get("name") or ""),
                        "exe": str(info.get("exe") or ""),
                    }
                )
            except Exception:
                continue
        return procs
    except Exception:
        pass

    if sys.platform == "win32":
        try:
            out = subprocess.check_output(
                ["tasklist", "/FO", "CSV", "/NH"],
                stderr=subprocess.DEVNULL,
                **_win_subprocess_kwargs(),
            ).decode("utf-8", errors="replace")
            for line in out.splitlines():
                parts = [p.strip('"') for p in line.split('","')]
                if len(parts) >= 2:
                    pid_val = 0
                    try:
                        pid_val = int(parts[1])
                    except Exception:
                        pid_val = 0
                    procs.append({"pid": pid_val, "name": parts[0], "exe": ""})
        except Exception:
            pass
    return procs


def _first_existing_path(root: str, rel_candidates: Tuple[Tuple[str, ...], ...]) -> str:
    if not root:
        return ""
    for parts in rel_candidates:
        cand = os.path.join(root, *parts)
        if os.path.isfile(cand):
            return cand
    return ""


def _find_isrpa_root(custom_dir: str = "") -> str:
    candidates: List[str] = []
    if custom_dir and custom_dir.strip():
        candidates.append(custom_dir.strip())
    env_dir = os.environ.get("ISRPA_HOME", "").strip()
    if env_dir:
        candidates.append(env_dir)

    # 若当前由 ...\ISRPA\Python\pythons.exe 启动，直接上溯两级识别
    try:
        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        parent = os.path.dirname(exe_dir)
        if any(
            os.path.exists(os.path.join(parent, *rel))
            for rel in (
                ("Studio", "RPAStudio.exe"),
                ("RPAStudio.exe",),
                ("RPAShortcut.exe",),
                ("RPAExecutor.exe",),
                ("RPAPlayer.exe",),
            )
        ):
            candidates.append(parent)
    except Exception:
        pass

    for c in _DEFAULT_ISRPA_CANDIDATES:
        candidates.append(c)

    for cand in candidates:
        if cand and os.path.isdir(cand):
            if any(
                os.path.exists(os.path.join(cand, *rel))
                for rel in (
                    ("Studio", "RPAStudio.exe"),
                    ("RPAStudio.exe",),
                    ("RPAShortcut.exe",),
                    ("RPAExecutor.exe",),
                    ("RPAPlayer.exe",),
                    ("Python", "pythons.exe"),
                )
            ):
                return os.path.abspath(cand)
    return ""


def detect_isrpa_installation(custom_dir: str = "") -> Dict[str, Any]:
    """探测客户机艺赛旗设计器（含 Studio\\RPAStudio.exe 与 RPAShortcut.exe）、机器人与内置 Python 状态。"""
    root = _find_isrpa_root(custom_dir)
    studio_exe = _first_existing_path(
        root,
        (
            ("Studio", "RPAStudio.exe"),
            ("RPAStudio.exe",),
            ("bin", "RPAStudio.exe"),
        ),
    )
    shortcut_exe = _first_existing_path(
        root,
        (
            ("RPAShortcut.exe",),
            ("Studio", "RPAShortcut.exe"),
        ),
    )
    player_exe = _first_existing_path(
        root,
        (
            ("Robot", "RPAAssistRobot.exe"),
            ("RPAExecutor.exe",),
            ("RPAPlayer.exe",),
        ),
    )
    python_exe = _first_existing_path(root, (("Python", "pythons.exe"),))

    procs = _list_running_processes()
    lower_names = {str(p.get("name") or "").lower() for p in procs}
    studio_running = "rpastudio.exe" in lower_names
    studio_launching = "rpashortcut.exe" in lower_names
    player_running = (
        "rpaplayer.exe" in lower_names
        or "rpaexec.exe" in lower_names
        or "rpaassistrobot.exe" in lower_names
    )

    pkg_status: Dict[str, bool] = {}
    for mod_name in _PROBE_PACKAGES:
        try:
            pkg_status[mod_name] = importlib.util.find_spec(mod_name) is not None
        except Exception:
            pkg_status[mod_name] = False

    return {
        "installed": bool(root),
        "root_dir": root,
        "studio_exe": studio_exe,
        "shortcut_exe": shortcut_exe,
        "player_exe": player_exe,
        "python_exe": python_exe if python_exe else sys.executable,
        "studio_running": studio_running,
        "studio_launching": studio_launching,
        "player_running": player_running,
        "packages": pkg_status,
    }


def inspect_visible_windows(limit: int = 40) -> List[Dict[str, Any]]:
    """枚举当前桌面可见顶层窗口（用于环境核验与元素排查）。"""
    if sys.platform != "win32":
        return []
    results: List[Dict[str, Any]] = []
    try:
        import win32gui  # type: ignore
        import win32process  # type: ignore
    except Exception:
        return results

    pid_name_map: Dict[int, str] = {}
    for p in _list_running_processes():
        pid_val = int(p.get("pid") or 0)
        if pid_val > 0 and p.get("name"):
            pid_name_map[pid_val] = str(p["name"])

    def _enum_cb(hwnd: int, _ctx: Any) -> bool:
        try:
            if not win32gui.IsWindowVisible(hwnd):
                return True
            title = str(win32gui.GetWindowText(hwnd) or "").strip()
            if not title:
                return True
            cls_name = str(win32gui.GetClassName(hwnd) or "").strip()
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            results.append(
                {
                    "hwnd": int(hwnd),
                    "pid": int(pid),
                    "process_name": pid_name_map.get(int(pid), ""),
                    "window_class": cls_name,
                    "title": title[:180],
                }
            )
        except Exception:
            pass
        return True

    try:
        win32gui.EnumWindows(_enum_cb, None)
    except Exception:
        return []
    return results[: max(1, min(int(limit or 40), 100))]


def capture_desktop_screenshot(max_width: int = 1440, quality: int = 75) -> Dict[str, Any]:
    """抓取当前客户机桌面截图并返回 JPEG Base64。"""
    try:
        from PIL import Image, ImageGrab  # type: ignore
    except Exception as exc:
        return {"ok": False, "error": f"当前 Python 环境缺少 PIL/Pillow 截图依赖: {exc}"}

    try:
        img = ImageGrab.grab()
        orig_w, orig_h = img.size
        target_max_w = max(320, min(int(max_width or 1440), 2560))
        if orig_w > target_max_w:
            ratio = float(target_max_w) / float(orig_w)
            new_h = max(1, int(orig_h * ratio))
            resample = getattr(getattr(Image, "Resampling", Image), "LANCZOS", Image.ANTIALIAS)
            img = img.resize((target_max_w, new_h), resample)
        if img.mode != "RGB":
            img = img.convert("RGB")
        buf = io.BytesIO()
        q = max(30, min(int(quality or 75), 95))
        img.save(buf, format="JPEG", quality=q, optimize=True)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        w, h = img.size
        return {
            "ok": True,
            "mime_type": "image/jpeg",
            "width": w,
            "height": h,
            "bytes": len(buf.getvalue()),
            "image_base64": b64,
        }
    except Exception as exc:
        return {"ok": False, "error": f"桌面截图失败（可能处于锁屏/无交互桌面）: {exc}"}


def _check_path_access(raw_path: str) -> Dict[str, Any]:
    clean = (raw_path or "").strip()
    if not clean:
        return {"path": "", "exists": False, "is_dir": False, "writable": False}
    exists = os.path.exists(clean)
    is_dir = os.path.isdir(clean)
    writable = False
    free_gb: Optional[float] = None
    probe_target = clean if is_dir else os.path.dirname(os.path.abspath(clean))
    if os.path.isdir(probe_target):
        writable = os.access(probe_target, os.W_OK)
        try:
            usage = shutil.disk_usage(probe_target)
            free_gb = round(float(usage.free) / (1024.0 ** 3), 2)
        except Exception:
            free_gb = None
    return {
        "path": clean,
        "exists": exists,
        "is_dir": is_dir,
        "writable": writable,
        "has_project_pro": os.path.exists(os.path.join(clean, "Project.pro")) if is_dir else False,
        "free_gb": free_gb,
    }


def run_env_probe(params: Dict[str, Any], custom_isrpa_dir: str = "") -> Dict[str, Any]:
    """执行客户机全量环境探测（主机、ISRPA、Office/目标软件、目录权限、可见窗口与诊断建议）。"""
    isrpa_info = detect_isrpa_installation(custom_isrpa_dir)
    procs = _list_running_processes()
    proc_names = [str(p.get("name") or "") for p in procs]
    proc_lower = {p.lower() for p in proc_names if p}
    windows = inspect_visible_windows(limit=40)

    screen_w, screen_h, is_locked = _get_screen_info()
    try:
        user_name = getpass.getuser()
    except Exception:
        user_name = os.environ.get("USERNAME") or os.environ.get("USER") or ""

    host_info = {
        "hostname": socket.gethostname(),
        "os": platform.system(),
        "os_version": platform.version(),
        "os_release": platform.release(),
        "architecture": platform.machine(),
        "username": user_name,
        "python_version": platform.python_version(),
        "screen_width": screen_w,
        "screen_height": screen_h,
        "is_screen_locked": is_locked,
    }

    # 检查常用 Office / 浏览器组件
    def _has_outlook_or_excel_com(prog_id: str) -> Optional[bool]:
        if sys.platform != "win32":
            return None
        try:
            import winreg  # type: ignore

            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, prog_id):
                return True
        except Exception:
            return False

    outlook_running = "outlook.exe" in proc_lower
    excel_running = "excel.exe" in proc_lower
    outlook_registered = _has_outlook_or_excel_com("Outlook.Application")
    excel_registered = _has_outlook_or_excel_com("Excel.Application")

    # 检查用户指定的业务系统/进程关键词（如 ["ADSR", "OUTLOOK.EXE"]）
    raw_target_apps = params.get("target_apps") or []
    target_apps_result: List[Dict[str, Any]] = []
    for app_item in raw_target_apps:
        kw = str(app_item or "").strip()
        if not kw:
            continue
        kw_low = kw.lower()
        matched_procs = [p for p in proc_names if kw_low in p.lower()][:5]
        matched_wins = [
            w for w in windows
            if kw_low in str(w.get("title") or "").lower()
            or kw_low in str(w.get("process_name") or "").lower()
        ][:5]
        target_apps_result.append(
            {
                "name": kw,
                "running": bool(matched_procs or matched_wins),
                "matched_processes": matched_procs,
                "matched_windows": [str(w.get("title") or "") for w in matched_wins],
            }
        )

    # 检查目标路径与项目目录
    pro_dir = str(params.get("pro_dir") or "").strip()
    pro_dir_check = _check_path_access(pro_dir) if pro_dir else None

    target_paths_result: List[Dict[str, Any]] = []
    for tp in params.get("target_paths") or []:
        tp_str = str(tp or "").strip()
        if tp_str:
            target_paths_result.append(_check_path_access(tp_str))

    summary_checks: List[Dict[str, str]] = []
    if isrpa_info["installed"]:
        summary_checks.append(
            {
                "id": "isrpa_install",
                "title": "艺赛旗 ISRPA 客户端检测",
                "status": "ok",
                "detail": f"已定位安装目录 {isrpa_info['root_dir']}",
            }
        )
    else:
        summary_checks.append(
            {
                "id": "isrpa_install",
                "title": "艺赛旗 ISRPA 客户端检测",
                "status": "warn",
                "detail": "未在默认路径探测到 ISRPA，若安装于自定义路径请使用 --isrpa-dir 指定",
            }
        )

    if isrpa_info["studio_running"]:
        summary_checks.append(
            {
                "id": "studio_lock",
                "title": "设计器运行状态",
                "status": "warn",
                "detail": "检测到 RPAStudio.exe 正在运行：写回原生工程前须先在设计器内保存并关闭，避免占用冲突或未热刷新",
            }
        )
    else:
        summary_checks.append(
            {
                "id": "studio_lock",
                "title": "设计器运行状态",
                "status": "ok",
                "detail": "RPAStudio.exe 当前未占用工程目录，可安全直推覆盖",
            }
        )

    if is_locked == 1:
        summary_checks.append(
            {
                "id": "screen_lock",
                "title": "桌面锁屏状态",
                "status": "warn",
                "detail": "当前会话桌面处于锁屏或非交互态，UIA 拾取与截图可能受限",
            }
        )

    for ta in target_apps_result:
        summary_checks.append(
            {
                "id": f"app_{ta['name']}",
                "title": f"目标业务应用: {ta['name']}",
                "status": "ok" if ta["running"] else "warn",
                "detail": (
                    f"已检测到进程/窗口: {', '.join(ta['matched_processes'] or ta['matched_windows'])}"
                    if ta["running"]
                    else "当前未检测到对应运行进程或可见窗口（若需后台拉起请确认启动路径）"
                ),
            }
        )

    if pro_dir_check:
        summary_checks.append(
            {
                "id": "pro_dir",
                "title": f"工程目录: {pro_dir}",
                "status": "ok" if pro_dir_check["writable"] else "warn",
                "detail": (
                    f"{'已存在工程' if pro_dir_check['has_project_pro'] else '目录可用/可自动创建'}，磁盘可用 {pro_dir_check.get('free_gb') or '?'} GB"
                    if pro_dir_check["writable"]
                    else "目标工程目录上级路径当前不可写或尚未就绪"
                ),
            }
        )

    for tp_res in target_paths_result:
        summary_checks.append(
            {
                "id": f"path_{tp_res['path']}",
                "title": f"业务路径: {tp_res['path']}",
                "status": "ok" if tp_res["exists"] else "warn",
                "detail": (
                    f"路径存在（{'目录' if tp_res['is_dir'] else '文件'}，{'可写' if tp_res['writable'] else '只读'}）"
                    if tp_res["exists"]
                    else "该业务路径当前不存在，请核对客户机盘符或目录结构"
                ),
            }
        )

    if outlook_registered is False:
        summary_checks.append(
            {
                "id": "outlook_com",
                "title": "Outlook Classic COM 组件",
                "status": "warn",
                "detail": "注册表未检测到 Outlook.Application（若流程涉及 Outlook 请确认经典版 Outlook 已安装并配置邮箱账户）",
            }
        )
    elif outlook_registered is True:
        summary_checks.append(
            {
                "id": "outlook_com",
                "title": "Outlook Classic COM 组件",
                "status": "ok",
                "detail": f"COM 组件已就绪（当前{'运行中' if outlook_running else '未运行，可由流程拉起'}）",
            }
        )

    return {
        "ok": True,
        "probed_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "host": host_info,
        "isrpa": isrpa_info,
        "office_and_apps": {
            "outlook": {"registered": outlook_registered, "running": outlook_running},
            "excel": {"registered": excel_registered, "running": excel_running},
            "browser_running": {
                "chrome": "chrome.exe" in proc_lower,
                "msedge": "msedge.exe" in proc_lower,
            },
            "target_apps": target_apps_result,
        },
        "pro_dir_check": pro_dir_check,
        "target_paths": target_paths_result,
        "visible_windows": windows,
        "summary_checks": summary_checks,
    }


def _safe_rel_zip_member(raw_name: str) -> str:
    clean = str(raw_name or "").replace("\\", "/").lstrip("/")
    if not clean or clean.endswith("/"):
        return ""
    parts = [p for p in clean.split("/") if p and p != "."]
    if not parts or any(p == ".." for p in parts) or ":" in parts[0]:
        raise ValueError(f"检测到不安全的压缩包路径: {raw_name}")
    return "/".join(parts)


def sync_native_project_zip(params: Dict[str, Any], custom_isrpa_dir: str = "") -> Dict[str, Any]:
    """将云端生成的原生艺赛旗工程 ZIP 安全写入客户机本地工程目录（支持防 Studio 冲突、覆盖前备份、保留本地 config.ini）。"""
    b64_zip = str(params.get("zip_base64") or "").strip()
    target_dir = str(params.get("target_dir") or "").strip()
    preserve_config = bool(params.get("preserve_config", True))
    force_when_running = bool(params.get("force_when_studio_running", False))
    auto_reload_studio = bool(params.get("auto_reload_studio", False))

    if not b64_zip:
        return {"ok": False, "code": "MISSING_ZIP", "message": "缺少 zip_base64 参数"}
    if not target_dir:
        return {"ok": False, "code": "MISSING_TARGET_DIR", "message": "缺少 target_dir 目标工程路径"}

    isrpa = detect_isrpa_installation(custom_isrpa_dir)
    reopen_after_sync = False
    if isrpa.get("studio_running") and not force_when_running:
        if auto_reload_studio:
            _studio_save_and_close(custom_isrpa_dir=custom_isrpa_dir)
            isrpa_after = detect_isrpa_installation(custom_isrpa_dir)
            if isrpa_after.get("studio_running"):
                return {
                    "ok": False,
                    "code": "STUDIO_CLOSE_FAILED",
                    "message": "尝试自动保存并关闭 RPAStudio.exe 失败，请手工关闭设计器后重试。",
                    "studio_running": True,
                }
            reopen_after_sync = True
        else:
            return {
                "ok": False,
                "code": "STUDIO_RUNNING",
                "message": "检测到 RPAStudio.exe 正在运行：请先在客户机保存当前流程并关闭设计器后重试，避免未热刷新或文件占锁。",
                "studio_running": True,
            }

    try:
        zip_bytes = base64.b64decode(b64_zip.encode("ascii"))
    except Exception as exc:
        return {"ok": False, "code": "INVALID_ZIP_B64", "message": f"ZIP Base64 解码失败: {exc}"}

    abs_target = os.path.abspath(target_dir)
    backup_zip_path = ""
    if os.path.isdir(abs_target) and os.listdir(abs_target):
        parent_dir = os.path.dirname(abs_target)
        base_name = os.path.basename(abs_target) or "RPA_Project"
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_zip_path = os.path.join(parent_dir, f"{base_name}_backup_{ts}.zip")
        os.makedirs(parent_dir, exist_ok=True)
        with zipfile.ZipFile(backup_zip_path, "w", compression=zipfile.ZIP_DEFLATED) as bzf:
            for root_walk, _dirs, filenames in os.walk(abs_target):
                for fn in filenames:
                    full_p = os.path.join(root_walk, fn)
                    rel_p = os.path.relpath(full_p, abs_target).replace("\\", "/")
                    bzf.write(full_p, rel_p)

    os.makedirs(abs_target, exist_ok=True)
    written_files = 0
    config_preserved = False

    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        raw_members: List[Tuple[zipfile.ZipInfo, str]] = []
        for info in zf.infolist():
            if info.is_dir():
                continue
            safe_rel = _safe_rel_zip_member(info.filename)
            if safe_rel:
                raw_members.append((info, safe_rel))

        # 若所有成员共享同一个顶层目录（如 TestMail/Project.pro），自动剥离首层目录直落 target_dir
        top_dirs = {rel.split("/", 1)[0] for _, rel in raw_members if "/" in rel}
        strip_single_root = len(top_dirs) == 1 and all("/" in rel for _, rel in raw_members)

        for info, safe_rel in raw_members:
            rel_path = safe_rel.split("/", 1)[1] if strip_single_root else safe_rel
            if not rel_path:
                continue
            rel_lower = rel_path.lower()
            is_cfg_file = (
                rel_lower == "conf/config.ini"
                or (rel_lower.startswith("conf/") and rel_lower.endswith("_config.ini"))
            )
            existing_dest = os.path.abspath(os.path.join(abs_target, rel_path.replace("/", os.sep)))
            if is_cfg_file and preserve_config and os.path.isfile(existing_dest):
                out_rel = f"{rel_path}.latest"
                config_preserved = True
            else:
                out_rel = rel_path
            dest_path = os.path.abspath(os.path.join(abs_target, out_rel.replace("/", os.sep)))
            if not dest_path.startswith(abs_target):
                raise ValueError(f"检测到越界目标路径: {dest_path}")
            os.makedirs(os.path.dirname(dest_path), exist_ok=True)
            with open(dest_path, "wb") as wf:
                wf.write(zf.read(info.filename))
            written_files += 1

    pro_path = os.path.join(abs_target, "Project.pro")
    studio_reopened = False
    if reopen_after_sync and os.path.exists(pro_path):
        reopen_res = open_studio({"project_pro_path": pro_path}, custom_isrpa_dir=custom_isrpa_dir)
        studio_reopened = bool(reopen_res.get("ok"))
        if studio_reopened:
            hint = os.path.basename(abs_target)
            wait_end = time.monotonic() + 12.0
            while time.monotonic() < wait_end:
                cur_isrpa = detect_isrpa_installation(custom_isrpa_dir)
                if cur_isrpa.get("studio_running") and _find_studio_hwnd(hint):
                    break
                time.sleep(0.4)
    return {
        "ok": True,
        "target_dir": abs_target,
        "written_files": written_files,
        "backup_zip": backup_zip_path,
        "config_preserved": config_preserved,
        "project_pro_path": pro_path if os.path.exists(pro_path) else "",
        "studio_running": studio_reopened,
        "studio_reopened": studio_reopened,
    }


def list_directory(params: Dict[str, Any]) -> Dict[str, Any]:
    raw_dir = str(params.get("path") or "").strip()
    if not raw_dir:
        return {"ok": False, "message": "path 不能为空"}
    abs_dir = os.path.abspath(raw_dir)
    if not os.path.isdir(abs_dir):
        return {"ok": False, "message": f"目录不存在: {abs_dir}"}
    limit = max(1, min(int(params.get("limit") or 100), 300))
    entries: List[Dict[str, Any]] = []
    for name in sorted(os.listdir(abs_dir))[:limit]:
        fp = os.path.join(abs_dir, name)
        is_d = os.path.isdir(fp)
        size_val = 0
        if not is_d:
            try:
                size_val = int(os.path.getsize(fp))
            except Exception:
                size_val = 0
        entries.append({"name": name, "is_dir": is_d, "size": size_val})
    return {"ok": True, "path": abs_dir, "entries": entries}


def open_studio(params: Dict[str, Any], custom_isrpa_dir: str = "") -> Dict[str, Any]:
    """启动艺赛旗设计器（单实例防双开锁 + 15s 冷启动冷却）；传入 Project.pro 时优先走 RPAShortcut.exe。"""
    global _LAST_STUDIO_LAUNCH_MONO, _LAST_STUDIO_LAUNCH_PRO

    with _STUDIO_LAUNCH_LOCK:
        isrpa = detect_isrpa_installation(custom_isrpa_dir)
        studio_exe = isrpa.get("studio_exe") or ""
        shortcut_exe = isrpa.get("shortcut_exe") or ""
        pro_path = str(params.get("project_pro_path") or "").strip()
        has_pro = bool(pro_path and os.path.isfile(pro_path))
        abs_pro = os.path.abspath(pro_path) if has_pro else ""
        hint = os.path.basename(os.path.dirname(abs_pro)) if abs_pro else ""
        force_new = bool(params.get("force_new", False))
        bring_to_front = bool(params.get("bring_to_front", True))

        if not force_new:
            if isrpa.get("studio_running"):
                focused = False
                if bring_to_front:
                    hwnd = _find_studio_hwnd(hint)
                    if hwnd:
                        focused = _focus_hwnd(hwnd)
                return {
                    "ok": True,
                    "launched": False,
                    "already_running": True,
                    "launcher": "existing_studio",
                    "studio_exe": studio_exe,
                    "shortcut_exe": shortcut_exe,
                    "project_pro_path": abs_pro,
                    "window_focused": focused,
                }

            since_last = time.monotonic() - _LAST_STUDIO_LAUNCH_MONO
            if isrpa.get("studio_launching") or (_LAST_STUDIO_LAUNCH_MONO > 0.0 and since_last < 15.0):
                focused = False
                deadline = time.monotonic() + 10.0
                while time.monotonic() < deadline:
                    hwnd = _find_studio_hwnd(hint)
                    if hwnd:
                        if bring_to_front:
                            focused = _focus_hwnd(hwnd)
                        break
                    time.sleep(0.4)
                return {
                    "ok": True,
                    "launched": False,
                    "already_launching": True,
                    "launcher": "pending_launch",
                    "studio_exe": studio_exe,
                    "shortcut_exe": shortcut_exe,
                    "project_pro_path": abs_pro,
                    "window_focused": focused,
                }

        if has_pro:
            launcher_used = ""
            launch_extra: Dict[str, Any] = {}
            _LAST_STUDIO_LAUNCH_MONO = time.monotonic()
            _LAST_STUDIO_LAUNCH_PRO = abs_pro
            if shortcut_exe:
                try:
                    subprocess.Popen([shortcut_exe, abs_pro], cwd=os.path.dirname(shortcut_exe))
                    launcher_used = "RPAShortcut.exe"
                except Exception as exc:
                    return {"ok": False, "message": f"通过 RPAShortcut.exe 打开工程失败: {exc}"}
            elif sys.platform == "win32" and hasattr(os, "startfile"):
                try:
                    os.startfile(abs_pro)
                    launcher_used = "os.startfile"
                except Exception:
                    launcher_used = ""
            if not launcher_used and studio_exe:
                try:
                    subprocess.Popen([studio_exe, abs_pro], cwd=os.path.dirname(studio_exe))
                    launcher_used = "RPAStudio.exe"
                except Exception as exc:
                    return {"ok": False, "message": f"启动 RPAStudio.exe 打开工程失败: {exc}"}
            if not launcher_used:
                return {"ok": False, "message": "未找到 RPAShortcut.exe 或 Studio\\RPAStudio.exe"}

            if bring_to_front:
                deadline = time.monotonic() + 8.0
                while time.monotonic() < deadline:
                    hwnd = _find_studio_hwnd(hint)
                    if hwnd:
                        _focus_hwnd(hwnd)
                        launch_extra["window_focused"] = True
                        break
                    time.sleep(0.4)

            return {
                "ok": True,
                "launched": True,
                "launcher": launcher_used,
                "studio_exe": studio_exe,
                "shortcut_exe": shortcut_exe,
                "project_pro_path": abs_pro,
                **launch_extra,
            }

        if not studio_exe:
            return {"ok": False, "message": "未找到 Studio\\RPAStudio.exe 或 RPAStudio.exe"}
        try:
            _LAST_STUDIO_LAUNCH_MONO = time.monotonic()
            _LAST_STUDIO_LAUNCH_PRO = ""
            subprocess.Popen([studio_exe], cwd=os.path.dirname(studio_exe))
            return {
                "ok": True,
                "launched": True,
                "launcher": "RPAStudio.exe",
                "studio_exe": studio_exe,
                "shortcut_exe": shortcut_exe,
                "project_pro_path": "",
            }
        except Exception as exc:
            return {"ok": False, "message": f"启动 RPAStudio.exe 失败: {exc}"}


def run_python_snippet(params: Dict[str, Any], custom_isrpa_dir: str = "") -> Dict[str, Any]:
    """使用 ISRPA 自带 pythons.exe 执行受控只读/测试代码片段并返回 stdout/stderr。"""
    code = str(params.get("code") or "")
    if not code.strip():
        return {"ok": False, "message": "code 不能为空"}
    timeout_sec = max(5, min(int(params.get("timeout_seconds") or 30), 120))
    cwd = str(params.get("cwd") or "").strip() or None
    if cwd and not os.path.isdir(cwd):
        cwd = None

    isrpa = detect_isrpa_installation(custom_isrpa_dir)
    py_exe = isrpa.get("python_exe") or sys.executable
    tmp_path = ""
    try:
        fd, tmp_path = tempfile.mkstemp(prefix="dcm_probe_", suffix=".py")
        os.close(fd)
        with open(tmp_path, "w", encoding="utf-8") as wf:
            wf.write(code)
        env = dict(os.environ)
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        proc = subprocess.run(
            [py_exe, "-u", tmp_path],
            cwd=cwd,
            env=env,
            capture_output=True,
            timeout=timeout_sec,
            **_win_subprocess_kwargs(),
        )
        stdout_txt = (proc.stdout or b"").decode("utf-8", errors="replace")[:12000]
        stderr_txt = (proc.stderr or b"").decode("utf-8", errors="replace")[:6000]
        return {
            "ok": proc.returncode == 0,
            "returncode": int(proc.returncode),
            "stdout": stdout_txt,
            "stderr": stderr_txt,
            "python_exe": py_exe,
        }
    except subprocess.TimeoutExpired:
        return {"ok": False, "returncode": -1, "stdout": "", "stderr": f"执行超时（>{timeout_sec}s）", "python_exe": py_exe}
    except Exception as exc:
        return {"ok": False, "returncode": -1, "stdout": "", "stderr": str(exc), "python_exe": py_exe}
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass


_STEP_LINE_RE = re.compile(r"\[DCM_STEP\]\s*Flow:([^,\r\n]+),Node:([^,\r\n]+),Title:(.*)")


def _check_mail_draft_safety(project_dir: str) -> Optional[str]:
    """核验 [mail] send_mode 是否为 draft（若为 send 或其它非 draft 值，返回阻断说明）。"""
    candidates = [
        os.path.join(project_dir, "conf", "config.ini"),
        os.path.join(project_dir, "config.ini"),
    ]
    candidates.extend(sorted(glob.glob(os.path.join(project_dir, "conf", "*_config.ini"))))
    seen = set()
    for cand in candidates:
        norm_p = os.path.abspath(cand)
        if norm_p in seen or not os.path.isfile(norm_p):
            continue
        seen.add(norm_p)
        parser = configparser.ConfigParser()
        try:
            parser.read(norm_p, encoding="utf-8")
        except Exception:
            try:
                parser.read(norm_p, encoding="gbk")
            except Exception:
                continue
        if parser.has_option("mail", "send_mode"):
            mode_val = str(parser.get("mail", "send_mode") or "").strip().lower()
            if mode_val and mode_val != "draft":
                return (
                    f"检测到 {os.path.basename(norm_p)} 中 [mail] send_mode={mode_val}（非 draft），"
                    "为防止自动化试跑误发真实客户邮件已被安全门控拦截。如需试跑请保持 send_mode = draft 或关闭草稿强制门控。"
                )
    return None


def _scan_recent_evidence(abs_target: str, since_wall: float) -> List[Dict[str, Any]]:
    """收集试跑期间产生的最新日志、截图、数据及邮件草稿证据列表。"""
    evidence_files: List[Dict[str, Any]] = []
    for sub_rel in ("sit_evidence", "work_data", "screenshots"):
        scan_dir = os.path.join(abs_target, sub_rel)
        if not os.path.isdir(scan_dir):
            continue
        for root_walk, _dirs, files in os.walk(scan_dir):
            for fn in files:
                fp = os.path.join(root_walk, fn)
                try:
                    st = os.stat(fp)
                    if st.st_mtime >= since_wall:
                        rel_p = os.path.relpath(fp, abs_target).replace("\\", "/")
                        evidence_files.append(
                            {
                                "name": fn,
                                "path": rel_p,
                                "rel_path": rel_p,
                                "kind": _classify_evidence_kind(fn),
                                "size": int(st.st_size),
                                "mtime": int(st.st_mtime),
                            }
                        )
                except Exception:
                    continue
                if len(evidence_files) >= 40:
                    break
            if len(evidence_files) >= 40:
                break
    return evidence_files


_STUDIO_STEP_RE = re.compile(
    r"^\[([^\]]+)\]\s+\[([^\]]+)\]\s+-\s+\[([^\]]*)\]\s+\[([^\]]*)\]\s+\[SNTag:([^\]]*)\](?:\s+\[(.*)\])?"
)
_VK_CODES: Dict[str, int] = {
    "ctrl": 0x11,
    "shift": 0x10,
    "alt": 0x12,
    "s": 0x53,
    "b": 0x42,
    "f5": 0x74,
    "f6": 0x75,
    "f7": 0x76,
    "f8": 0x77,
}


def _find_studio_hwnd(project_hint: str = "") -> int:
    """查找可见或已最小化的 RPAStudio.exe 主窗口句柄（跳过小型隐藏辅助 Qt 窗，优先匹配当前工程）。"""
    if sys.platform != "win32":
        return 0
    windows = inspect_visible_windows(limit=100)
    hint_low = (project_hint or "").strip().lower()
    fallback_hwnd = 0
    user32 = ctypes.windll.user32

    class _RECT(ctypes.Structure):
        _fields_ = [
            ("left", ctypes.c_long),
            ("top", ctypes.c_long),
            ("right", ctypes.c_long),
            ("bottom", ctypes.c_long),
        ]

    for w in windows:
        pname = str(w.get("process_name") or "").lower()
        title = str(w.get("title") or "")
        title_low = title.lower()
        is_studio_win = (
            pname == "rpastudio.exe"
            or "is-rpa设计器" in title_low
            or "rpa设计器" in title_low
        )
        if not is_studio_win:
            continue
        hwnd = int(w.get("hwnd") or 0)
        if not hwnd:
            continue
        # 过滤非最小化但宽高极小的隐藏/浮窗 Qt 组件（已最小化窗口 IsIconic 保留以便恢复）
        if not user32.IsIconic(hwnd):
            rect = _RECT()
            if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                w_px = rect.right - rect.left
                h_px = rect.bottom - rect.top
                if w_px < 300 or h_px < 200:
                    continue
        if hint_low and hint_low in title_low and ("设计器" in title or pname == "rpastudio.exe"):
            return hwnd
        if "is-rpa设计器 -" in title_low or "rpa设计器 -" in title_low:
            if not fallback_hwnd:
                fallback_hwnd = hwnd
        elif not fallback_hwnd:
            fallback_hwnd = hwnd
    return fallback_hwnd


def _focus_hwnd(hwnd: int) -> bool:
    """强力反最小化并突破 Windows 前台锁，将设计器主窗口恢复并置顶激活。"""
    if sys.platform != "win32" or not hwnd:
        return False
    try:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        wm_syscommand = 0x0112
        sc_restore = 0xF120
        cur_tid = kernel32.GetCurrentThreadId()

        for _attempt in range(3):
            if user32.IsIconic(hwnd):
                user32.SendMessageTimeoutW(hwnd, wm_syscommand, sc_restore, 0, 2, 500, None)
                user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                user32.ShowWindow(hwnd, 3)  # SW_MAXIMIZE
            else:
                user32.ShowWindow(hwnd, 5)  # SW_SHOW

            # 模拟轻触 Alt 释放 Windows 前台进程切换锁
            user32.keybd_event(0x12, 0, 0, 0)
            user32.keybd_event(0x12, 0, 2, 0)

            fg = user32.GetForegroundWindow()
            fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
            if fg_tid and fg_tid != cur_tid:
                user32.AttachThreadInput(fg_tid, cur_tid, True)
                try:
                    user32.BringWindowToTop(hwnd)
                    user32.SetForegroundWindow(hwnd)
                    user32.SetActiveWindow(hwnd)
                finally:
                    user32.AttachThreadInput(fg_tid, cur_tid, False)
            else:
                user32.BringWindowToTop(hwnd)
                user32.SetForegroundWindow(hwnd)
                user32.SetActiveWindow(hwnd)

            time.sleep(0.15)
            if user32.GetForegroundWindow() == hwnd and not user32.IsIconic(hwnd):
                return True
        return not bool(user32.IsIconic(hwnd))
    except Exception:
        return False


def _send_vk_combo(keys: List[str]) -> bool:
    """通过 Win32 keybd_event 发送快捷键组合（例如 ['f5'] 或 ['ctrl', 's']）。"""
    if sys.platform != "win32":
        return False
    vks: List[int] = []
    for k in keys:
        vk = _VK_CODES.get(str(k or "").strip().lower())
        if not vk:
            return False
        vks.append(vk)
    try:
        user32 = ctypes.windll.user32
        for vk in vks:
            user32.keybd_event(vk, 0, 0, 0)
            time.sleep(0.03)
        for vk in reversed(vks):
            user32.keybd_event(vk, 0, 2, 0)  # KEYEVENTF_KEYUP
            time.sleep(0.03)
        return True
    except Exception:
        return False


def _studio_save_and_close(custom_isrpa_dir: str = "", timeout_sec: float = 8.0) -> None:
    """尝试先对 RPAStudio 发送 Ctrl+S 保存，再关闭进程以允许安全重载 Project.pro/.seq。"""
    hwnd = _find_studio_hwnd()
    if hwnd:
        _focus_hwnd(hwnd)
        time.sleep(0.2)
        _send_vk_combo(["ctrl", "s"])
        time.sleep(0.4)
    if sys.platform == "win32":
        try:
            subprocess.run(
                ["taskkill", "/IM", "RPAStudio.exe", "/T"],
                capture_output=True,
                timeout=4,
                **_win_subprocess_kwargs(),
            )
        except Exception:
            pass
        deadline = time.monotonic() + timeout_sec
        while time.monotonic() < deadline:
            if not detect_isrpa_installation(custom_isrpa_dir).get("studio_running"):
                return
            time.sleep(0.35)
        try:
            subprocess.run(
                ["taskkill", "/F", "/IM", "RPAStudio.exe", "/T"],
                capture_output=True,
                timeout=4,
                **_win_subprocess_kwargs(),
            )
            time.sleep(0.6)
        except Exception:
            pass


def _find_isrpa_logs_root(custom_isrpa_dir: str = "") -> str:
    isrpa = detect_isrpa_installation(custom_isrpa_dir)
    root = str(isrpa.get("root_dir") or "").strip()
    if root and os.path.isdir(os.path.join(root, "Logs")):
        return os.path.join(root, "Logs")
    return ""


def _has_unclosed_json_braces(text: str, start: int) -> bool:
    """判断从 start 处的 '{' 开始扫描到文本末尾时，花括号是否仍未闭合。"""
    depth = 0
    in_str = False
    escape = False
    n = len(text)
    i = start
    while i < n:
        ch = text[i]
        if in_str:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_str = False
        else:
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth <= 0:
                    return False
        i += 1
    return depth > 0


def _extract_executor_json_objects(text: str) -> Tuple[List[Dict[str, Any]], str]:
    """从带有时间/日志前缀及多行缩进格式的 RPAExecutor.log 文本中提取 JSON 事件对象，并返回尾部未闭合分片。"""
    results: List[Dict[str, Any]] = []
    if not text:
        return results, ""

    decoder = json.JSONDecoder()
    idx = 0
    n = len(text)
    first_unclosed_pos: Optional[int] = None

    while idx < n:
        pos = text.find("{", idx)
        if pos < 0:
            break
        try:
            obj, end_pos = decoder.raw_decode(text, pos)
            if isinstance(obj, dict) and any(
                k in obj for k in ("task_type", "sessionid", "cmd_code")
            ):
                results.append(obj)
            # 一旦后续成功闭合出一个 JSON 对象，其前面的未闭合花括号只可能是杂散日志符号
            first_unclosed_pos = None
            idx = max(end_pos, pos + 1)
        except Exception:
            if first_unclosed_pos is None and _has_unclosed_json_braces(text, pos):
                first_unclosed_pos = pos
            idx = pos + 1

    remainder = ""
    if first_unclosed_pos is not None:
        remainder = text[first_unclosed_pos:]
        if len(remainder) > 8192:
            remainder = remainder[-8192:]
    return results, remainder


def _parse_executor_json_line(raw_line: str) -> Optional[Dict[str, Any]]:
    objs, _ = _extract_executor_json_objects(raw_line or "")
    return objs[0] if objs else None


def _decode_log_bytes(raw_bytes: bytes) -> str:
    for enc in ("utf-8", "gbk", "latin-1"):
        try:
            return raw_bytes.decode(enc)
        except Exception:
            continue
    return raw_bytes.decode("utf-8", errors="replace")


def parse_rpa_studio_log(
    session_log_text: str,
    executor_exit: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """解析 ISRPA\\Logs\\<date>\\RPAStudio\\<sessionid>.log 与 RPAExecutor exit JSON，提取最后执行节点与异常堆栈。"""
    text = session_log_text or ""
    executed_steps: List[Dict[str, str]] = []
    error_lines: List[str] = []
    for ln in text.splitlines():
        m = _STUDIO_STEP_RE.match(ln.strip())
        if m:
            executed_steps.append(
                {
                    "timestamp": m.group(1).strip(),
                    "file": m.group(2).strip(),
                    "flow": m.group(3).strip(),
                    "title": m.group(4).strip(),
                    "node_id": m.group(5).strip(),
                    "note": (m.group(6) or "").strip(),
                }
            )
            continue
        m_dcm = _STEP_LINE_RE.search(ln)
        if m_dcm:
            executed_steps.append(
                {
                    "flow": m_dcm.group(1).strip(),
                    "node_id": m_dcm.group(2).strip(),
                    "title": m_dcm.group(3).strip(),
                }
            )
        low_ln = ln.lower()
        if any(
            k in ln or k in low_ln
            for k in ("运行异常", "SyntaxError:", "TypeError:", "ValueError:", "NameError:", "Exception:", "Traceback")
        ):
            error_lines.append(ln.strip())

    tb = _extract_traceback(text)
    if not tb and error_lines:
        tb = "\n".join(error_lines[-8:])[:4000]

    exit_obj = executor_exit if isinstance(executor_exit, dict) else {}
    cmd_code = str(exit_obj.get("cmd_code") if exit_obj.get("cmd_code") is not None else "").strip()
    cmd_msg = str(exit_obj.get("cmd_msg") or "").strip()
    if cmd_code and cmd_code != "0":
        ok_flag = False
    elif error_lines or ("traceback (most recent call last):" in text.lower()):
        ok_flag = False
    elif cmd_code == "0":
        ok_flag = True
    else:
        ok_flag = not bool(error_lines)

    last_step = executed_steps[-1] if executed_steps else None
    return {
        "ok": ok_flag,
        "cmd_code": cmd_code or ("0" if ok_flag else "1"),
        "cmd_msg": cmd_msg,
        "executed_steps": executed_steps[-60:],
        "steps_count": len(executed_steps),
        "last_step": last_step,
        "traceback": tb,
        "stdout": text[-20000:],
        "stderr": tb,
    }


def _find_latest_executor_and_studio_logs(logs_root: str) -> Tuple[str, str]:
    """定位 Logs/<date>/RPAExecutor.log 与最新 Logs/<date>/RPAStudio/<sessionid>.log。"""
    if not logs_root or not os.path.isdir(logs_root):
        return "", ""
    date_dirs = sorted(
        [
            os.path.join(logs_root, d)
            for d in os.listdir(logs_root)
            if os.path.isdir(os.path.join(logs_root, d)) and re.match(r"^\d{4}-\d{2}-\d{2}$", d)
        ],
        reverse=True,
    )
    exec_log = ""
    studio_log = ""
    for ddir in date_dirs:
        cand_exec = os.path.join(ddir, "RPAExecutor.log")
        if not exec_log and os.path.isfile(cand_exec):
            exec_log = cand_exec
        studio_dir = os.path.join(ddir, "RPAStudio")
        if not studio_log and os.path.isdir(studio_dir):
            log_files = [
                os.path.join(studio_dir, fn)
                for fn in os.listdir(studio_dir)
                if fn.lower().endswith(".log") and os.path.isfile(os.path.join(studio_dir, fn))
            ]
            if log_files:
                log_files.sort(key=lambda p: os.path.getmtime(p), reverse=True)
                studio_log = log_files[0]
        if exec_log and studio_log:
            break
    return exec_log, studio_log


def fetch_latest_studio_log(params: Dict[str, Any], custom_isrpa_dir: str = "") -> Dict[str, Any]:
    """拉取客户机最新一次 RPAStudio 运行日志（RPAExecutor.log + RPAStudio/<sessionid>.log）并解析。"""
    logs_root = _find_isrpa_logs_root(custom_isrpa_dir)
    if not logs_root:
        return {"ok": False, "code": "LOGS_DIR_NOT_FOUND", "message": "未找到 ISRPA\\Logs 日志目录"}

    exec_log, studio_log = _find_latest_executor_and_studio_logs(logs_root)
    latest_run_meta: Optional[Dict[str, Any]] = None
    latest_exit_meta: Optional[Dict[str, Any]] = None
    if exec_log and os.path.isfile(exec_log):
        try:
            with open(exec_log, "rb") as rf:
                exec_text = _decode_log_bytes(rf.read()[-120000:])
            objs, _ = _extract_executor_json_objects(exec_text)
            for obj in objs:
                if obj.get("task_type") == "run":
                    latest_run_meta = obj
                    latest_exit_meta = None
                elif obj.get("task_type") == "exit":
                    latest_exit_meta = obj
        except Exception:
            pass

    target_session_log = ""
    if latest_run_meta and latest_run_meta.get("log_path"):
        cand_lp = os.path.normpath(str(latest_run_meta["log_path"]))
        if os.path.isfile(cand_lp):
            target_session_log = cand_lp
    if not target_session_log:
        target_session_log = studio_log

    if not target_session_log or not os.path.isfile(target_session_log):
        return {
            "ok": False,
            "code": "NO_STUDIO_LOG",
            "message": "当前暂无可读取的 RPAStudio 运行日志文件",
            "executor_log_path": exec_log,
        }

    with open(target_session_log, "rb") as rf:
        session_text = _decode_log_bytes(rf.read()[-160000:])
    parsed = parse_rpa_studio_log(session_text, executor_exit=latest_exit_meta)

    shot_b64 = ""
    if bool(params.get("capture_screenshot")):
        shot = capture_desktop_screenshot(max_width=1440, quality=75)
        if shot.get("ok"):
            shot_b64 = str(shot.get("image_base64") or "")

    main_py_diag: Dict[str, Any] = {}
    target_dir_p = str(params.get("target_dir") or "").strip()
    if target_dir_p and (not bool(parsed["ok"]) or bool(params.get("include_main_py"))):
        main_py_diag = _extract_main_py_diagnostic(
            os.path.abspath(target_dir_p),
            str(parsed.get("traceback") or ""),
        )

    return {
        "ok": True,
        "run_ok": bool(parsed["ok"]),
        "run_engine": "studio",
        "session_id": str((latest_run_meta or {}).get("sessionid") or os.path.splitext(os.path.basename(target_session_log))[0]),
        "proc_name": str((latest_run_meta or {}).get("proc_name") or ""),
        "log_path": target_session_log,
        "executor_log_path": exec_log,
        "run_meta": latest_run_meta,
        "exit_meta": latest_exit_meta,
        "screenshot_b64": shot_b64,
        "main_py_excerpt": str(main_py_diag.get("main_py_excerpt") or ""),
        "main_py_info": main_py_diag.get("main_py_info") or {},
        **parsed,
    }


_MAIN_PY_LINE_RE = re.compile(r'Main\.py["\']?\s*,\s*line\s*(\d+)', re.IGNORECASE)


def _extract_main_py_diagnostic(
    abs_target: str,
    traceback_text: str = "",
    prev_mtime: float = 0.0,
    max_full_chars: int = 32000,
) -> Dict[str, Any]:
    """提取 <ProDir>\\codes\\Main.py 源码及 Traceback 命中的行号上下文，用于编译/运行报错诊断。"""
    main_py_path = os.path.join(abs_target, "codes", "Main.py")
    info: Dict[str, Any] = {
        "exists": os.path.isfile(main_py_path),
        "path": main_py_path,
        "mtime": 0.0,
        "updated_during_run": False,
        "line_count": 0,
        "matched_lines": [],
    }
    if not info["exists"]:
        return {"main_py_excerpt": "", "main_py_code": "", "main_py_info": info}

    try:
        mtime_val = float(os.path.getmtime(main_py_path))
        info["mtime"] = mtime_val
        if prev_mtime > 0.0:
            info["updated_during_run"] = mtime_val > (prev_mtime + 0.01)
    except Exception:
        pass

    try:
        with open(main_py_path, "rb") as rf:
            raw_bytes = rf.read(512 * 1024)
        content = _decode_log_bytes(raw_bytes)
    except Exception as exc:
        info["read_error"] = str(exc)
        return {"main_py_excerpt": "", "main_py_code": "", "main_py_info": info}

    lines = content.splitlines()
    info["line_count"] = len(lines)

    matched_nums: List[int] = []
    seen_nums: Set[int] = set()
    for m in _MAIN_PY_LINE_RE.finditer(traceback_text or ""):
        try:
            ln = int(m.group(1))
        except Exception:
            continue
        if 1 <= ln <= len(lines) and ln not in seen_nums:
            seen_nums.add(ln)
            matched_nums.append(ln)
    info["matched_lines"] = matched_nums

    excerpt_blocks: List[str] = []
    if matched_nums:
        for ln in matched_nums[:4]:
            start_idx = max(0, ln - 21)
            end_idx = min(len(lines), ln + 20)
            block_lines = [f"# --- codes/Main.py L{start_idx + 1}~L{end_idx} (报错行 L{ln}) ---"]
            for i in range(start_idx, end_idx):
                prefix = ">>> " if (i + 1) == ln else "    "
                block_lines.append(f"{prefix}{i + 1:4d}: {lines[i]}")
            excerpt_blocks.append("\n".join(block_lines))
    elif lines:
        tail_start = max(0, len(lines) - 60)
        block_lines = [f"# --- codes/Main.py 末尾片段 L{tail_start + 1}~L{len(lines)} ---"]
        for i in range(tail_start, len(lines)):
            block_lines.append(f"    {i + 1:4d}: {lines[i]}")
        excerpt_blocks.append("\n".join(block_lines))

    return {
        "main_py_excerpt": "\n\n".join(excerpt_blocks)[:16000],
        "main_py_code": content[:max_full_chars],
        "main_py_info": info,
    }


def _capture_studio_dialog_texts() -> List[str]:
    """抓取客户机桌面疑似 RPAStudio 编译/异常弹窗的标题与文本内容。"""
    if sys.platform != "win32":
        return []
    hits: List[str] = []
    keywords = ("编译", "错误", "异常", "syntax", "error", "提示", "警告")
    try:
        for w in inspect_visible_windows(limit=50):
            pname = str(w.get("process_name") or "").lower()
            title = str(w.get("title") or "").strip()
            t_low = title.lower()
            if not title:
                continue
            if pname in ("rpastudio.exe", "rpaexecutor.exe") or any(k in t_low for k in keywords):
                if "is-rpa设计器 -" not in t_low:
                    hits.append(f"[{w.get('process_name') or '?'}] {title}")
    except Exception:
        pass
    try:
        import uiautomation as auto  # type: ignore

        root = auto.GetRootControl()
        for win in root.GetChildren()[:25]:
            try:
                name = str(getattr(win, "Name", "") or "").strip()
                cls_name = str(getattr(win, "ClassName", "") or "").strip()
                if not name:
                    continue
                if "dialog" in cls_name.lower() or "#32770" in cls_name or any(k in name.lower() for k in keywords):
                    texts: List[str] = []
                    for child in win.GetChildren()[:15]:
                        cname = str(getattr(child, "Name", "") or "").strip()
                        if cname and cname not in texts:
                            texts.append(cname)
                    msg = f"{name}: {' | '.join(texts)}" if texts else name
                    if msg not in hits:
                        hits.append(msg[:400])
            except Exception:
                continue
    except Exception:
        pass
    return hits[:10]


def stop_active_run(params: Optional[Dict[str, Any]] = None, custom_isrpa_dir: str = "") -> Dict[str, Any]:
    """立即强制停止客户机当前正在执行的试跑进程或设计器执行任务。"""
    p = params if isinstance(params, dict) else {}
    force_kill_exec = bool(p.get("force_kill_executor", True))
    actions: List[str] = []

    with _ACTIVE_RUN_LOCK:
        was_running = bool(_ACTIVE_RUN_STATE.get("active"))
        cancel_evt = _ACTIVE_RUN_STATE.get("cancel_event")
        if isinstance(cancel_evt, threading.Event):
            cancel_evt.set()
            actions.append("cancel_event_set")
        proc = _ACTIVE_RUN_STATE.get("proc")
        engine = str(_ACTIVE_RUN_STATE.get("engine") or "")
        studio_hwnd = int(_ACTIVE_RUN_STATE.get("studio_hwnd") or 0)

    if proc is not None:
        try:
            pid = getattr(proc, "pid", None)
            if pid and sys.platform == "win32":
                subprocess.run(
                    ["taskkill", "/F", "/PID", str(pid), "/T"],
                    capture_output=True,
                    timeout=5,
                    **_win_subprocess_kwargs(),
                )
                actions.append(f"taskkill_pid:{pid}")
            else:
                proc.kill()
                actions.append("proc_kill")
        except Exception as exc:
            actions.append(f"proc_kill_err:{exc}")

    if engine == "studio" or force_kill_exec:
        hwnd = studio_hwnd or _find_studio_hwnd()
        if hwnd:
            try:
                _focus_hwnd(hwnd)
                time.sleep(0.1)
                if _send_vk_combo(["ctrl", "shift", "b"]):
                    actions.append("hotkey:ctrl+shift+b")
            except Exception:
                pass
        if sys.platform == "win32" and force_kill_exec:
            time.sleep(0.8)
            procs = _list_running_processes()
            has_exec = any(
                str(pr.get("name") or "").lower() in ("rpaexecutor.exe", "rpaexec.exe")
                for pr in procs
            )
            if has_exec:
                for exe_name in ("RPAExecutor.exe", "RPAExec.exe"):
                    try:
                        res = subprocess.run(
                            ["taskkill", "/F", "/IM", exe_name, "/T"],
                            capture_output=True,
                            timeout=4,
                            **_win_subprocess_kwargs(),
                        )
                        if res.returncode == 0:
                            actions.append(f"taskkill:{exe_name}")
                    except Exception:
                        pass

    return {
        "ok": True,
        "stopped": True,
        "was_running": was_running,
        "engine": engine or "unknown",
        "actions": actions,
        "message": "已向客户机下发强制停止指令" + (f"（动作: {', '.join(actions)}）" if actions else ""),
    }


def _rect_to_tuple(rect: Any) -> Optional[Tuple[int, int, int, int]]:
    """兼容 ISRPA 旧版 uiautomation 返回的 4 元组 (l, t, r, b) 与新版矩形对象。"""
    if rect is None:
        return None
    try:
        if isinstance(rect, (tuple, list)) and len(rect) >= 4:
            return (int(rect[0]), int(rect[1]), int(rect[2]), int(rect[3]))
        if hasattr(rect, "left") and hasattr(rect, "top") and hasattr(rect, "right") and hasattr(rect, "bottom"):
            return (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))
    except Exception:
        return None
    return None


def _click_screen_point(x: int, y: int) -> bool:
    """使用 Win32 API 将光标移至指定屏幕坐标并执行左键单击。"""
    if sys.platform != "win32":
        return False
    try:
        user32 = ctypes.windll.user32
        user32.SetCursorPos(int(x), int(y))
        time.sleep(0.05)
        user32.mouse_event(0x0002, 0, 0, 0, 0)  # MOUSEEVENTF_LEFTDOWN
        time.sleep(0.04)
        user32.mouse_event(0x0004, 0, 0, 0, 0)  # MOUSEEVENTF_LEFTUP
        return True
    except Exception:
        return False


def _trigger_studio_run_uia(hwnd: int, hotkey: str) -> bool:
    """通过 UIA 定位 RPAStudio 工具栏 '运行' 按钮 (AutomationId='2032') 并点击触发执行。"""
    if sys.platform != "win32" or not hwnd:
        return False
    try:
        import uiautomation as auto  # type: ignore
    except Exception:
        return False

    try:
        win = auto.ControlFromHandle(int(hwnd))
        if not win:
            return False
        btn = win.ButtonControl(AutomationId="2032", searchDepth=10)
        if not btn.Exists(1.0, 0.1) or not getattr(btn, "IsEnabled", True):
            return False
        rect = _rect_to_tuple(getattr(btn, "BoundingRectangle", None))
        if not rect:
            return False
        left, top, right, bottom = rect
        width = right - left
        height = bottom - top
        if width <= 10 or height <= 10:
            return False

        hk = str(hotkey or "F5").strip().upper()
        cy = (top + bottom) // 2
        if hk == "F5":
            # 点击左半部分 '▷ 运行' 主区域，避开右侧下拉箭头
            cx = left + max(8, int(width * 0.35))
            return _click_screen_point(cx, cy)

        menu_name_map = {
            "F6": "运行此流程",
            "F7": "从当前步骤运行",
            "F8": "只运行此组件",
        }
        menu_name = menu_name_map.get(hk)
        if not menu_name:
            return False

        # 点击右侧下拉箭头展开菜单
        drop_x = left + min(width - 4, max(12, int(width * 0.88)))
        if not _click_screen_point(drop_x, cy):
            return False
        time.sleep(0.25)

        item = win.MenuItemControl(Name=menu_name, searchDepth=8)
        if not item.Exists(1.0, 0.1):
            item = auto.GetRootControl().MenuItemControl(Name=menu_name, searchDepth=4)
        if not item.Exists(1.0, 0.1):
            return False
        item_rect = _rect_to_tuple(getattr(item, "BoundingRectangle", None))
        if not item_rect:
            return False
        il, it, ir, ib = item_rect
        if (ir - il) <= 5 or (ib - it) <= 5:
            return False
        return _click_screen_point((il + ir) // 2, (it + ib) // 2)
    except Exception:
        return False


def _get_hwnd_title(hwnd: int) -> str:
    if sys.platform != "win32" or not hwnd:
        return ""
    try:
        user32 = ctypes.windll.user32
        buf = ctypes.create_unicode_buffer(512)
        user32.GetWindowTextW(int(hwnd), buf, 512)
        return str(buf.value or "")
    except Exception:
        return ""


def _list_today_studio_session_logs(logs_root: str) -> List[str]:
    if not logs_root:
        return []
    studio_dir = os.path.join(logs_root, datetime.now().strftime("%Y-%m-%d"), "RPAStudio")
    if not os.path.isdir(studio_dir):
        return []
    out: List[str] = []
    try:
        for fn in os.listdir(studio_dir):
            if fn.lower().endswith(".log"):
                fp = os.path.join(studio_dir, fn)
                if os.path.isfile(fp):
                    out.append(os.path.normpath(fp))
    except Exception:
        pass
    return out


def _resolve_studio_hotkey(run_mode: str, entry_flow: str) -> str:
    m = str(run_mode or "auto").strip().lower()
    if m in ("f5", "main"):
        return "F5"
    if m in ("f6", "flow", "current_flow"):
        return "F6"
    if m in ("f7", "from_step"):
        return "F7"
    if m in ("f8", "component"):
        return "F8"
    return "F5" if str(entry_flow or "Main").strip().lower() == "main" else "F6"


def run_in_studio(params: Dict[str, Any], custom_isrpa_dir: str = "") -> Dict[str, Any]:
    """通过激活客户机 RPAStudio.exe 并发送 F5/F6/F7/F8 热键或 UIA 点击工具栏触发真实设计器运行，实时监控 ISRPA\\Logs 返回精确结果。"""
    target_dir = str(params.get("target_dir") or "").strip()
    entry_flow = str(params.get("entry_flow") or "Main").strip() or "Main"
    run_mode = str(params.get("run_mode") or "auto").strip().lower()
    hotkey = _resolve_studio_hotkey(run_mode, entry_flow)
    timeout_sec = max(10, min(int(params.get("timeout_seconds") or 120), 600))
    enforce_mail_draft = bool(
        params.get("require_draft_mail")
        if "require_draft_mail" in params
        else params.get("enforce_mail_draft", True)
    )
    capture_on_failure = bool(
        params.get("capture_screenshot_on_fail")
        if "capture_screenshot_on_fail" in params
        else params.get("capture_on_failure", True)
    )

    if not target_dir:
        return {"ok": False, "code": "MISSING_TARGET_DIR", "message": "缺少 target_dir 工程路径"}
    abs_target = os.path.abspath(target_dir)
    pro_path = os.path.join(abs_target, "Project.pro")
    if not os.path.isfile(pro_path):
        return {"ok": False, "code": "MISSING_PROJECT_PRO", "message": f"未找到 {pro_path}，请先同步原生工程"}

    if enforce_mail_draft:
        blocked = _check_mail_draft_safety(abs_target)
        if blocked:
            return {"ok": False, "code": "MAIL_DRAFT_SAFETY_BLOCKED", "message": blocked}

    isrpa = detect_isrpa_installation(custom_isrpa_dir)
    if not (isrpa.get("studio_exe") or isrpa.get("shortcut_exe")):
        return {"ok": False, "code": "STUDIO_NOT_FOUND", "message": "客户机未检测到 Studio\\RPAStudio.exe 或 RPAShortcut.exe"}

    project_hint = os.path.basename(abs_target)
    newly_opened = False
    if (
        not isrpa.get("studio_running")
        and not isrpa.get("studio_launching")
        and (time.monotonic() - _LAST_STUDIO_LAUNCH_MONO) >= 15.0
    ):
        opened = open_studio({"project_pro_path": pro_path}, custom_isrpa_dir=custom_isrpa_dir)
        if not opened.get("ok"):
            return {"ok": False, "code": "STUDIO_LAUNCH_FAILED", "message": str(opened.get("message") or "启动设计器失败")}
        newly_opened = bool(opened.get("launched"))

    hwnd = _find_studio_hwnd(project_hint)
    if newly_opened or not hwnd:
        wait_deadline = time.monotonic() + 22.0
        while time.monotonic() < wait_deadline:
            hwnd = _find_studio_hwnd(project_hint)
            if hwnd:
                time.sleep(3.5 if newly_opened else 1.5)
                break
            time.sleep(0.5)
    if not hwnd:
        shot = capture_desktop_screenshot(max_width=1440, quality=75)
        return {
            "ok": False,
            "code": "STUDIO_WINDOW_NOT_FOUND",
            "message": "未找到可见的 RPAStudio 设计器窗口，请确认客户机未锁屏且工程已打开。",
            "screenshot_b64": str(shot.get("image_base64") or "") if shot.get("ok") else "",
        }

    logs_root = _find_isrpa_logs_root(custom_isrpa_dir)
    today_exec_log = os.path.join(logs_root, datetime.now().strftime("%Y-%m-%d"), "RPAExecutor.log") if logs_root else ""
    exec_offset = os.path.getsize(today_exec_log) if (today_exec_log and os.path.isfile(today_exec_log)) else 0
    pre_session_logs: Set[str] = set(_list_today_studio_session_logs(logs_root))
    main_py_path = os.path.join(abs_target, "codes", "Main.py")
    prev_main_py_mtime = float(os.path.getmtime(main_py_path)) if os.path.isfile(main_py_path) else 0.0

    cancel_event = threading.Event()
    with _ACTIVE_RUN_LOCK:
        _ACTIVE_RUN_STATE.update(
            {
                "active": True,
                "cancel_event": cancel_event,
                "engine": "studio",
                "proc": None,
                "studio_hwnd": hwnd,
                "target_dir": abs_target,
            }
        )

    t0 = time.monotonic()
    started_wall = time.time()
    trigger_methods: List[str] = []
    run_started_meta: Optional[Dict[str, Any]] = None
    exit_meta: Optional[Dict[str, Any]] = None
    timed_out = False
    cancelled = False
    retried_trigger = False
    exec_text_buf = ""
    exec_bytes_delta = 0

    try:
        _focus_hwnd(hwnd)
        time.sleep(0.35)
        if _send_vk_combo([hotkey.lower()]):
            trigger_methods.append(f"hotkey:{hotkey}")

        retry_deadline = time.monotonic() + 4.0
        start_wait_deadline = time.monotonic() + 15.0
        run_deadline = time.monotonic() + float(timeout_sec)

        while time.monotonic() < run_deadline:
            if cancel_event.is_set():
                cancelled = True
                break

            # 兼容跨午夜或当日 RPAExecutor.log 延迟创建
            cur_exec_log = os.path.join(logs_root, datetime.now().strftime("%Y-%m-%d"), "RPAExecutor.log") if logs_root else ""
            if cur_exec_log != today_exec_log and cur_exec_log and os.path.isfile(cur_exec_log):
                today_exec_log = cur_exec_log
                exec_offset = 0
                exec_text_buf = ""

            if today_exec_log and os.path.isfile(today_exec_log):
                try:
                    with open(today_exec_log, "rb") as rf:
                        rf.seek(exec_offset)
                        delta = rf.read()
                        exec_offset = rf.tell()
                    if delta:
                        exec_bytes_delta += len(delta)
                        exec_text_buf += _decode_log_bytes(delta)
                        objs, exec_text_buf = _extract_executor_json_objects(exec_text_buf)
                        for obj in objs:
                            tt = str(obj.get("task_type") or "")
                            if tt == "run" and not run_started_meta:
                                run_started_meta = obj
                            elif tt == "exit":
                                if not run_started_meta or str(obj.get("sessionid") or "") == str(run_started_meta.get("sessionid") or ""):
                                    exit_meta = obj
                except Exception:
                    pass

            # 双通道监测：若 RPAStudio/<session>.log 已落盘新建，也视为设计器已启动
            if run_started_meta is None and logs_root:
                for cand_log in _list_today_studio_session_logs(logs_root):
                    if cand_log in pre_session_logs:
                        continue
                    try:
                        if os.path.getmtime(cand_log) >= started_wall - 1.5:
                            stem = os.path.splitext(os.path.basename(cand_log))[0]
                            run_started_meta = {
                                "sessionid": stem,
                                "log_path": cand_log,
                                "task_type": "run",
                                "_source": "studio_log_file",
                            }
                            break
                    except Exception:
                        continue

            if exit_meta is not None:
                break
            if run_started_meta is None and not retried_trigger and time.monotonic() > retry_deadline:
                retried_trigger = True
                hwnd_retry = _find_studio_hwnd(project_hint) or hwnd
                _focus_hwnd(hwnd_retry)
                time.sleep(0.35)
                if _trigger_studio_run_uia(hwnd_retry, hotkey):
                    trigger_methods.append(f"uia:2032:{hotkey}")
                else:
                    if _send_vk_combo([hotkey.lower()]):
                        trigger_methods.append(f"hotkey_retry:{hotkey}")
            if run_started_meta is None and time.monotonic() > start_wait_deadline:
                break
            time.sleep(0.35)
    finally:
        with _ACTIVE_RUN_LOCK:
            if _ACTIVE_RUN_STATE.get("cancel_event") is cancel_event:
                _ACTIVE_RUN_STATE["active"] = False
                _ACTIVE_RUN_STATE["studio_hwnd"] = 0
                _ACTIVE_RUN_STATE["target_dir"] = ""

    if run_started_meta is None and exit_meta is None and not cancelled:
        shot = capture_desktop_screenshot(max_width=1440, quality=75) if capture_on_failure else {}
        studio_title = _get_hwnd_title(hwnd)
        exec_log_exists = bool(today_exec_log and os.path.isfile(today_exec_log))
        methods_str = ", ".join(trigger_methods) if trigger_methods else hotkey
        dialog_texts = _capture_studio_dialog_texts()
        main_py_diag = _extract_main_py_diagnostic(abs_target, "", prev_mtime=prev_main_py_mtime)
        is_compile_err = bool(dialog_texts)
        err_code = "STUDIO_COMPILE_ERROR" if is_compile_err else "STUDIO_HOTKEY_NO_RESPONSE"
        dialog_note = ("；检测到设计器弹窗: " + " | ".join(dialog_texts[:3])) if dialog_texts else ""
        return {
            "ok": False,
            "code": err_code,
            "run_engine": "studio",
            "hotkey": hotkey,
            "entry_flow": entry_flow,
            "target_dir": abs_target,
            "studio_title": studio_title,
            "exec_log_path": today_exec_log,
            "exec_log_exists": exec_log_exists,
            "exec_bytes_delta": exec_bytes_delta,
            "trigger_methods": trigger_methods,
            "dialog_texts": dialog_texts,
            "main_py_excerpt": str(main_py_diag.get("main_py_excerpt") or ""),
            "main_py_info": main_py_diag.get("main_py_info") or {},
            "duration_ms": round((time.monotonic() - t0) * 1000.0, 1),
            "message": (
                f"已向设计器尝试触发 {hotkey}（方式: {methods_str}），但 15 秒内未在 RPAExecutor.log（增量 {exec_bytes_delta}B）"
                f"或会话日志目录检测到运行启动记录{dialog_note}；请检查设计器是否编译报错或处于保存弹窗/锁屏状态。"
            ),
            "screenshot_b64": str(shot.get("image_base64") or "") if shot.get("ok") else "",
            "visible_windows": inspect_visible_windows(limit=25),
        }

    if exit_meta is None and not cancelled:
        timed_out = True
        _focus_hwnd(hwnd)
        time.sleep(0.15)
        _send_vk_combo(["ctrl", "shift", "b"])
        time.sleep(1.0)

    time.sleep(0.4)
    session_id = str((run_started_meta or {}).get("sessionid") or (exit_meta or {}).get("sessionid") or "")
    session_log_path = os.path.normpath(
        str((run_started_meta or {}).get("log_path") or (exit_meta or {}).get("log_path") or "")
    )
    session_text = ""
    if session_log_path and os.path.isfile(session_log_path):
        try:
            with open(session_log_path, "rb") as rf:
                session_text = _decode_log_bytes(rf.read()[-160000:])
        except Exception:
            session_text = ""

    parsed = parse_rpa_studio_log(session_text, executor_exit=exit_meta)
    duration_ms = round((time.monotonic() - t0) * 1000.0, 1)
    ok_flag = bool(parsed["ok"]) and not timed_out and not cancelled

    screenshot_obj: Optional[Dict[str, Any]] = None
    windows_snapshot: List[Dict[str, Any]] = []
    if not ok_flag and capture_on_failure:
        shot = capture_desktop_screenshot(max_width=1440, quality=75)
        if shot.get("ok"):
            screenshot_obj = shot
        windows_snapshot = inspect_visible_windows(limit=25)

    main_py_diag: Dict[str, Any] = {}
    if not ok_flag:
        main_py_diag = _extract_main_py_diagnostic(
            abs_target,
            str(parsed.get("traceback") or ""),
            prev_mtime=prev_main_py_mtime,
        )

    evidence_files = _scan_recent_evidence(abs_target, started_wall - 1.5)
    stderr_extra = ""
    if cancelled:
        stderr_extra = "\n[DCM_CANCELLED] 用户手动强制停止了设计器试跑"
    elif timed_out:
        stderr_extra = f"\n[DCM_TIMEOUT] 设计器试跑超时（>{timeout_sec}s）"
    return {
        "ok": ok_flag,
        "code": "OK" if ok_flag else ("CANCELLED" if cancelled else ("TIMEOUT" if timed_out else "RUNTIME_ERROR")),
        "cancelled": cancelled,
        "timed_out": timed_out,
        "run_engine": "studio",
        "hotkey": hotkey,
        "entry_flow": entry_flow,
        "target_dir": abs_target,
        "session_id": session_id,
        "log_path": session_log_path,
        "cmd_code": parsed["cmd_code"],
        "cmd_msg": parsed["cmd_msg"],
        "returncode": 0 if ok_flag else 1,
        "duration_ms": duration_ms,
        "executed_steps": parsed["executed_steps"],
        "last_step": parsed["last_step"],
        "stdout": parsed["stdout"],
        "stderr": (parsed["stderr"] + stderr_extra).strip(),
        "traceback": parsed["traceback"],
        "main_py_excerpt": str(main_py_diag.get("main_py_excerpt") or ""),
        "main_py_info": main_py_diag.get("main_py_info") or {},
        "screenshot": screenshot_obj,
        "screenshot_b64": str((screenshot_obj or {}).get("image_base64") or ""),
        "visible_windows": windows_snapshot,
        "evidence_files": evidence_files,
        "message": "试跑已被用户强制停止" if cancelled else "",
    }


def _extract_traceback(text: str) -> str:
    marker = "Traceback (most recent call last):"
    idx = (text or "").rfind(marker)
    if idx == -1:
        return ""
    return (text[idx:] or "").strip()[:8000]


def run_project_on_client(params: Dict[str, Any], custom_isrpa_dir: str = "") -> Dict[str, Any]:
    """使用 ISRPA pythons.exe 无头试跑 codes/Main.py（支持全流程 Main 或单个子流程，含步骤定位、失败截图与取证扫描）。"""
    target_dir = str(params.get("target_dir") or "").strip()
    entry_flow = str(params.get("entry_flow") or "Main").strip() or "Main"
    timeout_sec = max(5, min(int(params.get("timeout_seconds") or 120), 300))
    enforce_mail_draft = bool(
        params.get("require_draft_mail")
        if "require_draft_mail" in params
        else params.get("enforce_mail_draft", True)
    )
    capture_on_failure = bool(
        params.get("capture_screenshot_on_fail")
        if "capture_screenshot_on_fail" in params
        else params.get("capture_on_failure", True)
    )

    if not target_dir:
        return {"ok": False, "code": "MISSING_TARGET_DIR", "message": "缺少 target_dir 目标工程路径"}
    abs_target = os.path.abspath(target_dir)
    main_py = os.path.join(abs_target, "codes", "Main.py")
    if not os.path.isfile(main_py):
        return {
            "ok": False,
            "code": "MISSING_MAIN_PY",
            "message": f"未找到可执行入口 {main_py}，请先点击「同步工程到客户机」",
        }

    if enforce_mail_draft:
        block_msg = _check_mail_draft_safety(abs_target)
        if block_msg:
            return {"ok": False, "code": "MAIL_SEND_MODE_BLOCKED", "message": block_msg}

    isrpa = detect_isrpa_installation(custom_isrpa_dir)
    py_exe = isrpa.get("python_exe") or sys.executable
    codes_dir = os.path.join(abs_target, "codes")

    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    prev_pp = env.get("PYTHONPATH") or ""
    env["PYTHONPATH"] = codes_dir + (os.pathsep + prev_pp if prev_pp else "")

    started_wall = time.time()
    t0 = time.monotonic()
    returncode = -1
    stdout_txt = ""
    stderr_txt = ""
    timed_out = False
    cancelled = False

    cancel_event = threading.Event()
    proc: Optional[subprocess.Popen] = None
    out_chunks: List[bytes] = []
    err_chunks: List[bytes] = []

    def _drain_stream(stream: Any, bucket: List[bytes]) -> None:
        try:
            while True:
                chunk = stream.read(4096)
                if not chunk:
                    break
                bucket.append(chunk)
        except Exception:
            pass

    try:
        proc = subprocess.Popen(
            [py_exe, "-u", main_py, "--flow", entry_flow],
            cwd=abs_target,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            **_win_subprocess_kwargs(),
        )
        with _ACTIVE_RUN_LOCK:
            _ACTIVE_RUN_STATE.update(
                {
                    "active": True,
                    "cancel_event": cancel_event,
                    "engine": "headless",
                    "proc": proc,
                    "studio_hwnd": 0,
                    "target_dir": abs_target,
                }
            )
        t_out = threading.Thread(target=_drain_stream, args=(proc.stdout, out_chunks), daemon=True)
        t_err = threading.Thread(target=_drain_stream, args=(proc.stderr, err_chunks), daemon=True)
        t_out.start()
        t_err.start()

        deadline = time.monotonic() + float(timeout_sec)
        while True:
            rc = proc.poll()
            if rc is not None:
                returncode = int(rc)
                break
            if cancel_event.is_set():
                cancelled = True
                try:
                    if sys.platform == "win32":
                        subprocess.run(
                            ["taskkill", "/F", "/PID", str(proc.pid), "/T"],
                            capture_output=True,
                            timeout=5,
                            **_win_subprocess_kwargs(),
                        )
                    else:
                        proc.kill()
                except Exception:
                    pass
                returncode = -1
                break
            if time.monotonic() >= deadline:
                timed_out = True
                try:
                    if sys.platform == "win32":
                        subprocess.run(
                            ["taskkill", "/F", "/PID", str(proc.pid), "/T"],
                            capture_output=True,
                            timeout=5,
                            **_win_subprocess_kwargs(),
                        )
                    else:
                        proc.kill()
                except Exception:
                    pass
                returncode = -1
                break
            time.sleep(0.2)

        t_out.join(timeout=2.0)
        t_err.join(timeout=2.0)
        stdout_txt = b"".join(out_chunks).decode("utf-8", errors="replace")[:24000]
        stderr_txt = b"".join(err_chunks).decode("utf-8", errors="replace")[:12000]
        if cancelled:
            stderr_txt = (stderr_txt + "\n[DCM_CANCELLED] 用户手动强制停止了无头试跑").strip()
        elif timed_out:
            stderr_txt = (stderr_txt + f"\n[DCM_TIMEOUT] 实机试跑超时（>{timeout_sec}s）").strip()
    except Exception as exc:
        returncode = -1
        stderr_txt = f"拉起试跑进程异常: {exc}"
    finally:
        if proc is not None:
            for stream in (proc.stdout, proc.stderr):
                if stream is not None:
                    try:
                        stream.close()
                    except Exception:
                        pass
        with _ACTIVE_RUN_LOCK:
            if _ACTIVE_RUN_STATE.get("cancel_event") is cancel_event:
                _ACTIVE_RUN_STATE["active"] = False
                _ACTIVE_RUN_STATE["proc"] = None
                _ACTIVE_RUN_STATE["target_dir"] = ""

    duration_ms = round((time.monotonic() - t0) * 1000.0, 1)

    executed_steps: List[Dict[str, str]] = []
    for ln in stdout_txt.splitlines():
        m = _STEP_LINE_RE.search(ln)
        if m:
            executed_steps.append(
                {
                    "flow": m.group(1).strip(),
                    "node_id": m.group(2).strip(),
                    "title": m.group(3).strip(),
                }
            )
    last_step = executed_steps[-1] if executed_steps else None
    tb_text = _extract_traceback(stderr_txt) or _extract_traceback(stdout_txt)

    screenshot_obj: Optional[Dict[str, Any]] = None
    windows_snapshot: List[Dict[str, Any]] = []
    if returncode != 0 and not cancelled and capture_on_failure:
        shot = capture_desktop_screenshot(max_width=1440, quality=75)
        if shot.get("ok"):
            screenshot_obj = shot
        windows_snapshot = inspect_visible_windows(limit=25)

    ok_flag = returncode == 0 and not timed_out and not cancelled
    main_py_diag: Dict[str, Any] = {}
    if not ok_flag:
        main_py_diag = _extract_main_py_diagnostic(abs_target, tb_text)

    evidence_files = _scan_recent_evidence(abs_target, started_wall - 1.5)
    shot_b64 = str((screenshot_obj or {}).get("image_base64") or "")
    return {
        "ok": ok_flag,
        "code": "OK" if ok_flag else ("CANCELLED" if cancelled else ("TIMEOUT" if timed_out else "RUNTIME_ERROR")),
        "cancelled": cancelled,
        "timed_out": timed_out,
        "entry_flow": entry_flow,
        "target_dir": abs_target,
        "python_exe": py_exe,
        "returncode": returncode,
        "duration_ms": duration_ms,
        "executed_steps": executed_steps[-60:],
        "last_step": last_step,
        "stdout": stdout_txt,
        "stderr": stderr_txt,
        "traceback": tb_text,
        "main_py_excerpt": str(main_py_diag.get("main_py_excerpt") or ""),
        "main_py_info": main_py_diag.get("main_py_info") or {},
        "screenshot": screenshot_obj,
        "screenshot_b64": shot_b64,
        "visible_windows": windows_snapshot,
        "evidence_files": evidence_files,
        "message": "试跑已被用户强制停止" if cancelled else "",
    }


def _classify_evidence_kind(filename: str) -> str:
    ext = os.path.splitext(filename or "")[1].lower()
    if ext in (".png", ".jpg", ".jpeg", ".bmp", ".webp"):
        return "screenshot"
    if ext in (".log", ".txt"):
        return "log"
    if ext in (".msg", ".eml"):
        return "mail_msg"
    if ext in (".csv", ".json", ".xlsx", ".xls"):
        return "data"
    return "other"


def _encode_image_preview_b64(file_path: str, max_width: int = 1280, max_bytes: int = 350 * 1024) -> Tuple[str, str]:
    """将证据图片压缩编码为 <=350KB JPEG Base64（无 PIL 时小图原样降级）。"""
    ext = os.path.splitext(file_path)[1].lower()
    try:
        from PIL import Image  # type: ignore

        with Image.open(file_path) as im:
            rgb = im.convert("RGB")
            w, h = rgb.size
            if max_width > 0 and w > max_width:
                ratio = float(max_width) / float(w)
                rgb = rgb.resize((max_width, max(1, int(h * ratio))))
            for qual in (75, 55, 40):
                out_buf = io.BytesIO()
                rgb.save(out_buf, format="JPEG", quality=qual, optimize=True)
                raw = out_buf.getvalue()
                if len(raw) <= max_bytes or qual == 40:
                    return base64.b64encode(raw).decode("ascii"), "image/jpeg"
    except Exception:
        pass
    try:
        with open(file_path, "rb") as rf:
            raw = rf.read(max_bytes + 1)
        if len(raw) <= max_bytes:
            mime = "image/png" if ext == ".png" else ("image/bmp" if ext == ".bmp" else "image/jpeg")
            return base64.b64encode(raw).decode("ascii"), mime
    except Exception:
        pass
    return "", ""


def _read_text_excerpt(file_path: str, tail_mode: bool = False, limit: int = 4000) -> str:
    data = b""
    try:
        with open(file_path, "rb") as rf:
            if tail_mode:
                rf.seek(0, os.SEEK_END)
                sz = rf.tell()
                rf.seek(max(0, sz - limit * 3), os.SEEK_SET)
            data = rf.read(limit * 3)
    except Exception:
        return ""
    for enc in ("utf-8", "gbk", "latin-1"):
        try:
            txt = data.decode(enc)
            return txt[-limit:] if tail_mode else txt[:limit]
        except Exception:
            continue
    return data.decode("utf-8", errors="replace")[:limit]


def _collect_outlook_drafts_readonly(abs_target: str, limit: int = 10) -> Tuple[List[Dict[str, Any]], str]:
    """仅只读探查已打开 Outlook 实例的草稿箱（olFolderDrafts=16），避免弹窗阻塞。"""
    if not sys.platform.startswith("win"):
        return [], "非 Windows 环境跳过 Outlook 草稿采集"
    try:
        import win32com.client  # type: ignore
    except Exception:
        return [], "未安装 win32com，跳过 Outlook 草稿采集"

    try:
        app = win32com.client.GetActiveObject("Outlook.Application")
    except Exception:
        return [], "未检测到运行中的 OUTLOOK.EXE 实例，跳过草稿箱采集"

    drafts_list: List[Dict[str, Any]] = []
    saved_dir = os.path.join(abs_target, "sit_evidence", "outlook_drafts")
    try:
        ns = app.GetNamespace("MAPI")
        folder = ns.GetDefaultFolder(16)  # olFolderDrafts
        items = folder.Items
        try:
            items.Sort("[CreationTime]", True)
        except Exception:
            pass
        cnt = int(getattr(items, "Count", 0) or 0)
        for idx in range(1, min(cnt, limit) + 1):
            try:
                it = items.Item(idx)
                subj = str(getattr(it, "Subject", "") or "")
                to_addr = str(getattr(it, "To", "") or "")
                cc_addr = str(getattr(it, "CC", "") or "")
                ctime = str(getattr(it, "CreationTime", "") or "")
                body_prev = str(getattr(it, "Body", "") or "").strip()[:300]
                msg_rel = ""
                if idx <= 3:
                    try:
                        os.makedirs(saved_dir, exist_ok=True)
                        msg_name = f"draft_{idx:02d}.msg"
                        msg_abs = os.path.join(saved_dir, msg_name)
                        it.SaveAs(msg_abs, 3)  # olMSG
                        msg_rel = os.path.relpath(msg_abs, abs_target).replace("\\", "/")
                    except Exception:
                        msg_rel = ""
                drafts_list.append(
                    {
                        "subject": subj,
                        "to": to_addr,
                        "cc": cc_addr,
                        "created_at": ctime,
                        "body_preview": body_prev,
                        "saved_msg_rel_path": msg_rel,
                    }
                )
            except Exception:
                continue
        return drafts_list, f"已从草稿箱采集 {len(drafts_list)} 封邮件草稿"
    except Exception as exc:
        return drafts_list, f"读取 Outlook 草稿箱异常: {exc}"


def collect_sit_evidence(params: Dict[str, Any], custom_isrpa_dir: str = "") -> Dict[str, Any]:
    """在客户机采集 SIT 实机证据（截图/日志/CSV或JSON摘录/.msg或.eml邮件/Outlook草稿/桌面收尾截图）。"""
    _ = custom_isrpa_dir
    target_dir = str(params.get("target_dir") or "").strip()
    if not target_dir:
        return {"ok": False, "code": "MISSING_TARGET_DIR", "message": "缺少 target_dir 目标工程路径"}
    abs_target = os.path.abspath(target_dir)
    if not os.path.isdir(abs_target):
        return {"ok": False, "code": "DIR_NOT_FOUND", "message": f"工程目录不存在: {abs_target}"}

    since_ts = float(params.get("since_ts") or 0.0)
    include_outlook = bool(params.get("include_outlook_drafts", True))
    capture_final = bool(params.get("capture_final_screenshot", True))
    max_files = max(1, min(int(params.get("max_files") or 30), 60))

    final_shot_b64 = ""
    if capture_final:
        shot = capture_desktop_screenshot(max_width=1440, quality=75)
        if shot.get("ok") and shot.get("image_base64"):
            final_shot_b64 = str(shot["image_base64"])
            try:
                ev_dir = os.path.join(abs_target, "sit_evidence")
                os.makedirs(ev_dir, exist_ok=True)
                with open(os.path.join(ev_dir, "sit_desktop_final.jpg"), "wb") as wf:
                    wf.write(base64.b64decode(final_shot_b64.encode("ascii")))
            except Exception:
                pass

    outlook_drafts: List[Dict[str, Any]] = []
    outlook_note = "已跳过 Outlook 草稿采集"
    if include_outlook:
        outlook_drafts, outlook_note = _collect_outlook_drafts_readonly(abs_target, limit=10)

    candidates: List[Tuple[float, str, str, int]] = []
    scan_dirs = ("sit_evidence", "work_data", "screenshots", "logs", "output")
    for sub_rel in scan_dirs:
        scan_root = os.path.join(abs_target, sub_rel)
        if not os.path.isdir(scan_root):
            continue
        for root_walk, _dirs, files in os.walk(scan_root):
            for fn in files:
                fp = os.path.join(root_walk, fn)
                try:
                    st = os.stat(fp)
                    if since_ts > 0.0 and st.st_mtime < (since_ts - 2.0):
                        continue
                    rel_p = os.path.relpath(fp, abs_target).replace("\\", "/")
                    candidates.append((float(st.st_mtime), fp, rel_p, int(st.st_size)))
                except Exception:
                    continue

    candidates.sort(key=lambda x: x[0], reverse=True)
    candidates = candidates[:max_files]

    items: List[Dict[str, Any]] = []
    counts: Dict[str, int] = {
        "total": 0,
        "screenshot": 0,
        "log": 0,
        "mail_msg": 0,
        "data": 0,
        "other": 0,
        "outlook_drafts": len(outlook_drafts),
    }

    for mtime_val, fp, rel_p, sz in candidates:
        fn = os.path.basename(fp)
        kind = _classify_evidence_kind(fn)
        counts["total"] += 1
        counts[kind] = counts.get(kind, 0) + 1

        entry: Dict[str, Any] = {
            "name": fn,
            "rel_path": rel_p,
            "kind": kind,
            "size": sz,
            "mtime": int(mtime_val),
        }
        if kind == "screenshot":
            b64, mime = _encode_image_preview_b64(fp)
            if b64:
                entry["preview_b64"] = b64
                entry["mime_type"] = mime
        elif kind == "log":
            entry["excerpt"] = _read_text_excerpt(fp, tail_mode=True, limit=4000)
        elif kind == "mail_msg":
            if os.path.splitext(fn)[1].lower() == ".eml":
                entry["excerpt"] = _read_text_excerpt(fp, tail_mode=False, limit=2000)
        elif kind == "data":
            if os.path.splitext(fn)[1].lower() in (".csv", ".json"):
                entry["excerpt"] = _read_text_excerpt(fp, tail_mode=False, limit=2000)
        items.append(entry)

    return {
        "ok": True,
        "target_dir": abs_target,
        "collected_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "summary": counts,
        "items": items,
        "outlook_drafts": outlook_drafts,
        "outlook_drafts_note": outlook_note,
        "final_screenshot_b64": final_shot_b64,
    }


def execute_rpc_action(
    action: str,
    params: Optional[Dict[str, Any]] = None,
    custom_isrpa_dir: str = "",
) -> Dict[str, Any]:
    """统一执行云端下发的客户机代理 RPC 动作。"""
    act = (action or "").strip().lower()
    p = params if isinstance(params, dict) else {}
    try:
        if act == "env_probe":
            return run_env_probe(p, custom_isrpa_dir=custom_isrpa_dir)
        if act == "screenshot":
            return capture_desktop_screenshot(
                max_width=int(p.get("max_width") or 1440),
                quality=int(p.get("quality") or 75),
            )
        if act == "inspect_windows":
            wins = inspect_visible_windows(limit=int(p.get("limit") or 40))
            return {"ok": True, "windows": wins, "count": len(wins)}
        if act == "studio_status":
            return {"ok": True, **detect_isrpa_installation(custom_isrpa_dir)}
        if act == "open_studio":
            return open_studio(p, custom_isrpa_dir=custom_isrpa_dir)
        if act == "sync_project":
            return sync_native_project_zip(p, custom_isrpa_dir=custom_isrpa_dir)
        if act == "run_project":
            return run_project_on_client(p, custom_isrpa_dir=custom_isrpa_dir)
        if act == "run_in_studio":
            return run_in_studio(p, custom_isrpa_dir=custom_isrpa_dir)
        if act == "stop_run":
            return stop_active_run(p, custom_isrpa_dir=custom_isrpa_dir)
        if act == "fetch_latest_studio_log":
            return fetch_latest_studio_log(p, custom_isrpa_dir=custom_isrpa_dir)
        if act == "collect_sit_evidence":
            return collect_sit_evidence(p, custom_isrpa_dir=custom_isrpa_dir)
        if act == "list_dir":
            return list_directory(p)
        if act == "run_python":
            return run_python_snippet(p, custom_isrpa_dir=custom_isrpa_dir)
        return {"ok": False, "message": f"未知 RPC 动作: {action}"}
    except Exception as exc:
        return {"ok": False, "message": f"执行 {action} 异常: {exc}"}


def _build_ssl_context(ws_url: str, insecure: bool) -> Optional[ssl.SSLContext]:
    if not ws_url.lower().startswith("wss://"):
        return None
    if insecure:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return ctx
    return ssl.create_default_context()


def _extract_ws_close_info(exc: BaseException) -> Tuple[Optional[int], str]:
    rcvd = getattr(exc, "rcvd", None)
    if rcvd is not None:
        return getattr(rcvd, "code", None), str(getattr(rcvd, "reason", "") or "")
    code = getattr(exc, "code", None)
    reason = str(getattr(exc, "reason", "") or "")
    return (int(code) if isinstance(code, int) else None), reason


async def _serve_once(
    ws_url: str,
    token: str,
    agent_id: str,
    custom_isrpa_dir: str,
    insecure: bool,
) -> bool:
    import websockets  # type: ignore

    isrpa = detect_isrpa_installation(custom_isrpa_dir)
    hostname = socket.gethostname()
    try:
        os_user = getpass.getuser()
    except Exception:
        os_user = ""

    parsed = urlparse(ws_url)
    qs = urlencode(
        {
            "agent_id": agent_id,
            "hostname": hostname,
            "os_user": os_user,
            "isrpa_dir": isrpa.get("root_dir") or "",
            "python_version": platform.python_version(),
        }
    )
    full_url = urlunparse(parsed._replace(query=qs))
    ssl_ctx = _build_ssl_context(full_url, insecure=insecure)

    connect_kwargs: Dict[str, Any] = {
        "ping_interval": 20,
        "ping_timeout": 20,
        "max_size": 32 * 1024 * 1024,
    }
    if ssl_ctx is not None:
        connect_kwargs["ssl"] = ssl_ctx
    sig = inspect.signature(websockets.connect)
    if "additional_headers" in sig.parameters:
        connect_kwargs["additional_headers"] = {"Authorization": f"Bearer {token}"}
    elif "extra_headers" in sig.parameters:
        connect_kwargs["extra_headers"] = {"Authorization": f"Bearer {token}"}

    loop = asyncio.get_event_loop()
    async with websockets.connect(full_url, **connect_kwargs) as ws:
        hello = {
            "type": "hello",
            "agent_id": agent_id,
            "hostname": hostname,
            "os_user": os_user,
            "isrpa_dir": isrpa.get("root_dir") or "",
            "studio_running": bool(isrpa.get("studio_running")),
            "python_version": platform.python_version(),
            "capabilities": [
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
            ],
        }
        await ws.send(json.dumps(hello, ensure_ascii=False))
        print(
            f"[dcm_client_agent] 已连接云端网关 (agent_id={agent_id}, host={hostname}, isrpa={isrpa.get('root_dir') or '未探测到'})",
            flush=True,
        )

        stop_evt = asyncio.Event()

        async def _heartbeat_loop() -> None:
            while not stop_evt.is_set():
                try:
                    await asyncio.wait_for(stop_evt.wait(), timeout=HEARTBEAT_INTERVAL_SEC)
                    break
                except asyncio.TimeoutError:
                    cur_isrpa = await loop.run_in_executor(None, detect_isrpa_installation, custom_isrpa_dir)
                    await ws.send(
                        json.dumps(
                            {
                                "type": "heartbeat",
                                "agent_id": agent_id,
                                "hostname": hostname,
                                "studio_running": bool(cur_isrpa.get("studio_running")),
                                "isrpa_dir": cur_isrpa.get("root_dir") or "",
                                "ts": int(time.time()),
                            },
                            ensure_ascii=False,
                        )
                    )

        hb_task = asyncio.ensure_future(_heartbeat_loop())
        active_rpc_tasks: Set[asyncio.Task] = set()

        def _execute_serialized(act: str, prm: Dict[str, Any]) -> Dict[str, Any]:
            with _RPC_EXEC_LOCK:
                return execute_rpc_action(act, prm, custom_isrpa_dir)

        async def _dispatch_rpc(req_id_val: str, act_val: str, prm_val: Dict[str, Any]) -> None:
            try:
                res = await loop.run_in_executor(None, _execute_serialized, act_val, prm_val)
            except Exception as exc:
                res = {"ok": False, "message": f"执行 {act_val} 异常: {exc}"}
            try:
                await ws.send(
                    json.dumps(
                        {
                            "type": "rpc_result",
                            "req_id": req_id_val,
                            "action": act_val,
                            "result": res,
                        },
                        ensure_ascii=False,
                    )
                )
            except Exception:
                pass

        try:
            async for raw_msg in ws:
                try:
                    msg = json.loads(raw_msg)
                except Exception:
                    continue
                if not isinstance(msg, dict):
                    continue
                if msg.get("type") == "rpc_call":
                    req_id = str(msg.get("req_id") or "")
                    action = str(msg.get("action") or "")
                    params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
                    if action.strip().lower() == "stop_run":
                        stop_res = await loop.run_in_executor(
                            None, stop_active_run, params, custom_isrpa_dir
                        )
                        await ws.send(
                            json.dumps(
                                {
                                    "type": "rpc_result",
                                    "req_id": req_id,
                                    "action": action,
                                    "result": stop_res,
                                },
                                ensure_ascii=False,
                            )
                        )
                        continue
                    t_rpc = asyncio.ensure_future(_dispatch_rpc(req_id, action, params))
                    active_rpc_tasks.add(t_rpc)
                    t_rpc.add_done_callback(active_rpc_tasks.discard)
        finally:
            stop_evt.set()
            hb_task.cancel()
            for t_rpc in list(active_rpc_tasks):
                t_rpc.cancel()
            try:
                await hb_task
            except BaseException:
                pass
    return True


async def run_agent_forever(
    ws_url: str,
    token: str,
    agent_id: str,
    custom_isrpa_dir: str = "",
    insecure: bool = False,
) -> None:
    while True:
        try:
            print(f"[dcm_client_agent] 正在连接云端网关: {ws_url}", flush=True)
            await _serve_once(ws_url, token, agent_id, custom_isrpa_dir, insecure)
            print(f"[dcm_client_agent] 连接正常结束，{RECONNECT_DELAY_SEC}s 后重连...", flush=True)
        except Exception as exc:
            code, reason = _extract_ws_close_info(exc)
            if code in (4001, 4003):
                print(f"[dcm_client_agent] 鉴权失败停止重连 (code={code}): {reason}", flush=True)
                return
            if code == 4009:
                print(f"[dcm_client_agent] 同 agent_id 已被新连接接管，本进程退出: {reason}", flush=True)
                return
            print(f"[dcm_client_agent] 连接断开或异常: {exc}，{RECONNECT_DELAY_SEC}s 后自动重连...", flush=True)
        await asyncio.sleep(RECONNECT_DELAY_SEC)


def main() -> None:
    parser = argparse.ArgumentParser(description="DCM 客户机免安装绿色代理")
    parser.add_argument("--server", default=DEFAULT_AGENT_SERVER_URL, help="云端 WebSocket 地址")
    parser.add_argument(
        "--token",
        default=os.environ.get("DCM_AGENT_TOKEN") or os.environ.get("RPA_BRIDGE_TOKEN") or "",
        help="接入密钥（与云端 RPA_BRIDGE_TOKEN 一致）",
    )
    parser.add_argument(
        "--agent-id",
        default=_sanitize_agent_id(f"agent_{socket.gethostname()}"),
        help="客户机标识（默认按主机名生成）",
    )
    parser.add_argument("--isrpa-dir", default="", help="可选指定 ISRPA 安装目录")
    parser.add_argument("--insecure", action="store_true", help="跳过 TLS 证书校验（仅测试用）")
    args = parser.parse_args()

    token = (args.token or "").strip()
    if not token:
        print("[dcm_client_agent] 错误: 请通过 --token 或环境变量 DCM_AGENT_TOKEN 提供接入 Token", file=sys.stderr)
        sys.exit(2)

    agent_id = _sanitize_agent_id(args.agent_id)
    try:
        asyncio.get_event_loop().run_until_complete(
            run_agent_forever(
                ws_url=args.server.strip(),
                token=token,
                agent_id=agent_id,
                custom_isrpa_dir=args.isrpa_dir.strip(),
                insecure=bool(args.insecure),
            )
        )
    except KeyboardInterrupt:
        print("\n[dcm_client_agent] 已手动退出")


if __name__ == "__main__":
    main()
