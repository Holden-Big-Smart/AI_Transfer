# -*- coding: utf-8 -*-
"""新建 RPA 项目默认注入：标准 5 层生命周期骨架、需求预审清单、双层参数账本与规范 Python 模块。

严格兼容 Python 3.8（纯标准库）。
"""

from typing import Any, Dict, List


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
        ],
        "notes": "",
    }


_CONFIG_LOADER_CODE = '''"""
1. 模块概述与路径: modules/config_loader.py - 读取项目 config.ini 并校验运行目录与关键配置项
2. 依赖包: configparser, os, pathlib (Python 标准库)
3. 入口函数与 importlib 示例:
   import importlib
   mod = importlib.import_module("modules.config_loader")
   self.init_result = mod.start_task({"config_path": "config.ini"})
4. 入参说明: params (dict) - {"config_path": str, "required_keys": list[tuple[str, str]]}
5. 出参说明: {"status": bool, "msg": str, "data": dict | None}
6. 对接注意事项: 严禁在流程节点硬编码绝对路径，所有环境差异项均通过本模块读取
"""

import configparser
from pathlib import Path
from typing import Any, Dict


class TaskProcessor:
    def execute(self, params: Dict[str, Any]) -> Dict[str, Any]:
        cfg_path = Path(str(params.get("config_path") or "config.ini"))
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
            "msg": "配置加载与校验通过",
            "data": {"config": parsed},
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


def build_default_main_flow(subflows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """根据子流程列表构建顶层 Main 编排画布节点与默认上下游传参连线。"""
    nodes: List[Dict[str, Any]] = []
    normal_sfs: List[Dict[str, Any]] = []
    cleanup_sf: Optional[Dict[str, Any]] = None

    for sf in subflows:
        if str(sf.get("layer_code") or "") == "99" and cleanup_sf is None:
            cleanup_sf = sf
        else:
            normal_sfs.append(sf)

    for idx, sf in enumerate(normal_sfs):
        sf_id = str(sf.get("id") or sf.get("subflow_id") or f"sf_{idx}")
        nodes.append(
            {
                "id": f"m_{sf_id}",
                "subflow_id": sf_id,
                "pos": {"x": 80 + idx * 320, "y": 130},
            }
        )

    if cleanup_sf is not None:
        c_id = str(cleanup_sf.get("id") or cleanup_sf.get("subflow_id") or "sf_99")
        mid_x = max(240, int((len(normal_sfs) * 320) / 2))
        nodes.append(
            {
                "id": f"m_{c_id}",
                "subflow_id": c_id,
                "pos": {"x": mid_x, "y": 380},
            }
        )

    edges: List[Dict[str, Any]] = []
    for idx in range(len(normal_sfs) - 1):
        src_sf = normal_sfs[idx]
        tgt_sf = normal_sfs[idx + 1]
        src_id = str(src_sf.get("id") or "")
        tgt_id = str(tgt_sf.get("id") or "")
        src_outs = src_sf.get("outputs") if isinstance(src_sf.get("outputs"), list) else []
        out_names = [str(o.get("name") or "") for o in src_outs if isinstance(o, dict) and o.get("name")]
        contract = ", ".join(out_names[:3]) if out_names else "流程控制信号"
        edges.append(
            {
                "id": f"me_{idx + 1}",
                "source_subflow_id": src_id,
                "target_subflow_id": tgt_id,
                "kind": "flow",
                "data_contract": contract,
            }
        )

    if cleanup_sf is not None and normal_sfs:
        core_sf = next((s for s in normal_sfs if str(s.get("layer_code")) == "02"), normal_sfs[-1])
        edges.append(
            {
                "id": "me_err_99",
                "source_subflow_id": str(core_sf.get("id") or ""),
                "target_subflow_id": str(cleanup_sf.get("id") or ""),
                "kind": "exception",
                "data_contract": "异常信息 / err_msg",
            }
        )

    return {"nodes": nodes, "edges": edges}


def build_default_skeleton(project_name: str) -> Dict[str, Any]:
    """生成标准 5 层 RPA 生命周期骨架、默认双层参数账本与基础 Python 模块。"""
    subflows: List[Dict[str, Any]] = [
        {
            "layer_code": "00",
            "name": "00_初始化与环境校验",
            "description": "读取 config.ini 路径/开关配置并检测系统锁屏与运行目录环境",
            "inputs": [
                {"name": "config.ini", "type": "file", "desc": "项目基础配置文件路径"},
            ],
            "outputs": [
                {"name": "self.init_result", "type": "dict", "desc": "校验结果与全量配置字典"},
            ],
            "sort_order": 0,
            "acceptance_status": "draft",
            "flow_ir": {
                "subflow_id": "sf_00_init",
                "name": "00_初始化与环境校验",
                "nodes": [
                    {
                        "id": "n1",
                        "type": "module_call",
                        "title": "加载配置并校验环境",
                        "note": "读取 config.ini 并校验工作目录",
                        "params": {
                            "module_name": "config_loader",
                            "result_var": "init_result",
                            "code": (
                                "# 【节点功能】加载 config.ini 并校验项目初始化环境\n"
                                "# 【输出变量】self.init_result\n"
                                "import importlib\n"
                                '_mod = importlib.import_module("modules.config_loader")\n'
                                "importlib.reload(_mod)\n"
                                'self.init_result = _mod.start_task({"config_path": "config.ini"})\n'
                                'print(f"[00_init] -> {self.init_result}")\n'
                            ),
                        },
                        "pos": {"x": 120, "y": 140},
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
                        "pos": {"x": 400, "y": 140},
                    },
                    {
                        "id": "n3",
                        "type": "log",
                        "title": "记录初始化成功",
                        "note": "输出初始化状态日志",
                        "params": {"outputs": [{"value": '"[00_初始化] 环境校验通过"', "mode": 2, "name": "Output"}]},
                        "pos": {"x": 680, "y": 80},
                    },
                    {
                        "id": "n4",
                        "type": "raise",
                        "title": "环境校验失败中断",
                        "note": "抛出初始化异常交由 99 层处理",
                        "params": {"raise_content": "'初始化校验失败，请检查 config.ini'"},
                        "pos": {"x": 680, "y": 240},
                    },
                ],
                "edges": [
                    {"source": "n1", "source_pin": "EPin_Flow_Out", "target": "n2", "target_pin": "EPin_Flow_In", "kind": "flow"},
                    {"source": "n2", "source_pin": "EPin_Sub_Out|1", "target": "n3", "target_pin": "EPin_Flow_In", "kind": "flow"},
                    {"source": "n2", "source_pin": "EPin_Sub_Out|2", "target": "n4", "target_pin": "EPin_Flow_In", "kind": "flow"},
                ],
            },
        },
        {
            "layer_code": "01",
            "name": "01_前置数据准备",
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
                "name": "01_前置数据准备",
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
            "name": "02_核心业务流程",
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
                "name": "02_核心业务流程",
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
            "name": "98_后置扩展钩子",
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
                "name": "98_后置扩展钩子",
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
            "name": "99_全局异常与清理",
            "description": "捕获未处理异常、释放占用进程/锁文件并记录中文定位告警",
            "inputs": [
                {"name": "err_msg", "type": "string", "desc": "上游抛出的异常上下文信息"},
            ],
            "outputs": [
                {"name": "cleanup_status", "type": "bool", "desc": "资源清理与告警落盘结果"},
            ],
            "sort_order": 4,
            "acceptance_status": "draft",
            "flow_ir": {
                "subflow_id": "sf_99_cleanup",
                "name": "99_全局异常与清理",
                "nodes": [
                    {
                        "id": "n1",
                        "type": "log",
                        "title": "记录异常与资源清理",
                        "note": "释放锁/临时文件并输出告警日志",
                        "params": {"outputs": [{"value": '"[99_清理] 执行全局异常捕获与资源释放"', "mode": 2, "name": "Output"}]},
                        "pos": {"x": 160, "y": 140},
                    }
                ],
                "edges": [],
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
    ]

    return {
        "subflows": subflows,
        "configs": configs,
        "modules": modules,
        "requirements_ledger": build_default_requirements_ledger(),
    }
