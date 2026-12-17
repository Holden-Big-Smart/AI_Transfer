# -*- coding: utf-8 -*-
"""艺赛旗（i-Search）RPA 26 类组件字典、Base64/三层嵌套编解码与引脚偏移计算。

严格兼容 Python 3.8（仅使用 typing 泛型，无 PEP 604/3.9+ 语法，纯标准库）。
"""

import ast
import base64
import json
from typing import Any, Dict, List, Optional, Tuple, Union


def b64_encode(text: str) -> str:
    """将 UTF-8 字符串编码为 Base64。"""
    if text is None or text == "":
        return ""
    return base64.b64encode(str(text).encode("utf-8")).decode("ascii")


def b64_decode(b64_text: str) -> str:
    """将 Base64 解码为 UTF-8 字符串；空串或异常输入安全返回原文本或空串。"""
    if not b64_text or not isinstance(b64_text, str):
        return ""
    try:
        return base64.b64decode(b64_text.encode("ascii")).decode("utf-8")
    except Exception:
        return ""


def wrap_val(raw: Any) -> str:
    """单层包装：序列化为 {"val": "<Base64>"} 的带缩进 JSON 字符串。"""
    text = "" if raw is None else str(raw)
    return json.dumps({"val": b64_encode(text)}, indent=4, ensure_ascii=False) + "\n"


def unwrap_val(wrapped: Any) -> str:
    """解包单层 {"val": "<Base64>"} 属性字符串。"""
    if wrapped is None or wrapped == "":
        return ""
    obj: Any = wrapped
    if isinstance(wrapped, str):
        try:
            obj = json.loads(wrapped)
        except Exception:
            return wrapped
    if isinstance(obj, dict):
        return b64_decode(str(obj.get("val") or ""))
    return ""


def wrap_pbcode(code: str, pimport: str = "") -> str:
    """代码块包装：{"PBCode": "<Base64>", "PImport": "<Base64 or empty>"}。"""
    return (
        json.dumps(
            {
                "PBCode": b64_encode(code or ""),
                "PImport": b64_encode(pimport) if pimport else "",
            },
            indent=4,
            ensure_ascii=False,
        )
        + "\n"
    )


def unwrap_pbcode(wrapped: Any) -> Tuple[str, str]:
    """解包代码块包装，返回 (code, pimport)。"""
    if not wrapped:
        return "", ""
    obj: Any = wrapped
    if isinstance(wrapped, str):
        try:
            obj = json.loads(wrapped)
        except Exception:
            return "", ""
    if isinstance(obj, dict):
        code = b64_decode(str(obj.get("PBCode") or ""))
        pimport = b64_decode(str(obj.get("PImport") or ""))
        return code, pimport
    return "", ""


def wrap_condition_pair(
    value: str,
    mode: int = 2,
    name: str = "Condition",
    indent: Optional[int] = 4,
) -> str:
    """构造带 format + val 的条件/表达式 JSON 字符串（供三层嵌套及 While 条件共用）。"""
    safe_mode = 1 if int(mode) == 1 else 2
    if safe_mode == 1:
        fmt_obj: Dict[str, Any] = {
            "mode": 1,
            "name": name,
            "relation": None,
            "value": value,
        }
    else:
        fmt_obj = {
            "mode": 2,
            "name": name,
            "value": value,
        }
    fmt_compact = json.dumps(fmt_obj, ensure_ascii=False, separators=(",", ":"))
    payload = {
        "format": b64_encode(fmt_compact),
        "val": b64_encode(value),
    }
    if indent is not None:
        return json.dumps(payload, indent=indent, ensure_ascii=False) + "\n"
    return json.dumps(payload, ensure_ascii=False)


def unwrap_condition_pair(raw: Any) -> Dict[str, Any]:
    """解包 {"format": "<b64>", "val": "<b64>"} 结构体。"""
    obj: Any = raw
    if isinstance(raw, str):
        try:
            obj = json.loads(raw)
        except Exception:
            return {"mode": 2, "name": "", "value": raw}
    if not isinstance(obj, dict):
        return {"mode": 2, "name": "", "value": ""}

    val_decoded = b64_decode(str(obj.get("val") or ""))
    fmt_decoded = b64_decode(str(obj.get("format") or ""))
    if fmt_decoded:
        try:
            fmt_obj = json.loads(fmt_decoded)
            if isinstance(fmt_obj, dict):
                return {
                    "mode": int(fmt_obj.get("mode", 2)),
                    "name": str(fmt_obj.get("name") or ""),
                    "value": str(fmt_obj.get("value") if fmt_obj.get("value") is not None else val_decoded),
                }
        except Exception:
            pass
    return {"mode": 2, "name": "", "value": val_decoded}


