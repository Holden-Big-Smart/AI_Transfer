# AI_Transfer — RPA 自动化工作台（含 RPA 知识库）工程开发手册

> **文档用途**：本手册用于将前期架构设计与协议逆向成果完整移交至 **Antigravity IDE**，作为 `AI_Transfer` 项目新增「RPA 自动化工作台」模块的唯一权威开发基线。
> **目标受众**：开发者 & Antigravity IDE Agent。

---

## 1. 项目背景：现有 `AI_Transfer` 系统基线

`AI_Transfer` 是一套自托管的私有云跨端协作与 AI 知识工作台，采用前后端分离与混合算力架构：

- **前端技术栈**：React + TypeScript + Tailwind CSS + TipTap + CodeMirror 6（支持暗色/亮色/护眼与自定义 JSON 主题联动）。
- **云端后端**：FastAPI + SQLite + Redis + Coturn（STUN/TURN），部署于 **中国大陆 2 核 4G 服务器**，Nginx（HTTP/2 + Gzip + TCP BBR）反代。
- **混合算力与端侧代理**：
  - 本地工作站通过隧道对接 Ollama + Chroma 向量库。
  - Windows 端免安装代理程序 `DCM_RemoteAgent.exe`（已支持 WebRTC DataChannel 远程键鼠注入与急停热键 `Ctrl+Alt+Shift+Q`）。
- **已上线五大模块**：
  1. **文件管理中心**：个人/公共双空间、1MB 分片 3 路并发上传与断点重试、批量 `.zip` 下载、精细权限与 50GB 配额监控、回收站与审计日志。
  2. **云端跨端笔记**：多页签混排（富文本 + CodeMirror 6 代码页）、3 秒静默同步、HTTP 409 乐观锁防冲突、类 Git 版本快照与回滚、多格式导入导出与共享。
  3. **DCM-助手**：按项目隔离的本地 RAG 问答、流式思考过程、生成 `.docx` 报告、一键转存笔记与长期记忆库。
  4. **实时屏幕共享与远程控屏**：多档画质投屏、6 位房间码访客观看、弱网 ICE Restart、`DCM_RemoteAgent.exe` 远控。
  5. **系统管理中心与主题引擎**：两级管理员治理（超级管理员 / 管理员 / 普通成员 / 只读访客）、全局主题与菜单显隐定制。

---

## 2. 新模块建设目标与核心痛点

在 `AI_Transfer` 中新增第六大模块：**「RPA 自动化工作台」**（仅对超级管理员、管理员、普通成员开放，禁止访客访问），专为 **艺赛旗（i-Search）RPA 设计器** 的企业级项目开发而建，重点根治 5 个核心迭代痛点：

1. **参数管理不规范**：通过「双层参数账本（`config.ini` + i-Search 控制台云端资产变量）」+ 编译期硬编码扫描拦截，消灭路径和参数到处乱丢。
2. **项目拆解不科学**：新建项目默认注入「标准 5 层 RPA 生命周期骨架」。
3. **潜在需求难识别、未留扩展位**：内置企业级需求预审检查清单，并在 `98_后置扩展钩子` 层强制预留可开关的邮件通知/归档钩子。
4. **迭代后难出使用手册**：通过 `Flow-to-Doc` 引擎，从真实流程 IR + `modules/*.py` 头部注释 + 参数账本自动反编译生成手册，并一键归档至现有「云端笔记」模块。
5. **一两万行流程代码难排查**：通过「反编译瘦身器（压缩率 85%~95%）+ 故障局部切片器」，将报错节点及上下游 2 跳压缩为 1000~2000 Token 的精准诊断包。

---

## 3. 总体架构：三端解耦 + `agy` 反向桥接

鉴于云端服务器位于中国大陆（2 核 4G，不可开全局代理影响 Nginx/Coturn）、客户开发机不方便安装 Antigravity IDE，但**开发者可随身携带装有 `agy` CLI（v1.5.25+）的笔记本到现场**，且客户机浏览器可访问腾讯云域名，确立以下三端解耦架构：

