# Project Spec (Local)

## 1. 项目概述与技术栈

- 项目路径与定位：`D:\Desktop\我的项目\AI_Transfer` —— 名为「AI Transfer（DCM）」的前后端分离协同工作台前端。面向企业内部的多用户私有网盘 + 云端笔记 + AI 助手 + 屏幕投屏/远程控制的一体化 Web 应用。
- 主要技术栈与启动方式：
  - 前端框架：React 19 + TypeScript 6 + Vite 8（`@vitejs/plugin-react`）
  - 路由：react-router-dom 7（`BrowserRouter`）
  - 状态管理：zustand 5（`useAuthStore` / `useFileStore` / `useChatStore` / `useNoteStore`）
  - UI：Tailwind CSS 4（`@tailwindcss/vite`）+ lucide-react 图标 + recharts 图表
  - 编辑器：TipTap 3（富文本笔记）+ CodeMirror 6（代码高亮页）
  - 包管理器：npm（`package.json` scripts：`dev` / `build` / `lint` / `preview`）
  - 本地工具：Python 3（`tools/remote_control_agent.py`，PyInstaller 打包）
- 常用运行命令：
  - 前端开发：`npm run dev`（开发环境经 `vite.config.ts` 的 `server.proxy` 把 `/api` 转发到 `https://www.dacsmy.online:8443`）
  - 前端构建：`npm run build`（`tsc -b && vite build`）
  - 源码上下文提取：`python extract_context.py [targets...]`

## 2. 目录结构

<!-- TREE_START -->
```text
AI_Transfer/
├── public/                          # 静态资源（favicon、icons、brand）
│   └── brand/
├── src/                             # 前端源码
│   ├── assets/                      # 图片与静态素材
│   ├── components/                  # 通用与业务组件
│   │   ├── common/                  # Button / ProgressBar / ViewStatePanel
│   │   ├── layout/                  # Sidebar / Navbar
│   │   ├── notes/                   # 富文本与代码编辑器相关组件
│   │   ├── AdminThemeModal.tsx      # 主题风格管理弹窗
│   │   └── AvatarModal.tsx          # 头像上传弹窗
│   ├── config/                      # siteConfig.ts（站点品牌与标签页标题规则）
│   ├── pages/                       # 页面模块
│   │   ├── AICopilot/               # AI 助手（会话对话）
│   │   ├── FileCenter/              # 文件中心（网盘）
│   │   ├── Login/                   # 登录页
│   │   ├── Notes/                   # 云端笔记
│   │   ├── RPAWorkbench/            # RPA 自动化工作台（三栏布局 + React Flow + Markdown）
│   │   ├── ScreenShare/             # 投屏 / 远程控制
│   │   └── UserManagement/          # 用户与主题管理
│   ├── store/                       # zustand 状态仓库
│   │   ├── index.ts                 # 预留模块接口
│   │   ├── useAuthStore.ts          # 认证 / 用户 / 主题
│   │   ├── useChatStore.ts          # AI 会话
│   │   ├── useFileStore.ts          # 文件与上传任务
│   │   ├── useNoteStore.ts          # 云端笔记
│   │   └── useRpaStore.ts           # RPA 工作台状态仓库
│   ├── types/                       # note.ts / rpa.ts 公共类型
│   ├── utils/                       # api.ts / rpaApi.ts / formatters.ts / index.ts
│   ├── App.tsx                      # 路由与全局布局 / 弹窗
│   ├── index.css                    # 全局样式
│   └── main.tsx                     # 应用入口
├── docs/                            # 工程与架构文档
│   └── RPA_WORKBENCH_DEV_MANUAL.md  # RPA 工作台工程开发手册
├── tools/                           # 本地工具脚本
│   ├── agy_bridge.py                # 随身笔记本 agy CLI 反向 WS 桥接器
│   ├── service_logger.py            # 通用按日 JSONL 服务日志器（默认 1 天自动清理）
│   ├── remote_control_agent.py      # 投屏远程键鼠控制与 RPA UIA 元素拾取代理 v2.0
│   ├── uia_capturer.py              # Windows UIA 控件拾取与艺赛旗 EP_CONTROL_PATH 转换引擎
│   └── requirements-agy-bridge.txt  # agy_bridge 最小依赖
├── _cloud_server_ref/               # 云端 FastAPI 后端源码与配置参考（Python 3.8）
│   ├── app/                         # FastAPI 主体（routers/rpa.py, rpa/* 编译内核与 Redis 桥接）
│   ├── tests/                       # Phase 1 单元测试与黄金样本
│   ├── db_schema.sql                # SQLite 表结构基线
│   ├── nginx_default.conf           # Nginx 反代配置（含 WS/SSE）
│   └── requirements_frozen.txt      # 云端冻结依赖清单
├── 输出/                            # AI 上下文合并输出（生成物，不纳入源码）
├── 配色.json                        # 配色方案数据
├── DCM_RemoteAgent.spec             # PyInstaller 打包配置
├── eslint.config.js                 # ESLint 配置
├── extract_context.py               # 源码提取合并脚本
├── index.html                       # Vite HTML 入口
├── package.json                     # 依赖与脚本
├── package-lock.json
├── README.md
├── tsconfig.json / tsconfig.app.json / tsconfig.node.json
└── vite.config.ts                   # Vite 构建与代理配置
```
<!-- TREE_END -->

## 3. 核心文件说明

