r"""
================================================================================
模块名称：ma_excel_processor.py
存放路径：modules/ma_excel_processor.py
功能概述：打开指定的 MA Excel 文件（支持 .xls 及 .xlsx），定位表头行，将 K 列（可配置）的
          表头单元格以及所有非 0（且非空）的数据单元格字体/填充标红；同时开启 Excel
          自动筛选功能，筛选掉 K 列值为 0 的记录（即折叠隐藏含 0 行，仅保留非 0 行可见），
          最终原地保存文件，并将全链路运行日志输出至 RPA 控制台与返回结果。
依赖包：pywin32 (安装命令: pip install pywin32)

【调用方式】
    import importlib
    sdk = importlib.import_module("modules.ma_excel_processor")
    result = sdk.start_task(params)

【入参说明 (params: dict)】
- file_path (str, 必填): MA Excel 文件的绝对路径，例如 "D:\Dayend_Workspace\MA_202611260600.xls"
- sheet_name (str | int, 可选): 工作表名称或索引（从1开始），默认 1（即第一个工作表）
- header_row (int, 可选): 表头所在行号（从1开始），默认 1
- target_col (str, 可选): 目标处理列字母，默认 "K"（自动清洗首尾引号与空格）
- highlight_mode (str, 可选): 标红方式，支持 "font"（字体标红，默认）或 "fill"（单元格底色标红）
- visible (bool, 可选): 处理过程是否显示 Excel 界面，默认 False（后台静默运行）
- verbose (bool, 可选): 是否实时 print 输出运行日志到 RPA 控制台，默认 True

【出参说明 (return: dict)】
    标准返回结构：{"status": bool, "msg": str, "data": dict}
- status (bool): True 表示执行成功，False 表示执行异常
- msg (str): 执行状态描述或具体报错信息
- data (dict):
  - 成功时包含字段：
    - file_path (str): 实际保存的文件绝对路径
    - target_col (str): 实际处理的目标列字母
    - total_rows (int): 扫描的数据总行数（不含表头）
    - highlighted_count (int): 目标列非 0 并标红的数据条数
    - filtered_zero_count (int): 目标列为 0 被筛选折叠的记录条数
    - logs (list[str]): 完整带时间戳的运行日志列表
  - 失败时包含字段：
    - file_path (str | None): 传入或解析后的目标文件路径
    - logs (list[str]): 中断前的完整运行日志列表
    - traceback (str): 异常堆栈信息（发生运行异常时）

【对接注意事项】
1. 由于源文件为 .xls（Excel 97-2003 格式），且需要保留原生“自动筛选折叠（AutoFilter）”状态，
   本模块采用 Windows COM 组件（win32com.client）直接驱动本地 Microsoft Excel 执行，
   确保 .xls 原格式、公式、宏及筛选折叠视图 100% 兼容且不丢失。
2. 运行环境必须为 Windows 系统且已安装 Microsoft Excel 桌面客户端。
3. 调用前请确保目标 MA 文件未被其他程序以独占方式打开，否则保存时会触发权限异常。
================================================================================
"""

from datetime import datetime
import os
import traceback
from typing import List, Optional, Union

try:
    import pythoncom
    import win32com.client as win32
except ImportError:
    pythoncom = None
    win32 = None


