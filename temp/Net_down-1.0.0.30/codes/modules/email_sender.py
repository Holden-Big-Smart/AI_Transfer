r"""
================================================================================
模块名称：email_sender.py
存放路径：modules/email_sender.py
功能概述：基于本地 Outlook 客户端发送或生成草稿邮件。支持同时通过 config.ini 配置文件
          与代码硬编码传参控制邮件属性，遵循“config.ini 非空值（含显式 None）优先，
          config.ini 留空时回退使用硬编码参数”的合并规则；支持通过 body_vars 对正文模板
          （如 {error_msg}）进行动态渲染，并将全链路运行日志输出至 RPA 控制台与返回结果。
依赖包：pywin32 (pip install pywin32)；其余均为 Python 标准库

【调用方式】
    import importlib
    sdk = importlib.import_module("modules.email_sender")
    result = sdk.execute_send(params)

【入参说明 (params: dict)】
- config_path (str, 可选): config.ini 绝对路径。若不传，自动探测常见路径。
- to (str | list[str] | None, 条件必填): 收件人邮箱（与 config.ini 中 to 至少有一处非空）。
- subject (str | None, 可选): 邮件标题，默认 ""。
- body (str | None, 可选): 邮件正文内容或兜底模板，默认 ""。
- body_vars (dict[str, Any] | None, 可选): 正文模板变量字典，如 {"error_msg": "具体异常信息"}；
      会自动替换最终正文（无论来自 config.ini 还是硬编码）中的 {键名} 占位符。
- cc (str | list[str] | None, 可选): 抄送人邮箱，默认 None。
- bcc (str | list[str] | None, 可选): 密送人邮箱，默认 None。
- attachments (str | list[str] | None, 可选): 附件绝对路径列表或分号分隔字符串，默认 []（自动过滤 None/空串）。
- is_html (bool | None, 可选): 正文是否为 HTML 格式，默认 True。
- sender_account (str | None, 可选): 指定发件人邮箱账号，默认 None（使用 Outlook 默认账号）。
- is_draft (bool | None, 可选): True 静默保存为草稿（不弹窗），False 直接发送，默认 True。
- draft_mailbox (str | None, 可选): 草稿目标邮箱（邮箱地址或左侧文件夹根节点名称），
      留空则保存在默认邮箱草稿箱。
- verbose (bool, 可选): 是否实时 print 输出运行日志到 RPA 控制台，默认 True。

【出参说明 (return: dict)】
    标准返回结构：{"status": bool, "msg": str, "data": dict}
- status (bool): True 表示发送/生成草稿成功，False 表示配置校验失败或 Outlook 异常
- msg (str): 执行结果描述或具体异常信息
- data (dict):
  - 成功时包含：config_path、resolved_params、param_sources、logs
  - 失败时包含：config_path、logs、traceback（如发生异常）
================================================================================
"""

import configparser
from datetime import datetime
import html
import os
import traceback
from typing import Any, Dict, List, Optional, Tuple

try:
    import pythoncom
    import win32com.client
    import win32com.client.dynamic
except ImportError:
    pythoncom = None
    win32com = None


