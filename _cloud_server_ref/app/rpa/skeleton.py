# -*- coding: utf-8 -*-
"""新建 RPA 项目默认注入：标准 5 层生命周期骨架、需求预审清单、双层参数账本与规范 Python 模块。

严格兼容 Python 3.8（纯标准库）。
"""

from collections import deque
import copy
import re
from typing import Any, Dict, List, Optional, Set, Tuple


def build_default_requirements_ledger() -> Dict[str, Any]:
    """企业级 RPA 需求预审检查清单（解决潜在需求遗漏与扩展位缺失）。"""
    return {
        "checklist": [
            {
                "id": "req_paths",
                "title": "路径与环境参数外置",
                "desc": "所有盘符路径、收发件人邮箱、超时阈值必须纳入 config.ini，严禁硬编码。",
                "checked": True,
            },
            {
                "id": "req_cloud_vars",
                "title": "凭据与密码走云端资产变量",
                "desc": "系统账号密码、解锁屏密码与 API Token 统一在 i-Search 控制台配置并通过 EnumWidget_Cloud_GetVar 获取。",
                "checked": True,
            },
            {
                "id": "req_lock_and_popup",
                "title": "无人值守锁屏与异常弹窗预案",
                "desc": "确认是否需要自动检测锁屏唤醒，以及 Excel 兼容性/登录失效等高频弹窗兜底。",
                "checked": False,
            },
            {
                "id": "req_idempotency",
                "title": "幂等性与断点续跑机制",
                "desc": "确认重复执行同一批次数据时如何避免重复录入/重复发信（如本地状态表或幂等锁）。",
                "checked": False,
            },
            {
                "id": "req_post_hooks",
                "title": "98_后置扩展钩子预留位",
                "desc": "默认预留可开关的邮件通知与结果归档钩子（config.ini general.enable_post_hook），默认关闭不干扰主流程。",
                "checked": True,
            },
            {
                "id": "req_mail_safety",
                "title": "邮件草稿模式与收件人白名单门控",
                "desc": "开发与 SIT 测试阶段邮件仅允许保存为 Outlook 草稿（[mail] send_mode=draft），通过开关切换直接发送；收件人/抄送必须校验白名单（如 EB.DEMO@ebhk.com）。",
                "checked": True,
            },
            {
                "id": "req_sit_evidence",
                "title": "SIT 取证埋点与测试计划",
                "desc": "在开发规划阶段即设计重点核验点位（关键截图、结构化 [SIT] 日志、数据检索快照及 Outlook .msg 存证）受 [sit] enable_evidence 控制。",
                "checked": True,
            },
        ],
        "notes": "",
    }


_CONFIG_LOADER_CODE = '''"""
1. 模块概述与路径: modules/config_loader.py - 读取项目专属英文 *_config.ini 配置与本地开发测试凭据
2. 依赖包: configparser, glob, os, pathlib (Python 标准库)
3. 入口函数与 importlib 示例:
   import importlib
   mod = importlib.import_module("modules.config_loader")
   self.init_result = mod.start_task({"config_path": "net_down_config.ini", "use_console_data": False})
4. 入参说明: params (dict) - {"config_path": str, "use_console_data": bool, "required_keys": list[tuple[str, str]]}
5. 出参说明: {"status": bool, "msg": str, "data": dict | None}
6. 对接注意事项: 所有配置文件统一放入 conf/<project_slug>_config.ini；use_console_data=False 时读取本地配置与 _local_dev_secrets.ini
"""

import configparser
import glob
from pathlib import Path
from typing import Any, Dict


class TaskProcessor:
    def execute(self, params: Dict[str, Any]) -> Dict[str, Any]:
        raw_cfg = str(params.get("config_path") or params.get("config_filename") or "config.ini").strip()
        cfg_path = Path(raw_cfg)
        project_root = Path(__file__).resolve().parents[2]
        if not cfg_path.exists() and not cfg_path.is_absolute():
            candidates = [
                Path("conf") / cfg_path.name,
                project_root / "conf" / cfg_path.name,
            ]
            for alt in candidates:
                if alt.exists():
                    cfg_path = alt
                    break
            if not cfg_path.exists():
                for pattern_dir in (Path("conf"), project_root / "conf"):
                    hits = sorted(glob.glob(str(pattern_dir / "*_config.ini")))
                    if hits:
                        cfg_path = Path(hits[0])
                        break
        if not cfg_path.exists():
            return {
                "status": False,
                "msg": f"配置文件不存在: {cfg_path.name}",
                "data": None,
            }

        parser = configparser.ConfigParser()
        parser.read(str(cfg_path), encoding="utf-8")

        parsed: Dict[str, Dict[str, str]] = {}
        for section in parser.sections():
            parsed[section] = dict(parser.items(section))

        # 开发期若 use_console_data=False，合并本地 _local_dev_secrets.ini 测试凭据（交付打包时强制排除）
        use_console = bool(params.get("use_console_data", False))
        local_secrets_path = cfg_path.parent / "_local_dev_secrets.ini"
        if not use_console and local_secrets_path.exists():
            sec_parser = configparser.ConfigParser()
            sec_parser.read(str(local_secrets_path), encoding="utf-8")
            for section in sec_parser.sections():
                parsed.setdefault(section, {}).update(dict(sec_parser.items(section)))

        required = params.get("required_keys") or []
        missing = [
            f"{sec}.{key}"
            for sec, key in required
            if not parser.has_option(sec, key) or not str(parser.get(sec, key)).strip()
        ]
        if missing:
            return {
                "status": False,
                "msg": f"缺少必填配置项: {', '.join(missing)}",
                "data": {"missing": missing},
            }

        return {
            "status": True,
            "msg": f"配置加载与校验通过 ({cfg_path.name}, use_console_data={use_console})",
            "data": {"config": parsed, "config_path": str(cfg_path), "use_console_data": use_console},
        }


def start_task(params: Dict[str, Any]) -> Dict[str, Any]:
    try:
        return TaskProcessor().execute(params or {})
    except Exception as exc:
        return {"status": False, "msg": f"config_loader 执行异常: {exc}", "data": None}
'''


_POST_HOOKS_CODE = '''"""
1. 模块概述与路径: modules/post_hooks.py - 98_后置扩展钩子（可开关的邮件通知与归档钩子）
2. 依赖包: datetime, pathlib, shutil (Python 标准库)
3. 入口函数与 importlib 示例:
   import importlib
   mod = importlib.import_module("modules.post_hooks")
   self.hook_result = mod.start_task({"enable_post_hook": False, "summary": "执行完成"})
4. 入参说明: params (dict) - {"enable_post_hook": bool, "mail_to": str, "archive_dir": str, "summary": str}
5. 出参说明: {"status": bool, "msg": str, "data": dict | None}
6. 对接注意事项: 默认由 config.ini [general].enable_post_hook 控制开关，关闭时快速跳过
"""

from datetime import datetime
from typing import Any, Dict


class TaskProcessor:
    def execute(self, params: Dict[str, Any]) -> Dict[str, Any]:
        enabled = str(params.get("enable_post_hook", False)).lower() in ("1", "true", "yes")
        if not enabled:
            return {
                "status": True,
                "msg": "后置扩展钩子未开启，已跳过",
                "data": {"skipped": True},
            }

        mail_to = str(params.get("mail_to") or "").strip()
        summary = str(params.get("summary") or "RPA 流程执行完毕").strip()
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        return {
            "status": True,
            "msg": f"后置钩子已触发 ({ts})",
            "data": {"skipped": False, "mail_to": mail_to, "summary": summary, "timestamp": ts},
        }


def start_task(params: Dict[str, Any]) -> Dict[str, Any]:
    try:
        return TaskProcessor().execute(params or {})
    except Exception as exc:
        return {"status": False, "msg": f"post_hooks 执行异常: {exc}", "data": None}
'''


