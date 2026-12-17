# -*- coding: utf-8 -*-
"""新建 RPA 项目默认注入：标准 5 层生命周期骨架、需求预审清单、双层参数账本与规范 Python 模块。

严格兼容 Python 3.8（纯标准库）。
"""

import re
from typing import Any, Dict, List, Optional, Tuple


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
        raw_cfg = str(params.get("config_path") or "config.ini")
        cfg_path = Path(raw_cfg)
        if not cfg_path.exists() and not cfg_path.is_absolute():
            for alt in (Path("conf") / cfg_path.name, Path(__file__).resolve().parents[2] / "conf" / cfg_path.name):
                if alt.exists():
                    cfg_path = alt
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
    ("生成", "generate"),
]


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
        for target_id in entry_candidates[:3]:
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

        if layer_code == "00":
            if_id = "logic_if_init"
            nodes.append(
                {
                    "id": if_id,
                    "node_kind": "logic",
                    "type": "if",
                    "title": "初始化校验是否通过",
                    "note": "校验 self.init_result['status']",
                    "params": {
                        "conditions": [
                            {"value": "bool(self.init_result.get('status'))", "mode": 2, "name": "初始化通过"}
                        ]
                    },
                    "pos": {"x": cursor_x, "y": 145},
                }
            )
            cursor_x += 270
            edges.append(
                {
                    "id": f"me_{edge_seq}",
                    "source": sf_id,
                    "target": if_id,
                    "source_subflow_id": sf_id,
                    "target_subflow_id": if_id,
                    "source_pin": "EPin_Flow_Out",
                    "target_pin": "EPin_Flow_In",
                    "kind": "flow",
                    "data_contract": contract,
                }
            )
            edge_seq += 1
            edges.append(
                {
                    "id": f"me_{edge_seq}",
                    "source": if_id,
                    "target": next_id,
                    "source_subflow_id": if_id,
                    "target_subflow_id": next_id,
                    "source_pin": "EPin_Sub_Out|1",
                    "target_pin": "EPin_Flow_In",
                    "kind": "flow",
                    "data_contract": "校验通过继续",
                }
            )
            edge_seq += 1
            if clean_id:
                edges.append(
                    {
                        "id": f"me_err_{edge_seq}",
                        "source": if_id,
                        "target": clean_id,
                        "source_subflow_id": if_id,
                        "target_subflow_id": clean_id,
                        "source_pin": "EPin_Sub_Out|2",
                        "target_pin": "EPin_Flow_In",
                        "kind": "exception",
                        "data_contract": "初始化失败转交",
                    }
                )
                edge_seq += 1
        elif layer_code == "01":
            if_id = "logic_if_prepare"
            nodes.append(
                {
                    "id": if_id,
                    "node_kind": "logic",
                    "type": "if",
                    "title": "前置数据是否就绪",
                    "note": "校验 self.prepare_result['status']",
                    "params": {
                        "conditions": [
                            {"value": "bool(self.prepare_result.get('status'))", "mode": 2, "name": "数据就绪"}
                        ]
                    },
                    "pos": {"x": cursor_x, "y": 145},
                }
            )
            cursor_x += 270
            edges.append(
                {
                    "id": f"me_{edge_seq}",
                    "source": sf_id,
                    "target": if_id,
                    "source_subflow_id": sf_id,
                    "target_subflow_id": if_id,
                    "source_pin": "EPin_Flow_Out",
                    "target_pin": "EPin_Flow_In",
                    "kind": "flow",
                    "data_contract": contract,
                }
            )
            edge_seq += 1
            edges.append(
                {
                    "id": f"me_{edge_seq}",
                    "source": if_id,
                    "target": next_id,
                    "source_subflow_id": if_id,
                    "target_subflow_id": next_id,
                    "source_pin": "EPin_Sub_Out|1",
                    "target_pin": "EPin_Flow_In",
                    "kind": "flow",
                    "data_contract": "数据就绪进入业务",
                }
            )
            edge_seq += 1
            if clean_id:
                edges.append(
                    {
                        "id": f"me_err_{edge_seq}",
                        "source": if_id,
                        "target": clean_id,
                        "source_subflow_id": if_id,
                        "target_subflow_id": clean_id,
                        "source_pin": "EPin_Sub_Out|2",
                        "target_pin": "EPin_Flow_In",
                        "kind": "exception",
                        "data_contract": "前置未就绪转交",
                    }
                )
                edge_seq += 1
        else:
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


def build_default_skeleton(project_name: str) -> Dict[str, Any]:
    """生成标准 5 层 RPA 生命周期骨架、默认双层参数账本与基础 Python 模块。"""
    subflows: List[Dict[str, Any]] = [
        {
            "layer_code": "00",
            "name": "sf_00_init_env",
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
                "name": "sf_00_init_env",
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
                "name": "sf_99_error_cleanup",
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

    for sf in subflows:
        sf["flow_ir"] = ensure_subflow_start_node(sf.get("flow_ir"), fallback_name=str(sf.get("name") or "子流程"))

    return {
        "subflows": subflows,
        "configs": configs,
        "modules": modules,
        "requirements_ledger": build_default_requirements_ledger(),
    }
