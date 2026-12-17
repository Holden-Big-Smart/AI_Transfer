# -*- coding: utf-8 -*-
"""RPA 自动化工作台分阶段 System Prompt 构造器（Python 3.8 兼容，纯标准库）。"""

import json
import re
from typing import Any, Dict, List, Optional

from app.rpa.component_registry import COMPONENT_SPECS
from app.rpa.isearch_sdk_catalog import ISRPA_OFFICIAL_SDK_GUIDE

STAGE_LABELS: Dict[str, str] = {
    "requirements": "需求对齐",
    "env_probe": "环境探测",
    "planning": "开发规划",
    "development": "子流程开发",
    "debugging": "联调排错",
    "delivery": "交付归档",
}

_STAGE_GUIDANCE: Dict[str, str] = {
    "requirements": (
        "当前处于【需求对齐】阶段：请结合企业 RPA 预审清单，重点追问并确认输入源、输出归档路径、"
        "锁屏/异常弹窗预案、幂等重跑规则以及 98_后置扩展钩子是否开启，输出结构化的需求确认要点；"
        "当需要用户确认多个问题时，务必在回复末尾附带一个 ```clarification-form``` JSON 代码块以渲染交互式单选/多选/补充表单。"
    ),
    "env_probe": (
        "当前处于【环境探测】阶段：请结合客户机绿色代理上传的实机环境探测报告，逐项评估客户机操作系统、"
        "艺赛旗 ISRPA 目录与 RPAStudio 占用状态、Outlook/Excel/目标业务系统（如 ADSR）就绪情况、"
        "目标工程目录与业务路径权限；明确指出缺失项、需要客户配合前置打开/配置的事项及开发时必须遵守的环境约束。"
    ),
    "planning": (
        "当前处于【开发规划】阶段：请将业务拆解到标准 5 层骨架（sf_00_init_env / sf_01_prepare_data / sf_02_core_business / sf_98_post_hooks / sf_99_error_cleanup），"
        "所有子流程 name 必须使用纯英文小写蛇形命名 sf_<layer>_<english_snake_case>（严禁包含中文字符或以数字开头，防止跨环境解压乱码；中文职责说明统一写在 description 字段），"
        "同时明确应抽离的 modules/*.py 模块与所需 config.ini 键、云端资产变量。"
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

_COMPONENT_DISCIPLINE = (
    "【已验证艺赛旗组件契约与未知组件处理铁律】\n"
    "1. 已验证返回值组件（必须严格绑定输出变量或数据连线，严禁悬空）：\n"
    "   - `get_screen_lock`（是否锁屏 / EnumWidget_Program_GetScreenLock）：运行后返回整数 **`1`（已锁屏）或 `0`（未锁屏）**，不是 True/False！必须通过 `params.output_var`（如 `\"is_screen_locked\"`，编译器会自动写入 EP_RET.EPin_Ret1）接收，或使用 `kind: \"data\"` 蓝线将 `EPin_Ret1` 连到下游 IF 分支的 `EPin_Par|1`（`mode: 1`）；下游条件判断请写 `is_screen_locked == 1` 或 `int(is_screen_locked) == 1`。\n"
    "   - `cloud_get_var`（获取变量 / EnumWidget_Cloud_GetVar）：须填写 `params.var_name`，并用 `params.output_var` 接收或从 `EPin_Ret1` 连出数据线。\n"
    "   - `uia_gettext`（UIA取文本）：返回控件文本字符串，须用 `params.output_var` 接收或从 `EPin_Ret1` 连出数据线。\n"
    "2. 未知/未确认行为的艺赛旗组件处理铁律（严禁瞎猜）：\n"
    "   - 凡未在上述契约或下方 `[L5]` 组件知识库规格卡中明确说明返回值类型与参数格式的组件，**严禁猜测其返回 True/False 或编造参数名**。\n"
    "   - 遇到不确定行为时必须二选一：① 优先自己在 `modules/*.py` 中用纯 Python 实现可控的等效函数，再通过 `module_call` 调用；② 若必须使用原生组件，请明确向用户提问确认（可请用户在艺赛旗设计器中试跑后告知返回值与场景，或将组件 Ctrl+C 复制粘贴到右侧「知识库 → 学习组件」供后续直接复用）。"
)

_MAIL_AND_SIT_IRON_RULES = (
    "【邮件安全双保险与 SIT 取证规划铁律】\n"
    "1. 邮件发送双保险门控（涉及 Outlook/SMTP 等任何发信功能时强制执行）：\n"
    "   - 开发与 SIT 测试阶段 **严禁直接向客户真实发信**！必须读取 `config.ini` 的 `[mail] send_mode`（默认 `draft`），当不为 `send` 时仅调用 `mail.Save()` 保存为 Outlook 草稿（可同时受 `[sit] enable_evidence` 控制额外 `.SaveAs(..., 3)` 存为 `.msg` 凭证）；业务验收确认无误后只需将 `send_mode` 改为 `send` 即可直接发送。\n"
    "   - 所有收件人/抄送人（`To`/`CC`）必须先经 `[mail] recipient_whitelist`（默认 `EB.DEMO@ebhk.com`，支持逗号分隔多地址）严格白名单校验，命中非白名单邮箱立即阻断并报错。\n"
    "2. SIT 驱动开发与可开关取证埋点：\n"
    "   - 在【开发规划】与【子流程开发】阶段，必须提前为关键业务核验点规划可开关的 SIT 取证（由 `config.ini [sit] enable_evidence` 与 `evidence_dir` 控制）：\n"
    "     关键界面操作截图、结构化 `[SIT]` 核验日志、数据查询比对摘要、以及 Outlook 草稿 `.msg` 存档，确保后续自动测试与验收一键留痕。"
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


def _format_env_probe_summary(project: Dict[str, Any]) -> str:
    report = project.get("env_probe_report")
    if not isinstance(report, dict) or not report.get("probed_at"):
        return ""
    host = report.get("host") if isinstance(report.get("host"), dict) else {}
    isrpa = report.get("isrpa") if isinstance(report.get("isrpa"), dict) else {}
    office = report.get("office_and_apps") if isinstance(report.get("office_and_apps"), dict) else {}
    checks = report.get("summary_checks") if isinstance(report.get("summary_checks"), list) else []

    lines: List[str] = [
        f"- 探测时间: {report.get('probed_at')} | 主机: {host.get('hostname', '')} ({host.get('os', '')} {host.get('os_release', '')}, 用户={host.get('username', '')}, 屏幕={host.get('screen_width', 0)}x{host.get('screen_height', 0)}, 锁屏={host.get('is_screen_locked')})",
        f"- 艺赛旗 ISRPA: installed={isrpa.get('installed')} dir={isrpa.get('root_dir', '')} studio_running={isrpa.get('studio_running')}",
    ]
    outlook_info = office.get("outlook") if isinstance(office.get("outlook"), dict) else {}
    excel_info = office.get("excel") if isinstance(office.get("excel"), dict) else {}
    lines.append(
        f"- Office: Outlook(registered={outlook_info.get('registered')}, running={outlook_info.get('running')}), "
        f"Excel(registered={excel_info.get('registered')}, running={excel_info.get('running')})"
    )
    for ta in office.get("target_apps") or []:
        if isinstance(ta, dict):
            lines.append(
                f"- 业务应用 {ta.get('name')}: running={ta.get('running')} procs={ta.get('matched_processes') or []}"
            )
    for chk in checks[:12]:
        if isinstance(chk, dict):
            lines.append(f"- [{chk.get('status', 'ok')}] {chk.get('title', '')}: {chk.get('detail', '')}")
    return "\n".join(lines)


def _build_selection_prompt_block(
    safe_scope: str,
    selected_node_ids: Optional[List[str]],
    active_subflow: Optional[Dict[str, Any]],
    modules: List[Dict[str, Any]],
    all_subflows: Optional[List[Dict[str, Any]]],
    main_flow: Optional[Dict[str, Any]],
) -> str:
    """构造画布框选模块的定向修改高优先级上下文块。"""
    picked = [
        str(x).strip()
        for x in (selected_node_ids or [])
        if str(x).strip() and str(x).strip() != "start"
    ]
    if not picked:
        return ""
    picked_set = set(picked)
    mod_by_name: Dict[str, Dict[str, Any]] = {}
    for m in modules:
        fname = str(m.get("filename") or "")
        short_name = fname.replace("modules/", "").replace(".py", "")
        if fname:
            mod_by_name[fname] = m
        if short_name:
            mod_by_name[short_name] = m

    if safe_scope == "subflow" and active_subflow:
        ir = active_subflow.get("flow_ir") if isinstance(active_subflow.get("flow_ir"), dict) else {}
        ir_nodes = [n for n in (ir.get("nodes") or []) if isinstance(n, dict)]
        ir_edges = [e for e in (ir.get("edges") or []) if isinstance(e, dict)]
        selected_nodes = [n for n in ir_nodes if str(n.get("id") or "") in picked_set]
        if not selected_nodes:
            return ""
        related_edges = [
            e
            for e in ir_edges
            if str(e.get("source") or "") in picked_set or str(e.get("target") or "") in picked_set
        ]
        mod_blocks: List[str] = []
        seen_mods: set = set()
        for n in selected_nodes:
            params = n.get("params") if isinstance(n.get("params"), dict) else {}
            candidates: List[str] = []
            if params.get("module_name"):
                candidates.append(str(params["module_name"]).strip())
            code_str = str(params.get("code") or "")
            for m_hit in re.findall(r"modules\.([A-Za-z0-9_]+)", code_str):
                candidates.append(m_hit)
            for cname in candidates:
                mod_obj = mod_by_name.get(cname)
                if mod_obj and mod_obj.get("filename") not in seen_mods:
                    seen_mods.add(mod_obj["filename"])
                    src_code = str(mod_obj.get("code") or "")
                    if len(src_code) > 2500:
                        src_code = src_code[:2500] + "\n# ... [源码已截断]"
                    mod_blocks.append(f"--- {mod_obj['filename']} ---\n{src_code}")

        return (
            "【用户框选定向修改目标（严禁误改未选中节点）】\n"
            "用户在当前子流程画布中框选了以下节点进行定向修改：\n"
            + json.dumps(selected_nodes, ensure_ascii=False, indent=2)
            + ("\n\n相关连接边：\n" + json.dumps(related_edges, ensure_ascii=False) if related_edges else "")
            + ("\n\n框选节点关联的 Python 模块源码：\n" + "\n\n".join(mod_blocks) if mod_blocks else "")
            + "\n\n【定向修改约束】请仅围绕上述框选模块按用户要求进行改造或修复；"
            "若输出完整 `subflow` Flow IR JSON，必须原样保留其余未选中节点（含「开始」start 节点）与无关连线！"
        )

    sf_by_id: Dict[str, Dict[str, Any]] = {
        str(s.get("id") or ""): s for s in (all_subflows or []) if isinstance(s, dict) and s.get("id")
    }
    main_nodes = [n for n in ((main_flow or {}).get("nodes") or []) if isinstance(n, dict)]
    matched_lines: List[str] = []
    for mn in main_nodes:
        nid = str(mn.get("id") or "")
        sid = str(mn.get("subflow_id") or "")
        if nid not in picked_set and sid not in picked_set:
            continue
        kind = str(mn.get("node_kind") or ("subflow" if sid else "logic"))
        if kind == "subflow" and sid in sf_by_id:
            sf = sf_by_id[sid]
            ir = sf.get("flow_ir") if isinstance(sf.get("flow_ir"), dict) else {}
            ir_nodes = [n for n in (ir.get("nodes") or []) if isinstance(n, dict)]
            titles = [str(n.get("title") or n.get("type") or "") for n in ir_nodes[:12]]
            matched_lines.append(
                f"- [子流程 {sf.get('id')}] [{sf.get('layer_code', '02')}] {sf.get('name', '')}\n"
                f"  职责备注: {sf.get('description') or '未填写'}\n"
                f"  输入: {_format_io_list(sf.get('inputs'))} | 输出: {_format_io_list(sf.get('outputs'))}\n"
                f"  内部节点({len(ir_nodes)}): {', '.join(titles) if titles else '暂无'}"
            )
        elif kind == "logic":
            matched_lines.append(
                f"- [主干逻辑节点 {nid}] type={mn.get('type')} title={mn.get('title')} params={json.dumps(mn.get('params') or {}, ensure_ascii=False)}"
            )
    if not matched_lines:
        return ""
    return (
        "【Main 画布框选定向修改目标】\n"
        "用户在 Main 主编排画布中框选了以下模块，要求对它们进行定向调整：\n"
        + "\n".join(matched_lines)
        + "\n\n【定向修改约束】请仅聚焦上述框选模块给出修改方案，严禁改动未选中的其他子流程。"
        "若修改子流程职责、命名或上下游传参，请输出 `main_architecture`；"
        "若框选了单个子流程并要求修改其内部逻辑与代码，可直接输出带该 `subflow_id` 的 `subflow` 与 `python_modules`。"
    )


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
    selected_node_ids: Optional[List[str]] = None,
    incremental: bool = False,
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
                f"- [{sf.get('layer_code', '02')}] {sf.get('name', '')} (id={sf.get('id', '')}, 节点数={len(ir_nodes)})\n"
                f"  功能备注: {sf.get('description') or '未填写'}\n"
                f"  输入(IN): {_format_io_list(sf.get('inputs'))} | 输出(OUT): {_format_io_list(sf.get('outputs'))}"
            )
        mf_nodes = [n for n in ((main_flow or {}).get("nodes") or []) if isinstance(n, dict)]
        mf_edges = [e for e in ((main_flow or {}).get("edges") or []) if isinstance(e, dict)]
        compact_mf_json = json.dumps(
            {
                "nodes": [
                    {
                        "id": n.get("id"),
                        "node_kind": n.get("node_kind"),
                        "type": n.get("type"),
                        "subflow_id": n.get("subflow_id"),
                        "name": (sf_by_id.get(str(n.get("subflow_id") or "")) or {}).get("name") or n.get("title") or n.get("id"),
                        "pos": n.get("pos"),
                    }
                    for n in mf_nodes
                ],
                "edges": [
                    {
                        "source": e.get("source") or e.get("source_subflow_id"),
                        "target": e.get("target") or e.get("target_subflow_id"),
                        "source_pin": e.get("source_pin") or "EPin_Flow_Out",
                        "target_pin": e.get("target_pin") or "EPin_Flow_In",
                        "kind": e.get("kind") or "flow",
                        "data_contract": e.get("data_contract") or "",
                    }
                    for e in mf_edges
                ],
            },
            ensure_ascii=False,
            indent=2,
        )
        if len(compact_mf_json) > 3600:
            compact_mf_json = compact_mf_json[:3600] + "\n... [Main JSON 已截断]"
        scope_context_title = "【当前画布层级：Main 主流程全局编排（严禁覆盖错乱，必须读取并原地增量修改）】"
        scope_context_body = (
            "你当前处于顶层 Main 主编排画布，只需规划/调整各子流程模块划分、主干逻辑控制节点（如 if/for/while/try/wait/log）与上下游传参契约，严禁在此阶段倾倒底层组件；所有流程均从「开始」(start) 起步。\n"
            "【现有子流程清单（严禁重复创建已有同名子流程）】\n"
            + ("\n".join(arch_lines) if arch_lines else "(暂无子流程)")
            + "\n\n【当前 Main 主画布真实 JSON（修改时必须基于此 JSON 原地增量改动，保留既有节点与逻辑连线）】\n"
            + compact_mf_json
        )
        output_rule = (
            "【输出建议（Main 主编排模式 — 服务端统一 JSON 跨画布修改规范）】\n"
            "1. **修改现有主画布时（如插桩前置/后置子流程、增改逻辑节点或连线），强烈优先输出 `main_flow_patch`**（直接改服务端工程 JSON，不重复建表、不丢失原有节点与连线）：\n"
            '`{"schema_version":"1.0","assistant_reply":"...","main_flow_patch":{"insert_subflows":[{"layer_code":"00","name":"sf_00_startup_confirm","description":"...","insert_before":"sf_00_init_env","inputs":[],"outputs":[...],"data_contract":"..."}],"upsert_logic_nodes":[],"add_edges":[],"remove_edges":[],"remove_node_ids":[]}}`\n'
            "2. **支持一次跨画布修改多个子流程与模块**：若本次修改涉及多个子流程内部组件，可在同一 JSON 中直接附带 **`subflows_patch`** 数组（每项按 `subflow_id` 或 `name` 定向修改对应子流程节点/连线）与 `python_modules`、`project_updates`，工作台会自动更新服务端 JSON 并清空重绘相关画布。\n"
            "3. 仅当首次搭建空主画布或明确需要整体规划时，才使用 `main_architecture`（严禁重复声明已有同名子流程；子流程名须为纯英文 `sf_<layer>_<english_snake_case>`）。\n"
            "4. **艺赛旗全局异常收口与 IF 三出口规范**：\n"
            "   - **全局异常收口铁律**：Main 画布统一用顶层 `Try异常捕获` (`logic_try_main`) 包裹线性业务主干；任何环节校验不通过直接在子流程内部 `raise` 抛错，由 `Try.EPin_Flow_Out2 (异常过程)` 统一汇聚至 `sf_99_error_cleanup` 完成「桌面截图 + 中文审计日志 + 白名单告警邮件」，**严禁在 Main 画布堆叠多余 IF 红线汇入 `sf_99`**；普通子流程仅有一个 `EPin_Flow_Out` 出口。\n"
            "   - **`IF分支` 三出口规范**：遵循艺赛旗设计器真实连线——顶部 `EPin_Flow_Out` 连 IF 执行完毕后继续往下走的主干，中部 `EPin_Sub_Out|1` 连「为真时」子链，底部 `EPin_Sub_Out|2` 连「为假时」子链；**严禁把为真/为假子链末端双线合流到同一个下游节点**。\n"
            "5. 【输出前自检】确认修改后无同名重复子流程、所有非清理节点均从 `start` 连通、无孤立节点与悬空边。"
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
                "【输出建议（支持原地增量补丁与全量输出）】\n"
                "1. **修改已有子流程画布时（仅新增/替换局部节点或调整连线）**：强烈优先输出 `subflow_patch`（直接基于当前 `flow_ir` 原地修改，严禁丢失未改动节点或断掉原有连线）：\n"
                '`{"schema_version":"1.0","assistant_reply":"...","subflow_patch":{"subflow_id":"...","insert_nodes":[{"node":{"id":"n_new","type":"module_call","title":"...","params":{...}},"insert_after":"n1"}],"upsert_nodes":[],"remove_node_ids":[],"add_edges":[],"remove_edges":[]},"python_modules":[...]}`\n'
                "2. **从零开发或重构整张子流程时**：附带完整 ```json Flow IR 1.0``` 代码块（必须完整保留 `start` 与所有有效业务节点及前后连线）：\n"
                '`{"schema_version":"1.0","assistant_reply":"...","subflow":{"subflow_id":"...","name":"...","nodes":[...],"edges":[...]},"python_modules":[{"filename":"modules/xxx.py","summary":"模块职责","code":"完整Python源码(含6要素docstring、TaskProcessor与start_task)"}],"project_updates":{"config_keys":[...],"cloud_vars":[...]}}`\n'
                "【重要】凡画布节点调用了 `modules.<name>`，必须在 `python_modules` 中输出完整源码；所有 `edges` 的 `source_pin`/`target_pin` 必须严格使用艺赛旗标准句柄名（普通节点 `EPin_Flow_Out` -> `EPin_Flow_In`；`if` 分支遵循三出口：顶部继续主干 `EPin_Flow_Out`、中部为真 `EPin_Sub_Out|1`、底部为假 `EPin_Sub_Out|2`，严禁真/假子链末端双线合流到同一个下游节点；`try` 为 `EPin_Flow_Out1`/`EPin_Flow_Out2`/`EPin_Flow_Out3`；`for`/`while` 为 `EPin_Sub_Out1`/`EPin_Sub_Out2`），严禁写 `true`/`false`/`flow_out`/`flow_in`；输出前自检 `start` 到所有业务节点连通、无孤立节点、无悬空边。"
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

    selection_block = _build_selection_prompt_block(
        safe_scope=safe_scope,
        selected_node_ids=selected_node_ids,
        active_subflow=active_subflow,
        modules=modules,
        all_subflows=all_subflows,
        main_flow=main_flow,
    )

    cfg_fname = str(project.get("config_filename") or "project_config.ini").strip() or "project_config.ini"
    parts = [
        "你是企业级艺赛旗（i-Search）RPA 架构与开发专家。",
        tool_rule,
        f"当前项目: {project.get('name', '')} | ProDir: {project.get('pro_dir', '')} | 配置文件: conf/{cfg_fname} | 阶段: {STAGE_LABELS[safe_stage]} | 作用域: {safe_scope}",
        _STAGE_GUIDANCE[safe_stage],
        f"【配置与控制台双轨规范】所有常规配置统一存放于 conf/{cfg_fname}（严禁写死 config.ini）；初始化 00 层由全局变量 use_console_data (默认 False) 分流：False 走本地 conf/{cfg_fname}，True 才触发 cloud_download_file 下载同名配置文件并用 cloud_get_var 获取控制台敏感账号密码。",
    ]
    if safe_stage == "requirements":
        parts.append(
            "【需求确认交互式表单协议（非常重要）】\n"
            "当你在回复中列出需要用户确认的问题（如技术栈选型、发送模式、幂等策略、锁屏处理、阈值或范围）时，"
            "除了正常 Markdown 梳理外，必须在回复末尾输出一个 ` ```clarification-form ` 代码块，前端会自动渲染为可点击的单选/多选+补充文本框表单：\n"
            "```clarification-form\n"
            '{"title":"待确认需求清单","description":"请点选确认，如有特殊要求可在每题下方文本框补充","items":['
            '{"id":"C1","question":"问题标题（简明扼要）","type":"single","required":true,'
            '"options":[{"value":"opt1","label":"选项1说明","recommended":true},{"value":"opt2","label":"选项2说明"}],'
            '"note_placeholder":"可选：补充选项外的特殊要求..."},'
            '{"id":"C2","question":"多选题标题","type":"multi","required":false,'
            '"options":[{"value":"a","label":"项A"},{"value":"b","label":"项B"}],'
            '"note_placeholder":"可选：补充其他项..."},'
            '{"id":"C3","question":"开放填空题","type":"text","required":false,"note_placeholder":"请填写具体路径/阈值..."}'
            "]}\n"
            "```\n"
            "要求：`type` 仅允许 `single`/`multi`/`text`；每题尽量给出明确选项并标记 `recommended: true` 推荐项。"
        )
    if incremental:
        parts.append(
            "【增量续聊提示】沿用本会话既定艺赛旗 RPA 规范（Python 3.8 语法 + 预装库白名单、6 要素 docstring + start_task、"
            "严禁硬编码、纯英文 sf_<layer>_<english_snake_case> 子流程命名、返回值组件绑定 output_var/EPin_Ret1、"
            "邮件强制 [mail] send_mode=draft 草稿模式与 recipient_whitelist 白名单校验、关键节点按 [sit] enable_evidence 留痕）。"
        )
    else:
        parts.extend(
            [
                f"支持的 Flow IR 节点 type (26 类): {supported_types}",
                ISRPA_OFFICIAL_SDK_GUIDE,
                _MODULE_SPEC,
                _COMPONENT_DISCIPLINE,
                _MAIL_AND_SIT_IRON_RULES,
            ]
        )

    parts.extend(
        [
            output_rule,
            "【当前双层参数账本】\n" + ("\n".join(cfg_lines) if cfg_lines else "(暂无参数条目)"),
            "【项目已有 Python 模块】\n" + ("\n".join(mod_lines) if mod_lines else "(暂无模块)"),
            f"{scope_context_title}\n{scope_context_body}",
        ]
    )
    env_summary = _format_env_probe_summary(project)
    if env_summary:
        parts.append("【目标客户机实机环境探测摘要（以实机结果为准）】\n" + env_summary)
    if selection_block:
        parts.append(selection_block)
    if history_lines and not incremental:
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


def build_compact_planner_context(
    stage: str,
    user_message: str,
    project: Dict[str, Any],
    active_subflow: Optional[Dict[str, Any]],
    configs: List[Dict[str, Any]],
    modules: List[Dict[str, Any]],
    canvas_scope: str = "subflow",
    all_subflows: Optional[List[Dict[str, Any]]] = None,
    main_flow: Optional[Dict[str, Any]] = None,
    selected_node_ids: Optional[List[str]] = None,
    kb_context: str = "",
    inline_docs: Optional[List[Dict[str, Any]]] = None,
    recent_messages: Optional[List[Dict[str, Any]]] = None,
) -> str:
    """为编排器阶段 1（高级指挥官）构造高密度压缩上下文：省去冗长源码与完整 flow_ir JSON。"""
    safe_stage = stage if stage in STAGE_LABELS else "development"
    safe_scope = "main" if str(canvas_scope or "").lower().strip() == "main" else "subflow"

    cfg_keys: List[str] = []
    for c in configs[:30]:
        sec = c.get("section") or "-"
        cfg_keys.append(f"{c.get('kind')}:{sec}.{c.get('key_name')}")

    mod_briefs: List[str] = [
        f"- {m.get('filename')}: {(m.get('summary') or '')[:80]}" for m in modules[:20]
    ]

    sf_by_id: Dict[str, Dict[str, Any]] = {
        str(s.get("id") or ""): s for s in (all_subflows or []) if isinstance(s, dict) and s.get("id")
    }

    if safe_scope == "main":
        sf_lines: List[str] = []
        for sf in (all_subflows or []):
            ir_nodes = ((sf.get("flow_ir") or {}).get("nodes") or []) if isinstance(sf.get("flow_ir"), dict) else []
            sf_lines.append(
                f"- [{sf.get('layer_code', '02')}] {sf.get('name')} (id={sf.get('id')}, {len(ir_nodes)} 节点) | {sf.get('description') or '未备注'} "
                f"| IN:[{_format_io_list(sf.get('inputs'))}] OUT:[{_format_io_list(sf.get('outputs'))}]"
            )
        logic_nodes: List[str] = []
        for mn in ((main_flow or {}).get("nodes") or []):
            if not isinstance(mn, dict):
                continue
            nk = str(mn.get("node_kind") or "").lower()
            if nk in ("start", "logic"):
                logic_nodes.append(f"- [{mn.get('id')}] kind={nk} type={mn.get('type')} title={mn.get('title')}")
        node_label_map: Dict[str, str] = {}
        for mn in ((main_flow or {}).get("nodes") or []):
            if not isinstance(mn, dict):
                continue
            nid = str(mn.get("id") or "")
            sid = str(mn.get("subflow_id") or "")
            lbl = (sf_by_id.get(sid) or {}).get("name") or mn.get("title") or nid
            if nid:
                node_label_map[nid] = str(lbl)
        edge_lines: List[str] = []
        for e in ((main_flow or {}).get("edges") or []):
            if not isinstance(e, dict):
                continue
            s_raw = str(e.get("source") or e.get("source_subflow_id") or "")
            t_raw = str(e.get("target") or e.get("target_subflow_id") or "")
            src_name = node_label_map.get(s_raw) or (sf_by_id.get(s_raw) or {}).get("name") or s_raw
            tgt_name = node_label_map.get(t_raw) or (sf_by_id.get(t_raw) or {}).get("name") or t_raw
            spin = str(e.get("source_pin") or "EPin_Flow_Out")
            edge_lines.append(f"- {src_name}({spin}) -> {tgt_name} [{e.get('kind', 'flow')}: {e.get('data_contract') or '默认'}]")
        scope_summary = (
            "【Main 主编排真实拓扑摘要】\n"
            + ("\n".join(sf_lines) if sf_lines else "(暂无子流程)")
            + ("\n主干控制节点:\n" + "\n".join(logic_nodes) if logic_nodes else "")
            + ("\n主干完整连线:\n" + "\n".join(edge_lines) if edge_lines else "")
        )
    else:
        if active_subflow:
            ir = active_subflow.get("flow_ir") if isinstance(active_subflow.get("flow_ir"), dict) else {}
            ir_nodes = [n for n in (ir.get("nodes") or []) if isinstance(n, dict)]
            ir_edges = [e for e in (ir.get("edges") or []) if isinstance(e, dict)]
            node_bullets: List[str] = []
            for n in ir_nodes[:30]:
                params = n.get("params") if isinstance(n.get("params"), dict) else {}
                out_v = str(params.get("output_var") or "").strip()
                out_tip = f" out={out_v}" if out_v else ""
                node_bullets.append(f"- [{n.get('id')}] {n.get('type')} | {n.get('title')}{out_tip}")
            edge_arrows = [
                f"{e.get('source')}->{e.get('target')}({e.get('kind', 'flow')})"
                for e in ir_edges[:35]
            ]
            scope_summary = (
                f"【当前子流程】{active_subflow.get('name')} (id={active_subflow.get('id')}, layer={active_subflow.get('layer_code')})\n"
                f"职责: {active_subflow.get('description') or '未填写'} | "
                f"IN:[{_format_io_list(active_subflow.get('inputs'))}] | "
                f"OUT:[{_format_io_list(active_subflow.get('outputs'))}]\n"
                "现有节点:\n" + ("\n".join(node_bullets) if node_bullets else "(仅开始节点)")
                + ("\n现有连线: " + ", ".join(edge_arrows) if edge_arrows else "")
            )
        else:
            scope_summary = "(当前未选中子流程)"

    picked = [str(x).strip() for x in (selected_node_ids or []) if str(x).strip() and str(x).strip() != "start"]
    sel_note = f"\n【框选目标 ID】{', '.join(picked)}" if picked else ""

    hist_lines: List[str] = []
    for msg in (recent_messages or [])[-4:]:
        role = "用户" if msg.get("role") == "user" else "助手"
        c = str(msg.get("content") or "").strip()
        if len(c) > 260:
            c = c[:260] + "..."
        hist_lines.append(f"[{role}] {c}")

    blocks: List[str] = [
        f"项目: {project.get('name', '')} | ProDir: {project.get('pro_dir', '')} | 阶段: {STAGE_LABELS[safe_stage]} | 作用域: {safe_scope}",
        _STAGE_GUIDANCE[safe_stage],
        "【参数键清单】" + (", ".join(cfg_keys) if cfg_keys else "无"),
        "【已有 Python 模块】\n" + ("\n".join(mod_briefs) if mod_briefs else "无"),
        scope_summary + sel_note,
    ]
    env_summary = _format_env_probe_summary(project)
    if env_summary:
        blocks.append("【客户机环境探测摘要】\n" + env_summary)
    if hist_lines:
        blocks.append("【近期对话】\n" + "\n".join(hist_lines))
    if kb_context and kb_context.strip():
        kb_trimmed = kb_context.strip()
        if len(kb_trimmed) > 1600:
            kb_trimmed = kb_trimmed[:1600] + "\n... [知识库摘要已截断]"
        blocks.append("【知识库命中摘要】\n" + kb_trimmed)
    if inline_docs:
        doc_parts: List[str] = []
        used = 0
        for d in inline_docs:
            txt = str(d.get("text") or "")
            remain = max(0, 4000 - used)
            if remain <= 0:
                break
            snippet = txt[:remain] + ("\n...[已截断]" if len(txt) > remain else "")
            used += len(snippet)
            doc_parts.append(f"--- {d.get('name', 'file')} ---\n{snippet}")
        if doc_parts:
            blocks.append("【附件文本摘要】\n" + "\n\n".join(doc_parts))

    blocks.append("【本轮用户请求】\n" + (user_message.strip() or "请分析当前需求与附件。"))
    return "\n\n".join(blocks)