def wrap_triple_nested(
    items: List[Dict[str, Any]],
    default_name_prefix: str = "Condition",
    space_after_index: bool = True,
) -> str:
    """三层嵌套包装（用于 IF 分支 EP_IFNELSE_V2 与 输出日志 EP_NOUTPUTINFO）。"""
    outer: List[Dict[str, str]] = []
    for idx, item in enumerate(items, start=1):
        val_str = "" if item.get("value") is None else str(item.get("value"))
        mode = int(item.get("mode", 2))
        default_name = (
            f"{default_name_prefix} {idx}"
            if space_after_index
            else f"{default_name_prefix}{idx}"
        )
        name = str(item.get("name") or default_name)
        mid_str = wrap_condition_pair(value=val_str, mode=mode, name=name, indent=4)
        outer.append({f"EPin_Par|{idx}": mid_str})
    return json.dumps(outer, indent=4, ensure_ascii=False) + "\n"


def unwrap_triple_nested(raw: Any) -> List[Dict[str, Any]]:
    """解包三层嵌套字符串或列表。"""
    arr: Any = raw
    if isinstance(raw, str):
        try:
            arr = json.loads(raw)
        except Exception:
            return []
    if not isinstance(arr, list):
        return []

    results: List[Dict[str, Any]] = []
    for entry in arr:
        if not isinstance(entry, dict):
            continue
        for pin_id, mid_raw in entry.items():
            parsed = unwrap_condition_pair(mid_raw)
            parsed["pin"] = str(pin_id)
            results.append(parsed)
    return results


def make_ep_gen(
    note: str = "",
    before_delay: str = "0",
    after_delay: str = "0",
    waitfor: Optional[str] = None,
) -> Dict[str, str]:
    """构造标准 EP_Gen 属性字典。"""
    ep_gen: Dict[str, str] = {
        "EP_Gen_AFTERDELAY": wrap_val(after_delay),
        "EP_Gen_BEFOREDELAY": wrap_val(before_delay),
        "EP_Gen_NOTE": wrap_val(note),
    }
    if waitfor is not None:
        ep_gen["EP_Gen_WAITFOR"] = wrap_val(waitfor)
    return ep_gen


def ensure_python_string_literal(value: str) -> str:
    """若表达式未加引号，将其包装为安全的 Python 字符串字面量（如 'abc'）。"""
    s = (value or "").strip()
    if not s:
        return "''"
    if (s.startswith("'") and s.endswith("'")) or (s.startswith('"') and s.endswith('"')):
        return s
    return repr(s)


def ensure_python_expr_or_literal(value: str) -> str:
    """校验表达式是否可被 Python 解析；若为裸文本则自动加引号，保留合法变量/f-string/函数调用。"""
    s = (value or "").strip()
    if not s:
        return "''"
    if (s.startswith("'") and s.endswith("'")) or (s.startswith('"') and s.endswith('"')):
        return s
    try:
        ast.parse(s, mode="eval")
        return s
    except SyntaxError:
        return repr(s)


def ensure_python_string_or_self_expr(value: str) -> str:
    """将裸标识符/文件名/路径统一包装为带引号字符串；仅保留合法的 self.* 引用或函数调用/拼接表达式。"""
    s = (value or "").strip()
    if not s:
        return "''"
    if (
        (s.startswith("'") and s.endswith("'"))
        or (s.startswith('"') and s.endswith('"'))
        or (s.startswith("r'") and s.endswith("'"))
        or (s.startswith('r"') and s.endswith('"'))
        or (s.startswith("f'") and s.endswith("'"))
        or (s.startswith('f"') and s.endswith('"'))
    ):
        return s
    if s.startswith("self.") or any(ch in s for ch in ("(", "+", "[")):
        try:
            ast.parse(s, mode="eval")
            return s
        except SyntaxError:
            pass
    return repr(s)


def format_coord(val: Union[int, float]) -> str:
    """格式化节点或引脚坐标，整数输出整数字符串，小数保留精简格式。"""
    fval = float(val)
    if fval.is_integer():
        return str(int(fval))
    return f"{fval:g}"


def extract_ret_var(params: Optional[Dict[str, Any]]) -> str:
    """从节点 params 中提取返回输出变量名（兼容多种常见字段别名）。"""
    p = params or {}
    for key in ("output_var", "ret_var", "result_var", "return_var", "var_output", "output", "ret"):
        val = p.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return ""


