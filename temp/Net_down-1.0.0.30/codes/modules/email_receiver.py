r"""
================================================================================
模块名称：email_receiver.py
存放路径：codes/modules/email_receiver.py（即 <项目根目录>/codes/modules/email_receiver.py）
功能概述：基于指定或默认配置文件（默认 <项目根目录>/conf/config.ini）自动化连接
          本地 Outlook 客户端，按设定时间窗口扫描并下载日结业务附件（CSV 与
          TXT），解析 Exchange X.500 内网地址为真实 SMTP 邮箱，按日期归档原始
          .msg 邮件，并将完整操作与异常轨迹输出至流程日志及返回结果。
依赖包：pywin32 (win32com.client)
        安装命令：pip install pywin32

【调用方式】
    import importlib
    sdk = importlib.import_module("modules.email_receiver")
    # 方式 1：关键字入参调用
    result = sdk.start_receive_task(
        config_name="config_uat.ini",
        interface_dir=r"D:\Dayend_Workspace\interface",
        msg_backup_dir=r"D:\Dayend_Workspace\msg_backup",
    )
    # 方式 2：字典入参调用（推荐）
    result = sdk.start_task({
        "config_name": "config_uat.ini",
        "config_path": r"D:\RPA\Project\...\conf\Net_Down_config.ini",
        "interface_dir": r"D:\Dayend_Workspace\interface",
        "msg_backup_dir": r"D:\Dayend_Workspace\msg_backup",
    })

【入参说明】
- config_name (str | None, 可选): 配置文件名或相对/绝对路径，默认 "config.ini"。
- config_path (str | None, 可选): 配置文件完整路径，同时传入时优先级高于 config_name。
- interface_dir (str | None, 可选): 附件保存目录。未传时自动读取 INI 的 interface_dir 或 dir_dayend/interface。
- msg_backup_dir (str | None, 可选): .msg 邮件备份根目录。未传时自动读取 INI 的 msg_backup_dir 或 dir_dayend/msg_backup。

【出参说明 (return: dict)】
    标准返回结构：{"status": bool, "msg": str, "data": dict | None}
- status (bool): 无运行异常且 CSV 与 TXT 附件均成功收取时为 True
- msg (str): 执行结果摘要或具体失败/缺失原因说明
- data (dict | None): 初始化失败时为 None；进入扫描流程后返回字段：
  - csv_status (bool): 目标 CSV 附件是否收取成功
  - txt_status (bool): 目标 TXT 附件是否收取成功
  - interface_dir (str): 实际使用的附件保存目录
  - msg_backup_dir (str): 实际使用的 .msg 备份根目录
  - config_path (str): 实际加载的配置文件完整路径
  - logs (list[str]): 本次运行的结构化日志列表
================================================================================
"""

import datetime
from configparser import ConfigParser
from pathlib import Path
from typing import List, Optional

import win32com.client


