# -*- coding: utf-8 -*-
"""Flow-to-Doc 多受众交付手册生成器（用户/测试/运维/三合一）与原生 OOXML Word (.docx) 打包器。

严格兼容 Python 3.8（仅使用 typing 泛型，纯标准库，零额外三方包）。
"""

import base64
import datetime
import html
import io
import json
import re
import uuid
import zipfile
from typing import Any, Dict, List, Optional, Tuple
from xml.sax.saxutils import escape as xml_escape

from app.rpa.flow_decompiler import scan_hardcodes
from app.rpa.isearch_project_io import build_native_isearch_project_files
from app.rpa.kb_engine import parse_python_module_header
from app.rpa.prompts import STAGE_LABELS
from app.rpa.skeleton import normalize_config_filename

VALID_MANUAL_TYPES: Tuple[str, ...] = ("user", "test", "ops", "sit")

MANUAL_TYPE_TITLES: Dict[str, str] = {
    "user": "用户使用手册",
    "test": "开发与测试手册",
    "ops": "部署与运维手册",
    "sit": "SIT 测试报告",
}

_LAYER_DESC: Dict[str, str] = {
    "00": "00 层 - 初始化与环境校验",
    "01": "01 层 - 前置数据准备",
    "02": "02 层 - 核心业务流程",
    "98": "98 层 - 后置扩展钩子",
    "99": "99 层 - 全局异常与清理",
}

_USER_NODE_TYPE_LABEL: Dict[str, str] = {
    "code": "执行业务脚本",
    "module_call": "调用业务处理模块",
    "if": "条件分支判断",
    "for": "批量循环处理",
    "while": "条件循环等待",
    "try": "异常保护区间",
    "raise": "异常中断告警",
    "break": "跳出当前循环",
    "continue": "继续下一条",
    "sequence": "顺序执行组",
    "wait": "等待稳定缓冲",
    "log": "记录运行日志",
    "subflow": "调用子流程",
    "cloud_get_var": "读取云端加密凭据",
    "get_screen_lock": "检测屏幕锁屏状态",
    "driver_input": "安全按键唤醒",
    "unlock_screen": "无人值守自动解锁",
    "keyboard": "模拟键盘操作",
    "ui_click_placeholder": "界面鼠标点击",
    "ui_gettext_placeholder": "读取界面文本",
    "ui_settext_placeholder": "填写界面输入框",
    "uia_click": "界面控件点击",
    "uia_gettext": "提取界面控件文本",
    "var_get": "读取流程变量",
    "var_set": "更新流程变量",
    "set_val": "设置变量值",
}


def _md_cell(text: Any) -> str:
    raw = str(text or "").replace("\r", " ").replace("\n", " ").replace("|", "\\|").strip()
    return raw if len(raw) <= 120 else raw[:117] + "..."


