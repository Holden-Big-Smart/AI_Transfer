# -*- coding: utf-8 -*-
"""Flow IR 与 Python 模块落库后轻量静态自检器（Python 3.8 兼容，纯标准库）。"""

import ast
from collections import deque
import re
from typing import Any, Dict, List, Optional, Set, Tuple

from app.rpa.component_registry import COMPONENT_SPECS
from app.rpa.flow_decompiler import scan_hardcodes
from app.rpa.isearch_project_io import precompile_and_validate_project
from app.rpa.isearch_sdk_catalog import find_uninstalled_imports
from app.rpa.kb_engine import parse_python_module_header

_MAIL_SEND_API_RE = re.compile(
    r"(?:smtplib|ubpa\.(?:ioutlook|imail)|exchangelib|Outlook\.Application|CreateItem\s*\(\s*0|\.Send\s*\()"
)
_MAIL_SWITCH_RE = re.compile(r"(?:send_mode|dry_run)", re.IGNORECASE)
_MAIL_DRAFT_ACTION_RE = re.compile(r"(?:draft|\.Save\s*\()", re.IGNORECASE)
_MAIL_WHITELIST_RE = re.compile(
    r"(?:recipient_whitelist|allowed_recipients|mail_whitelist|whitelist)",
    re.IGNORECASE,
)

RETURN_VALUE_NODE_TYPES: Set[str] = {
    "get_screen_lock",
    "cloud_get_var",
    "cloud_download_file",
    "uia_gettext",
}


def _norm_module_stem(filename: str) -> str:
    clean = str(filename or "").strip().replace("\\", "/")
    if clean.startswith("./"):
        clean = clean[2:]
    if clean.startswith("modules/"):
        clean = clean[len("modules/") :]
    if clean.endswith(".py"):
        clean = clean[:-3]
    return clean.strip()


def _check_py38_ast_compat(tree: ast.AST, fname: str, issues: List[Dict[str, str]]) -> None:
    for node in ast.walk(tree):
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name):
            if node.value.id in ("list", "dict", "set", "tuple"):
                issues.append(
                    {
                        "severity": "error",
                        "rule": "py38_syntax",
                        "location": fname,
                        "message": (
                            f"第 {node.lineno} 行使用了 Python 3.9+ 内置泛型下标 "
                            f"`{node.value.id}[...]`，云端与艺赛旗环境需改用 typing 泛型"
                        ),
                    }
                )
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.arg)):
            ann = getattr(node, "returns", None) if hasattr(node, "returns") else getattr(node, "annotation", None)
            if ann is not None:
                for sub in ast.walk(ann):
                    if isinstance(sub, ast.BinOp) and isinstance(sub.op, ast.BitOr):
                        issues.append(
                            {
                                "severity": "error",
                                "rule": "py38_syntax",
                                "location": fname,
                                "message": f"第 {node.lineno} 行类型注解使用了 Python 3.10+ 联合运算符 `|`，请改为 Optional/Union",
                            }
                        )
                        break


