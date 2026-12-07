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

from app.rpa.flow_decompiler import (
    decompile_flow_copy,
    scan_hardcodes,
)

VALID_KB_LAYERS: Tuple[str, ...] = ("L1", "L2", "L3", "L4")
VALID_KB_STATUSES: Tuple[str, ...] = ("draft", "verified")

STAGE_KB_LAYERS: Dict[str, List[str]] = {
    "requirements": ["L2", "L4"],
    "planning": ["L1", "L2"],
    "development": ["L1", "L2", "L3"],
    "debugging": ["L4", "L1"],
    "delivery": ["L4"],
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
        for k in ("filename", "docstring", "process_name", "window_class", "window_title", "error_pattern", "symptom", "root_cause", "fix_solution"):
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
    max_chars: int = 2400,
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