def _render_config_ini_text(configs: List[Dict[str, Any]]) -> str:
    ini_items = [c for c in configs if c.get("kind") == "config_ini"]
    if not ini_items:
        return "[general]\n; 暂无 config.ini 配置项\n"
    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for c in ini_items:
        sec = str(c.get("section") or "general").strip() or "general"
        grouped.setdefault(sec, []).append(c)
    blocks: List[str] = []
    for sec, items in grouped.items():
        lines = [f"[{sec}]"]
        for item in items:
            desc = str(item.get("description") or item.get("key_name") or "").strip()
            if desc:
                lines.append(f"; {desc}")
            lines.append(f"{item.get('key_name')} = {item.get('default_value', '')}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + "\n"


def _extract_module_dependencies(docstring: str) -> str:
    for line in (docstring or "").splitlines():
        clean = line.strip()
        if "依赖包" in clean:
            if "：" in clean:
                return clean.split("：", 1)[1].strip()
            if ":" in clean:
                return clean.split(":", 1)[1].strip()
    return "Python 标准库"


def _inline_md_to_html(text: str) -> str:
    escaped = html.escape(text, quote=False)
    escaped = re.sub(r"`([^`\n]+)`", r"<code>\1</code>", escaped)
    escaped = re.sub(r"\*\*([^*]+?)\*\*", r"<strong>\1</strong>", escaped)
    return escaped


def markdown_to_tiptap_html(md_text: str) -> str:
    """将标准 Markdown 转换为与云端笔记 TipTap 3 兼容的干净 HTML。"""
    lines = (md_text or "").replace("\r\n", "\n").splitlines()
    out: List[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if not stripped:
            i += 1
            continue

        if stripped.startswith("```"):
            lang = stripped[3:].strip() or "text"
            code_lines: List[str] = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            if i < len(lines):
                i += 1
            code_escaped = html.escape("\n".join(code_lines))
            out.append(f'<pre><code class="language-{html.escape(lang)}">{code_escaped}</code></pre>')
            continue

        hm = re.match(r"^(#{1,4})\s+(.+)$", stripped)
        if hm:
            lvl = len(hm.group(1))
            out.append(f"<h{lvl}>{_inline_md_to_html(hm.group(2).strip())}</h{lvl}>")
            i += 1
            continue

        if re.match(r"^[-*_]{3,}$", stripped):
            out.append("<hr />")
            i += 1
            continue

        if "|" in stripped and i + 1 < len(lines) and re.match(r"^\|?[\s:|-]+\|[\s:|-]*$", lines[i + 1].strip()):
            def _split_row(row_line: str) -> List[str]:
                s = row_line.strip()
                if s.startswith("|"):
                    s = s[1:]
                if s.endswith("|"):
                    s = s[:-1]
                return [c.strip() for c in s.split("|")]

            headers = _split_row(stripped)
            i += 2
            body_rows: List[List[str]] = []
            while i < len(lines) and "|" in lines[i].strip() and lines[i].strip():
                body_rows.append(_split_row(lines[i]))
                i += 1

            th_html = "".join(f"<th><p>{_inline_md_to_html(h)}</p></th>" for h in headers)
            tr_html_list: List[str] = []
            for r in body_rows:
                tds = "".join(
                    f"<td><p>{_inline_md_to_html(r[idx] if idx < len(r) else '')}</p></td>"
                    for idx in range(len(headers))
                )
                tr_html_list.append(f"<tr>{tds}</tr>")
            out.append(f"<table><thead><tr>{th_html}</tr></thead><tbody>{''.join(tr_html_list)}</tbody></table>")
            continue

        if stripped.startswith(">"):
            q_lines: List[str] = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                q_lines.append(lines[i].strip().lstrip(">").strip())
                i += 1
            q_html = "".join(f"<p>{_inline_md_to_html(q)}</p>" for q in q_lines if q)
            out.append(f"<blockquote>{q_html or '<p></p>'}</blockquote>")
            continue

        if re.match(r"^[-*]\s+", stripped):
            items: List[str] = []
            while i < len(lines) and re.match(r"^[-*]\s+", lines[i].strip()):
                items.append(re.sub(r"^[-*]\s+", "", lines[i].strip()))
                i += 1
            li_html = "".join(f"<li><p>{_inline_md_to_html(it)}</p></li>" for it in items)
            out.append(f"<ul>{li_html}</ul>")
            continue

        if re.match(r"^\d+\.\s+", stripped):
            items = []
            while i < len(lines) and re.match(r"^\d+\.\s+", lines[i].strip()):
                items.append(re.sub(r"^\d+\.\s+", "", lines[i].strip()))
                i += 1
            li_html = "".join(f"<li><p>{_inline_md_to_html(it)}</p></li>" for it in items)
            out.append(f"<ol>{li_html}</ol>")
            continue

        out.append(f"<p>{_inline_md_to_html(stripped)}</p>")
        i += 1

    return "\n".join(out) or "<p></p>"


def _collect_project_facts(
    project: Dict[str, Any],
    subflows: List[Dict[str, Any]],
    configs: List[Dict[str, Any]],
    modules: List[Dict[str, Any]],
    ui_elements: List[Dict[str, Any]],
) -> Dict[str, Any]:
    total_nodes = 0
    pickup_nodes: List[Dict[str, str]] = []
    all_hardcode_warnings: List[Dict[str, Any]] = []
    module_details: List[Dict[str, Any]] = []

    for sf in subflows:
        ir = sf.get("flow_ir") if isinstance(sf.get("flow_ir"), dict) else {}
        nodes = ir.get("nodes") if isinstance(ir.get("nodes"), list) else []
        total_nodes += len(nodes)
        sf_name = str(sf.get("name") or "")
        for node in nodes:
            if not isinstance(node, dict):
                continue
            nid = str(node.get("id") or "")
            ntype = str(node.get("type") or "")
            ntitle = str(node.get("title") or "")
            params = node.get("params") if isinstance(node.get("params"), dict) else {}
            if node.get("needs_pickup") or ntype.endswith("_placeholder"):
                pickup_nodes.append({"subflow": sf_name, "node_id": nid, "type": ntype, "title": ntitle})
            param_str = json.dumps(params, ensure_ascii=False)
            all_hardcode_warnings.extend(scan_hardcodes(param_str, location=f"{sf_name}/{nid}", node_id=nid))

    for mod in modules:
        fname = str(mod.get("filename") or "")
        code = str(mod.get("code") or "")
        header_info = parse_python_module_header(code)
        all_hardcode_warnings.extend(scan_hardcodes(code, location=fname))
        module_details.append(
            {
                "filename": fname,
                "summary": str(mod.get("summary") or "") or str(header_info.get("summary") or ""),
                "code": code,
                "header_info": header_info,
                "dependencies": _extract_module_dependencies(str(header_info.get("docstring") or "")),
            }
        )

    ledger = project.get("requirements_ledger") if isinstance(project.get("requirements_ledger"), dict) else {}
    checklist = [c for c in (ledger.get("checklist") or []) if isinstance(c, dict)]

    return {
        "total_nodes": total_nodes,
        "pickup_nodes": pickup_nodes,
        "hardcode_warnings": all_hardcode_warnings,
        "module_details": module_details,
        "config_ini_text": _render_config_ini_text(configs),
        "checklist": checklist,
        "ui_elements": ui_elements,
    }


def _build_user_manual_md(
    title: str,
    now_str: str,
    project: Dict[str, Any],
    subflows: List[Dict[str, Any]],
    configs: List[Dict[str, Any]],
    facts: Dict[str, Any],
) -> str:
    """精简用户使用手册：只讲清整体运行过程、怎么用、输入什么材料、输出什么材料、注意事项。"""
    proj_name = str(project.get("name") or "未命名 RPA 项目")
    desc = str(project.get("description") or "").strip() or f"自动完成「{proj_name}」的日常业务处理。"
    ini_configs = [c for c in configs if c.get("kind") == "config_ini"]
    cloud_configs = [c for c in configs if c.get("kind") == "cloud_var"]

    active_sfs = [sf for sf in subflows if str(sf.get("layer_code") or "") != "99"]
    lines: List[str] = [
        f"# {title}",
        "",
        f"> 更新日期：{now_str} | 适用对象：业务操作人员",
        "",
        "## 1. 整体运行过程",
        "",
        f"本机器人用于**{desc}** 整体按以下顺序自动执行：",
        "",
    ]
    for idx, sf in enumerate(active_sfs, start=1):
        sf_name = str(sf.get("name") or "")
        sf_desc = str(sf.get("description") or "").strip()
        if not sf_desc:
            ir = sf.get("flow_ir") if isinstance(sf.get("flow_ir"), dict) else {}
            titles = [str(n.get("title") or "") for n in (ir.get("nodes") or [])[:4] if isinstance(n, dict) and n.get("title")]
            sf_desc = "、".join(titles) if titles else "自动处理本阶段业务任务"
        lines.append(f"{idx}. **{sf_name}**：{sf_desc}")
    lines.append(f"{len(active_sfs) + 1}. **异常兜底**：若运行中遇到不可恢复报错，自动清理占用文件并提示人工介入，不会破坏原始数据。")
    lines.append("")

    lines.extend([
        "## 2. 怎么用（操作步骤）",
        "",
        "1. **启动前核对**：确认下方「输入材料」已放入指定目录或邮箱，目标业务软件可正常打开。",
        "2. **检查配置**：打开机器人工作目录下的 `config.ini`，确认当日日期、工作路径或邮件开关符合要求（无需改动任何代码）。",
        "3. **运行机器人**：在艺赛旗机器人客户端点击运行，或等待预设的定时调度自动触发。",
        "4. **查看结果**：运行提示完成后，前往对应输出目录或邮件箱核对最终输出产物。",
        "",
        "## 3. 需要准备的输入材料",
        "",
    ])

    input_items: List[str] = []
    for sf in subflows:
        sf_name = str(sf.get("name") or "")
        for inp in sf.get("inputs") or []:
            if isinstance(inp, dict) and inp.get("name"):
                iname = str(inp.get("name"))
                idesc = str(inp.get("description") or inp.get("desc") or "").strip()
                if iname.startswith("self."):
                    continue
                input_items.append(f"- **{iname}**（来自 {sf_name}）：{idesc or '业务输入参数/文件'}")
    for cfg in ini_configs:
        sec = str(cfg.get("section") or "")
        k = str(cfg.get("key_name") or "")
        dval = str(cfg.get("default_value") or "").strip()
        cdesc = str(cfg.get("description") or "").strip()
        if "path" in sec.lower() or "dir" in k.lower() or "file" in k.lower() or "path" in str(cfg.get("var_type") or "").lower():
            input_items.append(f"- **目录/文件参数 `{k}`**：{cdesc or '工作路径'}（当前示例：`{dval or '需配置'}`）")
    for cv in cloud_configs:
        input_items.append(f"- **账号凭据 `{cv.get('key_name')}`**：需提前在控制台托管填写，用于系统登录或解锁屏")

    if input_items:
        lines.extend(input_items)
    else:
        lines.append("- 按 `config.ini` 指定的工作目录准备当日原始业务单据即可。")
    lines.append("")

    lines.extend([
        "## 4. 产出的输出材料",
        "",
    ])
    output_items: List[str] = []
    for sf in subflows:
        sf_name = str(sf.get("name") or "")
        for outp in sf.get("outputs") or []:
            if isinstance(outp, dict) and outp.get("name"):
                oname = str(outp.get("name"))
                odesc = str(outp.get("description") or outp.get("desc") or "").strip()
                if str(sf.get("layer_code")) == "00":
                    continue
                output_items.append(f"- **{odesc or oname}**（阶段：{sf_name}）")
    if output_items:
        lines.extend(output_items)
    else:
        lines.append("- 自动处理完成后的结果报表/归档文件，以及对应的运行状态日志。")
    lines.append("")

    lines.extend([
        "## 5. 注意事项",
        "",
        "- **运行期间请勿占用输入/输出文件**：在机器人运行过程中不要手动打开正在处理的 Excel / CSV 文件，以免文件锁定导致写入失败。",
        "- **勿随意修改目录结构与文件名规则**：如需调整目录路径或收件人，请在 `config.ini` 中修改后保存。",
        "- **如遇弹窗或报错中断**：请保留屏幕报错画面截图与执行时间，联系技术支持排查，切勿强行反复提交同一批已部分写入的数据。",
        "- **密码统一托管**：所有登录密码请在控制台云端资产中维护，不要明文写入配置文件。",
        "",
    ])
    return "\n".join(lines)


def _build_test_manual_md(
    title: str,
    now_str: str,
    project: Dict[str, Any],
    subflows: List[Dict[str, Any]],
    configs: List[Dict[str, Any]],
    facts: Dict[str, Any],
) -> str:
    proj_name = str(project.get("name") or "未命名 RPA 项目")
    pro_dir = str(project.get("pro_dir") or "")
    stage = str(project.get("stage") or "development")
    stage_label = STAGE_LABELS.get(stage, stage)
    checklist: List[Dict[str, Any]] = facts["checklist"]
    module_details: List[Dict[str, Any]] = facts["module_details"]
    pickup_nodes: List[Dict[str, str]] = facts["pickup_nodes"]
    warnings: List[Dict[str, Any]] = facts["hardcode_warnings"]

    lines: List[str] = [
        f"# {title}",
        "",
        f"> 生成时间：{now_str} | 项目：{proj_name} | ProDir：`{pro_dir}` | 当前阶段：{stage_label}",
        "",
        "## 1. 工程架构与 5 层骨架覆盖度",
        "",
        "| 骨架层级 | 子流程名称 | 节点数 | 验收状态 |",
        "| :--- | :--- | :--- | :--- |",
    ]
    for sf in subflows:
        ir = sf.get("flow_ir") if isinstance(sf.get("flow_ir"), dict) else {}
        nodes = ir.get("nodes") if isinstance(ir.get("nodes"), list) else []
        acc = "已验收通过" if sf.get("acceptance_status") == "verified" else "草稿待测"
        layer_txt = _LAYER_DESC.get(str(sf.get("layer_code") or ""), str(sf.get("layer_code") or ""))
        lines.append(f"| {_md_cell(layer_txt)} | {_md_cell(sf.get('name'))} | {len(nodes)} | {acc} |")
    lines.append("")

    if checklist:
        lines.append("### 企业级需求预审检查基线")
        lines.append("")
        lines.append("| 确认状态 | 验收项 | 工程测试要求 |")
        lines.append("| :--- | :--- | :--- |")
        for item in checklist:
            mark = "已确认" if item.get("checked") else "待核验"
            lines.append(f"| {mark} | {_md_cell(item.get('title'))} | {_md_cell(item.get('desc'))} |")
        lines.append("")

    lines.append("## 2. 自动推导测试用例矩阵（正向 + 分支 + 异常）")
    lines.append("")
    lines.append("| 用例编号 | 关联子流程 / 模块 | 测试场景与类型 | 前置输入 / 触发条件 | 预期断言结果 |")
    lines.append("| :--- | :--- | :--- | :--- | :--- |")

    tc_idx = 1
    for sf in subflows:
        sf_name = str(sf.get("name") or "")
        ir = sf.get("flow_ir") if isinstance(sf.get("flow_ir"), dict) else {}
        nodes = [n for n in (ir.get("nodes") or []) if isinstance(n, dict)]
        if nodes:
            lines.append(
                f"| TC-{tc_idx:02d} | {_md_cell(sf_name)} | 主路径冒烟（正向） | `config.ini` 与云端变量配置有效，前置条件就绪 | 全流程 {len(nodes)} 个节点顺序执行完成，无未捕获异常 |"
            )
            tc_idx += 1
        for node in nodes:
            ntype = str(node.get("type") or "")
            ntitle = str(node.get("title") or node.get("id") or "")
            if ntype == "if":
                lines.append(
                    f"| TC-{tc_idx:02d} | {_md_cell(sf_name)} / {_md_cell(ntitle)} | 分支覆盖（真/假路径） | 分别构造条件为 True 与 False 的输入数据 | 真分支与 `EPin_Sub_Out\\|2` Else 分支均能正确跳转并收敛 |"
                )
                tc_idx += 1
            elif ntype == "try":
                lines.append(
                    f"| TC-{tc_idx:02d} | {_md_cell(sf_name)} / {_md_cell(ntitle)} | 异常捕获（逆向） | 在 Try 体内模拟文件锁定或网络超时报错 | 准确进入 `EPin_Flow_Out2` 异常处理分支并输出中文日志 |"
                )
                tc_idx += 1
            elif ntype in ("module_call", "code"):
                mod_name = str((node.get("params") or {}).get("module_name") or ntitle)
                lines.append(
                    f"| TC-{tc_idx:02d} | {_md_cell(sf_name)} / `{_md_cell(mod_name)}` | 模块契约与异常拦截 | 传入空参数或缺失文件测试 `start_task(params)` | 统一返回 `{{\"status\": False, \"msg\": \"...\"}}`，不静默吞异常 |"
                )
                tc_idx += 1
            elif node.get("needs_pickup") or ntype.endswith("_placeholder"):
                lines.append(
                    f"| TC-{tc_idx:02d} | {_md_cell(sf_name)} / {_md_cell(ntitle)} | UI 拾取控件校验 | 已在设计器完成 UIA 控件拾取并高亮通过 | 控件在目标界面可稳定定位（不依赖坐标偏移） |"
                )
                tc_idx += 1
    lines.append("")

    lines.append("## 3. 子流程节点技术规格明细")
    lines.append("")
    for sf in subflows:
        sf_name = str(sf.get("name") or "")
        ir = sf.get("flow_ir") if isinstance(sf.get("flow_ir"), dict) else {}
        nodes = [n for n in (ir.get("nodes") or []) if isinstance(n, dict)]
        lines.append(f"### {sf_name}")
        lines.append("")
        if not nodes:
            lines.append("- （暂无节点）")
            lines.append("")
            continue
        lines.append("| 节点 ID | 类型 | 标题 | 参数与契约说明 |")
        lines.append("| :--- | :--- | :--- | :--- |")
        for node in nodes:
            params = node.get("params") if isinstance(node.get("params"), dict) else {}
            p_desc = json.dumps(params, ensure_ascii=False) if params else "-"
            lines.append(
                f"| `{_md_cell(node.get('id'))}` | `{_md_cell(node.get('type'))}` | {_md_cell(node.get('title'))} | {_md_cell(p_desc)} |"
            )
        lines.append("")

    lines.append("## 4. Python 模块接口契约与 6 要素校验")
    lines.append("")
    if module_details:
        for mod in module_details:
            hi = mod["header_info"]
            status_txt = "通过" if hi.get("valid") else "待补全: " + "、".join(hi.get("missing_items") or [])
            lines.append(f"### `{mod['filename']}`（规范校验：{status_txt}）")
            lines.append("")
            lines.append(f"- **职责摘要**：{mod['summary'] or '-'}")
            lines.append(f"- **依赖包**：{mod['dependencies']}")
            doc_str = str(hi.get("docstring") or "").strip()
            if doc_str:
                lines.append("")
                lines.append("```text")
                lines.append(doc_str)
                lines.append("```")
            lines.append("")
    else:
        lines.append("- （暂无独立 Python 模块）")
        lines.append("")

    lines.append("## 5. 双层参数账本全量清单 & 设计器拾取清单")
    lines.append("")
    if configs:
        lines.append("| 分类 | Section | 键名 / 变量名 | 类型 | 默认值 / 脱敏 | 说明 |")
        lines.append("| :--- | :--- | :--- | :--- | :--- | :--- |")
        for cfg in configs:
            kind = str(cfg.get("kind") or "")
            val_preview = "••••••（云端加密）" if kind == "cloud_var" else str(cfg.get("default_value") or "")
            lines.append(
                f"| `{_md_cell(kind)}` | {_md_cell(cfg.get('section') or '-')} | `{_md_cell(cfg.get('key_name'))}` | `{_md_cell(cfg.get('var_type') or 'string')}` | {_md_cell(val_preview)} | {_md_cell(cfg.get('description') or '-')} |"
            )
        lines.append("")

    if pickup_nodes:
        lines.append("### 需在艺赛旗设计器中拾取控件的占位节点")
        lines.append("")
        lines.append("| 子流程 | 节点 ID | 类型 | 标题 |")
        lines.append("| :--- | :--- | :--- | :--- |")
        for pn in pickup_nodes:
            lines.append(f"| {_md_cell(pn['subflow'])} | `{_md_cell(pn['node_id'])}` | `{_md_cell(pn['type'])}` | {_md_cell(pn['title'])} |")
        lines.append("")

    lines.append("## 6. 静态硬编码合规审计报告")
    lines.append("")
    lines.append(f"- 共检测到 **{len(warnings)}** 条潜在硬编码告警。")
    if warnings:
        lines.append("")
        lines.append("| 级别 | 位置 | 规则 | 匹配片段 | 整改建议 |")
        lines.append("| :--- | :--- | :--- | :--- | :--- |")
        for w in warnings[:30]:
            lines.append(
                f"| `{_md_cell(w.get('severity'))}` | {_md_cell(w.get('location'))} | {_md_cell(w.get('rule'))} | `{_md_cell(w.get('match'))}` | {_md_cell(w.get('suggestion'))} |"
            )
    lines.append("")
    return "\n".join(lines)


def build_console_assets_todo_md(
    project: Dict[str, Any],
    configs: List[Dict[str, Any]],
) -> str:
    """生成《APA Console 控制平台资产创建与上线切换清单》（供开发者验收后创建云端文件与密码变量）。"""
    from app.rpa.skeleton import normalize_config_filename

    proj_name = str(project.get("name") or "RPA_Project")
    cfg_fname = normalize_config_filename(proj_name, str(project.get("config_filename") or ""))
    cloud_vars = [c for c in (configs or []) if isinstance(c, dict) and c.get("kind") == "cloud_var"]

    lines: List[str] = [
        f"# {proj_name} — APA Console 控制平台资产创建与上线切换清单",
        "",
        "开发与 SIT 测试阶段默认将工程全局变量 `use_console_data` 设为 `False`，所有参数暂读本地 `conf/"
        + cfg_fname
        + "` 与本地测试凭据。",
        "请在正式发布或调度运行前，登录 **APA Console 企业控制平台** 按下表完成创建：",
        "",
        "## 1. 控制平台流程配置文件（资产 > 文件夹 > 流程文件）",
        "",
        f"- **上传文件名（必须一致防止重名）**：`{cfg_fname}`",
        "- **归属类型**：`流程文件`（对应工程名 `" + proj_name + "`）",
        "- **本地来源路径**：`conf/" + cfg_fname + "`（上传前请将 `[mail] send_mode` 按业务核准从 `draft` 调整为 `send`，并检查生产路径与邮箱白名单）",
        "",
        "## 2. 控制平台云端敏感变量/密码（资产 > 变量）",
        "",
    ]
    if cloud_vars:
        lines.extend([
            "| 变量名称（须完全一致） | 建议变量类型 | 允许客户端修改 | 用途说明 |",
            "| :--- | :--- | :--- | :--- |",
        ])
        for cv in cloud_vars:
            vname = str(cv.get("key_name") or "").strip()
            vtype = str(cv.get("var_type") or "password").strip()
            type_label = "密码" if "pass" in vtype.lower() or "pwd" in vtype.lower() else ("Python表达式" if vtype in ("object", "dict") else "文本")
            desc = str(cv.get("description") or "敏感账号/密码凭据").strip()
            lines.append(f"| `{_md_cell(vname)}` | {type_label} (`{vtype}`) | 否 | {_md_cell(desc)} |")
    else:
        lines.append("- 当前项目未声明独立云端密码变量，常规配置已全部放入 `" + cfg_fname + "`。")

    lines.extend([
        "",
        "## 3. 正式切换为控制平台模式",
        "",
        "1. 以上文件与变量全部在 APA Console 建好后，打开工程 `Project.pro`（或在设计器左侧「我的变量 → 全局变量」中）；",
        "2. 将全局变量 **`use_console_data`** 的默认值由 **`False`** 改为 **`True`**；",
        "3. 在设计器点击一次 **运行 (`F5`)** 核验【下载文件】与【获取变量】成功落盘并加载，随后发布至控制台。",
        "",
    ])
    return "\n".join(lines)


def _build_ops_manual_md(
    title: str,
    now_str: str,
    project: Dict[str, Any],
    subflows: List[Dict[str, Any]],
    configs: List[Dict[str, Any]],
    facts: Dict[str, Any],
    kb_pitfalls: Optional[List[Dict[str, Any]]] = None,
) -> str:
    proj_name = str(project.get("name") or "未命名 RPA 项目")
    pro_dir = str(project.get("pro_dir") or "")
    module_details: List[Dict[str, Any]] = facts["module_details"]
    ui_elements: List[Dict[str, Any]] = facts["ui_elements"]
    cloud_vars = [c for c in configs if c.get("kind") == "cloud_var"]
    has_unlock = any(
        n.get("type") in ("unlock_screen", "get_screen_lock", "driver_input")
        for sf in subflows
        for n in ((sf.get("flow_ir") or {}).get("nodes") or [])
        if isinstance(n, dict)
    )

    lines: List[str] = [
        f"# {title}",
        "",
        f"> 生成时间：{now_str} | 适用对象：系统运维 / 现场实施工程师",
        "",
        "## 1. 部署环境与目录清单",
        "",
        f"- **项目名称**：{proj_name}",
        f"- **艺赛旗机器人安装路径 (`ProDir`)**：`{pro_dir}`",
        f"- **子流程数量**：{len(subflows)} 个（遵循 00/01/02/98/99 五层生命周期隔离）",
        f"- **外部 Python 模块数量**：{len(module_details)} 个（位于 `{pro_dir}/codes/modules/`）",
        "",
    ]

    if module_details:
        lines.append("### 需安装的第三方 Python 依赖汇总")
        lines.append("")
        lines.append("| 模块文件 | 依赖库清单 | 模块说明 |")
        lines.append("| :--- | :--- | :--- |")
        for mod in module_details:
            lines.append(f"| `{_md_cell(mod['filename'])}` | {_md_cell(mod['dependencies'])} | {_md_cell(mod['summary'])} |")
        lines.append("")

    lines.append("## 2. 生产参数配置指南")
    lines.append("")
    lines.append("### 2.1 i-Search 控制台云端资产变量（严禁明文落盘）")
    lines.append("")
    if cloud_vars:
        lines.append("| 云端变量名 | 变量类型 | 运维配置说明 |")
        lines.append("| :--- | :--- | :--- |")
        for cv in cloud_vars:
            lines.append(f"| `{_md_cell(cv.get('key_name'))}` | `{_md_cell(cv.get('var_type') or 'password')}` | {_md_cell(cv.get('description') or '请在 i-Search 控制台加密配置')} |")
    else:
        lines.append("- 当前项目未声明独立云端加密资产变量。")
    lines.append("")

    lines.append(f"### 2.2 `conf/{normalize_config_filename(proj_name, str(project.get('config_filename') or ''))}` 生产配置模板")
    lines.append("")
    lines.append("```ini")
    lines.append(facts["config_ini_text"].rstrip())
    lines.append("```")
    lines.append("")
    lines.append(build_console_assets_todo_md(project, configs))

    lines.extend([
        "## 3. 无人值守保障与容错机制",
        "",
        f"- **锁屏唤醒与驱动输入**：{'本项目已集成锁屏检测/自动解锁组件，请确认机器人宿主机已关闭屏保密码二次认证并保持服务自启。' if has_unlock else '当前流程未检测到解锁屏组件，若需夜间无人值守定时触发，建议在 00 层补充 `get_screen_lock` + `unlock_screen` 链路。'}",
        "- **98 层扩展钩子**：所有邮件通知、结果归档与状态推送统一挂载在 `98_后置扩展钩子`，可在 `config.ini` 中动态开关而不改动主业务流程。",
        "- **99 层异常清理**：遇到不可恢复故障时自动进入 `99_全局异常与清理`，确保关闭残留 Excel / Access / 浏览器进程锁并输出中文定位日志。",
        "",
    ])

    if ui_elements:
        lines.append("### UIA 依赖目标窗口清单")
        lines.append("")
        lines.append("| 元素名称 | 目标进程 | 窗口类名 / 标题 | 运维注意事项 |")
        lines.append("| :--- | :--- | :--- | :--- |")
        for el in ui_elements:
            win_info = f"{el.get('window_class') or '-'} / {el.get('window_title') or '-'}"
            lines.append(
                f"| {_md_cell(el.get('name'))} | `{_md_cell(el.get('process_name') or '-')}` | {_md_cell(win_info)} | {_md_cell(el.get('notes') or '-')} |"
            )
        lines.append("")

    lines.append("## 4. 故障应急响应与已知坑点库（L4）")
    lines.append("")
    if kb_pitfalls:
        lines.append("| 经验标题 | 典型报错特征 | 根因定位 | 应急修复步骤 |")
        lines.append("| :--- | :--- | :--- | :--- |")
        for case in kb_pitfalls[:6]:
            c = case.get("content") if isinstance(case.get("content"), dict) else {}
            lines.append(
                f"| {_md_cell(case.get('name'))} | `{_md_cell(c.get('error_pattern'))}` | {_md_cell(c.get('root_cause'))} | {_md_cell(c.get('fix_solution'))} |"
            )
        lines.append("")
    else:
        lines.append("- 当前知识库暂无直接匹配的 L4 故障经验；若线上出现报错，可通过工作台画布右键节点执行「故障局部切片排错」并归档至 L4 知识库。")
        lines.append("")

    lines.extend([
        "## 5. 上线巡检 Checklist",
        "",
        "- [ ] 目标机器已安装所需 Python 依赖包及对应办公客户端（Excel / Access / Outlook 等）。",
        "- [ ] `ProDir` 下 `config.ini` 路径全部使用生产真实路径且可读写。",
        "- [ ] 云端控制台资产变量已完成创建、赋权并实测可取回。",
        "- [ ] 已完成至少 1 次全链路试跑且静态硬编码审计无高危项。",
        "",
    ])
    return "\n".join(lines)


def _build_sit_report_data(
    title: str,
    now_str: str,
    project: Dict[str, Any],
    subflows: List[Dict[str, Any]],
    configs: List[Dict[str, Any]],
    facts: Dict[str, Any],
    kb_pitfalls: Optional[List[Dict[str, Any]]] = None,
    sit_execution: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """构建对标《SIT_测试报告_v2.0.xlsx》7 张工作表的结构化数据。"""
    proj_name = str(project.get("name") or "未命名 RPA 项目")
    pro_dir = str(project.get("pro_dir") or "")
    owner_name = str(project.get("owner_name") or "RPA 项目负责人")
    today_str = datetime.datetime.now().strftime("%Y-%m-%d")

    cloud_vars = [c for c in configs if c.get("kind") == "cloud_var"]
    ini_vars = [c for c in configs if c.get("kind") == "config_ini"]

    # Sheet 1: 说明
    meta = {
        "title": title,
        "basis": f"《{proj_name} 需求确认清单》与标准 5 层 RPA 架构规范",
        "project_name": proj_name,
        "plan_version": "V1.0",
        "owner": owner_name,
        "start_date": today_str,
        "end_date": today_str,
        "env": f"SIT/UAT 测试机 | ProDir: {pro_dir}",
        "acceptance_criteria": "1) 所有主干流程 SIT 用例全部 Pass；2) 无未关闭的高严重度缺陷；3) 无硬编码路径或明文密码，异常不越权操作。",
    }

    # Sheet 2: 前置条件
    preconditions: List[List[str]] = [
        ["PRE-01", f"机器人运行目录 `{pro_dir}` 及读写权限已就绪", "是", "需确认读写权限与杀毒白名单"],
        [
            "PRE-02",
            f"项目 `config.ini` 参数（共 {len(ini_vars)} 项）已按 SIT 环境填写完毕",
            "是",
            "所有路径及邮箱参数不得硬编码",
        ],
        [
            "PRE-03",
            f"i-Search 控制台云端资产变量（{', '.join(str(c.get('key_name')) for c in cloud_vars) or '无'}）已完成授权配置",
            "是" if cloud_vars else "不适用",
            "禁止明文密码落盘",
        ],
        ["PRE-04", "已准备全套正向、边界与异常格式 SIT 测试数据集", "是", "测试前完成脱敏核准"],
    ]

    # Sheet 3: 测试数据
    test_data: List[List[str]] = [
        ["D-01", "正常全量基准数据集", "满足所有子流程校验规则的完整业务样本", "SIT-01, SIT-03", "标准正向全链路数据"],
        ["D-02", "非目标干扰文件样本", "在输入目录混入无关文件名或临时锁文件", "SIT-02", "验证机器人准确忽略无关文件"],
        ["D-03", "缺失/空输入样本", "缺少必备输入文件或关键字段为空", "SIT-02", "验证前置校验阻断并输出中文日志"],
        ["D-04", "异常格式/损坏文件样本", "列数不符、日期不匹配或文件不可读", "SIT-02", "验证异常不重发直接报错告警"],
        ["D-05", "同批次重复触发样本", "使用与 D-01 完全一致的数据重复启动任务", "SIT-05", "验证幂等性防重与断点续跑机制"],
    ]

    # Sheet 4: 测试用例 + Sheet 6: 汇总目录
    test_cases: List[List[str]] = []
    summary_flows: List[Tuple[str, str]] = []
    case_seq = 1

    for idx, sf in enumerate(subflows, start=1):
        flow_code = f"SIT-{idx:02d}"
        sf_name = str(sf.get("name") or f"子流程_{idx}")
        summary_flows.append((flow_code, sf_name))
        sf_desc = str(sf.get("description") or "").strip() or "按子流程定义完成业务动作"
        sf_inputs = ", ".join(str(x.get("name") or "") for x in (sf.get("inputs") or []) if isinstance(x, dict) and x.get("name")) or "上游流程上下文"
        sf_outputs = ", ".join(str(x.get("name") or "") for x in (sf.get("outputs") or []) if isinstance(x, dict) and x.get("name")) or "执行状态与结果日志"
        ir = sf.get("flow_ir") if isinstance(sf.get("flow_ir"), dict) else {}
        nodes = [n for n in (ir.get("nodes") or []) if isinstance(n, dict)]

        # 每个子流程 1 条正向主路径用例
        test_cases.append([
            f"{idx:02d}-1",
            flow_code,
            sf_name,
            f"使用 D-01 基准数据触发「{sf_name}」，输入：{sf_inputs}",
            f"顺利完成「{sf_desc}」，输出：{sf_outputs}，无未捕获异常",
            f"{sf_name} 主干流程",
            "高",
            "",
            "",
            owner_name,
            "",
            "",
            "附执行日志截图",
        ])
        case_seq += 1

        # 按关键分支/异常/拾取节点自动派生细化用例
        sub_idx = 2
        for node in nodes:
            ntype = str(node.get("type") or "")
            ntitle = str(node.get("title") or node.get("id") or "")
            if ntype == "if":
                test_cases.append([
                    f"{idx:02d}-{sub_idx}",
                    flow_code,
                    sf_name,
                    f"构造触发条件「{ntitle}」分别走 True 与 False 分支（使用 D-03/D-04）",
                    "条件为真进入成功分支，条件为假精准跳转 Else 兜底分支且不崩溃",
                    f"{sf_name}/{node.get('id', '')}",
                    "高",
                    "",
                    "",
                    owner_name,
                    "",
                    "",
                    "",
                ])
                sub_idx += 1
            elif ntype == "try" or ntype in ("module_call", "code"):
                test_cases.append([
                    f"{idx:02d}-{sub_idx}",
                    flow_code,
                    sf_name,
                    f"模拟「{ntitle}」入参缺失或文件被占用场景触发异常路径",
                    "返回明确中文错误状态并转入异常处理/99 层清理，不静默吞异常",
                    f"{sf_name}/{node.get('id', '')}",
                    "中",
                    "",
                    "",
                    owner_name,
                    "",
                    "",
                    "",
                ])
                sub_idx += 1
            elif node.get("needs_pickup") or ntype.endswith("_placeholder"):
                test_cases.append([
                    f"{idx:02d}-{sub_idx}",
                    flow_code,
                    sf_name,
                    f"验证 UI 控件「{ntitle}」在设计器拾取后连续运行 3 次稳定性",
                    "目标窗口元素均准确命中，无坐标偏移或超时报错",
                    f"{sf_name}/{node.get('id', '')}",
                    "高",
                    "",
                    "",
                    owner_name,
                    "",
                    "",
                    "需贴 UI 校验截图",
                ])
                sub_idx += 1

    # 增加非功能与安全验收分组
    nfr_code = f"SIT-{len(subflows) + 1:02d}"
    summary_flows.append((nfr_code, "非功能、安全合规与幂等验证"))
    nfr_cases = [
        ("NFR-01", "安全与零硬编码合规检查", "检查项目所有流程参数、config.ini 与 modules/*.py 源码", f"硬编码静态扫描无高危泄露（当前告警 {len(facts['hardcode_warnings'])} 条），凭据全部来自云端资产", "高"),
        ("NFR-02", "无人值守锁屏与异常恢复", "锁定测试机桌面后定时触发或中断重试", "可正常识别锁屏/释放残留锁文件，不产生僵尸进程", "中"),
        ("NFR-03", "同批次幂等防重验证", "使用 D-05 重复触发同一业务日批次任务", "准确识别已处理状态或提示跳过，不重复发送邮件或重复录入", "高"),
    ]
    for idx_n, (spec_ref, title_n, step_n, exp_n, prio_n) in enumerate(nfr_cases, start=1):
        test_cases.append([
            f"{len(subflows) + 1:02d}-{idx_n}",
            nfr_code,
            "非功能、安全合规与幂等验证",
            f"[{title_n}] {step_n}",
            exp_n,
            spec_ref,
            prio_n,
            "",
            "",
            owner_name,
            "",
            "",
            "",
        ])

    # Sheet 5: 缺陷记录（预留 BUG-01 ~ BUG-06 + 已知 L4 风险提示）
    defects: List[List[str]] = []
    for b_idx in range(1, 7):
        if b_idx == 1 and kb_pitfalls:
            c = kb_pitfalls[0].get("content") if isinstance(kb_pitfalls[0].get("content"), dict) else {}
            defects.append([
                f"BUG-{b_idx:02d}",
                "SIT-01",
                f"[历史同类风险预置] {kb_pitfalls[0].get('name', '')}: {c.get('error_pattern', '')}",
                "中",
                owner_name,
                "已预防",
                "待验证",
                str(c.get("fix_solution") or ""),
            ])
        else:
            defects.append([f"BUG-{b_idx:02d}", "", "", "", "", "", "", ""])

    # Sheet 7: 待确认事项
    open_questions: List[List[str]] = []
    q_idx = 1
    for item in facts["checklist"]:
        status_txt = "已确认" if item.get("checked") else "待确认"
        open_questions.append([
            f"Q-{q_idx:02d}",
            f"{item.get('title', '')}：{item.get('desc', '')}",
            "业务团队 / 开发团队",
            status_txt,
        ])
        q_idx += 1
    if facts["pickup_nodes"]:
        open_questions.append([
            f"Q-{q_idx:02d}",
            f"尚有 {len(facts['pickup_nodes'])} 个 UI 占位节点需在目标机器设计器内完成真实控件拾取",
            "RPA 开发工程师",
            "待拾取",
        ])

    # 若存在最近一次实机 SIT 执行结果，则自动回填 Sheet 2 / Sheet 4 / Sheet 5
    if isinstance(sit_execution, dict) and isinstance(sit_execution.get("results"), list):
        probe_rep = project.get("env_probe_report") if isinstance(project.get("env_probe_report"), dict) else {}
        if probe_rep.get("probed_at") and preconditions:
            host_info = probe_rep.get("host") if isinstance(probe_rep.get("host"), dict) else {}
            pro_chk = probe_rep.get("pro_dir_check") if isinstance(probe_rep.get("pro_dir_check"), dict) else {}
            preconditions[0][2] = "是" if pro_chk.get("writable", True) else "否"
            preconditions[0][3] = (
                f"实机探针 {host_info.get('hostname') or '-'} ({probe_rep.get('probed_at')})："
                f"writable={pro_chk.get('writable')}"
            )

        res_list = [r for r in sit_execution["results"] if isinstance(r, dict)]
        by_spec: Dict[str, Dict[str, Any]] = {}
        by_flow: Dict[str, Dict[str, Any]] = {}
        for r in res_list:
            s_ref = str(r.get("spec_ref") or "").strip().lower()
            f_nm = str(r.get("flow_name") or "").strip().lower()
            if s_ref:
                by_spec[s_ref] = r
            if f_nm and f_nm not in by_flow:
                by_flow[f_nm] = r

        auto_defects: List[List[str]] = []
        bug_seq = 1
        exec_date_fallback = str(sit_execution.get("created_at") or now_str)[:10]
        agent_label = str(sit_execution.get("agent_id") or "")
        executor_default = f"AI-Agent({agent_label})" if agent_label else "AI-Agent"

        for tc in test_cases:
            # tc: [0:序號, 1:流程編號, 2:流程名稱, 3:步驟, 4:預期, 5:規格依據, 6:優先級, 7:實際結果, 8:Pass/Fail, 9:測試人, 10:測試日期, 11:缺陷編號, 12:備註]
            spec_k = str(tc[5] or "").strip().lower()
            flow_k = str(tc[2] or "").strip().lower()
            matched: Optional[Dict[str, Any]] = by_spec.get(spec_k) or by_flow.get(flow_k)
            # 主干用例匹配（如 "<sf_name> 主干流程"）
            if not matched and flow_k and f"{flow_k} 主干流程" == spec_k:
                matched = by_flow.get(flow_k)
            if not matched:
                continue

            verdict_raw = str(matched.get("status") or "").strip().lower()
            if verdict_raw in ("pass", "passed", "success", "ok"):
                verdict = "Pass"
            elif verdict_raw in ("blocked", "block"):
                verdict = "Blocked"
            elif verdict_raw in ("fail", "failed", "error", "timeout"):
                verdict = "Fail"
            else:
                verdict = ""

            tc[7] = str(matched.get("actual_result") or "")[:350]
            tc[8] = verdict
            tc[9] = str(matched.get("executor") or executor_default)[:40]
            tc[10] = str(matched.get("executed_at") or exec_date_fallback)[:10]
            ev_names = [str(x) for x in (matched.get("evidence_names") or []) if x]
            if ev_names:
                tc[12] = f"实机证据: {', '.join(ev_names[:6])}"
            if verdict in ("Fail", "Blocked"):
                bug_id = f"BUG-{bug_seq:02d}"
                bug_seq += 1
                tc[11] = bug_id
                auto_defects.append(
                    [
                        bug_id,
                        str(tc[1] or tc[0]),
                        f"[{tc[2]}] {tc[7] or '实机试跑失败'}",
                        "高" if tc[6] == "高" else "中",
                        tc[9],
                        "待修复" if verdict == "Fail" else "阻塞",
                        "待复测",
                        str(matched.get("error_summary") or tc[12] or "")[:200],
                    ]
                )

        if auto_defects:
            padded: List[List[str]] = list(auto_defects)
            for extra_i in range(len(padded) + 1, 7):
                padded.append([f"BUG-{extra_i:02d}", "", "", "", "", "", "", ""])
            defects = padded

    return {
        "meta": meta,
        "preconditions": preconditions,
        "test_data": test_data,
        "test_cases": test_cases,
        "defects": defects,
        "summary_flows": summary_flows,
        "open_questions": open_questions,
        "now_str": now_str,
    }


def _build_sit_report_md(sit_data: Dict[str, Any]) -> str:
    meta = sit_data["meta"]
    lines: List[str] = [
        f"# {meta['title']}",
        "",
        f"> 生成时间：{sit_data['now_str']} | 测试环境：{meta['env']} | 计划版本：{meta['plan_version']}",
        "",
        "## 1. 测试说明与验收标准",
        "",
        f"- **项目名称**：{meta['project_name']}",
        f"- **测试依据**：{meta['basis']}",
        f"- **SIT 负责人**：{meta['owner']}",
        f"- **验收标准**：{meta['acceptance_criteria']}",
        "",
        "## 2. 前置条件",
        "",
        "| 编号 | 前置条件 | 状态 | 备注 |",
        "| :--- | :--- | :--- | :--- |",
    ]
    for row in sit_data["preconditions"]:
        lines.append(f"| `{row[0]}` | {_md_cell(row[1])} | {row[2]} | {_md_cell(row[3])} |")
    lines.append("")

    lines.extend([
        "## 3. 测试数据集规划",
        "",
        "| 数据编号 | 测试文件／数据集 | 关键特征与构造 | 对应用例 | 备注 |",
        "| :--- | :--- | :--- | :--- | :--- |",
    ])
    for row in sit_data["test_data"]:
        lines.append(f"| `{row[0]}` | {_md_cell(row[1])} | {_md_cell(row[2])} | `{row[3]}` | {_md_cell(row[4])} |")
    lines.append("")

    lines.extend([
        f"## 4. SIT 测试用例明细（共 {len(sit_data['test_cases'])} 条）",
        "",
        "| 序号 | 流程编号 | 流程名称 | 测试步骤 | 预期结果 | 优先级 |",
        "| :--- | :--- | :--- | :--- | :--- | :--- |",
    ])
    for row in sit_data["test_cases"]:
        lines.append(f"| {row[0]} | `{row[1]}` | {_md_cell(row[2])} | {_md_cell(row[3])} | {_md_cell(row[4])} | {row[6]} |")
    lines.append("")

    lines.extend([
        "## 5. 结果汇总表（Excel 导出自带自动统计公式与签核栏）",
        "",
        "| 流程编号 | 流程名称 | 用例总数 | Pass | Fail | Blocked | 未执行 | 通过率 |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
    ])
    for code, fname in sit_data["summary_flows"]:
        matched_rows = [tc for tc in sit_data["test_cases"] if tc[1] == code]
        cnt = len(matched_rows)
        p_cnt = sum(1 for tc in matched_rows if tc[8] == "Pass")
        f_cnt = sum(1 for tc in matched_rows if tc[8] == "Fail")
        b_cnt = sum(1 for tc in matched_rows if tc[8] == "Blocked")
        u_cnt = max(0, cnt - p_cnt - f_cnt - b_cnt)
        rate = (float(p_cnt) / float(cnt) * 100.0) if cnt > 0 else 0.0
        lines.append(f"| `{code}` | {_md_cell(fname)} | {cnt} | {p_cnt} | {f_cnt} | {b_cnt} | {u_cnt} | {rate:.1f}% |")
    lines.append("")

    if sit_data["open_questions"]:
        lines.extend([
            "## 6. 待确认事项",
            "",
            "| 编号 | 事项 | 负责人 | 状态 |",
            "| :--- | :--- | :--- | :--- |",
        ])
        for q in sit_data["open_questions"]:
            lines.append(f"| `{q[0]}` | {_md_cell(q[1])} | {q[2]} | {q[3]} |")
        lines.append("")

    return "\n".join(lines)


def _col_letter(idx_1based: int) -> str:
    res = ""
    n = idx_1based
    while n > 0:
        n, rem = divmod(n - 1, 26)
        res = chr(65 + rem) + res
    return res


def _xl_cell(row_idx: int, col_idx: int, val: Any, style_id: int = 0, is_formula: bool = False) -> str:
    ref = f"{_col_letter(col_idx)}{row_idx}"
    if is_formula:
        return f'<c r="{ref}" s="{style_id}"><f>{xml_escape(str(val))}</f></c>'
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return f'<c r="{ref}" s="{style_id}"><v>{val}</v></c>'
    txt = str(val if val is not None else "")
    return f'<c r="{ref}" t="inlineStr" s="{style_id}"><is><t xml:space="preserve">{xml_escape(txt)}</t></is></c>'


def _build_worksheet_xml(
    rows: List[List[Tuple[Any, int, bool]]],
    col_widths: List[int],
    row_heights: Optional[Dict[int, int]] = None,
) -> str:
    cols_xml = "".join(
        f'<col min="{i}" max="{i}" width="{w}" customWidth="1"/>'
        for i, w in enumerate(col_widths, start=1)
    )
    row_parts: List[str] = []
    heights = row_heights or {}
    for r_idx, cells in enumerate(rows, start=1):
        ht = heights.get(r_idx)
        ht_attr = f' ht="{ht}" customHeight="1"' if ht else ""
        cells_xml = "".join(
            _xl_cell(r_idx, c_idx, val, style_id=st, is_formula=is_f)
            for c_idx, (val, st, is_f) in enumerate(cells, start=1)
        )
        row_parts.append(f'<row r="{r_idx}"{ht_attr}>{cells_xml}</row>')
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<cols>{cols_xml}</cols>"
        f"<sheetData>{''.join(row_parts)}</sheetData>"
        "</worksheet>"
    )


def build_sit_report_xlsx_bytes(sit_data: Dict[str, Any]) -> bytes:
    """使用纯 Python 标准库生成 7 张工作表的原生 SIT 测试报告 Excel (.xlsx)，含 COUNTIFS 自动汇总公式。"""
    # Style IDs in xl/styles.xml:
    # 0: Normal wrapped
    # 1: Navy Bold Header (white text, #1E3A5F fill)
    # 2: Title Banner (14pt bold navy, #EBF2FA fill)
    # 3: Section / Key Label (bold, #F1F5F9 fill)
    # 4: Tester Editable Input (#FFF9DB yellow fill, #1D4ED8 blue text)
    # 5: Zebra Light Row (#F8FAFC fill)
    # 6: Bold Total / Summary Row (#EBF2FA fill)
    # 7: Percentage Bold (#EBF2FA fill, 0.0%)

    meta = sit_data["meta"]
    sheet1_rows: List[List[Tuple[Any, int, bool]]] = [
        [(meta["title"], 2, False), ("", 2, False)],
        [("依據", 3, False), (meta["basis"], 0, False)],
        [("項目名稱", 3, False), (meta["project_name"], 0, False)],
        [("計劃版本", 3, False), (meta["plan_version"], 0, False)],
        [("SIT 負責人", 3, False), (meta["owner"], 4, False)],
        [("測試週期（開始）", 3, False), (meta["start_date"], 4, False)],
        [("測試週期（結束）", 3, False), (meta["end_date"], 4, False)],
        [("測試環境", 3, False), (meta["env"], 4, False)],
        [("填寫說明", 2, False), ("", 2, False)],
        [("黃底藍字欄位", 4, False), ("測試人員實際執行時需填寫/選填的欄位（Pass／Fail／Blocked）", 0, False)],
        [("結果匯總表", 3, False), ("已在「結果匯總」工作表內置 COUNTIFS 與通過率公式，修改「測試用例」I 欄即自動匯總。", 0, False)],
        [("驗收標準", 3, False), (meta["acceptance_criteria"], 0, False)],
    ]

    sheet2_rows: List[List[Tuple[Any, int, bool]]] = [
        [("編號", 1, False), ("前置條件", 1, False), ("是否就緒", 1, False), ("備註", 1, False)]
    ] + [
        [(r[0], 3, False), (r[1], 0, False), (r[2], 4, False), (r[3], 0, False)]
        for r in sit_data["preconditions"]
    ]

    sheet3_rows: List[List[Tuple[Any, int, bool]]] = [
        [("數據編號", 1, False), ("測試文件／數據集", 1, False), ("關鍵特徵與構造", 1, False), ("對應用例", 1, False), ("備註", 1, False)]
    ] + [
        [(r[0], 3, False), (r[1], 0, False), (r[2], 0, False), (r[3], 0, False), (r[4], 0, False)]
        for r in sit_data["test_data"]
    ]

    tc_headers = [
        "序號", "流程編號", "流程名稱", "測試步驟", "預期結果",
        "規格依據", "優先級", "實際結果", "Pass/Fail", "測試人",
        "測試日期", "缺陷編號", "備註",
    ]
    sheet4_rows: List[List[Tuple[Any, int, bool]]] = [[(h, 1, False) for h in tc_headers]]
    for idx_tc, r in enumerate(sit_data["test_cases"]):
        base_st = 5 if idx_tc % 2 == 1 else 0
        row_cells: List[Tuple[Any, int, bool]] = []
        for col_i, val in enumerate(r):
            # 實際結果(7), Pass/Fail(8), 測試日期(10), 缺陷編號(11) 用黃底藍字標示待測試填寫
            st = 4 if col_i in (7, 8, 10, 11) else base_st
            row_cells.append((val, st, False))
        sheet4_rows.append(row_cells)

    tc_end_row = max(2, len(sit_data["test_cases"]) + 1)

    defect_headers = ["缺陷編號", "關聯用例", "缺陷描述", "嚴重程度", "負責人", "狀態", "重測結果", "備註"]
    sheet5_rows: List[List[Tuple[Any, int, bool]]] = [[(h, 1, False) for h in defect_headers]] + [
        [(r[i], 3 if i == 0 else 4, False) for i in range(8)]
        for r in sit_data["defects"]
    ]

    # Sheet 6: 結果匯總（含跨表 COUNTIF / COUNTIFS / IFERROR 公式 + 簽核欄）
    sum_headers = ["流程編號", "流程名稱", "用例總數", "Pass", "Fail", "Blocked", "未執行", "通過率", "結論"]
    sheet6_rows: List[List[Tuple[Any, int, bool]]] = [[(h, 1, False) for h in sum_headers]]
    for idx_f, (code, fname) in enumerate(sit_data["summary_flows"], start=2):
        sheet6_rows.append([
            (code, 3, False),
            (fname, 0, False),
            (f"COUNTIF('測試用例'!$B$2:$B${tc_end_row},A{idx_f})", 0, True),
            (f"COUNTIFS('測試用例'!$B$2:$B${tc_end_row},A{idx_f},'測試用例'!$I$2:$I${tc_end_row},\"Pass\")", 0, True),
            (f"COUNTIFS('測試用例'!$B$2:$B${tc_end_row},A{idx_f},'測試用例'!$I$2:$I${tc_end_row},\"Fail\")", 0, True),
            (f"COUNTIFS('測試用例'!$B$2:$B${tc_end_row},A{idx_f},'測試用例'!$I$2:$I${tc_end_row},\"Blocked\")", 0, True),
            (f"C{idx_f}-D{idx_f}-E{idx_f}-F{idx_f}", 0, True),
            (f"IFERROR(D{idx_f}/C{idx_f},0)", 7, True),
            ("", 4, False),
        ])
    sum_last = max(2, len(sit_data["summary_flows"]) + 1)
    sheet6_rows.append([
        ("合計", 6, False),
        ("", 6, False),
        (f"SUM(C2:C{sum_last})", 6, True),
        (f"SUM(D2:D{sum_last})", 6, True),
        (f"SUM(E2:E{sum_last})", 6, True),
        (f"SUM(F2:F{sum_last})", 6, True),
        (f"SUM(G2:G{sum_last})", 6, True),
        (f"IFERROR(D{sum_last + 1}/C{sum_last + 1},0)", 7, True),
        ("", 6, False),
    ])
    sheet6_rows.append([("", 0, False)])
    sheet6_rows.append([("驗收簽核", 2, False), ("", 2, False), ("", 2, False), ("", 2, False)])
    sheet6_rows.append([("角色", 1, False), ("姓名", 1, False), ("簽名", 1, False), ("日期", 1, False)])
    for role in ("業務負責人", "IT 負責人", "合規／資訊安全"):
        sheet6_rows.append([(role, 3, False), ("", 4, False), ("", 4, False), ("", 4, False)])

    sheet7_rows: List[List[Tuple[Any, int, bool]]] = [
        [("編號", 1, False), ("事項", 1, False), ("負責人", 1, False), ("狀態", 1, False)]
    ] + [
        [(q[0], 3, False), (q[1], 0, False), (q[2], 0, False), (q[3], 4, False)]
        for q in (sit_data["open_questions"] or [["Q-01", "暫無待確認事項", "-", "已確認"]])
    ]

    sheets_spec: List[Tuple[str, str]] = [
        ("說明", _build_worksheet_xml(sheet1_rows, [24, 78], {1: 28})),
        ("前置條件", _build_worksheet_xml(sheet2_rows, [12, 56, 12, 34], {1: 24})),
        ("測試數據", _build_worksheet_xml(sheet3_rows, [12, 28, 44, 18, 28], {1: 24})),
        ("測試用例", _build_worksheet_xml(sheet4_rows, [10, 12, 26, 44, 46, 16, 10, 18, 12, 14, 14, 14, 22], {1: 26})),
        ("缺陷記錄", _build_worksheet_xml(sheet5_rows, [12, 14, 46, 12, 14, 12, 12, 28], {1: 24})),
        ("結果匯總", _build_worksheet_xml(sheet6_rows, [14, 30, 12, 10, 10, 10, 10, 12, 20], {1: 24})),
        ("待確認事項", _build_worksheet_xml(sheet7_rows, [12, 60, 22, 14], {1: 24})),
    ]

    xl_styles_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<numFmts count="1"><numFmt numFmtId="164" formatCode="0.0%"/></numFmts>'
        '<fonts count="5">'
        '<font><sz val="10"/><color rgb="FF1F2937"/><name val="Microsoft YaHei"/></font>'
        '<font><b/><sz val="10"/><color rgb="FFFFFFFF"/><name val="Microsoft YaHei"/></font>'
        '<font><b/><sz val="12"/><color rgb="FF1E3A5F"/><name val="Microsoft YaHei"/></font>'
        '<font><b/><sz val="10"/><color rgb="FF1E3A5F"/><name val="Microsoft YaHei"/></font>'
        '<font><sz val="10"/><color rgb="FF1D4ED8"/><name val="Microsoft YaHei"/></font>'
        '</fonts>'
        '<fills count="7">'
        '<fill><patternFill patternType="none"/></fill>'
        '<fill><patternFill patternType="gray125"/></fill>'
        '<fill><patternFill patternType="solid"><fgColor rgb="FF1E3A5F"/></patternFill></fill>'
        '<fill><patternFill patternType="solid"><fgColor rgb="FFEBF2FA"/></patternFill></fill>'
        '<fill><patternFill patternType="solid"><fgColor rgb="FFF1F5F9"/></patternFill></fill>'
        '<fill><patternFill patternType="solid"><fgColor rgb="FFFFF9DB"/></patternFill></fill>'
        '<fill><patternFill patternType="solid"><fgColor rgb="FFF8FAFC"/></patternFill></fill>'
        '</fills>'
        '<borders count="2">'
        '<border><left/><right/><top/><bottom/><diagonal/></border>'
        '<border>'
        '<left style="thin"><color rgb="FFCBD5E1"/></left>'
        '<right style="thin"><color rgb="FFCBD5E1"/></right>'
        '<top style="thin"><color rgb="FFCBD5E1"/></top>'
        '<bottom style="thin"><color rgb="FFCBD5E1"/></bottom>'
        '<diagonal/></border>'
        '</borders>'
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        '<cellXfs count="8">'
        '<xf numFmtId="0" fontId="0" fillId="0" borderId="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" wrapText="1"/></xf>'
        '<xf numFmtId="0" fontId="1" fillId="2" borderId="1" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>'
        '<xf numFmtId="0" fontId="2" fillId="3" borderId="1" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" wrapText="1"/></xf>'
        '<xf numFmtId="0" fontId="3" fillId="4" borderId="1" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" wrapText="1"/></xf>'
        '<xf numFmtId="0" fontId="4" fillId="5" borderId="1" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" wrapText="1"/></xf>'
        '<xf numFmtId="0" fontId="0" fillId="6" borderId="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" wrapText="1"/></xf>'
        '<xf numFmtId="0" fontId="3" fillId="3" borderId="1" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" wrapText="1"/></xf>'
        '<xf numFmtId="164" fontId="3" fillId="3" borderId="1" applyNumberFormat="1" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="right" vertical="center"/></xf>'
        '</cellXfs>'
        '</styleSheet>'
    )

    wb_sheets_xml = "".join(
        f'<sheet name="{xml_escape(name)}" sheetId="{idx}" r:id="rId{idx}"/>'
        for idx, (name, _) in enumerate(sheets_spec, start=1)
    )
    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f"<sheets>{wb_sheets_xml}</sheets>"
        "</workbook>"
    )

    wb_rels = "".join(
        f'<Relationship Id="rId{idx}" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
        f'Target="worksheets/sheet{idx}.xml"/>'
        for idx in range(1, len(sheets_spec) + 1)
    ) + (
        f'<Relationship Id="rId{len(sheets_spec) + 1}" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
        'Target="styles.xml"/>'
    )
    wb_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{wb_rels}</Relationships>'
    )

    ct_overrides = "".join(
        f'<Override PartName="/xl/worksheets/sheet{idx}.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        for idx in range(1, len(sheets_spec) + 1)
    )
    content_types_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/styles.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        f"{ct_overrides}</Types>"
    )

    root_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="xl/workbook.xml"/>'
        "</Relationships>"
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types_xml.encode("utf-8"))
        zf.writestr("_rels/.rels", root_rels_xml.encode("utf-8"))
        zf.writestr("xl/workbook.xml", workbook_xml.encode("utf-8"))
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels_xml.encode("utf-8"))
        zf.writestr("xl/styles.xml", xl_styles_xml.encode("utf-8"))
        for idx, (_, sheet_xml) in enumerate(sheets_spec, start=1):
            zf.writestr(f"xl/worksheets/sheet{idx}.xml", sheet_xml.encode("utf-8"))
    return buf.getvalue()