<!-- FILES_START -->
- `package.json`: 项目依赖与脚本入口。声明 React 19 / Vite 8 / Tailwind 4 / TipTap 3 / CodeMirror 6 / `@xyflow/react` / `dagre` / zustand 5 等依赖，脚本 `dev` / `build` / `lint` / `preview`。
- `vite.config.ts`: Vite 构建配置。集成 `@vitejs/plugin-react` 与 `@tailwindcss/vite`，并将 `/api` 代理到远程后端 `https://www.dacsmy.online:8443`（`changeOrigin` + `ws`）。
- `src/main.tsx`: 应用入口，挂载 `<App />` 到 `#root`。
- `src/App.tsx`: 全局路由与布局。定义 `/file-center`、`/ai-copilot`、`/rpa-workbench`、`/notes`、`/screen-share`、`/users`、`/login` 路由，按角色/权限控制可见性，并承载改密、未保存守卫等全局弹窗。
- `src/config/siteConfig.ts`: 站点品牌前缀 `DCM` 与路由→标签页标题映射规则（`resolveDocumentTitle`）。
- `src/utils/api.ts`: 统一 API 层。封装认证 / 文件 / 笔记 / 投屏 / 审计接口，含 `fetchGetWithRetry` 弱网重试、`ApiError`、1MB 分片断点续传上传、批量下载、WebSocket 地址拼接等核心逻辑。
- `src/utils/rpaApi.ts`: RPA 工作台专用 API 与 SSE 流式客户端，封装 `/api/rpa/*` 项目、5 层子流程、参数账本、模块、元素库及带敏感扫描拦截的 `/chat` SSE 解析。
- `src/types/note.ts`: 笔记领域公共类型（`CodePage`、`NoteItem`、`NoteSubBlock`、`NoteSnapshotItem` 等），供 api 层与 store 层复用。
- `src/types/rpa.ts`: RPA 工作台领域公共类型（Flow IR 1.0、5 层骨架、双层参数账本、敏感扫描、编译/反编译/切片结果、SSE 事件）。
- `src/store/useAuthStore.ts`: 认证与用户/主题状态仓库。管理登录、访客、用户增删、角色权限、主题方案（内置/自定义、导入/删除）、头像、改密等，并导出 `applyThemeToDom`、`getThemeLogo` 等主题工具。
- `src/store/useFileStore.ts`: 文件中心状态仓库。管理目录树、面包屑路径、剪贴板（剪切/复制）、批量删除/移动、审计日志与上传任务队列。
- `src/store/useNoteStore.ts`: 云端笔记状态仓库。管理笔记/文件夹 CRUD、快照、共享权限、版本冲突处理，以及未保存离开守卫、本地草稿持久化、AI 笔记落库。
- `src/store/useChatStore.ts`: AI 助手会话状态仓库。管理多会话切换、消息增删（问答成对联动删除）与上下文记忆轮数。
- `src/store/useRpaStore.ts`: RPA 自动化工作台状态仓库。管理项目与 5 层子流程、双层参数账本、Python 模块、桥接状态、敏感扫描确认弹窗、SSE 流式推理及编译/反编译。
- `src/pages/FileCenter/index.tsx`: 文件中心页面，实现文件列表、上传（分片/断点续传）、下载、重命名、移动/复制、共享权限与存储统计环形图。
- `src/pages/Notes/index.tsx`: 云端笔记页面，实现富文本/代码多页签编辑、文件夹管理、快照回滚、导入导出与富文本↔Markdown 双向转换。
- `src/pages/AICopilot/index.tsx`: AI 助手页面，实现会话式对话、附件、深度思考与生成文档/输出到输出目录。
- `src/pages/RPAWorkbench/index.tsx`: RPA 自动化工作台三栏页面（左分阶段流式对话与敏感预警 + 中双层画布切换：顶层 `Main (主画布)` 与单子流程画布 + 右 CodeMirror 6 Python 模块/参数账本/元素库/RPA 知识库抽屉，集成子流程验收沉淀与 Flow-to-Doc 交付手册弹窗）。
- `src/pages/RPAWorkbench/components/MainFlowCanvas.tsx`: 顶层 `Main` 主流程编排画布，展示子流程职责说明、入/出参契约（`IN`/`OUT`）及上下游参数传递连线（`data_contract`），支持编辑契约与连线并双击下钻到具体子流程画布开展分段开发。
- `src/pages/RPAWorkbench/components/MarkdownMessage.tsx`: 零依赖安全 Markdown 渲染组件，支持标题、列表、表格、引用、行内代码、链接与带一键复制按钮的代码块，自动适配暗色/亮色/护眼主题变量。
- `src/pages/RPAWorkbench/components/KnowledgeBasePanel.tsx`: RPA 知识库（L1~L4）管理面板，支持按层级/状态检索、录入（自动泛化脱敏 + 质量门禁）、成熟旧项目 `flow_copy`/`modules/*.py` 批量导入学习、版本链与 Diff 对比及一键复用到当前项目。
- `src/pages/RPAWorkbench/components/ExportManualModal.tsx`: Flow-to-Doc 交付文档预览与导出弹窗，支持「用户使用手册 / 开发测试手册 / 运维部署手册 / SIT 测试报告」四类切换、一键写入「云端笔记」、导出 `.md` / 原生 Word `.docx` 与 7 页签标准 SIT 测试报告 `.xlsx`。
- `src/pages/ScreenShare/index.tsx`: 投屏页面，实现 WebRTC 屏幕共享（画质档位）、房间创建/加入/回连，以及本地键鼠代理接入。
- `src/pages/UserManagement/index.tsx`: 用户管理页面，实现成员、项目权限、算力、治理与主题风格（themes）等子页签。
- `src/pages/Login/index.tsx`: 登录页面，支持账号登录、访客登录与首次登录强制改密。
- `src/components/layout/Sidebar.tsx`: 左侧导航栏，含路由跳转守卫、主题切换菜单与头像入口。
- `src/components/layout/Navbar.tsx`: 顶部导航栏（当前为占位实现）。
- `src/components/common/ViewStatePanel.tsx`: 加载中 / 错误态统一展示面板（含重试）。
- `src/components/common/Button.tsx` / `ProgressBar.tsx`: 通用按钮与进度条（当前为占位实现）。
- `src/components/notes/SyntaxHighlightEditor.tsx`: 基于 CodeMirror 6 的代码高亮编辑器。
- `src/components/notes/RichTextNoteEditor.tsx`: 基于 TipTap 3 的富文本笔记编辑器。
- `src/components/notes/RichNoteExtensions.tsx`: TipTap 自定义扩展（4 级重要度待办、代码/图片折叠块等）。
- `src/components/AdminThemeModal.tsx`: 主题风格（配色/Logo）编辑弹窗。
- `src/components/AvatarModal.tsx`: 头像上传/重置弹窗。
- `tools/remote_control_agent.py`: 投屏远程键鼠控制与 RPA UIA 拾取本机代理（v2.0）。纯 Python 标准库 + Win32 `SendInput` + `uia_capturer` 实现鼠标/键盘注入与 UIA 控件树拾取，内置 RFC6455 WebSocket 本地服务端、`Ctrl+Alt+Shift+Q` 全局急停热键与 `Ctrl+Alt+Shift+C` 全局 UIA 拾取热键，配套 Tkinter 控制窗口。
- `tools/uia_capturer.py`: Phase 4 Windows UIA 元素拾取引擎，采用 `comtypes.client.gen_dir = None` 内存模式 + `CoInitialize` 调用 `UIAutomationCore.dll`（带 Win32 降级），自动对邮箱/长账号/盘符路径/密码片段脱敏并输出艺赛旗 `EP_CONTROL_PATH` 标准 JSON。
- `tools/agy_bridge.py`: 随身笔记本 `agy` CLI 反向 WebSocket 桥接器。主动连接云端 `/api/rpa/ws/bridge`（20s 心跳、5s 重连；遇到 `4009` 被新连接顶替或 `4001/4003` 鉴权失败自动停止重连），支持 Windows `CREATE_NO_WINDOW` 防黑框闪烁、默认安装路径探测、本地 `asyncio.Lock` 串行拉起 `agy.exe --sandbox --output-format stream-json`、`--model` 参数透传、`agy models`/`agy usage` 降频探测上报、临时 `--json-schema` 文件清理、`cancel_task` 立即终止与按日自动清理服务日志同步。
- `tools/service_logger.py`: 本地通用 JSONL 服务调用日志器（`DailyServiceLogger`），记录桥接/CLI 调用、耗时与脱敏详情，默认保留 1 天自动清理历史 `.log` 文件。
- `_cloud_server_ref/app/rpa/`: RPA Phase 1~3 Python 3.8 核心包，包含 26 类组件字典（`component_registry.py`）、Flow IR 确定性编译器（`flow_builder.py`）、反编译瘦身与硬编码扫描（`flow_decompiler.py`）、故障 2+1 跳局部切片器（`debug_slicer.py`）、`agy` NDJSON 解析与 Schema 导出（`agy_parser.py`）、纯标准库文档/附件解析器（`attachment_parser.py`）、Redis 跨 `--workers 2` 桥接中转层（`redis_bridge.py`）、SQLite `rpa_*` 建表迁移（`db.py`）、5 层标准骨架（`skeleton.py`）、敏感信息前置扫描（`sensitive_scanner.py`）、分阶段 Prompt 模板（`prompts.py`）、L1~L4 知识库引擎（`kb_engine.py`）、Flow-to-Doc / `.docx` / `.xlsx` 生成器（`doc_generator.py`）与按日自动清理云端服务日志模块（`service_log.py`）。
- `_cloud_server_ref/app/routers/rpa.py`: RPA FastAPI 路由，提供 `WS /api/rpa/ws/bridge`（兼容 `/ws/rpa-bridge`）、桥接状态/取消、编译/反编译/切片，Phase 2 项目/子流程/参数账本/模块/元素库 CRUD 与带敏感扫描+KB RAG 注入的 `/projects/{id}/chat` SSE 接口，以及 Phase 3 `/kb/*` 知识库接口与 `/projects/{id}/export-manual` 云端笔记归档接口。
- `DCM_RemoteAgent.spec`: PyInstaller 打包配置，将 `tools/remote_control_agent.py` 与 `uia_capturer`、`comtypes` 打包为 `DCM_RemoteAgent.exe` 无控制台程序。
- `extract_context.py`: 源码上下文提取脚本，将指定源码合并为 `输出/*_context.txt` 供 AI 读取。
<!-- FILES_END -->

## 4. 变更记录

- `[2026-12-03 15:20]` `[Local]` 初始化项目 Spec 文档
- `[2026-12-07 14:20]` `[Local]` 完成 RPA 工作台 Phase 1：agy 反向 WS Redis 跨进程桥接、26 类组件编译/反编译内核与故障切片
  - 涉及文件：`_cloud_server_ref/app/rpa/*`, `_cloud_server_ref/app/routers/rpa.py`, `_cloud_server_ref/app/main.py`, `_cloud_server_ref/app/config.py`, `_cloud_server_ref/app/utils/security.py`, `_cloud_server_ref/nginx_default.conf`, `_cloud_server_ref/tests/*`, `tools/agy_bridge.py`, `tools/requirements-agy-bridge.txt`
  - 关键改动：实现 Python 3.8 兼容的 26 类艺赛旗组件编解码/编译/反编译瘦身/硬编码扫描/故障 2+1 跳切片器；实现基于 Redis 的 Uvicorn `--workers 2` 跨进程桥接队列、流式转发、跨 Worker 取消及 OpenAI 兼容降级通道；补充 Nginx WS/SSE 路由及随身笔记本 `agy_bridge.py`。
  - 验证/遗留：`python -m unittest discover -s _cloud_server_ref/tests -p "test_*.py" -v` 全部 10 项测试通过（含 Python 3.8 AST 校验与黄金样本坐标往返一致）；待后续在云端实机及 Phase 2 联调。
- `[2026-12-07 15:20]` `[Local]` 完成 RPA 工作台 Phase 2 MVP（后端 SQLite/5层骨架/敏感扫描/SSE对话 + 前端三栏 React Flow 工作台）
  - 涉及文件：`_cloud_server_ref/app/database.py`, `_cloud_server_ref/app/rpa/{db,skeleton,sensitive_scanner,prompts,schemas,redis_bridge,agy_parser}.py`, `_cloud_server_ref/app/routers/rpa.py`, `_cloud_server_ref/tests/*`, `tools/agy_bridge.py`, `package.json`, `src/App.tsx`, `src/index.css`, `src/config/siteConfig.ts`, `src/components/layout/Sidebar.tsx`, `src/types/rpa.ts`, `src/utils/rpaApi.ts`, `src/store/useRpaStore.ts`, `src/pages/RPAWorkbench/*`
  - 关键改动：落地 Phase 1 联调 3 项优化（空沙盒 `--cwd`、16MB readline 上限、精准 15s keepalive）；完成 SQLite `rpa_*` 幂等建表、标准 5 层骨架注入、敏感信息前置扫描预警与 `/projects/{id}/chat` 自动落库 Flow IR；本地安装 `@xyflow/react`、`dagre`、`@types/dagre` 并完成三栏 RPA 工作台 UI、主题适配及 `guest` 权限隔离。
  - 验证/遗留：后端 14/14 单元测试通过（含 Python 3.8 AST 校验）；`npm run build` (`tsc -b && vite build`) 成功；RPA 相关新增/修改前端文件 `eslint` 0 错误 0 警告（全仓 `npm run lint` 仅报原有 `RichTextNoteEditor.tsx` 与 `ScreenShare/index.tsx` 的 6 处既有错误）。
- `[2026-12-07 15:40]` `[Local]` 为 RPA 对话增加图片粘贴/文档上传能力，并修复护眼与亮色主题下 React Flow 画布黑底问题
  - 涉及文件：`_cloud_server_ref/app/rpa/attachment_parser.py`, `_cloud_server_ref/app/rpa/{schemas,prompts,redis_bridge}.py`, `_cloud_server_ref/app/routers/rpa.py`, `_cloud_server_ref/tests/{test_py38_compat,test_rpa_phase2_db_and_scanner}.py`, `tools/agy_bridge.py`, `src/types/rpa.ts`, `src/utils/rpaApi.ts`, `src/store/useRpaStore.ts`, `src/pages/RPAWorkbench/components/{StageChatPanel,FlowCanvas}.tsx`, `src/index.css`
  - 关键改动：后端新增纯标准库 `.docx`/`.xlsx`/文本解析器，将提取内容纳入敏感信息扫描并支持图片/PDF 经 Redis 透传至 `agy_bridge.py` 沙盒 `_attachments/<task_id>/`（含超长 Prompt 落盘保护与用后清理）以及 OpenAI 多模态降级；前端新增 `Ctrl+V` 粘贴截图、回形针上传与拖拽；补齐 `@xyflow/react` v13 `--xy-*` 主题变量覆盖使护眼/亮色/暗色画布一致。
  - 验证/遗留：后端 16/16 单元测试通过；RPA 前端文件 `eslint` 0 错误；`npm run build` 成功。
