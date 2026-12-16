r"""
================================================================================
模块名称：net_down_file_checker.py
存放路径：modules/net_down_file_checker.py
功能概述：接收指定数据根目录路径，自动定位当前运行日期（YYYYMMDD 格式）的子文件夹，
          校验该目录下是否同时存在唯一的 .TXT 文件与 .csv 文件（不区分后缀大小写），
          并将全链路运行日志实时输出至 RPA 控制台与返回结果。
依赖包：None（仅使用 Python 标准库 os、datetime、traceback、typing）

【调用方式】
    import importlib
    sdk = importlib.import_module("modules.net_down_file_checker")
    result = sdk.start_task(params)

【入参说明 (params: dict)】
- base_dir (str, 必填): 数据根目录路径，例如 "D:\RPA\Net Down Report\data"
- target_date (str, 可选): 指定检索的日期文件夹名（格式 YYYYMMDD，如 "20261119"）。
                              不传或传空字符串时，默认自动获取系统当日日期。
- strict_single (bool, 可选): 是否严格校验 .TXT 和 .csv 各自有且仅有一个，默认 True。
                                  若目录下存在多个同名后缀文件，设为 True 时将返回 False 防止误取。
- verbose (bool, 可选): 是否实时 print 输出运行日志到 RPA 控制台，默认 True。

【出参说明 (return: dict)】
    标准返回结构：{"status": bool, "msg": str, "data": dict}
- status (bool): True 表示当日文件夹存在且同时包含合法的 .TXT 与 .csv 文件；
                     False 表示目录不存在、文件缺失、数量超限或执行异常。
- msg (str): 执行结果说明或具体未通过/报错原因。
- data (dict):
  - 成功时包含字段：
    - date_folder (str): 当日文件夹完整路径
    - txt_path (str): 匹配到的 .TXT 文件完整路径
    - csv_path (str): 匹配到的 .csv 文件完整路径
    - logs (list[str]): 完整带时间戳的运行日志列表
  - 失败时包含字段：
    - date_folder (str | None): 解析出的当日文件夹完整路径（未到达该步则为 None）
    - logs (list[str]): 中断前的完整运行日志列表
    - traceback (str, 可选): 异常堆栈信息

【对接注意事项】
1. 后缀匹配不区分大小写（.TXT / .txt 均视为文本文件，.CSV / .csv 均视为表格文件）。
2. 扫描时仅检索当日文件夹第一层级的常规文件，自动跳过子目录及以 "~$" 开头的 Office 临时锁文件。
3. 路径字符串支持正斜杠（"D:/RPA/..."）或原始字符串（r"D:\RPA\..."），模块内部会自动做路径标准化处理。
================================================================================
"""

from datetime import datetime
import os
import traceback
from typing import List, Optional


