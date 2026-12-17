# -*- coding: utf-8 -*-
"""agy CLI v1.5.25 --output-format stream-json NDJSON 事件解析器。

严格对齐《工程开发手册》第 4.2 节实测事件格式，兼容 Python 3.8（纯标准库）。
"""

import json
import re
from typing import Any, Dict, List, Optional, Tuple

_FENCED_JSON_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)\s*```", re.IGNORECASE)
_FENCED_CLARIFICATION_RE = re.compile(r"```clarification[-_]?form\s*([\s\S]*?)\s*```", re.IGNORECASE)
_FENCED_PYTHON_RE = re.compile(r"```(?:python|py)\s*\r?\n([\s\S]*?)```", re.IGNORECASE)
_MOD_PATH_RE = re.compile(r"\bmodules/([A-Za-z_][A-Za-z0-9_/]*?)(?:\.py)?\b", re.IGNORECASE)
_COMMENT_PY_FILE_RE = re.compile(
    r"^\s*#\s*(?:file(?:name)?|path|模块|文件)?\s*[:：]?\s*(?:modules/)?([A-Za-z_][A-Za-z0-9_]*\.py)\b",
    re.IGNORECASE,
)
_FLOW_IR_TOP_KEYS = (
    "schema_version",
    "subflow",
    "subflow_patch",
    "subflows",
    "subflows_patch",
    "main_architecture",
    "main_flow_patch",
    "python_modules",
    "project_updates",
    "assistant_reply",
)


def _is_flow_ir_dict(obj: Any) -> bool:
    return isinstance(obj, dict) and any(k in obj for k in _FLOW_IR_TOP_KEYS)


def extract_json_from_response(response_text: str) -> Optional[Dict[str, Any]]:
    """尝试从 agy 的 result.response 字符串中提取 JSON 对象（支持纯 JSON 或 ```json 代码块）。"""
    raw = (response_text or "").strip()
    if not raw:
        return None
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            return parsed
    except Exception:
        pass

    flow_ir_candidates: List[Dict[str, Any]] = []
    other_dict_candidates: List[Dict[str, Any]] = []
    for match in _FENCED_JSON_RE.finditer(raw):
        body = match.group(1).strip()
        if not body:
            continue
        try:
            parsed = json.loads(body)
            if isinstance(parsed, dict):
                if _is_flow_ir_dict(parsed):
                    flow_ir_candidates.append(parsed)
                else:
                    other_dict_candidates.append(parsed)
        except Exception:
            pass
    if flow_ir_candidates:
        return flow_ir_candidates[-1]
    if other_dict_candidates:
        return other_dict_candidates[0]

    first = raw.find("{")
    last = raw.rfind("}")
    if first != -1 and last > first:
        try:
            parsed = json.loads(raw[first : last + 1])
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            pass

    if first != -1:
        decoder = json.JSONDecoder()
        bare_ir_candidates: List[Dict[str, Any]] = []
        bare_other_candidates: List[Dict[str, Any]] = []
        idx = first
        while idx != -1 and idx < len(raw):
            try:
                obj, end_idx = decoder.raw_decode(raw, idx)
                if isinstance(obj, dict):
                    if _is_flow_ir_dict(obj):
                        bare_ir_candidates.append(obj)
                    else:
                        bare_other_candidates.append(obj)
                idx = raw.find("{", end_idx)
                continue
            except Exception:
                pass
            idx = raw.find("{", idx + 1)
        if bare_ir_candidates:
            return bare_ir_candidates[-1]
        if bare_other_candidates:
            return bare_other_candidates[0]
    return None


def format_assistant_display_text(raw_response: str, flow_ir: Optional[Dict[str, Any]]) -> str:
    """生成用于对话落库与展示的回复文本：保留完整 Markdown 梳理与问题，仅剔除已同步画布的 Flow IR JSON 块。"""
    raw = (raw_response or "").strip()
    if not flow_ir or not isinstance(flow_ir, dict):
        return raw

    reply_head = str(flow_ir.get("assistant_reply") or "").strip()

    # 情况 A：纯 JSON 响应（例如 --json-schema 强制模式）
    if raw.startswith("{") and raw.endswith("}"):
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                return reply_head or raw
        except Exception:
            pass

    # 情况 B：混合 Markdown 正文 + 围栏 Flow IR JSON 代码块
    remove_spans: List[Tuple[int, int]] = []
    for match in _FENCED_JSON_RE.finditer(raw):
        body = match.group(1).strip()
        if not body:
            continue
        try:
            parsed = json.loads(body)
            if isinstance(parsed, dict) and _is_flow_ir_dict(parsed):
                remove_spans.append((match.start(), match.end()))
        except Exception:
            pass

    if remove_spans:
        parts: List[str] = []
        cursor = 0
        for s_idx, e_idx in remove_spans:
            parts.append(raw[cursor:s_idx])
            cursor = e_idx
        parts.append(raw[cursor:])
        cleaned = "".join(parts)
    else:
        cleaned = raw
        # 情况 C：裸 Flow IR JSON 附在正文末尾、未加围栏
        if raw.endswith("}"):
            decoder = json.JSONDecoder()
            idx = raw.find("{")
            while idx != -1 and idx < len(raw):
                try:
                    obj, end_idx = decoder.raw_decode(raw, idx)
                    if isinstance(obj, dict) and end_idx == len(raw) and _is_flow_ir_dict(obj):
                        cleaned = raw[:idx]
                        break
                except Exception:
                    pass
                idx = raw.find("{", idx + 1)

    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    if not cleaned:
        return reply_head or raw

    if reply_head:
        norm_reply = re.sub(r"\s+", "", reply_head)
        norm_cleaned = re.sub(r"\s+", "", cleaned)
        if norm_reply and norm_reply not in norm_cleaned:
            return cleaned + "\n\n---\n\n" + reply_head

    return cleaned


def _normalize_clarification_form(raw_obj: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(raw_obj, dict):
        return None
    inner = raw_obj.get("clarification_form") if isinstance(raw_obj.get("clarification_form"), dict) else raw_obj
    if not isinstance(inner, dict):
        return None
    raw_items = inner.get("items")
    if not isinstance(raw_items, list) or not raw_items:
        return None

    norm_items: List[Dict[str, Any]] = []
    for idx, it in enumerate(raw_items, start=1):
        if not isinstance(it, dict):
            continue
        question = str(it.get("question") or it.get("title") or it.get("label") or "").strip()
        if not question:
            continue
        q_id = str(it.get("id") or f"C{idx}").strip()[:32]
        q_type = str(it.get("type") or "single").strip().lower()
        if q_type not in ("single", "multi", "text"):
            q_type = "single"

        norm_opts: List[Dict[str, Any]] = []
        raw_opts = it.get("options")
        if isinstance(raw_opts, list):
            for o_idx, opt in enumerate(raw_opts, start=1):
                if isinstance(opt, str):
                    lbl = opt.strip()
                    if lbl:
                        norm_opts.append({"value": lbl, "label": lbl, "recommended": False})
                elif isinstance(opt, dict):
                    lbl = str(opt.get("label") or opt.get("text") or opt.get("value") or "").strip()
                    val = str(opt.get("value") or lbl or f"opt_{o_idx}").strip()
                    if lbl:
                        norm_opts.append(
                            {
                                "value": val,
                                "label": lbl,
                                "recommended": bool(opt.get("recommended")),
                            }
                        )
        if q_type in ("single", "multi") and not norm_opts:
            q_type = "text"

        norm_items.append(
            {
                "id": q_id,
                "question": question,
                "type": q_type,
                "required": bool(it.get("required", True)),
                "options": norm_opts,
                "note_placeholder": str(it.get("note_placeholder") or "可选：补充选项外的特殊要求...").strip()[:120],
            }
        )

    if not norm_items:
        return None
    return {
        "title": str(inner.get("title") or "待确认需求清单").strip()[:80],
        "description": str(inner.get("description") or "请直接点选并在需要时补充额外说明，提交后将自动汇总发送给 AI").strip()[:200],
        "items": norm_items,
    }


def extract_clarification_form_from_response(
    raw_response: str,
    parsed_json: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """从 AI 回复中提取 ```clarification-form``` 或包含 clarification_form/items 的 JSON 交互表单。"""
    if isinstance(parsed_json, dict):
        norm = _normalize_clarification_form(parsed_json)
        if norm:
            return norm

    raw = (raw_response or "").strip()
    if not raw:
        return None

    for match in _FENCED_CLARIFICATION_RE.finditer(raw):
        body = match.group(1).strip()
        if not body:
            continue
        try:
            parsed = json.loads(body)
            norm = _normalize_clarification_form(parsed)
            if norm:
                return norm
        except Exception:
            pass

    for match in _FENCED_JSON_RE.finditer(raw):
        body = match.group(1).strip()
        if not body:
            continue
        try:
            parsed = json.loads(body)
            norm = _normalize_clarification_form(parsed)
            if norm:
                return norm
        except Exception:
            pass

    return None


def strip_clarification_form_blocks(text: str) -> str:
    """从展示 Markdown 中移除已被解析为交互卡片的 clarification-form / clarification_form JSON 块。"""
    raw = (text or "").strip()
    if not raw:
        return raw
    cleaned = _FENCED_CLARIFICATION_RE.sub("", raw)

    remove_spans: List[Tuple[int, int]] = []
    for match in _FENCED_JSON_RE.finditer(cleaned):
        body = match.group(1).strip()
        if not body:
            continue
        try:
            parsed = json.loads(body)
            if _normalize_clarification_form(parsed) and not _is_flow_ir_dict(parsed):
                remove_spans.append((match.start(), match.end()))
        except Exception:
            pass
    if remove_spans:
        parts: List[str] = []
        cursor = 0
        for s_idx, e_idx in remove_spans:
            parts.append(cleaned[cursor:s_idx])
            cursor = e_idx
        parts.append(cleaned[cursor:])
        cleaned = "".join(parts)

    return re.sub(r"\n{3,}", "\n\n", cleaned).strip()


def _canonical_module_path(raw_name: str) -> str:
    """规范化 Python 模块路径为 modules/<name>.py，非法路径返回空字符串。"""
    clean = (raw_name or "").strip().strip("`'\"\t ").replace("\\", "/")
    while clean.startswith("./"):
        clean = clean[2:]
    clean = clean.lstrip("/")
    if not clean or ".." in clean or "\n" in clean or "\r" in clean:
        return ""
    if clean.lower().endswith(".py"):
        stem = clean[:-3]
        if stem.lower().startswith("modules.") and "/" not in stem:
            clean = "modules/" + stem[8:].replace(".", "/") + ".py"
    elif clean.lower().startswith("modules.") and "/" not in clean:
        clean = "modules/" + clean[8:].replace(".", "/") + ".py"
    if clean.lower().startswith("modules/"):
        clean = "modules/" + clean[8:]
    else:
        clean = "modules/" + clean
    if not clean.lower().endswith(".py"):
        clean = clean + ".py"
    stem_check = clean[8:-3].strip("/")
    if not stem_check:
        return ""
    return "modules/" + stem_check + ".py"


def _extract_module_summary_from_code(code: str, filename: str) -> str:
    """尝试从 Python 模块顶部 docstring 提取一句中文概述。"""
    lines = (code or "").splitlines()
    for ln in lines[:18]:
        s = ln.strip()
        if "模块概述" in s:
            if " - " in s:
                return s.split(" - ", 1)[1].strip()[:200]
            if "：" in s:
                return s.split("：", 1)[1].strip()[:200]
            if ":" in s:
                return s.split(":", 1)[1].strip()[:200]
    in_doc = False
    for ln in lines[:12]:
        s = ln.strip()
        if s.startswith('"""') or s.startswith("'''"):
            rest = s[3:].strip()
            if rest and not rest.endswith('"""') and not rest.endswith("'''"):
                return rest[:200]
            in_doc = not in_doc
            continue
        if in_doc and s and not s.startswith("#"):
            return s[:200]
    return f"AI 生成模块 {filename}"[:200]


