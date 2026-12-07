# -*- coding: utf-8 -*-
"""RPA 自动化工作台分阶段 System Prompt 构造器（Python 3.8 兼容，纯标准库）。"""

import json
from typing import Any, Dict, List, Optional

from app.rpa.component_registry import COMPONENT_SPECS

STAGE_LABELS: Dict[str, str] = {
    "requirements": "需求对齐",
    "planning": "开发规划",
    "development": "子流程开发",
    "debugging": "联调排错",
    "delivery": "交付归档",
}

_STAGE_GUIDANCE: Dict[str, str] = {
    "requirements": (
        "当前处于【需求对齐】阶段：请结合企业 RPA 预审清单，重点追问并确认输入源、输出归档路径、"
        "锁屏/异常弹窗预案、幂等重跑规则以及 98_后置扩展钩子是否开启，输出结构化的需求确认要点。"
    ),
    "planning": (
        "当前处于【开发规划】阶段：请将业务拆解到标准 5 层骨架（00 初始化 / 01 前置准备 / 02 核心业务 / 98 后置钩子 / 99 异常清理），"
        "明确每个子流程应抽离为哪些 modules/*.py 模块，并列出所需 config.ini 键与云端资产变量。"
    ),
    "development": (
        "当前处于【子流程开发】阶段：优先采用「轻画布、重 Python 模块」原则。"
        "画布仅保留流程控制与 UI 空占位组件（ui_click_placeholder / ui_gettext_placeholder / ui_settext_placeholder），"
        "文件/Excel/校验/邮件等业务逻辑全部封装进 modules/*.py 并通过 self.<业务_result> 共享状态。"
    ),
    "debugging": (
        "当前处于【联调排错】阶段：请基于用户提供的故障切片（上下游节点、堆栈、关联模块与参数）精确定位根因，"
        "若需修改流程或模块代码，请给出最小化修复方案（可直接返回更新后的 Flow IR JSON 与修复后的 python_modules）。"
    ),
    "delivery": (
        "当前处于【交付归档】阶段：协助用户核对所有子流程验收状态、参数账本完整性（无硬编码）及使用手册要点。"
    ),
}

_MODULE_SPEC = (
    "【Python 模块强制规范】\n"
    "1. modules/<name>.py 顶部必须包含 6 要素中文文档字符串（模块概述与路径、依赖包、入口函数与 importlib 示例、入参说明、出参说明、对接注意事项）。\n"
    "2. 业务逻辑封装在 TaskProcessor.execute(params: dict) -> dict 中，并暴露 start_task(params: dict) -> dict；统一返回 {\"status\": bool, \"msg\": str, \"data\": dict | None}。\n"
    "3. 严禁硬编码路径/邮箱/密码/IP，严禁静默吞异常。\n"
    "4. RPA 节点调用代码顶部写 `# 【节点功能】` 和 `# 【输出变量】`，通过 importlib.import_module(\"modules.<name>\") 加载并挂载到 self.<业务_result>。"
)


def _format_io_list(items: Any) -> str:
    if not isinstance(items, list) or not items:
        return "无"
    parts: List[str] = []
    for it in items[:10]:
        if isinstance(it, dict) and it.get("name"):
            t = f"({it['type']})" if it.get("type") else ""
            d = f": {it['desc']}" if it.get("desc") else ""
            parts.append(f"{it['name']}{t}{d}")
    return "; ".join(parts) if parts else "无"