class NetDownFileChecker:
    """Net Down Report 当日数据文件存在性校验器"""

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

    def execute(self, params: dict) -> dict:
        self.logs = []
        daily_dir: Optional[str] = None

        try:
            # 1. 校验并提取基础入参
            if not isinstance(params, dict):
                err_msg = "入参格式错误：params 必须为 dict 类型"
                self._log("ERROR", err_msg)
                return {
                    "status": False,
                    "msg": err_msg,
                    "data": {"date_folder": None, "logs": self.logs},
                }

            self.verbose = bool(params.get("verbose", True))

            base_dir = str(params.get("base_dir", "")).strip()
            custom_date = str(params.get("target_date", "")).strip()
            strict_single = bool(params.get("strict_single", True))

            self._log(
                "INFO",
                f"开始校验当日数据文件 | base_dir='{base_dir}' | "
                f"target_date='{custom_date or '自动取当天'}' | strict_single={strict_single}",
            )

            if not base_dir:
                err_msg = "参数缺失：base_dir 不能为空"
                self._log("ERROR", err_msg)
                return {
                    "status": False,
                    "msg": err_msg,
                    "data": {"date_folder": None, "logs": self.logs},
                }

            norm_base_dir = os.path.normpath(base_dir)
            if not os.path.exists(norm_base_dir) or not os.path.isdir(norm_base_dir):
                err_msg = f"根目录不存在或非有效文件夹: {norm_base_dir}"
                self._log("ERROR", err_msg)
                return {
                    "status": False,
                    "msg": err_msg,
                    "data": {"date_folder": None, "logs": self.logs},
                }

            # 2. 确定目标日期文件夹名称（默认取运行当日 YYYYMMDD）
            if custom_date:
                if len(custom_date) != 8 or not custom_date.isdigit():
                    err_msg = f"target_date 格式错误，应为 8 位数字 YYYYMMDD，当前值: {custom_date}"
                    self._log("ERROR", err_msg)
                    return {
                        "status": False,
                        "msg": err_msg,
                        "data": {"date_folder": None, "logs": self.logs},
                    }
                date_folder_name = custom_date
            else:
                date_folder_name = datetime.now().strftime("%Y%m%d")

            # 3. 拼接并校验当日文件夹是否存在
            daily_dir = os.path.normpath(os.path.join(norm_base_dir, date_folder_name))
            self._log("INFO", f"定位目标日期文件夹: '{daily_dir}'")

            if not os.path.exists(daily_dir) or not os.path.isdir(daily_dir):
                err_msg = f"未找到当日文件夹: {daily_dir}"
                self._log("ERROR", err_msg)
                return {
                    "status": False,
                    "msg": err_msg,
                    "data": {"date_folder": daily_dir, "logs": self.logs},
                }

            # 4. 遍历当日文件夹下的直接文件，筛选 .txt 和 .csv
            txt_files: List[str] = []
            csv_files: List[str] = []
            skipped_count = 0

            for entry in sorted(os.listdir(daily_dir)):
                if entry.startswith("~$"):
                    skipped_count += 1
                    continue

                full_path = os.path.normpath(os.path.join(daily_dir, entry))
                if not os.path.isfile(full_path):
                    skipped_count += 1
                    continue

                ext = os.path.splitext(entry)[1].lower()
                if ext == ".txt":
                    txt_files.append(full_path)
                elif ext == ".csv":
                    csv_files.append(full_path)

            txt_count = len(txt_files)
            csv_count = len(csv_files)
            self._log(
                "INFO",
                f"目录扫描完成（跳过子目录/临时文件 {skipped_count} 个）| "
                f"TXT={txt_count} 个: {txt_files} | CSV={csv_count} 个: {csv_files}",
            )

            # 5. 校验文件数量是否满足要求
            if txt_count == 0 or csv_count == 0:
                err_msg = f"当日文件夹缺少目标文件（检测到 TXT: {txt_count} 个, CSV: {csv_count} 个）"
                self._log("ERROR", err_msg)
                return {
                    "status": False,
                    "msg": err_msg,
                    "data": {"date_folder": daily_dir, "logs": self.logs},
                }

            if strict_single and (txt_count != 1 or csv_count != 1):
                err_msg = f"文件数量不符合唯一性校验（检测到 TXT: {txt_count} 个, CSV: {csv_count} 个）"
                self._log("ERROR", err_msg)
                return {
                    "status": False,
                    "msg": err_msg,
                    "data": {"date_folder": daily_dir, "logs": self.logs},
                }

            txt_files.sort()
            csv_files.sort()
            success_msg = "校验通过，已成功定位当日 TXT 与 CSV 文件"
            self._log(
                "INFO",
                f"{success_msg} | date_folder='{daily_dir}' | "
                f"txt_path='{txt_files[0]}' | csv_path='{csv_files[0]}'",
            )

            return {
                "status": True,
                "msg": success_msg,
                "data": {
                    "date_folder": daily_dir,
                    "txt_path": txt_files[0],
                    "csv_path": csv_files[0],
                    "logs": self.logs,
                },
            }

        except Exception as e:
            err_detail = traceback.format_exc()
            err_msg = f"校验模块执行异常: {str(e)}"
            self._log("ERROR", err_msg)
            return {
                "status": False,
                "msg": f"{err_msg}\n{err_detail}",
                "data": {
                    "date_folder": daily_dir,
                    "logs": self.logs,
                    "traceback": err_detail,
                },
            }


def start_task(params: dict) -> dict:
    """RPA 平台统一入口函数"""
    checker = NetDownFileChecker()
    return checker.execute(params)


if __name__ == "__main__":
    test_params = {
        "base_dir": r"D:\RPA\Net Down Report\data",
        "strict_single": True,
        "verbose": True,
    }
    print(start_task(test_params))