def _pick_first_str(mapping: Dict[str, Any], keys: Tuple[str, ...]) -> str:
    for k in keys:
        val = mapping.get(k)
        if isinstance(val, str) and val.strip():
            return val
    return ""


def extract_python_modules_from_response(
    raw_response: str,
    flow_ir: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, str]]:
    """从 Flow IR 字典（含常见别名键/dict变体）及 Markdown ```python 代码块中提取 modules/*.py。"""
    order: List[str] = []
    by_fname: Dict[str, Dict[str, str]] = {}

    def _record(raw_fname: str, code_val: Any, summary_val: Any = "") -> None:
        fname = _canonical_module_path(raw_fname)
        code_str = "" if code_val is None else str(code_val)
        if not fname or not code_str.strip():
            return
        summary_str = str(summary_val or "").strip()[:300]
        if not summary_str:
            summary_str = _extract_module_summary_from_code(code_str, fname)
        if fname not in by_fname:
            order.append(fname)
        by_fname[fname] = {
            "filename": fname,
            "summary": summary_str,
            "code": code_str,
        }

    # 通道 1：宽容提取 Flow IR 中的 python_modules / modules（支持 list 与 dict 变体）
    if isinstance(flow_ir, dict):
        containers: List[Any] = []
        sub_obj = flow_ir.get("subflow")
        if isinstance(sub_obj, dict):
            containers.append(sub_obj.get("modules"))
            containers.append(sub_obj.get("python_modules"))
        containers.append(flow_ir.get("modules"))
        containers.append(flow_ir.get("python_modules"))

        fname_keys = (
            "filename",
            "file_name",
            "path",
            "file_path",
            "filepath",
            "file",
            "module_path",
            "module_name",
            "name",
        )
        code_keys = ("code", "content", "source", "source_code", "python_code", "body")
        summary_keys = ("summary", "description", "desc")

        for cont in containers:
            if isinstance(cont, list):
                for item in cont:
                    if not isinstance(item, dict):
                        continue
                    raw_fn = _pick_first_str(item, fname_keys)
                    raw_code = _pick_first_str(item, code_keys)
                    raw_sum = _pick_first_str(item, summary_keys)
                    _record(raw_fn, raw_code, raw_sum)
            elif isinstance(cont, dict):
                for map_key, map_val in cont.items():
                    if isinstance(map_val, str):
                        _record(str(map_key), map_val, "")
                    elif isinstance(map_val, dict):
                        raw_fn = _pick_first_str(map_val, fname_keys) or str(map_key)
                        raw_code = _pick_first_str(map_val, code_keys)
                        raw_sum = _pick_first_str(map_val, summary_keys)
                        _record(raw_fn, raw_code, raw_sum)

    # 通道 2：从 Markdown ```python / ```py 围栏代码块兜底提取（跳过画布节点短片段）
    raw_text = raw_response or ""
    if raw_text:
        for match in _FENCED_PYTHON_RE.finditer(raw_text):
            code_block = match.group(1)
            stripped = code_block.strip()
            if not stripped or stripped.startswith("# 【节点功能】"):
                continue
            if not re.search(r"^\s*(?:async\s+)?(?:def|class)\s+\w+", code_block, re.MULTILINE):
                continue

            detected = ""
            code_lines = code_block.splitlines()
            for ln in code_lines[:25]:
                if "import_module" in ln:
                    continue
                pm = _MOD_PATH_RE.search(ln)
                if pm:
                    detected = "modules/" + pm.group(1) + ".py"
                    break

            if not detected:
                for ln in code_lines[:5]:
                    cm = _COMMENT_PY_FILE_RE.match(ln)
                    if cm:
                        detected = cm.group(1)
                        break

            if not detected:
                pre_lines = [ln.strip() for ln in raw_text[: match.start()].splitlines() if ln.strip()]
                for ln in reversed(pre_lines[-2:]):
                    pm = _MOD_PATH_RE.search(ln)
                    if pm:
                        detected = "modules/" + pm.group(1) + ".py"
                        break

            fname = _canonical_module_path(detected)
            if fname and fname not in by_fname:
                _record(fname, code_block.rstrip() + "\n", "")

    return [by_fname[k] for k in order]


