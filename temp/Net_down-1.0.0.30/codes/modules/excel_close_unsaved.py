r"""
================================================================================
模块名称：excel_close_unsaved.py
存放路径：modules/excel_close_unsaved.py
功能概述：通过 Windows COM 接口连接当前运行的 Excel 实例，精确匹配指定路径的 .xlsm
          工作簿，在不触发保存弹窗、不向磁盘写入任何修改的前提下安全关闭该工作簿；
          若关闭后当前 Excel 实例已无其他可见工作簿，自动退出空壳窗口及进程，并将全链路
          运行日志实时输出至 RPA 控制台与返回结果。
依赖包：pywin32（安装命令：pip install pywin32；艺赛旗 RPA 内置 Python 环境通常已预装）

【调用方式】
    import importlib
    sdk = importlib.import_module("modules.excel_close_unsaved")
    result = sdk.start_task(params)

【入参说明 (params: dict)】
- file_path (str, 必填): 目标 .xlsm 文件的完整路径，如 "D:\RPA\Net Down Report\gen_dayend_email_f3.xlsm"
- match_by_name_fallback (bool, 可选): 当完整路径未命中时（例如文件位于 OneDrive/共享盘
      导致 COM 返回 https 链接），是否允许按文件名兜底匹配，默认 True
- quit_if_empty (bool, 可选): 关闭目标工作簿后，若当前 Excel 窗口内已无其他可见的
      工作簿窗口，是否顺带退出整个 Excel 窗口与进程，默认 True
- release_timeout (float, 可选): 关闭后等待系统释放文件锁（~$）的最大秒数，默认 3.0
- verbose (bool, 可选): 是否实时 print 输出运行日志到 RPA 控制台，默认 True

【出参说明 (return: dict)】
    标准返回结构：{"status": bool, "msg": str, "data": dict}
- status (bool): True 表示关闭成功（或目标文件本就未处于打开状态），False 表示执行异常
- msg (str): 执行状态描述或具体报错信息
- data (dict):
  - 成功时包含字段：
    - file_path (str): 标准化后的目标文件绝对路径
    - closed (bool): 本次是否实际执行了关闭动作（若文件原本未打开则为 False）
    - app_quit (bool): 是否因无其他可见工作簿而退出了 Excel 主窗口
    - had_unsaved_changes (bool): 关闭前该工作簿是否存在未保存的修改
    - lock_released (bool): 对应的 Excel 临时锁文件（~$）是否已清除
    - file_intact (bool): 磁盘上的原文件是否存在且大小大于 0
    - logs (list[str]): 完整带时间戳的运行日志列表
  - 失败时包含字段：
    - file_path (str | None): 传入或解析后的目标文件绝对路径
    - logs (list[str]): 中断前的完整运行日志列表
    - traceback (str, 可选): 异常堆栈信息

【对接注意事项】
1. 本模块仅适用于 Windows 环境下由 Microsoft Excel 桌面客户端打开的工作簿。
2. 严禁使用 taskkill 强制结束 EXCEL.EXE，本模块通过正常 COM 生命周期退出，不会破坏
   .xlsm 内部宏结构或 XML 压缩包格式。
3. 若运行 RPA 机器人的账号权限（如管理员权限）与手动打开 Excel 的账号权限不一致，
   Windows 安全机制会隔离 COM 对象导致无法获取实例，请确保两者权限一致。
================================================================================
"""

from datetime import datetime
import gc
import os
import time
import traceback
from typing import Any, Dict, List, Optional

try:
    import pythoncom
    import win32com.client
except ImportError:
    pythoncom = None
    win32com = None