def build_rpa_chat_prompt(
    stage: str,
    user_message: str,
    project: Dict[str, Any],
    active_subflow: Optional[Dict[str, Any]],
    configs: List[Dict[str, Any]],
    modules: List[Dict[str, Any]],
    recent_messages: Optional[List[Dict[str, Any]]] = None,
    force_flow_ir: bool = False,
    inline_docs: Optional[List[Dict[str, Any]]] = None,
    bridge_file_names: Optional[List[str]] = None,
    kb_context: str = "",
    canvas_scope: str = "subflow",
    all_subflows: Optional[List[Dict[str, Any]]] = None,
    main_flow: Optional[Dict[str, Any]] = None,
) -> str:
    """组装注入完整工程约束、Main/子流程分段上下文、参数账本与知识库的 Prompt。"""
    safe_stage = stage if stage in STAGE_LABELS else "development"
    safe_scope = "main" if str(canvas_scope or "").lower().strip() == "main" else "subflow"
    supported_types = ", ".join(sorted(COMPONENT_SPECS.keys()))

    cfg_lines: List[str] = []
    for c in configs[:40]:
        sec = c.get("section") or "-"
        cfg_lines.append(
            f"- [{c.get('kind')}] {sec}.{c.get('key_name')} = {c.get('default_value', '')!r} ({c.get('description', '')})"
        )

    mod_lines: List[str] = []
    for m in modules[:20]:
        mod_lines.append(f"- {m.get('filename')}: {m.get('summary', '')}")

    sf_by_id: Dict[str, Dict[str, Any]] = {
        str(s.get("id") or ""): s for s in (all_subflows or []) if isinstance(s, dict) and s.get("id")
    }

    if safe_scope == "main":
        arch_lines: List[str] = []
        for sf in (all_subflows or []):
            ir_nodes = ((sf.get("flow_ir") or {}).get("nodes") or []) if isinstance(sf.get("flow_ir"), dict) else []
            arch_lines.append(
                f"- [{sf.get('layer_code', '02')}] {sf.get('name', '')} (节点数={len(ir_nodes)})\n"
                f"  功能备注: {sf.get('description') or '未填写'}\n"
                f"  输入(IN): {_format_io_list(sf.get('inputs'))} | 输出(OUT): {_format_io_list(sf.get('outputs'))}"
            )
        edge_lines: List[str] = []
        for e in ((main_flow or {}).get("edges") or []):
            if not isinstance(e, dict):
                continue
            src_name = (sf_by_id.get(str(e.get("source_subflow_id") or "")) or {}).get("name") or e.get("source_subflow_id")
            tgt_name = (sf_by_id.get(str(e.get("target_subflow_id") or "")) or {}).get("name") or e.get("target_subflow_id")
            edge_lines.append(
                f"- {src_name} --[{e.get('kind', 'flow')}: {e.get('data_contract') or '默认流转'}]--> {tgt_name}"
            )
        scope_context_title = "【当前画布层级：Main 主流程全局编排（分段架构模式）】"
        scope_context_body = (
            "你当前处于顶层 Main 主编排画布，只需规划/调整各子流程模块划分及上下游传参契约，严禁在此阶段一次性倾倒所有内部底层组件：\n"
            + ("\n".join(arch_lines) if arch_lines else "(暂无子流程)")
            + ("\n\n主干传参连线：\n" + "\n".join(edge_lines) if edge_lines else "")
        )
        output_rule = (
            "【输出建议（Main 主编排模式）】如需新增或重构子流程骨架与上下游传参，请附带 ```json``` 代码块，包含 "
            "`main_architecture` 字段：\n"
            '`{"schema_version":"1.0","assistant_reply":"...","main_architecture":{"subflows":[{"layer_code":"02","name":"...","description":"干什么的","inputs":[{"name":"...","desc":"..."}],"outputs":[{"name":"...","desc":"..."}]}],"edges":[{"source_name":"...","target_name":"...","kind":"flow","data_contract":"传递参数"}]}}`\n'
            "工作台会自动创建/更新各子流程节点与连线；之后用户可点进单个子流程画布由你分段开发内部组件。"
        )
    else:
        subflow_summary = "(当前未选中子流程)"
        neighbor_lines: List[str] = []
        if active_subflow:
            cur_id = str(active_subflow.get("id") or "")
            for e in ((main_flow or {}).get("edges") or []):
                if not isinstance(e, dict):
                    continue
                if str(e.get("target_subflow_id") or "") == cur_id:
                    src = sf_by_id.get(str(e.get("source_subflow_id") or "")) or {}
                    neighbor_lines.append(
                        f"- 来自上游「{src.get('name', e.get('source_subflow_id'))}」传入参数：{e.get('data_contract') or '默认流转'}（上游输出：{ _format_io_list(src.get('outputs')) }）"
                    )
                elif str(e.get("source_subflow_id") or "") == cur_id:
                    tgt = sf_by_id.get(str(e.get("target_subflow_id") or "")) or {}
                    neighbor_lines.append(
                        f"- 需传给下游「{tgt.get('name', e.get('target_subflow_id'))}」参数：{e.get('data_contract') or '默认流转'}（下游期望输入：{ _format_io_list(tgt.get('inputs')) }）"
                    )

            subflow_summary = json.dumps(
                {
                    "subflow_id": active_subflow.get("id"),
                    "layer_code": active_subflow.get("layer_code"),
                    "name": active_subflow.get("name"),
                    "description": active_subflow.get("description") or "",
                    "inputs": active_subflow.get("inputs") or [],
                    "outputs": active_subflow.get("outputs") or [],
                    "flow_ir": active_subflow.get("flow_ir") or {},
                },
                ensure_ascii=False,
                indent=2,
            )
            if len(subflow_summary) > 4500:
                subflow_summary = subflow_summary[:4500] + "\n... [当前画布 IR 已截断]"

        scope_context_title = "【当前画布层级：单子流程分段开发（严禁越界修改其他子流程）】"
        scope_context_body = (
            ("上下游数据契约衔接：\n" + "\n".join(neighbor_lines) + "\n\n" if neighbor_lines else "")
            + f"请严格围绕下方当前子流程的功能备注与入出参契约，只设计/修改该子流程内部的 Flow IR 节点与关联 modules/*.py：\n{subflow_summary}"
        )
        output_rule = (
            "【输出格式强约束】你必须严格只输出一个符合 Flow IR 1.0 Schema 的合法 JSON 对象（不要输出多余 Markdown 解释），"
            "顶层字段包含 schema_version(\"1.0\"), assistant_reply, project_updates, subflow, python_modules。"
            if force_flow_ir
            else (
                "【输出建议】若本次回答涉及生成或修改当前子流程节点/模块代码，请在中文说明之外附带完整可解析的 ```json Flow IR 1.0``` 代码块"
                "（包含 schema_version=\"1.0\", assistant_reply, subflow, python_modules, project_updates），工作台会自动落库并渲染当前子流程画布。"
            )
        )

    history_lines: List[str] = []
    for msg in (recent_messages or [])[-6:]:
        role = "用户" if msg.get("role") == "user" else "助手"
        content = str(msg.get("content") or "").strip()
        if len(content) > 600:
            content = content[:600] + "..."
        history_lines.append(f"[{role}] {content}")

    has_bridge_files = bool(bridge_file_names)
    tool_rule = (
        "【执行纪律】本轮用户附带了图片/二进制附件（见提示末尾的沙盒附件清单）。仅允许读取本次任务 `_attachments` 目录中列出的附件文件，"
        "严禁访问其他任何本地文件、严禁执行终端命令或搜索工作区。"
        if has_bridge_files
        else "【执行纪律】禁止调用任何本地文件、终端或搜索工具，请直接基于下面提供的 RPA 工作台上下文作答。"
    )

    parts = [
        "你是企业级艺赛旗（i-Search）RPA 架构与开发专家。",
        tool_rule,
        f"当前项目: {project.get('name', '')} | ProDir: {project.get('pro_dir', '')} | 阶段: {STAGE_LABELS[safe_stage]} | 作用域: {safe_scope}",
        _STAGE_GUIDANCE[safe_stage],
        f"支持的 Flow IR 节点 type (26 类): {supported_types}",
        _MODULE_SPEC,
        output_rule,
        "【当前双层参数账本】\n" + ("\n".join(cfg_lines) if cfg_lines else "(暂无参数条目)"),
        "【项目已有 Python 模块】\n" + ("\n".join(mod_lines) if mod_lines else "(暂无模块)"),
        f"{scope_context_title}\n{scope_context_body}",
    ]
    if history_lines:
        parts.append("【近期对话摘要】\n" + "\n".join(history_lines))
    if kb_context and kb_context.strip():
        parts.append("【RPA 知识库实时检索命中参考（优先复用已验证资产，避免重复造轮子）】\n" + kb_context.strip())
    if inline_docs:
        doc_blocks: List[str] = []
        for d in inline_docs:
            trunc_tip = "\n[注: 原文较长，完整文本已附在沙盒附件中]" if d.get("truncated") else ""
            doc_blocks.append(f"--- 附件: {d.get('name', 'file')} ---\n{d.get('text', '')}{trunc_tip}")
        parts.append("【上传的需求文档/附件内容】\n" + "\n\n".join(doc_blocks))

    effective_req = user_message.strip() or "请结合我上传的图片/需求文档进行分析并按当前阶段与画布作用域给出结果。"
    parts.append("【本轮用户请求】\n" + effective_req)

    return "\n\n".join(parts)
