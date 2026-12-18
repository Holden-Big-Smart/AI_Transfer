# -*- coding: utf-8 -*-
"""故障局部切片器：按报错节点抽取上游 2 跳 + 下游 1 跳子图与关联模块/配置，控制诊断包在 1000~2000 Token。

严格兼容 Python 3.8（纯标准库）。
"""

from collections import deque
import json
import re
from typing import Any, Dict, List, Optional, Set, Tuple

_IMPORT_MOD_RE = re.compile(r"import_module\(\s*['\"]([A-Za-z0-9_.]+)['\"]\s*\)")
_FROM_MOD_RE = re.compile(r"from\s+(modules\.[A-Za-z0-9_]+)\s+import")
_TB_MODULE_DOT_RE = re.compile(r"modules\.([A-Za-z0-9_]+)")
_TB_MODULE_PATH_RE = re.compile(r"modules[/\\]([A-Za-z0-9_]+)\.py")
_SELF_VAR_RE = re.compile(r"\bself\.([A-Za-z_][A-Za-z0-9_]*)\b")


def estimate_tokens(text: str) -> int:
    """估算中英代码混合文本 Token 数（约 3 字符 ≈ 1 Token）。"""
    if not text:
        return 0
    return max(1, (len(text) + 2) // 3)


def _trim_traceback(traceback_text: str, max_chars: int = 1200) -> str:
    text = (traceback_text or "").strip()
    if len(text) <= max_chars:
        return text
    head = max_chars // 3
    tail = max_chars - head - 30
    return f"{text[:head]}\n... [已折叠中间堆栈] ...\n{text[-tail:]}"


def _extract_module_names_from_node(node: Dict[str, Any]) -> Set[str]:
    names: Set[str] = set()
    params = node.get("params") if isinstance(node.get("params"), dict) else {}
    mod_name = str(params.get("module_name") or "").strip()
    if mod_name:
        short = mod_name.split(".", 1)[1] if mod_name.startswith("modules.") else mod_name
        short = short[:-3] if short.endswith(".py") else short
        names.add(short)
    code = str(params.get("code") or "")
    for m in _IMPORT_MOD_RE.finditer(code):
        mod = m.group(1)
        names.add(mod.split(".", 1)[1] if mod.startswith("modules.") else mod)
    for m in _FROM_MOD_RE.finditer(code):
        mod = m.group(1)
        names.add(mod.split(".", 1)[1] if mod.startswith("modules.") else mod)
    return names


def _extract_referenced_tokens(nodes: List[Dict[str, Any]]) -> Tuple[Set[str], Set[str]]:
    """收集切片节点中引用到的配置键名/云端变量名 与 self.* 变量名。"""
    text_blobs: List[str] = []
    self_vars: Set[str] = set()
    for n in nodes:
        params = n.get("params") if isinstance(n.get("params"), dict) else {}
        text_blobs.append(json.dumps(params, ensure_ascii=False))
        code = str(params.get("code") or "")
        for m in _SELF_VAR_RE.finditer(code):
            self_vars.add(m.group(1))
        var_name = str(params.get("var_name") or "").strip().strip("'\"")
        if var_name:
            text_blobs.append(var_name)
    return set(text_blobs), self_vars


def slice_debug_context(
    flow_ir: Dict[str, Any],
    error_node_id: str,
    error_traceback: str = "",
    python_modules: Optional[List[Dict[str, Any]]] = None,
    configs: Optional[List[Dict[str, Any]]] = None,
    upstream_hops: int = 2,
    downstream_hops: int = 1,
    max_tokens_budget: int = 2000,
    error_node_title: str = "",
    allow_fallback: bool = False,
) -> Dict[str, Any]:
    """切取报错节点上游 2 跳 + 下游 1 跳子图与关联代码/配置，组装精准排错包。"""
    subflow = flow_ir.get("subflow") if isinstance(flow_ir.get("subflow"), dict) else flow_ir
    nodes = subflow.get("nodes") if isinstance(subflow.get("nodes"), list) else []
    edges = subflow.get("edges") if isinstance(subflow.get("edges"), list) else []

    node_by_id: Dict[str, Dict[str, Any]] = {}
    tag_to_id: Dict[str, str] = {}
    title_to_id: Dict[str, str] = {}
    for n in nodes:
        if not isinstance(n, dict):
            continue
        nid = str(n.get("id") or "")
        if not nid:
            continue
        node_by_id[nid] = n
        orig_tag = str(n.get("original_tag") or "")
        if orig_tag:
            tag_to_id[orig_tag] = nid
        ntitle = str(n.get("title") or "").strip().lower()
        if ntitle and ntitle not in title_to_id:
            title_to_id[ntitle] = nid

    tb_mod_names: Set[str] = set()
    for m in _TB_MODULE_DOT_RE.finditer(error_traceback or ""):
        tb_mod_names.add(m.group(1))
    for m in _TB_MODULE_PATH_RE.finditer(error_traceback or ""):
        tb_mod_names.add(m.group(1))

    target_id = str(error_node_id or "").strip()
    if target_id not in node_by_id and target_id in tag_to_id:
        target_id = tag_to_id[target_id]
    if target_id not in node_by_id and error_node_title:
        clean_title = str(error_node_title).strip().lower()
        if clean_title in title_to_id:
            target_id = title_to_id[clean_title]
    if target_id not in node_by_id and tb_mod_names:
        for n in nodes:
            if not isinstance(n, dict):
                continue
            nid = str(n.get("id") or "")
            if not nid:
                continue
            if _extract_module_names_from_node(n) & tb_mod_names:
                target_id = nid
                break

    fallback_used = False
    fallback_reason = ""
    if target_id not in node_by_id:
        if not allow_fallback:
            raise ValueError(f"未在流程 IR 中找到报错节点: {error_node_id}")
        fallback_used = True
        fallback_reason = f"未在 IR 中直接匹配节点 {error_node_id or '(空)'}，已回退为当前子流程上下文切片"
        target_id = ""

    if not fallback_used:
        # 构建正反邻接表
        in_adj: Dict[str, List[str]] = {nid: [] for nid in node_by_id}
        out_adj: Dict[str, List[str]] = {nid: [] for nid in node_by_id}
        for e in edges:
            if not isinstance(e, dict):
                continue
            src = str(e.get("source") or "")
            dst = str(e.get("target") or "")
            if src in node_by_id and dst in node_by_id:
                out_adj[src].append(dst)
                in_adj[dst].append(src)

        hop_map: Dict[str, int] = {target_id: 0}

        # 上游 BFS（负跳数）
        q_up: deque = deque([(target_id, 0)])
        while q_up:
            curr, dist = q_up.popleft()
            if dist >= upstream_hops:
                continue
            for prev_id in in_adj.get(curr, []):
                if prev_id not in hop_map:
                    hop_map[prev_id] = -(dist + 1)
                    q_up.append((prev_id, dist + 1))

        # 下游 BFS（正跳数）
        q_down: deque = deque([(target_id, 0)])
        while q_down:
            curr, dist = q_down.popleft()
            if dist >= downstream_hops:
                continue
            for next_id in out_adj.get(curr, []):
                if next_id not in hop_map:
                    hop_map[next_id] = dist + 1
                    q_down.append((next_id, dist + 1))

        sliced_ids = set(hop_map.keys())
        sliced_nodes: List[Dict[str, Any]] = []
        for n in nodes:
            if not isinstance(n, dict):
                continue
            nid = str(n.get("id") or "")
            if nid in sliced_ids:
                sliced_nodes.append(
                    {
                        "id": nid,
                        "original_tag": n.get("original_tag"),
                        "type": n.get("type"),
                        "title": n.get("title"),
                        "note": n.get("note", ""),
                        "params": n.get("params") or {},
                        "hop_distance": hop_map[nid],
                        "is_error_node": nid == target_id,
                    }
                )
        sliced_nodes.sort(key=lambda item: (abs(int(item["hop_distance"])), int(item["hop_distance"])))
    else:
        non_start = [
            n for n in nodes
            if isinstance(n, dict) and str(n.get("id") or "") and str(n.get("type") or "").lower() != "start"
        ]
        chosen_nodes = non_start if non_start else [n for n in nodes if isinstance(n, dict) and str(n.get("id") or "")]
        sliced_ids = {str(n.get("id") or "") for n in chosen_nodes}
        sliced_nodes = [
            {
                "id": str(n.get("id") or ""),
                "original_tag": n.get("original_tag"),
                "type": n.get("type"),
                "title": n.get("title"),
                "note": n.get("note", ""),
                "params": n.get("params") or {},
                "hop_distance": 0,
                "is_error_node": False,
            }
            for n in chosen_nodes
        ]

    sliced_edges = [
        e
        for e in edges
        if isinstance(e, dict)
        and str(e.get("source") or "") in sliced_ids
        and str(e.get("target") or "") in sliced_ids
    ]

    # 关联 Python 模块提取（优先报错节点直接引用，回退时包含堆栈引用模块）
    error_mod_names = (
        _extract_module_names_from_node(node_by_id[target_id])
        if target_id and target_id in node_by_id
        else set(tb_mod_names)
    )
    all_mod_names: Set[str] = set(tb_mod_names)
    for sn in sliced_nodes:
        all_mod_names.update(_extract_module_names_from_node(sn))

    related_modules: List[Dict[str, Any]] = []
    for mod in (python_modules or []):
        if not isinstance(mod, dict):
            continue
        fname = str(mod.get("filename") or "")
        base = fname.rsplit("/", 1)[-1]
        short = base[:-3] if base.endswith(".py") else base
        if short in all_mod_names:
            related_modules.append(
                {
                    "filename": fname,
                    "summary": str(mod.get("summary") or ""),
                    "code": str(mod.get("code") or ""),
                    "priority": 0 if short in error_mod_names else 1,
                }
            )
    related_modules.sort(key=lambda m: m["priority"])

    # 关联参数账本筛选
    blobs, self_vars = _extract_referenced_tokens(sliced_nodes)
    joined_blobs = "\n".join(blobs) + "\n" + "\n".join(m["code"] for m in related_modules)
    related_configs: List[Dict[str, Any]] = []
    for cfg in (configs or []):
        if not isinstance(cfg, dict):
            continue
        key = str(cfg.get("key") or cfg.get("name") or "").strip()
        if not key:
            continue
        if key in joined_blobs or key in self_vars:
            related_configs.append(
                {
                    "kind": cfg.get("kind", "config_ini"),
                    "section": cfg.get("section", ""),
                    "key": key,
                    "value_preview": cfg.get("default") or cfg.get("value") or "",
                    "desc": cfg.get("desc", ""),
                }
            )

    trimmed_tb = _trim_traceback(error_traceback, max_chars=1200)

    def _render_prompt(mods: List[Dict[str, Any]], tb_text: str) -> str:
        node_label = (
            f"{target_id} ({node_by_id[target_id].get('title', '')})"
            if target_id and target_id in node_by_id
            else f"{error_node_id or '(未知)'} (子流程回退切片)"
        )
        sections = [
            "【RPA 故障局部切片诊断包】",
            f"报错节点ID: {node_label}",
            f"报错堆栈:\n{tb_text or '(未提供堆栈)'}",
            f"局部流程节点 (上游{upstream_hops}跳 / 下游{downstream_hops}跳, 共{len(sliced_nodes)}个):\n"
            + json.dumps(sliced_nodes, ensure_ascii=False, indent=2),
            f"局部连线 ({len(sliced_edges)}条):\n"
            + json.dumps(sliced_edges, ensure_ascii=False, indent=2),
        ]
        if related_configs:
            sections.append(
                "关联参数账本:\n" + json.dumps(related_configs, ensure_ascii=False, indent=2)
            )
        if mods:
            mod_blocks = [
                f"--- {m['filename']} ---\n{m['code']}" for m in mods
            ]
            sections.append("关联 Python 模块源码:\n" + "\n".join(mod_blocks))
        return "\n\n".join(sections)

    prompt = _render_prompt(related_modules, trimmed_tb)
    if estimate_tokens(prompt) > max_tokens_budget and related_modules:
        # 优先保留报错节点关联模块完整代码，次要模块只保留签名摘要
        compacted_mods: List[Dict[str, Any]] = []
        for m in related_modules:
            if m["priority"] == 0:
                code_str = m["code"]
                max_mod_chars = max(600, (max_tokens_budget * 3) // 2)
                if len(code_str) > max_mod_chars:
                    code_str = code_str[:max_mod_chars] + "\n# ... [已截断超出预算部分] ..."
                compacted_mods.append({**m, "code": code_str})
            else:
                compacted_mods.append(
                    {
                        **m,
                        "code": "\n".join(m["code"].splitlines()[:18]) + "\n# ... [次要模块已摘要] ...",
                    }
                )
        related_modules = compacted_mods
        prompt = _render_prompt(related_modules, _trim_traceback(error_traceback, max_chars=700))

    if estimate_tokens(prompt) > max_tokens_budget:
        max_chars = max_tokens_budget * 3
        prompt = prompt[:max_chars] + "\n... [已按 Token 预算截断] ..."

    cleaned_mods = [
        {"filename": m["filename"], "summary": m["summary"], "code": m["code"]}
        for m in related_modules
    ]

    result_payload: Dict[str, Any] = {
        "error_node_id": target_id or str(error_node_id or ""),
        "sliced_nodes": sliced_nodes,
        "sliced_edges": sliced_edges,
        "related_modules": cleaned_mods,
        "related_configs": related_configs,
        "traceback": trimmed_tb,
        "estimated_tokens": estimate_tokens(prompt),
        "diagnostic_prompt": prompt,
    }
    if fallback_used:
        result_payload["fallback_used"] = True
        result_payload["fallback_reason"] = fallback_reason
    return result_payload