def parse_agy_ndjson_line(line: str) -> Optional[Dict[str, Any]]:
    """解析单行 agy stream-json NDJSON 输出。非 JSON 或空行返回 None。"""
    text = (line or "").strip()
    if not text:
        return None
    try:
        obj = json.loads(text)
    except Exception:
        return None
    if not isinstance(obj, dict):
        return None

    evt_type = str(obj.get("event") or "").strip()

    if evt_type == "init":
        init_body = obj.get("init") if isinstance(obj.get("init"), dict) else {}
        conv_id = str(obj.get("conversation_id") or init_body.get("conversation_id") or "").strip()
        return {
            "event": "init",
            "conversation_id": conv_id,
            "cwd": str(init_body.get("cwd") or ""),
            "permission_mode": str(init_body.get("permission_mode") or ""),
            "tools": init_body.get("tools") if isinstance(init_body.get("tools"), list) else [],
        }

    if evt_type == "step_update":
        su = obj.get("step_update") if isinstance(obj.get("step_update"), dict) else {}
        conv_id = str(su.get("conversation_id") or obj.get("conversation_id") or "").strip()
        state = str(su.get("state") or "").upper()
        step_type = str(su.get("step_type") or "")
        step_index = su.get("step_index")
        text_delta = su.get("text_delta")
        delta_str = "" if text_delta is None else str(text_delta)
        parsed: Dict[str, Any] = {
            "event": "step_update",
            "conversation_id": conv_id,
            "step_index": step_index,
            "state": state,
            "step_type": step_type,
            "text_delta": delta_str,
        }
        if "duration_seconds" in su:
            parsed["duration_seconds"] = su.get("duration_seconds")
        if isinstance(su.get("usage"), dict):
            parsed["usage"] = su.get("usage")
        return parsed

    if evt_type == "result":
        res = obj.get("result") if isinstance(obj.get("result"), dict) else {}
        conv_id = str(res.get("conversation_id") or obj.get("conversation_id") or "").strip()
        status_str = str(res.get("status") or "SUCCESS").upper()
        resp_text = "" if res.get("response") is None else str(res.get("response"))
        parsed = {
            "event": "result",
            "conversation_id": conv_id,
            "status": status_str,
            "response": resp_text,
            "duration_seconds": res.get("duration_seconds"),
            "num_turns": res.get("num_turns"),
            "usage": res.get("usage") if isinstance(res.get("usage"), dict) else {},
        }
        return parsed

    return {"event": evt_type or "unknown", "raw": obj}