class DayendMailReceiver:
    """日结邮件自动化收取处理器"""

    def __init__(
        self,
        config_path: Optional[str] = None,
        config_name: Optional[str] = None,
        interface_dir: Optional[str] = None,
        msg_backup_dir: Optional[str] = None,
    ) -> None:
        self.config_path = self._resolve_config_path(
            config_path=config_path,
            config_name=config_name,
        )
        if not self.config_path.exists() or not self.config_path.is_file():
            raise FileNotFoundError(f"找不到配置文件: {self.config_path}")

        # 禁用 % 插值解析，避免路径或特殊字符引发语法异常
        self.config = ConfigParser(interpolation=None)
        self._load_ini_with_fallback(self.config_path)

        # 解析并初始化路径（优先外部传参 -> 兼容旧配置键 -> 主目录 dir_dayend 拼接）
        self.interface_dir = self._resolve_dir(
            override_path=interface_dir,
            legacy_key="interface_dir",
            default_subdir="interface",
        )
        self.msg_backup_dir = self._resolve_dir(
            override_path=msg_backup_dir,
            legacy_key="msg_backup_dir",
            default_subdir="msg_backup",
        )

        self.interface_dir.mkdir(parents=True, exist_ok=True)
        self.msg_backup_dir.mkdir(parents=True, exist_ok=True)

        # 初始化流程日志列表（不再写入独立 Excel 日志文件）
        self.log_records: List[str] = []

    def _resolve_dir(
        self,
        override_path: Optional[str],
        legacy_key: str,
        default_subdir: str,
    ) -> Path:
        """按优先级解析目录：外部入参 > INI 旧键 > INI 主目录 dir_dayend 拼接"""
        if override_path and str(override_path).strip():
            return Path(str(override_path).strip())

        legacy_val = self.config.get("paths", legacy_key, fallback="").strip()
        if legacy_val:
            return Path(legacy_val)

        dir_dayend = self.config.get("paths", "dir_dayend", fallback="").strip()
        if dir_dayend:
            return Path(dir_dayend) / default_subdir

        raise ValueError(
            f"无法确定目录 '{legacy_key}'：请在调用参数中传入，或在配置文件 [paths] 中配置 dir_dayend"
        )

    @staticmethod
    def _locate_project_root() -> Path:
        """向上探测项目根目录（包含 conf 目录的层级，兜底回溯 3 级）"""
        current_file = Path(__file__).resolve()
        for parent in list(current_file.parents)[:5]:
            if (parent / "conf").exists() and (parent / "conf").is_dir():
                return parent.resolve()

        if len(current_file.parents) >= 3:
            return current_file.parents[2].resolve()
        return current_file.parent.parent.resolve()

    @classmethod
    def _resolve_config_path(
        cls,
        config_path: Optional[str] = None,
        config_name: Optional[str] = None,
    ) -> Path:
        """解析配置文件路径：支持 config_path 完整路径或 config_name 文件名，默认读取 <项目根目录>/conf/config.ini"""
        if config_path and str(config_path).strip():
            return Path(str(config_path).strip()).resolve()

        raw_name = str(config_name).strip() if (config_name and str(config_name).strip()) else "config.ini"
        candidate_path = Path(raw_name)

        # 若传入的是带目录的路径或已存在的路径，直接解析
        if candidate_path.is_absolute() or ("/" in raw_name) or ("\\" in raw_name) or candidate_path.exists():
            return candidate_path.resolve()

        # 否则视为 <项目根目录>/conf/ 下的配置文件名
        project_root = cls._locate_project_root()
        return (project_root / "conf" / raw_name).resolve()

    def _load_ini_with_fallback(self, file_path: Path) -> None:
        """兼容 UTF-8-BOM / UTF-8 / GBK 编码读取 INI 文件"""
        encodings = ("utf-8-sig", "utf-8", "gbk")
        last_error: Optional[Exception] = None
        for enc in encodings:
            try:
                self.config.read(str(file_path), encoding=enc)
                return
            except UnicodeDecodeError as e:
                last_error = e
                continue
        raise UnicodeDecodeError("unknown", b"", 0, 1, f"无法读取配置文件编码: {last_error}")

    def _append_log(
        self,
        sender: str = "",
        receiver: str = "",
        filename: str = "",
        size: str = "",
        receive_date: str = "",
        receive_time: str = "",
        save_path: str = "",
        error_msg: str = "",
    ) -> None:
        """组装单条日志记录并实时打印到 RPA 流程日志"""
        now = datetime.datetime.now()
        record_time = (
            f"{now.year}-{now.month:02d}-{now.day:02d} "
            f"{now.hour:02d}:{now.minute:02d}:{now.second:02d}"
        )

        if error_msg:
            log_line = (
                f"[{record_time}] [ERROR] 文件={filename or '-'} | "
                f"异常={error_msg}"
            )
        else:
            log_line = (
                f"[{record_time}] [SUCCESS] 文件={filename} | 大小={size} | "
                f"寄件人={sender} | 收件箱={receiver} | "
                f"邮件时间={receive_date} {receive_time} | 保存路径={save_path}"
            )

        self.log_records.append(log_line)
        print(log_line)

    def _get_target_datetime(self, time_str: str, target_date_str: str) -> datetime.datetime:
        """组合目标日期与时间"""
        if not target_date_str:
            target_date = datetime.date.today()
        else:
            target_date = datetime.datetime.strptime(target_date_str, "%Y-%m-%d").date()

        target_time = datetime.datetime.strptime(time_str.strip(), "%H:%M").time()
        return datetime.datetime.combine(target_date, target_time)

    def execute(self) -> dict:
        """执行邮件扫描与附件收取流程"""
        target_account = self.config.get("mailbox", "target_account", fallback="").strip().lower()
        folder_name = self.config.get("mailbox", "folder_name", fallback="收件匣").strip()

        target_date_str = self.config.get("receive_rule", "target_date", fallback="").strip()
        tolerance_minutes = self.config.getint("receive_rule", "time_tolerance_minutes", fallback=30)

        csv_target_time = self._get_target_datetime(
            self.config.get("target_csv", "target_time"), target_date_str
        )
        csv_sender = self.config.get("target_csv", "sender", fallback="").strip().lower()
        csv_filename = self.config.get(
            "target_csv", "file_name", fallback="client_open_global_position.csv"
        ).strip()

        txt_target_time = self._get_target_datetime(
            self.config.get("target_txt", "target_time"), target_date_str
        )
        txt_sender = self.config.get("target_txt", "sender", fallback="").strip().lower()
        txt_prefix = self.config.get("target_txt", "file_prefix", fallback="SP_TRADE_").strip()

        csv_downloaded = False
        txt_downloaded = False
        runtime_error: Optional[str] = None

        print(
            f"[email_receiver] 启动扫描 | interface_dir={self.interface_dir} | "
            f"msg_backup_dir={self.msg_backup_dir}"
        )

        try:
            # 连接 Outlook
            outlook = win32com.client.Dispatch("Outlook.Application")
            namespace = outlook.GetNamespace("MAPI")

            # 定位收件箱
            inbox = None
            if target_account:
                for acc in namespace.Accounts:
                    if acc.SmtpAddress.lower() == target_account:
                        inbox = acc.DeliveryStore.GetRootFolder().Folders.Item(folder_name)
                        break
            if not inbox:
                inbox = namespace.GetDefaultFolder(6)  # Fallback 到默认收件箱

            items = inbox.Items
            items.Sort("[ReceivedTime]", True)  # 按时间倒序

            for item in items:
                if item.Class != 43:  # 仅处理邮件 (olMail)
                    continue

                print(f"正在扫描: {item.Subject} - 接收时间: {item.ReceivedTime}")

                # 1. 提取收发件人和时间
                received_time = item.ReceivedTime
                received_time_naive = datetime.datetime(
                    received_time.year,
                    received_time.month,
                    received_time.day,
                    received_time.hour,
                    received_time.minute,
                    received_time.second,
                )

                if received_time_naive.date() < csv_target_time.date():
                    break

                # 提取真实的 SMTP 邮箱地址（兼容 Exchange X.500 内网地址）
                actual_sender = str(getattr(item, "SenderEmailAddress", ""))
                if "@" not in actual_sender:
                    try:
                        EXCHANGE_SMTP_PROPTAG = (
                            "http://schemas.microsoft.com/mapi/proptag/0x39FE001E"
                        )
                        actual_sender = str(
                            item.PropertyAccessor.GetProperty(EXCHANGE_SMTP_PROPTAG)
                        )
                    except Exception:
                        actual_sender = str(getattr(item, "SenderName", ""))

                actual_receiver = target_account if target_account else "Default Inbox"

                fmt_date = (
                    f"{received_time_naive.year}年{received_time_naive.month:02d}月"
                    f"{received_time_naive.day:02d}日"
                )
                fmt_time = f"{received_time_naive.hour:02d}时{received_time_naive.minute:02d}分"

                # 动态归档子文件夹路径（例如：msg_backup_20261126，仅在命中保存时创建）
                daily_folder_name = f"msg_backup_{received_time_naive.strftime('%Y%m%d')}"
                daily_msg_dir = self.msg_backup_dir / daily_folder_name

                # 2. 匹配 CSV 目标
                if not csv_downloaded:
                    diff_csv = abs((received_time_naive - csv_target_time).total_seconds()) / 60
                    if diff_csv <= tolerance_minutes:
                        if not csv_sender or (csv_sender in actual_sender.lower()):
                            for att in item.Attachments:
                                if att.FileName.lower() == csv_filename.lower():
                                    daily_msg_dir.mkdir(parents=True, exist_ok=True)
                                    save_path = str((self.interface_dir / att.FileName).resolve())
                                    msg_path = str(
                                        (
                                            daily_msg_dir
                                            / f"CSV_Source_{received_time_naive.strftime('%Y%m%d_%H%M%S')}.msg"
                                        ).resolve()
                                    )

                                    att.SaveAsFile(save_path)
                                    item.SaveAs(msg_path, 3)

                                    size_kb = f"{att.Size / 1024:.2f} KB"
                                    self._append_log(
                                        actual_sender,
                                        actual_receiver,
                                        att.FileName,
                                        size_kb,
                                        fmt_date,
                                        fmt_time,
                                        save_path,
                                        "",
                                    )
                                    csv_downloaded = True
                                    print(f"--> 成功下载 CSV: {att.FileName}")
                                    break

                # 3. 匹配 TXT 目标
                if not txt_downloaded:
                    diff_txt = abs((received_time_naive - txt_target_time).total_seconds()) / 60
                    if diff_txt <= tolerance_minutes:
                        if not txt_sender or (txt_sender in actual_sender.lower()):
                            for att in item.Attachments:
                                if att.FileName.upper().startswith(
                                    txt_prefix.upper()
                                ) and att.FileName.upper().endswith(".TXT"):
                                    daily_msg_dir.mkdir(parents=True, exist_ok=True)
                                    save_path = str((self.interface_dir / att.FileName).resolve())
                                    msg_path = str(
                                        (
                                            daily_msg_dir
                                            / f"TXT_Source_{received_time_naive.strftime('%Y%m%d_%H%M%S')}.msg"
                                        ).resolve()
                                    )

                                    att.SaveAsFile(save_path)
                                    item.SaveAs(msg_path, 3)

                                    size_kb = f"{att.Size / 1024:.2f} KB"
                                    self._append_log(
                                        actual_sender,
                                        actual_receiver,
                                        att.FileName,
                                        size_kb,
                                        fmt_date,
                                        fmt_time,
                                        save_path,
                                        "",
                                    )
                                    txt_downloaded = True
                                    print(f"--> 成功下载 TXT: {att.FileName}")
                                    break

                if csv_downloaded and txt_downloaded:
                    break

        except Exception as e:
            runtime_error = f"COM组件/网络连接异常: {str(e)}"
            self._append_log(error_msg=runtime_error)

        finally:
            # 异常检查兜底（直接记录到流程日志）
            if not csv_downloaded:
                self._append_log(
                    filename=csv_filename,
                    error_msg="截至运行时间，未在设定的时间窗口内找到目标文件",
                )
            if not txt_downloaded:
                self._append_log(
                    filename=txt_prefix + "*.TXT",
                    error_msg="截至运行时间，未在设定的时间窗口内找到目标文件",
                )

        # 汇总执行结果与状态判断
        if runtime_error:
            is_success = False
            result_msg = runtime_error
        elif csv_downloaded and txt_downloaded:
            is_success = True
            result_msg = "日结邮件目标附件（CSV 与 TXT）均已成功收取"
        else:
            is_success = False
            missing_parts = []
            if not csv_downloaded:
                missing_parts.append(f"CSV({csv_filename})")
            if not txt_downloaded:
                missing_parts.append(f"TXT({txt_prefix}*.TXT)")
            result_msg = f"未在时间窗口内收齐全部目标附件，缺失: {', '.join(missing_parts)}"

        return {
            "status": is_success,
            "msg": result_msg,
            "data": {
                "csv_status": csv_downloaded,
                "txt_status": txt_downloaded,
                "interface_dir": str(self.interface_dir),
                "msg_backup_dir": str(self.msg_backup_dir),
                "config_path": str(self.config_path),
                "logs": self.log_records,
            },
        }


def start_receive_task(
    config_path: Optional[str] = None,
    config_name: Optional[str] = None,
    interface_dir: Optional[str] = None,
    msg_backup_dir: Optional[str] = None,
) -> dict:
    """供 RPA 平台调用的主入口函数"""
    try:
        receiver = DayendMailReceiver(
            config_path=config_path,
            config_name=config_name,
            interface_dir=interface_dir,
            msg_backup_dir=msg_backup_dir,
        )
        return receiver.execute()
    except Exception as e:
        return {
            "status": False,
            "msg": f"邮件收取模块初始化或执行异常: {str(e)}",
            "data": None,
        }


def start_task(params: Optional[dict] = None) -> dict:
    """标准字典入参兼容入口"""
    if not isinstance(params, dict):
        return start_receive_task()
    return start_receive_task(
        config_path=params.get("config_path"),
        config_name=params.get("config_name"),
        interface_dir=params.get("interface_dir"),
        msg_backup_dir=params.get("msg_backup_dir"),
    )