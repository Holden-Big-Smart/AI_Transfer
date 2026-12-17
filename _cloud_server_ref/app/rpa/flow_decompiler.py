# -*- coding: utf-8 -*-
"""艺赛旗 flow_copy 反编译瘦身器（压缩率 85%~95%）与硬编码扫描器。

严格兼容 Python 3.8（仅使用 typing 泛型，纯标准库）。
"""

import json
import re
from typing import Any, Dict, List, Optional, Tuple

from app.rpa.component_registry import (
    SUBTYPE_TO_IR_TYPE,
    UI_PLACEHOLDER_TYPES,
    b64_decode,
    unwrap_condition_pair,
    unwrap_pbcode,
    unwrap_triple_nested,
    unwrap_val,
)

# 硬编码检测正则
_WIN_PATH_RE = re.compile(r"(?<![A-Za-z0-9_])([A-Za-z]:(?:\\\\|\\|/)[^\s'\"`,;)\]}]+)")
_UNC_PATH_RE = re.compile(r"(\\\\[A-Za-z0-9_.-]+\\[^\s'\"`,;)\]}]+)")
_EMAIL_RE = re.compile(r"\b([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")
_SECRET_ASSIGN_RE = re.compile(
    r"(?i)\b(password|passwd|pwd|secret|api_key|apikey|access_token|auth_token|token)\b\s*[:=]\s*['\"]([^'\"]{3,})['\"]"
)
_BEARER_OR_KEY_RE = re.compile(r"\b(sk-[A-Za-z0-9_-]{16,}|Bearer\s+[A-Za-z0-9._-]{16,})\b")
_IPV4_RE = re.compile(r"\b((?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)(?:\.(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)){3})\b")

_SAFE_IPS = {"127.0.0.1", "0.0.0.0", "255.255.255.255"}


def _mask_secret(raw: str) -> str:
    if len(raw) <= 6:
        return "***"
    return f"{raw[:2]}***{raw[-2:]}"


def scan_hardcodes(
    text: str,
    location: str = "",
    node_id: str = "",
    ignore_comments: bool = False,
) -> List[Dict[str, Any]]:
    """扫描代码或参数文本中的硬编码路径、邮箱、密钥与 IP。"""
    if not text or not isinstance(text, str):
        return []

    warnings: List[Dict[str, Any]] = []
    seen = set()

    def _add(rule: str, severity: str, match_text: str, suggestion: str, line_no: int) -> None:
        key = (rule, node_id, location, match_text, line_no)
        if key in seen:
            return
        seen.add(key)
        warnings.append(
            {
                "rule": rule,
                "severity": severity,
                "location": location,
                "node_id": node_id,
                "line": line_no,
                "match": match_text,
                "suggestion": suggestion,
            }
        )

    for line_no, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if ignore_comments and stripped.startswith("#"):
            continue
        # 若为注释示例行（如模块头部 docstring 或 # 示例:），跳过路径误报
        is_comment_line = stripped.startswith("#")

        if not is_comment_line:
            for m in _WIN_PATH_RE.finditer(line):
                val = m.group(1)
                _add(
                    "hardcoded_windows_path",
                    "warning",
                    val,
                    "请改用 config.ini 配置键（如 config.get('paths', '...')）或相对项目路径",
                    line_no,
                )

            for m in _UNC_PATH_RE.finditer(line):
                val = m.group(1)
                _add(
                    "hardcoded_unc_path",
                    "warning",
                    val,
                    "请改用 config.ini 配置网络共享路径，避免写死 UNC 地址",
                    line_no,
                )

            for m in _EMAIL_RE.finditer(line):
                val = m.group(1)
                _add(
                    "hardcoded_email",
                    "warning",
                    val,
                    "请将邮箱地址统一收纳至 config.ini 参数账本",
                    line_no,
                )

            for m in _IPV4_RE.finditer(line):
                val = m.group(1)
                if val not in _SAFE_IPS:
                    _add(
                        "hardcoded_ip",
                        "warning",
                        val,
                        "请将服务器 IP 统一放入 config.ini，便于测试/生产环境切换",
                        line_no,
                    )

        for m in _SECRET_ASSIGN_RE.finditer(line):
            key_name = m.group(1)
            secret_val = m.group(2)
            _add(
                "hardcoded_secret",
                "error",
                f"{key_name}={_mask_secret(secret_val)}",
                "严禁明文硬编码密码或密钥，请改用艺赛旗云端资产变量（EnumWidget_Cloud_GetVar）",
                line_no,
            )

        for m in _BEARER_OR_KEY_RE.finditer(line):
            _add(
                "hardcoded_token",
                "error",
                _mask_secret(m.group(1)),
                "检测到疑似明文令牌/API Key，请迁移至云端资产变量或环境变量",
                line_no,
            )

    return warnings