- `[2026-12-07 16:05]` `[Local]` 优化 RPA 对话体验：Markdown 渲染、一体化输入卡片、模型切换下拉与 Gemini 实时额度展示
  - 涉及文件：`tools/agy_bridge.py`, `_cloud_server_ref/app/rpa/{schemas,redis_bridge}.py`, `_cloud_server_ref/app/routers/rpa.py`, `_cloud_server_ref/tests/test_agy_and_redis_bridge.py`, `src/types/rpa.ts`, `src/utils/rpaApi.ts`, `src/store/useRpaStore.ts`, `src/pages/RPAWorkbench/{index.tsx,components/{MarkdownMessage,StageChatPanel}.tsx}`
  - 关键改动：新增零依赖 `MarkdownMessage.tsx` 渲染助手消息并适配三套主题；重构 `StageChatPanel.tsx` 底部输入区为一体化圆角卡片（顶部附件预览 + 自适应文本域 + 底部 `[回形针] [IR 开关] [模型选择] [发送/停止]` 操作条）；`agy_bridge.py` 通过 `agy models` / `agy usage` 探测并经 Redis 同步模型清单与 5h/周剩余额度，对话全链路支持 `--model` 透传与每轮后自动刷新额度。
  - 验证/遗留：后端 18/18 单元测试通过（含 Python 3.8 AST 校验）；RPA 相关前端文件 `eslint` 0 错误 0 警告；`npm run build` (`tsc -b && vite build`) 成功。
- `[2026-12-07 16:15]` `[Local]` 修复 agy 桥接双实例 4009 互踢与路径探测问题，并支持左侧 AI 对话栏拖拽调宽
  - 涉及文件：`tools/agy_bridge.py`, `src/pages/RPAWorkbench/components/{StageChatPanel,MarkdownMessage}.tsx`, `_cloud_server_ref/tests/test_agy_and_redis_bridge.py`
  - 关键改动：`agy_bridge.py` 在 `4009 Replaced by newer bridge connection` 与 `4001/4003` 鉴权拒绝时自动退出避免无限重连互踢，并自动探测 Windows `%LOCALAPPDATA%\agy\bin\agy.exe`；`StageChatPanel.tsx` 支持右侧边框拖拽拉宽（320~860px 并持久化 `localStorage`）与顶栏一键宽窄切换，`MarkdownMessage.tsx` 优化宽表格横向滚动容器避免右侧裁切。
  - 验证/遗留：后端 19/19 单元测试通过；RPA 前端文件 `eslint` 0 错误；`npm run build` 成功。
- `[2026-12-07 17:00]` `[Local]` 完成 RPA 工作台 Phase 3：L1~L4 RPA 知识库与 Flow-to-Doc 交付手册 / 云端笔记对接
  - 涉及文件：`_cloud_server_ref/app/rpa/{kb_engine,doc_generator,db,prompts,schemas}.py`, `_cloud_server_ref/app/routers/rpa.py`, `_cloud_server_ref/tests/{test_py38_compat,test_rpa_phase3_kb_and_doc}.py`, `src/types/rpa.ts`, `src/utils/rpaApi.ts`, `src/store/useRpaStore.ts`, `src/pages/RPAWorkbench/{index.tsx,components/{KnowledgeBasePanel,ExportManualModal,RightDrawer,StageChatPanel,FlowCanvas}.tsx}`
  - 关键改动：实现纯标准库 Python 3.8 L1~L4 知识库核心引擎（自动路径/凭据/IP/NodePTag 泛化脱敏、6 要素文档头与硬编码质量门禁、版本演进与 Unified Diff、CJK+正则混合 RAG 检索、旧项目 `flow_copy`/`.py` 批量拆解学习）；对话 SSE 与故障切片自动检索注入已验证 KB 资产；实现 Flow-to-Doc 反编译手册生成器与纯标准库 `.docx` 打包器，并支持一键多页签写入现有「云端笔记」模块（含初始快照）；完成知识库抽屉、验收沉淀弹窗与故障闭环记录 L4 前端交互。
  - 验证/遗留：后端 24/24 单元测试通过（含 Python 3.8 AST 校验）；RPA 前端文件 `eslint` 0 错误 0 警告；`npm run build` (`tsc -b && vite build`) 成功；待进入 Phase 4 (`DCM_RemoteAgent.exe` UIA 采集)。
- `[2026-12-07 17:30]` `[Local]` 升级 Flow-to-Doc 支持三类受众手册（用户/测试/运维/三合一）与原生 Word OOXML 排版导出
  - 涉及文件：`_cloud_server_ref/app/rpa/{doc_generator,schemas}.py`, `_cloud_server_ref/app/routers/rpa.py`, `_cloud_server_ref/tests/test_rpa_phase3_kb_and_doc.py`, `src/types/rpa.ts`, `src/utils/rpaApi.ts`, `src/pages/RPAWorkbench/components/ExportManualModal.tsx`
  - 关键改动：将 `generate_project_manual` 拆分为用户使用手册（业务语言与前置配置）、开发与测试手册（节点规格、6 要素契约、自动推导用例矩阵、硬编码审计）与部署与运维手册（依赖、云端资产变量、`config.ini`、无人值守与 L4 排错）及三合一全量模式（写入笔记生成 3 篇富文本页签+配置/代码页签）；重构 `build_minimal_docx_bytes` 为原生 OOXML 编译渲染器（`styles.xml`、真实 `<w:tbl>` 边框/斑马纹表格、加粗/斜体/`Consolas` 行内代码与带底纹代码块、蓝色左边框提示块），消除 Word 导出中的 Markdown 原始语法。
  - 验证/遗留：后端 24/24 单元测试通过；RPA 前端文件 `eslint` 0 错误；`npm run build` 成功。
- `[2026-12-07 17:50]` `[Local]` 上线双层 Main/子流程编排画布（AI 分段开发）并升级 SIT 测试报告导出与精简用户手册
  - 涉及文件：`_cloud_server_ref/app/rpa/{db,skeleton,doc_generator,schemas,prompts}.py`, `_cloud_server_ref/app/routers/rpa.py`, `_cloud_server_ref/tests/test_rpa_phase3_kb_and_doc.py`, `src/types/rpa.ts`, `src/utils/rpaApi.ts`, `src/store/useRpaStore.ts`, `src/pages/RPAWorkbench/{index.tsx,components/{MainFlowCanvas,FlowCanvas,StageChatPanel,ExportManualModal}.tsx}`
  - 关键改动：1) 新增 `MainFlowCanvas.tsx` 顶层主编排画布与后端 `main_flow_json`/`description`/`inputs_json`/`outputs_json` 列迁移，支持预设子流程职责及上下游参数传递契约、双击下钻进入单个子流程画布与 `返回 Main`；2) `prompts.py` 与前端对话根据 `canvas_scope`（`main` vs `subflow`）隔离 AI 上下文，实现先搭建 Main 主流程与子流程框架，再分段开发单个子流程，避免复杂流程上下文溢出；3) 交付手册去掉三合一，精简用户手册为「整体运行过程/怎么用/输入材料/输出材料/注意事项」5 大通俗板块，并新增第 4 类「SIT 测试报告（`sit`）」及纯标准库 7 页签 `.xlsx`（`說明`、`前置條件`、`測試數據`、`測試用例`、`缺陷記錄`、`結果匯總` 含 `COUNTIF`/`COUNTIFS` 公式、`待確認事項`）原生 Excel 导出。
  - 验证/遗留：后端 `python -m unittest discover -s _cloud_server_ref/tests -p "test_*.py" -v` 25/25 通过（含 Python 3.8 AST 检查）；RPA 前端文件 `eslint` 0 错误 0 警告；`npm run build` (`tsc -b && vite build`) 成功；待进入 Phase 4 (`DCM_RemoteAgent.exe` UIA 采集模式) 及静态前端打包上云调优。
- `[2026-12-07 18:10]` `[Local]` 修复生成手册下载失败与遮挡提示问题，并完成 Phase 4（`DCM_RemoteAgent` UIA 元素拾取器与元素库实时联动）
  - 涉及文件：`src/pages/RPAWorkbench/index.tsx`, `src/pages/RPAWorkbench/components/{ExportManualModal,RightDrawer}.tsx`, `src/store/useRpaStore.ts`, `tools/{uia_capturer,remote_control_agent}.py`, `DCM_RemoteAgent.spec`, `_cloud_server_ref/tests/test_uia_capturer.py`
  - 关键改动：1) 修复 `ExportManualModal.tsx` 中同步 `URL.revokeObjectURL` 竞争与 `base64` 清洗解码问题，延迟 10s 释放下载链接，将工作台 Toast 提升至 `z-[100]` 并在弹窗内增设显式错误横幅（自动提示云端后端未同步导致的 `manual_type` 400）；2) 新增 `tools/uia_capturer.py` 并升级 `tools/remote_control_agent.py`（v2.0）与 `DCM_RemoteAgent.spec`，支持 `Ctrl+Alt+Shift+C` 全局热键与 `3 秒延迟拾取`，采用 `comtypes` 内存模式（+ Win32 降级）提取 UIA 树、自动脱敏后生成艺赛旗 `EP_CONTROL_PATH`；3) `RightDrawer.tsx` 元素库新增代理 WS 实时接入、自动脱敏入库开关及「插入 UIA点击 / UIA取文本」一键入画布。
  - 验证/遗留：后端/代理单元测试 29/29 通过；RPA 前端文件 `eslint` 0 错误 0 警告；`npm run build` 成功；待用户同步后端与部署前端 `dist/` 至云端并真机试运行 `DCM_RemoteAgent.exe`。
- `[2026-12-10 15:50]` `[Local]` 消除黑框闪烁与页面异常刷新，上线对话重新回答/中断恢复/断线自动续接及默认 1 天清理服务日志
  - 涉及文件：`tools/{service_logger,agy_bridge}.py`, `_cloud_server_ref/app/rpa/{service_log,schemas,redis_bridge}.py`, `_cloud_server_ref/app/routers/rpa.py`, `_cloud_server_ref/tests/{test_py38_compat,test_service_log_and_recovery}.py`, `vite.config.ts`, `src/types/rpa.ts`, `src/utils/rpaApi.ts`, `src/store/useRpaStore.ts`, `src/pages/RPAWorkbench/{index.tsx,components/{StageChatPanel,ServiceLogModal}.tsx}`
  - 关键改动：1) `agy_bridge.py` 全部 4 处 `agy.exe` 子进程调用加 `CREATE_NO_WINDOW` 并将 `agy usage` 周期探频降至每 5 分钟，消灭屏幕黑框闪烁；2) `vite.config.ts` 忽略非前端文件变动防 HMR 刷新，并将 `selectProject` 同步改为静默刷新防整页闪烁卸载；3) 后端 `rpa_project_chat` 与 HTTP SSE 彻底解耦（`asyncio.create_task` + Redis 活跃任务快照与事件通道 + `GET /active-task` & `/tasks/{id}/stream`），刷新后自动续接正在运行的推理并持久化当前工程与 Main/子流程画布；4) 支持消息级「重新回答（`regenerate`）」与中断半截输出保留+「继续完成 / 恢复工程（`continue`）」；5) 前后端上线统一「服务日志」系统及 `ServiceLogModal.tsx` 排查弹窗，按日 JSONL 落盘默认 1 天自动清理过期日志。
  - 验证/遗留：全量单元测试 33/33 通过（含 Python 3.8 AST 检查）；RPA 前端文件 `eslint` 0 错误 0 警告；`npm run build` 成功；待用户同步后端至云端并重启 `npm run dev` 与 `agy_bridge.py`。
