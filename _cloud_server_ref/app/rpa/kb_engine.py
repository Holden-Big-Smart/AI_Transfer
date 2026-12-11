# -*- coding: utf-8 -*-
"""RPA 知识库核心引擎（L1~L4 资产泛化脱敏、质量门禁、版本 Diff、混合检索与旧项目提取）。

严格兼容 Python 3.8（仅使用 typing 泛型，纯标准库，严禁 exec/eval）。
"""

import ast
import copy
import difflib
import json
import math
import re
from typing import Any, Dict, List, Optional, Set, Tuple

from app.rpa.component_registry import (
    SUBTYPE_TO_IR_TYPE,
    unwrap_condition_pair,
    unwrap_triple_nested,
    unwrap_val,
)
from app.rpa.flow_decompiler import (
    decompile_flow_copy,
    scan_hardcodes,
)

VALID_KB_LAYERS: Tuple[str, ...] = ("L1", "L2", "L3", "L4", "L5")
VALID_KB_STATUSES: Tuple[str, ...] = ("draft", "verified")

STAGE_KB_LAYERS: Dict[str, List[str]] = {
    "requirements": ["L2", "L4", "L5"],
    "planning": ["L1", "L2", "L5"],
    "development": ["L1", "L2", "L3", "L4", "L5"],
    "debugging": ["L4", "L1", "L5"],
    "delivery": ["L4", "L5"],
}

