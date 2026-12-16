r"""
================================================================================
模块名称：accdb_opener.py
存放路径：modules/accdb_opener.py
功能概述：接收指定的 .accdb 文件路径，校验文件合法性与存在性后调用系统默认关联程序打开该文件；
          全链路实时打印带时间戳的流程日志，并将日志列表随标准化结果一并返回。
依赖包：None（仅使用 Python 标准库 datetime、os、pathlib、time）

【调用方式】
    import importlib
    sdk = importlib.import_module("modules.accdb_opener")
    result = sdk.start_task(params)

【入参说明 (params: dict)】
- file_path (str, 必填): 目标 .accdb 文件的完整路径，例如 "D:\RPA\Net Down Report\Net_Down_Report.accdb"
- wait_seconds (float, 可选): 拉起打开动作后的等待秒数，用于确认进程未立即退出，默认 1.5
- check_suffix (bool, 可选): 是否严格校验文件扩展名为 ".accdb"，默认 True
- verbose (bool, 可选): 是否实时 print 输出运行日志到 RPA 控制台，默认 True

【出参说明 (return: dict)】
    标准返回结构：{"status": bool, "msg": str, "data": dict}
- status (bool): True 表示文件存在且已成功触发打开，False 表示校验失败或打开异常
- msg (str): 执行状态描述或具体异常原因
- data (dict):
  - 成功时包含字段：
    - file_path (str): 规范化后的绝对文件路径
    - file_size (int): 文件字节大小
    - opened_at (str): 触发打开的时间戳（YYYY-MM-DD HH:MM:SS）
    - logs (list[str]): 完整带时间戳的运行日志列表
  - 失败时包含字段：
    - file_path (str | None): 传入或解析后的目标路径
    - logs (list[str]): 中断前的完整运行日志列表

【对接注意事项】
1. 本模块在内部捕获异常并以 {"status": False, "msg": "...", "data": {...}} 返回，便于 RPA 流程统一判断与记录错误；
   如需在 RPA 节点中直接抛出异常中断流程，请在调用端检查 status 为 False 时主动 raise。
2. 在 Windows 环境下使用 os.startfile 打开 .accdb 文件，依赖系统已正确关联 Microsoft Access 或对应数据库工具；
   若文件被独占锁定、损坏或无访问权限，后续操作仍可能失败，需结合业务流程做二次校验。
3. 路径分隔符支持正斜杠 "/" 与反斜杠 "\"，内部会自动转换为 Path 对象处理。
================================================================================
"""

from datetime import datetime
import os
from pathlib import Path
import time
from typing import List, Optional


class AccdbFileOpener:
    """负责校验并打开 .accdb 文件的执行器。"""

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
        """
        执行打开 .accdb 文件逻辑。

        :param params: 参数字典
        :return: 标准化结果字典 {"status": bool, "msg": str, "data": dict}
        """
        self.logs = []
        resolved_path_str: Optional[str] = None

        try:
            if not isinstance(params, dict):
                raise ValueError("参数 params 必须为 dict 类型")

            self.verbose = bool(params.get("verbose", True))

            raw_path = params.get("file_path")
            if not raw_path or not isinstance(raw_path, str) or not raw_path.strip():
                raise ValueError("缺少必填参数 file_path 或路径为空")

            wait_seconds = params.get("wait_seconds", 1.5)
            if isinstance(wait_seconds, bool) or not isinstance(wait_seconds, (int, float)) or wait_seconds < 0:
                raise ValueError("参数 wait_seconds 必须为非负数")

            check_suffix = params.get("check_suffix", True)
            if not isinstance(check_suffix, bool):
                raise ValueError("参数 check_suffix 必须为 bool 类型")

            target_path = Path(raw_path.strip()).resolve()
            resolved_path_str = str(target_path)

            self._log(
                "INFO",
                f"开始校验并打开 .accdb 文件 | file_path='{resolved_path_str}' | "
                f"wait_seconds={wait_seconds} | check_suffix={check_suffix}",
            )

            # 1. 校验文件扩展名
            if check_suffix and target_path.suffix.lower() != ".accdb":
                raise ValueError(f"目标文件不是 .accdb 格式: {target_path}")

            # 2. 校验文件是否存在且为普通文件
            if not target_path.exists():
                raise FileNotFoundError(f"找不到指定的 .accdb 文件: {target_path}")
            if not target_path.is_file():
                raise IsADirectoryError(f"目标路径不是有效文件: {target_path}")

            # 3. 校验读取权限并获取文件大小
            if not os.access(target_path, os.R_OK):
                raise PermissionError(f"没有读取该 .accdb 文件的权限: {target_path}")
            file_size = target_path.stat().st_size
            self._log("INFO", f"文件校验通过 | 大小={file_size} bytes")

            # 4. 调用系统默认程序打开 .accdb 文件
            if os.name == "nt":
                os.startfile(resolved_path_str)  # type: ignore[attr-defined]
                self._log("INFO", f"已触发系统默认程序打开: '{resolved_path_str}'")
            else:
                raise OSError(f"当前操作系统不支持 os.startfile 自动打开 .accdb: {os.name}")

            # 5. 短暂等待，便于应用响应
            if wait_seconds > 0:
                self._log("INFO", f"等待应用响应 {wait_seconds} 秒...")
                time.sleep(wait_seconds)

            opened_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            self._log("INFO", f"打开流程执行完成 | opened_at={opened_at}")

            return {
                "status": True,
                "msg": f"已成功触发打开文件: {resolved_path_str}",
                "data": {
                    "file_path": resolved_path_str,
                    "file_size": file_size,
                    "opened_at": opened_at,
                    "logs": self.logs,
                },
            }

        except Exception as e:
            err_msg = f"打开 .accdb 文件失败: {type(e).__name__}: {str(e)}"
            self._log("ERROR", err_msg)
            return {
                "status": False,
                "msg": err_msg,
                "data": {
                    "file_path": resolved_path_str,
                    "logs": self.logs,
                },
            }


def start_task(params: dict) -> dict:
    """模块统一入口函数。"""
    opener = AccdbFileOpener()
    return opener.execute(params)


if __name__ == "__main__":
    # 本地自测示例（不会在 RPA 流程导入时执行）
    test_result = start_task({
        "file_path": r"D:\RPA\Net Down Report\Net_Down_Report.accdb",
        "wait_seconds": 1.0,
        "check_suffix": True,
        "verbose": True,
    })
    print(test_result)