def check_graph_integrity(
    main_flow: Optional[Dict[str, Any]] = None,
    subflows: Optional[List[Dict[str, Any]]] = None,
    active_subflow_ir: Optional[Dict[str, Any]] = None,
    check_subflow_topology: bool = False,
) -> List[Dict[str, str]]:
    """检查主画布与子流程的组件合法性、子流程去重、悬空边、起止连通性与分支完整性。"""
    issues: List[Dict[str, str]] = []
    valid_ir_types: Set[str] = set(COMPONENT_SPECS.keys()) | {"start"}

    # 1. 子流程重复同名检查
    sf_by_id: Dict[str, Dict[str, Any]] = {}
    if isinstance(subflows, list) and subflows:
        by_norm_name: Dict[str, List[Dict[str, Any]]] = {}
        for sf in subflows:
            if not isinstance(sf, dict):
                continue
            sid = str(sf.get("id") or "")
            if sid:
                sf_by_id[sid] = sf
            sname = str(sf.get("name") or "").strip().lower()
            if sname:
                by_norm_name.setdefault(sname, []).append(sf)
        for _sname, grp in by_norm_name.items():
            if len(grp) > 1:
                disp = str(grp[0].get("name") or _sname)
                issues.append(
                    {
                        "severity": "error",
                        "rule": "duplicate_subflow_name",
                        "location": "Main 主画布",
                        "message": f"检测到 {len(grp)} 个重复子流程「{disp}」，请执行去重合并或保留唯一实例",
                    }
                )

    # 2. Main 主画布组件与连线完整性检查
    if isinstance(main_flow, dict) and isinstance(main_flow.get("nodes"), list) and main_flow.get("nodes"):
        mf_nodes = [n for n in (main_flow.get("nodes") or []) if isinstance(n, dict)]
        mf_edges = [e for e in (main_flow.get("edges") or []) if isinstance(e, dict)]
        mf_node_map: Dict[str, Dict[str, Any]] = {}
        mounted_sf_ids: Set[str] = set()
        start_ids: List[str] = []

        for mn in mf_nodes:
            nid = str(mn.get("id") or "").strip()
            if not nid:
                continue
            mf_node_map[nid] = mn
            nkind = str(mn.get("node_kind") or "").lower()
            ntype = str(mn.get("type") or "").strip()
            if nkind == "start" or ntype.lower() == "start":
                start_ids.append(nid)
            elif nkind == "subflow" or mn.get("subflow_id"):
                sid = str(mn.get("subflow_id") or nid)
                mounted_sf_ids.add(sid)
                if sf_by_id and sid not in sf_by_id:
                    issues.append(
                        {
                            "severity": "error",
                            "rule": "invalid_node_type",
                            "location": f"Main.{nid}",
                            "message": f"主画布子流程卡片引用了不存在的 subflow_id={sid}",
                        }
                    )
            elif nkind == "logic" or ntype:
                if ntype and ntype not in valid_ir_types:
                    issues.append(
                        {
                            "severity": "error",
                            "rule": "invalid_node_type",
                            "location": f"Main.{mn.get('title') or nid}",
                            "message": f"主画布逻辑节点使用了未定义组件类型: {ntype}",
                        }
                    )

        adj: Dict[str, List[str]] = {}
        out_pins_by_node: Dict[str, Set[str]] = {}
        for me in mf_edges:
            s = str(me.get("source") or me.get("source_subflow_id") or "").strip()
            t = str(me.get("target") or me.get("target_subflow_id") or "").strip()
            spin = str(me.get("source_pin") or "EPin_Flow_Out").strip()
            if s not in mf_node_map or t not in mf_node_map:
                issues.append(
                    {
                        "severity": "error",
                        "rule": "dangling_edge",
                        "location": "Main 主画布",
                        "message": f"主画布存在悬空连线: {s or '?'} -> {t or '?'}（源或目标节点已不存在）",
                    }
                )
                continue
            adj.setdefault(s, []).append(t)
            out_pins_by_node.setdefault(s, set()).add(spin)

        # 检查单流出口节点/子流程是否违反艺赛旗规范在 EPin_Flow_Out 上连出多条控制流
        out_edge_count_by_pin: Dict[Tuple[str, str], int] = {}
        for me in mf_edges:
            s = str(me.get("source") or me.get("source_subflow_id") or "").strip()
            t = str(me.get("target") or me.get("target_subflow_id") or "").strip()
            spin = str(me.get("source_pin") or "EPin_Flow_Out").strip()
            if s in mf_node_map and t in mf_node_map:
                out_edge_count_by_pin[(s, spin)] = out_edge_count_by_pin.get((s, spin), 0) + 1
        for (s, spin), cnt in out_edge_count_by_pin.items():
            mn = mf_node_map.get(s) or {}
            nkind = str(mn.get("node_kind") or "").lower()
            mtype = str(mn.get("type") or "").lower()
            is_single_out = nkind == "subflow" or mtype in ("start", "code", "module_call", "log", "wait")
            if is_single_out and spin == "EPin_Flow_Out" and cnt > 1:
                lbl = (
                    (sf_by_id.get(str(mn.get("subflow_id") or "")) or {}).get("name")
                    or mn.get("title")
                    or s
                )
                issues.append(
                    {
                        "severity": "warning",
                        "rule": "multi_flow_out_on_single_pin",
                        "location": f"Main.{lbl}",
                        "message": f"「{lbl}」的 EPin_Flow_Out 连出了 {cnt} 条线；艺赛旗单出口组件不允许同时连多条控制流，请由上游 Try异常/IF分支 分流",
                    }
                )

        in_flow_count_by_tgt: Dict[str, int] = {}
        for me in mf_edges:
            s = str(me.get("source") or me.get("source_subflow_id") or "").strip()
            t = str(me.get("target") or me.get("target_subflow_id") or "").strip()
            ekind = str(me.get("kind") or "flow").strip().lower() or "flow"
            tpin = str(me.get("target_pin") or "EPin_Flow_In").strip() or "EPin_Flow_In"
            if s in mf_node_map and t in mf_node_map and ekind == "flow" and tpin == "EPin_Flow_In":
                in_flow_count_by_tgt[t] = in_flow_count_by_tgt.get(t, 0) + 1
        for t, cnt in in_flow_count_by_tgt.items():
            if cnt > 1:
                mn = mf_node_map.get(t) or {}
                lbl = (
                    (sf_by_id.get(str(mn.get("subflow_id") or "")) or {}).get("name")
                    or mn.get("title")
                    or t
                )
                issues.append(
                    {
                        "severity": "error",
                        "rule": "multi_flow_in_convergence",
                        "location": f"Main.{lbl}",
                        "message": f"「{lbl}」的 EPin_Flow_In 同时被 {cnt} 条控制流双线汇合接入，会导致艺赛旗报『请检查流程是否首尾相连』；请改接到上游 IF/Try 的 EPin_Flow_Out 主干续接引脚",
                    }
                )

        if len(mf_node_map) > len(start_ids):
            if not start_ids or not any(adj.get(sid) for sid in start_ids):
                issues.append(
                    {
                        "severity": "error",
                        "rule": "start_disconnected",
                        "location": "Main 主画布",
                        "message": "Main 主画布「开始」节点未连出至任何后续节点或子流程",
                    }
                )
            else:
                visited: Set[str] = set(start_ids)
                q: deque = deque(start_ids)
                while q:
                    cur_id = q.popleft()
                    for nxt in adj.get(cur_id, []):
                        if nxt not in visited:
                            visited.add(nxt)
                            q.append(nxt)
                for nid, mn in mf_node_map.items():
                    if nid not in visited:
                        lbl = (
                            (sf_by_id.get(str(mn.get("subflow_id") or "")) or {}).get("name")
                            or mn.get("title")
                            or nid
                        )
                        issues.append(
                            {
                                "severity": "error",
                                "rule": "unreachable_node",
                                "location": f"Main.{lbl}",
                                "message": f"主画布节点/子流程「{lbl}」从「开始」不可达（存在断线或孤立）",
                            }
                        )

        # 检查主画布 Try / IF 分支完整性
        for nid, mn in mf_node_map.items():
            mtype = str(mn.get("type") or "").lower()
            pins = out_pins_by_node.get(nid, set())
            if mtype == "try" and len(pins) < 2:
                issues.append(
                    {
                        "severity": "warning",
                        "rule": "incomplete_branch_pins",
                        "location": f"Main.{mn.get('title') or nid}",
                        "message": f"主画布 Try 节点「{mn.get('title') or nid}」未同时连出 EPin_Flow_Out1(主体) 与 EPin_Flow_Out2(异常)",
                    }
                )
            elif mtype == "if" and len(pins) < 2:
                issues.append(
                    {
                        "severity": "warning",
                        "rule": "incomplete_branch_pins",
                        "location": f"Main.{mn.get('title') or nid}",
                        "message": f"主画布 IF 分支「{mn.get('title') or nid}」未完整连出真/假两条分支连线",
                    }
                )

        for sid, sf in sf_by_id.items():
            if sid not in mounted_sf_ids:
                issues.append(
                    {
                        "severity": "warning",
                        "rule": "main_subflow_unmounted",
                        "location": f"Main.{sf.get('name') or sid}",
                        "message": f"子流程「{sf.get('name') or sid}」未挂载在 Main 主画布中",
                    }
                )

    # 3. 当前子流程内部组件与连线完整性检查
    if isinstance(active_subflow_ir, dict) and isinstance(active_subflow_ir.get("nodes"), list):
        sf_nodes = [n for n in (active_subflow_ir.get("nodes") or []) if isinstance(n, dict)]
        sf_edges = [e for e in (active_subflow_ir.get("edges") or []) if isinstance(e, dict)]
        sf_node_map: Dict[str, Dict[str, Any]] = {}
        sf_start_ids: List[str] = []

        for sn in sf_nodes:
            nid = str(sn.get("id") or "").strip()
            ntype = str(sn.get("type") or "").strip()
            ntitle = str(sn.get("title") or nid or ntype)
            if not nid:
                continue
            sf_node_map[nid] = sn
            if ntype.lower() == "start":
                sf_start_ids.append(nid)
            elif not ntype or ntype not in valid_ir_types:
                issues.append(
                    {
                        "severity": "error",
                        "rule": "invalid_node_type",
                        "location": ntitle,
                        "message": f"节点「{ntitle}」使用了未知/不合法的组件类型: {ntype or '空'}",
                    }
                )

        sf_adj: Dict[str, List[str]] = {}
        sf_out_pins: Dict[str, Set[str]] = {}
        for se in sf_edges:
            s = str(se.get("source") or "").strip()
            t = str(se.get("target") or "").strip()
            spin = str(se.get("source_pin") or "EPin_Flow_Out").strip()
            if s not in sf_node_map or t not in sf_node_map:
                issues.append(
                    {
                        "severity": "error",
                        "rule": "dangling_edge",
                        "location": str(active_subflow_ir.get("name") or "当前子流程"),
                        "message": f"子流程存在悬空连线: {s or '?'} -> {t or '?'}（节点已不存在）",
                    }
                )
                continue
            sf_adj.setdefault(s, []).append(t)
            if str(se.get("kind") or "flow") == "data":
                # var_get/var_set 通过数据线接入节点也视作已绑定连通
                sf_adj.setdefault(t, []).append(s)
            sf_out_pins.setdefault(s, set()).add(spin)

        sf_in_flow_count: Dict[str, int] = {}
        for se in sf_edges:
            s = str(se.get("source") or "").strip()
            t = str(se.get("target") or "").strip()
            ekind = str(se.get("kind") or "flow").strip().lower() or "flow"
            tpin = str(se.get("target_pin") or "EPin_Flow_In").strip() or "EPin_Flow_In"
            if s in sf_node_map and t in sf_node_map and ekind == "flow" and tpin == "EPin_Flow_In":
                sf_in_flow_count[t] = sf_in_flow_count.get(t, 0) + 1
        for t, cnt in sf_in_flow_count.items():
            if cnt > 1:
                sn = sf_node_map.get(t) or {}
                ntitle = str(sn.get("title") or t)
                issues.append(
                    {
                        "severity": "error",
                        "rule": "multi_flow_in_convergence",
                        "location": ntitle,
                        "message": f"节点「{ntitle}」({t}) 的 EPin_Flow_In 同时被 {cnt} 条控制流双线汇合接入，会导致艺赛旗报『请检查流程是否首尾相连』；请改接到上游 IF/Try 的 EPin_Flow_Out 主干续接引脚",
                    }
                )

        biz_count = len(sf_node_map) - len(sf_start_ids)
        if check_subflow_topology and biz_count >= 1:
            if not sf_start_ids or not any(sf_adj.get(sid) for sid in sf_start_ids):
                issues.append(
                    {
                        "severity": "error",
                        "rule": "start_disconnected",
                        "location": str(active_subflow_ir.get("name") or "当前子流程"),
                        "message": "子流程「开始」(start) 节点未连出至任何业务节点",
                    }
                )
            else:
                visited_sf: Set[str] = set(sf_start_ids)
                sq: deque = deque(sf_start_ids)
                while sq:
                    cid = sq.popleft()
                    for nxt in sf_adj.get(cid, []):
                        if nxt not in visited_sf:
                            visited_sf.add(nxt)
                            sq.append(nxt)
                for nid, sn in sf_node_map.items():
                    if nid not in visited_sf:
                        ntitle = str(sn.get("title") or nid)
                        issues.append(
                            {
                                "severity": "error",
                                "rule": "unreachable_node",
                                "location": ntitle,
                                "message": f"节点「{ntitle}」({nid}) 未接入流程链路（从「开始」不可达）",
                            }
                        )

            for nid, sn in sf_node_map.items():
                stype = str(sn.get("type") or "").lower()
                ntitle = str(sn.get("title") or nid)
                pins = sf_out_pins.get(nid, set())
                if stype == "if" and len(pins) < 2:
                    issues.append(
                        {
                            "severity": "warning",
                            "rule": "incomplete_branch_pins",
                            "location": ntitle,
                            "message": f"IF 分支「{ntitle}」未同时连接真/假出口引脚",
                        }
                    )
                elif stype == "try" and len(pins) < 2:
                    issues.append(
                        {
                            "severity": "warning",
                            "rule": "incomplete_branch_pins",
                            "location": ntitle,
                            "message": f"Try 异常「{ntitle}」未同时连接 Try 主体与 Catch 异常分支",
                        }
                    )

    return issues