_ERROR_HANDLER_CODE = '''"""
1. 模块概述与路径: modules/error_handler.py - 99_全局异常处理模块（自动桌面截图 + 中文审计日志 + Outlook 告警邮件）
2. 依赖包: configparser, datetime, pathlib, traceback, typing (标准库); PIL.ImageGrab, win32com.client (ISRPA预装，缺省自动降级)
3. 入口函数与 importlib 示例:
   import importlib
   mod = importlib.import_module("modules.error_handler")
   importlib.reload(mod)
   self.cleanup_status = mod.start_task({"err_msg": str(getattr(self, "error_msg", "")), "config_path": getattr(self, "config_path", "")})
4. 入参说明: params (dict) - {"err_msg": str, "config_path": str, "evidence_dir": str, "subject_prefix": str}
5. 出参说明: {"status": bool, "msg": str, "data": {"screenshot_path": str, "log_path": str, "mail_status": str, "mail_msg_path": str}}
6. 对接注意事项: 每步独立容错不二次抛错；告警邮件严格遵循 conf/<project>_config.ini 中 [mail] send_mode(draft/send) 与 recipient_whitelist 白名单门控
"""

import configparser
from datetime import datetime
from pathlib import Path
import traceback
from typing import Any, Dict, List


class TaskProcessor:
    def _load_mail_cfg(self, raw_cfg_path: str) -> Dict[str, str]:
        project_root = Path(__file__).resolve().parents[2]
        candidates: List[Path] = []
        if raw_cfg_path:
            p = Path(raw_cfg_path)
            candidates.append(p if p.is_absolute() else (project_root / "conf" / p.name))
        conf_dir = project_root / "conf"
        if conf_dir.is_dir():
            candidates.extend(sorted(conf_dir.glob("*_config.ini")))
            candidates.append(conf_dir / "config.ini")

        send_mode = "draft"
        mail_to = "EB.DEMO@ebhk.com"
        whitelist = "EB.DEMO@ebhk.com"
        for cand in candidates:
            if not cand.is_file():
                continue
            parser = configparser.ConfigParser()
            try:
                parser.read(str(cand), encoding="utf-8")
            except Exception:
                continue
            if parser.has_option("mail", "send_mode"):
                send_mode = str(parser.get("mail", "send_mode") or "draft").strip().lower() or "draft"
            if parser.has_option("mail", "recipient_whitelist"):
                whitelist = str(parser.get("mail", "recipient_whitelist") or "").strip()
            if parser.has_option("notify", "mail_to"):
                cand_to = str(parser.get("notify", "mail_to") or "").strip()
                if cand_to:
                    mail_to = cand_to
            break
        return {
            "send_mode": send_mode,
            "mail_to": mail_to,
            "whitelist": whitelist,
        }

    def execute(self, params: Dict[str, Any]) -> Dict[str, Any]:
        project_root = Path(__file__).resolve().parents[2]
        ev_dir_raw = str(params.get("evidence_dir") or "./sit_evidence").strip() or "./sit_evidence"
        ev_dir = Path(ev_dir_raw) if Path(ev_dir_raw).is_absolute() else (project_root / ev_dir_raw)
        ev_dir.mkdir(parents=True, exist_ok=True)

        now_dt = datetime.now()
        ts_file = now_dt.strftime("%Y%m%d_%H%M%S")
        ts_human = now_dt.strftime("%Y-%m-%d %H:%M:%S")
        err_msg = str(params.get("err_msg") or "未捕获详情").strip()

        # 1. 桌面全屏截图留证
        screenshot_path = ""
        try:
            from PIL import ImageGrab  # type: ignore

            shot_file = ev_dir / f"error_{ts_file}.png"
            img = ImageGrab.grab()
            img.save(str(shot_file))
            screenshot_path = str(shot_file)
        except Exception as shot_exc:
            screenshot_path = f"截图失败: {shot_exc}"

        # 2. 追加写入中文异常审计日志
        log_file = ev_dir / "error_audit.log"
        try:
            tb_tail = traceback.format_exc()
            log_line = (
                f"[{ts_human}] [GLOBAL_ERROR] err_msg={err_msg} | screenshot={screenshot_path}\\n"
            )
            if tb_tail and "NoneType: None" not in tb_tail:
                log_line += tb_tail + "\\n"
            with open(str(log_file), "a", encoding="utf-8") as af:
                af.write(log_line)
        except Exception:
            pass

        # 3. 邮件告警（严格遵循 draft/send 与白名单门控）
        mail_cfg = self._load_mail_cfg(str(params.get("config_path") or ""))
        allowed_set = {
            x.strip().lower()
            for x in mail_cfg["whitelist"].split(",")
            if x.strip()
        }
        raw_recips = [x.strip() for x in mail_cfg["mail_to"].split(",") if x.strip()]
        valid_recips = [r for r in raw_recips if (not allowed_set or r.lower() in allowed_set)]
        mail_status = "skipped"
        mail_msg_path = ""

        if valid_recips:
            try:
                import win32com.client  # type: ignore

                outlook = win32com.client.Dispatch("Outlook.Application")
                mail_item = outlook.CreateItem(0)
                subj_prefix = str(params.get("subject_prefix") or "[RPA异常告警]").strip()
                mail_item.To = "; ".join(valid_recips)
                mail_item.Subject = f"{subj_prefix} 流程异常中断 ({ts_human})"
                mail_item.Body = (
                    f"时间: {ts_human}\\n"
                    f"异常信息: {err_msg}\\n"
                    f"日志文件: {log_file}\\n"
                    f"现场截图: {screenshot_path}\\n"
                )
                if Path(screenshot_path).is_file():
                    mail_item.Attachments.Add(screenshot_path)
                msg_out = ev_dir / f"error_alert_{ts_file}.msg"
                mail_item.SaveAs(str(msg_out), 3)
                mail_msg_path = str(msg_out)
                if mail_cfg["send_mode"] == "send":
                    mail_item.Send()
                    mail_status = "sent"
                else:
                    mail_item.Save()
                    mail_status = "draft_saved"
            except Exception as mail_exc:
                mail_status = f"com_unavailable: {mail_exc}"
        else:
            mail_status = "blocked_by_whitelist"

        return {
            "status": True,
            "msg": f"已完成全局异常截图/日志/邮件处理 (mail={mail_status})",
            "data": {
                "timestamp": ts_human,
                "err_msg": err_msg,
                "screenshot_path": screenshot_path,
                "log_path": str(log_file),
                "mail_status": mail_status,
                "mail_msg_path": mail_msg_path,
            },
        }


def start_task(params: Dict[str, Any]) -> Dict[str, Any]:
    try:
        return TaskProcessor().execute(params or {})
    except Exception as exc:
        return {"status": False, "msg": f"error_handler 执行异常: {exc}", "data": None}
'''


