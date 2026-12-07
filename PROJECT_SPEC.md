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
- `tools/agy_bridge.py`: 随身笔记本 `agy` CLI 反向 WebSocket 桥接器。主动连接云端 `/api/rpa/ws/bridge`（20s 心跳、5s 重连；遇到 `4009` 被新连接顶替或 `4001/4003` 鉴权失败自动停止重连），支持 Windows 默认安装路径自动探测、本地 `asyncio.Lock` 串行拉起 `agy.exe --sandbox --output-format stream-json`、`--model` 参数透传、`agy models`/`agy usage` 实时探测上报、临时 `--json-schema` 文件清理与 `cancel_task` 立即 `proc.terminate()`。
- `_cloud_server_ref/app/rpa/`: RPA Phase 1~3 Python 3.8 核心包，包含 26 类组件字典（`component_registry.py`）、Flow IR 确定性编译器（`flow_builder.py`）、反编译瘦身与硬编码扫描（`flow_decompiler.py`）、故障 2+1 跳局部切片器（`debug_slicer.py`）、`agy` NDJSON 解析与 Schema 导出（`agy_parser.py`）、纯标准库文档/附件解析器（`attachment_parser.py`）、Redis 跨 `--workers 2` 桥接中转层（`redis_bridge.py`）、SQLite `rpa_*` 建表迁移（`db.py`）、5 层标准骨架（`skeleton.py`）、敏感信息前置扫描（`sensitive_scanner.py`）、分阶段 Prompt 模板（`prompts.py`）、L1~L4 知识库引擎（`kb_engine.py`）与 Flow-to-Doc / `.docx` 生成器（`doc_generator.py`）。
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
