# coding=utf-8
# 编译日期：2026-12-14 11:59:31
# 版权所有：www.i-search.com.cn
import ubpa.init_input as iinput
from ubpa.base_util import StdOutHook, ExceptionHandler
import ubpa.itools.rpa_time as rpa_time
import ubpa.ifile as ifile
import ubpa.itools.rpa_str as rpa_str
import ubpa.ioutlook as ioutlook
import ubpa.iautomation as iautomation
import ubpa.ibox as ibox
import ubpa.itrace as itrace
from ubpa.itools import rpa_import
magical_path=__file__
magical_module = rpa_import.import_magical(magical_path)
import ubpa.ics as ics
import ubpa.iwin as iwin
import ubpa.iimg as iimg
import ubpa.itools.rpa_process as rpa_process
import ubpa.iplatform as iplatform
import ubpa.ikeyboard as ikeyboard
import time
import pdb
from ubpa.ilog import ILog
import getopt
from sys import argv
import sys
import os
import datetime as is_datetime
import pandas
from ubpa.base_img import *

class Net_down:
     
    def __init__(self,**kwargs):
        self.__logger = ILog(__file__)
        self.path = set_img_res_path(__file__)
        self.robot_no = ''
        self.proc_no = ''
        self.job_no = ''
        self.input_arg = ''
        if('robot_no' in kwargs.keys()):
            self.robot_no = kwargs['robot_no']
        if('proc_no' in kwargs.keys()):
            self.proc_no = kwargs['proc_no']
        if('job_no' in kwargs.keys()):
            self.job_no = kwargs['job_no']
        ILog.JOB_NO, ILog.OLD_STDOUT = self.job_no, sys.stdout
        sys.stdout = StdOutHook(self.job_no, sys.stdout)
        ExceptionHandler.JOB_NO, ExceptionHandler.OLD_STDERR = self.job_no, sys.stderr
        sys.excepthook = ExceptionHandler.handle_exception
        if('input_arg' in kwargs.keys()):
            self.input_arg = kwargs['input_arg']
            if(len(self.input_arg) <= 0):
                self.input_arg = iinput.load_init(__file__)
            if self.input_arg is None:
                sys.exit(0)
        self.go_on_flag=True
        self.config_path=r"D:\RPA\Project\net_down-1.0.0.4\conf\Net_Down_config.ini"
        self.file_transfer_result=None
        self.err_message=None
        self.stop_mode=True
      
    def alarm_email(self,html_content=None):
        '''运行错误时发送错误报告到指定邮箱(默认只创建草稿，不发送)\n'''
        error_capture=""
        lv_config_path=None
        #设置变量
        self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:alarm_email,StepNodeTag:20261113103422050173,Title:设置变量,Note:')
        lv_config_path=self.config_path
        #截图
        self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:alarm_email,StepNodeTag:2026111310013255184,Title:截图,Note:')
        time.sleep(0.002)
        tvar_2026111310013255185=error_capture=iimg.capture_image_v2(cap_rect='all',in_img_name=r'error.png')
        #输出日志
        self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:alarm_email,StepNodeTag:20261117112045064168,Title:输出日志,Note:')
        rpa_str.iprints(tvar_2026111310013255185)
        #插入代码块#1-1-1-发送带截图的错误报告邮件
        self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:alarm_email,StepNodeTag:2026112711140907887,Title:插入代码块#1-1-1-发送带截图的错误报告邮件,Note:发送带截图的错误报告邮件')
        # 【节点功能】：按优先级（html_content -> 配置文件 [mail_sender] body -> 默认模板）组装正文，动态替换 {error_msg} 后发送/生成 Outlook 邮件
        # 【输出变量】：self.send_result（挂载返回字典，包含 status、msg 及实际生效参数来源与日志 data）
        import configparser
        import importlib
        import os
        
        # 1. 动态加载 email_sender.py 模块
        sdk = importlib.import_module("modules.email_sender")
        
        # 2. 解析配置文件路径、异常信息及可选报错截图路径
        default_ini = os.path.abspath(
            os.path.join(os.path.dirname(__file__), "..", "conf", "Net_Down_config.ini")
        )
        resolved_config_path = (
            (locals().get("lv_config_path") or "").strip()
            or (getattr(self, "config_path", "") or "").strip()
            or (default_ini if os.path.exists(default_ini) else None)
        )
        
        error_msg_text = str(
            getattr(self, "error_msg", None)
            or getattr(self, "err_message", None)
            or locals().get("e")
            or "未知异常"
        ).strip()
        
        raw_error_capture = locals().get("error_capture") or getattr(self, "error_capture", None)
        attachment_list = [raw_error_capture] if raw_error_capture and str(raw_error_capture).strip() else []
        
        # 3. 准备默认 HTML 正文模板（优先级最低：html_content 为空且配置文件 body 为空时生效）
        default_body_tpl = (
            "<p>RPA流程【日結上手報平倉】运行错误</p>"
            "<p>异常信息：{error_msg}</p>"
            "<p>请检查。</p>"
            "<p>当前流程未完整运行，请手动运行流程。</p>"
            "<br>"
            "<p>RPA Robot</p>"
        )
        
        # 4. 判断 html_content 是否非空（优先级 1 > 优先级 2 > 优先级 3）
        raw_html = html_content.strip() if isinstance(html_content, str) else ""
        has_custom_html = bool(raw_html)
        
        if has_custom_html:
            # 优先级 1：使用入参 html_content，并传 config_path=None 防止被配置文件 body 覆盖
            effective_config_path = None
            effective_body = raw_html.replace("{error_msg}", error_msg_text)
            body_priority_source = "arg:html_content"
        else:
            # 优先级 2 / 3：交给 config_path 决定，配置文件 body 为空时回退 default_body_tpl
            effective_config_path = resolved_config_path
            effective_body = default_body_tpl
            body_priority_source = "config_or_default_tpl"
        
        # 辅助读取 INI 基础配置（仅在 effective_config_path 置为 None 时用于复用收发件人等设置）
        ini_mail_cfg = {}
        if resolved_config_path and os.path.exists(resolved_config_path):
            parser = configparser.ConfigParser()
            parser.read(resolved_config_path, encoding="utf-8")
            if parser.has_section("mail_sender"):
                ini_mail_cfg = {k: v.strip() for k, v in parser.items("mail_sender")}
        
        def _pick_with_ini(ini_key: str, fallback):
            val = ini_mail_cfg.get(ini_key, "")
            if val == "":
                return fallback
            if val.lower() == "none":
                return None
            return val
        
        # 打印关键参数与正文优先级来源供核对
        print(
            f"[正文优先级] source={body_priority_source} | has_custom_html={has_custom_html} | "
            f"resolved_ini={resolved_config_path} | effective_config_path={effective_config_path} | "
            f"error_msg={error_msg_text} | attachments={attachment_list}"
        )
        
        # 5. 组装邮件参数
        email_params = {
            "config_path": effective_config_path,
            "to": _pick_with_ini("to", ["EB.DEMO@ebshk.com"]),
            "cc": _pick_with_ini("cc", "EB.DEMO@ebshk.com"),
            "bcc": _pick_with_ini("bcc", None),
            "subject": _pick_with_ini("subject", "RPA【日結上手報平倉需求】流程错误"),
            "body": effective_body,
            "body_vars": {
                "error_msg": error_msg_text,
            },
            "is_html": True,
            "attachments": attachment_list,
            "sender_account": _pick_with_ini("sender_account", "eb.demo@ebshk.com"),
            "is_draft": True,  # True：生成草稿供复核；False：直接发送
            "draft_mailbox": _pick_with_ini("draft_mailbox", None),
            "verbose": True,
        }
        
        # 6. 调用发送模块并将结果挂载至 self 供后续节点判断
        self.send_result = sdk.execute_send(email_params)
        
        # 7. 打印执行结果与实际生效的参数来源，便于运维排查
        print("邮件处理结果:", self.send_result)
        
        return error_capture
      
    def close_Access(self):
        '''关闭Access\n'''
        # IF分支
        self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:close_Access,StepNodeTag:202611191529491751564,Title:IF分支,Note:')
        if self.go_on_flag:
            # For列表循环
            self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:close_Access,StepNodeTag:202611191608195301874,Title:For列表循环,Note:')
            for item in range(1,2,1):
                # Try异常
                self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:close_Access,StepNodeTag:202611191608195301876,Title:Try异常,Note:')
                try:
                    # 序列
                    self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:close_Access,StepNodeTag:202611191608195301879,Title:序列,Note:')
                    #杀掉进程
                    self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:close_Access,StepNodeTag:20261113104836602213,Title:杀掉进程,Note:')
                    rpa_process.kill_process(name=r'MSACCESS.EXE')
                    # IF分支
                    self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:close_Access,StepNodeTag:202611191608195301878,Title:IF分支,Note:')
                    if True:
                        # Break中断
                        self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:close_Access,StepNodeTag:202611191608195301880,Title:Break中断,Note:')
                        break
                    else:
                        # 序列
                        self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:close_Access,StepNodeTag:202611191608195301881,Title:序列,Note:')
                        #等待时间
                        self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:close_Access,StepNodeTag:202611191608195301882,Title:等待时间,Note:')
                        rpa_time.time_sleep()
                except Exception as e:
                    pass
                finally:
                    pass
            else:
                #插入代码块#1-打印异常信息
                self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:close_Access,StepNodeTag:202611191608195301884,Title:插入代码块#1-打印异常信息,Note:打印异常信息')
                import traceback
                
                # 捕获当前上下文完整的报错堆栈信息（包含报错行号与详细原因）
                err_detail = traceback.format_exc()
                
                # 输出到设计器控制台/日志
                print("=" * 20 + " 捕获到异常 " + "=" * 20)
                print(err_detail)
                
                # 如果后续邮件节点需要引用该错误文本，可将 err_detail 赋值给流程上下文变量
                # Raise抛出异常
                self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:close_Access,StepNodeTag:202611191608195301877,Title:Raise抛出异常,Note:')
                raise Exception('关闭Access异常')
        else:
            pass
      
    def download_confi(self):
        '''下载配置文件\n'''
        #下载文件
        self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:download_confi,StepNodeTag:20261113102552459110,Title:下载文件,Note:')
        self.config_path=iplatform.download_file_v2(file_name="Net_Down_config.ini",up_type='user',save_path=os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'conf'),is_lasted=True,whether_overwrite=True,robot_no=self.robot_no,job_no=self.job_no,proc_no=self.proc_no)
        #插入代码块#1-读取配置文件参数
        self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:download_confi,StepNodeTag:20261119105115569197,Title:插入代码块#1-读取配置文件参数,Note:读取配置文件参数')
        # 【节点功能】：RPA 初始化子流程读取 conf/config.ini 中的目标配置参数（支持单个或批量提取）
        # 【输出变量】：self.config_result（完整返回字典）及 self.cfg（提取后的参数键值字典，供后续节点直接调用）
        import importlib
        
        # 1. 动态加载模块 (确保模块存放在项目的 modules 文件夹下)
        sdk = importlib.import_module("modules.config_reader")
        
        # 2. 准备执行参数
        # 说明：config_path 留空时会自动读取项目根目录下的 conf\config.ini
        task_params = {
            "target_keys": "*",  # 也支持传单个字符串，如 "adsr_path"；或传 "*" 读取全部参数
            "section": None,      # 可选：若不同节存在同名参数，可指定节名如 "flow_paths"
            "config_path": self.config_path,  # 可选：默认自动定位 conf\config.ini，也可传绝对路径
            "strict": True,       # 严格模式：若配置文件缺少上述任一参数则直接报错拦截
        }
        
        # 3. 执行模块并绑定结果到 self，实现跨节点变量共享
        self.config_result = sdk.start_task(task_params)
        
        # 4. 校验读取状态，失败时主动抛出异常中断初始化流程，避免后续流程带空参数运行
        if not self.config_result.get("status"):
            raise RuntimeError(f"RPA 初始化读取配置失败: {self.config_result.get('msg')}")
        
        # 5. 将提取出的参数字典挂载到 self.cfg，方便后续子流程直接通过 self.cfg["adsr_path"] 取值
        self.cfg = self.config_result["data"]["values"]
        
        # 6. 打印结果供调试日志捕获
        print("配置读取成功:", self.cfg)
        # print("当前 gen_dayend_email_f3_path 为:", self.cfg.get("gen_dayend_email_f3_path"))
      
    def error_report(self):
        '''错误截图报告\n'''
        error_capture=""
        #截图
        self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:error_report,StepNodeTag:2026111309515608749,Title:截图,Note:')
        time.sleep(0.002)
        error_capture=iimg.capture_image_v2(cap_rect='all',in_img_name=r'error.png')
        return error_capture
      
    def file_check(self):
        '''检测当日邮件附件是否已存在，如果存在就停止运行\n\n'''
        #插入代码块#1-1-读取配置文件参数
        self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:file_check,StepNodeTag:202611191517214441451,Title:插入代码块#1-1-读取配置文件参数,Note:读取配置文件参数')
        # 【节点功能】：RPA 初始化子流程读取 conf/config.ini 中的目标配置参数（支持单个或批量提取）
        # 【输出变量】：self.config_result（完整返回字典）及 self.cfg（提取后的参数键值字典，供后续节点直接调用）
        import importlib
        
        # 1. 动态加载模块 (确保模块存放在项目的 modules 文件夹下)
        sdk = importlib.import_module("modules.config_reader")
        
        # 2. 准备执行参数
        # 说明：config_path 留空时会自动读取项目根目录下的 conf\config.ini
        task_params = {
            "target_keys": "*",  # 也支持传单个字符串，如 "adsr_path"；或传 "*" 读取全部参数
            "section": None,      # 可选：若不同节存在同名参数，可指定节名如 "flow_paths"
            "config_path": None,  # 可选：默认自动定位 conf\config.ini，也可传绝对路径
            "strict": True,       # 严格模式：若配置文件缺少上述任一参数则直接报错拦截
        }
        
        # 3. 执行模块并绑定结果到 self，实现跨节点变量共享
        self.config_result = sdk.start_task(task_params)
        
        # 4. 校验读取状态，失败时主动抛出异常中断初始化流程，避免后续流程带空参数运行
        if not self.config_result.get("status"):
            raise RuntimeError(f"RPA 初始化读取配置失败: {self.config_result.get('msg')}")
        
        # 5. 将提取出的参数字典挂载到 self.cfg，方便后续子流程直接通过 self.cfg["adsr_path"] 取值
        self.cfg = self.config_result["data"]["values"]
        
        # 6. 打印结果供调试日志捕获
        print("配置读取成功:", self.cfg)
        # print("当前 gen_dayend_email_f3_path 为:", self.cfg.get("gen_dayend_email_f3_path"))
        #插入代码块#1-检测当日邮件文件是否存在
        self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:file_check,StepNodeTag:202611191515182271446,Title:插入代码块#1-检测当日邮件文件是否存在,Note:检测当日邮件文件是否存在')
        # 【节点功能】：从 self.cfg 读取主目录 dir_net_down 并拼接 data 目录，打印路径后校验当日（YYYYMMDD）文件夹内是否同时存在唯一的 .TXT 和 .csv 文件
        # 【输出变量】：self.net_down_check_result（包含 status 布尔状态、data.txt_path / data.csv_path 路径及 data.logs 运行日志）
        import importlib
        from pathlib import Path
        
        # 1. 动态加载模块 (确保模块存放在 modules 文件夹下)
        sdk = importlib.import_module("modules.net_down_file_checker")
        
        # 2. 从 self.cfg 读取主目录并拼接 data 根目录（增加非空校验）
        cfg = getattr(self, "cfg", {}) or {}
        raw_dir_net_down = (cfg.get("dir_net_down") or "").strip()
        
        if not raw_dir_net_down:
            raise ValueError("缺少主目录配置：请检查 config.ini [paths] 下的 dir_net_down 是否已正确配置")
        
        base_check_dir = str(Path(raw_dir_net_down) / "data")
        
        # 打印路径供核对
        print(
            f"[路径核对] dir_net_down={raw_dir_net_down} | "
            f"base_dir={base_check_dir}"
        )
        
        # 3. 准备执行参数
        task_params = {
            "base_dir": base_check_dir,
            "strict_single": True,
            "verbose": True,
        }
        
        # 4. 执行模块并绑定结果到 self，实现跨节点变量共享
        self.net_down_check_result = sdk.start_task(task_params)
        
        # 5. 提取布尔标志与文件路径（供后续条件分支节点直接使用）
        data = self.net_down_check_result.get("data") or {}
        run_logs = data.get("logs", [])
        self.is_files_ready = bool(self.net_down_check_result.get("status"))
        
        if self.is_files_ready:
            self.txt_file_path = data.get("txt_path", "")
            self.csv_file_path = data.get("csv_path", "")
            print(f"校验通过 | TXT: {self.txt_file_path} | CSV: {self.csv_file_path}")
        else:
            self.txt_file_path = ""
            self.csv_file_path = ""
            print(f"校验未通过 | 原因: {self.net_down_check_result.get('msg')}")
            if run_logs:
                print("中断前运行日志:\n" + "\n".join(run_logs))
        
        print(self.is_files_ready)
        
        # IF分支
        self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:file_check,StepNodeTag:202611191524073591478,Title:IF分支,Note:')
        if self.is_files_ready:
            #设置变量
            self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:file_check,StepNodeTag:202611191524404031492,Title:设置变量,Note:不继续')
            self.go_on_flag=False
            #插入代码块#2-定时消息框
            self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:file_check,StepNodeTag:2026112414421720247,Title:插入代码块#2-定时消息框,Note:定时消息框')
            # 【节点功能】：调用独立子进程定时消息框，通过 mode 参数自由切换“需求1（同步等5秒）”与“需求2（异步不阻塞）”
            # 【输出变量】：self.msgbox_result（挂载弹窗执行结果、运行模式与触发动作，供后续节点调用）
            import importlib
            
            # 1. 动态加载定时消息框模块（确保已覆盖更新至 modules/timed_msgbox.py）
            sdk = importlib.import_module("modules.timed_msgbox")
            importlib.reload(sdk)  # 调试更新模块后强制重载，防止 RPA 宿主缓存旧版模块代码
            
            # 2. 组装弹窗参数
            #    - 需求 1（弹出 5 秒关闭后，流程继续）：设置 "mode": "sync"
            #    - 需求 2（弹出后流程立刻继续，窗口 5 秒后自行关闭）：设置 "mode": "async"
            task_params = {
                "title": "RPA 流程提示",
                "message": f"今日流程已运行。\n已存在邮件附件文件路径如下：\n{self.csv_file_path}\n{self.txt_file_path}",
                "timeout": 30,
                "mode": "async",          # 阻塞填 "sync"；非阻塞填 "async"
                "msg_type": "info",      # 可选: "info" | "warning" | "error"
                "engine": "auto",        # 自动优先独立进程 tkinter，异常自动降级 win32 / winforms
                "topmost": True,         # 强制置顶
                "show_cancel": False,    # 如需在同步模式下允许人工点击“取消”中止流程，改为 True
                "silent_mode": False,    # 无人值守部署时设为 True 即可一键静默跳过
            }
            
            # 3. 执行模块并绑定结果至 self
            self.msgbox_result = sdk.start_task(task_params)
            
            # 4. 打印执行日志（重点关注 launch_mode / engine_used / elapsed_seconds）
            print("定时消息框执行结果:", self.msgbox_result)
            
            #等待时间
            self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:file_check,StepNodeTag:2026112414592112486,Title:等待时间,Note:')
            rpa_time.time_sleep()
            #子流程
            self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:file_check,StepNodeTag:2026112414591344981,Title:子流程,Note:发送运行错误报告')
            tvar2026112414591344981_1=self.alarm_email(html_content="""
            <p>RPA流程【日結上手報平倉】运行错误</p>
            <p>今日RPA流程【日結上手報平倉】已运行，因此不再重复运行。</p>
            <br>
            <p>RPA Robot</p>
            """)
        else:
            pass
      
    def file_clean(self):
        # IF分支
        self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:file_clean,StepNodeTag:202611191528391661499,Title:IF分支,Note:')
        if self.go_on_flag:
            #插入代码块#1-1-
            self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:file_clean,StepNodeTag:202611261408299511222,Title:插入代码块#1-1-,Note:')
            # 【节点功能】：从 self.cfg 读取主目录 dir_dayend，打印路径并扫描清理当前层级（不包含子文件夹）下所有 .xls 文件，输出清理日志
            # 【输出变量】：self.file_clean_result（挂载返回结果，后续节点可读取 data.deleted_paths、data.deleted_count 及 data.logs）
            import importlib
            from pathlib import Path
            
            # 1. 动态加载模块 (确保模块存放在 modules/file_cleaner.py)
            sdk = importlib.import_module("modules.file_cleaner")
            
            # 2. 从 self.cfg 读取主文件夹路径（增加非空校验）
            cfg = getattr(self, "cfg", {}) or {}
            raw_dir_dayend = (cfg.get("dir_dayend") or "").strip()
            
            if not raw_dir_dayend:
                raise ValueError("缺少主目录配置：请检查 config.ini [paths] 下的 dir_dayend 是否已正确配置")
            
            target_dir = str(Path(raw_dir_dayend))
            
            # 打印路径供核对
            print(
                f"[路径核对] dir_dayend={raw_dir_dayend} | "
                f"target_dir={target_dir}"
            )
            
            # 3. 准备执行参数（删除 dir_dayend 当前层级下所有 .xls 文件，自动跳过子文件夹）
            task_params = {
                "target_dir": target_dir,
                "extensions": ".xls",         # 精准匹配后缀 .xls（不误删 .xlsx；支持传入列表如 [".xls", ".tmp"]）
                "ignore_case": True,          # True 时同时匹配 .xls 和 .XLS
                "allow_empty": True,          # True 时目录下无 .xls 文件也视为正常完成，不报错
                "on_locked": "error",         # "error": 文件被打开占用时报错中断；"skip": 记录警告并跳过
                "dry_run": False,             # True 时仅预览将删除的文件列表，不执行实际删除
                "verbose": True,              # True 时实时打印运行日志到 RPA 节点控制台
            }
            
            # 4. 执行模块并绑定结果到 self，实现跨节点变量共享
            self.file_clean_result = sdk.start_task(task_params)
            
            # 5. 打印执行结果与日志
            data = self.file_clean_result.get("data") or {}
            run_logs = data.get("logs", [])
            if self.file_clean_result.get("status"):
                deleted_count = data.get("deleted_count", 0)
                deleted_files = data.get("deleted_paths", [])
                print(f"清理成功，共删除 {deleted_count} 个文件:", deleted_files)
            else:
                print("清理失败原因:", self.file_clean_result.get("msg"))
                print("中断前运行日志:\n" + "\n".join(run_logs))
            
        else:
            pass
      
    def file_move(self):
        '''将interface文件夹的文件移动至Net_Down_Report的同级目录\n'''
        # For列表循环
        self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:file_move,StepNodeTag:20261125110833390652,Title:For列表循环,Note:')
        for item in range(1,5,1):
            # Try异常
            self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:file_move,StepNodeTag:20261125110833390654,Title:Try异常,Note:')
            try:
                # 序列
                self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:file_move,StepNodeTag:20261125110833390657,Title:序列,Note:')
                # IF分支
                self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:file_move,StepNodeTag:202611191529101021532,Title:IF分支,Note:')
                if self.go_on_flag:
                    #插入代码块#2-检索并移动目标文件
                    self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:file_move,StepNodeTag:202611251554201991550,Title:插入代码块#2-检索并移动目标文件,Note:检索并移动目标文件')
                    # 【节点功能】：从 self.cfg 读取主目录并拼接文件路径，通过 file_transfer 模块混合检索文件并批量剪切至目标目录，打印全部路径与运行日志
                    # 【输出变量】：self.file_transfer_result（挂载返回结果，后续节点可读取 data.target_paths 获取新路径列表、data.logs 获取运行日志）
                    import importlib
                    from pathlib import Path
                    
                    # 1. 动态加载模块 (确保模块存放在 modules 文件夹下)
                    sdk = importlib.import_module("modules.file_transfer")
                    
                    # 2. 从 self.cfg 读取主文件夹路径并拼接具体路径（增加非空校验）
                    cfg = getattr(self, "cfg", {}) or {}
                    raw_dir_dayend = (cfg.get("dir_dayend") or "").strip()
                    raw_dir_net_down = (cfg.get("dir_net_down") or "").strip()
                    
                    if not raw_dir_dayend or not raw_dir_net_down:
                        raise ValueError("缺少主目录配置：请检查 config.ini [paths] 下的 dir_dayend 与 dir_net_down 是否已正确配置")
                    
                    dir_dayend = Path(raw_dir_dayend)
                    dir_net_down = Path(raw_dir_net_down)
                    
                    # 拼接本次任务所需的全部路径
                    exact_source_file = str(dir_dayend / "interface" / "client_open_global_position.csv")
                    regex_search_dir = str(dir_dayend / "interface")
                    target_dir = str(dir_net_down)
                    
                    # 打印拼接后的全部路径供核对
                    print(
                        f"[路径核对] dir_dayend={dir_dayend} | "
                        f"dir_net_down={dir_net_down} | "
                        f"exact_source_file={exact_source_file} | "
                        f"regex_search_dir={regex_search_dir} | "
                        f"target_dir={target_dir}"
                    )
                    
                    # 3. 准备执行参数（source_paths 支持精确路径字符串与正则匹配字典混合传入）
                    task_params = {
                        "source_paths": [
                            # 方式一：精确绝对路径（文件 A）
                            exact_source_file,
                            # 方式二：文件名正则匹配 - 严格限制只能匹配 1 个文件（文件 B）
                            {
                                "search_dir": regex_search_dir,
                                "pattern": r"^SP_TRADE_\d{8}_0600\.TXT$",
                                "allow_multiple": False,  # 若匹配到 >1 个文件则直接报错拦截
                            },
                        ],
                        "target_dir": target_dir,
                        "mode": "move",                 # "copy": 复制；"move" 或 "cut": 剪切
                        "allow_multiple": False,        # 全局默认：正则规则未单独指定 allow_multiple 时生效
                        "conflict_policy": "overwrite", # "overwrite": 覆盖；"rename": 自动重命名；"error": 重名报错
                        "auto_create_dir": True,        # 目标文件夹不存在时自动创建
                        "verbose": True,                # True 时实时打印运行日志到 RPA 节点控制台
                    }
                    
                    # 4. 执行模块并绑定结果到 self，实现跨节点变量共享
                    self.file_transfer_result = sdk.start_task(task_params)
                    
                    # 5. 打印执行结果与完整运行日志
                    run_logs = self.file_transfer_result.get("data", {}).get("logs", [])
                    if self.file_transfer_result.get("status"):
                        moved_file_list = self.file_transfer_result["data"]["target_paths"]
                        print("转移后的目标文件路径列表:", moved_file_list)
                        print("完整运行日志:\n" + "\n".join(run_logs))
                    else:
                        print("执行失败原因:", self.file_transfer_result.get("msg"))
                        print("中断前运行日志:\n" + "\n".join(run_logs))
                    
                else:
                    pass
                # IF分支
                self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:file_move,StepNodeTag:20261125110833390656,Title:IF分支,Note:')
                if True:
                    # Break中断
                    self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:file_move,StepNodeTag:20261125110833390658,Title:Break中断,Note:')
                    break
                else:
                    # 序列
                    self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:file_move,StepNodeTag:20261125110833390659,Title:序列,Note:')
                    #等待时间
                    self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:file_move,StepNodeTag:20261125110833390660,Title:等待时间,Note:')
                    rpa_time.time_sleep()
            except Exception as e:
                pass
            finally:
                pass
        else:
            #插入代码块#1-1-打印异常信息
            self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:file_move,StepNodeTag:20261125110833390662,Title:插入代码块#1-1-打印异常信息,Note:打印异常信息')
            import traceback
            
            # 捕获当前上下文完整的报错堆栈信息（包含报错行号与详细原因）
            err_detail = traceback.format_exc()
            
            # 输出到设计器控制台/日志
            print("=" * 20 + " 捕获到异常 " + "=" * 20)
            print(err_detail)
            
            # 如果后续邮件节点需要引用该错误文本，可将 err_detail 赋值给流程上下文变量
            # Raise抛出异常
            self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:file_move,StepNodeTag:20261125110833390655,Title:Raise抛出异常,Note:')
            raise Exception('邮件附件移动异常')
      
    def get_email_save_file(self):
        '''获取每日邮件、储存、记录日志\n'''
        # IF分支
        self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:get_email_save_file,StepNodeTag:202611191528582151515,Title:IF分支,Note:')
        if self.go_on_flag:
            # For列表循环
            self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:get_email_save_file,StepNodeTag:20261119113507483688,Title:For列表循环,Note:')
            for item in range(1,6,1):
                # Try异常
                self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:get_email_save_file,StepNodeTag:20261119113507483690,Title:Try异常,Note:')
                try:
                    # 序列
                    self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:get_email_save_file,StepNodeTag:20261119113507483693,Title:序列,Note:')
                    #输出日志
                    self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:get_email_save_file,StepNodeTag:202611251622063631557,Title:输出日志,Note:')
                    rpa_str.iprints(self.config_path)
                    #插入代码块#2-收取当日目标邮件
                    self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:get_email_save_file,StepNodeTag:202611251625500571575,Title:插入代码块#2-收取当日目标邮件,Note:收取当日目标邮件')
                    # 【节点功能】：传入配置文件名及主目录拼接路径调用日结邮件收取模块，下载目标 CSV 与 TXT 附件并打印路径供核对
                    # 【输出变量】：self.receive_result（包含 status 执行成功布尔值、msg 说明及 data 明细字典）
                    import importlib
                    from pathlib import Path
                    
                    # 1. 动态加载放置在 codes/modules 文件夹下的 email_receiver.py 模块
                    sdk = importlib.import_module("modules.email_receiver")
                    
                    # 2. 从 self.cfg 读取主目录并拼接附件落盘与 .msg 备份路径（增加非空校验）
                    cfg = getattr(self, "cfg", {}) or {}
                    raw_dir_dayend = (cfg.get("dir_dayend") or "").strip()
                    
                    if not raw_dir_dayend:
                        raise ValueError("缺少主目录配置：请检查 config.ini [paths] 下的 dir_dayend 是否已正确配置")
                    
                    dir_dayend = Path(raw_dir_dayend)
                    interface_dir = str(dir_dayend / "interface")
                    msg_backup_dir = str(dir_dayend / "msg_backup")
                    
                    # 3. 组装入参：若流程中存在 config_name 变量则传入（例如 "config_uat.ini"），未传则默认 "config.ini"
                    resolved_config_name = getattr(self, "config_name", globals().get("config_name", "config.ini"))
                    resolved_config_path = getattr(self, "config_path", globals().get("config_path"))
                    
                    print(
                        f"[路径核对] dir_dayend={dir_dayend} | "
                        f"interface_dir={interface_dir} | "
                        f"msg_backup_dir={msg_backup_dir} | "
                        f"config_name={resolved_config_name} | "
                        f"config_path={resolved_config_path}"
                    )
                    
                    task_params = {
                        "config_name": resolved_config_name,
                        "config_path": resolved_config_path,
                        "interface_dir": interface_dir,
                        "msg_backup_dir": msg_backup_dir,
                    }
                    
                    # 4. 执行模块并绑定结果到 self，实现跨节点变量共享
                    self.receive_result = sdk.start_task(task_params)
                    
                    # 5. 打印结果与实际落盘路径供调试日志捕获
                    print("收取结果:", self.receive_result)
                    
                    # IF分支
                    self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:get_email_save_file,StepNodeTag:20261119113507483692,Title:IF分支,Note:')
                    if self.receive_result["status"]:
                        # Break中断
                        self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:get_email_save_file,StepNodeTag:20261119113507483694,Title:Break中断,Note:')
                        break
                    else:
                        # 序列
                        self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:get_email_save_file,StepNodeTag:20261119113507483695,Title:序列,Note:')
                        #插入代码块#1-1-等待悬浮窗
                        self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:get_email_save_file,StepNodeTag:2026112709455226183,Title:插入代码块#1-1-等待悬浮窗,Note:等待悬浮窗')
                        # 【节点功能】：在屏幕右下角弹出 30 秒半透明动态倒计时悬浮窗（支持阻塞等待或后台异步提示）
                        # 【输出变量】：self.toast_result（挂载浮窗执行状态与实际耗时明细供后续节点判断）
                        import importlib
                        
                        # 1. 动态加载自定义模块 (确保 floating_toast.py 存放在项目 modules 目录下)
                        sdk = importlib.import_module("modules.floating_toast")
                        
                        # 2. 组装悬浮窗参数（支持 {remaining}、{remaining_mmss}、{elapsed} 动态变量）
                        toast_params = {
                            "title": "RPA 流程运行提示",
                            "content": "当前未接收全部目标邮件，等待中......请勿操作鼠标或键盘。",
                        #     "content": "当前未接收全部目标邮件，等待中......请勿操作鼠标或键盘。\n剩余等待时间：{remaining} 秒（{remaining_mmss}）",
                            "duration": 30,             # 持续时间：30 秒
                            "mode": "countdown",        # 动态时间模式："countdown"(倒计时) / "countup"(正计时) / "static"(静态)
                            "blocking": True,           # True=同步阻塞等待30秒结束再执行下一节点；False=后台悬浮不阻塞流程
                            "alpha": 0.88,              # 窗口不透明度（0.2 ~ 1.0）
                            "theme": "dark",            # 配色主题："dark"(深色) / "light"(浅色) / "warning"(橙红警示)
                            "closable": False,           # 是否允许人工点击右上角 "×" 提前跳过
                            "show_progress": True       # 底部显示动态递减进度条
                        }
                        
                        # 3. 执行模块并将结果绑定至 self，实现跨节点变量共享
                        self.toast_result = sdk.start_task(toast_params)
                        
                        # 4. 打印执行日志并校验状态
                        print("悬浮窗执行结果:", self.toast_result)
                        if not self.toast_result.get("status"):
                            raise RuntimeError(f"悬浮窗提示异常: {self.toast_result.get('msg')}")
                except Exception as e:
                    pass
                finally:
                    pass
            else:
                #插入代码块#1-2-打印异常信息
                self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:get_email_save_file,StepNodeTag:20261119113507483698,Title:插入代码块#1-2-打印异常信息,Note:打印异常信息')
                import traceback
                
                # 捕获当前上下文完整的报错堆栈信息（包含报错行号与详细原因）
                err_detail = traceback.format_exc()
                
                # 输出到设计器控制台/日志
                print("=" * 20 + " 捕获到异常 " + "=" * 20)
                print(err_detail)
                
                # 如果后续邮件节点需要引用该错误文本，可将 err_detail 赋值给流程上下文变量
                # Raise抛出异常
                self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:get_email_save_file,StepNodeTag:20261119113507483691,Title:Raise抛出异常,Note:')
                raise Exception('邮件获取及保存异常')
        else:
            pass
      
    def get_param(self):
        '''获取配置文件参数后赋值\n'''
        lv_1=None
        #设置变量
        self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:get_param,StepNodeTag:20261119110931163236,Title:设置变量,Note:')
        lv_1=self.cfg.get("dayend_workspace_target_dir")
        #输出日志
        self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:get_param,StepNodeTag:20261119110939349239,Title:输出日志,Note:')
        rpa_str.iprints(lv_1)
      
    def history_demo(self):
        lv_mail_path=None
        lv_mail_path_list=None
        lv_report_list=[]
        # Try异常
        self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:history_demo,StepNodeTag:20260313152410296107,Title:Try异常,Note:')
        try:
            pass
        except Exception as e:
            #发送Outlook邮件
            self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:history_demo,StepNodeTag:20260313152410296108,Title:发送Outlook邮件,Note:')
            ioutlook.send_outlook(receiver='EB.DEMO@ebshk.com',sender='EB.DEMO@ebshk.com',subject='US Closing Price upload error')
        finally:
            pass
        #插入代码块#1-
        self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:history_demo,StepNodeTag:20260313152410296104,Title:插入代码块#1-,Note:')
        import os
        import datetime
         
        today_str = datetime.datetime.now().strftime("%Y-%m-%d")
        lv_mail_path = r"D:\temp\rpa1\Net Down Report"
        lv_reports_path = r'D:\temp\rpa1\Net Down Report\Reports'
        lv_bak_path = r"D:\temp\rpa1\Net Down Report\bak"
        lv_bak_path = os.path.join(lv_bak_path , today_str)
        if not os.path.exists(lv_bak_path):
            os.makedirs(lv_bak_path)
            print(f"已创建文件夹：{lv_bak_path}")
        else:
            print(f"文件夹已存在：{lv_bak_path}")
        #接收Outlook邮件
        self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:history_demo,StepNodeTag:20260313152410296102,Title:接收Outlook邮件,Note:')
        lv_mail_path_list=ioutlook.recv_outlook(mail_account='eb.demo@ebshk.com',mail_inbox='收件匣',subject_filter='Oversea Netdown Source File',mark_as_read=False,only_unread=True,attachment_path=lv_mail_path)
        #插入代码块#2-
        self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:history_demo,StepNodeTag:20260313152410296106,Title:插入代码块#2-,Note:')
        import os
        
        for filename in os.listdir(lv_mail_path):
            # 匹配第一个文件：完整匹配 client_open_global_position.csv
            filename = os.path.basename(filename)
            if filename == "client_open_global_position.csv":
                lv_file1_name = filename
            # 匹配第二个文件：前缀为 SP_TRADE 的 .TXT 文件
            elif filename.startswith("SP_TRADE") and filename.endswith(".TXT"):
                lv_file2_name = filename
         
        # 输出结果
        print("file1:", lv_file1_name)
        print("file2:", lv_file2_name)
        
        # IF分支
        self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:history_demo,StepNodeTag:20260313154258980153,Title:IF分支,Note:')
        if lv_file1_name!="" and lv_file2_name!="":
            #消息框
            self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:history_demo,StepNodeTag:20260317150439573530,Title:消息框,Note:')
            ibox.msgs_box('邮件下载成功请确认',title=r'邮件下载提示',timeout=0)
            #文件
            self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:history_demo,StepNodeTag:20260313154450642156,Title:文件,Note:')
            ics.run_shellexecute(path='D:/temp/rpa1/Net Down Report/Net_Down_Report.accdb',selected=0)
            # Try异常
            self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:history_demo,StepNodeTag:20260317102812015179,Title:Try异常,Note:')
            try:
                #鼠标点击
                self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:history_demo,StepNodeTag:20260317102634812176,Title:鼠标点击,Note:')
                selectorJson={"selector":[{"ControlClass":"NetUISimpleButton","ControlName":"Enable Content","ControlType":"Button","ControlTypeID":"0xC350","Index":"1"},{"ControlClass":"NetUIElement","ControlName":"Security Warning","ControlType":"Group","ControlTypeID":"0xC36A","Index":"1"},{"ControlClass":"NetUInetpane","ControlName":"Message Bars","ControlType":"Custom Control","ControlTypeID":"0xC369","Index":"1"},{"ControlClass":"NetUIHWNDElement","ControlName":"","ControlType":"Pane","ControlTypeID":"0xC371","Index":"1"},{"ControlClass":"NUIPane","ControlName":"","ControlType":"pane","ControlTypeID":"0xC371","Index":"1"},{"ControlClass":"MsoWorkPane","ControlName":" ","ControlType":"pane","ControlTypeID":"0xC371","Index":"1"},{"ControlClass":"MsoCommandBar","ControlName":"","ControlType":"tool bar","ControlTypeID":"0xC365","Index":"1"},{"ControlClass":"MsoCommandBarDock","ControlName":"MsoDockTop","ControlType":"pane","ControlTypeID":"0xC371","Index":"1"}]}
                iautomation.do_click(waitfor=5,run_mode='unctrl',button='left',curson='center',dpi=True,win_name=r'Net Down Report System',win_class=r'OMain',selector=selectorJson)
            except Exception as e:
                pass
            finally:
                pass
            #鼠标点击
            self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:history_demo,StepNodeTag:20260317102559852172,Title:鼠标点击,Note:')
            selectorJson={"selector":[{"ControlClass":"","ControlName":"Detail Section, Import Interface File","ControlType":"button","ControlTypeID":"0xC350","Index":"1"},{"ControlClass":"OFormPopup","ControlName":"Net Down Report System","ControlType":"window","ControlTypeID":"0xC370","Index":"1"}]}
            iautomation.do_click(waitfor=5,run_mode='unctrl',button='left',curson='center',dpi=True,win_name=r'Net Down Report System',win_class=r'OMain',selector=selectorJson)
            # Try异常
            self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:history_demo,StepNodeTag:20260317113111733320,Title:Try异常,Note:')
            try:
                #鼠标点击
                self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:history_demo,StepNodeTag:20260317113116383322,Title:鼠标点击,Note:')
                selectorJson={"selector":[{"ControlClass":"Button","ControlName":"OK","ControlType":"button","ControlTypeID":"0xC350","Index":"1"},{"ControlClass":"#32770","ControlName":"Microsoft Access","ControlType":"dialog","ControlTypeID":"0xC370","Index":"1"}]}
                iautomation.do_click(waitfor=5,run_mode='unctrl',button='left',curson='center',dpi=True,win_name=r'Net Down Report System',win_class=r'OMain',selector=selectorJson)
            except Exception as e:
                pass
            finally:
                pass
            #鼠标点击
            self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:history_demo,StepNodeTag:20260317113135076324,Title:鼠标点击,Note:')
            selectorJson={"selector":[{"ControlClass":"","ControlName":"Export Report","ControlType":"button","ControlTypeID":"0xC350","Index":"2"},{"ControlClass":"OFormPopup","ControlName":"Net Down Report System","ControlType":"window","ControlTypeID":"0xC370","Index":"1"}]}
            iautomation.do_click(waitfor=5,run_mode='unctrl',button='left',curson='center',dpi=True,win_name=r'Net Down Report System',win_class=r'OMain',selector=selectorJson)
            #插入代码块#3-移动下载的report文件到指定目录
            self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:history_demo,StepNodeTag:20260317103119297185,Title:插入代码块#3-移动下载的report文件到指定目录,Note:移动下载的report文件到指定目录')
            import shutil
            
            for filename in os.listdir(lv_reports_path):
                # 匹配第一个文件：判断是否下载的文件，是移动到D:\Dayend_Workspace
                print(filename)
                if filename.startswith(("MA","ML","PP","RJO")) and (filename.endswith(".xlsx") or filename.endswith(".xls")):
                    shutil.move(os.path.join(lv_reports_path , filename),r'D:\Dayend_Workspace')
                    lv_report_list.append(os.path.join(r'D:\Dayend_Workspace' , filename))
            print(lv_report_list)
            #处理老格式Excel
            self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:history_demo,StepNodeTag:20260317115759775416,Title:处理老格式Excel,Note:组件功能: 检查输入的文件列表，筛选以\'MA\'开头的文件，对符合条件的文件应用筛选功能并标红，直接保存到原文件。\n实现组件步骤:\n1. 检查输入的文件列表是否有效。\n2. 遍历文件列表，找到以\'MA\'开头的文件。\n3. 打开Excel文件，定位到\'Add_Offset\'列。\n4. 筛选\'Add_Offset\'列不为\'0\'的数据，并标红。\n5. 保存修改到原文件并返回文件路径列表。')
            tvar_20260317115759775417=magical_module.Magic_jaLCTP.process_old_xls_files_inplace(file_list=lv_report_list)
            #输出日志
            self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:history_demo,StepNodeTag:20260317110403556260,Title:输出日志,Note:')
            rpa_str.iprints()
            #插入代码块#5-
            self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:history_demo,StepNodeTag:20260317145954837521,Title:插入代码块#5-,Note:')
            file_path = r'D:\Dayend_Workspace'
            os.startfile(file_path)
            #消息框
            self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:history_demo,StepNodeTag:20260317145253907516,Title:消息框,Note:')
            ibox.msgs_box('数据已处理请检查后确认是否继续',title=r'运行提示',timeout=0)
            #子流程
            self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:history_demo,StepNodeTag:20260317115936265422,Title:子流程,Note:')
            self.sendmail()
            time.sleep(5)
        else:
            pass
      
    def import_export(self):
        '''开启Access\nImport和Export\n'''
        import_info=None
        go_on_flag1=None
        err_detail=None
        # IF分支
        self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:import_export,StepNodeTag:202611191529308311546,Title:IF分支,Note:')
        if self.go_on_flag:
            # For列表循环
            self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:import_export,StepNodeTag:202611251404380871077,Title:For列表循环,Note:')
            for item in range(1,2,1):
                # Try异常
                self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:import_export,StepNodeTag:202611251404380871079,Title:Try异常,Note:')
                try:
                    # 序列
                    self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:import_export,StepNodeTag:202611251404380871082,Title:序列,Note:')
                    #插入代码块#2-1-打开accdb文件
                    self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:import_export,StepNodeTag:20261126132252998804,Title:插入代码块#2-1-打开accdb文件,Note:打开accdb文件')
                    # 【节点功能】：从 self.cfg 读取 .accdb 文件路径（未配置时按主目录拼接兜底），打印路径并调用 accdb_opener 打开，失败时抛出异常中断当前流程
                    # 【输出变量】：self.accdb_open_result（挂载打开结果字典供后续节点读取）
                    import importlib
                    from pathlib import Path
                    
                    # 1. 动态加载模块 (确保模块存放在 modules 文件夹下)
                    sdk = importlib.import_module("modules.accdb_opener")
                    
                    # 2. 从 self.cfg 读取 .accdb 文件路径（优先读取保留项，留空时自动由 dir_net_down 拼接兜底）
                    cfg = getattr(self, "cfg", {}) or {}
                    raw_accdb_path = (cfg.get("net_down_report_accdb_path") or "").strip()
                    raw_dir_net_down = (cfg.get("dir_net_down") or "").strip()
                    
                    if raw_accdb_path:
                        accdb_file_path = str(Path(raw_accdb_path))
                        path_source = "config.ini[net_down_report_accdb_path]"
                    elif raw_dir_net_down:
                        accdb_file_path = str(Path(raw_dir_net_down) / "Net_Down_Report.accdb")
                        path_source = "dir_net_down拼接兜底"
                    else:
                        raise ValueError(
                            "缺少 .accdb 路径配置：请检查 config.ini [paths] 下的 net_down_report_accdb_path 或 dir_net_down"
                        )
                    
                    # 打印路径供核对
                    print(
                        f"[路径核对] 来源={path_source} | "
                        f"dir_net_down={raw_dir_net_down or '(空)'} | "
                        f"accdb_file_path={accdb_file_path}"
                    )
                    
                    # 3. 准备执行参数
                    task_params = {
                        "file_path": accdb_file_path,
                        "wait_seconds": 5,
                        "check_suffix": True,
                        "verbose": True,
                    }
                    
                    # 4. 执行模块并绑定结果到 self，实现跨节点变量共享
                    self.accdb_open_result = sdk.start_task(task_params)
                    
                    # 5. 打印结果供调试日志捕获，打不开时抛出异常
                    print("执行结果:", self.accdb_open_result)
                    if not self.accdb_open_result.get("status"):
                        raise RuntimeError(self.accdb_open_result.get("msg") or "打开 .accdb 文件失败")
                    
                    #鼠标点击
                    self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:import_export,StepNodeTag:20261112172642295896,Title:鼠标点击,Note:Import Interface File')
                    selectorJson={"selector":[{"ControlClass":"","ControlName":"Detail 區段, Import Interface File","ControlType":"按鈕","ControlTypeID":"0xC350","Index":"1"},{"ControlClass":"OFormPopup","ControlName":"Net Down Report System","ControlType":"視窗","ControlTypeID":"0xC370","Index":"1"}]}
                    iautomation.do_click(waitfor=5,run_mode='unctrl',button='left',curson='center',dpi=True,win_name=r'Net Down Report System',win_class=r'OMain',selector=selectorJson)
                    #获取文本
                    self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:import_export,StepNodeTag:20261112172730329898,Title:获取文本,Note:获取点击import后的弹窗内容')
                    selectorJson={"selector":[{"ControlClass":"Static","ControlName":"No Open Position File is found, process exits!!","ControlType":"文字","ControlTypeID":"0xC364","Index":"1"},{"ControlClass":"#32770","ControlName":"Microsoft Access","ControlType":"對話","ControlTypeID":"0xC370","Index":"1"}]}
                    import_info=iautomation.get_text(waitfor=5,win_name=r'Net Down Report System',win_class=r'OMain',selector=selectorJson,return_field='name',handling_mode=[])
                    # IF分支
                    self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:import_export,StepNodeTag:20261112173010088904,Title:IF分支,Note:判断是否成功')
                    if 'Interface files are  imported successfully' in import_info:
                        #鼠标点击
                        self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:import_export,StepNodeTag:20261113130916606252,Title:鼠标点击,Note:')
                        selectorJson={"selector":[{"ControlClass":"Button","ControlName":"確定","ControlType":"按鈕","ControlTypeID":"0xC350","Index":"1"},{"ControlClass":"#32770","ControlName":"Microsoft Access","ControlType":"對話","ControlTypeID":"0xC370","Index":"1"}]}
                        iautomation.do_click(waitfor=5,run_mode='unctrl',button='left',curson='center',dpi=True,win_name=r'Net Down Report System',win_class=r'OMain',selector=selectorJson)
                        #鼠标点击
                        self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:import_export,StepNodeTag:20261112174519672909,Title:鼠标点击,Note:')
                        selectorJson={"selector":[{"ControlClass":"","ControlName":"Export Report","ControlType":"按鈕","ControlTypeID":"0xC350","Index":"2"},{"ControlClass":"OFormPopup","ControlName":"Net Down Report System","ControlType":"視窗","ControlTypeID":"0xC370","Index":"1"}]}
                        iautomation.do_click(waitfor=5,run_mode='unctrl',button='left',curson='center',dpi=True,win_name=r'Net Down Report System',win_class=r'OMain',selector=selectorJson)
                        #等待时间
                        self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:import_export,StepNodeTag:20261119112529867501,Title:等待时间,Note:')
                        rpa_time.time_sleep(wait_time=2)
                        #插入代码块#3-1-1-将生成的文件移动至对应目录
                        self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:import_export,StepNodeTag:20261126132857485836,Title:插入代码块#3-1-1-将生成的文件移动至对应目录,Note:将生成的文件移动至对应目录')
                        # 【节点功能】：从 self.cfg 读取主目录并拼接报表路径，检索 MA/ML/PP/RJO 报表文件，校验数量（2~4个）与必须前缀（MA）后执行剪切，并打印全部路径与运行日志
                        # 【输出变量】：self.file_transfer_result（挂载返回结果，后续节点可读取 data.target_paths、data.records 及 data.logs）
                        import importlib
                        from pathlib import Path
                        
                        # 1. 动态加载模块 (确保模块存放在 modules 文件夹下)
                        sdk = importlib.import_module("modules.file_transfer")
                        
                        # 2. 从 self.cfg 读取主文件夹路径并拼接报表搜索目录与目标目录（增加非空校验）
                        cfg = getattr(self, "cfg", {}) or {}
                        raw_dir_net_down = (cfg.get("dir_net_down") or "").strip()
                        raw_dir_dayend = (cfg.get("dir_dayend") or "").strip()
                        
                        if not raw_dir_net_down or not raw_dir_dayend:
                            raise ValueError("缺少主目录配置：请检查 config.ini [paths] 下的 dir_net_down 与 dir_dayend 是否已正确配置")
                        
                        dir_net_down = Path(raw_dir_net_down)
                        dir_dayend = Path(raw_dir_dayend)
                        
                        # MA / ML / PP / RJO 报表搜索目录（D:\RPA\Net Down Report\Reports）
                        reports_search_dir = str(dir_net_down / "Reports")
                        # 报表转移目标目录（D:\Dayend_Workspace）
                        target_dir = str(dir_dayend)
                        
                        # 打印拼接后的全部路径供核对
                        print(
                            f"[路径核对] dir_net_down={dir_net_down} | "
                            f"dir_dayend={dir_dayend} | "
                            f"reports_search_dir={reports_search_dir} | "
                            f"target_dir={target_dir}"
                        )
                        
                        # 3. 准备执行参数（已适配新版 file_transfer，移除 enable_excel_log）
                        task_params = {
                            "source_paths": [
                                {
                                    "search_dir": reports_search_dir,
                                    "pattern": r"^MA_\d{12}\.xls$",
                                    "allow_multiple": False,
                                },
                                {
                                    "search_dir": reports_search_dir,
                                    "pattern": r"^ML_\d{12}\.xls$",
                                    "allow_multiple": False,
                                },
                                {
                                    "search_dir": reports_search_dir,
                                    "pattern": r"^PP_\d{12}\.xls$",
                                    "allow_multiple": False,
                                },
                                {
                                    "search_dir": reports_search_dir,
                                    "pattern": r"^RJO_\d{12}\.xls$",
                                    "allow_multiple": False,
                                },
                            ],
                            "target_dir": target_dir,
                            "mode": "move",                  # "copy": 复制；"move" 或 "cut": 剪切
                            "allow_multiple": False,         # 全局默认：单条正则匹配超过 1 个文件则拒绝移动
                            "allow_empty": True,             # 允许单条规则匹配 0 个文件，交由下方 min_files / max_files 统一校验总数
                            "min_files": 2,                  # 业务校验 1：待移动文件总数下限（至少 2 个）
                            "max_files": 4,                  # 业务校验 1：待移动文件总数上限（最多 4 个）
                            "required_prefixes": ["MA"],     # 业务校验 2：设置 MA 前缀文件为必须；若 MA 非必须，改为 [] 或 None 即可
                            "prefix_case_sensitive": True,   # 前缀匹配是否区分大小写
                            "conflict_policy": "rename",     # "overwrite": 覆盖；"rename": 自动重命名；"error": 重名报错
                            "auto_create_dir": True,         # 目标文件夹不存在时自动创建
                            "verbose": True,                 # True 时实时打印带毫秒时间戳的运行日志到 RPA 控制台
                        }
                        
                        # 4. 执行模块并绑定结果到 self，实现跨节点变量共享
                        self.file_transfer_result = sdk.start_task(task_params)
                        
                        # 5. 打印执行结果与完整运行日志
                        data = self.file_transfer_result.get("data") or {}
                        run_logs = data.get("logs", [])
                        if self.file_transfer_result.get("status"):
                            print("转移后的目标文件路径列表:", data.get("target_paths", []))
                            print("完整运行日志:\n" + "\n".join(run_logs))
                        else:
                            print("执行失败/拒绝原因:", self.file_transfer_result.get("msg"))
                            print("中断前已处理路径:", data.get("processed_target_paths", []))
                            print("运行日志明细:\n" + "\n".join(run_logs))
                        
                    else:
                        #设置变量
                        self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:import_export,StepNodeTag:20261112174918695928,Title:设置变量,Note:不允许继续')
                        self.go_on_flag=False
                    # IF分支
                    self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:import_export,StepNodeTag:202611251404380871081,Title:IF分支,Note:')
                    if True:
                        # Break中断
                        self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:import_export,StepNodeTag:202611251404380871083,Title:Break中断,Note:')
                        break
                    else:
                        # 序列
                        self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:import_export,StepNodeTag:202611251404380871084,Title:序列,Note:')
                        #等待时间
                        self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:import_export,StepNodeTag:202611251404380871085,Title:等待时间,Note:')
                        rpa_time.time_sleep()
                except Exception as e:
                    pass
                finally:
                    pass
            else:
                #插入代码块#1-打印异常信息
                self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:import_export,StepNodeTag:202611251404380871087,Title:插入代码块#1-打印异常信息,Note:打印异常信息')
                import traceback
                
                # 捕获当前上下文完整的报错堆栈信息（包含报错行号与详细原因）
                err_detail = traceback.format_exc()
                
                # 输出到设计器控制台/日志
                print("=" * 20 + " 捕获到异常 " + "=" * 20)
                print(err_detail)
                
                # 如果后续邮件节点需要引用该错误文本，可将 err_detail 赋值给流程上下文变量
                # Raise抛出异常
                self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:import_export,StepNodeTag:202611251404380871080,Title:Raise抛出异常,Note:')
                raise Exception('import/export失败')
        else:
            pass
      
    def initialization(self):
        lv_go_on_flag=None
        # For列表循环
        self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:initialization,StepNodeTag:202611191609465291923,Title:For列表循环,Note:')
        for item in range(1,3,1):
            # Try异常
            self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:initialization,StepNodeTag:202611191609465291925,Title:Try异常,Note:')
            try:
                # 序列
                self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:initialization,StepNodeTag:202611191609465291928,Title:序列,Note:')
                #子流程
                self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:initialization,StepNodeTag:20261117154458764493,Title:子流程,Note:检测屏幕是否锁屏，如果锁屏就解锁')
                self.screen_unlock()
                #子流程
                self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:initialization,StepNodeTag:20261117141123254192,Title:子流程,Note:检测及启动outlook')
                self.start_outlook()
                #子流程
                self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:initialization,StepNodeTag:20261113103227234168,Title:子流程,Note:下载及读取配置文件')
                self.download_confi()
                #子流程
                self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:initialization,StepNodeTag:202611191534241521590,Title:子流程,Note:检测今日是否已运行')
                self.file_check()
                #子流程
                self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:initialization,StepNodeTag:20261113132458358271,Title:子流程,Note:清除残留文件')
                self.file_clean()
                # IF分支
                self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:initialization,StepNodeTag:202611191609465291927,Title:IF分支,Note:')
                if True:
                    # Break中断
                    self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:initialization,StepNodeTag:202611191609465291929,Title:Break中断,Note:')
                    break
                else:
                    # 序列
                    self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:initialization,StepNodeTag:202611191609465291930,Title:序列,Note:')
                    #等待时间
                    self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:initialization,StepNodeTag:202611191609465291931,Title:等待时间,Note:')
                    rpa_time.time_sleep()
            except Exception as e:
                pass
            finally:
                pass
        else:
            #插入代码块#1-打印异常信息
            self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:initialization,StepNodeTag:202611191609465291933,Title:插入代码块#1-打印异常信息,Note:打印异常信息')
            import traceback
            
            # 捕获当前上下文完整的报错堆栈信息（包含报错行号与详细原因）
            err_detail = traceback.format_exc()
            
            # 输出到设计器控制台/日志
            print("=" * 20 + " 捕获到异常 " + "=" * 20)
            print(err_detail)
            
            # 如果后续邮件节点需要引用该错误文本，可将 err_detail 赋值给流程上下文变量
            # Raise抛出异常
            self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:initialization,StepNodeTag:202611191609465291926,Title:Raise抛出异常,Note:')
            raise Exception('初始化异常')
      
    def process(self,pv_ma_path=r"D:\Dayend_Workspace\MA_202603171131.xls"):
        #文件
        self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:process,StepNodeTag:20260317115049161388,Title:文件,Note:')
        ics.run_shellexecute(path=pv_ma_path,selected=0)
        #鼠标点击
        self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:process,StepNodeTag:20260317115142898393,Title:鼠标点击,Note:')
        selectorJson={"selector":[{"ControlClass":"NetUIAnchor","ControlName":"Sort & Filter","ControlType":"Menu Item","ControlTypeID":"0xC35B","Index":"3"},{"ControlClass":"NetUIChunk","ControlName":"Editing","ControlType":"Group","ControlTypeID":"0xC36A","Index":"7"},{"ControlClass":"NetUIOrderedGroup","ControlName":"Home","ControlType":"Group","ControlTypeID":"0xC36A","Index":"1"},{"ControlClass":"NetUIPanViewer","ControlName":"Lower Ribbon","ControlType":"Pane","ControlTypeID":"0xC371","Index":"1"},{"ControlClass":"NetUInetpane","ControlName":"Ribbon","ControlType":"Pane","ControlTypeID":"0xC371","Index":"1"},{"ControlClass":"NetUIHWNDElement","ControlName":"","ControlType":"Pane","ControlTypeID":"0xC371","Index":"1"},{"ControlClass":"NUIPane","ControlName":"","ControlType":"pane","ControlTypeID":"0xC371","Index":"1"},{"ControlClass":"MsoWorkPane","ControlName":"Ribbon","ControlType":"pane","ControlTypeID":"0xC371","Index":"1"},{"ControlClass":"MsoCommandBar","ControlName":"","ControlType":"tool bar","ControlTypeID":"0xC365","Index":"1"},{"ControlClass":"EXCEL2","ControlName":"","ControlType":"pane","ControlTypeID":"0xC371","Index":"2"}]}
        iautomation.do_click(waitfor=5,run_mode='unctrl',button='left',curson='center',dpi=True,win_name=r'MA_202603171131.xls  [Compatibility Mode] - Excel',win_class=r'XLMAIN',selector=selectorJson)
        #鼠标点击
        self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:process,StepNodeTag:20260317115210673395,Title:鼠标点击,Note:')
        selectorJson={"selector":[{"ControlClass":"NetUITWBtnCheckMenuItem","ControlName":"Filter","ControlType":"Menu Item","ControlTypeID":"0xC35B","Index":"1"},{"ControlClass":"NetUITWMenuItemGroup","ControlName":"","ControlType":"Group","ControlTypeID":"0xC36A","Index":"2"},{"ControlClass":"NetUIPanViewer","ControlName":"","ControlType":"Pane","ControlTypeID":"0xC371","Index":"1"},{"ControlClass":"NetUIToolWindow","ControlName":"Sort & Filter","ControlType":"Menu","ControlTypeID":"0xC359","Index":"1"},{"ControlClass":"NetUIAnchor","ControlName":"Sort & Filter","ControlType":"Menu Item","ControlTypeID":"0xC35B","Index":"3"},{"ControlClass":"NetUIChunk","ControlName":"Editing","ControlType":"Group","ControlTypeID":"0xC36A","Index":"7"},{"ControlClass":"NetUIOrderedGroup","ControlName":"Home","ControlType":"Group","ControlTypeID":"0xC36A","Index":"1"},{"ControlClass":"NetUIPanViewer","ControlName":"Lower Ribbon","ControlType":"Pane","ControlTypeID":"0xC371","Index":"1"},{"ControlClass":"NetUInetpane","ControlName":"Ribbon","ControlType":"Pane","ControlTypeID":"0xC371","Index":"1"},{"ControlClass":"NetUIHWNDElement","ControlName":"","ControlType":"Pane","ControlTypeID":"0xC371","Index":"1"},{"ControlClass":"NUIPane","ControlName":"","ControlType":"pane","ControlTypeID":"0xC371","Index":"1"},{"ControlClass":"MsoWorkPane","ControlName":"Ribbon","ControlType":"pane","ControlTypeID":"0xC371","Index":"1"},{"ControlClass":"MsoCommandBar","ControlName":"","ControlType":"tool bar","ControlTypeID":"0xC365","Index":"1"},{"ControlClass":"EXCEL2","ControlName":"","ControlType":"pane","ControlTypeID":"0xC371","Index":"2"}]}
        iautomation.do_click(waitfor=5,run_mode='unctrl',button='left',curson='center',dpi=True,win_name=r'MA_202603171131.xls  [Compatibility Mode] - Excel',win_class=r'XLMAIN',selector=selectorJson)
      
    def process_MA(self):
        '''处理MA文件\n'''
        moved_file_list=None
        ma_file_path=None
        # IF分支
        self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:process_MA,StepNodeTag:20261113140838931330,Title:IF分支,Note:')
        if self.go_on_flag:
            # For列表循环
            self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:process_MA,StepNodeTag:202611191605254811802,Title:For列表循环,Note:')
            for item in range(1,2,1):
                # Try异常
                self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:process_MA,StepNodeTag:202611191605254811804,Title:Try异常,Note:')
                try:
                    # 序列
                    self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:process_MA,StepNodeTag:202611191605254811807,Title:序列,Note:')
                    #查找文件
                    self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:process_MA,StepNodeTag:20261113132653913273,Title:查找文件,Note:')
                    tvar_20261113132653914274=ifile.find_files(path=self.cfg.get("dir_dayend"),sub_dir=False,include_file='MA_*.xls',sort_mode='create_time',time_sort='Desc',topn=1)
                    # For列表循环
                    self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:process_MA,StepNodeTag:20261113132800872281,Title:For列表循环,Note:')
                    for ma_file_path in tvar_20261113132653914274:
                        #插入代码块#1-2-处理MA中非0数据
                        self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:process_MA,StepNodeTag:20261126133652254868,Title:插入代码块#1-2-处理MA中非0数据,Note:处理MA中非0数据')
                        # 【节点功能】：获取 MA 文件路径并读取 target_col 配置，将目标列标题及非 0 数据标红，通过自动筛选折叠含 0 记录后保存，打印路径与日志
                        # 【输出变量】：self.ma_process_result（挂载返回字典，供后续节点判断执行状态及获取统计结果与日志）
                        import importlib
                        from pathlib import Path
                        
                        # 1. 动态加载模块 (确保模块存放在 modules 文件夹下)
                        sdk = importlib.import_module("modules.ma_excel_processor")
                        
                        # 2. 解析目标列配置（清洗引号与空白，默认回退 "K"）
                        cfg = getattr(self, "cfg", {}) or {}
                        raw_target_col = (cfg.get("target_col") or "K").strip().strip('"').strip("'")
                        target_col = raw_target_col.upper() if raw_target_col else "K"
                        
                        # 3. 解析 MA 文件路径：优先使用流程变量 ma_file_path，未传时自动从上一节点 file_transfer_result 中提取 MA 文件
                        resolved_ma_path = (
                            locals().get("ma_file_path")
                            or getattr(self, "ma_file_path", None)
                            or globals().get("ma_file_path")
                            or ""
                        )
                        resolved_ma_path = str(resolved_ma_path).strip()
                        path_source = "流程变量 ma_file_path"
                        
                        if not resolved_ma_path:
                            transfer_data = (getattr(self, "file_transfer_result", None) or {}).get("data") or {}
                            for p in transfer_data.get("target_paths", []):
                                if Path(p).name.upper().startswith("MA"):
                                    resolved_ma_path = str(Path(p))
                                    path_source = "self.file_transfer_result['data']['target_paths'] 自动提取"
                                    break
                        
                        if not resolved_ma_path:
                            raise ValueError(
                                "未获取到 MA 文件路径：请确认已传入 ma_file_path 变量，或前序 file_transfer 节点已成功转移 MA 报表文件"
                            )
                        
                        # 打印路径与参数供核对
                        print(
                            f"[路径核对] 来源={path_source} | "
                            f"ma_file_path={resolved_ma_path} | "
                            f"target_col={target_col}"
                        )
                        
                        # 4. 准备执行参数
                        task_params = {
                            "file_path": resolved_ma_path,
                            "sheet_name": 1,                 # 默认处理第 1 个工作表，也可传具体表名如 "Sheet1"
                            "header_row": 1,                 # 表头所在行号，默认第 1 行
                            "target_col": target_col,        # 目标处理列
                            "highlight_mode": "font",        # "font" 为字体标红；若需单元格背景填红可改为 "fill"
                            "visible": False,                # 后台静默执行
                            "verbose": True,                 # 实时打印带时间戳的运行日志到 RPA 控制台
                        }
                        
                        # 5. 执行模块并绑定结果到 self，实现跨节点变量共享
                        self.ma_process_result = sdk.start_task(task_params)
                        
                        # 6. 打印结果与日志供调试捕获，失败时抛出异常阻断
                        data = self.ma_process_result.get("data") or {}
                        print("MA 文件处理结果:", self.ma_process_result)
                        if not self.ma_process_result.get("status"):
                            print("中断前运行日志:\n" + "\n".join(data.get("logs", [])))
                            raise RuntimeError(self.ma_process_result.get("msg") or "处理 MA 文件失败")
                        
                    else:
                        pass
                    # IF分支
                    self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:process_MA,StepNodeTag:202611191605254811806,Title:IF分支,Note:')
                    if True:
                        # Break中断
                        self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:process_MA,StepNodeTag:202611191605254811808,Title:Break中断,Note:')
                        break
                    else:
                        # 序列
                        self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:process_MA,StepNodeTag:202611191605254811809,Title:序列,Note:')
                        #等待时间
                        self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:process_MA,StepNodeTag:202611191605254811810,Title:等待时间,Note:')
                        rpa_time.time_sleep()
                except Exception as e:
                    pass
                finally:
                    pass
            else:
                #插入代码块#1-1-打印异常信息
                self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:process_MA,StepNodeTag:202611191605254811812,Title:插入代码块#1-1-打印异常信息,Note:打印异常信息')
                import traceback
                
                # 捕获当前上下文完整的报错堆栈信息（包含报错行号与详细原因）
                err_detail = traceback.format_exc()
                
                # 输出到设计器控制台/日志
                print("=" * 20 + " 捕获到异常 " + "=" * 20)
                print(err_detail)
                
                # 如果后续邮件节点需要引用该错误文本，可将 err_detail 赋值给流程上下文变量
                # Raise抛出异常
                self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:process_MA,StepNodeTag:202611191605254811805,Title:Raise抛出异常,Note:')
                raise Exception('MA文件处理异常')
        else:
            pass
      
    def process_Marex(self):
        # IF分支
        self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:process_Marex,StepNodeTag:20261113142444226422,Title:IF分支,Note:')
        if self.go_on_flag:
            # For列表循环
            self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:process_Marex,StepNodeTag:20261113142112962384,Title:For列表循环,Note:')
            for item in range(1,2,1):
                # Try异常
                self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:process_Marex,StepNodeTag:20261113142112962386,Title:Try异常,Note:')
                try:
                    # 序列
                    self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:process_Marex,StepNodeTag:20261113142112962389,Title:序列,Note:')
                    #插入代码块#3-1-打开xlsm
                    self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:process_Marex,StepNodeTag:20261126133951422879,Title:插入代码块#3-1-打开xlsm,Note:打开xlsm')
                    # 【节点功能】：从 self.cfg 读取 .xlsm 文件路径（未配置时按主目录拼接兜底），打印路径并调用 excel_open_maximize 打开、最大化及跳转至第一个可见工作表
                    # 【输出变量】：self.excel_open_result（挂载打开状态、当前激活的工作表名、窗口句柄及运行日志供后续节点调用）
                    import importlib
                    from pathlib import Path
                    
                    # 1. 动态加载模块 (确保模块存放在 modules 文件夹下)
                    sdk = importlib.import_module("modules.excel_open_maximize")
                    
                    # 2. 从 self.cfg 读取 .xlsm 路径（优先读取保留项，留空时自动由 dir_net_down 拼接兜底）
                    cfg = getattr(self, "cfg", {}) or {}
                    raw_xlsm_path = (cfg.get("gen_dayend_email_f3_path") or "").strip()
                    raw_dir_net_down = (cfg.get("dir_net_down") or "").strip()
                    
                    if raw_xlsm_path:
                        xlsm_file_path = str(Path(raw_xlsm_path))
                        path_source = "config.ini[gen_dayend_email_f3_path]"
                    elif raw_dir_net_down:
                        xlsm_file_path = str(Path(raw_dir_net_down) / "gen_dayend_email_f3.xlsm")
                        path_source = "dir_net_down拼接兜底"
                    else:
                        raise ValueError(
                            "缺少 .xlsm 路径配置：请检查 config.ini [paths] 下的 gen_dayend_email_f3_path 或 dir_net_down"
                        )
                    
                    # 打印路径供核对
                    print(
                        f"[路径核对] 来源={path_source} | "
                        f"dir_net_down={raw_dir_net_down or '(空)'} | "
                        f"xlsm_file_path={xlsm_file_path}"
                    )
                    
                    # 3. 准备执行参数
                    task_params = {
                        "file_path": xlsm_file_path,
                        "use_existing_instance": True,
                        "read_only": False,
                        "update_links": 0,
                        "select_a1": True,
                        "wait_after_open": 0.5,
                        "verbose": True,
                    }
                    
                    # 4. 执行模块并绑定结果到 self，实现跨节点变量共享
                    self.excel_open_result = sdk.start_task(task_params)
                    
                    # 5. 打印结果与日志供调试捕获，若打开失败则抛出异常中断当前分支
                    data = self.excel_open_result.get("data") or {}
                    print("XLSM 打开与初始化结果:", self.excel_open_result)
                    if not self.excel_open_result.get("status"):
                        print("中断前运行日志:\n" + "\n".join(data.get("logs", [])))
                        raise RuntimeError(self.excel_open_result.get("msg") or "打开并初始化 .xlsm 工作簿失败")
                    
                    #鼠标点击
                    self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:process_Marex,StepNodeTag:20261113141902672357,Title:鼠标点击,Note:')
                    selectorJson={"selector":[{"ControlClass":"","ControlName":"矩形 1","ControlType":"文字方塊","ControlTypeID":"0xC356","Index":"11"},{"ControlClass":"","ControlName":"工作表 main","ControlType":"窗格","ControlTypeID":"0xC371","Index":"1"},{"ControlClass":"ExcelGrid","ControlName":"gen_dayend_email_f3","ControlType":"窗格","ControlTypeID":"0xC371","Index":"4"},{"ControlClass":"","ControlName":"gen_dayend_email_f3.xlsm","ControlType":"自訂","ControlTypeID":"0xC369","Index":"1"},{"ControlClass":"XLDESK","ControlName":"","ControlType":"窗格","ControlTypeID":"0xC371","Index":"5"}]}
                    iautomation.do_click(waitfor=5,run_mode='unctrl',button='left',curson='center',dpi=True,win_name=r'gen_dayend_email_f3.xlsm - Excel',win_class=r'XLMAIN',selector=selectorJson)
                    #鼠标点击
                    self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:process_Marex,StepNodeTag:20261113141933883358,Title:鼠标点击,Note:')
                    selectorJson={"selector":[{"ControlClass":"","ControlName":"矩形 11","ControlType":"文字方塊","ControlTypeID":"0xC356","Index":"3"},{"ControlClass":"","ControlName":"工作表 main","ControlType":"窗格","ControlTypeID":"0xC371","Index":"1"},{"ControlClass":"ExcelGrid","ControlName":"gen_dayend_email_f3","ControlType":"窗格","ControlTypeID":"0xC371","Index":"4"},{"ControlClass":"","ControlName":"gen_dayend_email_f3.xlsm","ControlType":"自訂","ControlTypeID":"0xC369","Index":"1"},{"ControlClass":"XLDESK","ControlName":"","ControlType":"窗格","ControlTypeID":"0xC371","Index":"5"}]}
                    iautomation.do_click(waitfor=5,run_mode='unctrl',button='left',curson='center',dpi=True,win_name=r'gen_dayend_email_f3.xlsm - Excel',win_class=r'XLMAIN',selector=selectorJson)
                    #鼠标点击
                    self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:process_Marex,StepNodeTag:20261113141944181359,Title:鼠标点击,Note:')
                    selectorJson={"selector":[{"ControlClass":"","ControlName":"矩形 1","ControlType":"文字方塊","ControlTypeID":"0xC356","Index":"4"},{"ControlClass":"","ControlName":"工作表 netdown_dayend","ControlType":"窗格","ControlTypeID":"0xC371","Index":"8"},{"ControlClass":"ExcelGrid","ControlName":"gen_dayend_email_f3","ControlType":"窗格","ControlTypeID":"0xC371","Index":"4"},{"ControlClass":"","ControlName":"gen_dayend_email_f3.xlsm","ControlType":"自訂","ControlTypeID":"0xC369","Index":"1"},{"ControlClass":"XLDESK","ControlName":"","ControlType":"窗格","ControlTypeID":"0xC371","Index":"5"}]}
                    iautomation.do_click(waitfor=5,run_mode='unctrl',button='left',curson='center',dpi=True,win_name=r'gen_dayend_email_f3.xlsm - Excel',win_class=r'XLMAIN',selector=selectorJson)
                    #插入代码块#2-1-不保存关闭xlsm
                    self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:process_Marex,StepNodeTag:20261126134618254914,Title:插入代码块#2-1-不保存关闭xlsm,Note:不保存关闭xlsm')
                    # 【节点功能】：从 self.cfg 读取 .xlsm 文件路径（未配置时按主目录拼接兜底），打印路径并以“不保存更改”方式安全关闭，若无其他可见表格则一并关闭空白 Excel 窗口
                    # 【输出变量】：self.excel_close_result（挂载关闭执行状态、文件完整性校验结果及运行日志供后续节点调用）
                    import importlib
                    from pathlib import Path
                    
                    # 1. 动态加载模块 (确保模块存放在 modules 文件夹下)
                    sdk = importlib.import_module("modules.excel_close_unsaved")
                    
                    # 2. 从 self.cfg 读取 .xlsm 路径（优先读取保留项，留空时自动由 dir_net_down 拼接兜底）
                    cfg = getattr(self, "cfg", {}) or {}
                    raw_xlsm_path = (cfg.get("gen_dayend_email_f3_path") or "").strip()
                    raw_dir_net_down = (cfg.get("dir_net_down") or "").strip()
                    
                    if raw_xlsm_path:
                        xlsm_file_path = str(Path(raw_xlsm_path))
                        path_source = "config.ini[gen_dayend_email_f3_path]"
                    elif raw_dir_net_down:
                        xlsm_file_path = str(Path(raw_dir_net_down) / "gen_dayend_email_f3.xlsm")
                        path_source = "dir_net_down拼接兜底"
                    else:
                        raise ValueError(
                            "缺少 .xlsm 路径配置：请检查 config.ini [paths] 下的 gen_dayend_email_f3_path 或 dir_net_down"
                        )
                    
                    # 打印路径供核对
                    print(
                        f"[路径核对] 来源={path_source} | "
                        f"dir_net_down={raw_dir_net_down or '(空)'} | "
                        f"xlsm_file_path={xlsm_file_path}"
                    )
                    
                    # 3. 准备执行参数（将 quit_if_empty 设为 True 以关闭空白外框窗口）
                    task_params = {
                        "file_path": xlsm_file_path,
                        "match_by_name_fallback": True,
                        "quit_if_empty": True,
                        "release_timeout": 3.0,
                        "verbose": True,
                    }
                    
                    # 4. 执行模块并绑定结果到 self，实现跨节点变量共享
                    self.excel_close_result = sdk.start_task(task_params)
                    
                    # 5. 打印结果与日志供调试捕获，失败时抛出异常中断当前分支
                    data = self.excel_close_result.get("data") or {}
                    print("XLSM 安全关闭结果:", self.excel_close_result)
                    if not self.excel_close_result.get("status"):
                        print("中断前运行日志:\n" + "\n".join(data.get("logs", [])))
                        raise RuntimeError(self.excel_close_result.get("msg") or "关闭 .xlsm 工作簿失败")
                    
                    #插入代码块#4-1-保存草稿至本地
                    self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:process_Marex,StepNodeTag:20261126135421175938,Title:插入代码块#4-1-保存草稿至本地,Note:保存草稿至本地')
                    # 【节点功能】：从 self.cfg 读取草稿根保存目录（未配置时按主目录兜底），打印路径并调用 outlook_draft_saver 保存草稿 .msg，失败时抛出异常中断当前流程
                    # 【输出变量】：self.draft_save_result（完整结果字典，含 data.logs）、self.draft_saved_path（最终保存的 .msg 文件路径）
                    import importlib
                    from pathlib import Path
                    
                    # 1. 动态加载模块 (确保模块存放在 modules 文件夹下)
                    sdk = importlib.import_module("modules.outlook_draft_saver")
                    
                    # 2. 从 self.cfg 读取根保存目录（优先读取保留项 net_down_report_draft_save_dir，留空时回退主目录 dir_net_down）
                    cfg = getattr(self, "cfg", {}) or {}
                    raw_draft_dir = (cfg.get("net_down_report_draft_save_dir") or "").strip()
                    raw_dir_net_down = (cfg.get("dir_net_down") or "").strip()
                    
                    if raw_draft_dir:
                        draft_save_dir = str(Path(raw_draft_dir))
                        path_source = "config.ini[net_down_report_draft_save_dir]"
                    elif raw_dir_net_down:
                        draft_save_dir = str(Path(raw_dir_net_down))
                        path_source = "dir_net_down兜底"
                    else:
                        raise ValueError(
                            "缺少草稿保存路径配置：请检查 config.ini [paths] 下的 net_down_report_draft_save_dir 或 dir_net_down"
                        )
                    
                    # 打印路径供核对
                    print(
                        f"[路径核对] 来源={path_source} | "
                        f"dir_net_down={raw_dir_net_down or '(空)'} | "
                        f"draft_save_dir={draft_save_dir}"
                    )
                    
                    # 3. 准备执行参数
                    task_params = {
                        "save_dir": draft_save_dir,
                        "subject_keyword": "Close out instructions",  # 可按需替换为动态主题或 None
                        "close_after_save": True,
                        "overwrite": True,
                        "verbose": True,
                    }
                    
                    # 4. 执行模块并绑定结果到 self，实现跨节点变量共享
                    self.draft_save_result = sdk.start_task(task_params)
                    self.draft_saved_path = self.draft_save_result.get("saved_path")
                    
                    # 5. 打印结果与日志供调试捕获，保存失败时抛出异常
                    data = self.draft_save_result.get("data") or {}
                    print("执行结果:", self.draft_save_result)
                    print("最终保存路径:", self.draft_saved_path)
                    if not self.draft_save_result.get("status"):
                        print("中断前运行日志:\n" + "\n".join(data.get("logs", [])))
                        raise RuntimeError(self.draft_save_result.get("msg") or "保存 Outlook 草稿失败")
                    
                    #子流程
                    self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:process_Marex,StepNodeTag:2026112609082539549,Title:子流程,Note:')
                    tvar2026112609082539549_1=self.success_email(html_content="""
                    <p>RPA任务完成</p>
                    <p>RPA Robot</p>
                    """)
                    # IF分支
                    self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:process_Marex,StepNodeTag:20261113142112962388,Title:IF分支,Note:')
                    if True:
                        # Break中断
                        self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:process_Marex,StepNodeTag:20261113142112962390,Title:Break中断,Note:')
                        break
                    else:
                        # 序列
                        self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:process_Marex,StepNodeTag:20261113142112962391,Title:序列,Note:')
                        #等待时间
                        self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:process_Marex,StepNodeTag:20261113142112962392,Title:等待时间,Note:')
                        rpa_time.time_sleep()
                except Exception as e:
                    pass
                finally:
                    pass
            else:
                #插入代码块#1-打印异常信息
                self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:process_Marex,StepNodeTag:20261113142112962394,Title:插入代码块#1-打印异常信息,Note:打印异常信息')
                import traceback
                
                # 捕获当前上下文完整的报错堆栈信息（包含报错行号与详细原因）
                err_detail = traceback.format_exc()
                
                # 输出到设计器控制台/日志
                print("=" * 20 + " 捕获到异常 " + "=" * 20)
                print(err_detail)
                
                # 如果后续邮件节点需要引用该错误文本，可将 err_detail 赋值给流程上下文变量
                # Raise抛出异常
                self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:process_Marex,StepNodeTag:20261113142112962387,Title:Raise抛出异常,Note:')
                raise Exception('Marex模块处理异常')
        else:
            pass
      
    def retry_module(self):
        # For列表循环
        self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:retry_module,StepNodeTag:20261112151930086728,Title:For列表循环,Note:')
        for item in range(1,5,1):
            # Try异常
            self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:retry_module,StepNodeTag:20261112152007715731,Title:Try异常,Note:')
            try:
                # 序列
                self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:retry_module,StepNodeTag:20261112152113712738,Title:序列,Note:')
                # IF分支
                self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:retry_module,StepNodeTag:20261112152107523737,Title:IF分支,Note:')
                if True:
                    # Break中断
                    self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:retry_module,StepNodeTag:20261112152141376741,Title:Break中断,Note:')
                    break
                else:
                    # 序列
                    self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:retry_module,StepNodeTag:20261112152156881743,Title:序列,Note:')
                    #等待时间
                    self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:retry_module,StepNodeTag:20261112152202352744,Title:等待时间,Note:')
                    rpa_time.time_sleep()
            except Exception as e:
                pass
            finally:
                pass
        else:
            #插入代码块#1-打印异常信息
            self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:retry_module,StepNodeTag:20261112152432754748,Title:插入代码块#1-打印异常信息,Note:打印异常信息')
            import traceback
            
            # 捕获当前上下文完整的报错堆栈信息（包含报错行号与详细原因）
            err_detail = traceback.format_exc()
            
            # 输出到设计器控制台/日志
            print("=" * 20 + " 捕获到异常 " + "=" * 20)
            print(err_detail)
            
            # 如果后续邮件节点需要引用该错误文本，可将 err_detail 赋值给流程上下文变量
            #子流程
            self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:retry_module,StepNodeTag:20261112153951615778,Title:子流程,Note:发送运行错误报告')
            tvar20261112153951615778_1=self.alarm_email(html_content="""
            <p>RPA流程【日結上手報平倉】运行错误</p>
            <p>异常定位：邮件附件移动模块</p>
            <p>请检查。</p>
            <br>
            <p>RPA Robot</p>
            """)
            # Raise抛出异常
            self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:retry_module,StepNodeTag:20261112152039801735,Title:Raise抛出异常,Note:')
            raise Exception('')
      
    def screen_unlock(self):
        #等待时间
        self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:screen_unlock,StepNodeTag:20261117154451702479,Title:等待时间,Note:')
        rpa_time.time_sleep(wait_time=3)
        #是否锁屏
        self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:screen_unlock,StepNodeTag:20261117154451702476,Title:是否锁屏,Note:')
        tvar_202611131132180151984=iwin.is_screen_locked()
        # IF分支
        self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:screen_unlock,StepNodeTag:20261117154451702475,Title:IF分支,Note:')
        if tvar_202611131132180151984:
            #控件输入(驱动级)
            self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:screen_unlock,StepNodeTag:20261117154451702478,Title:控件输入(驱动级),Note:')
            ikeyboard.control_send_cs(waitfor=5,interval_time=500,text='{Alt+Ctrl+Delete}')
            #等待时间
            self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:screen_unlock,StepNodeTag:20261117154451702477,Title:等待时间,Note:')
            rpa_time.time_sleep()
            #获取变量
            self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:screen_unlock,StepNodeTag:20261117154451702473,Title:获取变量,Note:')
            tvar_202611131132180151989=iplatform.getAsset(name='PC_Password_OTC',timeout=5,robot_no=self.robot_no,job_no=self.job_no,proc_no=self.proc_no)
            #解锁屏
            self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:screen_unlock,StepNodeTag:20261117154451702480,Title:解锁屏,Note:')
            iwin.unlock_screen(upass=tvar_202611131132180151989)
            #等待时间
            self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:screen_unlock,StepNodeTag:20261117154451702472,Title:等待时间,Note:')
            rpa_time.time_sleep(wait_time=3)
        else:
            #输出日志
            self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:screen_unlock,StepNodeTag:20261117154451702474,Title:输出日志,Note:')
            rpa_str.iprints("Current PC is not Loked")
      
    def sendmail(self):
        #文件
        self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:sendmail,StepNodeTag:20260317112415339270,Title:文件,Note:')
        ics.run_shellexecute(path=r"D:\temp\rpa1\gen_dayend_email_f3.xlsm",selected=0)
        #最大化窗口
        self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:sendmail,StepNodeTag:20260317112605587272,Title:最大化窗口,Note:')
        iwin.do_win_maximize(waitfor=10,win_title=r'gen_dayend_email_f3.xlsm  [Protected View] - Excel',win_class=r'XLMAIN')
        #鼠标点击
        self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:sendmail,StepNodeTag:20260317112934957298,Title:鼠标点击,Note:')
        selectorJson={"selector":[{"ControlClass":"","ControlName":"Sheet Tab main","ControlType":"tab item","ControlTypeID":"0xC363","Index":"2"},{"ControlClass":"ExcelGrid","ControlName":"gen_dayend_email_f3","ControlType":"tab","ControlTypeID":"0xC362","Index":"1"},{"ControlClass":"","ControlName":"gen_dayend_email_f3.xlsm","ControlType":"custom","ControlTypeID":"0xC369","Index":"1"},{"ControlClass":"XLDESK","ControlName":"","ControlType":"pane","ControlTypeID":"0xC371","Index":"4"}]}
        iautomation.do_click(waitfor=5,run_mode='unctrl',button='left',curson='center',dpi=True,win_name=r'gen_dayend_email_f3.xlsm - Excel',win_class=r'XLMAIN',selector=selectorJson)
        # Try异常
        self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:sendmail,StepNodeTag:20260317112701051277,Title:Try异常,Note:')
        try:
            #鼠标点击
            self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:sendmail,StepNodeTag:20260317112637419275,Title:鼠标点击,Note:')
            selectorJson={"selector":[{"ControlClass":"NetUISimpleButton","ControlName":"Enable Editing","ControlType":"Button","ControlTypeID":"0xC350","Index":"1"},{"ControlClass":"NetUIElement","ControlName":"Protected View","ControlType":"Group","ControlTypeID":"0xC36A","Index":"1"},{"ControlClass":"NetUInetpane","ControlName":"Message Bars","ControlType":"Custom Control","ControlTypeID":"0xC369","Index":"1"},{"ControlClass":"NetUIHWNDElement","ControlName":"","ControlType":"Pane","ControlTypeID":"0xC371","Index":"1"},{"ControlClass":"NUIPane","ControlName":"","ControlType":"pane","ControlTypeID":"0xC371","Index":"1"},{"ControlClass":"MsoWorkPane","ControlName":" ","ControlType":"pane","ControlTypeID":"0xC371","Index":"1"},{"ControlClass":"MsoCommandBar","ControlName":"","ControlType":"tool bar","ControlTypeID":"0xC365","Index":"1"},{"ControlClass":"EXCEL2","ControlName":"","ControlType":"pane","ControlTypeID":"0xC371","Index":"2"}]}
            iautomation.do_click(waitfor=3,run_mode='unctrl',button='left',curson='center',dpi=True,win_name=r'gen_dayend_email_f3.xlsm  [Protected View] - Excel',win_class=r'XLMAIN',selector=selectorJson)
        except Exception as e:
            pass
        finally:
            pass
        #鼠标点击
        self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:sendmail,StepNodeTag:20260317112709355280,Title:鼠标点击,Note:')
        selectorJson={"selector":[{"ControlClass":"","ControlName":"Rectangle","ControlType":"textbox","ControlTypeID":"0xC356","Index":"11"},{"ControlClass":"","ControlName":"Sheet main","ControlType":"tab item","ControlTypeID":"0xC363","Index":"1"},{"ControlClass":"ExcelGrid","ControlName":"gen_dayend_email_f3","ControlType":"tab","ControlTypeID":"0xC362","Index":"1"},{"ControlClass":"","ControlName":"gen_dayend_email_f3.xlsm","ControlType":"custom","ControlTypeID":"0xC369","Index":"1"},{"ControlClass":"XLDESK","ControlName":"","ControlType":"pane","ControlTypeID":"0xC371","Index":"4"}]}
        iautomation.do_click(waitfor=5,run_mode='unctrl',button='left',curson='center',dpi=True,win_name=r'gen_dayend_email_f3.xlsm - Excel',win_class=r'XLMAIN',selector=selectorJson)
        # Try异常
        self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:sendmail,StepNodeTag:20260317112724931282,Title:Try异常,Note:')
        try:
            #鼠标点击
            self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:sendmail,StepNodeTag:20260317112730027284,Title:鼠标点击,Note:')
            selectorJson={"selector":[{"ControlClass":"Button","ControlName":"OK","ControlType":"button","ControlTypeID":"0xC350","Index":"1"},{"ControlClass":"#32770","ControlName":"Microsoft Excel","ControlType":"dialog","ControlTypeID":"0xC370","Index":"1"}]}
            iautomation.do_click(waitfor=3,run_mode='unctrl',button='left',curson='center',dpi=True,win_name=r'gen_dayend_email_f3.xlsm - Excel',win_class=r'XLMAIN',selector=selectorJson)
        except Exception as e:
            pass
        finally:
            pass
        #鼠标点击
        self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:sendmail,StepNodeTag:20260317112754011286,Title:鼠标点击,Note:')
        selectorJson={"selector":[{"ControlClass":"","ControlName":"Rectangle","ControlType":"textbox","ControlTypeID":"0xC356","Index":"3"},{"ControlClass":"","ControlName":"Sheet main","ControlType":"tab item","ControlTypeID":"0xC363","Index":"1"},{"ControlClass":"ExcelGrid","ControlName":"gen_dayend_email_f3","ControlType":"tab","ControlTypeID":"0xC362","Index":"1"},{"ControlClass":"","ControlName":"gen_dayend_email_f3.xlsm","ControlType":"custom","ControlTypeID":"0xC369","Index":"1"},{"ControlClass":"XLDESK","ControlName":"","ControlType":"pane","ControlTypeID":"0xC371","Index":"4"}]}
        iautomation.do_click(waitfor=5,run_mode='unctrl',button='left',curson='center',dpi=True,win_name=r'gen_dayend_email_f3.xlsm - Excel',win_class=r'XLMAIN',selector=selectorJson)
        # Try异常
        self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:sendmail,StepNodeTag:20260317112810977287,Title:Try异常,Note:')
        try:
            #鼠标点击
            self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:sendmail,StepNodeTag:20260317112810977288,Title:鼠标点击,Note:')
            selectorJson={"selector":[{"ControlClass":"Button","ControlName":"OK","ControlType":"button","ControlTypeID":"0xC350","Index":"1"},{"ControlClass":"#32770","ControlName":"Microsoft Excel","ControlType":"dialog","ControlTypeID":"0xC370","Index":"1"}]}
            iautomation.do_click(waitfor=3,run_mode='unctrl',button='left',curson='center',dpi=True,win_name=r'gen_dayend_email_f3.xlsm - Excel',win_class=r'XLMAIN',selector=selectorJson)
        except Exception as e:
            pass
        finally:
            pass
        #鼠标点击
        self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:sendmail,StepNodeTag:20260317112945905300,Title:鼠标点击,Note:')
        selectorJson={"selector":[{"ControlClass":"","ControlName":"Sheet Tab netdown_dayend","ControlType":"tab item","ControlTypeID":"0xC363","Index":"16"},{"ControlClass":"ExcelGrid","ControlName":"gen_dayend_email_f3","ControlType":"tab","ControlTypeID":"0xC362","Index":"1"},{"ControlClass":"","ControlName":"gen_dayend_email_f3.xlsm","ControlType":"custom","ControlTypeID":"0xC369","Index":"1"},{"ControlClass":"XLDESK","ControlName":"","ControlType":"pane","ControlTypeID":"0xC371","Index":"4"}]}
        iautomation.do_click(waitfor=5,run_mode='unctrl',button='left',curson='center',dpi=True,win_name=r'gen_dayend_email_f3.xlsm - Excel',win_class=r'XLMAIN',selector=selectorJson)
        #鼠标点击
        self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:sendmail,StepNodeTag:20260317113003445308,Title:鼠标点击,Note:')
        selectorJson={"selector":[{"ControlClass":"","ControlName":"Rectangle","ControlType":"textbox","ControlTypeID":"0xC356","Index":"4"},{"ControlClass":"","ControlName":"Sheet netdown_dayend","ControlType":"tab item","ControlTypeID":"0xC363","Index":"15"},{"ControlClass":"ExcelGrid","ControlName":"gen_dayend_email_f3","ControlType":"tab","ControlTypeID":"0xC362","Index":"1"},{"ControlClass":"","ControlName":"gen_dayend_email_f3.xlsm","ControlType":"custom","ControlTypeID":"0xC369","Index":"1"},{"ControlClass":"XLDESK","ControlName":"","ControlType":"pane","ControlTypeID":"0xC371","Index":"4"}]}
        iautomation.do_click(waitfor=5,run_mode='unctrl',button='left',curson='center',dpi=True,win_name=r'gen_dayend_email_f3.xlsm - Excel',win_class=r'XLMAIN',selector=selectorJson)
      
    def start_outlook(self):
        '''启动outlook\n'''
        #插入代码块#1-判断并拉起outlook
        self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:start_outlook,StepNodeTag:20261117140804908190,Title:插入代码块#1-判断并拉起outlook,Note:判断并拉起outlook')
        # 【节点功能】：使用 Win32 原生进程快照检测 Outlook 是否已运行，已运行则直接复用，未运行则自动拉起并等待 MAPI 就绪
        # 【输出变量】：self.outlook_guard_result（挂载返回字典，包含 status、action、pids 及已加载邮箱账户列表）
        import importlib
        
        # 1. 动态加载 outlook_guard.py 模块（确保模块存放在 modules 文件夹下）
        sdk = importlib.import_module("modules.outlook_guard")
        
        # 2. 准备守护参数（不传 outlook_path 时自动探测默认安装路径）
        guard_params = {
            "timeout": 30,             # 最大等待就绪超时时间（秒）
            "start_minimized": True,   # 冷启动时后台最小化窗口，不干扰前台界面操作
            "require_account": True    # 确保至少加载 1 个邮箱账户后才放行后续收发邮件节点
        }
        
        # 3. 执行检测与预热，将结果绑定至 self 供后续节点调用
        self.outlook_guard_result = sdk.ensure_outlook_ready(guard_params)
        
        # 4. 打印执行结果供运行日志捕获
        print("Outlook 环境检测结果:", self.outlook_guard_result.get("status"), self.outlook_guard_result.get("msg"))
      
    def success_email(self,html_content="""
    <p>RPA任务完成</p>
    <br>
    <p>RPA Robot</p>
    """):
        '''运行错误时发送错误报告到指定邮箱(默认只创建草稿，不发送)\n'''
        error_capture=""
        lv_config_path=None
        #设置变量
        self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:success_email,StepNodeTag:202611260904319501831,Title:设置变量,Note:')
        lv_config_path=self.config_path
        #插入代码块#1-1-发送任务完成的报告邮件
        self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:success_email,StepNodeTag:202611260904319501833,Title:插入代码块#1-1-发送任务完成的报告邮件,Note:发送任务完成的报告邮件')
        # 【节点功能】：任务全部完成后发送/生成完成通知邮件（不附带任何附件）
        # 【输出变量】：self.success_send_result（挂载返回字典，包含 status、msg 及实际生效参数与日志）
        from datetime import datetime
        import importlib
        
        # 1. 动态加载 email_sender.py 模块
        sdk = importlib.import_module("modules.email_sender")
        
        # 2. 从 self.cfg 复用发件人/收件人/抄送/草稿箱等基础配置（不传 config_path，避免被 [mail_sender] 的错误标题和正文覆盖）
        cfg = getattr(self, "cfg", {}) or {}
        
        def _cfg_or_fallback(key: str, fallback):
            raw = (cfg.get(key) or "").strip()
            if not raw:
                return fallback
            if raw.lower() == "none":
                return None
            return raw
        
        def _cfg_bool_or_fallback(key: str, fallback: bool) -> bool:
            raw = (cfg.get(key) or "").strip().lower()
            if raw in ("true", "1", "yes", "on"):
                return True
            if raw in ("false", "0", "no", "off"):
                return False
            return fallback
        
        sender_account = _cfg_or_fallback("sender_account", "eb.demo@ebshk.com")
        to_recipients = _cfg_or_fallback("to", ["EB.DEMO@ebshk.com"])
        cc_recipients = _cfg_or_fallback("cc", "EB.DEMO@ebshk.com")
        bcc_recipients = _cfg_or_fallback("bcc", None)
        is_draft = _cfg_bool_or_fallback("is_draft", True)  # True：生成草稿供复核；False：直接发送
        draft_mailbox = _cfg_or_fallback("draft_mailbox", None)
        
        # 3. 组装完成通知邮件的标题与 HTML 正文
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        today_str = datetime.now().strftime("%Y%m%d")
        
        success_subject = f"RPA日结上手报平仓任务完成"
        success_body_tpl = (
            "<p>RPA 流程【日结上手报平仓】运行成功</p>"
            "<p>温馨提示：相关文件已处理完成，请查收已储存的电邮草稿。</p>"
            "<br>"
            "<p>RPA Robot</p>"
        )
        
        # 打印关键参数供核对
        print(
            f"[邮件参数核对] sender={sender_account} | to={to_recipients} | cc={cc_recipients} | "
            f"subject={success_subject} | attachments=[] | is_draft={is_draft} | draft_mailbox={draft_mailbox}"
        )
        
        # 4. 组装邮件参数（config_path 显式设为 None；attachments 置空）
        email_params = {
            "config_path": None,
            "to": to_recipients,
            "cc": cc_recipients,
            "bcc": bcc_recipients,
            "subject": success_subject,
            "body": success_body_tpl,
            "body_vars": {
                "finish_time": now_str,
            },
            "is_html": True,
            "attachments": [],
            "sender_account": sender_account,
            "is_draft": is_draft,
            "draft_mailbox": draft_mailbox,
            "verbose": True,
        }
        
        # 5. 调用发送模块并将结果挂载至 self 供后续节点判断
        self.success_send_result = sdk.execute_send(email_params)
        
        # 6. 打印执行结果与日志，发送失败时抛出异常提示
        print("完成通知邮件处理结果:", self.success_send_result)
        if not self.success_send_result.get("status"):
            data = self.success_send_result.get("data") or {}
            print("中断前运行日志:\n" + "\n".join(data.get("logs", [])))
            raise RuntimeError(self.success_send_result.get("msg") or "发送任务完成通知邮件失败")
        return error_capture
      
    def test_mode(self):
        # IF分支
        self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:test_mode,StepNodeTag:20261126091912340283,Title:IF分支,Note:')
        if self.stop_mode:
            #消息框
            self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:test_mode,StepNodeTag:20261126091908649281,Title:消息框,Note:')
            ibox.msgs_box('流程暂停',title=r'',timeout=0)
        else:
            pass
      
    def update_confi(self):
        #上传文件
        self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:update_confi,StepNodeTag:20261119115009799904,Title:上传文件,Note:')
        iplatform.upload_file_v2(file='D:/RPA/Project/net_down-1.0.0.4/conf/config.ini',is_overwrite=True,up_type='proc',robot_no=self.robot_no,job_no=self.job_no,proc_no=self.proc_no)
      
    def Main(self):
        lv_mail_path=None
        lv_file1_path=None
        lv_file2_path=None
        lv_bak_path=None
        lv_file1_name=""
        lv_file2_name=""
        lv_reports_path=r'D:\temp\rpa1\Net Down Report\Reports'
        lv_report_list=[]
        lv_mail_path_list=None
        ma_file_path=None
        # Try异常
        self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:Main,StepNodeTag:20261125092856095101,Title:Try异常,Note:')
        try:
            # 序列
            self.__logger.dlogs(job_no=self.job_no, logmsg='Flow:Main,StepNodeTag:20261112161322147789,Title:序列,Note:')
            #子流程
            self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:Main,StepNodeTag:202611191610440161979,Title:子流程,Note:初始化')
            self.initialization()
            #子流程
            self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:Main,StepNodeTag:20261112161318914788,Title:子流程,Note:接收邮件并储存')
            self.get_email_save_file()
            #子流程
            self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:Main,StepNodeTag:20261112163612067801,Title:子流程,Note:移动下载文件')
            self.file_move()
            #子流程
            self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:Main,StepNodeTag:2026111309571948881,Title:子流程,Note:Access处理')
            self.import_export()
            #子流程
            self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:Main,StepNodeTag:20261113104952546216,Title:子流程,Note:关闭Access')
            self.close_Access()
            #子流程
            self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:Main,StepNodeTag:20261113125952001228,Title:子流程,Note:处理MA文件')
            self.process_MA()
            #子流程
            self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:Main,StepNodeTag:20261113142021024363,Title:子流程,Note:处理Marex')
            self.process_Marex()
        except Exception as e:
            #插入代码块#1-1-打印异常信息
            self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:Main,StepNodeTag:20261125114202943742,Title:插入代码块#1-1-打印异常信息,Note:打印异常信息')
            import traceback
            
            # 捕获当前上下文完整的报错堆栈信息（包含报错行号与详细原因）
            err_detail = traceback.format_exc()
            
            # 输出到设计器控制台/日志
            print("=" * 20 + " 捕获到异常 " + "=" * 20)
            print(err_detail)
            # 将异常信息挂载到 self.error_msg，供后续 alarm_email 子流程读取并替换 {error_msg}
            self.error_msg = str(e)
            #子流程
            self.__logger.dlogs(job_no=self.job_no,logmsg='Flow:Main,StepNodeTag:20261125114202943743,Title:子流程,Note:发送运行错误报告')
            tvar20261125114202943743_1=self.alarm_email(html_content=f"""
            <p>RPA流程【日結上手報平倉】运行错误</p>
            <p>异常信息：{str(e)}</p>
            <p>请检查。</p>
            <p>当前流程未完整运行，请手动运行流程。</p>
            <br>
            <p>RPA Robot</p>
            """)
        finally:
            pass
 