_SUBFLOW_TERM_MAP: List[Tuple[str, str]] = [
    ("初始化与环境校验", "init_env"),
    ("初始化环境", "init_env"),
    ("环境校验", "init_env"),
    ("初始化", "init_env"),
    ("前置数据准备", "prepare_data"),
    ("前置准备", "prepare_data"),
    ("数据准备", "prepare_data"),
    ("核心业务流程", "core_business"),
    ("核心业务处理", "core_business"),
    ("核心业务", "core_business"),
    ("后置扩展钩子", "post_hooks"),
    ("扩展钩子", "post_hooks"),
    ("后置钩子", "post_hooks"),
    ("全局异常与清理", "error_cleanup"),
    ("全局异常", "error_cleanup"),
    ("异常与清理", "error_cleanup"),
    ("异常清理", "error_cleanup"),
    ("锁屏", "screen_lock"),
    ("批量", "batch"),
    ("定时", "scheduled"),
    ("登录", "login"),
    ("邮件", "mail"),
    ("转发", "forward"),
    ("下载", "download"),
    ("导出", "export"),
    ("导入", "import"),
    ("归档", "archive"),
    ("通知", "notify"),
    ("校验", "check"),
    ("检查", "check"),
    ("配置", "config"),
    ("计划", "schedule"),
    ("文件", "file"),
    ("目录", "file"),
    ("数据", "data"),
    ("报表", "report"),
    ("报告", "report"),
    ("清理", "cleanup"),
    ("异常", "error"),
    ("发送", "send"),
    ("读取", "read"),
    ("处理", "process"),
    ("测试", "test"),
    ("生成", "generate"),
]


def normalize_config_filename(project_name: str, explicit_filename: str = "") -> str:
    """统一生成纯英文定制配置文件名（<project_slug>_config.ini），避免在控制台流程文件中重名。"""
    raw = (explicit_filename or "").strip().replace("\\", "/")
    if "/" in raw:
        raw = raw.rsplit("/", 1)[-1]
    working = raw or (project_name or "").strip()
    if working.lower().endswith(".ini"):
        working = working[:-4]
    if working.lower().endswith("_config"):
        working = working[:-7]

    for cn_term, en_slug in _SUBFLOW_TERM_MAP:
        if cn_term in working:
            working = working.replace(cn_term, f"_{en_slug}_")

    cleaned = re.sub(r"[^a-z0-9_]+", "_", working.lower())
    cleaned = re.sub(r"_+", "_", cleaned).strip("_")
    if not cleaned:
        cleaned = "rpa_project"
    if not cleaned[0].isalpha():
        cleaned = f"proj_{cleaned}"
    cleaned = cleaned[:44].rstrip("_") or "rpa_project"
    return f"{cleaned}_config.ini"


def normalize_subflow_name(raw_name: str, layer_code: str = "") -> str:
    """规范化子流程命名：强制纯 ASCII 小写蛇形（sf_<layer>_<english_snake_case>），防跨编码解压乱码。"""
    lc_clean = re.sub(r"[^a-z0-9]", "", (layer_code or "02").strip().lower()) or "02"
    working = (raw_name or "").strip()
    if not working:
        return f"sf_{lc_clean}_subflow"[:64]

    for cn_term, en_slug in _SUBFLOW_TERM_MAP:
        if cn_term in working:
            working = working.replace(cn_term, f"_{en_slug}_")

    cleaned = re.sub(r"[^a-z0-9_]+", "_", working.lower())
    cleaned = re.sub(r"_+", "_", cleaned).strip("_")

    if not cleaned or cleaned == "sf":
        return f"sf_{lc_clean}_subflow"[:64]
    if re.fullmatch(r"\d+", cleaned):
        return f"sf_{cleaned}_subflow"[:64]
    if re.fullmatch(r"sf_\d+", cleaned):
        return f"{cleaned}_subflow"[:64]
    if cleaned[0].isdigit():
        cleaned = f"sf_{cleaned}"
    elif not cleaned[0].isalpha():
        cleaned = f"sf_{lc_clean}_{cleaned}"

    return cleaned[:64].rstrip("_") or f"sf_{lc_clean}_subflow"


def normalize_edge_pin(
    node_type: str,
    raw_pin: str,
    direction: str = "source",
    edge_kind: str = "flow",
) -> str:
    """将 AI 可能产出的语义引脚别名（如 true/false/flow_out/flow_in）统一归一化为艺赛旗与前端 ReactFlow 标准句柄名。"""
    pin = str(raw_pin or "").strip()
    low = pin.lower()
    nt = str(node_type or "").strip().lower()
    kind = str(edge_kind or "flow").strip().lower()

    if direction == "target":
        if kind == "data":
            if pin.startswith("EPin_Par") or pin == "EPC_upass":
                return pin
            if low in ("upass", "password", "pwd"):
                return "EPC_upass"
            return "EPin_Par|1" if nt == "if" else "EPin_Par"
        if not pin or low in ("flow_in", "in", "input", "default", "epin_flow_in", "start", "entry"):
            return "EPin_Flow_In"
        if not (pin.startswith("EPin_") or pin.startswith("EPC_")):
            return "EPin_Flow_In"
        return pin

    # direction == "source"
    if kind == "data":
        if pin in ("EPin_Ret", "EPin_Ret1"):
            return pin
        return "EPin_Ret" if nt in ("var_get", "set_val") else "EPin_Ret1"

    if nt == "if":
        if pin == "EPin_Flow_Out" or low in ("flow_out", "continue", "next", "after", "epin_flow_out"):
            return "EPin_Flow_Out"
        if pin == "EPin_Sub_Out|1" or low in ("true", "yes", "then", "1", "cond1", "condition1", "epin_sub_out1", "epin_flow_out1"):
            return "EPin_Sub_Out|1"
        if pin == "EPin_Sub_Out|2" or low in ("false", "no", "else", "2", "cond2", "condition2", "epin_sub_out2", "epin_flow_out2"):
            return "EPin_Sub_Out|2"
        m_sub = re.match(r"^epin_sub_out\|(\d+)$", low)
        if m_sub:
            return f"EPin_Sub_Out|{m_sub.group(1)}"
        m_num = re.match(r"^(?:cond(?:ition)?_?)?(\d+)$", low)
        if m_num:
            return f"EPin_Sub_Out|{m_num.group(1)}"
        return "EPin_Sub_Out|2" if kind == "exception" else "EPin_Sub_Out|1"

    if nt == "try":
        if pin in ("EPin_Flow_Out1", "EPin_Flow_Out2", "EPin_Flow_Out3"):
            return pin
        if kind == "exception":
            return "EPin_Flow_Out2"
        if low in ("continue", "next", "after"):
            return "EPin_Flow_Out"
        if low in ("try", "normal", "1", "true", "begin", "epin_sub_out|1", "epin_sub_out1", "epin_flow_out1", "epin_flow_out"):
            return "EPin_Flow_Out1"
        if low in ("catch", "except", "exception", "error", "err", "2", "false", "epin_sub_out|2", "epin_sub_out2", "epin_flow_out2"):
            return "EPin_Flow_Out2"
        if low in ("finally", "end", "finish", "3", "epin_sub_out|3", "epin_sub_out3", "epin_flow_out3"):
            return "EPin_Flow_Out3"
        return "EPin_Flow_Out1"

    if nt in ("for", "while"):
        if pin in ("EPin_Sub_Out1", "EPin_Sub_Out2", "EPin_Flow_Out"):
            return pin
        if low in ("body", "loop", "1", "true", "epin_sub_out|1", "epin_flow_out1"):
            return "EPin_Sub_Out1"
        if low in ("done", "after", "exit", "end", "2", "false", "epin_sub_out|2", "epin_flow_out2", "epin_flow_out", "flow_out", "out"):
            return "EPin_Sub_Out2"
        return "EPin_Sub_Out1"

    if nt == "sequence":
        m_seq = re.match(r"^epin_flow_out\|(\d+)$", low)
        if m_seq:
            return f"EPin_Flow_Out|{m_seq.group(1)}"
        m_alt = re.match(r"^(?:seq_?|step_?)?(\d+)$", low)
        if m_alt:
            return f"EPin_Flow_Out|{m_alt.group(1)}"
        return "EPin_Flow_Out|1"

    return "EPin_Flow_Out"