class MailSender:
    SECTION_NAME = "mail_sender"
    _RPC_E_CHANGED_MODE = -2147417850

    def __init__(self, config_path: Optional[str] = None, verbose: bool = True):
        self.logs: List[str] = []
        self.verbose: bool = bool(verbose)

        if win32com is None or pythoncom is None:
            raise ImportError("缺少必要依赖库 pywin32，请先执行: pip install pywin32")

        self.config_path = self._locate_config_file(config_path)
        self.config_section = self._load_config_section(self.config_path)
        self._log("INFO", f"已加载邮件配置 | config_path='{self.config_path}'")

        # 连接本地 Outlook 客户端
        try:
            self.outlook = win32com.client.dynamic.Dispatch("Outlook.Application")
        except Exception as e:
            raise RuntimeError(f"无法连接 Outlook 客户端: {str(e)}")

    def _log(self, level: str, message: str) -> None:
        """记录带毫秒时间戳的运行日志，并按需同步输出到 RPA 控制台"""
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
        entry = f"[{timestamp}] [{level}] {message}"
        self.logs.append(entry)
        if self.verbose:
            print(entry)

    def _locate_config_file(self, config_path: Optional[str]) -> Optional[str]:
        """定位配置文件：显式传入路径则严格校验存在性；未传入则自动探测常见默认路径"""
        if config_path and str(config_path).strip():
            target_path = os.path.abspath(str(config_path).strip())
            if not os.path.exists(target_path):
                raise FileNotFoundError(f"指定的配置文件不存在: {target_path}")
            return target_path

        project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        candidates = [
            os.path.join(os.getcwd(), "config.ini"),
            os.path.join(project_root, "config.ini"),
            os.path.join(project_root, "conf", "config.ini"),
        ]
        for path in candidates:
            if os.path.exists(path):
                return path
        return None

    def _load_config_section(self, config_path: Optional[str]) -> Optional[configparser.SectionProxy]:
        """读取 [mail_sender] 配置段（禁用 % 插值，防止 HTML 正文含百分比符号时解析崩溃）"""
        if not config_path:
            return None

        parser = configparser.ConfigParser(interpolation=None)
        read_success = False
        for encoding in ("utf-8-sig", "utf-8", "gbk"):
            try:
                with open(config_path, "r", encoding=encoding) as f:
                    parser.read_file(f)
                read_success = True
                break
            except UnicodeDecodeError:
                continue

        if not read_success:
            raise UnicodeError(f"无法识别配置文件编码（仅支持 UTF-8 / GBK）: {config_path}")

        if parser.has_section(self.SECTION_NAME):
            return parser[self.SECTION_NAME]
        return None

    def _parse_bool(self, raw_str: str, key_name: str) -> bool:
        """严格解析布尔配置，避免 bool('False') == True 的常见陷阱"""
        val = raw_str.strip().lower()
        if val in ("true", "1", "yes", "on"):
            return True
        if val in ("false", "0", "no", "off"):
            return False
        raise ValueError(
            f"配置文件 [{self.SECTION_NAME}] 中的 '{key_name}={raw_str}' 不是合法布尔值，请填写 True 或 False"
        )

    def _resolve_param(
        self,
        key: str,
        hardcoded_val: Any,
        default_val: Any = None,
        value_type: str = "str",
    ) -> Tuple[Any, str]:
        """
        核心优先级合并逻辑：
        1. 若 config.ini 存在该键且值非空（含显式写入 'None'）：优先采用 config.ini 的值；
        2. 若 config.ini 无该键或值为空（如 key=）：回退采用 hardcoded_val（非 None 时）；
        3. 若两者均未提供：返回 default_val。
        """
        if self.config_section is not None and key in self.config_section:
            raw_val = self.config_section.get(key, "")
            stripped_val = raw_val.strip()

            if stripped_val != "":
                if stripped_val.lower() == "none":
                    if value_type == "bool":
                        raise ValueError(
                            f"配置文件 [{self.SECTION_NAME}] 中的布尔参数 '{key}' 不支持设为 None，请填写 True 或 False"
                        )
                    return None, "config.ini"

                if value_type == "bool":
                    return self._parse_bool(stripped_val, key), "config.ini"
                if value_type == "recipients":
                    items = [r.strip() for r in stripped_val.replace(",", ";").split(";") if r.strip()]
                    return items, "config.ini"
                if value_type == "attachments":
                    items = [p.strip() for p in stripped_val.split(";") if p.strip()]
                    return items, "config.ini"
                return stripped_val, "config.ini"

        if hardcoded_val is not None:
            return hardcoded_val, "hardcoded"

        return default_val, "default"

    def _render_body_template(
        self,
        body_text: str,
        body_vars: Optional[Dict[str, Any]],
        is_html: bool,
    ) -> str:
        """按 body_vars 替换正文模板中的 {key} 占位符；HTML 模式下自动转义并保留换行"""
        if not body_text or not body_vars:
            return body_text

        if not isinstance(body_vars, dict):
            raise ValueError("参数 body_vars 必须为 dict 或 None")

        rendered = body_text
        for key, val in body_vars.items():
            val_str = "" if val is None else str(val)
            if is_html:
                val_str = html.escape(val_str).replace("\r\n", "\n").replace("\n", "<br>")
            rendered = rendered.replace("{" + str(key) + "}", val_str)

        return rendered

    def _format_recipients(self, recipients: Any) -> str:
        """统一处理收件人格式，支持 None、字符串（逗号/分号分隔）或列表"""
        if not recipients:
            return ""
        if isinstance(recipients, list):
            return ";".join([str(r).strip() for r in recipients if r is not None and str(r).strip()])
        return ";".join([r.strip() for r in str(recipients).replace(",", ";").split(";") if r.strip()])

    def _normalize_attachments(self, attachments: Any) -> List[str]:
        """统一处理附件路径格式，支持 None、单路径/分号分隔字符串或列表（自动过滤 None 与空白项）"""
        if not attachments:
            return []
        if isinstance(attachments, list):
            return [str(p).strip() for p in attachments if p is not None and str(p).strip()]
        if isinstance(attachments, str):
            return [p.strip() for p in attachments.split(";") if p.strip()]
        raise ValueError("attachments 参数必须为路径列表、分号分隔字符串或 None")

    def _get_target_drafts_folder(self, mailbox_identifier: Optional[str]):
        """根据邮箱地址或左侧文件夹根节点名称，定位对应邮箱的草稿箱"""
        if not mailbox_identifier or not str(mailbox_identifier).strip():
            return None

        target_key = str(mailbox_identifier).strip().lower()
        namespace = self.outlook.GetNamespace("MAPI")

        for store in namespace.Stores:
            store_name = str(store.DisplayName).strip().lower()
            if store_name == target_key or target_key in store_name:
                try:
                    return store.GetDefaultFolder(16)
                except Exception:
                    pass

                try:
                    for folder in store.GetRootFolder().Folders:
                        if folder.Name.strip() in ("Drafts", "草稿", "草稿箱"):
                            return folder
                except Exception as e:
                    raise RuntimeError(f"已定位邮箱 [{store.DisplayName}]，但无法访问其草稿文件夹: {str(e)}")

        raise ValueError(f"未在当前 Outlook 客户端中找到匹配的业务邮箱文件夹: {mailbox_identifier}")

    def send_email(
        self,
        to: Any = None,
        subject: Optional[str] = None,
        body: Optional[str] = None,
        body_vars: Optional[Dict[str, Any]] = None,
        cc: Any = None,
        bcc: Any = None,
        attachments: Any = None,
        is_html: Optional[bool] = None,
        sender_account: Optional[str] = None,
        is_draft: Optional[bool] = None,
        draft_mailbox: Optional[str] = None,
    ) -> Dict[str, Any]:
        """合并配置与传参后，渲染模板并生成或发送 Outlook 邮件"""
        try:
            # 1. 按优先级合并所有参数
            final_to, src_to = self._resolve_param("to", to, default_val=None, value_type="recipients")
            final_cc, src_cc = self._resolve_param("cc", cc, default_val=None, value_type="recipients")
            final_bcc, src_bcc = self._resolve_param("bcc", bcc, default_val=None, value_type="recipients")
            final_subject, src_subject = self._resolve_param("subject", subject, default_val="", value_type="str")
            final_body, src_body = self._resolve_param("body", body, default_val="", value_type="str")
            final_attachments, src_att = self._resolve_param(
                "attachments", attachments, default_val=[], value_type="attachments"
            )
            final_is_html, src_html = self._resolve_param("is_html", is_html, default_val=True, value_type="bool")
            final_sender, src_sender = self._resolve_param(
                "sender_account", sender_account, default_val=None, value_type="str"
            )
            final_is_draft, src_draft = self._resolve_param("is_draft", is_draft, default_val=True, value_type="bool")
            final_draft_mailbox, src_draft_box = self._resolve_param(
                "draft_mailbox", draft_mailbox, default_val=None, value_type="str"
            )

            formatted_to = self._format_recipients(final_to)
            formatted_cc = self._format_recipients(final_cc)
            formatted_bcc = self._format_recipients(final_bcc)
            attachment_list = self._normalize_attachments(final_attachments)

            # 1.5 对最终正文执行动态占位符替换（如 {error_msg}）
            rendered_body = self._render_body_template(final_body or "", body_vars, final_is_html)

            self._log(
                "INFO",
                f"参数合并完成 | sender={final_sender}({src_sender}) | to={formatted_to}({src_to}) | "
                f"cc={formatted_cc}({src_cc}) | subject='{final_subject}'({src_subject}) | "
                f"body来源={src_body} | is_html={final_is_html}({src_html}) | "
                f"is_draft={final_is_draft}({src_draft}) | attachments={attachment_list}({src_att})",
            )

            if not formatted_to:
                err_msg = "收件人(to)不能为空，请在 config.ini [mail_sender] 或代码参数中至少配置一项"
                self._log("ERROR", err_msg)
                return {
                    "status": False,
                    "msg": err_msg,
                    "data": {"config_path": self.config_path, "logs": self.logs},
                }

            # 2. 创建 Outlook 邮件对象并填充收发人及主题
            mail = self.outlook.CreateItem(0)
            mail.To = formatted_to
            mail.CC = formatted_cc
            mail.BCC = formatted_bcc
            mail.Subject = final_subject or ""

            # 3. 填充正文内容
            if final_is_html:
                mail.HTMLBody = rendered_body
            else:
                mail.Body = rendered_body

            # 4. 校验并挂载附件
            for att_path in attachment_list:
                abs_att = os.path.abspath(att_path)
                if os.path.exists(abs_att):
                    mail.Attachments.Add(abs_att)
                    self._log("INFO", f"已挂载附件: '{abs_att}'")
                else:
                    err_msg = f"附件路径不存在: {abs_att}"
                    self._log("ERROR", err_msg)
                    return {
                        "status": False,
                        "msg": err_msg,
                        "data": {"config_path": self.config_path, "logs": self.logs},
                    }

            # 5. 指定发件账户（优先精确匹配本地已配置账户，未匹配则尝试代发属性兜底）
            if final_sender:
                account_found = False
                target_smtp = str(final_sender).strip().lower()
                accounts = self.outlook.Session.Accounts
                for idx in range(1, accounts.Count + 1):
                    acc = accounts.Item(idx)
                    smtp = str(getattr(acc, "SmtpAddress", "")).strip().lower()
                    if smtp == target_smtp:
                        mail.SendUsingAccount = acc
                        account_found = True
                        break

                if not account_found:
                    mail.SentOnBehalfOfName = str(final_sender).strip()

            # 6. 生成草稿或直接发送
            if final_is_draft:
                mail.Save()
                target_drafts = self._get_target_drafts_folder(final_draft_mailbox)
                if target_drafts is not None:
                    mail = mail.Move(target_drafts)
                    action_msg = f"草稿已保存至目标邮箱 [{final_draft_mailbox}] 草稿箱"
                else:
                    action_msg = "草稿已保存至默认邮箱草稿箱"
            else:
                mail.Send()
                action_msg = "邮件已发送"

            self._log("INFO", action_msg)

            return {
                "status": True,
                "msg": action_msg,
                "data": {
                    "config_path": self.config_path,
                    "resolved_params": {
                        "sender_account": final_sender,
                        "to": formatted_to,
                        "cc": formatted_cc,
                        "bcc": formatted_bcc,
                        "subject": final_subject,
                        "body": rendered_body,
                        "attachments": attachment_list,
                        "is_html": final_is_html,
                        "is_draft": final_is_draft,
                        "draft_mailbox": final_draft_mailbox,
                    },
                    "param_sources": {
                        "sender_account": src_sender,
                        "to": src_to,
                        "cc": src_cc,
                        "bcc": src_bcc,
                        "subject": src_subject,
                        "body": src_body,
                        "attachments": src_att,
                        "is_html": src_html,
                        "is_draft": src_draft,
                        "draft_mailbox": src_draft_box,
                    },
                    "logs": self.logs,
                },
            }

        except Exception as e:
            err_detail = traceback.format_exc()
            err_msg = f"邮件处理异常: {str(e)}"
            self._log("ERROR", err_msg)
            return {
                "status": False,
                "msg": err_msg,
                "data": {
                    "config_path": self.config_path,
                    "logs": self.logs,
                    "traceback": err_detail,
                },
            }


def execute_send(params: dict) -> dict:
    """供 RPA 平台调用的标准快捷入口函数"""
    com_initialized = False
    try:
        if pythoncom is not None:
            try:
                pythoncom.CoInitialize()
                com_initialized = True
            except pythoncom.com_error as ce:
                if ce.hresult != MailSender._RPC_E_CHANGED_MODE:
                    raise

        sender = MailSender(
            config_path=params.get("config_path"),
            verbose=bool(params.get("verbose", True)),
        )
        return sender.send_email(
            to=params.get("to"),
            subject=params.get("subject"),
            body=params.get("body"),
            body_vars=params.get("body_vars"),
            cc=params.get("cc"),
            bcc=params.get("bcc"),
            attachments=params.get("attachments"),
            is_html=params.get("is_html"),
            sender_account=params.get("sender_account"),
            is_draft=params.get("is_draft"),
            draft_mailbox=params.get("draft_mailbox"),
        )
    except Exception as e:
        return {
            "status": False,
            "msg": f"邮件模块初始化异常: {str(e)}",
            "data": {"traceback": traceback.format_exc()},
        }
    finally:
        if com_initialized and pythoncom is not None:
            try:
                pythoncom.CoUninitialize()
            except Exception:
                pass