class AgyStreamAccumulator:
    """状态机式收集 agy stream-json 流，并转换为前端 SSE 事件列表。"""

    def __init__(self) -> None:
        self.conversation_id: str = ""
        self.text_chunks: List[str] = []
        self.final_response: str = ""
        self.status: str = ""
        self.usage: Dict[str, Any] = {}
        self.duration_seconds: Optional[float] = None
        self.has_result: bool = False

    def feed_line(self, line: str, task_id: str = "") -> List[Dict[str, Any]]:
        """喂入一行 NDJSON，返回应向前端推送的标准化 SSE 事件列表。"""
        parsed = parse_agy_ndjson_line(line)
        if not parsed:
            return []
        return self.feed_event(parsed, task_id=task_id)

    def feed_event(self, parsed: Dict[str, Any], task_id: str = "") -> List[Dict[str, Any]]:
        """喂入已解析事件字典，返回标准化 SSE 事件列表。"""
        out: List[Dict[str, Any]] = []
        evt = parsed.get("event")
        conv_id = str(parsed.get("conversation_id") or "").strip()
        if conv_id:
            self.conversation_id = conv_id

        if evt == "init":
            out.append(
                {
                    "type": "init",
                    "task_id": task_id,
                    "conversation_id": self.conversation_id,
                    "permission_mode": parsed.get("permission_mode", ""),
                }
            )
            return out

        if evt == "step_update":
            state = str(parsed.get("state") or "").upper()
            delta = str(parsed.get("text_delta") or "")
            if delta:
                self.text_chunks.append(delta)
                out.append(
                    {
                        "type": "delta",
                        "task_id": task_id,
                        "conversation_id": self.conversation_id,
                        "step_index": parsed.get("step_index"),
                        "step_type": parsed.get("step_type", ""),
                        "content": delta,
                    }
                )
            if state == "DONE":
                if isinstance(parsed.get("usage"), dict):
                    self.usage = dict(parsed["usage"])
                out.append(
                    {
                        "type": "step_done",
                        "task_id": task_id,
                        "conversation_id": self.conversation_id,
                        "step_index": parsed.get("step_index"),
                        "step_type": parsed.get("step_type", ""),
                        "duration_seconds": parsed.get("duration_seconds"),
                        "usage": self.usage,
                    }
                )
            return out

        if evt == "result":
            self.has_result = True
            self.status = str(parsed.get("status") or "SUCCESS").upper()
            self.final_response = str(parsed.get("response") or "")
            if isinstance(parsed.get("usage"), dict) and parsed["usage"]:
                self.usage = dict(parsed["usage"])
            self.duration_seconds = parsed.get("duration_seconds")

            if self.status != "SUCCESS":
                out.append(
                    {
                        "type": "error",
                        "task_id": task_id,
                        "conversation_id": self.conversation_id,
                        "status": self.status,
                        "message": self.final_response or f"agy 执行失败 ({self.status})",
                    }
                )
            else:
                flow_ir = extract_json_from_response(self.final_response)
                out.append(
                    {
                        "type": "done",
                        "task_id": task_id,
                        "conversation_id": self.conversation_id,
                        "status": self.status,
                        "response": self.final_response or "".join(self.text_chunks),
                        "flow_ir": flow_ir,
                        "duration_seconds": self.duration_seconds,
                        "usage": self.usage,
                    }
                )
            return out

        return out