def _parse_num(val: Any, default: float = 0.0) -> Any:
    try:
        f = float(val)
        return int(f) if f.is_integer() else f
    except Exception:
        return default


def _decode_window_field(raw: Any) -> Dict[str, Any]:
    if not raw:
        return {"check": False, "val": ""}
    obj: Any = raw
    if isinstance(raw, str):
        try:
            obj = json.loads(raw)
        except Exception:
            return {"check": False, "val": unwrap_val(raw)}
    if isinstance(obj, dict):
        return {
            "check": str(obj.get("check", "false")).lower() == "true",
            "val": b64_decode(str(obj.get("val") or "")),
        }
    return {"check": False, "val": ""}


def _extract_node_params(ir_type: str, subtype: str, node_ui: Dict[str, Any], node_prop: Any) -> Tuple[str, Dict[str, Any]]:
    """提取解码后的节点备注与业务参数字典。"""
    if not isinstance(node_prop, dict):
        params: Dict[str, Any] = {}
        if ir_type in ("var_get", "var_set"):
            params["subtype"] = subtype
        if node_ui.get("NodePTag"):
            params["node_ptag"] = str(node_ui.get("NodePTag"))
        return "", params

    ep_gen = node_prop.get("EP_Gen") if isinstance(node_prop.get("EP_Gen"), dict) else {}
    ep_ctrl = node_prop.get("EP_CONTROL") if isinstance(node_prop.get("EP_CONTROL"), dict) else {}
    ep_input = node_prop.get("EP_INPUT") if isinstance(node_prop.get("EP_INPUT"), dict) else {}
    ep_win = node_prop.get("EP_WINDOW") if isinstance(node_prop.get("EP_WINDOW"), dict) else {}
    ep_flow = node_prop.get("EP_FLOW") if isinstance(node_prop.get("EP_FLOW"), dict) else {}
    ep_ret = node_prop.get("EP_RET") if isinstance(node_prop.get("EP_RET"), dict) else {}

    note = unwrap_val(ep_gen.get("EP_Gen_NOTE"))
    params = {}

    if ir_type in ("code", "module_call"):
        code, pimport = unwrap_pbcode(ep_ctrl.get("EP_CONTROL_IMPORT"))
        params["code"] = code
        if pimport:
            params["pimport"] = pimport

    elif ir_type == "if":
        conds = unwrap_triple_nested(ep_input.get("EP_IFNELSE_V2"))
        params["conditions"] = [
            {"value": c.get("value", ""), "mode": c.get("mode", 2), "name": c.get("name", "")}
            for c in conds
        ]

    elif ir_type == "for":
        params["array_item"] = unwrap_val(ep_ctrl.get("EP_CONTROL_ARRAYITEM"))
        params["item"] = unwrap_val(ep_ctrl.get("EP_CONTROL_ITEM"))

    elif ir_type == "while":
        cond = unwrap_condition_pair(ep_ctrl.get("EP_CONTROL_CONDITION"))
        params["condition"] = cond.get("value", "")
        params["mode"] = cond.get("mode", 2)

    elif ir_type == "raise":
        params["raise_content"] = unwrap_val(ep_ctrl.get("EP_RaiseContent"))

    elif ir_type == "sequence":
        pins = node_ui.get("NodePins") or []
        out_pins = [p for p in pins if isinstance(p, dict) and str(p.get("Pin_Type") or "") == "EPin_Flow_Out"]
        dyn = node_ui.get("NodePinsDynamicCount")
        params["count"] = int(dyn) if dyn is not None else len(out_pins)

    elif ir_type == "wait":
        params["wait_time"] = unwrap_val(ep_ctrl.get("EPC_wait_time"))

    elif ir_type == "log":
        outputs = unwrap_triple_nested(ep_input.get("EP_NOUTPUTINFO"))
        params["outputs"] = [
            {"value": o.get("value", ""), "mode": o.get("mode", 2), "name": o.get("name", "")}
            for o in outputs
        ]

    elif ir_type == "subflow":
        if node_ui.get("NodePTag"):
            params["node_ptag"] = str(node_ui.get("NodePTag"))
        if node_ui.get("NodeModel"):
            params["node_model"] = str(node_ui.get("NodeModel"))
        flow_path = unwrap_val(ep_flow.get("EP_FLOW_PATH"))
        if flow_path:
            params["flow_path"] = flow_path

    elif ir_type == "cloud_get_var":
        params["var_name"] = unwrap_val(ep_ctrl.get("EP_CONTROL_NAME"))
        params["timeout"] = unwrap_val(ep_input.get("EP_INPUT_EDIT_TimeOut"))

    elif ir_type == "cloud_download_file":
        params["file_name"] = unwrap_val(ep_ctrl.get("EPC_path"))
        params["down_path"] = unwrap_val(ep_ctrl.get("EPC_down_path"))
        params["owner_scope"] = unwrap_val(ep_ctrl.get("EPC_is_overwrite"))
        params["is_lasted"] = unwrap_val(ep_ctrl.get("EPC_is_lasted")) or "True"
        params["whether_overwrite"] = unwrap_val(ep_ctrl.get("EPC_whether_overwrite")) or "True"

    elif ir_type == "driver_input":
        params["text"] = unwrap_val(ep_ctrl.get("EP_CONTROL_TEXT"))
        if "EP_INTERVAL_TIME" in ep_win:
            params["interval_time"] = unwrap_val(ep_win.get("EP_INTERVAL_TIME"))
        if "EP_Gen_WAITFOR" in ep_gen:
            params["waitfor"] = unwrap_val(ep_gen.get("EP_Gen_WAITFOR"))
        if "EP_WINDOW_TITLE" in ep_win:
            wt = _decode_window_field(ep_win.get("EP_WINDOW_TITLE"))
            if wt.get("val"):
                params["window_title"] = wt["val"]
        if "EP_WINDOW_CLASS" in ep_win:
            wc = _decode_window_field(ep_win.get("EP_WINDOW_CLASS"))
            if wc.get("val"):
                params["window_class"] = wc["val"]

    elif ir_type == "unlock_screen":
        params["esc_wait_time"] = unwrap_val(ep_ctrl.get("EPC_esc_wait_time"))
        params["next_wait_time"] = unwrap_val(ep_ctrl.get("EPC_next_wait_time"))
        params["try_times"] = unwrap_val(ep_ctrl.get("EPC_try_times"))
        uname = unwrap_val(ep_ctrl.get("EPC_uname"))
        upass = unwrap_val(ep_ctrl.get("EPC_upass"))
        if uname:
            params["uname"] = uname
        if upass:
            params["upass"] = upass

    elif ir_type == "keyboard":
        params["text"] = unwrap_val(ep_ctrl.get("EP_CONTROL_TEXT"))
        params["escape"] = unwrap_val(ep_ctrl.get("EP_CONTROL_Escape")) or "false"

    elif ir_type in ("uia_click", "uia_gettext"):
        raw_path = unwrap_val(ep_ctrl.get("EP_CONTROL_PATH"))
        try:
            params["control_path"] = json.loads(raw_path) if raw_path else ""
        except Exception:
            params["control_path"] = raw_path
        win_cls = unwrap_val(ep_win.get("EP_WINDOW_CLASS"))
        win_title = unwrap_val(ep_win.get("EP_WINDOW_TITLE"))
        if win_cls:
            params["window_class"] = win_cls
        if win_title:
            params["window_title"] = win_title

    elif ir_type == "set_val":
        params["value"] = unwrap_val(ep_ctrl.get("EP_CONTROL_VAL"))

    elif ir_type == "unknown":
        raw_inputs: Dict[str, str] = {}
        for src_group in (ep_ctrl, ep_input):
            for k, v in src_group.items():
                decoded = unwrap_val(v)
                if isinstance(decoded, str) and decoded.strip():
                    raw_inputs[str(k)] = decoded.strip()
        if raw_inputs:
            params["raw_inputs"] = raw_inputs

    ret_var = unwrap_val(ep_ret.get("EPin_Ret1"))
    if ret_var and ret_var.strip():
        params["output_var"] = ret_var.strip()

    if node_ui.get("NodePTag") and "node_ptag" not in params:
        params["node_ptag"] = str(node_ui.get("NodePTag"))

    return note, params