- `[2026-12-10 18:05]` `[Local]` 修复主画布删除子流程保存复现问题，并落地全画布「开始」起点、Main 逻辑组件、左键框选/右键拖动、全选/工程导出导入及 Main 批量展开编译
  - 涉及文件：`_cloud_server_ref/app/rpa/{component_registry,skeleton,flow_builder,flow_decompiler,prompts,schemas}.py`, `_cloud_server_ref/app/routers/rpa.py`, `_cloud_server_ref/tests/{test_rpa_compiler,test_rpa_phase3_kb_and_doc}.py`, `src/types/rpa.ts`, `src/utils/rpaApi.ts`, `src/store/useRpaStore.ts`, `src/pages/RPAWorkbench/{index.tsx,components/{MainFlowCanvas,FlowCanvas,RpaFlowNode,CompileResultModal}.tsx}`
  - 关键改动：1) 修复 `update_rpa_project` 与 `_ensure_main_flow` 导致的删库不同步缺陷（`sync_subflows=True` 自动清理数据库已移除子流程，`DELETE /subflows` 返回更新后列表并禁自动回补）；2) 为 Main 主画布及全部子流程强制植入不可删除的「开始（`start`）」起点，编译至艺赛旗 `flow_copy` 时自动跳过虚拟 `start` 节点（单选开始时合法返回 `NodeList: [] / LineList: []`）；3) Main 画布支持添加与连线 `if`/`for`/`while`/`try`/`sequence`/`wait`/`log`/`raise` 逻辑组件并可框选子流程展开内部全部组件批量编译为单一 `flow_copy` 或按子流程页签分别复制；4) 双画布统一左键框选（`selectionOnDrag`）、右键拖动画布（`panOnDrag={[2]}`）、`Ctrl+A`/「全选」与 `.rpa-project.json` 完整工程导出/导入。
  - 验证/遗留：后端全量单元测试 34/34 通过（含 Python 3.8 AST 检查、黄金样本坐标往返及 `start`/Main 批量编译用例）；RPA 前端文件 `eslint` 0 错误 0 警告；`npm run build` (`tsc -b && vite build`) 成功；待用户同步后端补丁至云端。
- `[2026-12-10 18:35]` `[Local]` 上线子流程自动连续开发模式、框选模块交 AI 定向修改与 `sf_` 英文前缀命名规范
  - 涉及文件：`_cloud_server_ref/app/rpa/{skeleton,db,prompts,schemas}.py`, `_cloud_server_ref/app/routers/rpa.py`, `_cloud_server_ref/tests/test_rpa_phase2_db_and_scanner.py`, `src/types/rpa.ts`, `src/utils/rpaApi.ts`, `src/store/useRpaStore.ts`, `src/pages/RPAWorkbench/{index.tsx,components/{StageChatPanel,MainFlowCanvas,FlowCanvas}.tsx}`
  - 关键改动：1) 新增「自动连续开发」开关（`localStorage` 持久化）与「一键自动开发」队列（按 Main 主画布 BFS 拓扑序依次切换并开发未验收子流程，支持随时「暂停」及单子流程完成后自动推进后续子流程）；2) 支持在 Main/子流程画布左键框选节点后点击「AI 修改选中(N)」或直接发消息，经 `selected_node_ids` 全链路传参至 Prompt（自动挂载关联节点 JSON、连线与 `modules/*.py` 源码并禁止误改未选中模块）；3) 统一禁止子流程名以数字开头：`skeleton.py` 新增 `normalize_subflow_name`、默认 5 层骨架改为 `sf_00_...`~`sf_99_...`，`db.py` 幂等迁移历史记录，`routers/rpa.py` 与前端输入同步自动补齐 `sf_` 前缀。
  - 验证/遗留：后端单元测试 35/35 通过（含 Python 3.8 AST 检查、历史库迁移及框选 Prompt 构造用例）；RPA 前端文件 `eslint` 0 错误 0 警告；`npm run build` (`tsc -b && vite build`) 成功；待用户同步后端文件至云端。
- `[2026-12-11 11:38]` `[Local]` 优化 AI 对话复制、右侧代码抽屉拉伸折叠、Python 模块极简展示及顺序剪贴板（第1次贴名 / 第2次自动贴代码并切下一模块）
  - 涉及文件：`tools/agy_bridge.py`, `_cloud_server_ref/app/rpa/{schemas,redis_bridge}.py`, `_cloud_server_ref/app/routers/rpa.py`, `_cloud_server_ref/tests/test_agy_and_redis_bridge.py`, `src/utils/rpaApi.ts`, `src/pages/RPAWorkbench/components/{StageChatPanel,RightDrawer}.tsx`
  - 关键改动：1) [StageChatPanel.tsx](file:///d:/Desktop/我的项目/AI_Transfer/src/pages/RPAWorkbench/components/StageChatPanel.tsx) 为每条助手回复底部增加「复制」按钮；2) [RightDrawer.tsx](file:///d:/Desktop/我的项目/AI_Transfer/src/pages/RPAWorkbench/components/RightDrawer.tsx) 增加左边缘拖拽调宽（300~860px 并持久化 `localStorage`）、宽窄切换与显眼「展开 / 折叠」控制（折叠态附 4 页签快捷展开入口）；3) 保留模块下拉选择并自动隐藏多余的 `modules/` 前缀、移除冗余第二行文件名与概述输入框（仅点击 `+` 新建时出现简洁命名框）；4) 新增「复制代码」与「复制名+码 → 下一个」按钮，经 `POST /api/rpa/bridge/clipboard-queue` 与本地 [agy_bridge.py](file:///d:/Desktop/我的项目/AI_Transfer/tools/agy_bridge.py) `SequentialClipboardManager`（Win32 `ctypes` 原生剪贴板 + `Ctrl+V` 边沿检测）实现第 1 次 `Ctrl+V` 贴纯模块名（不含 `.py`）、第 2 次 `Ctrl+V` 自动贴代码，并自动跳转至下一个模块页面。
  - 验证/遗留：全量 Python 单元测试 37/37 通过（含顺序剪贴板队列与 Redis 下发用例 + Python 3.8 AST 校验）；RPA 前端文件 `eslint` 0 错误 0 警告；`npm run build` (`tsc -b && vite build`) 成功；待用户同步后端至云端并重启 `agy_bridge.py` 生效顺序剪贴板。
- `[2026-12-11 12:00]` `[Local]` 移除主画布顶部批量复制按钮、新增子流程卡片独立顺序复制（先名后内部组件）及双画布全操作 `Ctrl+Z` 撤销
  - 涉及文件：`src/utils/rpaApi.ts`, `src/store/useRpaStore.ts`, `src/pages/RPAWorkbench/components/{MainFlowCanvas,FlowCanvas}.tsx`
  - 关键改动：1) 移除 [MainFlowCanvas.tsx](file:///d:/Desktop/我的项目/AI_Transfer/src/pages/RPAWorkbench/components/MainFlowCanvas.tsx) 顶部「批量复制为艺赛旗组件」与 `useRpaStore.ts`/`rpaApi.ts` 对应入口；2) 为主画布每个子流程卡片底部新增独立 **「复制」** 按钮，调用 `copySubflowNameAndFlowCopy` 自动通过 `normalizeSubflowName` 保证名称不以数字开头并编译该子流程内部全部组件，联动 `agy_bridge.py` 顺序剪贴板实现第 1 次 `Ctrl+V` 贴子流程名、第 2 次 `Ctrl+V` 自动贴内部组件 `flow_copy`；3) 为 Main 主画布与子流程画布统一上线完整 50 步撤销栈及顶栏 **「撤销」** 按钮 / 全局 `Ctrl+Z` 快捷键（完整覆盖 **自动排版**、节点拖拽、删除、新增、连线及属性修改，输入框/代码编辑器焦点内自动避让）。
  - 验证/遗留：RPA 前端文件 `eslint` 0 错误 0 警告；`npm run build` (`tsc -b && vite build`) 成功；后端 Python 单元测试 37/37 通过。本次纯前端改动，直接刷新或重启本地 `npm run dev` 即可体验。
- `[2026-12-11 12:04]` `[Local]` 修复 Main 主画布刷新白屏问题（消除 `useEffect` 无限重渲染闭环并增设 `RpaErrorBoundary`）
  - 涉及文件：`src/pages/RPAWorkbench/{index.tsx,components/MainFlowCanvas.tsx}`
  - 关键改动：1) 在 [MainFlowCanvas.tsx](file:///d:/Desktop/我的项目/AI_Transfer/src/pages/RPAWorkbench/components/MainFlowCanvas.tsx) 使用 `nodesRef` / `edgesRef` 替代 `handleRemoveSubflowFromCanvas` 对 `edges` 状态的直接依赖，切断 `useEffect -> setEdges -> callback 重建 -> useEffect` 死循环导致 React 抛 `Maximum update depth exceeded` 白屏的问题；2) 在 [index.tsx](file:///d:/Desktop/我的项目/AI_Transfer/src/pages/RPAWorkbench/index.tsx) 新增 `RpaErrorBoundary` 局部错误边界兜底，防止异常直接导致整页空白。
  - 验证/遗留：RPA 前端文件 `eslint` 0 错误 0 警告；`npm run build` (`tsc -b && vite build`) 成功。
- `[2026-12-11 12:26]` `[Local]` 上线画布「删除选中」按钮、需求前置门禁与不抢画布的后台自动开发，及初始化 Main 标准 Try/IF 逻辑控制骨架
  - 涉及文件：`_cloud_server_ref/app/rpa/skeleton.py`, `_cloud_server_ref/app/routers/rpa.py`, `_cloud_server_ref/tests/test_rpa_phase3_kb_and_doc.py`, `src/store/useRpaStore.ts`, `src/components/layout/Sidebar.tsx`, `src/pages/RPAWorkbench/components/{MainFlowCanvas,FlowCanvas,StageChatPanel}.tsx`
  - 关键改动：1) 双画布工具栏新增「删除选中」按钮（支持节点、卡片与连线批量删除并自动压入撤销栈，保留 `start` 与至少 1 个子流程保护）；2) 重构自动连续开发机制：`startAutoDevQueue` 强制要求完成「需求对齐」沟通并离开需求阶段方可触发，通过 `sendChat` 的 `overrideProjectId`/`overrideCanvasScope`/`overrideSubflowId`/`overrideStage` 与 `selectProject(..., { silent: true })` 差异合并，实现**纯后台开发下一子流程**而不抢占当前画布、且切换至其他导航页时（Sidebar RPA 图标绿灯提示）仍可稳定后台运行；3) `build_default_main_flow` 注入全局 `Try` 异常捕获（`logic_try_main`）及初始化/前置准备两个 `IF` 分支节点（`logic_if_init`、`logic_if_prepare`）并连至 `sf_99`，清晰展示异常与分支流向。
  - 验证/遗留：后端 Python 单元测试 37/37 通过（含 3.8 AST 检查与 Main 9 节点逻辑骨架断言）；`eslint` 0 错误 0 警告；`npm run build` (`tsc -b && vite build`) 成功；待用户整包同步后端至云端并刷新本地前端。