if __name__ == '__main__':
    ILog.begin_init()
    robot_no = ''
    proc_no = ''
    job_no = ''
    input_arg = ''
    params = {}
    fn = "Main"
    flow_params={'retry_module':[],'process_MA':[],'get_email_save_file':[],'Main':[],'history_demo':[],'file_move':[],'sendmail':[],'process_Marex':[],'import_export':[],'alarm_email':['error_capture:any'],'process':[],'close_Access':[],'error_report':['error_capture:str'],'get_param':[],'initialization':[],'update_confi':[],'file_check':[],'success_email':['error_capture:any'],'download_confi':[],'test_mode':[],'file_clean':[],'start_outlook':[],'screen_unlock':[]}
    try:
        argv = sys.argv[1:]
        opts, args = getopt.getopt(argv,"hr:p:j:i:c:",["robot = ","proc = ","job = ","input = ","params = "])
    except getopt.GetoptError:
        print ('robot.py -r <robot> -p <proc> -j <job>')
    for opt, arg in opts:
        if opt == '-h':
            print ('robot.py -r <robot> -p <proc> -j <job>')
        elif opt in ("-r", "--robot"):
            robot_no = arg
        elif opt in ("-p", "--proc"):
            proc_no = arg
        elif opt in ("-j", "--job"):
            job_no = arg
        elif opt in ("-i", "--input"):
            input_arg = arg
        elif opt in ("-c", "--params"):
            cParam: dict = iinput.parseConnectorParam(arg)
            params = cParam.pop("Params", params)
            fn = cParam.pop("FlowName", fn)
    pro = Net_down(robot_no=robot_no,proc_no=proc_no,job_no=job_no,input_arg=input_arg)
    iplatform.Return(MainResult=getattr(pro, fn)(**params), job_no=job_no, fn=fn, flow_return_params=flow_params.get(fn,[]))
