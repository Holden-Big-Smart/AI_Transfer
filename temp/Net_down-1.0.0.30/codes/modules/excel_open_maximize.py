r"""
================================================================================
模块名称：excel_open_maximize.py
存放路径：modules/excel_open_maximize.py
功能概述：通过 Windows COM 接口打开指定路径的 .xlsm 文件，自动将 Excel 主窗口及内部
          工作簿窗口最大化并置顶显示，同时默认激活跳转到第一个可见工作表，并将全链路
          运行日志实时输出至 RPA 控制台与返回结果。
依赖包：pywin32（安装命令：pip install pywin32；艺赛旗 RPA 内置 Python 环境通常已预装）

【调用方式】
    import importlib
    sdk = importlib.import_module("modules.excel_open_maximize")
    result = sdk.start_task(params)

【入参说明 (params: dict)】
- file_path (str, 必填): 目标 .xlsm 文件的完整路径，如 "D:\RPA\Net Down Report\gen_dayend_email_f3.xlsm"
- use_existing_instance (bool, 可选): 若当前已有运行中的 Excel 进程，是否复用该进程
      打开文件（False 则强制启动独立新进程），默认 True
- read_only (bool, 可选): 是否以只读模式打开工作簿，默认 False
- update_links (int, 可选): 外部链接更新策略（0=不更新外部链接弹窗，3=自动更新所有链接），
      默认 0（推荐，防止弹出“是否更新链接”阻塞 RPA）
- select_a1 (bool, 可选): 跳转到第一个工作表后，是否顺带选中 A1 单元格使视图回到左上角，
      默认 True
- wait_after_open (float, 可选): 打开并最大化后等待界面及宏初始化稳定的秒数，默认 0.5
- verbose (bool, 可选): 是否实时 print 输出运行日志到 RPA 控制台，默认 True

【出参说明 (return: dict)】
    标准返回结构：{"status": bool, "msg": str, "data": dict}
- status (bool): True 表示打开并定位成功，False 表示执行异常
- msg (str): 执行状态描述或具体报错信息
- data (dict):
  - 成功时包含字段：
    - file_path (str): 标准化后的目标文件绝对路径
    - already_opened (bool): 执行前该文件是否已经处于打开状态（若已打开则直接激活置顶）
    - active_sheet_name (str): 最终激活跳转到的工作表名称
    - sheet_index (int): 该工作表在工作簿中的序号（从 1 开始）
    - total_sheets (int): 工作簿中工作表的总数量
    - hwnd (int | None): Excel 主窗口句柄
    - logs (list[str]): 完整带时间戳的运行日志列表
  - 失败时包含字段：
    - file_path (str | None): 传入或解析后的目标文件绝对路径
    - logs (list[str]): 中断前的完整运行日志列表
    - traceback (str, 可选): 异常堆栈信息

【对接注意事项】
1. 本模块仅适用于 Windows 环境下已安装 Microsoft Excel 桌面客户端的运行环境。
2. 为防止部分 .xlsm 模板的首个工作表处于“隐藏”状态导致 COM 激活异常，模块会自动
   优先选择第一个可见工作表（Visible = xlSheetVisible）。
3. 若工作表开启了严格保护禁止选中单元格，select_a1 会自动安全跳过，不影响整体执行。
================================================================================
"""

from datetime import datetime
import gc
import os
import time
import traceback
from typing import Any, Dict, List, Optional, Tuple

try:
    import pythoncom
    import win32com.client
except ImportError:
    pythoncom = None
    win32com = None

try:
    import win32gui
except ImportError:
    win32gui = None