# 26 类已验证组件全量元信息字典
COMPONENT_SPECS: Dict[str, Dict[str, Any]] = {
    "code": {
        "subtype": "EnumWidget_Code_Custom",
        "node_model": "2",
        "default_title": "代码块",
        "category": "code",
    },
    "module_call": {
        "subtype": "EnumWidget_Code_Custom",
        "node_model": "2",
        "default_title": "模块调用",
        "category": "code",
    },
    "if": {
        "subtype": "EnumWidget_Syntax_elif_V2",
        "node_model": "2",
        "default_title": "IF分支",
        "category": "control",
    },
    "for": {
        "subtype": "EnumWidget_Syntax_for",
        "node_model": "2",
        "default_title": "For循环",
        "category": "control",
    },
    "while": {
        "subtype": "EnumWidget_Syntax_while",
        "node_model": "2",
        "default_title": "While循环",
        "category": "control",
    },
    "try": {
        "subtype": "EnumWidget_Syntax_try",
        "node_model": "2",
        "default_title": "Try异常",
        "category": "control",
    },
    "raise": {
        "subtype": "EnumWidget_Syntax_raise",
        "node_model": "2",
        "default_title": "抛出异常",
        "category": "control",
    },
    "break": {
        "subtype": "EnumWidget_Syntax_break",
        "node_model": "2",
        "default_title": "Break中断",
        "category": "control",
    },
    "continue": {
        "subtype": "EnumWidget_Syntax_continue",
        "node_model": "2",
        "default_title": "Continue继续",
        "category": "control",
    },
    "sequence": {
        "subtype": "EnumWidget_Program_Sequence",
        "node_model": "2",
        "default_title": "序列",
        "category": "control",
    },
    "wait": {
        "subtype": "Custom_time1",
        "node_model": "2",
        "default_title": "等待时间",
        "category": "basic",
    },
    "log": {
        "subtype": "EnumWidget_Win_IPrint",
        "node_model": "2",
        "default_title": "输出日志",
        "category": "basic",
    },
    "subflow": {
        "subtype": "EnumWidget_Program_subflow",
        "node_model": "2",
        "default_title": "子流程",
        "category": "program",
    },
    "cloud_get_var": {
        "subtype": "EnumWidget_Cloud_GetVar",
        "node_model": "2",
        "default_title": "获取变量",
        "category": "cloud",
    },
    "cloud_download_file": {
        "subtype": "EnumWidget_Cloud_DownloadFile",
        "node_model": "2",
        "default_title": "下载文件",
        "category": "cloud",
    },
    "get_screen_lock": {
        "subtype": "EnumWidget_Program_GetScreenLock",
        "node_model": "2",
        "default_title": "是否锁屏",
        "category": "system",
    },
    "driver_input": {
        "subtype": "EnumWidget_Key_WidgetInput",
        "node_model": "2",
        "default_title": "控件输入(驱动级)",
        "category": "input",
    },
    "unlock_screen": {
        "subtype": "Custom_lock",
        "node_model": "2",
        "default_title": "解锁屏",
        "category": "system",
    },
    "keyboard": {
        "subtype": "EnumWidget_Gen_Key_Keyboard_V2",
        "node_model": "1",
        "default_title": "模拟按键",
        "category": "input",
    },
    "ui_click_placeholder": {
        "subtype": "EnumWidget_Gen_MouseClick_v2",
        "node_model": "1",
        "default_title": "鼠标点击(待拾取)",
        "category": "ui_placeholder",
    },
    "ui_gettext_placeholder": {
        "subtype": "EnumWidget_Gen_GetText",
        "node_model": "1",
        "default_title": "获取文本(待拾取)",
        "category": "ui_placeholder",
    },
    "ui_settext_placeholder": {
        "subtype": "EnumWidget_Gen_SetText",
        "node_model": "1",
        "default_title": "设置文本(待拾取)",
        "category": "ui_placeholder",
    },
    "uia_click": {
        "subtype": "EnumWidget_CSUIA_MouseClick_v2",
        "node_model": "2",
        "default_title": "UIA鼠标点击",
        "category": "uia",
    },
    "uia_gettext": {
        "subtype": "EnumWidget_CSUIA_GetText",
        "node_model": "2",
        "default_title": "UIA获取文本",
        "category": "uia",
    },
    "var_get": {
        "subtype": "VarGGet",
        "node_model": "2",
        "default_title": "读取变量",
        "category": "var",
        "allowed_subtypes": ("VarGGet", "VarBPGet", "VarBVGet"),
    },
    "var_set": {
        "subtype": "VarGSet",
        "node_model": "2",
        "default_title": "写入变量",
        "category": "var",
        "allowed_subtypes": ("VarGSet", "VarBVSet"),
    },
    "set_val": {
        "subtype": "SetVal",
        "node_model": "2",
        "default_title": "赋值",
        "category": "var",
    },
}

UI_PLACEHOLDER_TYPES = {
    "ui_click_placeholder",
    "ui_gettext_placeholder",
    "ui_settext_placeholder",
}

VIRTUAL_ENTRY_TYPES = {"start"}

SUBTYPE_TO_IR_TYPE: Dict[str, str] = {}
for _ir_type, _spec in COMPONENT_SPECS.items():
    if _ir_type == "module_call":
        continue
    SUBTYPE_TO_IR_TYPE[_spec["subtype"]] = _ir_type
    for _alt in _spec.get("allowed_subtypes", ()):
        SUBTYPE_TO_IR_TYPE[_alt] = _ir_type