_WIN_PATH_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_{])([A-Za-z]:(?:\\\\|\\|/)[^\s'\"`,;)\]}]+)")
_UNC_PATH_TOKEN_RE = re.compile(r"(\\\\[A-Za-z0-9_.-]+\\[^\s'\"`,;)\]}]+)")
_EMAIL_TOKEN_RE = re.compile(r"\b([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")
_IPV4_TOKEN_RE = re.compile(
    r"\b((?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)(?:\.(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)){3})\b"
)
_SECRET_LITERAL_RE = re.compile(
    r"(?i)\b(password|passwd|pwd|secret|api_key|apikey|access_token|auth_token|token)\b(\s*[:=]\s*)(['\"])([^'\"]{3,})\3"
)
_PLACEHOLDER_RE = re.compile(r"\{\{(config|cloud_var)\.([A-Za-z0-9_.-]+)\}\}")

_SAFE_IPS = {"127.0.0.1", "0.0.0.0", "255.255.255.255"}

_HEADER_ELEMENT_RULES: List[Tuple[str, Tuple[str, ...]]] = [
    ("模块概述与路径", ("模块概述", "路径")),
    ("依赖包", ("依赖包", "依赖")),
    ("入口函数与 importlib 示例", ("入口函数", "importlib")),
    ("入参说明", ("入参",)),
    ("出参说明", ("出参",)),
    ("对接注意事项", ("注意事项", "对接")),
]


def parse_python_module_header(code: str) -> Dict[str, Any]:
    """解析 modules/*.py 顶部的 6 要素中文文档字符串与入口函数结构。"""
    src = code or ""
    docstring = ""
    has_task_processor = False
    has_start_task = False

    try:
        tree = ast.parse(src)
        docstring = ast.get_docstring(tree) or ""
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef) and node.name == "TaskProcessor":
                has_task_processor = True
            elif isinstance(node, ast.FunctionDef) and node.name == "start_task":
                has_start_task = True
    except SyntaxError:
        m = re.match(r'\s*(?:"""([\s\S]*?)"""|\'\'\'([\s\S]*?)\'\'\')', src)
        if m:
            docstring = (m.group(1) or m.group(2) or "").strip()
        has_task_processor = "class TaskProcessor" in src
        has_start_task = "def start_task" in src

    missing_items: List[str] = []
    for label, keywords in _HEADER_ELEMENT_RULES:
        if not any(kw in docstring for kw in keywords):
            missing_items.append(label)

    summary = ""
    for line in docstring.splitlines():
        clean = line.strip()
        if not clean:
            continue
        if "模块概述" in clean and ":" in clean:
            summary = clean.split(":", 1)[1].strip()[:200]
            break
        if "模块概述" in clean and "：" in clean:
            summary = clean.split("：", 1)[1].strip()[:200]
            break
    if not summary and docstring:
        summary = docstring.splitlines()[0].strip()[:200]

    return {
        "valid": len(missing_items) == 0 and has_start_task,
        "missing_items": missing_items,
        "has_task_processor": has_task_processor,
        "has_start_task": has_start_task,
        "docstring": docstring,
        "summary": summary,
    }


def _sanitize_string_value(
    text: str,
    field_path: str,
    replacements: List[Dict[str, str]],
) -> str:
    if not text or not isinstance(text, str):
        return text

    out = text

    def _record(kind: str, orig: str, repl: str) -> None:
        if len(replacements) < 80:
            replacements.append({"field": field_path, "rule": kind, "original": orig, "replaced": repl})

    def _repl_secret(m: Any) -> str:
        key_name, sep, quote, val = m.group(1), m.group(2), m.group(3), m.group(4)
        if "{{" in val and "}}" in val:
            return m.group(0)
        repl_val = "{{cloud_var." + key_name.lower() + "}}"
        _record("secret", f"{key_name}=***", repl_val)
        return f"{key_name}{sep}{quote}{repl_val}{quote}"

    out = _SECRET_LITERAL_RE.sub(_repl_secret, out)

    def _repl_unc(m: Any) -> str:
        orig = m.group(1)
        _record("unc_path", orig, "{{config.unc_path}}")
        return "{{config.unc_path}}"

    out = _UNC_PATH_TOKEN_RE.sub(_repl_unc, out)

    def _repl_win(m: Any) -> str:
        orig = m.group(1)
        _record("windows_path", orig, "{{config.path}}")
        return "{{config.path}}"

    out = _WIN_PATH_TOKEN_RE.sub(_repl_win, out)

    def _repl_email(m: Any) -> str:
        orig = m.group(1)
        _record("email", orig, "{{config.email}}")
        return "{{config.email}}"

    out = _EMAIL_TOKEN_RE.sub(_repl_email, out)

    def _repl_ip(m: Any) -> str:
        orig = m.group(1)
        if orig in _SAFE_IPS:
            return orig
        _record("ipv4", orig, "{{config.host}}")
        return "{{config.host}}"

    out = _IPV4_TOKEN_RE.sub(_repl_ip, out)
    return out


def _sanitize_recursive(
    obj: Any,
    field_path: str,
    replacements: List[Dict[str, str]],
    skip_keys: Optional[Set[str]] = None,
) -> Any:
    skips = skip_keys or set()
    if isinstance(obj, str):
        return _sanitize_string_value(obj, field_path, replacements)
    if isinstance(obj, list):
        return [
            _sanitize_recursive(item, f"{field_path}[{idx}]", replacements, skips)
            for idx, item in enumerate(obj)
        ]
    if isinstance(obj, dict):
        result: Dict[str, Any] = {}
        for k, v in obj.items():
            key_str = str(k)
            if key_str in skips:
                result[key_str] = copy.deepcopy(v)
            else:
                next_path = f"{field_path}.{key_str}" if field_path else key_str
                result[key_str] = _sanitize_recursive(v, next_path, replacements, skips)
        return result
    return copy.deepcopy(obj)


def _collect_placeholders(obj: Any, cfg_keys: Set[str], cloud_keys: Set[str]) -> None:
    if isinstance(obj, str):
        for kind, name in _PLACEHOLDER_RE.findall(obj):
            if kind == "config":
                cfg_keys.add(name)
            elif kind == "cloud_var":
                cloud_keys.add(name)
    elif isinstance(obj, list):
        for item in obj:
            _collect_placeholders(item, cfg_keys, cloud_keys)
    elif isinstance(obj, dict):
        for val in obj.values():
            _collect_placeholders(val, cfg_keys, cloud_keys)


def sanitize_kb_content(
    layer: str,
    content: Dict[str, Any],
) -> Tuple[Dict[str, Any], List[Dict[str, str]]]:
    """按 L1~L4 层级对知识库资产内容做自动泛化脱敏，剥离路径/邮箱/IP/密钥/NodePTag。"""
    raw_copy = copy.deepcopy(content if isinstance(content, dict) else {})
    replacements: List[Dict[str, str]] = []
    # L4 报错正则特征保留原样，避免破坏匹配能力
    skip_keys = {"error_pattern"} if layer == "L4" else set()
    sanitized = _sanitize_recursive(raw_copy, "", replacements, skip_keys=skip_keys)

    if layer == "L2":
        for stale_key in ("pro_dir", "ProDir"):
            if stale_key in sanitized:
                sanitized.pop(stale_key, None)
                replacements.append({"field": stale_key, "rule": "pro_dir", "original": stale_key, "replaced": "(removed)"})

        ir = sanitized.get("flow_ir")
        if isinstance(ir, dict):
            ir.pop("pro_dir", None)
            ir.pop("ProDir", None)
            nodes = ir.get("nodes")
            if isinstance(nodes, list):
                for idx, n in enumerate(nodes):
                    if not isinstance(n, dict):
                        continue
                    if n.pop("original_tag", None) is not None:
                        replacements.append(
                            {"field": f"flow_ir.nodes[{idx}].original_tag", "rule": "node_ptag", "original": "NodeTag", "replaced": "(stripped)"}
                        )
                    params = n.get("params")
                    if isinstance(params, dict):
                        for ptag_key in ("node_ptag", "NodePTag", "ptag"):
                            if ptag_key in params:
                                params[ptag_key] = ""
                                replacements.append(
                                    {"field": f"flow_ir.nodes[{idx}].params.{ptag_key}", "rule": "node_ptag", "original": "PTag", "replaced": ""}
                                )

        cfg_keys: Set[str] = set()
        cloud_keys: Set[str] = set()
        _collect_placeholders(sanitized, cfg_keys, cloud_keys)
        existing_cfgs = sanitized.get("required_configs")
        merged_cfgs = list(existing_cfgs) if isinstance(existing_cfgs, list) else []
        for ck in sorted(cfg_keys):
            if ck not in merged_cfgs:
                merged_cfgs.append(ck)
        if merged_cfgs:
            sanitized["required_configs"] = merged_cfgs

        existing_cvars = sanitized.get("required_cloud_vars")
        merged_cvars = list(existing_cvars) if isinstance(existing_cvars, list) else []
        for cv in sorted(cloud_keys):
            if cv not in merged_cvars:
                merged_cvars.append(cv)
        if merged_cvars:
            sanitized["required_cloud_vars"] = merged_cvars

    elif layer == "L3":
        title = str(sanitized.get("window_title") or "")
        if title:
            generalized_title = re.sub(r"\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?", "*", title)
            generalized_title = re.sub(r"\d{8}", "*", generalized_title)
            if generalized_title != title:
                sanitized["window_title"] = generalized_title
                replacements.append(
                    {"field": "window_title", "rule": "date_wildcard", "original": title, "replaced": generalized_title}
                )

    elif layer == "L5":
        for stale_key in ("pro_dir", "ProDir"):
            sanitized.pop(stale_key, None)
        sample_ir = sanitized.get("sample_flow_ir")
        if isinstance(sample_ir, dict):
            sample_ir.pop("pro_dir", None)
            sample_ir.pop("ProDir", None)
            s_nodes = sample_ir.get("nodes")
            if isinstance(s_nodes, list):
                for idx, n in enumerate(s_nodes):
                    if not isinstance(n, dict):
                        continue
                    if n.pop("original_tag", None) is not None:
                        replacements.append(
                            {"field": f"sample_flow_ir.nodes[{idx}].original_tag", "rule": "node_ptag", "original": "NodeTag", "replaced": "(stripped)"}
                        )
                    params = n.get("params")
                    if isinstance(params, dict):
                        for ptag_key in ("node_ptag", "NodePTag", "ptag"):
                            if ptag_key in params:
                                params[ptag_key] = ""

    return sanitized, replacements


def evaluate_kb_quality_gate(
    layer: str,
    sanitized_content: Dict[str, Any],
    user_confirmed: bool = False,
) -> Dict[str, Any]:
    """知识库入库质量门禁：硬编码扫描 + 6 要素文档头/结构校验 + 用户显式确认。"""
    issues: List[str] = []
    warnings: List[Dict[str, Any]] = []
    header_info: Optional[Dict[str, Any]] = None

    scan_parts: List[Tuple[str, str]] = []
    if layer == "L1":
        code = str(sanitized_content.get("code") or "")
        filename = str(sanitized_content.get("filename") or "modules/asset.py")
        if not code.strip():
            issues.append("L1 Python 模块代码不能为空")
        else:
            header_info = parse_python_module_header(code)
            if header_info["missing_items"]:
                issues.append("缺少 6 要素中文文档头: " + "、".join(header_info["missing_items"]))
            if not header_info["has_start_task"]:
                issues.append("缺少标准入口函数 start_task(params)")
            scan_parts.append((filename, code))
    elif layer == "L2":
        ir = sanitized_content.get("flow_ir")
        nodes = ir.get("nodes") if isinstance(ir, dict) else None
        if not isinstance(nodes, list) or len(nodes) == 0:
            issues.append("L2 子流程模式至少需要包含 1 个有效 Flow IR 节点")
        else:
            scan_parts.append(("flow_ir", json.dumps(ir, ensure_ascii=False)))
    elif layer == "L3":
        has_sig = any(
            bool(sanitized_content.get(k))
            for k in ("process_name", "window_class", "window_title", "control_path")
        )
        if not has_sig:
            issues.append("L3 UIA 元素指纹至少需提供 process_name / window_class / control_path 之一")
        else:
            scan_parts.append(("ui_element", json.dumps(sanitized_content, ensure_ascii=False)))
    elif layer == "L4":
        pattern = str(sanitized_content.get("error_pattern") or sanitized_content.get("symptom") or "").strip()
        fix_sol = str(sanitized_content.get("fix_solution") or "").strip()
        if not pattern:
            issues.append("L4 排错经验必须填写报错特征 (error_pattern)")
        if not fix_sol:
            issues.append("L4 排错经验必须填写修复方案 (fix_solution)")
        patch = str(sanitized_content.get("code_patch") or "")
        if patch:
            scan_parts.append(("code_patch", patch))
    elif layer == "L5":
        has_identity = any(
            bool(str(sanitized_content.get(k) or "").strip())
            for k in ("component_name", "node_subtype", "ir_type")
        )
        has_spec = any(
            bool(str(sanitized_content.get(k) or "").strip())
            for k in ("return_spec", "binding_guide", "usage_scenarios")
        )
        if not has_identity:
            issues.append("L5 组件规格卡必须至少填写组件名称 / NodeSubType / ir_type 之一")
        if not has_spec:
            issues.append("L5 组件规格卡必须至少填写返回值说明 / 接收连线方式 / 使用场景之一")
        sample_ir = sanitized_content.get("sample_flow_ir")
        if isinstance(sample_ir, dict):
            scan_parts.append(("sample_flow_ir", json.dumps(sample_ir, ensure_ascii=False)))
    else:
        issues.append(f"未知知识库层级: {layer}")

    for loc, txt in scan_parts:
        # 剔除 {{config.*}} / {{cloud_var.*}} 占位符后再扫硬编码
        cleaned_txt = _PLACEHOLDER_RE.sub("PLACEHOLDER", txt)
        found = scan_hardcodes(cleaned_txt, location=loc)
        for w in found:
            warnings.append(w)
            if w.get("severity") == "error":
                issues.append(f"检测到高危硬编码 ({w.get('rule')}): {w.get('match')}")

    passed = len(issues) == 0
    target_status = "verified" if (passed and user_confirmed) else "draft"
    return {
        "passed": passed,
        "target_status": target_status,
        "issues": issues,
        "warnings": warnings,
        "header_info": header_info,
    }


def bump_kb_version(current_version: str) -> str:
    """递增语义版本号（如 1.0 -> 1.1）。"""
    clean = (current_version or "1.0").strip().lstrip("vV")
    parts = clean.split(".")
    if len(parts) >= 2:
        try:
            major = int(parts[0])
            minor = int(parts[1]) + 1
            return f"{major}.{minor}"
        except ValueError:
            pass
    return "1.1"


def diff_kb_versions(
    old_content: Dict[str, Any],
    new_content: Dict[str, Any],
    layer: str,
    from_label: str = "old",
    to_label: str = "new",
) -> str:
    """生成两个版本知识库资产之间的 Unified Diff 文本。"""
    if layer == "L1":
        old_text = str((old_content or {}).get("code") or "")
        new_text = str((new_content or {}).get("code") or "")
    else:
        old_text = json.dumps(old_content or {}, ensure_ascii=False, indent=2, sort_keys=True)
        new_text = json.dumps(new_content or {}, ensure_ascii=False, indent=2, sort_keys=True)

    diff_lines = list(
        difflib.unified_diff(
            old_text.splitlines(),
            new_text.splitlines(),
            fromfile=f"v{from_label}",
            tofile=f"v{to_label}",
            lineterm="",
        )
    )
    return "\n".join(diff_lines) if diff_lines else "(两个版本内容完全一致，无差异)"


def _tokenize_search_text(text: str) -> Set[str]:
    low = (text or "").lower()
    tokens: Set[str] = set()
    for word in re.findall(r"[a-z0-9_.-]{2,}", low):
        tokens.add(word)
        for seg in re.split(r"[_.-]", word):
            if len(seg) >= 2:
                tokens.add(seg)
    for cjk_run in re.findall(r"[\u4e00-\u9fff]+", low):
        for ch in cjk_run:
            tokens.add(ch)
        for i in range(len(cjk_run) - 1):
            tokens.add(cjk_run[i : i + 2])
    return tokens


def search_kb_assets(
    assets: List[Dict[str, Any]],
    query: str = "",
    layers: Optional[List[str]] = None,
    status_filter: Optional[str] = "verified",
    top_k: int = 10,
) -> List[Dict[str, Any]]:
    """纯标准库混合检索：关键词重合度 + 标签命中 + L4 报错正则精确匹配 + 热度加权。"""
    allowed_layers = set(layers) if layers else None
    q_clean = (query or "").strip()
    q_tokens = _tokenize_search_text(q_clean)

    candidates: List[Dict[str, Any]] = []
    for raw in assets:
        layer = str(raw.get("layer") or "")
        status = str(raw.get("status") or "draft")
        if allowed_layers is not None and layer not in allowed_layers:
            continue
        if status_filter and status != status_filter:
            continue
        candidates.append(raw)

    if not q_clean:
        candidates.sort(
            key=lambda a: (
                1 if a.get("status") == "verified" else 0,
                int(a.get("use_count") or 0),
                str(a.get("updated_at") or ""),
            ),
            reverse=True,
        )
        return candidates[:top_k]

    scored: List[Tuple[float, Dict[str, Any]]] = []
    for asset in candidates:
        name = str(asset.get("name") or "")
        summary = str(asset.get("summary") or "")
        tags = asset.get("tags") if isinstance(asset.get("tags"), list) else []
        content = asset.get("content") if isinstance(asset.get("content"), dict) else {}

        tags_str = " ".join(str(t) for t in tags)
        body_pieces: List[str] = [name, summary, tags_str]
        for k in (
            "filename",
            "docstring",
            "process_name",
            "window_class",
            "window_title",
            "error_pattern",
            "symptom",
            "root_cause",
            "fix_solution",
            "ir_type",
            "node_subtype",
            "component_name",
            "return_spec",
            "binding_guide",
            "usage_scenarios",
            "caveats",
            "output_var_example",
        ):
            val = content.get(k)
            if val:
                body_pieces.append(str(val))
        if isinstance(content.get("flow_ir"), dict):
            ir_nodes = content["flow_ir"].get("nodes") or []
            for n in ir_nodes[:20]:
                if isinstance(n, dict):
                    body_pieces.append(f"{n.get('type', '')} {n.get('title', '')} {n.get('note', '')}")

        full_text = " ".join(body_pieces)
        title_tokens = _tokenize_search_text(f"{name} {tags_str}")
        doc_tokens = _tokenize_search_text(full_text)

        score = 0.0
        reasons: List[str] = []

        if q_clean.lower() in full_text.lower():
            score += 6.0
            reasons.append("关键词直击")

        if q_tokens:
            overlap = len(q_tokens & doc_tokens)
            title_overlap = len(q_tokens & title_tokens)
            if overlap > 0:
                score += (overlap / float(max(1, len(q_tokens)))) * 8.0 + min(4.0, overlap * 0.4)
            if title_overlap > 0:
                score += title_overlap * 2.2
                reasons.append("名称/标签匹配")

        # L4 报错正则精确命中检测
        if asset.get("layer") == "L4":
            pattern = str(content.get("error_pattern") or "").strip()
            if pattern:
                try:
                    if re.search(pattern, q_clean, re.IGNORECASE):
                        score += 15.0
                        reasons.append("命中历史报错特征")
                except re.error:
                    if pattern.lower() in q_clean.lower():
                        score += 12.0
                        reasons.append("命中历史报错特征")

        # L5 组件标识精确命中加权
        if asset.get("layer") == "L5":
            q_low = q_clean.lower()
            comp_keys = [
                str(content.get("node_subtype") or "").strip(),
                str(content.get("component_name") or "").strip(),
            ]
            ir_type_val = str(content.get("ir_type") or "").strip()
            if ir_type_val and ir_type_val.lower() != "unknown":
                comp_keys.append(ir_type_val)
            if any(ck and ck.lower() in q_low for ck in comp_keys):
                score += 10.0
                if "命中组件契约" not in reasons:
                    reasons.append("命中组件契约")

        if score <= 0.0:
            continue

        use_cnt = int(asset.get("use_count") or 0)
        score += min(3.0, math.log1p(max(0, use_cnt)))
        if asset.get("status") == "verified":
            score += 1.5

        enriched = dict(asset)
        enriched["_score"] = round(score, 3)
        enriched["_match_reason"] = " / ".join(reasons) if reasons else "语义词元关联"
        scored.append((score, enriched))

    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [pair[1] for pair in scored[:top_k]]


def format_kb_rag_context(
    stage: str,
    matches: List[Dict[str, Any]],
    max_chars: int = 3200,
) -> str:
    """将命中的 verified 知识库资产格式化为注入 Prompt 的紧凑上下文。"""
    if not matches:
        return ""

    blocks: List[str] = []
    total_len = 0
    for asset in matches:
        layer = str(asset.get("layer") or "")
        name = str(asset.get("name") or "")
        ver = str(asset.get("current_version") or "1.0")
        summary = str(asset.get("summary") or "")
        content = asset.get("content") if isinstance(asset.get("content"), dict) else {}

        lines = [f"- [{layer}] {name} (v{ver})：{summary}"]
        if layer == "L1":
            fname = str(content.get("filename") or "")
            doc = str(content.get("docstring") or "")[:280].replace("\n", " ")
            lines.append(f"  模块路径: {fname} | 规范摘要: {doc}")
        elif layer == "L2":
            ir = content.get("flow_ir") if isinstance(content.get("flow_ir"), dict) else {}
            node_titles = [
                f"{n.get('type')}:{n.get('title')}"
                for n in (ir.get("nodes") or [])[:8]
                if isinstance(n, dict)
            ]
            req_cfgs = content.get("required_configs") or []
            lines.append(f"  节点骨架: {' -> '.join(node_titles)}")
            if req_cfgs:
                lines.append(f"  所需配置占位: {', '.join(str(x) for x in req_cfgs[:8])}")
        elif layer == "L3":
            lines.append(
                f"  进程: {content.get('process_name', '')} | 类名: {content.get('window_class', '')} | 标题模板: {content.get('window_title', '')}"
            )
        elif layer == "L4":
            lines.append(f"  报错特征: {content.get('error_pattern', '')}")
            lines.append(f"  根因: {content.get('root_cause', '')}")
            lines.append(f"  修复方案: {content.get('fix_solution', '')}")
        elif layer == "L5":
            comp_name = str(content.get("component_name") or name)
            ir_type_str = str(content.get("ir_type") or "")
            subtype_str = str(content.get("node_subtype") or "")
            ret_spec = str(content.get("return_spec") or "")
            bind_guide = str(content.get("binding_guide") or "")
            scenarios = str(content.get("usage_scenarios") or "")
            caveats = str(content.get("caveats") or "")
            lines.append(f"  组件标识: {comp_name} | ir_type={ir_type_str} | NodeSubType={subtype_str}")
            if ret_spec:
                lines.append(f"  返回值契约: {ret_spec}")
            if bind_guide:
                lines.append(f"  接收与连线: {bind_guide}")
            if scenarios:
                lines.append(f"  使用场景: {scenarios}")
            if caveats:
                lines.append(f"  注意事项: {caveats}")

        entry = "\n".join(lines)
        if total_len + len(entry) > max_chars and blocks:
            break
        blocks.append(entry)
        total_len += len(entry) + 1

    header = f"（当前阶段 `{stage}` 自动检索到以下 {len(blocks)} 条已验证资产供优先复用）\n"
    return header + "\n".join(blocks)


def extract_legacy_project_candidates(
    flow_copies: Optional[List[Dict[str, Any]]] = None,
    py_modules: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """从成熟旧项目的 flow_copy JSON 与 modules/*.py 批量抽取 L1 / L2 / L3 知识库候选资产。"""
    candidates: List[Dict[str, Any]] = []

    # 1. 抽取 L1 Python 模块
    for mod in py_modules or []:
        if not isinstance(mod, dict):
            continue
        filename = str(mod.get("filename") or "modules/legacy_mod.py").strip()
        code = str(mod.get("code") or "")
        if not code.strip():
            continue
        header = parse_python_module_header(code)
        raw_content = {
            "filename": filename,
            "code": code,
            "docstring": header.get("docstring") or "",
        }
        sanitized, replacements = sanitize_kb_content("L1", raw_content)
        gate = evaluate_kb_quality_gate("L1", sanitized, user_confirmed=False)
        candidates.append(
            {
                "layer": "L1",
                "name": filename,
                "summary": str(mod.get("summary") or header.get("summary") or filename)[:200],
                "tags": ["L1", "导入旧项目", filename.split("/")[-1].replace(".py", "")],
                "content": sanitized,
                "sanitized_replacements": replacements,
                "quality_gate": gate,
            }
        )

    # 2. 抽取 L2 子流程模式 & L3 UIA 元素指纹
    for fc_idx, fc_entry in enumerate(flow_copies or [], start=1):
        if not isinstance(fc_entry, dict):
            continue
        raw_fc = fc_entry.get("flow_copy") if "flow_copy" in fc_entry else fc_entry
        if not isinstance(raw_fc, dict) or "data" not in raw_fc:
            continue
        try:
            decomp = decompile_flow_copy(raw_fc)
        except Exception:
            continue
        subflow_ir = decomp.get("subflow") or {}
        pat_name = str(fc_entry.get("name") or subflow_ir.get("name") or f"历史子流程模式_{fc_idx}").strip()
        raw_l2 = {"flow_ir": subflow_ir}
        sanitized_l2, repl_l2 = sanitize_kb_content("L2", raw_l2)
        gate_l2 = evaluate_kb_quality_gate("L2", sanitized_l2, user_confirmed=False)
        candidates.append(
            {
                "layer": "L2",
                "name": pat_name,
                "summary": f"从旧项目反编译提取（{len(subflow_ir.get('nodes') or [])} 节点，硬编码告警 {len(decomp.get('hardcode_warnings') or [])} 条）",
                "tags": ["L2", "旧项目子流程"],
                "content": sanitized_l2,
                "sanitized_replacements": repl_l2,
                "quality_gate": gate_l2,
            }
        )

        # 从反编译节点提取 L3 UIA 指纹
        for n in subflow_ir.get("nodes") or []:
            if not isinstance(n, dict):
                continue
            params = n.get("params") if isinstance(n.get("params"), dict) else {}
            if n.get("type") in ("uia_click", "uia_gettext") or params.get("control_path") or params.get("window_title"):
                el_name = str(n.get("title") or n.get("id") or "UIA元素").strip()
                raw_l3 = {
                    "process_name": str(params.get("process_name") or ""),
                    "window_class": str(params.get("window_class") or ""),
                    "window_title": str(params.get("window_title") or ""),
                    "control_path": params.get("control_path") or [],
                    "node_type": n.get("type"),
                }
                sanitized_l3, repl_l3 = sanitize_kb_content("L3", raw_l3)
                gate_l3 = evaluate_kb_quality_gate("L3", sanitized_l3, user_confirmed=False)
                candidates.append(
                    {
                        "layer": "L3",
                        "name": f"{pat_name}::{el_name}",
                        "summary": f"从旧项目 UIA 节点提取（{raw_l3['window_title'] or raw_l3['process_name'] or el_name}）",
                        "tags": ["L3", "UIA指纹"],
                        "content": sanitized_l3,
                        "sanitized_replacements": repl_l3,
                        "quality_gate": gate_l3,
                    }
                )

    return candidates


def _decode_raw_prop_group(group: Any) -> Dict[str, Any]:
    """解码 EP_CONTROL / EP_INPUT 中的包装字段，便于组件规格卡展示输入属性。"""
    out: Dict[str, Any] = {}
    if not isinstance(group, dict):
        return out
    for key, val in group.items():
        if val is None or val == "":
            continue
        k_str = str(key)
        if isinstance(val, str):
            stripped = val.strip()
            if stripped.startswith("["):
                items = unwrap_triple_nested(stripped)
                if items:
                    out[k_str] = items
                    continue
            if stripped.startswith("{") and '"format"' in stripped:
                cond = unwrap_condition_pair(stripped)
                if cond.get("value"):
                    out[k_str] = cond.get("value")
                    continue
        decoded = unwrap_val(val)
        if isinstance(decoded, str) and decoded.strip():
            out[k_str] = decoded.strip()
    return out


def extract_component_spec_from_flow_copy(flow_copy: Dict[str, Any]) -> Dict[str, Any]:
    """解析艺赛旗 flow_copy JSON，自动抽取出组件类型、返回值引脚/示例变量、输入参数与推荐 L5 规格卡。"""
    if not isinstance(flow_copy, dict):
        raise ValueError("flow_copy 必须为 JSON 对象")

    data = flow_copy.get("data") if isinstance(flow_copy.get("data"), dict) else flow_copy
    raw_nodes = data.get("NodeList") if isinstance(data.get("NodeList"), list) else []
    if not raw_nodes:
        raise ValueError("flow_copy 中未找到任何组件节点 (NodeList 为空)")

    normalized_fc = flow_copy if "data" in flow_copy else {"data": data}
    decomp = decompile_flow_copy(normalized_fc)
    subflow_ir = decomp.get("subflow") if isinstance(decomp.get("subflow"), dict) else {}
    ir_nodes = [
        n
        for n in (subflow_ir.get("nodes") if isinstance(subflow_ir.get("nodes"), list) else [])
        if isinstance(n, dict) and str(n.get("type") or "").strip().lower() != "start"
    ]
    ir_edges = subflow_ir.get("edges") if isinstance(subflow_ir.get("edges"), list) else []
    ext_edges = (
        subflow_ir.get("external_edges")
        if isinstance(subflow_ir.get("external_edges"), list)
        else (decomp.get("external_edges") if isinstance(decomp.get("external_edges"), list) else [])
    )
    all_edges = list(ir_edges) + list(ext_edges)

    sanitized_ir, _ = sanitize_kb_content("L2", {"flow_ir": subflow_ir})
    clean_ir = sanitized_ir.get("flow_ir") if isinstance(sanitized_ir.get("flow_ir"), dict) else subflow_ir
    clean_nodes = [
        n
        for n in (clean_ir.get("nodes") if isinstance(clean_ir.get("nodes"), list) else [])
        if isinstance(n, dict) and str(n.get("type") or "").strip().lower() != "start"
    ]

    ir_by_tag = {str(n.get("original_tag") or ""): n for n in ir_nodes if n.get("original_tag")}
    ir_by_id = {str(n.get("id") or ""): n for n in ir_nodes if n.get("id")}
    clean_by_id = {str(n.get("id") or ""): n for n in clean_nodes if n.get("id")}

    components: List[Dict[str, Any]] = []
    for idx, raw_node in enumerate(raw_nodes):
        if not isinstance(raw_node, dict):
            continue
        node_ui = raw_node.get("NodeUI") if isinstance(raw_node.get("NodeUI"), dict) else {}
        panel_data = raw_node.get("NodePanelData") if isinstance(raw_node.get("NodePanelData"), dict) else {}
        node_prop = raw_node.get("NodeProperty") if isinstance(raw_node.get("NodeProperty"), dict) else {}

        raw_tag = str(node_ui.get("NodeTag") or "")
        fallback_ir_id = f"n{idx + 1}"
        ir_node = ir_by_tag.get(raw_tag) or ir_by_id.get(fallback_ir_id) or (ir_nodes[idx] if idx < len(ir_nodes) else {})
        ir_id = str(ir_node.get("id") or fallback_ir_id)
        clean_node = clean_by_id.get(ir_id) or (clean_nodes[idx] if idx < len(clean_nodes) else ir_node)
        node_subtype = str(node_ui.get("NodeSubType") or "")
        title = str(node_ui.get("NodeTitle") or ir_node.get("title") or node_subtype or f"组件{idx + 1}")
        ir_type = str(SUBTYPE_TO_IR_TYPE.get(node_subtype) or ir_node.get("type") or "unknown")
        note = str(ir_node.get("note") or "")

        ret_pins: List[str] = []
        for rp in panel_data.get("RetPins") or []:
            if isinstance(rp, dict) and rp.get("Pin_EnumID"):
                pid = str(rp["Pin_EnumID"])
                if pid not in ret_pins:
                    ret_pins.append(pid)
        ep_ret = node_prop.get("EP_RET") if isinstance(node_prop.get("EP_RET"), dict) else {}
        for rk in ep_ret.keys():
            rk_str = str(rk)
            if rk_str not in ret_pins:
                ret_pins.append(rk_str)

        output_var_example = unwrap_val(ep_ret.get("EPin_Ret1"))
        if not output_var_example and isinstance(ir_node.get("params"), dict):
            output_var_example = str(ir_node["params"].get("output_var") or "")
        if not output_var_example:
            for rv in ep_ret.values():
                decoded_rv = unwrap_val(rv)
                if decoded_rv and decoded_rv.strip():
                    output_var_example = decoded_rv.strip()
                    break
        output_var_example = output_var_example.strip()

        ep_ctrl = node_prop.get("EP_CONTROL") if isinstance(node_prop.get("EP_CONTROL"), dict) else {}
        ep_input = node_prop.get("EP_INPUT") if isinstance(node_prop.get("EP_INPUT"), dict) else {}
        input_params: Dict[str, Any] = {}
        input_params.update(_decode_raw_prop_group(ep_ctrl))
        input_params.update(_decode_raw_prop_group(ep_input))
        if isinstance(clean_node.get("params"), dict):
            for pk, pv in clean_node["params"].items():
                if pk not in ("output_var", "raw_subtype", "node_ptag", "raw_inputs") and pv not in ("", None, [], {}):
                    input_params[str(pk)] = pv

        data_edges: List[Dict[str, str]] = []
        for edge in all_edges:
            if not isinstance(edge, dict):
                continue
            if edge.get("kind") != "data":
                continue
            src = str(edge.get("source") or "")
            dst = str(edge.get("target") or "")
            if src == ir_id or dst == ir_id:
                data_edges.append(
                    {
                        "source": src,
                        "source_pin": str(edge.get("source_pin") or ""),
                        "target": dst,
                        "target_pin": str(edge.get("target_pin") or ""),
                    }
                )

        suggested_tags: List[str] = []
        for candidate_tag in (title, ir_type if ir_type != "unknown" else "", node_subtype, "组件契约"):
            ct = candidate_tag.strip()
            if ct and ct not in suggested_tags:
                suggested_tags.append(ct)

        bind_parts: List[str] = []
        if ret_pins:
            primary_ret = ret_pins[0]
            if output_var_example:
                bind_parts.append(
                    f"可通过 params.output_var='{output_var_example}' 写入 {primary_ret}，或在画布使用 kind='data' 蓝线从 {primary_ret} 连往下游输入引脚。"
                )
            else:
                bind_parts.append(
                    f"可通过 params.output_var 写入 {primary_ret}，或在画布使用 kind='data' 蓝线从 {primary_ret} 连往下游输入引脚。"
                )
        if data_edges:
            bind_parts.append(f"样本中包含 {len(data_edges)} 条数据连线参考。")
        if not bind_parts:
            bind_parts.append("无返回值引脚，按流程线 EPin_Flow_In -> EPin_Flow_Out 串联执行。")

        sample_flow_ir = {
            "nodes": [clean_node] if isinstance(clean_node, dict) else [],
            "edges": [e for e in ir_edges if e.get("source") == ir_id or e.get("target") == ir_id],
        }

        components.append(
            {
                "title": title,
                "node_subtype": node_subtype,
                "ir_type": ir_type,
                "note": note,
                "ret_pins": ret_pins,
                "output_var_example": output_var_example,
                "input_params": input_params,
                "data_edges": data_edges,
                "suggested_name": f"{title}({ir_type if ir_type != 'unknown' else node_subtype})组件契约",
                "suggested_tags": suggested_tags,
                "suggested_binding_guide": " ".join(bind_parts),
                "sample_flow_ir": sample_flow_ir,
            }
        )

    return {
        "components": components,
        "primary": components[0] if components else None,
        "node_count": len(components),
    }


BUILTIN_L5_SEED_COMPONENTS: List[Dict[str, Any]] = [
    {
        "id": "kb_seed_l5_get_screen_lock",
        "layer": "L5",
        "name": "是否锁屏(get_screen_lock)组件契约",
        "summary": "返回值: 整数 1(已锁屏) 或 0(未锁屏)，非布尔值 | 绑定: output_var / EPin_Ret1",
        "tags": ["是否锁屏", "get_screen_lock", "EnumWidget_Program_GetScreenLock", "锁屏", "内置契约"],
        "content": {
            "component_name": "是否锁屏",
            "ir_type": "get_screen_lock",
            "node_subtype": "EnumWidget_Program_GetScreenLock",
            "ret_pins": ["EPin_Ret1"],
            "return_spec": "运行后返回整数 1（计算机处于锁屏状态）或 0（未锁屏状态），不是 Python True/False！",
            "binding_guide": "必须配置 params.output_var（如 is_screen_locked，写入 EP_RET.EPin_Ret1）或从 EPin_Ret1 连 data 蓝线至下游 IF 分支；下游判断条件应写 int(is_screen_locked) == 1 或 is_screen_locked == 1。",
            "usage_scenarios": "无人值守机器人启动初始化或操作桌面 UI 前，检测当前 Windows 会话是否锁屏并触发自动解锁或告警。",
            "caveats": "严禁直接按 True/False 判断返回值；若需无人值守解锁，须在 00_初始化与环境校验 中联动云端变量与解锁屏组件。",
        },
    },
    {
        "id": "kb_seed_l5_cloud_get_var",
        "layer": "L5",
        "name": "获取云端变量(cloud_get_var)组件契约",
        "summary": "读取艺赛旗云端控制台资产变量/凭据 | 绑定: params.var_name + output_var / EPin_Ret1",
        "tags": ["获取变量", "cloud_get_var", "EnumWidget_Cloud_GetVar", "云端变量", "凭据", "内置契约"],
        "content": {
            "component_name": "获取云端变量",
            "ir_type": "cloud_get_var",
            "node_subtype": "EnumWidget_Cloud_GetVar",
            "ret_pins": ["EPin_Ret1"],
            "return_spec": "返回云端控制台对应变量名的值（多为字符串或 JSON 文本），通过 EPin_Ret1 输出。",
            "binding_guide": "填写 params.var_name 指定控制台资产变量名，并用 params.output_var 接收返回值或通过 data 蓝线从 EPin_Ret1 传入下游组件。",
            "usage_scenarios": "获取桌面解锁密码、邮箱/ERP/网站账号密码、API Secret 等敏感资产，杜绝代码或配置文件明文硬编码。",
            "caveats": "严禁在 modules/*.py、config.ini 或 Flow IR 中写死任何密码/Token。",
        },
    },
    {
        "id": "kb_seed_l5_if",
        "layer": "L5",
        "name": "IF条件分支(if)组件契约",
        "summary": "条件表达式分流（为真/为假双分支） | 引脚: EPin_Sub_Out|1(真) / EPin_Sub_Out|2(假)",
        "tags": ["IF分支", "if", "EnumWidget_Flow_If", "条件判断", "内置契约"],
        "content": {
            "component_name": "IF分支",
            "ir_type": "if",
            "node_subtype": "EnumWidget_Flow_If",
            "ret_pins": [],
            "return_spec": "无返回值引脚；按 params.condition（或经 EPin_Par|1 传入的比较条件）真假路由至真分支或假分支。",
            "binding_guide": "Flow IR 中设置 params.mode=1 与 params.condition（如 self.init_result.get('status') 或 int(is_screen_locked) == 1），真分支连线 source_pin='true'，假分支连线 source_pin='false'。",
            "usage_scenarios": "校验 Python 模块执行 status、判断锁屏状态 1/0、判断异常开关或业务前置校验是否通过。",
            "caveats": "严禁混淆真假分支连线；对接 get_screen_lock 返回值时避免写 == True。",
        },
    },
    {
        "id": "kb_seed_l5_unlock_screen",
        "layer": "L5",
        "name": "解锁屏幕(unlock_screen)组件契约",
        "summary": "无人值守自动解锁 Windows 锁屏 | 入参: 用户名与来自云端变量的密码",
        "tags": ["解锁屏", "unlock_screen", "锁屏解锁", "无人值守", "内置契约"],
        "content": {
            "component_name": "解锁屏",
            "ir_type": "unlock_screen",
            "node_subtype": "EnumWidget_Program_UnlockScreen",
            "ret_pins": [],
            "return_spec": "执行桌面会话解锁动作，按流程线 EPin_Flow_Out 继续流转。",
            "binding_guide": "前置先执行 get_screen_lock（output_var='is_screen_locked'）与 IF(int(is_screen_locked)==1)，再经 cloud_get_var 获取凭据后传入本组件。",
            "usage_scenarios": "定时任务凌晨无人值守运行时，在进入 UI 点击前确保桌面处于可交互状态。",
            "caveats": "凭据严禁硬编码，必须来自 cloud_get_var；非锁屏状态(0)应直接跳过以节省耗时。",
        },
    },
    {
        "id": "kb_seed_l5_uia_gettext",
        "layer": "L5",
        "name": "UIA获取文本(uia_gettext)组件契约",
        "summary": "按 UIA 元素路径读取客户端/网页文本 | 绑定: output_var / EPin_Ret1",
        "tags": ["UIA取文本", "uia_gettext", "EnumWidget_UIA_GetText", "界面拾取", "内置契约"],
        "content": {
            "component_name": "UIA取文本",
            "ir_type": "uia_gettext",
            "node_subtype": "EnumWidget_UIA_GetText",
            "ret_pins": ["EPin_Ret1"],
            "return_spec": "返回目标控件显示的文本字符串，可能包含前后空格或换行。",
            "binding_guide": "优先绑定右侧「元素库」已拾取控件（或置 needs_pickup=True 待现场拾取），并用 params.output_var 或 EPin_Ret1 data 连线接收文本。",
            "usage_scenarios": "读取客户端状态栏回执、弹窗提示文字、单据编号或网页表格单元格文本。",
            "caveats": "读取后建议在下游 modules/*.py 中做 strip() 与正则提取；严禁凭空编造 WindowClass/AutomationId。",
        },
    },
]


def seed_builtin_l5_kb_assets(conn: Any) -> int:
    """幂等写入内置高置信度 L5 艺赛旗组件契约卡（不覆盖用户已有同 ID 或同名资产）。"""
    cur = conn.cursor()
    inserted = 0
    for item in BUILTIN_L5_SEED_COMPONENTS:
        aid = str(item["id"])
        name = str(item["name"])
        exists = cur.execute(
            "SELECT id FROM rpa_kb_assets WHERE id = ? OR (layer = 'L5' AND name = ?) LIMIT 1",
            (aid, name),
        ).fetchone()
        if exists:
            continue
        content_json = json.dumps(item["content"], ensure_ascii=False)
        tags_json = json.dumps(item["tags"], ensure_ascii=False)
        cur.execute(
            """
            INSERT INTO rpa_kb_assets (
                id, layer, name, summary, tags_json, content_json,
                status, use_count, current_version, owner_user_id
            )
            VALUES (?, 'L5', ?, ?, ?, ?, 'verified', 0, '1.0', 'system')
            """,
            (aid, name, item["summary"], tags_json, content_json),
        )
        cur.execute(
            """
            INSERT INTO rpa_kb_versions (
                id, asset_id, version, changelog, content_json, author_user_id
            )
            VALUES (?, ?, '1.0', '系统内置预置常见艺赛旗组件契约', ?, 'system')
            """,
            (f"ver_{aid}_1_0", aid, content_json),
        )
        inserted += 1
    return inserted