- `[2026-12-11 13:06]` `[Local]` 修复 AI 流式完成后长篇梳理与待确认问题被 `assistant_reply` 单句覆盖折叠的问题
  - 涉及文件：`_cloud_server_ref/app/rpa/agy_parser.py`, `_cloud_server_ref/app/routers/rpa.py`, `_cloud_server_ref/tests/test_agy_and_redis_bridge.py`
  - 关键改动：1) [agy_parser.py](file:///d:/Desktop/我的项目/AI_Transfer/_cloud_server_ref/app/rpa/agy_parser.py) 升级 `extract_json_from_response` 遍历多围栏块优先提取 Flow IR 对象（避免示例块遮蔽），并新增 `format_assistant_display_text`：混合 Markdown + Flow IR 回复时**完整保留 Markdown 梳理、表格与待确认问题及非 IR 示例块**，仅剔除已自动同步画布的 Flow IR JSON 块并在底部附带去重后的 `assistant_reply` 摘要；纯 JSON / `--json-schema` 模式维持展示 `assistant_reply`；2) [rpa.py](file:///d:/Desktop/我的项目/AI_Transfer/_cloud_server_ref/app/routers/rpa.py) `_run_project_chat_job` 完成分支改用 `format_assistant_display_text(final_response, final_flow_ir)`，不再整段覆盖正文。
  - 验证/遗留：后端 Python 单元测试 38/38 通过（含新增多围栏/混合 Markdown/裸 JSON/纯 JSON 5 场景断言与 Python 3.8 AST 检查）；待用户整包同步后端至云端后，对历史单句消息点「重新回答」即可还原完整梳理。
- `[2026-12-11 13:29]` `[Local]` 修复子流程对话输出未能稳定同步生成右侧 `modules/*.py` 代码模块的问题
  - 涉及文件：`_cloud_server_ref/app/rpa/{agy_parser,prompts}.py`, `_cloud_server_ref/app/routers/rpa.py`, `_cloud_server_ref/tests/test_agy_and_redis_bridge.py`
  - 关键改动：1) [agy_parser.py](file:///d:/Desktop/我的项目/AI_Transfer/_cloud_server_ref/app/rpa/agy_parser.py) 新增 `extract_python_modules_from_response`，兼容 Flow IR 中的 `python_modules` / `modules` / `subflow.python_modules` 列表及 dict 映射（含 `path`/`content`/`source_code`/`description` 等别名键），并支持从 Markdown ` ```python ` / ` ```py ` 围栏代码块兜底提取带路径注释/文档的完整模块（自动跳过 `# 【节点功能】` 画布短片段）；2) [prompts.py](file:///d:/Desktop/我的项目/AI_Transfer/_cloud_server_ref/app/rpa/prompts.py) 在子流程与 Main 提示词中补充 `python_modules` 明确 JSON 字段示例与禁漏规范；3) [rpa.py](file:///d:/Desktop/我的项目/AI_Transfer/_cloud_server_ref/app/routers/rpa.py) `_apply_flow_ir_updates` 接入新提取器，支持仅输出 Markdown Python 模块时也自动落库至 `rpa_modules`，并在应用异常分支补充 `log_service_event("apply_flow_ir_error")` 记录。
  - 验证/遗留：后端 Python 单元测试 39/39 通过（含新增多格式/别名键/dict/Markdown 兜底提取与节点片段防误判用例 + Python 3.8 AST 检查）；待用户同步后端补丁至云端并在对应子流程页面点击「重新回答」或继续开发验证。
- `[2026-12-11 14:15]` `[Local]` 打通 `EP_RET` 输出变量编译/反编译、上线知识库 `L5 组件` 一键学习闭环，并内置未知组件禁猜纪律
  - 涉及文件：`_cloud_server_ref/app/rpa/{component_registry,flow_decompiler,flow_builder,kb_engine,prompts,schemas}.py`, `_cloud_server_ref/app/routers/rpa.py`, `_cloud_server_ref/tests/{test_rpa_compiler,test_rpa_phase3_kb_and_doc}.py`, `src/types/rpa.ts`, `src/utils/rpaApi.ts`, `src/pages/RPAWorkbench/components/KnowledgeBasePanel.tsx`
  - 关键改动：1) `component_registry.py` 新增 `extract_ret_var`，将 `wait` / `cloud_get_var` / `get_screen_lock` / `uia_gettext` 的 `EP_RET.EPin_Ret1` 改为真实写入 `params.output_var`（Base64），`flow_decompiler.py` 无损解包还原 `output_var` 与未知节点 `raw_inputs`，`flow_builder.py` 对未填 `output_var` 且未连 `EPin_Ret1` 蓝线的组件追加 `bind_output_var` 清单提醒；2) `kb_engine.py` 新增 `L5` 组件规格卡层级、`extract_component_spec_from_flow_copy` 解析器及组件标识精确检索提权（+10.0），并将 `development` 阶段 `STAGE_KB_LAYERS` 扩展为全层 `["L1", "L2", "L3", "L4", "L5"]`（`rpa.py` 新增 `POST /api/rpa/kb/parse-component` 并将子流程描述/已有节点纳入 RAG 检索，`top_k=6`/`max_chars=3200`）；3) `prompts.py` 注入 `_COMPONENT_DISCIPLINE`，明确 `get_screen_lock` 返回 `1/0` 整数及未确认组件严禁猜测（优先自写 Python 模块或主动向用户发问确认）；4) 前端 `KnowledgeBasePanel.tsx` 上线 `L5` 筛选与 **「学习组件」** 弹窗，粘贴设计器 `flow_copy` 一键提取 `NodeSubType`/`ir_type`/`EPin_Ret1`/示例变量名并补充返回值与使用场景入库生效。
  - 验证/遗留：后端 Python 单元测试 41/41 通过（含 `test_py38_compat.py`、真实锁屏 `EP_RET` 往返与 `L5` 组件 RAG 用例）；`eslint` 0 错误 0 警告；`npm run build` (`tsc -b && vite build`) 成功；待用户全量部署后端补丁并刷新本地前端页面。