def resolve_var_subtype(ir_type: str, params: Optional[Dict[str, Any]] = None) -> str:
    """解析 var_get / var_set 的具体 NodeSubType（VarGGet/VarBPGet/VarBVGet/VarGSet/VarBVSet）。"""
    p = params or {}
    explicit = str(p.get("subtype") or "").strip()
    if ir_type == "var_get":
        if explicit in ("VarGGet", "VarBPGet", "VarBVGet"):
            return explicit
        scope = str(p.get("scope") or "global").lower().strip()
        if scope in ("bp", "flow_param"):
            return "VarBPGet"
        if scope in ("bv", "flow_var", "local"):
            return "VarBVGet"
        return "VarGGet"
    if ir_type == "var_set":
        if explicit in ("VarGSet", "VarBVSet"):
            return explicit
        scope = str(p.get("scope") or "global").lower().strip()
        if scope in ("bv", "flow_var", "local"):
            return "VarBVSet"
        return "VarGSet"
    spec = COMPONENT_SPECS.get(ir_type)
    if not spec:
        raise ValueError(f"未知 RPA 组件类型: {ir_type}")
    return str(spec["subtype"])


def get_pin_offset(
    ir_type: str,
    pin_name: str,
    params: Optional[Dict[str, Any]] = None,
) -> Tuple[float, float]:
    """根据组件类型、引脚名与节点参数返回引脚相对 NodePx/NodePy 的偏移 (dx, dy)。"""
    p = params or {}

    if ir_type in ("code", "module_call", "subflow", "uia_click"):
        if pin_name == "EPin_Flow_In":
            return (-3, 40)
        if pin_name == "EPin_Flow_Out":
            return (127, 40)

    if ir_type == "uia_gettext":
        if pin_name == "EPin_Flow_In":
            return (-3, 40)
        if pin_name == "EPin_Flow_Out":
            return (127, 40)
        if pin_name == "EPin_Ret1":
            return (128, 68)

    if ir_type == "if":
        if pin_name == "EPin_Flow_In":
            return (-3, 16)
        if pin_name == "EPin_Flow_Out":
            return (127, 16)
        conds = p.get("conditions")
        n_cond = max(1, len(conds) if isinstance(conds, list) else 1)
        if pin_name.startswith("EPin_Par|"):
            k = int(pin_name.split("|", 1)[1])
            return (-4, 44 + (k - 1) * 48)
        if pin_name == "EPin_Sub_Out|1":
            return (127, 68)
        if pin_name == "EPin_Sub_Out|2":
            return (127, 92 + (n_cond - 1) * 48)
        if pin_name.startswith("EPin_Sub_Out|"):
            sub_idx = int(pin_name.split("|", 1)[1])
            k = sub_idx - 1
            return (127, 68 + (k - 1) * 48)

    if ir_type == "for":
        if pin_name == "EPin_Flow_In":
            return (-3, 16)
        if pin_name == "EPin_Flow_Out":
            return (127, 16)
        if pin_name == "EPin_Sub_Out1":
            return (127, 44)
        if pin_name == "EPin_Sub_Out2":
            return (127, 92)

    if ir_type == "while":
        if pin_name == "EPin_Flow_In":
            return (-3, 16)
        if pin_name == "EPin_Flow_Out":
            return (127, 16)
        if pin_name == "EPin_Sub_Out1":
            return (127, 44)
        if pin_name == "EPin_Sub_Out2":
            return (127, 68)

    if ir_type == "try":
        if pin_name == "EPin_Flow_In":
            return (-3, 16)
        if pin_name == "EPin_Flow_Out":
            return (127, 16)
        if pin_name == "EPin_Flow_Out1":
            return (127, 44)
        if pin_name == "EPin_Flow_Out2":
            return (127, 68)
        if pin_name == "EPin_Flow_Out3":
            return (127, 92)

    if ir_type in ("raise", "break", "continue"):
        if pin_name == "EPin_Flow_In":
            return (-3, 16)

    if ir_type == "sequence":
        if pin_name == "EPin_Flow_In":
            return (-3, 16)
        if pin_name.startswith("EPin_Flow_Out|"):
            k = int(pin_name.split("|", 1)[1])
            return (127, 44 + (k - 1) * 24)

    if ir_type == "log":
        if pin_name == "EPin_Flow_In":
            return (-3, 16)
        if pin_name == "EPin_Flow_Out":
            return (127, 16)
        if pin_name.startswith("EPin_Par|"):
            k = int(pin_name.split("|", 1)[1])
            return (-4, 44 + (k - 1) * 24)

    if ir_type in ("cloud_get_var", "get_screen_lock"):
        if pin_name == "EPin_Flow_In":
            return (-3, 16)
        if pin_name == "EPin_Flow_Out":
            return (127, 16)
        if pin_name == "EPin_Ret1":
            return (128, 44)

    if ir_type == "unlock_screen":
        if pin_name == "EPin_Flow_In":
            return (-3, 16)
        if pin_name == "EPin_Flow_Out":
            return (127, 16)
        if pin_name == "EPC_upass":
            return (-4, 44)

    if ir_type in (
        "wait",
        "driver_input",
        "keyboard",
        "ui_click_placeholder",
        "ui_gettext_placeholder",
        "ui_settext_placeholder",
    ):
        if pin_name == "EPin_Flow_In":
            return (-3, 16)
        if pin_name == "EPin_Flow_Out":
            return (127, 16)

    if ir_type == "var_get":
        if pin_name == "EPin_Ret":
            return (112, -10.5)

    if ir_type == "var_set":
        if pin_name == "EPin_Par":
            return (12, -10.5)

    if ir_type == "set_val":
        if pin_name == "EPin_Flow_In":
            return (-3, 16)
        if pin_name == "EPin_Flow_Out":
            return (127, 16)
        if pin_name == "EPin_Par":
            return (12, -10.5)
        if pin_name == "EPin_Ret":
            return (112, -10.5)

    # 通用兜底偏移（防止未知扩展引脚报错）
    if "In" in pin_name or "Par" in pin_name:
        return (-3, 16)
    return (127, 16)