def normalize_flow_edges_pins(
    nodes: List[Dict[str, Any]],
    edges: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """根据节点类型批量归一化连线的 source_pin 与 target_pin，保留其余字段。"""
    node_type_by_id: Dict[str, str] = {}
    for n in nodes or []:
        if not isinstance(n, dict):
            continue
        nid = str(n.get("id") or "")
        if not nid:
            continue
        n_kind = str(n.get("node_kind") or "").strip().lower()
        n_type = str(n.get("type") or "").strip().lower()
        if n_kind == "start" or n_type == "start":
            node_type_by_id[nid] = "start"
        elif n_kind == "subflow":
            node_type_by_id[nid] = "subflow"
        else:
            node_type_by_id[nid] = n_type or n_kind or "code"

    try_has_out1: Set[str] = set()
    for raw_e in edges or []:
        if not isinstance(raw_e, dict):
            continue
        src = str(raw_e.get("source") or raw_e.get("source_subflow_id") or "")
        if node_type_by_id.get(src) != "try":
            continue
        raw_sp = str(raw_e.get("source_pin") or "").strip().lower()
        ekind = str(raw_e.get("kind") or "flow").strip().lower() or "flow"
        if ekind == "flow" and raw_sp in ("epin_flow_out1", "try", "normal", "1", "true", "begin", "epin_sub_out|1", "epin_sub_out1"):
            try_has_out1.add(src)

    seq_counters: Dict[str, int] = {}
    normalized: List[Dict[str, Any]] = []
    for raw_e in edges or []:
        if not isinstance(raw_e, dict):
            continue
        e = dict(raw_e)
        src = str(e.get("source") or e.get("source_subflow_id") or "")
        tgt = str(e.get("target") or e.get("target_subflow_id") or "")
        kind = str(e.get("kind") or "flow").strip().lower() or "flow"
        src_type = node_type_by_id.get(src, "")
        tgt_type = node_type_by_id.get(tgt, "")
        raw_spin = str(e.get("source_pin") or "")
        if src_type == "sequence" and not re.match(r"^epin_flow_out\|\d+$", raw_spin.strip().lower()):
            nxt_idx = seq_counters.get(src, 0) + 1
            seq_counters[src] = nxt_idx
            norm_spin = f"EPin_Flow_Out|{nxt_idx}"
        elif src_type == "try" and kind == "flow" and raw_spin.strip() == "EPin_Flow_Out" and src in try_has_out1:
            norm_spin = "EPin_Flow_Out"
        else:
            norm_spin = normalize_edge_pin(src_type, raw_spin, direction="source", edge_kind=kind)
        norm_tpin = normalize_edge_pin(tgt_type, str(e.get("target_pin") or ""), direction="target", edge_kind=kind)
        e["source_pin"] = norm_spin
        e["target_pin"] = norm_tpin
        e["kind"] = kind
        normalized.append(e)
    return normalized


def _is_control_flow_in_edge(edge: Dict[str, Any]) -> bool:
    kind = str(edge.get("kind") or "flow").strip().lower() or "flow"
    tpin = str(edge.get("target_pin") or "EPin_Flow_In").strip() or "EPin_Flow_In"
    return kind == "flow" and tpin == "EPin_Flow_In"


def _compute_flow_depths(
    nodes: List[Dict[str, Any]],
    flow_edges: List[Dict[str, Any]],
) -> Dict[str, int]:
    adj: Dict[str, List[str]] = {}
    in_deg: Dict[str, int] = {}
    start_ids: List[str] = []
    all_ids: List[str] = []
    for n in nodes:
        nid = str(n.get("id") or "").strip()
        if not nid:
            continue
        all_ids.append(nid)
        in_deg.setdefault(nid, 0)
        n_kind = str(n.get("node_kind") or "").strip().lower()
        n_type = str(n.get("type") or "").strip().lower()
        if n_kind == "start" or n_type == "start":
            start_ids.append(nid)
    for e in flow_edges:
        src = str(e.get("source") or e.get("source_subflow_id") or "").strip()
        tgt = str(e.get("target") or e.get("target_subflow_id") or "").strip()
        if src and tgt and src != tgt:
            adj.setdefault(src, []).append(tgt)
            in_deg[tgt] = in_deg.get(tgt, 0) + 1

    roots = list(start_ids) or [nid for nid in all_ids if in_deg.get(nid, 0) == 0] or all_ids[:1]
    depths: Dict[str, int] = {}
    q: deque = deque()
    for r in roots:
        if r not in depths:
            depths[r] = 0
            q.append(r)
    while q:
        cur = q.popleft()
        cur_d = depths[cur]
        for nxt in adj.get(cur, []):
            if nxt not in depths:
                depths[nxt] = cur_d + 1
                q.append(nxt)
    return depths


def _collect_ancestors(
    start_node: str,
    rev_adj: Dict[str, List[str]],
) -> Set[str]:
    seen: Set[str] = {start_node}
    q: deque = deque([start_node])
    while q:
        cur = q.popleft()
        for prev_id in rev_adj.get(cur, []):
            if prev_id not in seen:
                seen.add(prev_id)
                q.append(prev_id)
    return seen


def _is_reachable_flow(
    src_id: str,
    target_id: str,
    flow_edges: List[Dict[str, Any]],
) -> bool:
    if src_id == target_id:
        return True
    adj: Dict[str, List[str]] = {}
    for e in flow_edges:
        s = str(e.get("source") or e.get("source_subflow_id") or "").strip()
        t = str(e.get("target") or e.get("target_subflow_id") or "").strip()
        if s and t:
            adj.setdefault(s, []).append(t)
    seen: Set[str] = {src_id}
    q: deque = deque([src_id])
    while q:
        cur = q.popleft()
        for nxt in adj.get(cur, []):
            if nxt == target_id:
                return True
            if nxt not in seen:
                seen.add(nxt)
                q.append(nxt)
    return False


def lift_diamond_convergences(
    nodes: List[Dict[str, Any]],
    edges: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """消除多条控制流汇聚到同一节点 EPin_Flow_In 的菱形合流，自动提升为最近公共 IF/For/While/Try 的 EPin_Flow_Out 主干续接。"""
    node_list = [n for n in (nodes or []) if isinstance(n, dict) and n.get("id")]
    node_type_by_id: Dict[str, str] = {}
    for n in node_list:
        nid = str(n.get("id") or "").strip()
        n_kind = str(n.get("node_kind") or "").strip().lower()
        n_type = str(n.get("type") or "").strip().lower()
        node_type_by_id[nid] = n_type or n_kind or "code"

    non_ctrl_edges: List[Dict[str, Any]] = []
    ctrl_edges: List[Dict[str, Any]] = []
    has_subflow_fields = False
    for raw_e in edges or []:
        if not isinstance(raw_e, dict):
            continue
        e = copy.deepcopy(raw_e)
        if "source_subflow_id" in e or "target_subflow_id" in e:
            has_subflow_fields = True
        if _is_control_flow_in_edge(e):
            src = str(e.get("source") or e.get("source_subflow_id") or "").strip()
            tgt = str(e.get("target") or e.get("target_subflow_id") or "").strip()
            if src and tgt and src != tgt:
                e["source"] = src
                e["target"] = tgt
                e["target_pin"] = "EPin_Flow_In"
                e["kind"] = "flow"
                ctrl_edges.append(e)
        else:
            non_ctrl_edges.append(e)

    def _make_flow_edge(src_id: str, spin: str, tgt_id: str) -> Dict[str, Any]:
        new_e: Dict[str, Any] = {
            "id": f"e_lift_{src_id}_{tgt_id}",
            "source": src_id,
            "target": tgt_id,
            "source_pin": spin,
            "target_pin": "EPin_Flow_In",
            "kind": "flow",
        }
        if has_subflow_fields:
            new_e["source_subflow_id"] = src_id
            new_e["target_subflow_id"] = tgt_id
        return new_e

    max_rounds = max(3, len(node_list) + 2)
    for _ in range(max_rounds):
        in_edges_by_tgt: Dict[str, List[Dict[str, Any]]] = {}
        for e in ctrl_edges:
            tgt = str(e.get("target") or "")
            in_edges_by_tgt.setdefault(tgt, []).append(e)

        multi_tgt = ""
        for tgt, elist in in_edges_by_tgt.items():
            if len(elist) > 1:
                multi_tgt = tgt
                break
        if not multi_tgt:
            break

        converging = in_edges_by_tgt[multi_tgt]
        # 排除指向 multi_tgt 的边，向上求所有源节点的公共祖先
        rev_adj: Dict[str, List[str]] = {}
        try_with_out1: Set[str] = set()
        for e in ctrl_edges:
            s = str(e.get("source") or "")
            t = str(e.get("target") or "")
            sp = str(e.get("source_pin") or "EPin_Flow_Out")
            if sp == "EPin_Flow_Out1":
                try_with_out1.add(s)
            if t != multi_tgt:
                rev_adj.setdefault(t, []).append(s)

        ancestor_sets = [_collect_ancestors(str(e.get("source") or ""), rev_adj) for e in converging]
        common_ancestors = set.intersection(*ancestor_sets) if ancestor_sets else set()
        depths = _compute_flow_depths(node_list, ctrl_edges)

        branch_candidates = [
            aid
            for aid in common_ancestors
            if aid != multi_tgt
            and (
                node_type_by_id.get(aid) in ("if", "for", "while")
                or (node_type_by_id.get(aid) == "try" and aid in try_with_out1)
            )
        ]

        # 先移除指向 multi_tgt 的全部汇合边
        ctrl_edges = [e for e in ctrl_edges if str(e.get("target") or "") != multi_tgt]

        if branch_candidates:
            lca = max(branch_candidates, key=lambda aid: depths.get(aid, -1))
            # 检查 lca 是否已有 EPin_Flow_Out 出边
            cont_map: Dict[str, str] = {}
            for e in ctrl_edges:
                if str(e.get("source_pin") or "") == "EPin_Flow_Out":
                    cont_map.setdefault(str(e.get("source") or ""), str(e.get("target") or ""))

            if lca not in cont_map:
                ctrl_edges.append(_make_flow_edge(lca, "EPin_Flow_Out", multi_tgt))
            else:
                existing_cont = cont_map[lca]
                if not _is_reachable_flow(existing_cont, multi_tgt, ctrl_edges):
                    tail = existing_cont
                    visited_tail: Set[str] = {tail}
                    while tail in cont_map and cont_map[tail] not in visited_tail:
                        tail = cont_map[tail]
                        visited_tail.add(tail)
                    ctrl_edges.append(_make_flow_edge(tail, "EPin_Flow_Out", multi_tgt))
        else:
            # 无公共分支容器（同一节点或线性链误连多条入边）：仅保留第一条入边
            ctrl_edges.append(converging[0])

    # 最终单引脚出度与单入度严格兜底：每个 (source, source_pin) 与每个 target 最多只保留一条控制流边
    seen_out_pin: Set[Tuple[str, str]] = set()
    seen_in_tgt: Set[str] = set()
    clean_ctrl: List[Dict[str, Any]] = []
    for e in ctrl_edges:
        src = str(e.get("source") or "")
        tgt = str(e.get("target") or "")
        spin = str(e.get("source_pin") or "EPin_Flow_Out")
        if (src, spin) in seen_out_pin or tgt in seen_in_tgt:
            continue
        seen_out_pin.add((src, spin))
        seen_in_tgt.add(tgt)
        clean_ctrl.append(e)

    return clean_ctrl + non_ctrl_edges


def ensure_subflow_start_node(flow_ir: Optional[Dict[str, Any]], fallback_name: str = "sf_02_subflow") -> Dict[str, Any]:
    """确保任意子流程 Flow IR 均包含且以不可删除的「开始」节点为起点。"""
    base = dict(flow_ir) if isinstance(flow_ir, dict) else {}
    nodes = [dict(n) for n in (base.get("nodes") or []) if isinstance(n, dict)]
    edges = [dict(e) for e in (base.get("edges") or []) if isinstance(e, dict)]

    has_start = any(str(n.get("type") or "").strip().lower() == "start" for n in nodes)
    if not has_start:
        min_x = 180
        first_y = 140
        if nodes:
            xs = [float((n.get("pos") or {}).get("x", 180)) for n in nodes]
            min_x = int(min(xs))
            first_y = int(float((nodes[0].get("pos") or {}).get("y", 140)))
            # 若最左侧节点坐标太靠左，整体右移留出开始节点空间
            if min_x < 180:
                shift = 200 - min_x
                for n in nodes:
                    pos = dict(n.get("pos") or {})
                    pos["x"] = float(pos.get("x", 0)) + shift
                    n["pos"] = pos
                min_x = 200

        start_node: Dict[str, Any] = {
            "id": "start",
            "type": "start",
            "title": "开始",
            "note": "流程起始节点",
            "params": {},
            "pos": {"x": max(20, min_x - 160), "y": first_y},
        }

        incoming_targets = {
            str(e.get("target") or "")
            for e in edges
            if str(e.get("kind") or "flow") == "flow" and e.get("target")
        }
        entry_candidates = [
            str(n.get("id") or "")
            for n in nodes
            if str(n.get("id") or "")
            and str(n.get("id") or "") not in incoming_targets
            and str(n.get("type") or "") not in ("var_get", "var_set")
        ]
        if not entry_candidates and nodes:
            first_id = str(nodes[0].get("id") or "")
            if first_id:
                entry_candidates = [first_id]

        nodes.insert(0, start_node)
        for target_id in entry_candidates[:1]:
            edges.insert(
                0,
                {
                    "source": "start",
                    "source_pin": "EPin_Flow_Out",
                    "target": target_id,
                    "target_pin": "EPin_Flow_In",
                    "kind": "flow",
                },
            )

    edges = normalize_flow_edges_pins(nodes, edges)
    edges = lift_diamond_convergences(nodes, edges)
    safe_name = normalize_subflow_name(str(base.get("name") or fallback_name))
    return {
        "subflow_id": str(base.get("subflow_id") or "sf_02"),
        "name": safe_name,
        "nodes": nodes,
        "edges": edges,
        **({"external_edges": base["external_edges"]} if isinstance(base.get("external_edges"), list) else {}),
    }


def build_default_main_flow(subflows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """根据子流程列表构建顶层 Main 编排画布（含「开始」、全局 Try/IF 逻辑控制节点与上下游传参连线）。"""
    nodes: List[Dict[str, Any]] = [
        {
            "id": "start",
            "node_kind": "start",
            "type": "start",
            "title": "开始",
            "pos": {"x": 20, "y": 165},
        },
        {
            "id": "logic_try_main",
            "node_kind": "logic",
            "type": "try",
            "title": "全局 Try 异常捕获",
            "note": "包裹主干流程，未捕获异常统一转交 sf_99 清理",
            "params": {},
            "pos": {"x": 185, "y": 145},
        },
    ]
    normal_sfs: List[Dict[str, Any]] = []
    cleanup_sf: Optional[Dict[str, Any]] = None

    for sf in subflows:
        if str(sf.get("layer_code") or "") == "99" and cleanup_sf is None:
            cleanup_sf = sf
        else:
            normal_sfs.append(sf)

    edges: List[Dict[str, Any]] = [
        {
            "id": "me_start",
            "source": "start",
            "target": "logic_try_main",
            "source_subflow_id": "start",
            "target_subflow_id": "logic_try_main",
            "source_pin": "EPin_Flow_Out",
            "target_pin": "EPin_Flow_In",
            "kind": "flow",
            "data_contract": "流程启动",
        }
    ]

    cursor_x = 460
    edge_seq = 1
    clean_id = str(cleanup_sf.get("id") or cleanup_sf.get("subflow_id") or "sf_99") if cleanup_sf is not None else ""

    if normal_sfs:
        first_id = str(normal_sfs[0].get("id") or normal_sfs[0].get("subflow_id") or "")
        if first_id:
            edges.append(
                {
                    "id": f"me_{edge_seq}",
                    "source": "logic_try_main",
                    "target": first_id,
                    "source_subflow_id": "logic_try_main",
                    "target_subflow_id": first_id,
                    "source_pin": "EPin_Flow_Out1",
                    "target_pin": "EPin_Flow_In",
                    "kind": "flow",
                    "data_contract": "进入主干 Try 块",
                }
            )
            edge_seq += 1
        if clean_id:
            edges.append(
                {
                    "id": "me_try_catch_99",
                    "source": "logic_try_main",
                    "target": clean_id,
                    "source_subflow_id": "logic_try_main",
                    "target_subflow_id": clean_id,
                    "source_pin": "EPin_Flow_Out2",
                    "target_pin": "EPin_Flow_In",
                    "kind": "exception",
                    "data_contract": "捕获全局异常 err_msg",
                }
            )

    for idx, sf in enumerate(normal_sfs):
        sf_id = str(sf.get("id") or sf.get("subflow_id") or f"sf_{idx}")
        layer_code = str(sf.get("layer_code") or "")
        nodes.append(
            {
                "id": sf_id,
                "node_kind": "subflow",
                "subflow_id": sf_id,
                "pos": {"x": cursor_x, "y": 120},
            }
        )
        cursor_x += 340

        if idx >= len(normal_sfs) - 1:
            continue

        next_sf = normal_sfs[idx + 1]
        next_id = str(next_sf.get("id") or next_sf.get("subflow_id") or "")
        if not next_id:
            continue

        src_outs = sf.get("outputs") if isinstance(sf.get("outputs"), list) else []
        out_names = [str(o.get("name") or "") for o in src_outs if isinstance(o, dict) and o.get("name")]
        contract = ", ".join(out_names[:3]) if out_names else "流程控制信号"

        # 主干子流程线性直连；任意子流程内部异常由 raise 统一穿透至顶层 logic_try_main -> sf_99 截图+日志+邮件
        edges.append(
            {
                "id": f"me_{edge_seq}",
                "source": sf_id,
                "target": next_id,
                "source_subflow_id": sf_id,
                "target_subflow_id": next_id,
                "source_pin": "EPin_Flow_Out",
                "target_pin": "EPin_Flow_In",
                "kind": "flow",
                "data_contract": contract,
            }
        )
        edge_seq += 1

    if cleanup_sf is not None:
        mid_x = max(460, int(cursor_x / 2) - 140)
        nodes.append(
            {
                "id": clean_id,
                "node_kind": "subflow",
                "subflow_id": clean_id,
                "pos": {"x": mid_x, "y": 420},
            }
        )

    return {"nodes": nodes, "edges": edges}


def build_default_skeleton(project_name: str, config_filename: str = "") -> Dict[str, Any]:
    """生成标准 5 层 RPA 生命周期骨架、默认双层参数账本（含 use_console_data 开关）与基础 Python 模块。"""
    cfg_fname = normalize_config_filename(project_name, config_filename)
    subflows: List[Dict[str, Any]] = [
        {
            "layer_code": "00",
            "name": "sf_00_init_env",
            "description": f"根据 use_console_data 开关拉取控制台文件({cfg_fname})与凭据，或直接加载本地 conf/{cfg_fname}",
            "inputs": [
                {"name": cfg_fname, "type": "file", "desc": f"项目专属英文配置文件 conf/{cfg_fname}"},
                {"name": "self.use_console_data", "type": "bool", "desc": "是否调用控制平台数据开关（默认 False 走本地配置）"},
            ],
            "outputs": [
                {"name": "self.init_result", "type": "dict", "desc": "校验结果与全量配置字典"},
            ],
            "sort_order": 0,
            "acceptance_status": "draft",
            "flow_ir": {
                "subflow_id": "sf_00_init",
                "name": "sf_00_init_env",
                "nodes": [
                    {
                        "id": "n_if_console",
                        "type": "if",
                        "title": "是否调用控制台数据",
                        "note": "False=本地开发测试(默认)，True=从APA Console下载配置文件并获取密码资产",
                        "params": {
                            "conditions": [
                                {"value": "bool(getattr(self, 'use_console_data', False))", "mode": 2, "name": "启用控制台数据"}
                            ]
                        },
                        "pos": {"x": 140, "y": 140},
                    },
                    {
                        "id": "n_dl_cfg",
                        "type": "cloud_download_file",
                        "title": "下载控制台配置文件",
                        "note": f"从 APA Console 流程文件下载 {cfg_fname} 至 conf/",
                        "params": {
                            "file_name": cfg_fname,
                            "down_path": "./conf",
                            "owner_scope": "user",
                            "is_lasted": "True",
                            "whether_overwrite": "True",
                            "output_var": "downloaded_cfg_path",
                        },
                        "pos": {"x": 420, "y": 40},
                    },
                    {
                        "id": "n_get_unlock",
                        "type": "cloud_get_var",
                        "title": "获取控制台凭据变量",
                        "note": "仅敏感账号/密码走控制台变量获取，常规参数放配置文件",
                        "params": {
                            "var_name": "PC_Unlock_Password",
                            "timeout": "5",
                            "output_var": "pc_unlock_password",
                        },
                        "pos": {"x": 700, "y": 40},
                    },
                    {
                        "id": "n_local_log",
                        "type": "log",
                        "title": "本地开发模式提示",
                        "note": f"use_console_data=False，直接读取 conf/{cfg_fname}",
                        "params": {
                            "outputs": [
                                {"value": f'"[00_初始化] use_console_data=False，使用本地 conf/{cfg_fname} 与测试凭据"', "mode": 2, "name": "Output"}
                            ]
                        },
                        "pos": {"x": 420, "y": 240},
                    },
                    {
                        "id": "n1",
                        "type": "module_call",
                        "title": "加载配置并校验环境",
                        "note": f"读取 conf/{cfg_fname} 并校验工作目录",
                        "params": {
                            "module_name": "config_loader",
                            "result_var": "init_result",
                            "code": (
                                f"# 【节点功能】加载 conf/{cfg_fname} 并校验项目初始化环境\n"
                                "# 【输出变量】self.init_result\n"
                                "import importlib\n"
                                '_mod = importlib.import_module("modules.config_loader")\n'
                                "importlib.reload(_mod)\n"
                                f'self.init_result = _mod.start_task({{"config_path": "{cfg_fname}", "use_console_data": bool(getattr(self, "use_console_data", False))}})\n'
                                'print(f"[00_init] -> {self.init_result}")\n'
                            ),
                        },
                        "pos": {"x": 980, "y": 140},
                    },
                    {
                        "id": "n2",
                        "type": "if",
                        "title": "初始化是否成功",
                        "note": "校验 init_result['status']",
                        "params": {
                            "conditions": [
                                {"value": "bool(self.init_result.get('status'))", "mode": 2, "name": "Condition 1"}
                            ]
                        },
                        "pos": {"x": 1240, "y": 140},
                    },
                    {
                        "id": "n3",
                        "type": "log",
                        "title": "记录初始化成功",
                        "note": "输出初始化状态日志",
                        "params": {"outputs": [{"value": '"[00_初始化] 环境校验通过"', "mode": 2, "name": "Output"}]},
                        "pos": {"x": 1520, "y": 60},
                    },
                    {
                        "id": "n4",
                        "type": "raise",
                        "title": "环境校验失败中断",
                        "note": "抛出初始化异常交由 99 层处理",
                        "params": {"raise_content": f"'初始化校验失败，请检查 conf/{cfg_fname}'"},
                        "pos": {"x": 1520, "y": 240},
                    },
                ],
                "edges": [
                    {"source": "n_if_console", "source_pin": "EPin_Flow_Out", "target": "n1", "target_pin": "EPin_Flow_In", "kind": "flow"},
                    {"source": "n_if_console", "source_pin": "EPin_Sub_Out|1", "target": "n_dl_cfg", "target_pin": "EPin_Flow_In", "kind": "flow"},
                    {"source": "n_dl_cfg", "source_pin": "EPin_Flow_Out", "target": "n_get_unlock", "target_pin": "EPin_Flow_In", "kind": "flow"},
                    {"source": "n_if_console", "source_pin": "EPin_Sub_Out|2", "target": "n_local_log", "target_pin": "EPin_Flow_In", "kind": "flow"},
                    {"source": "n1", "source_pin": "EPin_Flow_Out", "target": "n2", "target_pin": "EPin_Flow_In", "kind": "flow"},
                    {"source": "n2", "source_pin": "EPin_Sub_Out|1", "target": "n3", "target_pin": "EPin_Flow_In", "kind": "flow"},
                    {"source": "n2", "source_pin": "EPin_Sub_Out|2", "target": "n4", "target_pin": "EPin_Flow_In", "kind": "flow"},
                ],
            },
        },
        {
            "layer_code": "01",
            "name": "sf_01_prepare_data",
            "description": "收集、校验并清洗本批次业务所需的原始输入文件与前置条件",
            "inputs": [
                {"name": "self.init_result", "type": "dict", "desc": "已解析的 config.ini 路径配置"},
            ],
            "outputs": [
                {"name": "self.prepare_result", "type": "dict", "desc": "清洗就绪的输入文件路径与校验摘要"},
            ],
            "sort_order": 1,
            "acceptance_status": "draft",
            "flow_ir": {
                "subflow_id": "sf_01_prepare",
                "name": "sf_01_prepare_data",
                "nodes": [
                    {
                        "id": "n1",
                        "type": "log",
                        "title": "开始前置数据准备",
                        "note": "读取待处理清单 / 邮件 / 输入文件",
                        "params": {"outputs": [{"value": '"[01_准备] 开始前置数据准备"', "mode": 2, "name": "Output"}]},
                        "pos": {"x": 160, "y": 140},
                    }
                ],
                "edges": [],
            },
        },
        {
            "layer_code": "02",
            "name": "sf_02_core_business",
            "description": f"执行「{project_name}」核心自动化处理与业务系统交互",
            "inputs": [
                {"name": "self.prepare_result", "type": "dict", "desc": "前置校验通过的业务数据清单"},
            ],
            "outputs": [
                {"name": "self.core_result", "type": "dict", "desc": "业务处理产物路径与汇总统计"},
            ],
            "sort_order": 2,
            "acceptance_status": "draft",
            "flow_ir": {
                "subflow_id": "sf_02_core",
                "name": "sf_02_core_business",
                "nodes": [
                    {
                        "id": "n1",
                        "type": "log",
                        "title": "核心业务流程入口",
                        "note": f"项目 {project_name} 核心自动化步骤",
                        "params": {"outputs": [{"value": '"[02_核心] 开始核心业务处理"', "mode": 2, "name": "Output"}]},
                        "pos": {"x": 160, "y": 140},
                    }
                ],
                "edges": [],
            },
        },
        {
            "layer_code": "98",
            "name": "sf_98_post_hooks",
            "description": "按开关触发结果归档、邮件汇报或状态回传等后置通知动作",
            "inputs": [
                {"name": "self.core_result", "type": "dict", "desc": "核心流程生成的产物与执行摘要"},
            ],
            "outputs": [
                {"name": "self.hook_result", "type": "dict", "desc": "后置通知/归档执行结果"},
            ],
            "sort_order": 3,
            "acceptance_status": "draft",
            "flow_ir": {
                "subflow_id": "sf_98_hooks",
                "name": "sf_98_post_hooks",
                "nodes": [
                    {
                        "id": "n1",
                        "type": "module_call",
                        "title": "执行可选后置钩子",
                        "note": "受 config.ini [general].enable_post_hook 控制",
                        "params": {
                            "module_name": "post_hooks",
                            "result_var": "hook_result",
                            "code": (
                                "# 【节点功能】触发可开关的邮件通知/归档后置钩子\n"
                                "# 【输出变量】self.hook_result\n"
                                "import importlib\n"
                                '_mod = importlib.import_module("modules.post_hooks")\n'
                                "importlib.reload(_mod)\n"
                                '_cfg = (getattr(self, "init_result", {}) or {}).get("data", {}).get("config", {})\n'
                                '_gen = _cfg.get("general", {})\n'
                                '_notify = _cfg.get("notify", {})\n'
                                "self.hook_result = _mod.start_task({\n"
                                '    "enable_post_hook": _gen.get("enable_post_hook", "false"),\n'
                                '    "mail_to": _notify.get("mail_to", ""),\n'
                                "})\n"
                                'print(f"[98_hooks] -> {self.hook_result}")\n'
                            ),
                        },
                        "pos": {"x": 160, "y": 140},
                    }
                ],
                "edges": [],
            },
        },
        {
            "layer_code": "99",
            "name": "sf_99_error_cleanup",
            "description": "捕获全局未处理异常，统一执行桌面截图、写入中文审计日志并生成告警邮件草稿/通知",
            "inputs": [
                {"name": "err_msg", "type": "string", "desc": "上游抛出的异常上下文信息"},
            ],
            "outputs": [
                {"name": "cleanup_status", "type": "bool", "desc": "截图/日志/邮件告警与资源清理状态"},
            ],
            "sort_order": 4,
            "acceptance_status": "draft",
            "flow_ir": {
                "subflow_id": "sf_99_cleanup",
                "name": "sf_99_error_cleanup",
                "nodes": [
                    {
                        "id": "n1",
                        "type": "log",
                        "title": "记录异常与资源清理",
                        "note": "输出异常上下文并触发截图/日志/邮件告警",
                        "params": {"outputs": [{"value": '"[99_异常清理] 捕获全局异常，开始截图/写日志/发告警邮件"', "mode": 2, "name": "Output"}]},
                        "pos": {"x": 160, "y": 140},
                    },
                    {
                        "id": "n2",
                        "type": "module_call",
                        "title": "异常截图日志与邮件告警",
                        "note": "调用 modules/error_handler.py 执行截图+日志+白名单邮件",
                        "params": {
                            "module_name": "error_handler",
                            "result_var": "cleanup_status",
                            "code": (
                                "# 【节点功能】全局异常截图、写审计日志并生成告警邮件\n"
                                "# 【输出变量】self.cleanup_status\n"
                                "import importlib\n"
                                '_mod = importlib.import_module("modules.error_handler")\n'
                                "importlib.reload(_mod)\n"
                                "self.cleanup_status = _mod.start_task({\n"
                                '    "err_msg": str(getattr(self, "error_msg", getattr(self, "err_message", ""))),\n'
                                '    "config_path": str(getattr(self, "config_path", "")),\n'
                                "})\n"
                                'print(f"[99_error_handler] -> {self.cleanup_status}")\n'
                            ),
                        },
                        "pos": {"x": 420, "y": 140},
                    },
                ],
                "edges": [
                    {"source": "n1", "source_pin": "EPin_Flow_Out", "target": "n2", "target_pin": "EPin_Flow_In", "kind": "flow"},
                ],
            },
        },
    ]

    configs: List[Dict[str, str]] = [
        {
            "kind": "config_ini",
            "section": "paths",
            "key_name": "dir_work",
            "default_value": "./work_data",
            "var_type": "path",
            "description": "项目工作数据根目录（相对项目或配置路径）",
        },
        {
            "kind": "config_ini",
            "section": "general",
            "key_name": "enable_post_hook",
            "default_value": "false",
            "var_type": "bool",
            "description": "98_后置扩展钩子开关（true/false）",
        },
        {
            "kind": "config_ini",
            "section": "notify",
            "key_name": "mail_to",
            "default_value": "",
            "var_type": "string",
            "description": "后置钩子结果通知收件人（留空则不发信）",
        },
        {
            "kind": "config_ini",
            "section": "mail",
            "key_name": "send_mode",
            "default_value": "draft",
            "var_type": "string",
            "description": "邮件安全模式：开发/SIT 强制 draft（仅存 Outlook 草稿）；验收放行后改为 send",
        },
        {
            "kind": "config_ini",
            "section": "mail",
            "key_name": "recipient_whitelist",
            "default_value": "EB.DEMO@ebhk.com",
            "var_type": "string",
            "description": "允许写入/发送的收件人邮箱白名单（英文逗号分隔，非白名单一律阻断）",
        },
        {
            "kind": "config_ini",
            "section": "sit",
            "key_name": "enable_evidence",
            "default_value": "true",
            "var_type": "bool",
            "description": "是否启用 SIT 验证取证埋点（关键步骤截图、日志、数据快照及 .msg 邮件存证）",
        },
        {
            "kind": "config_ini",
            "section": "sit",
            "key_name": "evidence_dir",
            "default_value": "./sit_evidence",
            "var_type": "path",
            "description": "SIT 验证取证产物归档相对目录",
        },
        {
            "kind": "cloud_var",
            "section": "credential",
            "key_name": "PC_Unlock_Password",
            "default_value": "",
            "var_type": "password",
            "description": "艺赛旗控制台云端资产变量示例（解锁屏密码）",
        },
        {
            "kind": "self_var",
            "section": "runtime",
            "key_name": "self.use_console_data",
            "default_value": "False",
            "var_type": "bool",
            "description": "是否调用控制平台数据开关（False=开发测试期读取本地conf与测试参数；True=上线期从控制台下载）",
        },
        {
            "kind": "self_var",
            "section": "runtime",
            "key_name": "self.init_result",
            "default_value": "dict",
            "var_type": "object",
            "description": "00 层配置加载返回值（供后续节点与 IF 分支读取）",
        },
        {
            "kind": "self_var",
            "section": "runtime",
            "key_name": "self.hook_result",
            "default_value": "dict",
            "var_type": "object",
            "description": "98 层后置扩展钩子执行返回值",
        },
    ]

    modules: List[Dict[str, str]] = [
        {
            "filename": "modules/config_loader.py",
            "summary": "读取并校验项目 config.ini 配置与必填参数",
            "code": _CONFIG_LOADER_CODE.strip() + "\n",
        },
        {
            "filename": "modules/post_hooks.py",
            "summary": "98_后置扩展钩子（可开关的邮件通知与归档钩子）",
            "code": _POST_HOOKS_CODE.strip() + "\n",
        },
        {
            "filename": "modules/error_handler.py",
            "summary": "99_全局异常处理（桌面截图 + 中文审计日志 + 白名单告警邮件）",
            "code": _ERROR_HANDLER_CODE.strip() + "\n",
        },
    ]

    for sf in subflows:
        sf["flow_ir"] = ensure_subflow_start_node(sf.get("flow_ir"), fallback_name=str(sf.get("name") or "子流程"))

    return {
        "subflows": subflows,
        "configs": configs,
        "modules": modules,
        "requirements_ledger": build_default_requirements_ledger(),
    }