def generate_project_manual(
    project: Dict[str, Any],
    subflows: List[Dict[str, Any]],
    configs: List[Dict[str, Any]],
    modules: List[Dict[str, Any]],
    ui_elements: List[Dict[str, Any]],
    kb_pitfalls: Optional[List[Dict[str, Any]]] = None,
    include_module_code_pages: bool = True,
    custom_title: Optional[str] = None,
    manual_type: str = "user",
    sit_execution: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """根据项目真实 IR / 模块 / 参数账本生成分受众（用户 / 测试 / 运维 / SIT 报告）交付物。"""
    mtype = (manual_type or "user").strip().lower()
    if mtype == "all":
        mtype = "test"
    if mtype not in VALID_MANUAL_TYPES:
        mtype = "user"

    proj_name = str(project.get("name") or "未命名 RPA 项目")
    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    facts = _collect_project_facts(project, subflows, configs, modules, ui_elements)

    base_label = MANUAL_TYPE_TITLES.get(mtype, "用户使用手册")
    manual_title = (custom_title or "").strip() or f"{proj_name} - {base_label}"
    sit_data: Optional[Dict[str, Any]] = None

    if mtype == "user":
        manual_markdown = _build_user_manual_md(manual_title, now_str, project, subflows, configs, facts)
    elif mtype == "test":
        manual_markdown = _build_test_manual_md(manual_title, now_str, project, subflows, configs, facts)
    elif mtype == "ops":
        manual_markdown = _build_ops_manual_md(manual_title, now_str, project, subflows, configs, facts, kb_pitfalls=kb_pitfalls)
    else:
        sit_data = _build_sit_report_data(
            manual_title,
            now_str,
            project,
            subflows,
            configs,
            facts,
            kb_pitfalls=kb_pitfalls,
            sit_execution=sit_execution,
        )
        manual_markdown = _build_sit_report_md(sit_data)

    manual_html = markdown_to_tiptap_html(manual_markdown)

    code_pages: List[Dict[str, Any]] = [
        {
            "id": f"pg_doc_{uuid.uuid4().hex[:10]}",
            "title": base_label,
            "pageType": "note",
            "language": "markdown",
            "code": manual_markdown,
            "blocks": [],
            "richContent": manual_html,
        }
    ]

    if mtype in ("ops", "test"):
        code_pages.append({
            "id": f"pg_ini_{uuid.uuid4().hex[:10]}",
            "title": "config.ini 模板",
            "pageType": "code",
            "language": "ini",
            "code": facts["config_ini_text"],
            "blocks": [],
        })

    if include_module_code_pages and mtype in ("test", "ops"):
        for mod in modules:
            code_pages.append({
                "id": f"pg_py_{uuid.uuid4().hex[:10]}",
                "title": str(mod.get("filename") or "module.py"),
                "pageType": "code",
                "language": "python",
                "code": str(mod.get("code") or ""),
                "blocks": [],
            })

    return {
        "manual_type": mtype,
        "title": manual_title,
        "manual_markdown": manual_markdown,
        "manual_html": manual_html,
        "code_pages": code_pages,
        "config_ini_text": facts["config_ini_text"],
        "sit_data": sit_data,
        "stats": {
            "subflow_count": len(subflows),
            "node_count": facts["total_nodes"],
            "module_count": len(modules),
            "config_count": len(configs),
            "pickup_count": len(facts["pickup_nodes"]),
            "hardcode_warning_count": len(facts["hardcode_warnings"]),
        },
    }


# ==============================================================================
# 原生 OOXML Word (.docx) 编译渲染器（彻底消除原始 Markdown 符号）
# ==============================================================================

_INLINE_DOCX_RE = re.compile(
    r"(`[^`\n]+`|\[[^\]\n]+\]\([^)\s]+\)|\*\*\*[^*\n]+?\*\*\*|\*\*[^*\n]+?\*\*|~~[^~\n]+?~~|\*[^*\n]+?\*)"
)


def _unescape_md_text(text: str) -> str:
    return (text or "").replace("\\|", "|")


def _make_docx_run(
    text: str,
    bold: bool = False,
    italic: bool = False,
    strike: bool = False,
    underline: bool = False,
    code_style: bool = False,
    size_half_pt: Optional[int] = None,
    color_hex: Optional[str] = None,
) -> str:
    clean = xml_escape(_unescape_md_text(text))
    rpr_parts: List[str] = []
    if code_style:
        rpr_parts.append('<w:rFonts w:ascii="Consolas" w:hAnsi="Consolas" w:cs="Consolas"/>')
        rpr_parts.append('<w:shd w:val="clear" w:color="auto" w:fill="F1F5F9"/>')
        if not color_hex:
            color_hex = "1D4ED8"
    if bold:
        rpr_parts.append("<w:b/>")
    if italic:
        rpr_parts.append("<w:i/>")
    if strike:
        rpr_parts.append("<w:strike/>")
    if underline:
        rpr_parts.append('<w:u w:val="single"/>')
    if color_hex:
        rpr_parts.append(f'<w:color w:val="{color_hex}"/>')
    if size_half_pt is not None:
        rpr_parts.append(f'<w:sz w:val="{size_half_pt}"/><w:szCs w:val="{size_half_pt}"/>')

    rpr_xml = f"<w:rPr>{''.join(rpr_parts)}</w:rPr>" if rpr_parts else ""
    return f'<w:r>{rpr_xml}<w:t xml:space="preserve">{clean}</w:t></w:r>'


def _inline_md_to_docx_runs(
    text: str,
    base_bold: bool = False,
    base_size: Optional[int] = None,
    base_color: Optional[str] = None,
) -> str:
    src = text or ""
    runs: List[str] = []
    last_idx = 0
    for m in _INLINE_DOCX_RE.finditer(src):
        if m.start() > last_idx:
            runs.append(
                _make_docx_run(
                    src[last_idx : m.start()],
                    bold=base_bold,
                    size_half_pt=base_size,
                    color_hex=base_color,
                )
            )
        token = m.group(0)
        if token.startswith("`") and token.endswith("`") and len(token) >= 2:
            runs.append(
                _make_docx_run(
                    token[1:-1],
                    bold=base_bold,
                    code_style=True,
                    size_half_pt=max(18, (base_size or 21) - 1),
                )
            )
        elif token.startswith("["):
            lm = re.match(r"^\[([^\]]+)\]\(([^)]+)\)$", token)
            if lm:
                runs.append(
                    _make_docx_run(
                        lm.group(1),
                        bold=base_bold,
                        underline=True,
                        size_half_pt=base_size,
                        color_hex="2563EB",
                    )
                )
            else:
                runs.append(_make_docx_run(token, bold=base_bold, size_half_pt=base_size, color_hex=base_color))
        elif token.startswith("***") and token.endswith("***") and len(token) > 6:
            runs.append(
                _make_docx_run(
                    token[3:-3],
                    bold=True,
                    italic=True,
                    size_half_pt=base_size,
                    color_hex=base_color,
                )
            )
        elif token.startswith("**") and token.endswith("**") and len(token) > 4:
            runs.append(
                _make_docx_run(
                    token[2:-2],
                    bold=True,
                    size_half_pt=base_size,
                    color_hex=base_color,
                )
            )
        elif token.startswith("~~") and token.endswith("~~") and len(token) > 4:
            runs.append(
                _make_docx_run(
                    token[2:-2],
                    bold=base_bold,
                    strike=True,
                    size_half_pt=base_size,
                    color_hex=base_color,
                )
            )
        elif token.startswith("*") and token.endswith("*") and len(token) > 2:
            runs.append(
                _make_docx_run(
                    token[1:-1],
                    bold=base_bold,
                    italic=True,
                    size_half_pt=base_size,
                    color_hex=base_color,
                )
            )
        else:
            runs.append(_make_docx_run(token, bold=base_bold, size_half_pt=base_size, color_hex=base_color))
        last_idx = m.end()

    if last_idx < len(src):
        runs.append(_make_docx_run(src[last_idx:], bold=base_bold, size_half_pt=base_size, color_hex=base_color))
    return "".join(runs) or _make_docx_run("", bold=base_bold, size_half_pt=base_size, color_hex=base_color)


def _split_md_table_row(line: str) -> List[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    cells: List[str] = []
    cur: List[str] = []
    idx = 0
    while idx < len(s):
        if s[idx] == "\\" and idx + 1 < len(s) and s[idx + 1] == "|":
            cur.append("|")
            idx += 2
        elif s[idx] == "|":
            cells.append("".join(cur).strip())
            cur = []
            idx += 1
        else:
            cur.append(s[idx])
            idx += 1
    cells.append("".join(cur).strip())
    return cells


def _is_md_table_sep(line: str) -> bool:
    s = line.strip()
    if "|" not in s or "-" not in s:
        return False
    cells = _split_md_table_row(s)
    if not cells:
        return False
    return all(bool(re.match(r"^:?-{3,}:?$", c)) for c in cells)


def _build_docx_table(headers: List[str], rows: List[List[str]]) -> str:
    col_cnt = max(1, len(headers))
    col_w = int(9000 / col_cnt)
    grid_cols = "".join(f'<w:gridCol w:w="{col_w}"/>' for _ in range(col_cnt))
    tbl_borders = (
        '<w:tblBorders>'
        '<w:top w:val="single" w:sz="6" w:space="0" w:color="CBD5E1"/>'
        '<w:left w:val="single" w:sz="6" w:space="0" w:color="CBD5E1"/>'
        '<w:bottom w:val="single" w:sz="6" w:space="0" w:color="CBD5E1"/>'
        '<w:right w:val="single" w:sz="6" w:space="0" w:color="CBD5E1"/>'
        '<w:insideH w:val="single" w:sz="4" w:space="0" w:color="E2E8F0"/>'
        '<w:insideV w:val="single" w:sz="4" w:space="0" w:color="E2E8F0"/>'
        '</w:tblBorders>'
    )
    tbl_cell_mar = (
        '<w:tblCellMar>'
        '<w:top w:w="90" w:type="dxa"/>'
        '<w:left w:w="120" w:type="dxa"/>'
        '<w:bottom w:w="90" w:type="dxa"/>'
        '<w:right w:w="120" w:type="dxa"/>'
        '</w:tblCellMar>'
    )

    tr_xml_list: List[str] = []
    # 表头行
    th_cells: List[str] = []
    for h_txt in headers:
        runs = _inline_md_to_docx_runs(h_txt, base_bold=True, base_size=19, base_color="1E3A5F")
        th_cells.append(
            f'<w:tc><w:tcPr><w:tcW w:w="{col_w}" w:type="dxa"/>'
            '<w:shd w:val="clear" w:color="auto" w:fill="EBF2FA"/>'
            '<w:vAlign w:val="center"/></w:tcPr>'
            f'<w:p><w:pPr><w:spacing w:before="20" w:after="20"/></w:pPr>{runs}</w:p></w:tc>'
        )
    tr_xml_list.append(f"<w:tr><w:trPr><w:tblHeader/><w:cantSplit/></w:trPr>{''.join(th_cells)}</w:tr>")

    # 数据行（斑马纹）
    for r_idx, row in enumerate(rows):
        fill = "F8FAFC" if r_idx % 2 == 1 else "FFFFFF"
        td_cells: List[str] = []
        for c_idx in range(col_cnt):
            cell_txt = row[c_idx] if c_idx < len(row) else ""
            runs = _inline_md_to_docx_runs(cell_txt, base_bold=False, base_size=18, base_color="1F2937")
            td_cells.append(
                f'<w:tc><w:tcPr><w:tcW w:w="{col_w}" w:type="dxa"/>'
                f'<w:shd w:val="clear" w:color="auto" w:fill="{fill}"/>'
                '<w:vAlign w:val="top"/></w:tcPr>'
                f'<w:p><w:pPr><w:spacing w:before="20" w:after="20"/></w:pPr>{runs}</w:p></w:tc>'
            )
        tr_xml_list.append(f"<w:tr><w:trPr><w:cantSplit/></w:trPr>{''.join(td_cells)}</w:tr>")

    return (
        "<w:tbl>"
        f'<w:tblPr><w:tblW w:w="5000" w:type="pct"/>{tbl_borders}{tbl_cell_mar}</w:tblPr>'
        f"<w:tblGrid>{grid_cols}</w:tblGrid>"
        f"{''.join(tr_xml_list)}"
        "</w:tbl>"
        '<w:p><w:pPr><w:spacing w:before="0" w:after="80"/></w:pPr></w:p>'
    )


def _build_docx_code_box(lang: str, code_lines: List[str]) -> str:
    runs: List[str] = []
    if lang:
        runs.append(_make_docx_run(f"[{lang}]", bold=True, size_half_pt=16, color_hex="64748B"))
        runs.append("<w:r><w:br/></w:r>")
    for idx, ln in enumerate(code_lines):
        if idx > 0:
            runs.append("<w:r><w:br/></w:r>")
        runs.append(
            f'<w:r><w:rPr><w:rFonts w:ascii="Consolas" w:hAnsi="Consolas" w:cs="Consolas"/>'
            f'<w:color w:val="1E293B"/><w:sz w:val="18"/><w:szCs w:val="18"/></w:rPr>'
            f'<w:t xml:space="preserve">{xml_escape(ln)}</w:t></w:r>'
        )
    return (
        "<w:p><w:pPr>"
        '<w:pBdr>'
        '<w:top w:val="single" w:sz="4" w:space="6" w:color="CBD5E1"/>'
        '<w:left w:val="single" w:sz="4" w:space="8" w:color="CBD5E1"/>'
        '<w:bottom w:val="single" w:sz="4" w:space="6" w:color="CBD5E1"/>'
        '<w:right w:val="single" w:sz="4" w:space="8" w:color="CBD5E1"/>'
        '</w:pBdr>'
        '<w:shd w:val="clear" w:color="auto" w:fill="F6F8FA"/>'
        '<w:ind w:left="120" w:right="120"/>'
        '<w:spacing w:before="80" w:after="120" w:line="260" w:lineRule="auto"/>'
        f"</w:pPr>{''.join(runs)}</w:p>"
    )


def _build_docx_blockquote(q_lines: List[str]) -> str:
    runs: List[str] = []
    for idx, q in enumerate(q_lines):
        if idx > 0:
            runs.append("<w:r><w:br/></w:r>")
        runs.append(_inline_md_to_docx_runs(q, base_bold=False, base_size=20, base_color="1E3A8A"))
    return (
        "<w:p><w:pPr>"
        '<w:pBdr><w:left w:val="single" w:sz="18" w:space="10" w:color="3B82F6"/></w:pBdr>'
        '<w:shd w:val="clear" w:color="auto" w:fill="F0F7FF"/>'
        '<w:ind w:left="180" w:right="120"/>'
        '<w:spacing w:before="80" w:after="100" w:line="280" w:lineRule="auto"/>'
        f"</w:pPr>{''.join(runs)}</w:p>"
    )


def build_minimal_docx_bytes(title: str, markdown_text: str) -> bytes:
    """将 Markdown 彻底编译为原生 Word OOXML (.docx)：含真实样式标题、有框表格、代码块与加粗/行内代码格式。"""
    body_xml: List[str] = []

    # 封面标题段落
    body_xml.append(
        "<w:p><w:pPr><w:pStyle w:val=\"Title\"/></w:pPr>"
        f"{_make_docx_run(title, bold=True, size_half_pt=36, color_hex='1E3A5F')}</w:p>"
    )

    lines = (markdown_text or "").replace("\r\n", "\n").splitlines()
    i = 0
    skipped_first_h1 = False
    while i < len(lines):
        raw_line = lines[i]
        stripped = raw_line.strip()
        if not stripped:
            i += 1
            continue

        # 1. 围栏代码块
        if stripped.startswith("```"):
            lang = stripped[3:].strip()
            code_lines: List[str] = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            if i < len(lines):
                i += 1
            body_xml.append(_build_docx_code_box(lang, code_lines))
            continue

        # 2. 标题 # ~ ####
        hm = re.match(r"^(#{1,4})\s+(.+)$", stripped)
        if hm:
            lvl = len(hm.group(1))
            heading_text = hm.group(2).replace("#", "").strip()
            i += 1
            if lvl == 1 and not skipped_first_h1 and heading_text == title.strip():
                skipped_first_h1 = True
                continue
            style_id = f"Heading{lvl}"
            size_map = {1: 30, 2: 26, 3: 23, 4: 21}
            color_map = {1: "1E3A5F", 2: "1D4ED8", 3: "1E40AF", 4: "374151"}
            runs = _inline_md_to_docx_runs(
                heading_text,
                base_bold=True,
                base_size=size_map.get(lvl, 22),
                base_color=color_map.get(lvl, "1E3A5F"),
            )
            body_xml.append(f'<w:p><w:pPr><w:pStyle w:val="{style_id}"/></w:pPr>{runs}</w:p>')
            continue

        # 3. 分隔线
        if re.match(r"^[-*_]{3,}$", stripped):
            body_xml.append(
                '<w:p><w:pPr><w:pBdr><w:bottom w:val="single" w:sz="6" w:space="1" w:color="CBD5E1"/></w:pBdr>'
                '<w:spacing w:before="80" w:after="120"/></w:pPr></w:p>'
            )
            i += 1
            continue

        # 4. GFM 表格 -> 原生 <w:tbl>
        if "|" in stripped and i + 1 < len(lines) and _is_md_table_sep(lines[i + 1]):
            headers = _split_md_table_row(stripped)
            i += 2
            t_rows: List[List[str]] = []
            while i < len(lines) and "|" in lines[i].strip() and lines[i].strip():
                t_rows.append(_split_md_table_row(lines[i]))
                i += 1
            body_xml.append(_build_docx_table(headers, t_rows))
            continue

        # 5. 引用块 -> 蓝色左边框提示块
        if stripped.startswith(">"):
            q_lines: List[str] = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                q_txt = lines[i].strip().lstrip(">").strip()
                if q_txt:
                    q_lines.append(q_txt)
                i += 1
            if q_lines:
                body_xml.append(_build_docx_blockquote(q_lines))
            continue

        # 6. 复选框 / 无序 / 有序列表
        task_m = re.match(r"^[-*+]\s+\[([ xX])\]\s+(.*)$", stripped)
        ul_m = re.match(r"^[-*+]\s+(.*)$", stripped)
        ol_m = re.match(r"^(\d+)\.\s+(.*)$", stripped)
        if task_m or ul_m or ol_m:
            if task_m:
                prefix = "☑  " if task_m.group(1).lower() == "x" else "☐  "
                item_txt = task_m.group(2).strip()
            elif ul_m:
                prefix = "•  "
                item_txt = ul_m.group(1).strip()
            else:
                prefix = f"{ol_m.group(1)}.  " if ol_m else "•  "
                item_txt = ol_m.group(2).strip() if ol_m else stripped
            runs = _make_docx_run(prefix, bold=True, size_half_pt=21, color_hex="2563EB") + _inline_md_to_docx_runs(
                item_txt, base_bold=False, base_size=21, base_color="1F2937"
            )
            body_xml.append(
                "<w:p><w:pPr>"
                '<w:ind w:left="360" w:hanging="220"/>'
                '<w:spacing w:before="30" w:after="60" w:line="280" w:lineRule="auto"/>'
                f"</w:pPr>{runs}</w:p>"
            )
            i += 1
            continue

        # 7. 普通正文段落
        runs = _inline_md_to_docx_runs(stripped, base_bold=False, base_size=21, base_color="1F2937")
        body_xml.append(
            "<w:p><w:pPr>"
            '<w:spacing w:before="40" w:after="80" w:line="300" w:lineRule="auto"/>'
            f"</w:pPr>{runs}</w:p>"
        )
        i += 1

    styles_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:docDefaults><w:rPrDefault><w:rPr>'
        '<w:rFonts w:ascii="Calibri" w:eastAsia="Microsoft YaHei" w:hAnsi="Calibri" w:cs="Calibri"/>'
        '<w:color w:val="1F2937"/><w:sz w:val="21"/><w:szCs w:val="21"/>'
        '</w:rPr></w:rPrDefault></w:docDefaults>'
        '<w:style w:type="paragraph" w:default="1" w:styleId="Normal">'
        '<w:name w:val="Normal"/><w:qFormat/>'
        '<w:pPr><w:spacing w:before="40" w:after="80" w:line="300" w:lineRule="auto"/></w:pPr>'
        '</w:style>'
        '<w:style w:type="paragraph" w:styleId="Title">'
        '<w:name w:val="Title"/><w:basedOn w:val="Normal"/><w:qFormat/>'
        '<w:pPr><w:spacing w:before="120" w:after="160"/>'
        '<w:pBdr><w:bottom w:val="single" w:sz="12" w:space="6" w:color="1D4ED8"/></w:pBdr></w:pPr>'
        '<w:rPr><w:b/><w:color w:val="1E3A5F"/><w:sz w:val="36"/><w:szCs w:val="36"/></w:rPr>'
        '</w:style>'
        '<w:style w:type="paragraph" w:styleId="Heading1">'
        '<w:name w:val="heading 1"/><w:basedOn w:val="Normal"/><w:qFormat/>'
        '<w:pPr><w:keepNext/><w:spacing w:before="220" w:after="100"/>'
        '<w:pBdr><w:bottom w:val="single" w:sz="6" w:space="4" w:color="CBD5E1"/></w:pBdr></w:pPr>'
        '<w:rPr><w:b/><w:color w:val="1E3A5F"/><w:sz w:val="30"/><w:szCs w:val="30"/></w:rPr>'
        '</w:style>'
        '<w:style w:type="paragraph" w:styleId="Heading2">'
        '<w:name w:val="heading 2"/><w:basedOn w:val="Normal"/><w:qFormat/>'
        '<w:pPr><w:keepNext/><w:spacing w:before="180" w:after="80"/></w:pPr>'
        '<w:rPr><w:b/><w:color w:val="1D4ED8"/><w:sz w:val="26"/><w:szCs w:val="26"/></w:rPr>'
        '</w:style>'
        '<w:style w:type="paragraph" w:styleId="Heading3">'
        '<w:name w:val="heading 3"/><w:basedOn w:val="Normal"/><w:qFormat/>'
        '<w:pPr><w:keepNext/><w:spacing w:before="140" w:after="60"/></w:pPr>'
        '<w:rPr><w:b/><w:color w:val="1E40AF"/><w:sz w:val="23"/><w:szCs w:val="23"/></w:rPr>'
        '</w:style>'
        '<w:style w:type="paragraph" w:styleId="Heading4">'
        '<w:name w:val="heading 4"/><w:basedOn w:val="Normal"/><w:qFormat/>'
        '<w:pPr><w:keepNext/><w:spacing w:before="100" w:after="40"/></w:pPr>'
        '<w:rPr><w:b/><w:color w:val="374151"/><w:sz w:val="21"/><w:szCs w:val="21"/></w:rPr>'
        '</w:style>'
        '</w:styles>'
    )

    document_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{''.join(body_xml)}"
        '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
        '<w:pgMar w:top="1134" w:right="1134" w:bottom="1134" w:left="1134"/></w:sectPr>'
        "</w:body></w:document>"
    )

    content_types_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        '<Override PartName="/word/styles.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
        "</Types>"
    )

    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/>'
        "</Relationships>"
    )

    doc_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
        'Target="styles.xml"/>'
        "</Relationships>"
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types_xml.encode("utf-8"))
        zf.writestr("_rels/.rels", rels_xml.encode("utf-8"))
        zf.writestr("word/_rels/document.xml.rels", doc_rels_xml.encode("utf-8"))
        zf.writestr("word/styles.xml", styles_xml.encode("utf-8"))
        zf.writestr("word/document.xml", document_xml.encode("utf-8"))
    return buf.getvalue()