def _build_default_module_call_code(params: Dict[str, Any]) -> str:
    """为 module_call 在未显式传入 code 时生成标准 importlib 调用代码。"""
    mod_name = str(params.get("module_name") or "demo_task").strip()
    if mod_name.startswith("modules."):
        mod_path = mod_name
        short_name = mod_name.split(".", 1)[1]
    else:
        short_name = mod_name[:-3] if mod_name.endswith(".py") else mod_name
        mod_path = f"modules.{short_name}"
    result_var = str(params.get("result_var") or f"{short_name}_result").strip()
    func_name = str(params.get("func_name") or "start_task").strip()
    args_expr = str(params.get("args_expr") or "{}").strip()
    title = str(params.get("summary") or f"调用模块 {mod_path}").strip()
    lines = [
        f"# 【节点功能】{title}",
        f"# 【输出变量】self.{result_var}",
        "import importlib",
        f'_mod = importlib.import_module("{mod_path}")',
        f"importlib.reload(_mod)",
        f"self.{result_var} = _mod.{func_name}({args_expr})",
        f'print(f"[{short_name}] -> {{self.{result_var}}}")',
    ]
    return "\n".join(lines) + "\n"


def _normalize_conditions(params: Dict[str, Any]) -> List[Dict[str, Any]]:
    raw = params.get("conditions")
    if isinstance(raw, list) and raw:
        items: List[Dict[str, Any]] = []
        for idx, entry in enumerate(raw, start=1):
            if isinstance(entry, dict):
                items.append(
                    {
                        "value": str(entry.get("value") if entry.get("value") is not None else "True"),
                        "mode": int(entry.get("mode", 2)),
                        "name": str(entry.get("name") or f"Condition {idx}"),
                    }
                )
            else:
                items.append({"value": str(entry), "mode": 2, "name": f"Condition {idx}"})
        return items
    single = params.get("condition")
    if single is not None:
        return [{"value": str(single), "mode": int(params.get("mode", 2)), "name": "Condition 1"}]
    return [{"value": "True", "mode": 2, "name": "Condition 1"}]


def _normalize_log_outputs(params: Dict[str, Any]) -> List[Dict[str, Any]]:
    raw = params.get("outputs")
    if isinstance(raw, list) and raw:
        items: List[Dict[str, Any]] = []
        for entry in raw:
            if isinstance(entry, dict):
                mode = int(entry.get("mode", 2))
                raw_val = str(entry.get("value") if entry.get("value") is not None else '""')
                final_val = ensure_python_expr_or_literal(raw_val) if mode == 2 else raw_val
                items.append(
                    {
                        "value": final_val,
                        "mode": mode,
                        "name": str(entry.get("name") or "Output"),
                    }
                )
            else:
                items.append({"value": ensure_python_expr_or_literal(str(entry)), "mode": 2, "name": "Output"})
        return items
    msg = params.get("message")
    if msg is None:
        msg = params.get("text", '""')
    mode = int(params.get("mode", 2))
    raw_msg = str(msg)
    final_msg = ensure_python_expr_or_literal(raw_msg) if mode == 2 else raw_msg
    return [{"value": final_msg, "mode": mode, "name": "Output"}]