class ExcelOpener:
    """基于 COM 接口的 Excel 工作簿打开与界面初始化处理器"""

    # Excel COM 常量定义
    _XL_MAXIMIZED = -4137        # xlMaximized
    _XL_SHEET_VISIBLE = -1       # xlSheetVisible
    _SW_MAXIMIZE = 3             # Win32 ShowWindow 最大化常量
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

    def _get_or_create_excel_app(self, use_existing_instance: bool) -> Any:
        """获取现有 Excel 实例或创建新的 Excel 实例"""
        if use_existing_instance:
            try:
                app = win32com.client.GetActiveObject("Excel.Application")
                self._log("INFO", "已复用当前运行中的 Excel 实例")
                return app
            except Exception:
                self._log("INFO", "未检测到可复用的 Excel 实例，将启动新进程")
        # 使用 DispatchEx 启动独立干净的 Excel 进程，避免受残留无头进程干扰
        app = win32com.client.DispatchEx("Excel.Application")
        self._log("INFO", "已通过 DispatchEx 启动独立 Excel 进程")
        return app

    def _find_opened_workbook(self, app: Any, target_norm_path: str, target_norm_name: str) -> Optional[Any]:
        """检查目标工作簿是否已在当前 Excel 实例中打开"""
        try:
            for idx in range(1, app.Workbooks.Count + 1):
                wb = app.Workbooks.Item(idx)
                wb_full_name = str(getattr(wb, "FullName", ""))
                if wb_full_name and not wb_full_name.lower().startswith(("http://", "https://")):
                    if os.path.normcase(os.path.abspath(wb_full_name)) == target_norm_path:
                        return wb
                if os.path.normcase(str(getattr(wb, "Name", ""))) == target_norm_name:
                    return wb
        except Exception:
            pass
        return None

    def _activate_first_visible_sheet(self, wb: Any, select_a1: bool) -> Tuple[str, int, int]:
        """激活工作簿中的第一个可见工作表，返回 (工作表名称, 序号, 总工作表数)"""
        total_sheets = int(wb.Worksheets.Count)
        if total_sheets <= 0:
            raise RuntimeError("目标工作簿中未包含任何可用工作表")

        target_ws = None
        target_index = 1

        # 优先检查第 1 个工作表是否可见；若被隐藏则顺延查找第一个可见工作表
        for idx in range(1, total_sheets + 1):
            ws = wb.Worksheets.Item(idx)
            if int(getattr(ws, "Visible", self._XL_SHEET_VISIBLE)) == self._XL_SHEET_VISIBLE:
                target_ws = ws
                target_index = idx
                break

        if target_ws is None:
            raise RuntimeError("工作簿中的所有工作表均处于隐藏状态，无法激活跳转")

        target_ws.Activate()
        sheet_name = str(target_ws.Name)
        self._log("INFO", f"已激活第 {target_index}/{total_sheets} 个工作表: '{sheet_name}'")

        if select_a1:
            try:
                target_ws.Range("A1").Select()
            except Exception:
                self._log("WARN", f"工作表 '{sheet_name}' 受保护，已跳过选中 A1 单元格")

        return sheet_name, target_index, total_sheets

    def _maximize_and_bring_to_front(self, app: Any) -> Optional[int]:
        """最大化 Excel 主窗口及内部工作簿窗口，并尝试将其置于屏幕最前"""
        app.Visible = True

        # 1. 最大化 Excel 外层主框架窗口
        try:
            app.WindowState = self._XL_MAXIMIZED
        except Exception:
            pass

        # 2. 最大化内层工作簿子窗口
        try:
            if app.ActiveWindow is not None:
                app.ActiveWindow.WindowState = self._XL_MAXIMIZED
        except Exception:
            pass

        # 3. 通过 Win32 API 强制最大化并激活前置窗口
        hwnd = None
        try:
            hwnd = int(app.Hwnd)
            if win32gui is not None and hwnd:
                win32gui.ShowWindow(hwnd, self._SW_MAXIMIZE)
                win32gui.SetForegroundWindow(hwnd)
        except Exception:
            # Windows 后台进程抢占焦点限制有时会阻止 SetForegroundWindow，不影响实际打开
            pass

        self._log("INFO", f"已完成窗口最大化与置顶尝试 | hwnd={hwnd}")
        return hwnd

    def execute(self, params: Dict[str, Any]) -> Dict[str, Any]:
        """执行打开 .xlsm、最大化窗口并跳转第一个工作表的核心逻辑"""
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

        use_existing_instance = bool(params.get("use_existing_instance", True))
        read_only = bool(params.get("read_only", False))
        update_links = int(params.get("update_links", 0))
        select_a1 = bool(params.get("select_a1", True))
        wait_after_open = float(params.get("wait_after_open", 0.5))

        abs_path = os.path.abspath(raw_path.strip())
        self._log(
            "INFO",
            f"开始打开并初始化 XLSM | file_path='{abs_path}' | "
            f"use_existing_instance={use_existing_instance} | read_only={read_only} | "
            f"update_links={update_links} | select_a1={select_a1} | wait_after_open={wait_after_open}",
        )

        if not os.path.isfile(abs_path):
            err_msg = f"目标文件不存在或路径无效：{abs_path}"
            self._log("ERROR", err_msg)
            return {
                "status": False,
                "msg": err_msg,
                "data": {"file_path": abs_path, "logs": self.logs},
            }

        target_norm_path = os.path.normcase(abs_path)
        target_norm_name = os.path.normcase(os.path.basename(abs_path))

        com_initialized = False
        app = None
        wb = None

        try:
            # 初始化当前线程的 COM 套间
            try:
                pythoncom.CoInitialize()
                com_initialized = True
            except pythoncom.com_error as ce:
                if ce.hresult != self._RPC_E_CHANGED_MODE:
                    raise

            app = self._get_or_create_excel_app(use_existing_instance)
            app.Visible = True

            # 检查文件是否已打开，避免重复打开触发冲突弹窗
            wb = self._find_opened_workbook(app, target_norm_path, target_norm_name)
            already_opened = wb is not None

            if already_opened:
                wb.Activate()
                self._log("INFO", f"目标工作簿已处于打开状态，已直接激活: '{abs_path}'")
            else:
                # 打开瞬间临时关闭系统弹窗，防止外部链接或兼容性提示阻塞 RPA
                app.DisplayAlerts = False
                try:
                    wb = app.Workbooks.Open(
                        Filename=abs_path,
                        UpdateLinks=update_links,
                        ReadOnly=read_only,
                    )
                finally:
                    app.DisplayAlerts = True
                self._log("INFO", f"已打开工作簿: '{abs_path}'")

            # 激活并跳转到第一个可见工作表
            sheet_name, sheet_index, total_sheets = self._activate_first_visible_sheet(wb, select_a1)

            # 最大化窗口并置顶
            hwnd = self._maximize_and_bring_to_front(app)

            if wait_after_open > 0:
                self._log("INFO", f"等待界面及宏初始化稳定 {wait_after_open} 秒...")
                time.sleep(wait_after_open)

            status_prefix = "检测到工作簿已打开，已将其激活置顶" if already_opened else "成功打开工作簿"
            success_msg = f"{status_prefix}、窗口已最大化并跳转至工作表 [{sheet_name}]"
            self._log("INFO", success_msg)

            return {
                "status": True,
                "msg": success_msg,
                "data": {
                    "file_path": abs_path,
                    "already_opened": already_opened,
                    "active_sheet_name": sheet_name,
                    "sheet_index": sheet_index,
                    "total_sheets": total_sheets,
                    "hwnd": hwnd,
                    "logs": self.logs,
                },
            }

        except Exception as e:
            err_detail = traceback.format_exc()
            err_msg = f"打开并初始化 .xlsm 工作簿失败: {str(e)}"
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
            # 释放 Python 侧的 COM 对象引用，防止占用文件句柄影响后续关闭
            wb = None
            app = None
            gc.collect()
            if com_initialized:
                try:
                    pythoncom.CoUninitialize()
                except Exception:
                    pass


def start_task(params: dict) -> dict:
    """模块标准统一入口函数"""
    processor = ExcelOpener()
    return processor.execute(params)


if __name__ == "__main__":
    # 本地独立调试示例
    test_params = {
        "file_path": r"D:\RPA\Net Down Report\gen_dayend_email_f3.xlsm",
        "use_existing_instance": True,
        "read_only": False,
        "update_links": 0,
        "select_a1": True,
        "wait_after_open": 0.5,
        "verbose": True,
    }
    print(start_task(test_params))
