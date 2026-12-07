# -*- coding: utf-8 -*-
"""agy CLI v1.5.25 --output-format stream-json NDJSON 事件解析器。

严格对齐《工程开发手册》第 4.2 节实测事件格式，兼容 Python 3.8（纯标准库）。
"""

import json
import re
from typing import Any, Dict, List, Optional

_FENCED_JSON_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)\s*```", re.IGNORECASE)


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

    match = _FENCED_JSON_RE.search(raw)
    if match:
        try:
            parsed = json.loads(match.group(1).strip())
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            pass

    first = raw.find("{")
    last = raw.rfind("}")
    if first != -1 and last > first:
        try:
            parsed = json.loads(raw[first : last + 1])
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            pass
    return None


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
