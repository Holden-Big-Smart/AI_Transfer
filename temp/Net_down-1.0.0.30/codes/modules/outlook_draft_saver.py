r"""
================================================================================
模块名称：outlook_draft_saver.py
存放路径：modules/outlook_draft_saver.py
功能概述：无需点击 UI 菜单，通过 Outlook COM 接口查找当前已弹出的草稿邮件窗口，
          在目标保存目录下自动创建/进入当日文件夹（YYYYMMDD）后将草稿保存为
          .msg 文件，支持开关控制完成后是否保存并关闭原草稿窗口，并将全链路
          运行日志实时输出至 RPA 控制台与返回结果。
依赖包：pywin32（安装命令：pip install pywin32）

【调用方式】
    import importlib
    sdk = importlib.import_module("modules.outlook_draft_saver")
    result = sdk.start_task(params)

【入参说明 (params: dict)】
- save_dir (str, 必填): 根目标保存目录路径，例如 "D:\RPA\Net Down Report"，内部会自动创建 YYYYMMDD 子目录
- file_name (str, 可选): 保存的文件名（可带或不带 .msg 后缀）；不传则自动根据邮件主题生成
- subject_keyword (str, 可选): 匹配已打开草稿窗口主题的关键字；不传则默认取最新打开的邮件草稿窗口
- close_after_save (bool, 可选): 完成后是否保存并关闭原草稿窗口，默认 False（True=保存并关闭，False=仅保存不关闭）
- overwrite (bool, 可选): 当日文件夹内存在同名 .msg 时是否覆盖，默认 True；为 False 时自动追加 _1、_2 编号
- verbose (bool, 可选): 是否实时 print 输出运行日志到 RPA 控制台，默认 True

【出参说明 (return: dict)】
    标准返回结构：{"status": bool, "msg": str, "data": dict, "saved_path": str | None}
- status (bool): True 表示保存成功，False 表示失败或异常
- msg (str): 执行状态描述或具体报错信息
- saved_path (str | None): 成功时返回最终保存的完整 .msg 文件路径，失败时为 None
- data (dict):
  - 成功时包含字段：
    - saved_path (str): 最终保存后的完整 .msg 文件路径（位于 <save_dir>/<YYYYMMDD>/<文件名>.msg）
    - date_dir (str): 当日日期子目录完整路径（<save_dir>/<YYYYMMDD>）
    - subject (str): 匹配到的邮件主题
    - closed (bool): 本次是否执行了关闭原草稿窗口操作
    - saved_at (str): 保存完成时间（YYYY-MM-DD HH:MM:SS）
    - logs (list[str]): 完整带时间戳的运行日志列表
  - 失败时包含字段：
    - save_dir (str | None): 解析后的根保存目录路径
    - date_dir (str | None): 当日日期子目录路径
    - logs (list[str]): 中断前的完整运行日志列表
    - traceback (str, 可选): 异常堆栈信息

【对接注意事项】
1. 兼容 Python 3.8 / 3.9 等旧版本运行环境（已使用 typing.Optional / List）。
2. 每次保存均在 save_dir 下创建或复用 YYYYMMDD 文件夹，文件名不再拼接时间戳。
3. 当 close_after_save=True 时，会先执行 mail_item.Save() 保存草稿，导出 .msg 后再调用 mail_item.Close(0)（olSave = 0）。
================================================================================
"""

from datetime import datetime
from pathlib import Path
import re
import time
import traceback
from typing import List, Optional

try:
    import pythoncom
    import win32com.client
except ImportError:
    pythoncom = None
    win32com = None


def _sanitize_filename(name: str) -> str:
    """移除 Windows 文件名非法字符并去除首尾空格与点号。"""
    cleaned = re.sub(r'[\\/:*?"<>|]+', "_", (name or "").strip())
    cleaned = cleaned.strip(" .")
    return cleaned or "outlook_draft"


def _resolve_non_conflicting_path(directory: Path, stem: str) -> Path:
    """在 overwrite=False 且同名文件已存在时，生成不冲突的 .msg 路径。"""
    candidate = directory / f"{stem}.msg"
    if not candidate.exists():
        return candidate

    index = 1
    while True:
        candidate = directory / f"{stem}_{index}.msg"
        if not candidate.exists():
            return candidate
        index += 1