class ExcelSafeCloser:
    """基于 COM 接口的 Excel 工作簿安全关闭处理器"""

    _RPC_E_CHANGED_MODE = -2147417850

    def __init__(self) -> None:
        self.logs: List[str] = []
        self.verbose: bool = True

    def _log(self, level: str, message: str) -> None:
        """记录带毫秒时间戳的运行日志，并按需同步输出到 RPA 控制台"""
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
        entry = f"[{timestamp}] [{level}] {message}"
        self.logs.append(entry)
        if self.verbose:
            print(entry)

    def _get_running_excel_apps(self) -> List[Any]:
        """获取当前系统中所有正在运行的 Excel.Application COM 实例（按窗口句柄去重）"""
        apps: List[Any] = []
        seen_hwnds = set()

        try:
            active_app = win32com.client.GetActiveObject("Excel.Application")
            hwnd = getattr(active_app, "Hwnd", None)
            if hwnd not in seen_hwnds:
                seen_hwnds.add(hwnd)
                apps.append(active_app)
        except Exception:
            pass

        try:
            rot = pythoncom.GetRunningObjectTable()
            bind_ctx = pythoncom.CreateBindCtx(0)
            for moniker in rot:
                try:
                    display_name = moniker.GetDisplayName(bind_ctx, None)
                    if display_name.lower().endswith((".xlsm", ".xlsx", ".xls", ".xlsb")):
                        obj = rot.GetObject(moniker)
                        wb_dispatch = win32com.client.Dispatch(
                            obj.QueryInterface(pythoncom.IID_IDispatch)
                        )
                        parent_app = getattr(wb_dispatch, "Application", None)
                        if parent_app is not None:
                            hwnd = getattr(parent_app, "Hwnd", None)
                            if hwnd not in seen_hwnds:
                                seen_hwnds.add(hwnd)
                                apps.append(parent_app)
                except Exception:
                    continue
        except Exception:
            pass

        return apps

    def _is_target_workbook(
        self,
        wb: Any,
        target_norm_path: str,
        target_norm_name: str,
        match_by_name_fallback: bool,
    ) -> bool:
        """判断当前 COM Workbook 对象是否为目标文件"""
        try:
            wb_full_name = str(getattr(wb, "FullName", ""))
            if wb_full_name and not wb_full_name.lower().startswith(("http://", "https://")):
                if os.path.normcase(os.path.abspath(wb_full_name)) == target_norm_path:
                    return True

            if match_by_name_fallback:
                wb_name = str(getattr(wb, "Name", ""))
                if os.path.normcase(wb_name) == target_norm_name:
                    return True
        except Exception:
            return False

        return False

    def _count_visible_windows(self, app: Any) -> int:
        """统计当前 Excel 实例中仍处于可见状态的工作簿窗口数量（自动忽略 PERSONAL.XLSB 等隐藏工作簿）"""
        visible_count = 0
        try:
            win_count = app.Windows.Count
            for idx in range(1, win_count + 1):
                try:
                    if bool(app.Windows.Item(idx).Visible):
                        visible_count += 1
                except Exception:
                    continue
        except Exception:
            pass
        return visible_count

    def _wait_for_lock_release(self, abs_file_path: str, timeout: float) -> bool:
        """等待 Excel 释放对应的 ~$ 临时锁文件"""
        folder = os.path.dirname(abs_file_path)
        filename = os.path.basename(abs_file_path)
        lock_file_path = os.path.join(folder, f"~${filename}")

        deadline = time.time() + max(0.0, timeout)
        while time.time() <= deadline:
            if not os.path.exists(lock_file_path):
                return True
            time.sleep(0.1)

        return not os.path.exists(lock_file_path)

    def execute(self, params: Dict[str, Any]) -> Dict[str, Any]:
        """执行不保存关闭指定 .xlsm 文件并按需退出空 Excel 窗口的核心逻辑"""
        self.logs = []
        abs_path: Optional[str] = None

        if not isinstance(params, dict):
            self._log("ERROR", "入参格式错误：params 必须为字典类型")
            return {
                "status": False,
                "msg": "入参格式错误：params 必须为字典类型",
                "data": {"file_path": None, "logs": self.logs},
            }

        self.verbose = bool(params.get("verbose", True))

        if win32com is None or pythoncom is None:
            err_msg = "缺少必要依赖库 pywin32，请先执行: pip install pywin32"
            self._log("ERROR", err_msg)
            return {
                "status": False,
                "msg": err_msg,
                "data": {"file_path": None, "logs": self.logs},
            }

        raw_path = params.get("file_path")
        if not raw_path or not isinstance(raw_path, str) or not raw_path.strip():
            err_msg = "参数缺失：file_path 不能为空且必须为字符串"
            self._log("ERROR", err_msg)
            return {
                "status": False,
                "msg": err_msg,
                "data": {"file_path": None, "logs": self.logs},
            }

        match_by_name_fallback = bool(params.get("match_by_name_fallback", True))
        quit_if_empty = bool(params.get("quit_if_empty", True))
        release_timeout = float(params.get("release_timeout", 3.0))

        abs_path = os.path.abspath(raw_path.strip())
        self._log(
            "INFO",
            f"开始执行 XLSM 不保存安全关闭 | file_path='{abs_path}' | "
            f"match_by_name_fallback={match_by_name_fallback} | "
            f"quit_if_empty={quit_if_empty} | release_timeout={release_timeout}",
        )

        if not os.path.exists(abs_path):
            err_msg = f"目标文件不存在，请检查路径是否正确：{abs_path}"
            self._log("ERROR", err_msg)
            return {
                "status": False,
                "msg": err_msg,
                "data": {"file_path": abs_path, "logs": self.logs},
            }

        target_norm_path = os.path.normcase(abs_path)
        target_norm_name = os.path.normcase(os.path.basename(abs_path))

        com_initialized = False
        try:
            try:
                pythoncom.CoInitialize()
                com_initialized = True
            except pythoncom.com_error as ce:
                if ce.hresult != self._RPC_E_CHANGED_MODE:
                    raise

            excel_apps = self._get_running_excel_apps()
            self._log("INFO", f"检测到运行中的 Excel COM 实例数: {len(excel_apps)}")

            if not excel_apps:
                file_intact = os.path.exists(abs_path) and os.path.getsize(abs_path) > 0
                msg = "当前未检测到运行中的 Excel 进程，目标文件处于未打开状态，无需关闭"
                self._log("INFO", f"{msg} | file_intact={file_intact}")
                return {
                    "status": True,
                    "msg": msg,
                    "data": {
                        "file_path": abs_path,
                        "closed": False,
                        "app_quit": False,
                        "had_unsaved_changes": False,
                        "lock_released": True,
                        "file_intact": file_intact,
                        "logs": self.logs,
                    },
                }

            closed_flag = False
            app_quit_flag = False
            had_unsaved_changes = False

            for app in excel_apps:
                target_wb = None
                try:
                    wb_count = app.Workbooks.Count
                    for idx in range(wb_count, 0, -1):
                        wb = app.Workbooks.Item(idx)
                        if self._is_target_workbook(
                            wb, target_norm_path, target_norm_name, match_by_name_fallback
                        ):
                            target_wb = wb
                            break
                except Exception:
                    continue

                if target_wb is not None:
                    had_unsaved_changes = not bool(getattr(target_wb, "Saved", True))
                    self._log(
                        "INFO",
                        f"命中目标工作簿: '{getattr(target_wb, 'Name', '')}' | "
                        f"had_unsaved_changes={had_unsaved_changes}",
                    )

                    original_alerts = True
                    try:
                        original_alerts = bool(app.DisplayAlerts)
                        app.DisplayAlerts = False
                        target_wb.Saved = True
                        target_wb.Close(SaveChanges=False)
                        closed_flag = True
                        self._log("INFO", "已以“不保存更改”方式关闭目标工作簿")
                    finally:
                        if not quit_if_empty:
                            try:
                                app.DisplayAlerts = original_alerts
                            except Exception:
                                pass

                    del target_wb

                    visible_left = self._count_visible_windows(app)
                    self._log("INFO", f"当前 Excel 实例剩余可见窗口数: {visible_left}")

                    if quit_if_empty and visible_left == 0:
                        try:
                            app.DisplayAlerts = False
                            app.Quit()
                            app_quit_flag = True
                            self._log("INFO", "已无其他可见工作簿，已自动退出空白 Excel 窗口")
                        except Exception as quit_err:
                            self._log("WARN", f"尝试退出空 Excel 窗口时出现异常: {quit_err}")
                    else:
                        try:
                            app.DisplayAlerts = original_alerts
                        except Exception:
                            pass

                    del app
                    break

            # 彻底清空 COM 对象引用并强制垃圾回收，确保 EXCEL.EXE 进程正常退出
            excel_apps.clear()
            gc.collect()

            if not closed_flag:
                file_intact = os.path.exists(abs_path) and os.path.getsize(abs_path) > 0
                msg = f"Excel 正在运行，但未找到已打开的目标工作簿：{os.path.basename(abs_path)}"
                self._log("INFO", f"{msg} | file_intact={file_intact}")
                return {
                    "status": True,
                    "msg": msg,
                    "data": {
                        "file_path": abs_path,
                        "closed": False,
                        "app_quit": False,
                        "had_unsaved_changes": False,
                        "lock_released": True,
                        "file_intact": file_intact,
                        "logs": self.logs,
                    },
                }

            lock_released = self._wait_for_lock_release(abs_path, release_timeout)
            file_intact = os.path.exists(abs_path) and os.path.getsize(abs_path) > 0
            self._log(
                "INFO",
                f"关闭后校验完成 | lock_released={lock_released} | file_intact={file_intact}",
            )

            if not file_intact:
                err_msg = f"工作簿已关闭，但检测到原文件异常或丢失：{abs_path}"
                self._log("ERROR", err_msg)
                return {
                    "status": False,
                    "msg": err_msg,
                    "data": {
                        "file_path": abs_path,
                        "logs": self.logs,
                    },
                }

            quit_note = "，并已退出空白 Excel 窗口" if app_quit_flag else ""
            success_msg = f"目标 .xlsm 工作簿已以“不保存更改”方式安全关闭{quit_note}，文件完好"
            self._log("INFO", success_msg)
            return {
                "status": True,
                "msg": success_msg,
                "data": {
                    "file_path": abs_path,
                    "closed": True,
                    "app_quit": app_quit_flag,
                    "had_unsaved_changes": had_unsaved_changes,
                    "lock_released": lock_released,
                    "file_intact": file_intact,
                    "logs": self.logs,
                },
            }

        except Exception as e:
            err_detail = traceback.format_exc()
            err_msg = f"关闭 .xlsm 工作簿异常: {str(e)}"
            self._log("ERROR", err_msg)
            return {
                "status": False,
                "msg": f"{err_msg}\n{err_detail}",
                "data": {
                    "file_path": abs_path,
                    "logs": self.logs,
                    "traceback": err_detail,
                },
            }
        finally:
            if com_initialized:
                try:
                    pythoncom.CoUninitialize()
                except Exception:
                    pass


def start_task(params: dict) -> dict:
    """模块标准统一入口函数"""
    processor = ExcelSafeCloser()
    return processor.execute(params)


if __name__ == "__main__":
    # 本地独立调试示例
    test_params = {
        "file_path": r"D:\RPA\Net Down Report\gen_dayend_email_f3.xlsm",
        "match_by_name_fallback": True,
        "quit_if_empty": True,
        "release_timeout": 3.0,
        "verbose": True,
    }
    print(start_task(test_params))