```text
[客户开发机]                              [腾讯云 2核4G服务器]                          [随身笔记本]
浏览器 (RPA工作台 React)   <--HTTPS/SSE--> FastAPI + SQLite + Flow编译器  <--反向WS-->  agy_bridge.py
艺赛旗设计器 (Ctrl+C/V)                    (不跑大模型，仅转发与编译)                   └─> agy.exe (v1.5.25 无头模式)
DCM_RemoteAgent.exe (UIA采集)
```

### 3.1 2 核 4G 服务器资源红线
- FastAPI Uvicorn Worker 限制为 1~2 个，所有外部调用与 WebSocket 转发必须全异步。
- **严禁在 2 核 4G 服务器上直接执行 `npm run build`**（易 OOM），前端须本地打包后部署 `dist/`。
- **严禁在后端使用 `exec()` 执行 AI 生成的 Python 脚本**。AI 只输出纯数据 **Flow IR JSON**，由后端确定性编译器 `flow_builder` 编译为艺赛旗 `flow_copy` JSON。
- 预留标准 OpenAI 兼容接口（`base_url` + `api_key` + `model`），当随身笔记本离线时，可一键降级切换至大陆直连 API（如 DeepSeek / Qwen）或手动复制 Prompt 模式。

---

## 4. `agy` CLI 1.5.25 实测协议与桥接器设计

### 4.1 已实测验证的 `agy` 命令行参数
- 非交互执行：`-p "<prompt>"`
- 流式事件输出：`--output-format stream-json`
- 结构化输出约束：`--json-schema <temp_schema_file.json>`（必须写临时文件传路径，避免 Windows Shell 转义和命令行长度限制）
- 多轮会话续接：`--conversation <conversation_id>`
- 安全与超时：`--sandbox --print-timeout 300s`（**严禁开启 `--dangerously-skip-permissions`**）

### 4.2 `agy --output-format stream-json` 实测 NDJSON 事件格式
后端 FastAPI 与前端 SSE 解析必须严格对齐以下实测结构：

```json
// 1. 会话初始化事件（提取 conversation_id 存入项目会话表）
{"event":"init","conversation_id":"1dc7873e-...","init":{"cwd":"...","tools":[...],"permission_mode":"request-review"}}

// 2. 流式增量输出事件（推送给前端对话框实时渲染）
{"event":"step_update","step_update":{"conversation_id":"1dc7873e-...","step_index":1,"state":"ACTIVE","step_type":"agent_response","text_delta":"增量文本"}}

// 3. 单步完成事件
{"event":"step_update","step_update":{"conversation_id":"1dc7873e-...","step_index":1,"state":"DONE","step_type":"agent_response","text_delta":"\n","duration_seconds":4.89,"usage":{"input_tokens":10367,"output_tokens":175,"thinking_tokens":133,"total_tokens":10542}}}

// 4. 最终结果事件（提取 response 字符串，开启 --json-schema 时即为合法 Flow IR JSON）
{"event":"result","result":{"conversation_id":"1dc7873e-...","status":"SUCCESS","response":"最终完整响应文本或JSON","duration_seconds":4.93,"num_turns":1,"usage":{...}}}
```

### 4.3 随身笔记本桥接进程 `agy_bridge.py` 规范
- 使用 `websockets` 主动反向连接 `wss://<域名>/ws/rpa-bridge`（携带 `Authorization: Bearer <BRIDGE_TOKEN>`），5 秒断线自动重连，心跳 `ping_interval=20`。
- 本地使用 `asyncio.Lock()` 保证串行执行，支持 `cancel_task` 指令 `proc.terminate()` 立即中止推理。
- 通过 `asyncio.create_subprocess_exec(*cmd, ...)` 拉起 `agy.exe`（不经过 PowerShell/cmd，彻底规避 Windows 5.1 引号转义问题）。

