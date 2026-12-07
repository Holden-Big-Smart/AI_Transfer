# -*- coding: utf-8 -*-
"""发送给外部 AI 模型 / agy 之前的敏感信息前置扫描器（Python 3.8 兼容，纯标准库）。"""

import re
from typing import Any, Dict, List

_RULES = [
    (
        "secret_assignment",
        "明文密码/密钥",
        "high",
        re.compile(r"(?i)\b(password|passwd|pwd|secret|api_key|apikey|access_token|auth_token)\b\s*[:=]\s*['\"]?([^\s'\"]{3,})['\"]?"),
        "建议替换为占位符 {{cloud_var.变量名}}，密码应配置在艺赛旗云端资产变量中",
    ),
    (
        "api_token",
        "API Key / Bearer 令牌",
        "high",
        re.compile(r"\b(sk-[A-Za-z0-9_-]{16,}|Bearer\s+[A-Za-z0-9._-]{16,})\b"),
        "请移除真实令牌后再发送给 AI",
    ),
    (
        "id_card",
        "身份证号",
        "high",
        re.compile(r"(?<!\d)([1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx])(?!\d)"),
        "检测到疑似身份证号，建议脱敏后再发送",
    ),
    (
        "phone_cn",
        "手机号",
        "medium",
        re.compile(r"(?<!\d)(1[3-9]\d{9})(?!\d)"),
        "检测到疑似手机号码，建议脱敏为 {{config.phone}} 后再发送",
    ),
    (
        "email",
        "邮箱地址",
        "medium",
        re.compile(r"\b([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})\b"),
        "建议改为 {{config.mail_to}} 或匿名示例邮箱",
    ),
    (
        "win_path",
        "本地绝对路径",
        "medium",
        re.compile(r"(?<![A-Za-z0-9_])([A-Za-z]:(?:\\\\|\\|/)[^\s'\"`,;)\]}]+)"),
        "建议将客户真实目录改为 config.ini 键名（如 {{config.dir_work}}）",
    ),
    (
        "unc_path",
        "内网共享 UNC 路径",
        "medium",
        re.compile(r"(\\\\[A-Za-z0-9_.-]+\\[^\s'\"`,;)\]}]+)"),
        "建议脱敏内网主机名与共享路径",
    ),
    (
        "ipv4",
        "内/外网 IP 地址",
        "medium",
        re.compile(r"\b((?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)(?:\.(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)){3})\b"),
        "建议脱敏真实服务器 IP 地址",
    ),
]

_SAFE_IPS = {"127.0.0.1", "0.0.0.0", "255.255.255.255"}


def _mask_value(raw: str) -> str:
    s = (raw or "").strip()
    if len(s) <= 4:
        return "***"
    if len(s) <= 8:
        return f"{s[:2]}***{s[-1:]}"
    return f"{s[:3]}***{s[-3:]}"


def scan_sensitive_prompt(text: str) -> List[Dict[str, Any]]:
    """扫描用户即将发往 AI 的文本，返回风险项列表（命中后需前端弹窗确认）。"""
    if not text or not isinstance(text, str):
        return []

    findings: List[Dict[str, Any]] = []
    seen = set()

    for category, label, severity, pattern, suggestion in _RULES:
        for match in pattern.finditer(text):
            raw_val = match.group(0)
            if category == "ipv4" and raw_val in _SAFE_IPS:
                continue
            if category == "secret_assignment":
                key_name = match.group(1)
                masked = f"{key_name}={_mask_value(match.group(2))}"
            else:
                masked = _mask_value(raw_val)

            dedup_key = (category, masked)
            if dedup_key in seen:
                continue
            seen.add(dedup_key)

            findings.append(
                {
                    "category": category,
                    "label": label,
                    "severity": severity,
                    "match": masked,
                    "suggestion": suggestion,
                }
            )

    return findings
