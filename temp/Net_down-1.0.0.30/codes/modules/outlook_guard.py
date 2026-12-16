"""
================================================================================
模块名称：outlook_guard.py
存放路径：modules/outlook_guard.py
功能概述：Outlook 客户端环境守护与进程预热模块。
          1. 基于 Windows 原生 kernel32 进程快照 API（CreateToolhelp32Snapshot）检测
             OUTLOOK.EXE 进程（彻底摆脱 tasklist/WMI 报错及 32/64 位重定向问题）；
          2. 结合 COM 活动对象探测（GetActiveObject）与 MAPI 底层探活，识别已运行的健康实例
             或处于退出中的无界面 -Embedding 濒死进程；
          3. 若 Outlook 未运行，自动定位默认安装路径并以正常桌面窗口模式拉起，轮询直至
             MAPI 会话与邮箱账户完全就绪后放行。
依赖包：pywin32 (pip install pywin32)；ctypes、os、time、shutil、subprocess、winreg、datetime、typing 为标准库

【调用方式】
    import importlib
    sdk = importlib.import_module("modules.outlook_guard")
    result = sdk.ensure_outlook_ready(params)

【入参说明 (params: dict | None)】
    所有参数均为可选，传入空字典 {} 或不传时全部使用默认配置：
    - outlook_path (str | None, 可选): OUTLOOK.EXE 绝对路径。留空或 None 时自动探测默认安装路径。
    - timeout (int | float, 可选): 启动后等待 MAPI 就绪的最大超时时间（秒），默认 30。
    - poll_interval (float, 可选): MAPI 就绪探活的轮询间隔（秒），默认 1.0。
    - start_minimized (bool, 可选): 冷启动拉起 Outlook 时是否后台最小化窗口，默认 True。
    - require_account (bool, 可选): 是否强制校验至少挂载 1 个邮箱账户才算就绪，默认 True。
    - force_kill_hung (bool, 可选): 若检测到残留僵死进程且等待退出超时，是否强制结束重建，默认 False。

【出参说明 (return: dict)】
    标准返回结构：{"status": bool, "msg": str, "data": dict | None}
    - status (bool): True 表示 Outlook 已就绪可安全收发邮件，False 表示启动或 MAPI 就绪超时
    - msg (str): 执行结果描述或具体异常原因
    - data (dict | None): 就绪时的环境详情，失败时为 None。包含字段：
        * action (str): "already_running"（已有健康实例直接复用）或 "cold_started"（新拉起桌面实例）
        * pids (list[int]): 当前检测到的 OUTLOOK.EXE 进程 PID 列表
        * outlook_path (str | None): 实际使用的 OUTLOOK.EXE 路径
        * account_count (int): 当前已加载的邮箱账户数量
        * accounts (list[str]): 当前已就绪的邮箱 SMTP 地址列表
        * cost_sec (float): 本次检测与预热总耗时（秒）
        * diag_logs (list[str]): 详细诊断日志列表

【对接注意事项】
    1. 推荐放置在 RPA 主流程最前端（下载配置之后、接收邮件之前）执行一次，确保整个业务周期内
       Outlook 以正常桌面模式常驻，后续收信与异常报警发信均可 0 延迟复用同一健康实例。
    2. 已内置 32 位 Python（如 ISRPA 内置 pythons.exe）与 64 位 Office 混装兼容逻辑。
================================================================================
"""

import ctypes
from ctypes import wintypes
from datetime import datetime
import os
import shutil
import subprocess
import sys
import time
import traceback
from typing import Any, Dict, List, Optional, Tuple
import winreg
import pythoncom
import win32com
import win32com.client
import win32com.client.dynamic


# Windows kernel32 进程快照结构体（自动适配 32 位与 64 位指针宽度）
class _PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.POINTER(wintypes.ULONG)),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