---

## 5. 艺赛旗 `flow_copy` 协议与全量组件字典（核心资产）

### 5.1 顶层结构与编码规则
```json
{
  "data": { "LineList": [...], "NodeList": [...], "ProDir": "D:/RPA/Project/..." },
  "name": "20261112172044599815",
  "type": "flow_copy"
}
```
- **单层包装**：`{"val": "<UTF-8 Base64>"}` 序列化为带缩进的 JSON 字符串。
- **代码块包装**：`{"PBCode": "<Python代码 Base64>", "PImport": ""}`。
- **三层嵌套（IF 分支 / 输出日志）**：数组 JSON 字符串 → 每项 `EPin_Par|k` 为转义 JSON 字符串 → 内含 `format`（Base64 编码的 `{"mode": 1|2, "name": "...", "value": "..."}`，`mode=2` 为表达式，`mode=1` 附加 `"relation": null` 用于接收左侧连线）和 `val`（Base64）。
- **核心架构约束**：
  - 优先采用 **“轻画布、重 Python 模块”**：文件/Excel/邮件/校验/日志审计全部走 `EnumWidget_Code_Custom` + `modules/*.py` + `self.<业务_result>` 共享状态（已实测原生 `IF分支` 可直接读取 `self.*`）。
  - UI 交互采用 **模式 A（空占位直连）**：空占位 UI 组件（`NodeModel="1", NodeProperty=""`）先连好线粘贴进设计器，后续执行拾取不会断线。

### 5.2 已验证组件全量字典（26 类）