- `[2026-12-11 14:45]` `[Local]` 修复「导出工程」500 异常、取消 AI 对话自动滚底并新增「回到底部」悬浮按钮、统一子流程纯英文命名规范
  - 涉及文件：`_cloud_server_ref/app/routers/rpa.py`, `_cloud_server_ref/app/rpa/{skeleton,prompts}.py`, `_cloud_server_ref/tests/test_rpa_phase2_db_and_scanner.py`, `src/types/rpa.ts`, `src/pages/RPAWorkbench/components/StageChatPanel.tsx`
  - 关键改动：1) 移除 [rpa.py](file:///d:/Desktop/我的项目/AI_Transfer/_cloud_server_ref/app/routers/rpa.py) `export_rpa_project_bundle` 中误残留的 `req_selected_ids` 代码段（引用未定义 `req`/`project_dict`/`active_subflow`），消除导出工程 500；2) 重构 [StageChatPanel.tsx](file:///d:/Desktop/我的项目/AI_Transfer/src/pages/RPAWorkbench/components/StageChatPanel.tsx) 滚动控制：彻底移除流式输出及完成后的自动 `scrollIntoView` 抢滚动，并在消息区右下角增加一键 **「回到底部」** 悬浮按钮（未在底部时显示，流式期间附脉冲指示）；3) 统一前后端 `normalize_subflow_name` / `normalizeSubflowName`、[skeleton.py](file:///d:/Desktop/我的项目/AI_Transfer/_cloud_server_ref/app/rpa/skeleton.py) 与 [prompts.py](file:///d:/Desktop/我的项目/AI_Transfer/_cloud_server_ref/app/rpa/prompts.py) 为纯 ASCII 小写蛇形命名 `sf_<layer>_<english_snake_case>`（默认 5 层：`sf_00_init_env` / `sf_01_prepare_data` / `sf_02_core_business` / `sf_98_post_hooks` / `sf_99_error_cleanup`），中文职责统一放在 `description` 备注中，防跨客户环境解压乱码。
  - 验证/遗留：后端 Python 单元测试 42/42 通过（含 `export_rpa_project_bundle` AST 作用域检查与全英文命名断言）；`eslint` 0 错误 0 警告；`npm run build` (`tsc -b && vite build`) 成功；待用户整包同步后端至云端并刷新本地前端页面。
- `[2026-12-11 15:10]` `[Local]` 上线 Antigravity 风格双模型编排器（高级指挥 → 低级执行）与自定义外部模型 API 持久化接入管理
  - 涉及文件：`_cloud_server_ref/app/rpa/{db,schemas,llm_providers,orchestrator}.py`, `_cloud_server_ref/app/routers/rpa.py`, `_cloud_server_ref/tests/test_orchestrator_and_providers.py`, `src/types/rpa.ts`, `src/utils/rpaApi.ts`, `src/store/useRpaStore.ts`, `src/pages/RPAWorkbench/{index.tsx,components/{StageChatPanel,ModelProviderModal}.tsx}`
  - 关键改动：1) 新增 `rpa_model_providers` SQLite 表及 `GET/POST/PUT/DELETE /api/rpa/models/providers` + `POST /api/rpa/models/providers/test` 接口，支持接入 OpenAI 兼容与 Anthropic 原生 API，首次填写后云端持久化并脱敏返回（编辑留空保留原 Key）；2) 新建 [llm_providers.py](file:///d:/Desktop/我的项目/AI_Transfer/_cloud_server_ref/app/rpa/llm_providers.py) 统一流式调用器与 [orchestrator.py](file:///d:/Desktop/我的项目/AI_Transfer/_cloud_server_ref/app/rpa/orchestrator.py) 两阶段编排器（阶段 1 高级指挥官只出精简《执行工单》或 `[DIRECT_REPLY]` 直接答复跳过阶段 2，阶段 2 低级执行者按工单产出完整 Flow IR 与 `modules/*.py` 并自动落库同步画布与右侧模块）；3) 前端新增 [ModelProviderModal.tsx](file:///d:/Desktop/我的项目/AI_Transfer/src/pages/RPAWorkbench/components/ModelProviderModal.tsx)（内置 DeepSeek/Qwen/Kimi/硅基流动/OpenRouter/Claude 快捷模板与一键测连通）及对话底栏 **「直接 | 编排」** 切换器与双模型下拉（支持 `agy` 与已保存外部 `api:` 模型自由混搭）。
  - 验证/遗留：后端 Python 单元测试 46/46 通过（含 OpenAI/Anthropic SSE 流式解析、API Key 脱敏、编排器直答/工单及 Python 3.8 AST 检查）；`eslint` 0 错误 0 警告；`npm run build` (`tsc -b && vite build`) 成功；待用户整包同步后端至云端并刷新本地前端页面。
- `[2026-12-11 16:30]` `[Local]` 全面完成 8 项工作台架构、质量、安全性、交付体验与工程构建优化
  - 涉及文件：`_cloud_server_ref/app/rpa/{secret_crypto,quality_checker,prompts,orchestrator,schemas,kb_engine,db,doc_generator}.py`, `_cloud_server_ref/app/rpa/routers/{__init__,common,bridge_and_compiler,models,kb,projects,chat}.py`, `_cloud_server_ref/app/routers/rpa.py`, `_cloud_server_ref/tests/{test_py38_compat,test_rpa_phase2_db_and_scanner,test_optimizations_all}.py`, `tools/{uia_capturer,remote_control_agent}.py`, `scripts/deploy_cloud.ps1`, `vite.config.ts`, `src/{App.tsx,types/rpa.ts,utils/rpaApi.ts,store/useRpaStore.ts}`, `src/pages/RPAWorkbench/{index.tsx,components/{StageChatPanel,RightDrawer,KnowledgeBasePanel}.tsx}`
  - 关键改动：1) **Token 压缩与用量可见 (#1)**：同一 `agy` 会话续聊自动启用增量 Prompt（跳过重复静态规范与历史摘要），编排器指挥官使用高密度 `build_compact_planner_context`，前端每条助手消息与头部显示本轮 `↑/↓` 与累计 Token；2) **落库静态自检与一键修复 (#2)**：新增 [quality_checker.py](file:///d:/Desktop/我的项目/AI_Transfer/_cloud_server_ref/app/rpa/quality_checker.py)，落库后自动校验 Python 3.8 AST、`start_task` 入口、6 要素文档头、高危硬编码、画布 `modules.<name>` 引用与返回值组件绑定，对话流内直接展示结果与 **「一键让 AI 修复」**；3) **编排器「先审工单」门控 (#3)**：支持勾选「先审工单」，指挥官出单后暂停并在消息内提供可编辑工单框与 **「确认并派发执行者落地」** 按钮；4) **内置 L5 种子与对话快捷学组件 (#4)**：`init_rpa_tables` 幂等预置 5 个高频组件契约卡（`get_screen_lock`/`cloud_get_var`/`if`/`unlock_screen`/`uia_gettext`），助手消息操作栏新增 **「教组件」** 直达知识库学习弹窗；5) **一键标准交付 `.zip` (#5)**：新增 `build_delivery_zip_bytes` 与 `GET /api/rpa/projects/{id}/export-delivery-zip`，前端工具栏新增 **「交付包 (.zip)」**（含 `config.ini`、`modules/*.py`、纯 ASCII `flows/*.flow_copy.json`、3 份 `.docx` 手册、SIT `.xlsx` 报告与 `README_DELIVERY.txt`）；6) **Phase 4 UIA DPI/权限加固 (#6)**：[uia_capturer.py](file:///d:/Desktop/我的项目/AI_Transfer/tools/uia_capturer.py) 启用 `Per-Monitor V2` DPI 感知与 UIPI 跨权限提权告警；7) **前后端模块化拆解与分包 (#7)**：将原 4,212 行 `rpa.py` 拆分为 `app/rpa/routers/` 下 5 个领域子路由 + 1 个 21 行聚合入口；`App.tsx` 全页面 `React.lazy` + `vite.config.ts` Rolldown `manualChunks` 分包后主入口 chunk 由 ~2.53 MB 降至 `102.01 kB`；8) **API Key 加密落库与一键部署脚本 (#8)**：新增 [secret_crypto.py](file:///d:/Desktop/我的项目/AI_Transfer/_cloud_server_ref/app/rpa/secret_crypto.py)（`enc_v1:` PBKDF2 + CTR + HMAC）保护外部模型密钥，新增 [deploy_cloud.ps1](file:///d:/Desktop/我的项目/AI_Transfer/scripts/deploy_cloud.ps1) 单测门禁 + 打包部署重启健康检查脚本。
  - 验证/遗留：后端 Python 单元测试 **54/54 全部通过**（含自动递归扫描 `app/rpa/` 与 `app/routers/rpa.py` 的 Python 3.8 AST 检查及全拆分路由无未定义变量检查）；修改涉及的 8 个前端文件 `eslint` 0 错误 0 警告；`npm run build` (`tsc -b && vite build`) 成功；待执行 `.\scripts\deploy_cloud.ps1` 将后端全量包同步至云端并重启 `netdisk` 服务。
- `[2026-12-16 13:38]` `[Local]` 完成 Milestone 1 (M1)：同步修改清单、原生艺赛旗工程导出器、ISRPA 依赖白名单与邮件双保险门控
  - 涉及文件：`_cloud_server_ref/app/rpa/{isearch_sdk_catalog,sync_manifest,isearch_project_io,quality_checker,skeleton,prompts,doc_generator}.py`, `_cloud_server_ref/app/rpa/routers/{chat,projects}.py`, `_cloud_server_ref/tests/test_milestone1_native_and_sync.py`, `src/{types/rpa.ts,utils/rpaApi.ts,store/useRpaStore.ts}`, `src/pages/RPAWorkbench/{index.tsx,components/{SyncManifestCard,StageChatPanel}.tsx}`
  - 关键改动：1) 新增 [isearch_sdk_catalog.py](file:///d:/Desktop/我的项目/AI_Transfer/_cloud_server_ref/app/rpa/isearch_sdk_catalog.py)，内置 Python 3.8 标准库 + 实机 ISRPA 2025.2.0.163 预装第三方包/官方 SDK（`ubpa`/`iresource` 等）白名单，拦截未预装三方库引用；2) 新增 [sync_manifest.py](file:///d:/Desktop/我的项目/AI_Transfer/_cloud_server_ref/app/rpa/sync_manifest.py)，落库前后快照对比生成精确《设计器同步修改清单》（过滤未变化重复输出项），并接入 [chat.py](file:///d:/Desktop/我的项目/AI_Transfer/_cloud_server_ref/app/rpa/routers/chat.py) 与前端 [SyncManifestCard.tsx](file:///d:/Desktop/我的项目/AI_Transfer/src/pages/RPAWorkbench/components/SyncManifestCard.tsx)（支持模块一键 `复制名+码`、子流程 `跳转画布/复制流程` 与同步勾选持久化）；3) 新增 [isearch_project_io.py](file:///d:/Desktop/我的项目/AI_Transfer/_cloud_server_ref/app/rpa/isearch_project_io.py) 与 `GET /api/rpa/projects/{id}/export-isearch-project`，直接生成可由 `RPAStudio.exe` 打开的原生工程（`Project.pro`、`Project.inf`、`Project.int`、`Main.seq`、`*.seq` 含真实 `EnumWidget_Begin` 与连线、`codes/modules/*`、`conf/config.ini`），同时内嵌至标准交付包 `isearch_project/`；4) 升级 [quality_checker.py](file:///d:/Desktop/我的项目/AI_Transfer/_cloud_server_ref/app/rpa/quality_checker.py)、[skeleton.py](file:///d:/Desktop/我的项目/AI_Transfer/_cloud_server_ref/app/rpa/skeleton.py) 与 [prompts.py](file:///d:/Desktop/我的项目/AI_Transfer/_cloud_server_ref/app/rpa/prompts.py)，强制邮件发信必须走 `[mail] send_mode=draft` + `[mail] recipient_whitelist`（默认 `EB.DEMO@ebhk.com`）双门控，并预置 `[sit] enable_evidence=true` 与 SIT 取证规划规范。
  - 验证/遗留：后端 Python 单元测试 **58/58 全部通过**（含 M1 新增 4 组断言、`test_py38_compat.py` 全量 3.8 语法扫描、路由无未定义变量检查）；6 个新增/修改前端文件 `eslint` 0 错误 0 警告；`npm run build` (`tsc -b && vite build`) 成功。下一步等待用户云端部署并在 `RPAStudio.exe` 中实机验证导出原生工程，之后推进 Milestone 2（客户机零安装绿色代理 + 云端网关 + 6 阶段环境探测）。
- `[2026-12-16 14:20]` `[Local]` 修复 AI 修改时覆盖错乱与重复生成子流程问题：上线跨画布服务端 JSON 增量修改、画布清空重绘与「刷新画布」、对话撤销还原及艺赛旗单流出口/`Try异常` 3 引脚规范
  - 涉及文件：`_cloud_server_ref/app/rpa/{db,sync_manifest,flow_patcher,skeleton,agy_parser,prompts,orchestrator,quality_checker}.py`, `_cloud_server_ref/app/rpa/routers/{common,chat,projects}.py`, `_cloud_server_ref/tests/test_flow_patch_undo_and_integrity.py`, `src/{types/rpa.ts,utils/rpaApi.ts,store/useRpaStore.ts}`, `src/pages/RPAWorkbench/components/{StageChatPanel,MainFlowCanvas,FlowCanvas}.tsx`
  - 关键改动：1) **跨画布服务端 JSON 增量修改与防错乱**：新建 [flow_patcher.py](file:///d:/Desktop/我的项目/AI_Transfer/_cloud_server_ref/app/rpa/flow_patcher.py) 支持 `main_flow_patch`、`subflow_patch` 与跨画布 `subflows_patch` 数组（原地改接上下游含 `logic_try_main` 连线，禁止未传 `replace_all` 冲空原节点），并升级 [common.py](file:///d:/Desktop/我的项目/AI_Transfer/_cloud_server_ref/app/rpa/routers/common.py) `_apply_flow_ir_updates` 以 `match_existing_subflow_id` 精确去重与 `merge_main_architecture_safely` 保护既有拓扑；[prompts.py](file:///d:/Desktop/我的项目/AI_Transfer/_cloud_server_ref/app/rpa/prompts.py) 与 [orchestrator.py](file:///d:/Desktop/我的项目/AI_Transfer/_cloud_server_ref/app/rpa/orchestrator.py) 直传当前真实 Main JSON 拓扑并指导跨画布 `subflows_patch` + `main_flow_patch` 联动修改；2) **画布清空重绘与「刷新画布」**：[useRpaStore.ts](file:///d:/Desktop/我的项目/AI_Transfer/src/store/useRpaStore.ts) 新增 `canvasRenderNonce` 与 `refreshCanvasFromServer`，[MainFlowCanvas.tsx](file:///d:/Desktop/我的项目/AI_Transfer/src/pages/RPAWorkbench/components/MainFlowCanvas.tsx) 与 [FlowCanvas.tsx](file:///d:/Desktop/我的项目/AI_Transfer/src/pages/RPAWorkbench/components/FlowCanvas.tsx) 以 ReactFlow `key` 在服务端 JSON 更新/撤销/刷新后彻底清空并重新渲染，且顶部均新增 **「刷新画布」** 按钮；3) **对话撤销还原与一键去重**：[db.py](file:///d:/Desktop/我的项目/AI_Transfer/_cloud_server_ref/app/rpa/db.py) 新增 `rpa_project_snapshots`，[sync_manifest.py](file:///d:/Desktop/我的项目/AI_Transfer/_cloud_server_ref/app/rpa/sync_manifest.py) 新增无损快照保存、`restore_project_snapshot`（还原前自动留档 backup）与 `deduplicate_project_subflows`（含清理子流程多余双线）；[projects.py](file:///d:/Desktop/我的项目/AI_Transfer/_cloud_server_ref/app/rpa/routers/projects.py) 新增 `/snapshots`、`/restore`、`/deduplicate-subflows`，[StageChatPanel.tsx](file:///d:/Desktop/我的项目/AI_Transfer/src/pages/RPAWorkbench/components/StageChatPanel.tsx) 上线单轮 **「撤销此轮修改」**、顶部 **「历史还原」** 与 **「一键合并去重」**；4) **组件与连线完整性自检 & 对齐设计器单流出口**：[skeleton.py](file:///d:/Desktop/我的项目/AI_Transfer/_cloud_server_ref/app/rpa/skeleton.py) 移除普通子流程 `me_err_99` 双线并保留上游 `Try` 捕获，[MainFlowCanvas.tsx](file:///d:/Desktop/我的项目/AI_Transfer/src/pages/RPAWorkbench/components/MainFlowCanvas.tsx) 的 `Try异常` 升级为对齐艺赛旗的 3 引脚（`开始过程`/`异常过程`/`结束过程`），[quality_checker.py](file:///d:/Desktop/我的项目/AI_Transfer/_cloud_server_ref/app/rpa/quality_checker.py) 新增 `check_graph_integrity` 检查重名、非法组件、悬空边、起止可达性、单引脚多出边告警及未挂载子流程，并由 [chat.py](file:///d:/Desktop/我的项目/AI_Transfer/_cloud_server_ref/app/rpa/routers/chat.py) 每次变更后自动执行。
  - 验证/遗留：后端 Python 单元测试 **64/64 全部通过**（含 `test_py38_compat.py` 与路由无未定义变量检查）；6 个新增/修改前端文件 `eslint` 0 错误 0 警告；`npm run build` (`tsc -b && vite build`) 成功；待执行 `.\scripts\deploy_cloud.ps1` 部署至云端后，在页面点击「一键合并去重」并可测试跨画布改图 +「刷新画布」重绘效果。
- `[2026-12-16 15:05]` `[Local]` 修复实测 4 项联调缺陷：中英旧名去重失效、重复边 key、`main_flow_patch` 失效与复活、历史还原入口显眼化及原生 `.seq` 连线兼容
  - 涉及文件：`_cloud_server_ref/app/rpa/{sync_manifest,flow_patcher,component_registry,isearch_project_io}.py`, `_cloud_server_ref/app/rpa/routers/common.py`, `_cloud_server_ref/tests/{test_flow_patch_undo_and_integrity,test_milestone1_native_and_sync}.py`, `src/pages/RPAWorkbench/components/{MainFlowCanvas,StageChatPanel}.tsx`
  - 关键改动：1) **去重与唯一边 ID**：[sync_manifest.py](file:///d:/Desktop/我的项目/AI_Transfer/_cloud_server_ref/app/rpa/sync_manifest.py) `deduplicate_project_subflows` 改为按 `normalize_subflow_name` 分组（彻底兼容历史中文名如 `sf_00_初始化与环境校验` 与英文名 `sf_00_init_env` 映射冲突），保留丰富主干并同步清洗 DB `name` 为纯英文；`_dedup_edges`、[common.py](file:///d:/Desktop/我的项目/AI_Transfer/_cloud_server_ref/app/rpa/routers/common.py) `_ensure_main_flow` 与 [MainFlowCanvas.tsx](file:///d:/Desktop/我的项目/AI_Transfer/src/pages/RPAWorkbench/components/MainFlowCanvas.tsx) 均强制保证 `edge.id` 全局唯一，消除 React 重复 key 警告；2) **`main_flow_patch` 可靠落地**：[common.py](file:///d:/Desktop/我的项目/AI_Transfer/_cloud_server_ref/app/rpa/routers/common.py) 按存活优先构建 `name_to_id` 并对 `remove_node_ids` 中的子流程同步 `DELETE FROM rpa_subflows` 防止 `_ensure_main_flow` 复活空壳；[flow_patcher.py](file:///d:/Desktop/我的项目/AI_Transfer/_cloud_server_ref/app/rpa/flow_patcher.py) `_resolve_ref` 优先匹配当前存活子流程节点且为无 `pos` 新增逻辑节点自动计算不重叠坐标；[component_registry.py](file:///d:/Desktop/我的项目/AI_Transfer/_cloud_server_ref/app/rpa/component_registry.py) `wait` 兼容 `seconds` 别名、`try` 补全 `EPin_Flow_Out3`、`for` 补全 `RetPins`；3) **「历史还原」入口**：[StageChatPanel.tsx](file:///d:/Desktop/我的项目/AI_Transfer/src/pages/RPAWorkbench/components/StageChatPanel.tsx) 将顶部 `历史还原(N)` 升级为蓝底边框胶囊按钮，在 `撤销此轮修改` 旁增加 `历史快照` 快捷入口并自动联动刷新快照计数；4) **原生工程 `.seq` 连线对齐**：[isearch_project_io.py](file:///d:/Desktop/我的项目/AI_Transfer/_cloud_server_ref/app/rpa/isearch_project_io.py) 对照真机 `Net_down-1.0.0.30` 样本统一 `LineType = 0`、共享全局 `tag_counter` 消除跨文件 `NodeTag`/`NodePTag` 碰撞、归一化 `try`/`if`/`for`/`while`/`sequence` 出入引脚（如 `EPin_Flow_Out1`/`EPin_Flow_Out2`/`EPin_Sub_Out|1`）并将坐标偏移阈值扩大至 `< 2250`。
  - 验证/遗留：后端 Python 单元测试 **67/67 全部通过**（含新增中文旧名去重、测试 3 无 `pos` 插桩 `wait(seconds=2)` 与原生 `.seq` 连线/引脚规范化用例 + `test_py38_compat.py`）；`StageChatPanel.tsx` / `MainFlowCanvas.tsx` ESLint 0 错误；`npm run build` (`tsc -b && vite build`) 成功；待执行 `.\scripts\deploy_cloud.ps1` 部署至云端后在「测试邮件」工程复测测试 1/3/4/5。
- `[2026-12-16 17:55]` `[Local]` 完成 **Milestone 2 (M2)**：客户机免安装绿色代理（ISRPA 自带 `pythons.exe` 3.8）+ 云端跨 Worker 代理网关 + 6 阶段工作台（「环境探测」）+ 原生工程直推客户机 + 日志裸文本自动加引号
  - 涉及文件：`tools/{dcm_client_agent.py,start_client_agent.bat}`, `_cloud_server_ref/app/rpa/{client_agent_hub,component_registry,db,prompts,schemas}.py`, `_cloud_server_ref/app/rpa/assets/dcm_client_agent.py`, `_cloud_server_ref/app/rpa/routers/{bridge_and_compiler,common,projects}.py`, `_cloud_server_ref/tests/{test_milestone2_client_agent,test_py38_compat}.py`, `src/{types/rpa.ts,utils/rpaApi.ts,store/useRpaStore.ts}`, `src/pages/RPAWorkbench/{index.tsx,components/{ClientAgentModal,StageChatPanel}.tsx}`
  - 关键改动：1) **日志裸文本自动加引号**：[component_registry.py](file:///d:/Desktop/我的项目/AI_Transfer/_cloud_server_ref/app/rpa/component_registry.py) 新增 `ensure_python_expr_or_literal`，自动包裹非合法表达式的裸文本，防止艺赛旗运行报 `SyntaxError: invalid character in identifier`；2) **客户机零安装绿色代理**：新增单文件 [dcm_client_agent.py](file:///d:/Desktop/我的项目/AI_Transfer/tools/dcm_client_agent.py)（与 `assets/dcm_client_agent.py` 字节一致）及 [start_client_agent.bat](file:///d:/Desktop/我的项目/AI_Transfer/tools/start_client_agent.bat)，直接运行在 `ISRPA\Python\pythons.exe`（Python 3.8.10），支持 `env_probe`/`screenshot`/`inspect_windows`/`studio_status`/`open_studio`/`sync_project`（Studio 运行防占锁 + 覆盖前自动备份 `*_backup_*.zip` + 保留本地 `config.ini`）/`run_python`；3) **云端代理网关与 6 阶段工作台**：新建 [client_agent_hub.py](file:///d:/Desktop/我的项目/AI_Transfer/_cloud_server_ref/app/rpa/client_agent_hub.py)（Redis 跨 Worker 调度与动态生成 `DCM_ClientAgent.zip`），新增 `/ws/client-agent`、`/client-agents`、`/client-agents/download-package`、`/client-agents/{id}/rpc`、`/projects/{id}/env-probe`、`/projects/{id}/sync-to-agent`；工作台阶段条扩展为 6 阶段（新增 `env_probe` 环境探测）并自动将实机环境探测摘要注入 AI Prompt，前端新增 [ClientAgentModal.tsx](file:///d:/Desktop/我的项目/AI_Transfer/src/pages/RPAWorkbench/components/ClientAgentModal.tsx)。
  - 验证/遗留：后端 Python 单元测试 **71/71 全部通过**（含 M2 新增 4 组测试 + 全仓 Python 3.8 AST 检查）；`D:\Program Files (x86)\ISRPA\Python\pythons.exe -m py_compile tools/dcm_client_agent.py` 实机编译通过；6 个前端文件 ESLint 0 错误；`npm run build` (`tsc -b && vite build`) 成功；待部署云端后联调实机代理，之后进入 Milestone 3（`run_workflow` / `RPAPlayer` / `RPAExecutor` 试跑与 ReAct 闭环）。
- `[2026-12-17 11:20]` `[Local]` 完成 **Milestone 3 (M3)**：确定性 `codes/Main.py` 无头编译器 + 客户机 `pythons.exe` 无头试跑取证 + 邮件草稿安全拦截 + `rpa_run_records` 与自主程度开关 + AI ReAct 自动诊断修复 SSE 闭环
  - 涉及文件：`tools/dcm_client_agent.py`, `_cloud_server_ref/app/rpa/{assets/dcm_client_agent,client_agent_hub,db,isearch_project_io,schemas,skeleton}.py`, `_cloud_server_ref/app/rpa/routers/{common,projects}.py`, `_cloud_server_ref/tests/test_milestone3_exec_and_react.py`, `src/{types/rpa.ts,utils/rpaApi.ts,store/useRpaStore.ts}`, `src/pages/RPAWorkbench/components/{ClientAgentModal,StageChatPanel}.tsx`
  - 关键改动：1) **确定性无头工程编译器**：[isearch_project_io.py](file:///d:/Desktop/我的项目/AI_Transfer/_cloud_server_ref/app/rpa/isearch_project_io.py) 新增 `compile_project_to_main_py`（自动按 `Main` + 全量子流程拓扑生成可直接由 `pythons.exe` 独立执行的 `codes/Main.py`，支持 `-f <entry_flow>` 单子流程分段试跑、每节点 `[DCM_STEP]` 追踪锚点与 `modules.<name>` 调用），并在 [skeleton.py](file:///d:/Desktop/我的项目/AI_Transfer/_cloud_server_ref/app/rpa/skeleton.py) 为 `config_loader.TaskProcessor.execute` 补充 `conf/config.ini` 回退定位；2) **客户机绿色代理无头试跑与取证**：[dcm_client_agent.py](file:///d:/Desktop/我的项目/AI_Transfer/tools/dcm_client_agent.py)（及字节同步版 `assets/dcm_client_agent.py`）新增 `run_project` RPC（运行前强制校验 `[mail] send_mode = draft` 防实发误触，抽取 `last_step` / `Traceback` / 失败截图 / 可见窗口与工作产物文件清单），[client_agent_hub.py](file:///d:/Desktop/我的项目/AI_Transfer/_cloud_server_ref/app/rpa/client_agent_hub.py) 放行 `run_project` 并支持最长 `330s` 超时；3) **云端运行记录与 ReAct 自动修复闭环**：[db.py](file:///d:/Desktop/我的项目/AI_Transfer/_cloud_server_ref/app/rpa/db.py) 新增 `rpa_run_records` 表与 `rpa_projects.autonomy_mode`（`segmented` / `full_auto`）迁移，[projects.py](file:///d:/Desktop/我的项目/AI_Transfer/_cloud_server_ref/app/rpa/routers/projects.py) 新增 `GET /projects/{id}/run-records`、`POST /projects/{id}/run-on-agent` 与 `POST /projects/{id}/react-loop`（结合 `slice_debug_context` 切片精简定位报错节点、驱动 AI 出补丁、修复前自动留档快照并记录变更消息，最多 5 轮自动复测）；4) **前端试跑与 ReAct 控制台**：[ClientAgentModal.tsx](file:///d:/Desktop/我的项目/AI_Transfer/src/pages/RPAWorkbench/components/ClientAgentModal.tsx) 新增第 4 节完整控制台（自主模式开关、入口选择、单次试跑/启动或停止 ReAct、实时时间轴、`last_step` 与 Traceback 排查、截图与证据预览、一键发往对话排错），[StageChatPanel.tsx](file:///d:/Desktop/我的项目/AI_Transfer/src/pages/RPAWorkbench/components/StageChatPanel.tsx) `debugging` 阶段增加实机试跑与 ReAct 控制台快捷条。
  - 验证/遗留：后端 Python 单元测试 **76/76 全部通过**（含 M3 新增 5 组实机 `pythons.exe` 无头执行、`ZeroDivisionError` `last_step` 精准定位、`[mail] send_mode = send` 拦截与 DB 校验 + 全仓 Python 3.8 AST 检查）；`D:\Program Files (x86)\ISRPA\Python\pythons.exe -m py_compile tools/dcm_client_agent.py` 实机编译通过；5 个新增/修改前端文件 ESLint 0 错误；`npm run build` (`tsc -b && vite build`) 成功；待执行 `.\scripts\deploy_cloud.ps1` 部署至云端后，即可在客户机启动绿色代理进行全自动 ReAct 联调与 SIT 取证（Milestone 4）。
- `[2026-12-17 11:35]` `[Local & Cloud]` 完成 **Milestone 4 (M4)**：SIT 自动化测试套件 + 客户机实机取证采集（截图/日志/CSV/邮件草稿）+ SIT `.xlsx` 与交付包 `.zip` 自动回填 + 全栈一键打包部署至云端服务器
  - 涉及文件：`tools/dcm_client_agent.py`, `_cloud_server_ref/app/rpa/{assets/dcm_client_agent,client_agent_hub,db,doc_generator,schemas}.py`, `_cloud_server_ref/app/rpa/routers/{common,projects}.py`, `_cloud_server_ref/tests/test_milestone4_sit_and_evidence.py`, `scripts/deploy_cloud.ps1`, `src/{types/rpa.ts,utils/rpaApi.ts,store/useRpaStore.ts}`, `src/pages/RPAWorkbench/components/{ClientAgentModal,StageChatPanel}.tsx`
  - 关键改动：1) **客户机实机取证与 M3 参数对齐**：[dcm_client_agent.py](file:///d:/Desktop/我的项目/AI_Transfer/tools/dcm_client_agent.py)（与 `assets/dcm_client_agent.py` 字节一致）修复 `run_project` 对 `require_draft_mail`/`capture_screenshot_on_fail`/`screenshot_b64` 字段对齐，并新增 `collect_sit_evidence`（扫描 `sit_evidence`/`work_data`/`screenshots`/`logs`/`output` 分类生成图片缩略图/日志末尾摘录/CSV或JSON摘录/EML头部、只读安全采集 `OUTLOOK.EXE` 草稿箱并留存 `.msg`、采集收尾桌面截图），[client_agent_hub.py](file:///d:/Desktop/我的项目/AI_Transfer/_cloud_server_ref/app/rpa/client_agent_hub.py) 放行 `collect_sit_evidence`；2) **SIT 自动化测试编排与报告/交付包自动回填**：[db.py](file:///d:/Desktop/我的项目/AI_Transfer/_cloud_server_ref/app/rpa/db.py) 新增 `rpa_sit_executions` 表，[projects.py](file:///d:/Desktop/我的项目/AI_Transfer/_cloud_server_ref/app/rpa/routers/projects.py) 新增 `GET /projects/{id}/sit-executions` 与 `POST /projects/{id}/run-sit-suite`（同步工程 -> 逐子流程 + `Main` 无头试跑 -> `NFR-01` 安全合规检查 -> `collect_sit_evidence` 取证归档），[doc_generator.py](file:///d:/Desktop/我的项目/AI_Transfer/_cloud_server_ref/app/rpa/doc_generator.py) 升级 `_build_sit_report_data`、`generate_project_manual` 与 `build_delivery_zip_bytes` 自动加载最新 SIT 结果回填 `.xlsx`（Sheet 2 前置条件、Sheet 4 实测 Pass/Fail/缺陷编号/证据备注、Sheet 5 BUG 行，驱动 Sheet 6 `COUNTIFS` 自动算通过率）并将实机截图/日志摘录/`SIT_EVIDENCE_MANIFEST.json` 打入标准交付包 `.zip`；3) **前端 SIT 验收台**：[ClientAgentModal.tsx](file:///d:/Desktop/我的项目/AI_Transfer/src/pages/RPAWorkbench/components/ClientAgentModal.tsx) 新增第 5 节（测试范围选择、一键执行 SIT 与取证、下载已回填 `.xlsx`/含证据 `.zip`、逐条用例表与截图/日志/草稿预览），[StageChatPanel.tsx](file:///d:/Desktop/我的项目/AI_Transfer/src/pages/RPAWorkbench/components/StageChatPanel.tsx) `delivery` 阶段新增快捷条；4) **一键全栈云端部署**：升级 [deploy_cloud.ps1](file:///d:/Desktop/我的项目/AI_Transfer/scripts/deploy_cloud.ps1) 自动执行单测、构建上传前端 `dist/` 至 `/var/www/netdisk` 并发布重启后端 `netdisk` 服务。
  - 验证/遗留：后端 Python 单元测试 **79/79 全部通过**（`12.693s`，含 M4 新增 3 组实机取证、`SIT .xlsx` 自动回填、含证据交付包 `.zip` 与 DB 校验 + 全仓 Python 3.8 AST/无未定义符号检查）；`D:\Program Files (x86)\ISRPA\Python\pythons.exe -m py_compile tools/dcm_client_agent.py` 编译通过；5 个新增/修改前端文件 ESLint 0 错误；`npm run build`（`tsc -b && vite build`，`588ms`）成功；已通过 `.\scripts\deploy_cloud.ps1` 将前端生产包（已清理旧产物并排除 `DCM_RemoteAgent.exe`/`.zip`）全量发布至 `/var/www/netdisk`，后端补丁发布至 `/home/ubuntu/netdisk_server/` 并重启 `netdisk` 服务（`active`、`http://127.0.0.1:8000/api/health` 200 OK、`https://www.dacsmy.online:8443/` HTTP 200）。客户机只需访问 `https://www.dacsmy.online:8443/` 并运行绿色代理即可端到端验证。