class MAExcelProcessor:
    def __init__(self) -> None:
        # Excel 颜色常量 (BGR 格式: 红色为 255，即 0x0000FF)
        self.COLOR_RED = 255
        self.COLOR_WHITE = 16777215  # 0xFFFFFF
        self.logs: List[str] = []
        self.verbose: bool = True

    def _log(self, level: str, message: str) -> None:
        """记录带毫秒时间戳的运行日志，并按需同步输出到 RPA 控制台"""
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
        entry = f"[{timestamp}] [{level}] {message}"
        self.logs.append(entry)
        if self.verbose:
            print(entry)

    @staticmethod
    def _col_letter_to_index(col_letter: str) -> int:
        """将列字母（如 'K'）转换为 1-based 列索引（如 11）"""
        col_letter = col_letter.strip().upper()
        if not col_letter:
            raise ValueError("目标列名 target_col 不能为空")
        index = 0
        for char in col_letter:
            if not ("A" <= char <= "Z"):
                raise ValueError(f"无效的列名格式: {col_letter}")
            index = index * 26 + (ord(char) - ord("A") + 1)
        return index

    @staticmethod
    def _is_zero_value(val) -> bool:
        """判断单元格值是否为 0（兼容 int、float、字符串 '0'/'0.00'）"""
        if val is None:
            return False
        if isinstance(val, (int, float)):
            return float(val) == 0.0
        val_str = str(val).strip()
        if val_str == "":
            return False
        try:
            return float(val_str) == 0.0
        except ValueError:
            return False

    def _apply_red_style(self, cell_range, mode: str = "font") -> None:
        """对指定单元格应用标红样式"""
        if mode == "fill":
            cell_range.Interior.Color = self.COLOR_RED
            cell_range.Font.Color = self.COLOR_WHITE
            cell_range.Font.Bold = True
        else:
            # 默认字体标红并加粗，保持清晰醒目
            cell_range.Font.Color = self.COLOR_RED
            cell_range.Font.Bold = True

    def execute(self, params: dict) -> dict:
        self.logs = []
        abs_file_path: Optional[str] = None

        if not isinstance(params, dict):
            self._log("ERROR", "参数 params 必须为 dict 类型")
            return {
                "status": False,
                "msg": "参数 params 必须为 dict 类型",
                "data": {"file_path": None, "logs": self.logs},
            }

        self.verbose = bool(params.get("verbose", True))

        if win32 is None or pythoncom is None:
            err_msg = "缺少必要依赖库 pywin32，请先执行: pip install pywin32"
            self._log("ERROR", err_msg)
            return {
                "status": False,
                "msg": err_msg,
                "data": {"file_path": None, "logs": self.logs},
            }

        # 1. 参数校验与默认值提取
        raw_file_path = params.get("file_path")
        file_path = str(raw_file_path).strip() if raw_file_path is not None else ""
        if not file_path:
            err_msg = "入参缺失: file_path 不能为空"
            self._log("ERROR", err_msg)
            return {
                "status": False,
                "msg": err_msg,
                "data": {"file_path": None, "logs": self.logs},
            }

        abs_file_path = os.path.abspath(file_path)
        if not os.path.exists(abs_file_path):
            err_msg = f"目标文件不存在: {abs_file_path}"
            self._log("ERROR", err_msg)
            return {
                "status": False,
                "msg": err_msg,
                "data": {"file_path": abs_file_path, "logs": self.logs},
            }

        sheet_name: Union[str, int] = params.get("sheet_name", 1)
        header_row: int = int(params.get("header_row", 1))
        raw_target_col = params.get("target_col")
        target_col: str = (
            str(raw_target_col).strip().strip('"').strip("'").upper()
            if raw_target_col is not None and str(raw_target_col).strip()
            else "K"
        )
        highlight_mode: str = str(params.get("highlight_mode", "font")).strip().lower()
        visible: bool = bool(params.get("visible", False))

        self._log(
            "INFO",
            f"开始处理 MA 文件 | file_path='{abs_file_path}' | sheet_name={sheet_name!r} | "
            f"header_row={header_row} | target_col='{target_col}' | "
            f"highlight_mode='{highlight_mode}' | visible={visible}",
        )

        excel = None
        wb = None
        com_initialized = False

        try:
            target_col_idx = self._col_letter_to_index(target_col)

            # RPA 多线程环境下必须初始化 COM 套间
            pythoncom.CoInitialize()
            com_initialized = True

            # 2. 启动独立的 Excel 进程，避免干扰用户前台正在打开的其他表格
            excel = win32.DispatchEx("Excel.Application")
            excel.Visible = visible
            excel.DisplayAlerts = False
            excel.ScreenUpdating = False

            # 3. 打开 MA 文件
            wb = excel.Workbooks.Open(abs_file_path)
            ws = wb.Worksheets(sheet_name)
            self._log("INFO", f"已打开工作簿及工作表: '{ws.Name}'")

            # 若工作表已存在旧的筛选状态，先解除筛选以确保扫描全部数据行
            if ws.AutoFilterMode:
                ws.AutoFilterMode = False
                self._log("INFO", "检测到旧筛选状态，已先解除筛选")

            # 4. 获取有效数据边界
            used_range = ws.UsedRange
            last_row = used_range.Row + used_range.Rows.Count - 1
            last_col = used_range.Column + used_range.Columns.Count - 1

            if last_col < target_col_idx:
                last_col = target_col_idx

            self._log("INFO", f"有效数据边界: header_row={header_row}, last_row={last_row}, last_col={last_col}")

            if last_row <= header_row:
                wb.Close(SaveChanges=False)
                wb = None
                msg = "工作表无有效数据行，未执行变更"
                self._log("WARN", msg)
                return {
                    "status": True,
                    "msg": msg,
                    "data": {
                        "file_path": abs_file_path,
                        "target_col": target_col,
                        "total_rows": 0,
                        "highlighted_count": 0,
                        "filtered_zero_count": 0,
                        "logs": self.logs,
                    },
                }

            # 5. 目标列标题单元格标红
            header_cell = ws.Cells(header_row, target_col_idx)
            self._apply_red_style(header_cell, mode=highlight_mode)

            # 6. 遍历数据行：统计 0 值与非 0 值，并对非 0 数据标红
            highlighted_count = 0
            filtered_zero_count = 0
            total_rows = last_row - header_row

            for row_idx in range(header_row + 1, last_row + 1):
                cell = ws.Cells(row_idx, target_col_idx)
                cell_val = cell.Value

                # 跳过完全空白的尾行或空单元格
                if cell_val is None or str(cell_val).strip() == "":
                    continue

                if self._is_zero_value(cell_val):
                    filtered_zero_count += 1
                else:
                    self._apply_red_style(cell, mode=highlight_mode)
                    highlighted_count += 1

            # 7. 开启自动筛选并筛选排除目标列为 0 的记录（仅折叠隐藏含 0 行）
            filter_range = ws.Range(ws.Cells(header_row, 1), ws.Cells(last_row, last_col))
            filter_range.AutoFilter(Field=target_col_idx, Criteria1="<>0")

            # 8. 保存并关闭 MA 文件
            excel.ScreenUpdating = True
            wb.Save()
            wb.Close(SaveChanges=False)
            wb = None

            success_msg = (
                f"MA 文件处理完成：标红 {target_col} 列标题及 {highlighted_count} 条非0数据，"
                f"已筛选折叠 {filtered_zero_count} 条含0记录"
            )
            self._log("INFO", f"{success_msg} | saved='{abs_file_path}'")

            return {
                "status": True,
                "msg": success_msg,
                "data": {
                    "file_path": abs_file_path,
                    "target_col": target_col,
                    "total_rows": total_rows,
                    "highlighted_count": highlighted_count,
                    "filtered_zero_count": filtered_zero_count,
                    "logs": self.logs,
                },
            }

        except Exception as e:
            err_detail = traceback.format_exc()
            err_msg = f"处理 MA 文件失败: {str(e)}"
            self._log("ERROR", err_msg)
            return {
                "status": False,
                "msg": f"{err_msg}\n详细堆栈:\n{err_detail}",
                "data": {
                    "file_path": abs_file_path,
                    "logs": self.logs,
                    "traceback": err_detail,
                },
            }
        finally:
            # 9. 确保彻底释放 Excel 进程与 COM 资源，防止后台残留 EXCEL.EXE 僵尸进程
            try:
                if wb is not None:
                    wb.Close(SaveChanges=False)
            except Exception:
                pass
            try:
                if excel is not None:
                    excel.Quit()
            except Exception:
                pass
            if com_initialized:
                pythoncom.CoUninitialize()


def start_task(params: dict) -> dict:
    """模块标准入口函数"""
    processor = MAExcelProcessor()
    return processor.execute(params)


if __name__ == "__main__":
    # 本地独立调试入口
    test_params = {
        "file_path": r"D:\Dayend_Workspace\MA_Sample.xls",
        "sheet_name": 1,
        "header_row": 1,
        "target_col": "K",
        "highlight_mode": "font",  # 可选 "font"(字体红) 或 "fill"(背景填充红)
        "visible": True,
        "verbose": True,
    }
    print(start_task(test_params))