def export_flow_ir_json_schema() -> Dict[str, Any]:
    """返回供 agy --json-schema 使用的 Flow IR 1.0 JSON Schema（纯标准库）。"""
    return {
        "$schema": "http://json-schema.org/draft-07/schema#",
        "title": "RPAFlowIR_v1",
        "type": "object",
        "required": ["schema_version", "assistant_reply", "subflow"],
        "properties": {
            "schema_version": {"type": "string", "const": "1.0"},
            "assistant_reply": {"type": "string"},
            "project_updates": {
                "type": "object",
                "properties": {
                    "config_keys": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "required": ["section", "key", "default", "desc"],
                            "properties": {
                                "section": {"type": "string"},
                                "key": {"type": "string"},
                                "default": {"type": "string"},
                                "desc": {"type": "string"},
                            },
                        },
                    },
                    "cloud_vars": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "required": ["name", "var_type", "desc"],
                            "properties": {
                                "name": {"type": "string"},
                                "var_type": {"type": "string"},
                                "desc": {"type": "string"},
                            },
                        },
                    },
                },
            },
            "subflow": {
                "type": "object",
                "required": ["subflow_id", "name", "nodes", "edges"],
                "properties": {
                    "subflow_id": {"type": "string"},
                    "name": {"type": "string"},
                    "nodes": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "required": ["id", "type", "title", "params", "pos"],
                            "properties": {
                                "id": {"type": "string"},
                                "type": {"type": "string"},
                                "title": {"type": "string"},
                                "note": {"type": "string"},
                                "params": {"type": "object"},
                                "pos": {
                                    "type": "object",
                                    "required": ["x", "y"],
                                    "properties": {
                                        "x": {"type": "number"},
                                        "y": {"type": "number"},
                                    },
                                },
                            },
                        },
                    },
                    "edges": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "required": ["source", "source_pin", "target", "target_pin", "kind"],
                            "properties": {
                                "source": {"type": "string"},
                                "source_pin": {"type": "string"},
                                "target": {"type": "string"},
                                "target_pin": {"type": "string"},
                                "kind": {"type": "string", "enum": ["flow", "data"]},
                            },
                        },
                    },
                },
            },
            "python_modules": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["filename", "summary", "code"],
                    "properties": {
                        "filename": {"type": "string"},
                        "summary": {"type": "string"},
                        "code": {"type": "string"},
                    },
                },
            },
        },
    }