def _safe_zip_stem(raw: str, fallback: str = "RPA_Project") -> str:
    cleaned = "".join(ch if ch not in '<>:"/\\|?*\r\n\t' else "_" for ch in (raw or "").strip())
    return cleaned.strip(". ") or fallback


def build_delivery_zip_bytes(
    project: Dict[str, Any],
    subflows: List[Dict[str, Any]],
    configs: List[Dict[str, Any]],
    modules: List[Dict[str, Any]],
    ui_elements: Optional[List[Dict[str, Any]]] = None,
    kb_pitfalls: Optional[List[Dict[str, Any]]] = None,
    sit_execution: Optional[Dict[str, Any]] = None,
) -> bytes:
    """将完整交付件打包为标准 UTF-8 .zip（config.ini + modules/*.py + flows/*.flow_copy.json + 4类手册/SIT报告 + README）。"""
    from app.rpa.flow_builder import compile_flow_ir
    from app.rpa.skeleton import normalize_subflow_name

    ui_list = list(ui_elements or [])
    proj_name = str(project.get("name") or "RPA_Project")
    safe_proj = _safe_zip_stem(proj_name, "RPA_Project")
    pro_dir = str(project.get("pro_dir") or "D:/RPA/Project/default")
    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # 1. 生成 4 类交付手册/SIT 报告内容
    user_bundle = generate_project_manual(
        project=project,
        subflows=subflows,
        configs=configs,
        modules=modules,
        ui_elements=ui_list,
        kb_pitfalls=kb_pitfalls,
        include_module_code_pages=True,
        manual_type="user",
    )
    test_bundle = generate_project_manual(
        project=project,
        subflows=subflows,
        configs=configs,
        modules=modules,
        ui_elements=ui_list,
        kb_pitfalls=kb_pitfalls,
        include_module_code_pages=True,
        manual_type="test",
    )
    ops_bundle = generate_project_manual(
        project=project,
        subflows=subflows,
        configs=configs,
        modules=modules,
        ui_elements=ui_list,
        kb_pitfalls=kb_pitfalls,
        include_module_code_pages=True,
        manual_type="ops",
    )
    sit_bundle = generate_project_manual(
        project=project,
        subflows=subflows,
        configs=configs,
        modules=modules,
        ui_elements=ui_list,
        kb_pitfalls=kb_pitfalls,
        include_module_code_pages=False,
        manual_type="sit",
        sit_execution=sit_execution,
    )

    user_docx = build_minimal_docx_bytes(user_bundle["title"], user_bundle["manual_markdown"])
    test_docx = build_minimal_docx_bytes(test_bundle["title"], test_bundle["manual_markdown"])
    ops_docx = build_minimal_docx_bytes(ops_bundle["title"], ops_bundle["manual_markdown"])
    sit_xlsx = build_sit_report_xlsx_bytes(sit_bundle.get("sit_data") or {})

    # 2. 脱敏 configs 供工程 backup JSON 使用（cloud_var 置空）
    safe_configs: List[Dict[str, Any]] = []
    for c in configs:
        c_copy = dict(c)
        if c_copy.get("kind") == "cloud_var":
            c_copy["default_value"] = ""
        safe_configs.append(c_copy)

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        # 2.1 conf/<project_slug>_config.ini（严禁打包 _local_dev_secrets.ini）+ 控制台创建清单
        from app.rpa.skeleton import normalize_config_filename

        cfg_fname = normalize_config_filename(proj_name, str(project.get("config_filename") or ""))
        ini_text = str(user_bundle.get("config_ini_text") or "")
        zf.writestr(f"conf/{cfg_fname}", ini_text.encode("utf-8"))
        zf.writestr("CONSOLE_ASSETS_TODO.md", build_console_assets_todo_md(project, configs).encode("utf-8"))

        # 2.2 modules/*.py
        written_mod_paths: set = set()
        for mod in modules:
            raw_fname = str(mod.get("filename") or "").strip().replace("\\", "/")
            if not raw_fname:
                continue
            clean = raw_fname[2:] if raw_fname.startswith("./") else raw_fname
            clean = clean.lstrip("/")
            if ".." in clean:
                continue
            if not clean.startswith("modules/"):
                clean = f"modules/{clean}"
            if not clean.endswith(".py"):
                clean = f"{clean}.py"
            if clean in written_mod_paths:
                continue
            written_mod_paths.add(clean)
            zf.writestr(clean, str(mod.get("code") or "").encode("utf-8"))

        # 2.3 flows/<ascii_subflow_name>.flow_copy.json（纯英文 ASCII 文件名，防止客户机解压乱码）
        used_flow_names: set = set()
        flow_manifest_lines: List[str] = []
        for idx, sf in enumerate(subflows, start=1):
            layer_code = str(sf.get("layer_code") or "02")
            ascii_name = normalize_subflow_name(str(sf.get("name") or f"subflow_{idx}"), layer_code)
            unique_name = ascii_name
            suffix_idx = 2
            while unique_name in used_flow_names:
                unique_name = f"{ascii_name}_{suffix_idx}"
                suffix_idx += 1
            used_flow_names.add(unique_name)

            ir = sf.get("flow_ir") if isinstance(sf.get("flow_ir"), dict) else {"nodes": [], "edges": []}
            compiled = compile_flow_ir(
                {"subflow": ir, "python_modules": modules},
                pro_dir=pro_dir,
                strict_hardcode=False,
            )
            flow_rel = f"flows/{unique_name}.flow_copy.json"
            zf.writestr(
                flow_rel,
                json.dumps(compiled.get("flow_copy") or {}, ensure_ascii=False, indent=2).encode("utf-8"),
            )
            flow_manifest_lines.append(
                f"  {idx}. {flow_rel}  (原名: {sf.get('name')} | 层级: {layer_code})"
            )

        # 附带脱敏完整工程备份 JSON，支持一键重新导入工作台
        bundle_obj = {
            "format": "dcm_rpa_project_bundle",
            "version": "1.0",
            "exported_at": now_str,
            "project": {
                "name": proj_name,
                "description": str(project.get("description") or ""),
                "pro_dir": pro_dir,
                "stage": str(project.get("stage") or "delivery"),
                "requirements_ledger": project.get("requirements_ledger") or {},
            },
            "main_flow": project.get("main_flow") or {},
            "subflows": subflows,
            "configs": safe_configs,
            "modules": modules,
            "ui_elements": ui_list,
        }
        zf.writestr(
            "flows/project_bundle.rpa-project.json",
            json.dumps(bundle_obj, ensure_ascii=False, indent=2).encode("utf-8"),
        )

        # 2.4 docs/* 多受众交付文档
        zf.writestr(f"docs/{safe_proj}_用户使用手册.docx", user_docx)
        zf.writestr(f"docs/{safe_proj}_测试手册.docx", test_docx)
        zf.writestr(f"docs/{safe_proj}_运维手册.docx", ops_docx)
        zf.writestr(f"docs/{safe_proj}_SIT测试报告.xlsx", sit_xlsx)

        # 2.4b isearch_project/<safe_proj>/* 原生艺赛旗工程（解压后可用 RPAStudio 直接打开）
        native_files = build_native_isearch_project_files(
            project=project,
            subflows=subflows,
            configs=configs,
            modules=modules,
            ui_elements=ui_list,
        )
        for rel_path, content in native_files.items():
            zf.writestr(f"isearch_project/{safe_proj}/{rel_path}", content)

        # 2.4c sit_evidence/* 实机自动化测试取证包（若已运行 M4 SIT 套件）
        sit_readme_lines: List[str] = []
        if isinstance(sit_execution, dict):
            ev_obj = sit_execution.get("evidence") if isinstance(sit_execution.get("evidence"), dict) else {}
            manifest_payload = {
                "execution_id": sit_execution.get("id"),
                "agent_id": sit_execution.get("agent_id"),
                "status": sit_execution.get("status"),
                "created_at": sit_execution.get("created_at"),
                "summary": {
                    "total_cases": sit_execution.get("total_cases"),
                    "passed_cases": sit_execution.get("passed_cases"),
                    "failed_cases": sit_execution.get("failed_cases"),
                    "blocked_cases": sit_execution.get("blocked_cases"),
                },
                "results": sit_execution.get("results") or [],
                "evidence_summary": ev_obj.get("summary") or {},
                "outlook_drafts_note": ev_obj.get("outlook_drafts_note") or "",
                "outlook_drafts": ev_obj.get("outlook_drafts") or [],
            }
            zf.writestr(
                "sit_evidence/SIT_EVIDENCE_MANIFEST.json",
                json.dumps(manifest_payload, ensure_ascii=False, indent=2).encode("utf-8"),
            )
            final_shot_b64 = str(ev_obj.get("final_screenshot_b64") or "").strip()
            if final_shot_b64:
                try:
                    zf.writestr("sit_evidence/sit_desktop_final.jpg", base64.b64decode(final_shot_b64))
                except Exception:
                    pass
            written_ev_paths: set = {"sit_evidence/SIT_EVIDENCE_MANIFEST.json", "sit_evidence/sit_desktop_final.jpg"}
            for ev_item in ev_obj.get("items") or []:
                if not isinstance(ev_item, dict):
                    continue
                ev_name = _safe_zip_stem(str(ev_item.get("name") or "evidence"), "evidence")
                b64_prev = str(ev_item.get("preview_b64") or "").strip()
                excerpt_txt = str(ev_item.get("excerpt") or "")
                if b64_prev:
                    arc_img = f"sit_evidence/{ev_name}"
                    if arc_img not in written_ev_paths:
                        written_ev_paths.add(arc_img)
                        try:
                            zf.writestr(arc_img, base64.b64decode(b64_prev))
                        except Exception:
                            pass
                elif excerpt_txt:
                    arc_txt = f"sit_evidence/{ev_name}.excerpt.txt"
                    if arc_txt not in written_ev_paths:
                        written_ev_paths.add(arc_txt)
                        zf.writestr(arc_txt, excerpt_txt.encode("utf-8"))

            sit_readme_lines = [
                "",
                "四、最近一次实机 SIT 自动测试归档摘要",
                f"  - 执行批次: {sit_execution.get('id') or '-'} ({sit_execution.get('created_at') or '-'})",
                f"  - 执行客户机: {sit_execution.get('agent_id') or '-'} | 状态: {sit_execution.get('status')}",
                f"  - 用例统计: Pass={sit_execution.get('passed_cases', 0)}, Fail={sit_execution.get('failed_cases', 0)}, Blocked={sit_execution.get('blocked_cases', 0)} / Total={sit_execution.get('total_cases', 0)}",
                "  - 实测结论与截图/日志摘录已自动回填至 docs/*_SIT测试报告.xlsx 及 sit_evidence/ 目录。",
            ]

        # 2.5 README_DELIVERY.txt
        cloud_vars = [
            f"  - {c.get('key_name')} ({c.get('description') or '云端凭据/变量'})"
            for c in configs
            if c.get("kind") == "cloud_var"
        ]
        readme_lines = [
            f"================================================================",
            f"  DCM RPA 自动化工程一站式交付包 — {proj_name}",
            f"================================================================",
            f"导出时间: {now_str}",
            f"目标 ProDir: {pro_dir}",
            "",
            "一、目录结构说明",
            f"  - isearch_project/{safe_proj}/     原生艺赛旗工程目录（含 Project.pro / Main.seq / *.seq / codes/modules/*.py，解压后可用 RPAStudio 直接打开）",
            f"  - conf/{cfg_fname}                 项目专属英文配置文件（按项目名定制命名防控制台重名）",
            "  - CONSOLE_ASSETS_TODO.md            APA Console 控制平台资产创建与切换清单",
            "  - modules/*.py                      标准化 Python 业务模块源码（含 6 要素文档头）",
            "  - flows/*.flow_copy.json            各子流程艺赛旗组件剪贴板 JSON（纯 ASCII 英文名防乱码）",
            "  - flows/project_bundle.rpa-project.json  完整工作台工程备份文件（可用于再导入）",
            f"  - docs/{safe_proj}_用户使用手册.docx",
            f"  - docs/{safe_proj}_测试手册.docx",
            f"  - docs/{safe_proj}_运维手册.docx",
            f"  - docs/{safe_proj}_SIT测试报告.xlsx",
            "",
            "二、子流程导入顺序建议（请在艺赛旗设计器中按序新建英文子流程并粘贴对应 JSON）：",
            *(flow_manifest_lines or ["  (暂无子流程)"]),
            "",
            "三、安全与部署提醒",
            "  1. 本交付包已对所有云端资产变量 (cloud_var) 做脱敏留空处理；",
            "  2. 正式运行前请在艺赛旗控制台补齐以下云端变量：",
            *(cloud_vars or ["  (当前项目未登记云端变量)"]),
            *sit_readme_lines,
            "",
        ]
        zf.writestr("README_DELIVERY.txt", "\n".join(readme_lines).encode("utf-8"))

    return buf.getvalue()