| 分类 | IR `type` | `NodeSubType` | `NodeModel` | 关键属性与取值说明 | 引脚与坐标偏移 `(dx, dy)` |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **代码块** | `code` / `module_call` | `EnumWidget_Code_Custom` | `"2"` | `EP_CONTROL_IMPORT` (`PBCode`) | In `(-3,+40)`, Out `(+127,+40)` |
| **IF分支** | `if` | `EnumWidget_Syntax_elif_V2` | `"2"` | `EP_IFNELSE_V2`（三层嵌套），`NodePins` + `NodePinsDynamicCount` | In `(-3,+16)`, Out `(+127,+16)`<br>条件 $k$ 入口 `EPin_Par\|k`: `(-4, 44+(k-1)*48)`<br>条件 1 真 `EPin_Sub_Out\|1`: `(+127,+68)`<br>条件 $k(k\ge2)$ 真 `EPin_Sub_Out\|{k+1}`: `(+127, 68+(k-1)*48)`<br>**为假(Else) 固定 `EPin_Sub_Out\|2`**: `(+127, 92+(N-1)*48)` |
| **For循环** | `for` | `EnumWidget_Syntax_for` | `"2"` | `EP_CONTROL_ARRAYITEM` (如 `range(1,6,1)`), `EP_CONTROL_ITEM` (如 `item`) | In `(-3,+16)`, 循环体 `EPin_Sub_Out1` `(+127,+44)`, 结束 `EPin_Sub_Out2` `(+127,+92)` |
| **While循环** | `while` | `EnumWidget_Syntax_while` | `"2"` | `EP_CONTROL_CONDITION` (`format`+`val`) | In `(-3,+16)`, Out `(+127,+16)`, `Sub_Out1` `(+127,+44)`, `Sub_Out2` `(+127,+68)` |
| **Try异常** | `try` | `EnumWidget_Syntax_try` | `"2"` | 仅 `EP_Gen` | In `(-3,+16)`, 正常 `EPin_Flow_Out1` `(+127,+44)`, 异常 `EPin_Flow_Out2` `(+127,+68)` |
| **Raise抛异常** | `raise` | `EnumWidget_Syntax_raise` | `"2"` | `EP_RaiseContent`（Python 字符串，须带引号如 `'报错'`） | In `(-3,+16)` |
| **Break中断** | `break` | `EnumWidget_Syntax_break` | `"2"` | 仅 `EP_Gen` | In `(-3,+16)` |
| **Continue继续** | `continue` | `EnumWidget_Syntax_continue` | `"2"` | 仅 `EP_Gen` | In `(-3,+16)` |
| **序列** | `sequence` | `EnumWidget_Program_Sequence` | `"2"` | `NodePins` (`EPin_Flow_Out\|1..N`) | In `(-3,+16)`, Out `k`: `(+127, 44+(k-1)*24)` |
| **等待时间** | `wait` | `Custom_time1` | `"2"` | `EPC_wait_time`（秒数，纯数字字符串如 `3`） | In `(-3,+16)`, Out `(+127,+16)` |
| **输出日志** | `log` | `EnumWidget_Win_IPrint` | `"2"` | `EP_NOUTPUTINFO`（三层嵌套，表达式如 `"msg"`） | In `(-3,+16)`, Out `(+127,+16)` |
| **子流程** | `subflow` | `EnumWidget_Program_subflow` | `"2"`/`"10"` | 须真实 `NodePTag`；`EP_FLOW` / `EP_FLOW_OUTPUT` | In `(-3,+40)`, Out `(+127,+40)` |
| **云端资产变量** | `cloud_get_var` | `EnumWidget_Cloud_GetVar` | `"2"` | `EP_CONTROL_NAME`（带引号如 `'PC_Password_KYB'`）, `EP_INPUT_EDIT_TimeOut` (`5`) | In `(-3,+16)`, Out `(+127,+16)`, 数据出 `EPin_Ret1` `(+128,+44)` |
| **是否锁屏** | `get_screen_lock` | `EnumWidget_Program_GetScreenLock` | `"2"` | 仅 `EP_Gen` + `EP_RET` | In `(-3,+16)`, Out `(+127,+16)`, 数据出 `EPin_Ret1` `(+128,+44)` |
| **驱动级输入** | `driver_input` | `EnumWidget_Key_WidgetInput` | `"2"` | `EP_CONTROL_TEXT`（带引号如 `'{Alt+Ctrl+Delete}'`）, `EP_INTERVAL_TIME` (`500`) | In `(-3,+16)`, Out `(+127,+16)` |
| **解锁屏** | `unlock_screen` | `Custom_lock` | `"2"` | `EPC_esc_wait_time`(`2000`), `EPC_next_wait_time`(`2000`), `EPC_try_times`(`3`), `EPC_uname`, `EPC_upass` | In `(-3,+16)`, Out `(+127,+16)`, 数据入 `EPC_upass` `(-4,+44)` |
| **模拟按键** | `keyboard` | `EnumWidget_Gen_Key_Keyboard_V2` | `"1"` | `EP_CONTROL_TEXT`（带引号）, `EP_CONTROL_Escape` (`false`) | In `(-3,+16)`, Out `(+127,+16)` |
| **空鼠标点击** | `ui_click_placeholder` | `EnumWidget_Gen_MouseClick_v2` | `"1"` | `NodeProperty: ""` | In `(-3,+16)`, Out `(+127,+16)` |
| **空获取文本** | `ui_gettext_placeholder` | `EnumWidget_Gen_GetText` | `"1"` | `NodeProperty: ""` | In `(-3,+16)`, Out `(+127,+16)` |
| **空设置文本** | `ui_settext_placeholder` | `EnumWidget_Gen_SetText` | `"1"` | `NodeProperty: ""` | In `(-3,+16)`, Out `(+127,+16)` |
| **UIA点击/取文本** | `uia_click` / `uia_gettext` | `EnumWidget_CSUIA_MouseClick_v2` / `EnumWidget_CSUIA_GetText` | `"2"` | `EP_CONTROL_PATH`（UIA 选择器 JSON Base64）、`EP_WINDOW_*` | In `(-3,+40)`, Out `(+127,+40)`, 数据出 `EPin_Ret1` `(+128,+68)` |
| **变量读写节点** | `var_get` / `var_set` / `set_val` | `VarGGet`/`VarBPGet`/`VarBVGet`/`VarGSet`/`VarBVSet`/`SetVal` | `"2"` | `Var*` 须真实 `NodePTag`，`NodeProperty: ""`；`SetVal` 含 `EP_CONTROL_VAL` | `Var*Get` 出 `EPin_Ret` `(+112,-10.5)`；`Var*Set` 入 `EPin_Par` `(+12,-10.5)` |