def _is_data_pin(pin_name: str) -> bool:
    return (
        pin_name.startswith("EPin_Ret")
        or pin_name.startswith("EPin_Par")
        or pin_name.startswith("EPC_")
    )


def decompile_flow_copy(flow_copy: Dict[str, Any]) -> Dict[str, Any]:
    """将艺赛旗 flow_copy JSON 反编译瘦身为精简 Flow IR，并执行硬编码扫描。"""
    if not isinstance(flow_copy, dict):
        raise ValueError("flow_copy 必须为 JSON 对象")

    raw_chars = len(json.dumps(flow_copy, ensure_ascii=False))
    data = flow_copy.get("data") if isinstance(flow_copy.get("data"), dict) else flow_copy
    node_list = data.get("NodeList") if isinstance(data.get("NodeList"), list) else []
    line_list = data.get("LineList") if isinstance(data.get("LineList"), list) else []
    pro_dir = str(data.get("ProDir") or "")

    tag_to_ir_id: Dict[str, str] = {}
    ir_nodes: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    for idx, raw_node in enumerate(node_list, start=1):
        if not isinstance(raw_node, dict):
            continue
        node_ui = raw_node.get("NodeUI") if isinstance(raw_node.get("NodeUI"), dict) else {}
        node_prop = raw_node.get("NodeProperty")

        node_tag = str(node_ui.get("NodeTag") or f"tag_{idx}")
        subtype = str(node_ui.get("NodeSubType") or "")
        title = str(node_ui.get("NodeTitle") or subtype or f"节点{idx}")
        ir_id = f"n{idx}"
        tag_to_ir_id[node_tag] = ir_id

        ir_type = SUBTYPE_TO_IR_TYPE.get(subtype, "unknown")
        note, params = _extract_node_params(ir_type, subtype, node_ui, node_prop)
        if ir_type == "unknown":
            params["raw_subtype"] = subtype

        # 判断 code 节点是否为模块调用
        if ir_type == "code":
            code_body = str(params.get("code") or "")
            if "import_module(" in code_body and "modules." in code_body:
                ir_type = "module_call"

        ir_node: Dict[str, Any] = {
            "id": ir_id,
            "original_tag": node_tag,
            "type": ir_type,
            "title": title,
            "note": note,
            "params": params,
            "pos": {
                "x": _parse_num(node_ui.get("NodePx"), 0),
                "y": _parse_num(node_ui.get("NodePy"), 0),
            },
        }
        if ir_type in UI_PLACEHOLDER_TYPES:
            ir_node["needs_pickup"] = True

        ir_nodes.append(ir_node)

        # 硬编码扫描
        if ir_type in ("code", "module_call") and params.get("code"):
            warnings.extend(
                scan_hardcodes(
                    str(params["code"]),
                    location=f"{title} ({ir_id})",
                    node_id=ir_id,
                    ignore_comments=True,
                )
            )
        elif ir_type == "unlock_screen":
            for field in ("uname", "upass"):
                if params.get(field):
                    warnings.append(
                        {
                            "rule": "hardcoded_credential_param",
                            "severity": "error",
                            "location": f"{title}.{field} ({ir_id})",
                            "node_id": ir_id,
                            "line": 1,
                            "match": "***",
                            "suggestion": "解锁屏账号/密码禁止明文填写，请连接云端资产变量",
                        }
                    )
        else:
            for k, v in params.items():
                if isinstance(v, str) and v.strip():
                    warnings.extend(
                        scan_hardcodes(
                            v,
                            location=f"{title}.{k} ({ir_id})",
                            node_id=ir_id,
                        )
                    )

    ir_edges: List[Dict[str, Any]] = []
    external_edges: List[Dict[str, Any]] = []

    for line in line_list:
        if not isinstance(line, dict):
            continue
        start_obj = line.get("LineStart") if isinstance(line.get("LineStart"), dict) else {}
        end_obj = line.get("LineEnd") if isinstance(line.get("LineEnd"), dict) else {}
        start_pidx = str(start_obj.get("Pidx") or "")
        end_pidx = str(end_obj.get("Pidx") or "")
        if "/" not in start_pidx or "/" not in end_pidx:
            continue

        src_tag, src_pin = start_pidx.split("/", 1)
        dst_tag, dst_pin = end_pidx.split("/", 1)
        kind = "data" if (_is_data_pin(src_pin) or _is_data_pin(dst_pin)) else "flow"

        src_ir = tag_to_ir_id.get(src_tag)
        dst_ir = tag_to_ir_id.get(dst_tag)

        if src_ir and dst_ir:
            ir_edges.append(
                {
                    "source": src_ir,
                    "source_pin": src_pin,
                    "target": dst_ir,
                    "target_pin": dst_pin,
                    "kind": kind,
                }
            )
        else:
            external_edges.append(
                {
                    "source": src_ir or f"external:{src_tag}",
                    "source_pin": src_pin,
                    "target": dst_ir or f"external:{dst_tag}",
                    "target_pin": dst_pin,
                    "kind": kind,
                }
            )

    raw_node_count = len(ir_nodes)
    raw_edge_count = len(ir_edges)

    # 若反编译片段不含虚拟 start 节点，则在最左侧补齐「开始」起点并连入首节点（不平移已有节点坐标以保持往返坐标一致）
    if ir_nodes and not any(str(n.get("type") or "").strip().lower() == "start" for n in ir_nodes):
        incoming_targets = {
            str(e.get("target") or "")
            for e in ir_edges
            if str(e.get("kind") or "flow") == "flow" and e.get("target")
        }
        xs = [float((n.get("pos") or {}).get("x", 180)) for n in ir_nodes]
        min_x = int(min(xs))
        first_y = int(float((ir_nodes[0].get("pos") or {}).get("y", 140)))

        entry_ids = [
            str(n.get("id") or "")
            for n in ir_nodes
            if str(n.get("id") or "") not in incoming_targets
            and str(n.get("type") or "") not in ("var_get", "var_set")
        ]
        if not entry_ids:
            entry_ids = [str(ir_nodes[0].get("id") or "")]

        ir_nodes.insert(
            0,
            {
                "id": "start",
                "type": "start",
                "title": "开始",
                "note": "流程起始节点",
                "params": {},
                "pos": {"x": min_x - 180, "y": first_y},
            },
        )
        for tgt in entry_ids[:3]:
            if tgt:
                ir_edges.insert(
                    0,
                    {
                        "source": "start",
                        "source_pin": "EPin_Flow_Out",
                        "target": tgt,
                        "target_pin": "EPin_Flow_In",
                        "kind": "flow",
                    },
                )

    subflow_ir = {
        "subflow_id": str(flow_copy.get("name") or "sf_imported"),
        "name": str(flow_copy.get("name") or "导入子流程"),
        "nodes": ir_nodes,
        "edges": ir_edges,
    }
    if external_edges:
        subflow_ir["external_edges"] = external_edges

    ir_chars = len(json.dumps(subflow_ir, ensure_ascii=False))
    compression_ratio = (
        round((1.0 - (ir_chars / float(raw_chars))) * 100.0, 2) if raw_chars > 0 else 0.0
    )

    return {
        "schema_version": "1.0",
        "pro_dir": pro_dir,
        "subflow": subflow_ir,
        "hardcode_warnings": warnings,
        "stats": {
            "raw_chars": raw_chars,
            "ir_chars": ir_chars,
            "compression_ratio": compression_ratio,
            "node_count": raw_node_count,
            "edge_count": raw_edge_count,
            "external_edge_count": len(external_edges),
        },
    }