def build_isearch_node(
    ir_node: Dict[str, Any],
    node_tag: str,
    tvar_seed: str,
) -> Dict[str, Any]:
    """将单个 Flow IR 节点编译为艺赛旗 NodeList 字典结构。"""
    ir_type = str(ir_node.get("type") or "").strip()
    if ir_type not in COMPONENT_SPECS:
        raise ValueError(f"不支持的组件类型: {ir_type}")

    spec = COMPONENT_SPECS[ir_type]
    params: Dict[str, Any] = dict(ir_node.get("params") or {})
    note = str(ir_node.get("note") or "")
    title = str(ir_node.get("title") or spec["default_title"])
    pos = ir_node.get("pos") or {}
    px = format_coord(pos.get("x", 0))
    py = format_coord(pos.get("y", 0))

    subtype = resolve_var_subtype(ir_type, params)
    node_model = str(params.get("node_model") or spec["node_model"])
    node_ptag = str(params.get("node_ptag") or "")
    node_element_id = str(params.get("node_element_id") or "")

    before_delay = str(params.get("before_delay", "0"))
    after_delay = str(params.get("after_delay", "0"))

    panel_data: Dict[str, Any] = {
        "ExpandedGroups": [],
        "InputProperty": {"mouse_x": 0, "mouse_y": 0},
        "PubProperty": "",
        "RetPins": [],
    }
    node_ui: Dict[str, Any] = {
        "NodeElementID": node_element_id,
        "NodeModel": node_model,
        "NodePropErr": False,
        "NodePx": px,
        "NodePy": py,
        "NodeSubType": subtype,
        "NodeTag": node_tag,
        "NodeTitle": title,
    }
    if node_ptag:
        node_ui["NodePTag"] = node_ptag

    node_prop: Any = {}

    if ir_type in ("code", "module_call"):
        code_text = str(params.get("code") or "")
        if not code_text and ir_type == "module_call":
            code_text = _build_default_module_call_code(params)
        pimport = str(params.get("pimport") or "")
        node_prop = {
            "EP_CONTROL": {
                "EP_CONTROL_IMPORT": wrap_pbcode(code_text, pimport),
            },
            "EP_Gen": make_ep_gen(note=note, before_delay=before_delay, after_delay=after_delay),
        }

    elif ir_type == "if":
        conds = _normalize_conditions(params)
        node_pins: List[Dict[str, str]] = []
        for idx in range(1, len(conds) + 1):
            node_pins.append(
                {
                    "Pin_EnumID": f"EPin_Par|{idx}",
                    "Pin_EnumPID": "EP_IFNELSE_V2",
                    "Pin_GroupID": "-1",
                    "Pin_ItemName": f"条件{idx}",
                    "Pin_Side": "L",
                    "Pin_Type": "EPin_Par",
                }
            )
        node_pins.append(
            {
                "Pin_EnumID": "EPin_Sub_Out|1",
                "Pin_GroupID": "-1",
                "Pin_ItemName": "为真时",
                "Pin_Side": "R",
                "Pin_Type": "EPin_Sub_Out",
            }
        )
        node_pins.append(
            {
                "Pin_EnumID": "EPin_Sub_Out|2",
                "Pin_GroupID": "-1",
                "Pin_ItemName": "为假时",
                "Pin_Side": "R",
                "Pin_Type": "EPin_Sub_Out",
            }
        )
        for idx in range(2, len(conds) + 1):
            node_pins.append(
                {
                    "Pin_EnumID": f"EPin_Sub_Out|{idx + 1}",
                    "Pin_GroupID": "-1",
                    "Pin_ItemName": f"条件{idx}为真时",
                    "Pin_Side": "R",
                    "Pin_Type": "EPin_Sub_Out",
                }
            )
        node_ui["NodePins"] = node_pins
        node_ui["NodePinsDynamicCount"] = str(len(conds))
        node_prop = {
            "EP_Gen": make_ep_gen(note=note, before_delay=before_delay, after_delay=after_delay),
            "EP_INPUT": {
                "EP_IFNELSE_V2": wrap_triple_nested(conds, default_name_prefix="Condition", space_after_index=True),
            },
        }

    elif ir_type == "for":
        array_item = str(params.get("array_item") or "range(1,6,1)")
        item_name = str(params.get("item") or "item")
        panel_data["RetPins"] = [{"Pin_EnumID": "EP_CONTROL_ITEM", "Pin_TVarName": tvar_seed}]
        node_prop = {
            "EP_CONTROL": {
                "EP_CONTROL_ARRAYITEM": wrap_val(array_item),
                "EP_CONTROL_ITEM": wrap_val(item_name),
            },
            "EP_Gen": make_ep_gen(note=note, before_delay=before_delay, after_delay=after_delay),
        }

    elif ir_type == "while":
        cond_val = str(params.get("condition") if params.get("condition") is not None else "True")
        cond_mode = int(params.get("mode", 2))
        node_prop = {
            "EP_CONTROL": {
                "EP_CONTROL_CONDITION": wrap_condition_pair(cond_val, mode=cond_mode, name="Condition", indent=4),
            },
            "EP_Gen": make_ep_gen(note=note, before_delay=before_delay, after_delay=after_delay),
        }

    elif ir_type in ("try", "break", "continue"):
        node_prop = {
            "EP_Gen": make_ep_gen(note=note, before_delay=before_delay, after_delay=after_delay),
        }

    elif ir_type == "raise":
        raise_content = ensure_python_string_literal(str(params.get("raise_content") or params.get("message") or "异常"))
        node_prop = {
            "EP_CONTROL": {
                "EP_RaiseContent": wrap_val(raise_content),
            },
            "EP_Gen": make_ep_gen(note=note, before_delay=before_delay, after_delay=after_delay),
        }

    elif ir_type == "sequence":
        branch_count = max(1, int(params.get("count") or len(params.get("branches") or []) or 2))
        node_pins = []
        for idx in range(1, branch_count + 1):
            node_pins.append(
                {
                    "Pin_EnumID": f"EPin_Flow_Out|{idx}",
                    "Pin_GroupID": "-1",
                    "Pin_ItemName": f"序列{idx}",
                    "Pin_Side": "R",
                    "Pin_Type": "EPin_Flow_Out",
                }
            )
        node_ui["NodePins"] = node_pins
        node_ui["NodePinsDynamicCount"] = str(branch_count)
        node_prop = {
            "EP_Gen": make_ep_gen(note=note, before_delay=before_delay, after_delay=after_delay),
        }

    elif ir_type == "wait":
        raw_wait = params.get("wait_time")
        if raw_wait is None:
            raw_wait = params.get("seconds")
        wait_time = str(raw_wait if raw_wait is not None else "3")
        panel_data["RetPins"] = [{"Pin_EnumID": "EPin_Ret1", "Pin_TVarName": tvar_seed}]
        node_prop = {
            "EP_CONTROL": {
                "EPC_wait_time": wrap_val(wait_time),
            },
            "EP_Gen": make_ep_gen(note=note, before_delay=before_delay, after_delay=after_delay),
            "EP_RET": {
                "EPin_Ret1": wrap_val(extract_ret_var(params)),
            },
        }

    elif ir_type == "log":
        outputs = _normalize_log_outputs(params)
        node_pins = []
        for idx in range(1, len(outputs) + 1):
            node_pins.append(
                {
                    "Pin_EnumID": f"EPin_Par|{idx}",
                    "Pin_EnumPID": "EP_NOUTPUTINFO",
                    "Pin_GroupID": "-1",
                    "Pin_ItemName": "输出",
                    "Pin_Side": "L",
                    "Pin_Type": "EPin_Par",
                }
            )
        node_ui["NodePins"] = node_pins
        node_ui["NodePinsDynamicCount"] = str(len(outputs))
        node_prop = {
            "EP_Gen": make_ep_gen(note=note, before_delay=before_delay, after_delay=after_delay),
            "EP_INPUT": {
                "EP_NOUTPUTINFO": wrap_triple_nested(outputs, default_name_prefix="Output", space_after_index=False),
            },
        }

    elif ir_type == "subflow":
        node_prop = {
            "EP_FLOW": {
                "EP_FLOW_PATH": wrap_val(str(params.get("flow_path") or "")),
            },
            "EP_FLOW_OUTPUT": {},
            "EP_Gen": make_ep_gen(note=note, before_delay=before_delay, after_delay=after_delay),
        }

    elif ir_type == "cloud_get_var":
        var_name = ensure_python_string_or_self_expr(str(params.get("var_name") or ""))
        timeout = str(params.get("timeout") if params.get("timeout") is not None else "5")
        panel_data["RetPins"] = [{"Pin_EnumID": "EPin_Ret1", "Pin_TVarName": tvar_seed}]
        node_prop = {
            "EP_CONTROL": {
                "EP_CONTROL_NAME": wrap_val(var_name),
            },
            "EP_Gen": make_ep_gen(note=note, before_delay=before_delay, after_delay=after_delay),
            "EP_INPUT": {
                "EP_INPUT_EDIT_TimeOut": wrap_val(timeout),
            },
            "EP_RET": {
                "EPin_Ret1": wrap_val(extract_ret_var(params)),
            },
        }

    elif ir_type == "cloud_download_file":
        file_expr = ensure_python_string_or_self_expr(
            str(params.get("file_name") or params.get("path") or "project_config.ini")
        )
        down_dir_expr = ensure_python_string_or_self_expr(
            str(params.get("down_path") or params.get("target_dir") or "./conf")
        )
        owner_expr = ensure_python_string_or_self_expr(str(params.get("owner_scope") or "user"))
        is_lasted = "True" if str(params.get("is_lasted", "True")).lower() != "false" else "False"
        whether_overwrite = (
            "True" if str(params.get("whether_overwrite", "True")).lower() != "false" else "False"
        )
        panel_data["RetPins"] = [{"Pin_EnumID": "EPin_Ret1", "Pin_TVarName": tvar_seed}]
        node_prop = {
            "EP_CONTROL": {
                "EPC_down_path": wrap_val(down_dir_expr),
                "EPC_is_lasted": wrap_val(is_lasted),
                "EPC_is_overwrite": wrap_val(owner_expr),
                "EPC_path": wrap_val(file_expr),
                "EPC_whether_overwrite": wrap_val(whether_overwrite),
            },
            "EP_Gen": make_ep_gen(note=note, before_delay=before_delay, after_delay=after_delay),
            "EP_RET": {
                "EPin_Ret1": wrap_val(extract_ret_var(params)),
            },
        }

    elif ir_type == "get_screen_lock":
        panel_data["RetPins"] = [{"Pin_EnumID": "EPin_Ret1", "Pin_TVarName": tvar_seed}]
        node_prop = {
            "EP_Gen": make_ep_gen(note=note, before_delay=before_delay, after_delay=after_delay),
            "EP_RET": {
                "EPin_Ret1": wrap_val(extract_ret_var(params)),
            },
        }

    elif ir_type == "driver_input":
        text_expr = ensure_python_string_literal(str(params.get("text") or ""))
        interval_time = str(params.get("interval_time") if params.get("interval_time") is not None else "500")
        waitfor = str(params.get("waitfor") if params.get("waitfor") is not None else "5000")
        win_class = str(params.get("window_class") or "")
        win_title = str(params.get("window_title") or "")
        node_prop = {
            "EP_CONTROL": {
                "EP_CONTROL_TEXT": wrap_val(text_expr),
            },
            "EP_Gen": make_ep_gen(
                note=note,
                before_delay=before_delay,
                after_delay=after_delay,
                waitfor=waitfor,
            ),
            "EP_SNAP_SHOT": {
                "EP_SNAP_SHOT_PREVIEW": wrap_val(""),
            },
            "EP_WINDOW": {
                "EP_INTERVAL_TIME": wrap_val(interval_time),
                "EP_WINDOW_CLASS": json.dumps(
                    {"check": "true" if win_class else "false", "val": b64_encode(win_class)},
                    indent=4,
                    ensure_ascii=False,
                )
                + "\n",
                "EP_WINDOW_TITLE": json.dumps(
                    {"check": str(params.get("window_title_check", "true")).lower(), "val": b64_encode(win_title)},
                    indent=4,
                    ensure_ascii=False,
                )
                + "\n",
            },
        }

    elif ir_type == "unlock_screen":
        node_prop = {
            "EP_CONTROL": {
                "EPC_esc_wait_time": wrap_val(str(params.get("esc_wait_time", "2000"))),
                "EPC_next_wait_time": wrap_val(str(params.get("next_wait_time", "2000"))),
                "EPC_try_times": wrap_val(str(params.get("try_times", "3"))),
                "EPC_uname": wrap_val(str(params.get("uname", ""))),
                "EPC_upass": wrap_val(str(params.get("upass", ""))),
            },
            "EP_Gen": make_ep_gen(note=note, before_delay=before_delay, after_delay=after_delay),
        }

    elif ir_type == "keyboard":
        text_expr = ensure_python_string_literal(str(params.get("text") or ""))
        escape_flag = str(params.get("escape", "false")).lower()
        node_prop = {
            "EP_CONTROL": {
                "EP_CONTROL_Escape": wrap_val(escape_flag),
                "EP_CONTROL_TEXT": wrap_val(text_expr),
            },
            "EP_Gen": make_ep_gen(note=note, before_delay=before_delay, after_delay=after_delay),
        }

    elif ir_type in UI_PLACEHOLDER_TYPES:
        node_prop = ""

    elif ir_type in ("uia_click", "uia_gettext"):
        ctrl_path = params.get("control_path") or ""
        if isinstance(ctrl_path, (dict, list)):
            ctrl_path_str = json.dumps(ctrl_path, ensure_ascii=False)
        else:
            ctrl_path_str = str(ctrl_path)
        win_class = str(params.get("window_class") or "")
        win_title = str(params.get("window_title") or "")
        node_prop = {
            "EP_CONTROL": {
                "EP_CONTROL_PATH": wrap_val(ctrl_path_str),
            },
            "EP_Gen": make_ep_gen(note=note, before_delay=before_delay, after_delay=after_delay),
            "EP_WINDOW": {
                "EP_WINDOW_CLASS": wrap_val(win_class),
                "EP_WINDOW_TITLE": wrap_val(win_title),
            },
        }
        if ir_type == "uia_gettext":
            panel_data["RetPins"] = [{"Pin_EnumID": "EPin_Ret1", "Pin_TVarName": tvar_seed}]
            node_prop["EP_RET"] = {"EPin_Ret1": wrap_val(extract_ret_var(params))}

    elif ir_type in ("var_get", "var_set"):
        node_prop = ""

    elif ir_type == "set_val":
        val_expr = str(params.get("value") if params.get("value") is not None else "")
        node_prop = {
            "EP_CONTROL": {
                "EP_CONTROL_VAL": wrap_val(val_expr),
            },
            "EP_Gen": make_ep_gen(note=note, before_delay=before_delay, after_delay=after_delay),
        }

    return {
        "NodePanelData": panel_data,
        "NodeProperty": node_prop,
        "NodeUI": node_ui,
    }