def run_post_apply_quality_check(
    subflow_ir: Optional[Dict[str, Any]],
    modules: List[Dict[str, Any]],
    updated_module_names: Optional[List[str]] = None,
    main_flow: Optional[Dict[str, Any]] = None,
    subflows: Optional[List[Dict[str, Any]]] = None,
    check_topology: Optional[bool] = None,
    project: Optional[Dict[str, Any]] = None,
    configs: Optional[List[Dict[str, Any]]] = None,
    run_precompile: bool = True,
) -> Dict[str, Any]:
    """在 Flow IR 与 modules 落库后执行 Python 3.8 语法、依赖白名单、邮件门控、硬编码、图连通性与预编译自检。"""
    issues: List[Dict[str, str]] = []
    all_modules = [m for m in (modules or []) if isinstance(m, dict)]

    # 确定待校验模块集合（若传入 updated_module_names 则重点校验变更模块；否则校验全量）
    updated_stems: Set[str] = {_norm_module_stem(x) for x in (updated_module_names or []) if _norm_module_stem(x)}
    if updated_stems:
        target_modules = [m for m in all_modules if _norm_module_stem(str(m.get("filename") or "")) in updated_stems]
    else:
        target_modules = list(all_modules)

    existing_stems: Set[str] = {
        _norm_module_stem(str(m.get("filename") or ""))
        for m in all_modules
        if _norm_module_stem(str(m.get("filename") or ""))
    }

    for mod in target_modules:
        fname = str(mod.get("filename") or "modules/unknown.py")
        code = str(mod.get("code") or "")
        if not code.strip():
            issues.append(
                {
                    "severity": "error",
                    "rule": "empty_module",
                    "location": fname,
                    "message": "模块源码为空，无法被画布节点调用",
                }
            )
            continue

        try:
            tree = ast.parse(code, filename=fname, feature_version=(3, 8))
            _check_py38_ast_compat(tree, fname, issues)
        except SyntaxError as exc:
            issues.append(
                {
                    "severity": "error",
                    "rule": "py38_syntax",
                    "location": fname,
                    "message": f"Python 3.8 语法错误 (L{exc.lineno or 0}): {exc.msg}",
                }
            )

        header_info = parse_python_module_header(code)
        if not header_info.get("has_start_task"):
            issues.append(
                {
                    "severity": "error",
                    "rule": "missing_start_task",
                    "location": fname,
                    "message": "缺少标准入口函数 def start_task(params: dict) -> dict",
                }
            )
        missing_items = header_info.get("missing_items") or []
        if missing_items:
            issues.append(
                {
                    "severity": "warning",
                    "rule": "header_6_elements",
                    "location": fname,
                    "message": "顶部 6 要素文档字符串缺失: " + "、".join(missing_items),
                }
            )

        hc_warnings = scan_hardcodes(code, location=fname, ignore_comments=True)
        for w in hc_warnings:
            if w.get("severity") == "error":
                issues.append(
                    {
                        "severity": "error",
                        "rule": "hardcode",
                        "location": fname,
                        "message": f"检测到硬编码({w.get('rule')}): {w.get('match')} -> {w.get('suggestion')}",
                    }
                )

        # 3. 客户机 ISRPA Python 3.8 预装依赖白名单校验
        uninstalled_pkgs = find_uninstalled_imports(code, local_module_stems=existing_stems)
        if uninstalled_pkgs:
            issues.append(
                {
                    "severity": "error",
                    "rule": "uninstalled_dependency",
                    "location": fname,
                    "message": (
                        f"引用了客户机未预装的第三方依赖: {', '.join(uninstalled_pkgs)}；"
                        "客户机严禁安装新软件，请改用标准库或 ISRPA 预装包（ubpa/iresource/win32com/uiautomation/openpyxl/pandas/cv2/PIL）"
                    ),
                }
            )

        # 4. 邮件安全双保险门控（开发测试默认仅保存草稿 + 收件人白名单校验）
        if _MAIL_SEND_API_RE.search(code):
            missing_mail_guards: List[str] = []
            if not (_MAIL_SWITCH_RE.search(code) and _MAIL_DRAFT_ACTION_RE.search(code)):
                missing_mail_guards.append(
                    "必须通过 config.ini [mail] send_mode（默认 draft，仅调用 mail.Save() 生成草稿）与 send 开关控制"
                )
            if not _MAIL_WHITELIST_RE.search(code):
                missing_mail_guards.append(
                    "必须严格校验收件人/抄送是否在 [mail] recipient_whitelist（如 EB.DEMO@ebhk.com）白名单内"
                )
            if missing_mail_guards:
                issues.append(
                    {
                        "severity": "error",
                        "rule": "mail_safety_gate",
                        "location": fname,
                        "message": "邮件安全门控未通过：" + "；".join(missing_mail_guards),
                    }
                )

    # 画布与模块引用完整性、返回值组件绑定自检
    ir = subflow_ir if isinstance(subflow_ir, dict) else {}
    nodes = [n for n in (ir.get("nodes") or []) if isinstance(n, dict)]
    edges = [e for e in (ir.get("edges") or []) if isinstance(e, dict)]

    data_edge_sources: Set[str] = set()
    for e in edges:
        if str(e.get("kind") or "") == "data":
            src = str(e.get("source") or "").strip()
            spin = str(e.get("source_pin") or "").strip()
            if src and (not spin or spin.startswith("EPin_Ret")):
                data_edge_sources.add(src)

    for n in nodes:
        nid = str(n.get("id") or "")
        ntype = str(n.get("type") or "").strip()
        ntitle = str(n.get("title") or nid or ntype)
        params = n.get("params") if isinstance(n.get("params"), dict) else {}

        # 1. 画布模块引用检查
        if ntype == "module_call" or ("modules." in str(params.get("code") or "")):
            referenced: Set[str] = set()
            mod_name_param = _norm_module_stem(str(params.get("module_name") or ""))
            if mod_name_param:
                referenced.add(mod_name_param)
            code_str = str(params.get("code") or "")
            for hit in re.findall(r"modules\.([A-Za-z0-9_]+)", code_str):
                if hit:
                    referenced.add(hit)
            for stem in sorted(referenced):
                if stem not in existing_stems:
                    issues.append(
                        {
                            "severity": "error",
                            "rule": "missing_module_ref",
                            "location": ntitle,
                            "message": f"画布节点引用了 modules.{stem}，但右侧模块库中不存在 modules/{stem}.py",
                        }
                    )

        # 2. 返回值组件绑定检查
        if ntype in RETURN_VALUE_NODE_TYPES:
            out_var = str(params.get("output_var") or "").strip()
            if not out_var and nid not in data_edge_sources:
                issues.append(
                    {
                        "severity": "warning",
                        "rule": "unbound_return_value",
                        "location": ntitle,
                        "message": (
                            f"组件「{ntitle}」({ntype}) 有返回值但未绑定 params.output_var "
                            "且未从 EPin_Ret1 连出 data 数据线，下游将无法接收结果"
                        ),
                    }
                )

    # 5. 图结构与组件/连线完整性自检（重名子流程、组件类型合法性、悬空边、起止可达性、分支闭合）
    should_check_topo = bool(check_topology) if check_topology is not None else bool(main_flow is not None or subflows is not None)
    issues.extend(
        check_graph_integrity(
            main_flow=main_flow,
            subflows=subflows,
            active_subflow_ir=subflow_ir,
            check_subflow_topology=should_check_topo,
        )
    )

    # 6. 确定性预编译校验（校验画布节点表达式、原生 .seq/.pro 编译与 codes/Main.py Python 3.8 AST）
    if run_precompile and (subflows is not None or main_flow is not None or isinstance(subflow_ir, dict)):
        proj_for_compile = dict(project or {})
        if main_flow is not None:
            proj_for_compile["main_flow"] = main_flow
        sfs_for_compile = list(subflows) if subflows is not None else (
            [{"id": str(subflow_ir.get("subflow_id") or "sf_active"), "name": str(subflow_ir.get("name") or "sf_active"), "flow_ir": subflow_ir}]
            if isinstance(subflow_ir, dict) and subflow_ir.get("nodes")
            else []
        )
        try:
            pre_res = precompile_and_validate_project(
                project=proj_for_compile,
                subflows=sfs_for_compile,
                configs=list(configs or []),
                modules=all_modules,
            )
            seen_keys = {(it.get("rule"), it.get("location"), it.get("message")) for it in issues}
            for pre_iss in pre_res.get("issues") or []:
                k = (pre_iss.get("rule"), pre_iss.get("location"), pre_iss.get("message"))
                if k not in seen_keys:
                    seen_keys.add(k)
                    issues.append(pre_iss)
        except Exception as exc:
            issues.append(
                {
                    "severity": "warning",
                    "rule": "precompile_check_skipped",
                    "location": "预编译器",
                    "message": f"预编译校验执行异常: {exc}",
                }
            )

    error_count = sum(1 for it in issues if it["severity"] == "error")
    warning_count = sum(1 for it in issues if it["severity"] == "warning")
    passed = error_count == 0 and warning_count == 0

    fix_prompt = ""
    if issues:
        issue_lines = [
            f"- [{it['severity'].upper()}] ({it['location']}) {it['message']}"
            for it in issues[:12]
        ]
        fix_prompt = (
            "【落库静态自检发现以下问题，请按要求修复并重新输出完整可解析的 ```json Flow IR 1.0``` 代码块（含对应 python_modules）】\n"
            + "\n".join(issue_lines)
        )

    return {
        "passed": passed,
        "error_count": error_count,
        "warning_count": warning_count,
        "issues": issues[:20],
        "fix_prompt": fix_prompt,
    }