class OutlookGuard:
    def __init__(self):
        self.diag_logs: List[str] = []
        pythoncom.CoInitialize()

    def _log(self, message: str) -> None:
        """统一格式化打印诊断日志，便于 RPA 控制台实时捕获"""
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
        line = f"[{ts}] [OUTLOOK_GUARD] {message}"
        self.diag_logs.append(line)
        print(line, flush=True)

    def _find_default_outlook_path(self) -> Optional[str]:
        """自动探测本机 OUTLOOK.EXE 默认安装路径（兼容 32/64 位注册表视图与常见 Office 目录）"""
        reg_paths = [
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\OUTLOOK.EXE"),
            (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\OUTLOOK.EXE"),
        ]
        access_flags = [
            winreg.KEY_READ | winreg.KEY_WOW64_64KEY,
            winreg.KEY_READ | winreg.KEY_WOW64_32KEY,
        ]

        for root_key, sub_key in reg_paths:
            for flag in access_flags:
                try:
                    with winreg.OpenKey(root_key, sub_key, 0, flag) as key:
                        exe_path, _ = winreg.QueryValueEx(key, None)
                        if exe_path:
                            cleaned = str(exe_path).strip().strip('"')
                            if os.path.isfile(cleaned):
                                return cleaned
                except OSError:
                    continue

        program_dirs = [
            os.environ.get("ProgramFiles", r"C:\Program Files"),
            os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
        ]
        office_subpaths = [
            r"Microsoft Office\root\Office16\OUTLOOK.EXE",
            r"Microsoft Office\Office16\OUTLOOK.EXE",
            r"Microsoft Office\root\Office15\OUTLOOK.EXE",
            r"Microsoft Office\Office15\OUTLOOK.EXE",
        ]
        for base_dir in program_dirs:
            if not base_dir:
                continue
            for sub in office_subpaths:
                candidate = os.path.join(base_dir, sub)
                if os.path.isfile(candidate):
                    return candidate

        which_path = shutil.which("outlook.exe")
        if which_path and os.path.isfile(which_path):
            return which_path

        return None

    def _get_running_outlook_pids(self) -> Tuple[List[int], bool]:
        """
        使用 Windows 原生 kernel32.CreateToolhelp32Snapshot 枚举 OUTLOOK.EXE 进程。
        :return: (命中的 PID 列表, 进程快照 API 是否调用成功)
        """
        TH32CS_SNAPPROCESS = 0x00000002
        INVALID_HANDLE_VALUE = wintypes.HANDLE(-1).value

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
        kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)]
        kernel32.Process32FirstW.restype = wintypes.BOOL
        kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)]
        kernel32.Process32NextW.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL

        h_snapshot = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if h_snapshot == INVALID_HANDLE_VALUE:
            err_code = ctypes.get_last_error()
            self._log(f"[WARN] CreateToolhelp32Snapshot 调用失败 (WinError={err_code})")
            return [], False

        pids: List[int] = []
        try:
            pe32 = _PROCESSENTRY32W()
            pe32.dwSize = ctypes.sizeof(_PROCESSENTRY32W)

            if not kernel32.Process32FirstW(h_snapshot, ctypes.byref(pe32)):
                err_code = ctypes.get_last_error()
                self._log(f"[WARN] Process32FirstW 调用失败 (WinError={err_code})")
                return [], False

            while True:
                exe_name = pe32.szExeFile.strip().lower()
                if exe_name == "outlook.exe":
                    pids.append(int(pe32.th32ProcessID))
                if not kernel32.Process32NextW(h_snapshot, ctypes.byref(pe32)):
                    break

            return pids, True
        except Exception as e:
            self._log(f"[WARN] 遍历 Win32 进程快照异常: {type(e).__name__}: {str(e)}")
            return [], False
        finally:
            kernel32.CloseHandle(h_snapshot)

    def _has_active_com_instance(self) -> bool:
        """
        被动查询 Windows 运行对象表 (ROT) 中是否存在已注册的 Outlook.Application 实例。
        注意：GetActiveObject 仅检测已有实例，绝不会自动拉起新进程。
        """
        try:
            _ = win32com.client.GetActiveObject("Outlook.Application")
            return True
        except Exception:
            return False

    def _heal_corrupted_gen_py(self) -> None:
        """检测并自动清理损坏的 win32com.gen_py 本地缓存，防止自身及后续 RPA 节点报错"""
        try:
            # 尝试加载 Outlook 类型库，若损坏会立即触发 AttributeError
            win32com.client.gencache.EnsureModule("{00062FFF-0000-0000-C000-000000000046}", 0, 9, 6)
        except Exception as e:
            if "CLSIDToClassMap" in str(e) or "CLSIDToPackageMap" in str(e):
                self._log(f"[WARN] 检测到本机 win32com.gen_py 缓存损坏 ({str(e)})，正在执行自动清理自愈...")
                # 1. 清除当前 Python 进程内存中已加载的残缺模块
                for mod_name in list(sys.modules.keys()):
                    if mod_name.startswith("win32com.gen_py"):
                        del sys.modules[mod_name]
                # 2. 删除磁盘上的损坏缓存目录
                gen_path = getattr(win32com, "__gen_path__", None)
                if gen_path and os.path.isdir(gen_path):
                    shutil.rmtree(gen_path, ignore_errors=True)
                    self._log(f"已自动清理损坏的 COM 缓存目录: {gen_path}")

    def _probe_mapi_health(self, require_account: bool = True) -> Tuple[bool, List[str], str]:
        """对当前 Outlook 实例执行 MAPI 底层探活（使用纯动态绑定绕过 gen_py 缓存）"""
        try:
            # 自动自愈损坏的 gen_py 缓存（同时保护后续其他脚本节点的 Dispatch 调用）
            self._heal_corrupted_gen_py()

            # 使用 dynamic.Dispatch 强制纯晚绑定，彻底不依赖本地 gen_py 缓存文件
            app = win32com.client.dynamic.Dispatch("Outlook.Application")
            ns = app.GetNamespace("MAPI")

            # 探测草稿箱(16)与收件箱(6)访问是否正常
            _ = ns.GetDefaultFolder(16).Name
            _ = ns.GetDefaultFolder(6).Name

            accounts = []
            acc_collection = app.Session.Accounts
            for idx in range(1, acc_collection.Count + 1):
                acc = acc_collection.Item(idx)
                smtp = getattr(acc, "SmtpAddress", "") or getattr(acc, "DisplayName", "")
                if smtp:
                    accounts.append(str(smtp))

            if require_account and len(accounts) == 0:
                return False, [], "MAPI 已连接但邮箱账户列表为空（Profile 仍在加载中）"

            return True, accounts, "OK"
        except Exception as e:
            return False, [], f"{type(e).__name__}: {str(e)}"

    def _launch_outlook_gui(self, exe_path: str, start_minimized: bool = True) -> None:
        """以正常桌面窗口模式启动 OUTLOOK.EXE（避免无界面 -Embedding 5 秒自动销毁）"""
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startupinfo.wShowWindow = 7 if start_minimized else 1

        subprocess.Popen(
            [exe_path],
            startupinfo=startupinfo,
            close_fds=True,
        )

    def _kill_outlook_processes(self) -> None:
        """兜底强制结束僵死进程（仅在开启 force_kill_hung 且确认卡死时调用）"""
        subprocess.run(
            "taskkill /F /IM OUTLOOK.EXE /T",
            shell=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    def ensure_ready(self, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """执行 Outlook 进程检测、健康探活及按需冷启动预热"""
        t_start = time.perf_counter()
        cfg = params or {}

        custom_path = cfg.get("outlook_path")
        timeout = float(cfg.get("timeout", 30.0))
        poll_interval = float(cfg.get("poll_interval", 1.0))
        start_minimized = bool(cfg.get("start_minimized", True))
        require_account = bool(cfg.get("require_account", True))
        force_kill_hung = bool(cfg.get("force_kill_hung", False))

        try:
            self._log("开始执行 Outlook 环境检测与预热...")
            pids, snap_ok = self._get_running_outlook_pids()

            # 若内核快照受限，使用 ROT 被动探针兜底判断是否存在运行中的 Outlook
            has_running_instance = bool(pids) or (not snap_ok and self._has_active_com_instance())

            # 场景 1：系统中已存在运行中的 Outlook 实例
            if has_running_instance:
                self._log(
                    f"检测到已存在 OUTLOOK.EXE 实例 (PID={pids if pids else 'ROT已注册'})，正在执行 MAPI 探活..."
                )
                is_healthy, accounts, probe_msg = self._probe_mapi_health(require_account=require_account)

                if is_healthy:
                    cost_sec = round(time.perf_counter() - t_start, 3)
                    self._log(
                        f"现有 Outlook 实例健康可用，无需重复启动 (耗时 {cost_sec}s) | 已挂载账户={accounts}"
                    )
                    return {
                        "status": True,
                        "msg": "Outlook 已在运行且 MAPI 状态健康",
                        "data": {
                            "action": "already_running",
                            "pids": pids,
                            "outlook_path": custom_path or self._find_default_outlook_path(),
                            "account_count": len(accounts),
                            "accounts": accounts,
                            "cost_sec": cost_sec,
                            "diag_logs": self.diag_logs,
                        },
                    }

                # 进程存在但探活失败：可能正处于退出卸载期或刚启动尚未加载完
                self._log(
                    f"[WARN] 现有进程 MAPI 探活未通过 ({probe_msg})，等待 3.0 秒观察其完成初始化或自然退出..."
                )
                time.sleep(3.0)

                is_healthy_retry, accounts_retry, probe_msg_retry = self._probe_mapi_health(
                    require_account=require_account
                )
                if is_healthy_retry:
                    latest_pids, _ = self._get_running_outlook_pids()
                    cost_sec = round(time.perf_counter() - t_start, 3)
                    self._log(f"二次探活通过，Outlook 已就绪 (耗时 {cost_sec}s) | 账户={accounts_retry}")
                    return {
                        "status": True,
                        "msg": "Outlook 已完成初始化并就绪",
                        "data": {
                            "action": "already_running",
                            "pids": latest_pids,
                            "outlook_path": custom_path or self._find_default_outlook_path(),
                            "account_count": len(accounts_retry),
                            "accounts": accounts_retry,
                            "cost_sec": cost_sec,
                            "diag_logs": self.diag_logs,
                        },
                    }

                remaining_pids, _ = self._get_running_outlook_pids()
                if remaining_pids:
                    if force_kill_hung:
                        self._log(
                            f"[WARN] 进程 (PID={remaining_pids}) 持续无响应 ({probe_msg_retry})，执行强制清理后重建..."
                        )
                        self._kill_outlook_processes()
                        time.sleep(1.5)
                    else:
                        return {
                            "status": False,
                            "msg": (
                                f"检测到 OUTLOOK.EXE (PID={remaining_pids}) 存在但 MAPI 无响应: {probe_msg_retry}。"
                                f"可能存在系统弹窗阻塞，或可设置 force_kill_hung=True 自动重启"
                            ),
                            "data": {"diag_logs": self.diag_logs},
                        }
                else:
                    self._log("原残留进程已自然退出，准备以正常桌面模式重新拉起 Outlook...")
            else:
                self._log("当前系统未检测到 OUTLOOK.EXE 进程，准备以正常桌面模式冷启动...")

            # 场景 2：定位默认路径并以正常桌面窗口模式冷启动
            if custom_path and str(custom_path).strip():
                exe_path = os.path.abspath(str(custom_path).strip())
                if not os.path.isfile(exe_path):
                    return {
                        "status": False,
                        "msg": f"指定的 Outlook 程序路径不存在: {exe_path}",
                        "data": {"diag_logs": self.diag_logs},
                    }
            else:
                exe_path = self._find_default_outlook_path()
                if not exe_path:
                    return {
                        "status": False,
                        "msg": "未传 outlook_path 且无法从本机注册表或默认目录自动定位 OUTLOOK.EXE",
                        "data": {"diag_logs": self.diag_logs},
                    }

            self._log(f"定位到可执行文件: '{exe_path}' | 启动参数 start_minimized={start_minimized}")
            self._launch_outlook_gui(exe_path, start_minimized=start_minimized)

            # 3. 轮询等待 MAPI 会话与账户配置完全就绪
            deadline = time.perf_counter() + timeout
            attempt = 0
            last_probe_err = "等待启动中"
            time.sleep(1.5)

            while time.perf_counter() < deadline:
                attempt += 1
                is_ready, accounts, last_probe_err = self._probe_mapi_health(require_account=require_account)
                if is_ready:
                    new_pids, _ = self._get_running_outlook_pids()
                    cost_sec = round(time.perf_counter() - t_start, 3)
                    self._log(
                        f"Outlook 冷启动并就绪成功 (第 {attempt} 次轮询, PID={new_pids}, 总耗时 {cost_sec}s) | "
                        f"已挂载账户={accounts}"
                    )
                    return {
                        "status": True,
                        "msg": f"Outlook 已成功拉起并就绪（耗时 {cost_sec} 秒）",
                        "data": {
                            "action": "cold_started",
                            "pids": new_pids,
                            "outlook_path": exe_path,
                            "account_count": len(accounts),
                            "accounts": accounts,
                            "cost_sec": cost_sec,
                            "diag_logs": self.diag_logs,
                        },
                    }

                self._log(f"轮询 #{attempt}: 尚未完全就绪 ({last_probe_err})，{poll_interval}s 后继续检测...")
                time.sleep(poll_interval)

            cost_sec = round(time.perf_counter() - t_start, 3)
            self._log(f"[ERROR] Outlook 启动超时 ({cost_sec}s)，最后状态: {last_probe_err}")
            return {
                "status": False,
                "msg": f"Outlook 启动或 MAPI 就绪超时（已等待 {timeout} 秒）: {last_probe_err}",
                "data": {"diag_logs": self.diag_logs},
            }

        except Exception as e:
            err_msg = f"{type(e).__name__}: {str(e)}"
            self._log(f"[FATAL] Outlook 守护模块执行异常: {err_msg}\n{traceback.format_exc().strip()}")
            return {
                "status": False,
                "msg": f"Outlook 守护模块异常: {err_msg}",
                "data": {"diag_logs": self.diag_logs},
            }


def ensure_outlook_ready(params: Optional[dict] = None) -> dict:
    """供 RPA 平台调用的标准快捷入口函数"""
    guard = OutlookGuard()
    return guard.ensure_ready(params)