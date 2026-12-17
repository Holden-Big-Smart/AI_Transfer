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
import time
from typing import Any, Dict, List, Optional, Tuple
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
        if os.path.exists(os.path.join(parent, "RPAStudio.exe")) or os.path.exists(
            os.path.join(parent, "RPAPlayer.exe")
        ):
            candidates.append(parent)
    except Exception:
        pass

    for c in _DEFAULT_ISRPA_CANDIDATES:
        candidates.append(c)

    for cand in candidates:
        if cand and os.path.isdir(cand):
            if (
                os.path.exists(os.path.join(cand, "RPAStudio.exe"))
                or os.path.exists(os.path.join(cand, "RPAPlayer.exe"))
                or os.path.exists(os.path.join(cand, "Python", "pythons.exe"))
            ):
                return os.path.abspath(cand)
    return ""


def detect_isrpa_installation(custom_dir: str = "") -> Dict[str, Any]:
    """探测客户机艺赛旗设计器、机器人与内置 Python 状态。"""
    root = _find_isrpa_root(custom_dir)
    studio_exe = os.path.join(root, "RPAStudio.exe") if root else ""
    player_exe = os.path.join(root, "RPAPlayer.exe") if root else ""
    python_exe = os.path.join(root, "Python", "pythons.exe") if root else ""

    procs = _list_running_processes()
    lower_names = {str(p.get("name") or "").lower() for p in procs}
    studio_running = "rpastudio.exe" in lower_names
    player_running = "rpaplayer.exe" in lower_names or "rpaexec.exe" in lower_names

    pkg_status: Dict[str, bool] = {}
    for mod_name in _PROBE_PACKAGES:
        try:
            pkg_status[mod_name] = importlib.util.find_spec(mod_name) is not None
        except Exception:
            pkg_status[mod_name] = False

    return {
        "installed": bool(root),
        "root_dir": root,
        "studio_exe": studio_exe if (studio_exe and os.path.exists(studio_exe)) else "",
        "player_exe": player_exe if (player_exe and os.path.exists(player_exe)) else "",
        "python_exe": python_exe if (python_exe and os.path.exists(python_exe)) else sys.executable,
        "studio_running": studio_running,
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

    if not b64_zip:
        return {"ok": False, "code": "MISSING_ZIP", "message": "缺少 zip_base64 参数"}
    if not target_dir:
        return {"ok": False, "code": "MISSING_TARGET_DIR", "message": "缺少 target_dir 目标工程路径"}

    isrpa = detect_isrpa_installation(custom_isrpa_dir)
    if isrpa.get("studio_running") and not force_when_running:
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
    existing_cfg_path = os.path.join(abs_target, "conf", "config.ini")
    has_existing_cfg = os.path.isfile(existing_cfg_path)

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
            if rel_path.lower() == "conf/config.ini" and preserve_config and has_existing_cfg:
                out_rel = "conf/config.ini.latest"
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
    return {
        "ok": True,
        "target_dir": abs_target,
        "written_files": written_files,
        "backup_zip": backup_zip_path,
        "config_preserved": config_preserved,
        "project_pro_path": pro_path if os.path.exists(pro_path) else "",
        "studio_running": False,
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
    isrpa = detect_isrpa_installation(custom_isrpa_dir)
    studio_exe = isrpa.get("studio_exe") or ""
    if not studio_exe:
        return {"ok": False, "message": "未找到 RPAStudio.exe"}
    pro_path = str(params.get("project_pro_path") or "").strip()
    cmd = [studio_exe]
    if pro_path and os.path.isfile(pro_path):
        cmd.append(pro_path)
    try:
        subprocess.Popen(cmd, cwd=os.path.dirname(studio_exe))
        return {"ok": True, "launched": True, "studio_exe": studio_exe, "project_pro_path": pro_path}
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
    for cand in (
        os.path.join(project_dir, "conf", "config.ini"),
        os.path.join(project_dir, "config.ini"),
    ):
        if not os.path.isfile(cand):
            continue
        parser = configparser.ConfigParser()
        try:
            parser.read(cand, encoding="utf-8")
        except Exception:
            try:
                parser.read(cand, encoding="gbk")
            except Exception:
                continue
        if parser.has_option("mail", "send_mode"):
            mode_val = str(parser.get("mail", "send_mode") or "").strip().lower()
            if mode_val and mode_val != "draft":
                return (
                    f"检测到 {os.path.basename(cand)} 中 [mail] send_mode={mode_val}（非 draft），"
                    "为防止自动化试跑误发真实客户邮件已被安全门控拦截。如需试跑请保持 send_mode = draft 或关闭草稿强制门控。"
                )
    return None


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

    try:
        proc = subprocess.run(
            [py_exe, "-u", main_py, "--flow", entry_flow],
            cwd=abs_target,
            env=env,
            capture_output=True,
            timeout=timeout_sec,
            **_win_subprocess_kwargs(),
        )
        returncode = int(proc.returncode)
        stdout_txt = (proc.stdout or b"").decode("utf-8", errors="replace")[:24000]
        stderr_txt = (proc.stderr or b"").decode("utf-8", errors="replace")[:12000]
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        returncode = -1
        stdout_txt = (exc.stdout or b"").decode("utf-8", errors="replace")[:24000] if isinstance(exc.stdout, bytes) else ""
        stderr_txt = ((exc.stderr or b"").decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else "") + f"\n[DCM_TIMEOUT] 实机试跑超时（>{timeout_sec}s）"
    except Exception as exc:
        returncode = -1
        stderr_txt = f"拉起试跑进程异常: {exc}"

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
    if returncode != 0 and capture_on_failure:
        shot = capture_desktop_screenshot(max_width=1440, quality=75)
        if shot.get("ok"):
            screenshot_obj = shot
        windows_snapshot = inspect_visible_windows(limit=25)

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
                    if st.st_mtime >= started_wall - 1.5:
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

    ok_flag = returncode == 0 and not timed_out
    shot_b64 = str((screenshot_obj or {}).get("image_base64") or "")
    return {
        "ok": ok_flag,
        "code": "OK" if ok_flag else ("TIMEOUT" if timed_out else "RUNTIME_ERROR"),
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
        "screenshot": screenshot_obj,
        "screenshot_b64": shot_b64,
        "visible_windows": windows_snapshot,
        "evidence_files": evidence_files,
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
                    res = await loop.run_in_executor(
                        None,
                        execute_rpc_action,
                        action,
                        params,
                        custom_isrpa_dir,
                    )
                    await ws.send(
                        json.dumps(
                            {
                                "type": "rpc_result",
                                "req_id": req_id,
                                "action": action,
                                "result": res,
                            },
                            ensure_ascii=False,
                        )
                    )
        finally:
            stop_evt.set()
            hb_task.cancel()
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