class OutlookDraftSaver:
    """通过 COM 接口直接保存当前打开的 Outlook 草稿邮件为 .msg 文件。"""

    OL_MSG_FORMAT = 3                # Outlook SaveAsType.olMSG
    OL_SAVE = 0                      # Outlook InspectorClose.olSave（关闭前保存更改）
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

    def _find_target_mail_item(self, outlook_app, subject_keyword: Optional[str]):
        """从当前打开的 Inspector 窗口中查找目标邮件对象。"""
        inspectors = outlook_app.Inspectors
        count = inspectors.Count
        self._log("INFO", f"检测到当前已打开的 Outlook 编辑窗口数: {count}")

        if count <= 0:
            raise RuntimeError("当前没有检测到已打开的 Outlook 邮件编辑窗口（Inspectors 为空）")

        matched_item = None
        # 倒序遍历优先匹配最新弹出的窗口
        for idx in range(count, 0, -1):
            inspector = inspectors.Item(idx)
            current_item = inspector.CurrentItem
            # MailItem 的 Class 通常为 43 (olMail)
            if getattr(current_item, "Class", None) != 43:
                continue

            subj = str(getattr(current_item, "Subject", "") or "")
            if subject_keyword:
                if subject_keyword.lower() in subj.lower():
                    matched_item = current_item
                    break
            else:
                matched_item = current_item
                break

        if matched_item is None:
            if subject_keyword:
                raise LookupError(f"未找到主题包含关键字 [{subject_keyword}] 的已打开邮件窗口")
            raise LookupError("当前打开的窗口中未找到有效的邮件草稿对象")

        return matched_item

    def execute(self, params: dict) -> dict:
        self.logs = []
        root_dir_str: Optional[str] = None
        date_dir_str: Optional[str] = None
        com_initialized = False

        try:
            if not isinstance(params, dict):
                raise ValueError("参数 params 必须为 dict 类型")

            self.verbose = bool(params.get("verbose", True))

            if win32com is None or pythoncom is None:
                raise ImportError("缺少必要依赖库 pywin32，请先执行: pip install pywin32")

            save_dir_raw = params.get("save_dir")
            if not save_dir_raw or not isinstance(save_dir_raw, str) or not save_dir_raw.strip():
                raise ValueError("缺少必填参数 save_dir 或路径为空")

            file_name_raw = params.get("file_name")
            subject_keyword = params.get("subject_keyword")
            close_after_save = params.get("close_after_save", False)
            overwrite = params.get("overwrite", True)

            if subject_keyword is not None and not isinstance(subject_keyword, str):
                raise ValueError("参数 subject_keyword 必须为 str 或 None")
            if not isinstance(close_after_save, bool):
                raise ValueError("参数 close_after_save 必须为 bool 类型")
            if not isinstance(overwrite, bool):
                raise ValueError("参数 overwrite 必须为 bool 类型")

            now = datetime.now()
            date_folder_name = now.strftime("%Y%m%d")
            saved_at_str = now.strftime("%Y-%m-%d %H:%M:%S")

            # 在目标文件夹中创建当日文件夹 YYYYMMDD
            root_dir = Path(save_dir_raw.strip()).resolve()
            root_dir_str = str(root_dir)
            date_dir = root_dir / date_folder_name
            date_dir_str = str(date_dir)

            self._log(
                "INFO",
                f"开始保存 Outlook 草稿 | save_dir='{root_dir_str}' | date_dir='{date_dir_str}' | "
                f"subject_keyword={subject_keyword!r} | close_after_save={close_after_save} | "
                f"overwrite={overwrite}",
            )

            date_dir.mkdir(parents=True, exist_ok=True)

            # 初始化当前线程的 COM 套间
            try:
                pythoncom.CoInitialize()
                com_initialized = True
            except pythoncom.com_error as ce:
                if ce.hresult != self._RPC_E_CHANGED_MODE:
                    raise

            # 连接 Outlook 实例并定位目标草稿邮件
            outlook_app = win32com.client.Dispatch("Outlook.Application")
            mail_item = self._find_target_mail_item(outlook_app, subject_keyword)

            subject = str(getattr(mail_item, "Subject", "") or "untitled_draft")
            self._log("INFO", f"已匹配目标草稿邮件 | subject='{subject}'")

            # 确定文件名（不拼接时间戳）
            if file_name_raw and str(file_name_raw).strip():
                raw_stem = Path(str(file_name_raw).strip()).stem
                base_stem = _sanitize_filename(raw_stem)
            else:
                base_stem = _sanitize_filename(subject)

            if overwrite:
                target_path = date_dir / f"{base_stem}.msg"
            else:
                target_path = _resolve_non_conflicting_path(date_dir, base_stem)

            final_path_str = str(target_path)
            self._log("INFO", f"目标导出文件路径: '{final_path_str}'")

            # 1. 先保存草稿至 Outlook 草稿箱，再导出 .msg 到当日文件夹
            mail_item.Save()
            mail_item.SaveAs(final_path_str, self.OL_MSG_FORMAT)

            if not target_path.exists():
                raise IOError(f"SaveAs 执行完成但未检测到生成的文件: {target_path}")
            self._log("INFO", f"已成功导出 .msg 文件: '{final_path_str}'")

            # 2. 若开启关闭开关，再次确保草稿已保存后关闭原窗口
            if close_after_save:
                mail_item.Save()
                mail_item.Close(self.OL_SAVE)
                time.sleep(0.3)
                self._log("INFO", "已保存并关闭原 Outlook 草稿窗口")

            success_msg = (
                f"草稿邮件已成功保存为 .msg: {final_path_str}"
                + ("（已保存并关闭原草稿窗口）" if close_after_save else "")
            )
            self._log("INFO", success_msg)

            return {
                "status": True,
                "msg": success_msg,
                "saved_path": final_path_str,
                "data": {
                    "saved_path": final_path_str,
                    "date_dir": date_dir_str,
                    "subject": subject,
                    "closed": close_after_save,
                    "saved_at": saved_at_str,
                    "logs": self.logs,
                },
            }

        except Exception as e:
            err_detail = traceback.format_exc()
            err_msg = f"保存 Outlook 草稿失败: {type(e).__name__}: {str(e)}"
            self._log("ERROR", err_msg)
            return {
                "status": False,
                "msg": err_msg,
                "saved_path": None,
                "data": {
                    "save_dir": root_dir_str,
                    "date_dir": date_dir_str,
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
    """模块统一入口函数。"""
    saver = OutlookDraftSaver()
    return saver.execute(params)


if __name__ == "__main__":
    res = start_task({
        "save_dir": r"D:\RPA\Net Down Report",
        "subject_keyword": "Close out instructions",
        "close_after_save": True,
        "overwrite": True,
        "verbose": True,
    })
    print(res)