---

## 6. 核心数据契约：Flow IR 与 Python 模块规范

### 6.1 Flow IR（AI 输出 & SQLite 存储 & 画布渲染统一格式）
```json
{
  "schema_version": "1.0",
  "assistant_reply": "中文说明",
  "project_updates": {
    "config_keys": [{ "section": "paths", "key": "dir_dayend", "default": "", "desc": "说明" }],
    "cloud_vars": [{ "name": "PC_Password_KYB", "var_type": "password", "desc": "说明" }]
  },
  "subflow": {
    "subflow_id": "sf_00_init",
    "name": "00_初始化与环境校验",
    "nodes": [
      { "id": "n1", "type": "module_call", "title": "标题", "note": "备注", "params": {}, "pos": { "x": 200, "y": 100 } }
    ],
    "edges": [
      { "source": "n1", "source_pin": "EPin_Flow_Out", "target": "n2", "target_pin": "EPin_Flow_In", "kind": "flow" }
    ]
  },
  "python_modules": [
    { "filename": "modules/xxx.py", "summary": "一句话概述", "code": "完整源码" }
  ]
}
```

### 6.2 Python 模块开发规范（强制注入 AI System Prompt）
- **模块代码 (`modules/<name>.py`)**：顶部必须包含 6 要素中文文档字符串（模块概述与路径、依赖包、入口函数与 `importlib` 示例、入参说明、出参说明、对接注意事项）；逻辑封装在 `TaskProcessor.execute(params: dict) -> dict` 并由 `start_task(params: dict) -> dict` 暴露；统一返回 `{"status": bool, "msg": str, "data": dict | None}`；严禁硬编码路径/密码，严禁静默吞异常。
- **RPA 节点调用代码**：顶部写 `# 【节点功能】` 和 `# 【输出变量】` 注释；通过 `importlib.import_module("modules.<name>")` 加载；结果挂载到 `self.<业务_result>`；打印结果供日志捕获。

---

## 7. RPA 知识库完整设计方案（流程学习、沉淀与自迭代复用）

### 7.1 设计目标
解决“每个新项目都在重复造轮子、优质模块与避坑经验散落在历史项目里”的问题，构建一套 **“结构化元数据 + 语义向量检索 + 实时沉淀回流”** 的 RPA 资产知识库，直接复用现有 `AI_Transfer` 的 SQLite + 本地 Chroma（或轻量混合检索）能力。

### 7.2 知识库四层资产模型（颗粒度分层）

| 资产层级 | 资产内容 | 存储形态 | 复用方式 |
| :--- | :--- | :--- | :--- |
| **L1：原子 Python 模块库** | 经过验证的 `modules/*.py`（如邮件收取、Access 启动、文件正则搬运、Excel 清洗、幂等锁） | 源码 + 自动解析的 6 要素文档头 + 入出参 Schema + 版本号 | 新项目规划阶段自动匹配推荐，直接引用或微调参数，无需重写 |
| **L2：子流程模式库（Subflow Patterns）** | 可复用的完整子流程 IR 模板（如“自动解锁屏”、“带 3 次指数退避重试的 UI 导入”、“全局异常捕获与告警”） | 脱敏后的 Flow IR JSON + 所需参数/云端变量声明 | 画布侧边栏支持一键拖入，AI 生成规划时直接调用模板 ID 拼装 |
| **L3：系统 UIA 元素指纹库** | 常见企业软件（Microsoft Access、Outlook、Excel 兼容性弹窗、ERP）的稳定 UIA 选择器模板 | 进程名 + 窗口类名 + 控件路径模式 + 适用版本 | 减少重复采集；采集新元素时辅助校验选择器稳定性 |
| **L4：排错经验与业务坑点库** | 历史真机联调中解决过的经典报错（如 Excel 97-2003 兼容性检查弹窗拦截、PowerShell 转义、Access 锁库） | 报错特征正则 + 根因分析 + 修复方案（IR Diff / 代码补丁） | 阶段 5 故障切片排错时优先命中历史案例，秒级给出已知解法 |

