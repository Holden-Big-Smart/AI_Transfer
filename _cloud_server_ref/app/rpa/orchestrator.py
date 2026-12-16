# -*- coding: utf-8 -*-
"""Antigravity 风格双模型编排器：高级模型做指挥官拆解工单 -> 低级模型落地代码与 Flow IR。

严格兼容 Python 3.8（纯标准库）。
"""

from typing import Any, Dict, Optional

DIRECT_REPLY_TAG = "[DIRECT_REPLY]"


def build_orchestrator_planner_prompt(
    full_context_prompt: str,
    stage: str,
    canvas_scope: str,
    compact_context: Optional[str] = None,
) -> str:
    """构造阶段 1（高级指挥官 / Planner）提示词：优先使用压缩上下文，只发执行工单不写长代码。"""
    context_body = (
        compact_context.strip()
        if isinstance(compact_context, str) and compact_context.strip()
        else full_context_prompt
    )
    return (
        "【编排器角色：高级架构指挥官（Planner）】\n"
        f"当前阶段：{stage} | 画布作用域：{canvas_scope}\n"
        "你的职责是用**最精炼的 Token**完成技术决策并向下级执行模型（Worker）下达清晰指令：\n"
        "1. 若本轮仅是纯问答、需求对齐追问、方案讨论（无需修改画布节点或编写 Python 模块源码），"
        f"请在回复最开头写 `{DIRECT_REPLY_TAG}`，随后直接给出完整清晰的中文回答；编排器将直接返回给用户并跳过下级执行，节省调用次数。\n"
        "2. 若本轮需要生成或修改主画布/子流程节点或 `modules/*.py` 源码：\n"
        "   - **严禁输出完整 Python 源码或大段 Flow IR JSON**（把高消耗长代码生成留给下级执行模型）。\n"
        "   - 请输出一份紧凑、无歧义的 **《执行工单》**（建议 300~750 字），必须涵盖：\n"
        "     a) 目标作用域与原地修改方式（修改既有画布时必须要求 Worker 输出 `main_flow_patch` 或 `subflow_patch`，严禁重写丢弃原节点/原连线如 `logic_try_main`、`start`，严禁重复创建已有同名子流程）；\n"
        "     b) 节点编排与连线指令（列出新增/调整节点的 `type`、`title`、`output_var`、插桩位置 `insert_before`/`insert_after`、IF/Try 分支条件与数据线）；\n"
        "     c) Python 模块实现要点（精确文件名 `modules/<name>.py`、入出参字典字段、核心算法与异常兜底）；\n"
        "     d) 必须遵守的硬约束与完整性自检（`get_screen_lock` 返回 `1/0`、严禁硬编码、`sf_<layer>_<english_snake_case>` 纯英文命名、无孤立节点/悬空边）。\n\n"
        "以下是本轮精简工程上下文与用户请求：\n"
        "========================================\n"
        f"{context_body}"
    )


def parse_planner_output(raw_text: str) -> Dict[str, Any]:
    """解析高级指挥官输出：判定是直接答复（跳过 Worker）还是下达给 Worker 的执行工单。"""
    text = (raw_text or "").strip()
    if not text:
        return {"is_direct_reply": False, "brief": ""}

    if text.upper().startswith(DIRECT_REPLY_TAG):
        cleaned = text[len(DIRECT_REPLY_TAG) :].lstrip(" \t\r\n:：-")
        return {"is_direct_reply": True, "brief": cleaned or text}

    first_line = text.splitlines()[0].strip() if text.splitlines() else ""
    if DIRECT_REPLY_TAG in first_line.upper():
        idx = text.upper().find(DIRECT_REPLY_TAG)
        cleaned = (text[:idx] + text[idx + len(DIRECT_REPLY_TAG) :]).strip()
        return {"is_direct_reply": True, "brief": cleaned or text}

    return {"is_direct_reply": False, "brief": text}


def build_orchestrator_worker_prompt(
    full_context_prompt: str,
    planner_brief: str,
    force_flow_ir: bool = False,
) -> str:
    """构造阶段 2（低级执行者 / Worker）提示词：严格按照高级指挥官工单落地完整 Flow IR 与代码。"""
    schema_hint = (
        "你必须严格只输出一个符合 Flow IR 1.0 Schema 的合法 JSON 对象。"
        if force_flow_ir
        else (
            "请先用简洁中文汇总落地结果与需确认点，再附带完整可解析的 ```json Flow IR 1.0``` 代码块"
            "（修改现有画布优先输出 `main_flow_patch` / `subflow_patch` 原地增量补丁，保留已有节点与全部上下游连线且不重复建子流程；"
            "并确保 `python_modules` 包含全部新建/修改的 `modules/*.py` 完整可运行源码，含 6 要素 docstring、`TaskProcessor` 与 `start_task`）。"
        )
    )
    return (
        "【编排器角色：执行开发者（Worker）】\n"
        "高级架构指挥官已完成分析并下达如下 **《执行工单》**。请严格遵照工单要求落地全部细节，严禁偷工减料或遗漏模块源码：\n"
        "---------------- 指挥官执行工单 ----------------\n"
        f"{(planner_brief or '').strip()}\n"
        "----------------------------------------------\n\n"
        f"【交付要求】{schema_hint}\n\n"
        "以下是原始项目上下文与规范（用于核对 ID、契约与已有代码）：\n"
        "========================================\n"
        f"{full_context_prompt}"
    )


def merge_orchestrator_display_text(
    planner_brief: str,
    worker_display_text: str,
    planner_label: str,
    worker_label: str,
) -> str:
    """将指挥官工单摘要与执行者最终输出组织为清晰可读的 Markdown 消息。"""
    brief = (planner_brief or "").strip()
    worker_txt = (worker_display_text or "").strip()
    p_lbl = (planner_label or "高级指挥官").strip()
    w_lbl = (worker_label or "执行模型").strip()

    if not brief:
        return worker_txt
    if not worker_txt:
        return f"### 🎯 指挥官指令（{p_lbl}）\n\n{brief}"

    return (
        f"### 🎯 指挥官指令（{p_lbl}）\n\n"
        f"{brief}\n\n"
        f"---\n\n"
        f"### ⚙️ 执行落地（{w_lbl}）\n\n"
        f"{worker_txt}"
    )
