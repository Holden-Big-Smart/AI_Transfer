# -*- coding: utf-8 -*-
"""Flow IR 与 Python 模块落库后轻量静态自检器（Python 3.8 兼容，纯标准库）。"""

import ast
import re
from typing import Any, Dict, List, Optional, Set

from app.rpa.flow_decompiler import scan_hardcodes
from app.rpa.kb_engine import parse_python_module_header

RETURN_VALUE_NODE_TYPES: Set[str] = {
    "get_screen_lock",
    "cloud_get_var",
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


def run_post_apply_quality_check(
    subflow_ir: Optional[Dict[str, Any]],
    modules: List[Dict[str, Any]],
    updated_module_names: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """在 Flow IR 与 modules 落库后执行 Python 3.8 语法、入口、文档头、硬编码与画布引用一致性自检。"""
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