### 7.3 实时学习与迭代闭环（Ingestion & Evolution Pipeline）
知识库不是静态文档，而是伴随开发过程自动进化的活系统：

1. **自动提取触发点（3 个时机）**：
   - **子流程验收通过时**：用户在工作台点击「标记本子流程验收通过」，弹窗一键勾选「沉淀至 RPA 知识库」。
   - **反向导入成熟旧项目时**：用户将历史艺赛旗老项目的 `flow_copy` JSON 和 `codes/modules/*.py` 批量导入工作台，后端反编译器自动拆解出 L1 模块、L2 子流程模式与 L3 UIA 指纹。
   - **故障修复确认时**：排错闭环完成后点击「记录为排错经验」，自动归档报错堆栈特征与修复前后 Diff 为 L4 资产。
2. **入库清洗与标准化（防污染机制）**：
   - **自动泛化脱敏**：提取器自动剥离具体客户名称、具体盘符路径、真实邮箱与 `NodePTag`，全部替换为抽象占位符（如 `{{config.dir_dayend}}`、`{{cloud_var.PC_Password}}`）。
   - **质量门禁**：只有通过“硬编码扫描 + 6 要素文档头校验 + 用户显式确认”的资产才能进入 `verified`（已验证）状态，草稿态不参与全局推荐。
   - **版本演进**：同名模块迭代优化后，保留 `v1 -> v2` 版本链与变更说明，支持在旧项目与新项目间对比升级。
3. **开发阶段实时检索注入（RAG 赋能）**：
   - **阶段 1（需求对齐）**：用需求文档摘要检索 L2 子流程模式库与 L4 坑点库，自动提醒开发者“类似项目曾遇到过哪些隐性需求或弹窗坑”。
   - **阶段 2（开发规划）**：检索 L1 模块库，规划表直接标明 `[复用知识库: email_receiver v1.2]` 或 `[需新开发]`，大幅减少重复造轮子。
   - **阶段 4（子流程开发）**：将命中的 L1 模块源码签名与 L2 模式 IR 作为 Few-Shot 上下文注入 `agy` Prompt，确保生成的代码风格与历史最佳实践高度一致。
   - **阶段 5（故障切片排错）**：先用报错堆栈匹配 L4 经验库，命中后直接随故障切片一并交给 `agy`。

---

## 8. 后端接口、数据库与前端页面规划

### 8.1 SQLite 新增核心表（`rpa_*`）
- `rpa_projects`：项目基础信息、`pro_dir`、当前阶段、`agy_conversation_id`、需求决策账本 JSON。
- `rpa_configs`：双层参数账本（`kind`: `config_ini` / `cloud_var` / `node_ptag` / `self_var`）。
- `rpa_subflows`：子流程列表、所属骨架层（`00`/`01`/`02`/`98`/`99`）、最新 `flow_ir_json`、验收状态。
- `rpa_modules`：项目级 `modules/*.py` 源码与元数据。
- `rpa_ui_elements`：通过 `DCM_RemoteAgent` 采集的脱敏 UIA 元素库。
- `rpa_kb_assets` & `rpa_kb_versions`：RPA 知识库资产（L1~L4）、泛化内容、标签、使用次数、验证状态与版本记录。

### 8.2 FastAPI 新增核心路由（`/api/rpa/*` & `/ws/rpa-bridge`）
- `WS /ws/rpa-bridge`：随身笔记本 `agy_bridge.py` 反向长连接端点（含心跳、状态监控、任务派发与流式转发）。
- `POST /api/rpa/projects/{id}/chat`（SSE）：发起需求对齐 / 规划 / 子流程生成 / 排错诊断，内置**敏感信息前置扫描**（命中时返回 `need_confirm` 与风险清单，待用户确认后放行）。
- `POST /api/rpa/compile`：接收选中子图 IR → 硬编码扫描 → 编译为艺赛旗 `flow_copy` JSON + 《人工补线清单》。
- `POST /api/rpa/decompile`：接收艺赛旗 `flow_copy` JSON → 剥离视觉噪音与解码 Base64 → 输出精简 Flow IR + 硬编码警告。
- `POST /api/rpa/slice-debug`：接收报错节点 ID + 控制台堆栈 → 切出上游 2 跳 + 下游 1 跳 + 关联 `.py` 与配置 → 生成精简排错包。
- `POST /api/rpa/projects/{id}/export-manual`：Flow-to-Doc 生成使用手册，支持一键写入现有「云端笔记」或导出 `.docx`。
- `GET/POST /api/rpa/kb/*`：知识库检索、从项目一键沉淀、历史项目批量学习导入、版本对比。

### 8.3 前端新增页面（`RPAWorkbenchPage`）
- **左侧栏**：阶段状态条（需求对齐 / 规划 / 开发 / 联调 / 交付）+ AI 流式对话框（含敏感数据预警确认弹窗、模型/桥接在线状态指示灯）+ 知识库快捷检索抽屉。
- **中间主画布**：基于 `@xyflow/react`（React Flow）+ `dagre` 自动排版；自定义节点展示类型图标、中文备注、`[待拾取]` / `[硬编码警告]` 徽标；支持框选「复制为艺赛旗组件」、`Ctrl+V` 逆向粘贴艺赛旗 JSON、右键节点「发起故障切片排错」。
- **右侧抽屉（多 Tab）**：`Python 模块`（复用现有 CodeMirror 6）、`参数账本`（`config.ini` + 云端资产变量 + `NodePTag`）、`元素库`（对接 `DCM_RemoteAgent` UIA 采集模式）。

---

## 9. 分阶段实施里程碑（建议开发顺序）

1. **Phase 1 — 编译内核与 `agy` 桥接打通**：
   - 完成 `agy_bridge.py` + FastAPI `WS /ws/rpa-bridge` + `agy` `stream-json` 解析器。
   - 落地 `flow_builder`（支持全部 26 类组件编译）、`flow_decompiler`（反编译瘦身 + 硬编码扫描）与 `debug_slicer`（故障切片）及单元测试。
2. **Phase 2 — RPA 工作台 MVP 上线**：
   - 完成 SQLite `rpa_*` 建表、敏感信息扫描预警、项目标准 5 层骨架与双层参数账本。
   - 完成前端三栏布局（左对话 + 中 React Flow 画布 + 右 CodeMirror 6），跑通「对话生成 IR → 框选复制 → 艺赛旗粘贴」与「艺赛旗粘贴回网页 → 故障切片排错」闭环。
3. **Phase 3 — RPA 知识库与 Flow-to-Doc 交付闭环**：
   - 上线 L1~L4 知识库沉淀、泛化清洗、检索注入与历史项目导入学习。
   - 打通 Flow-to-Doc 自动生成手册并接入现有「云端笔记」模块。
4. **Phase 4 — `DCM_RemoteAgent.exe` 升级 UIA 元素录制器**：
   - 在现有 Windows 代理中增加 `Capture Mode`，热键抓取目标控件 UIA 树并自动转换为艺赛旗 `EP_CONTROL_PATH` 上传至项目元素库。

---
