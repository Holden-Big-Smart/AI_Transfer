// src/pages/RPAWorkbench/components/RightDrawer.tsx
import { useState, useMemo, useEffect, useRef, type MouseEvent as ReactMouseEvent } from 'react';
import {
  BookMarked,
  FileCode2,
  Sliders,
  Crosshair,
  Plus,
  Save,
  Trash2,
  PanelRightClose,
  PanelRightOpen,
  FileText,
  X,
  Wifi,
  WifiOff,
  Timer,
  Copy,
  Check,
  ClipboardList,
  ChevronRight,
  Maximize2,
  Minimize2,
  MousePointerClick,
  Type,
} from 'lucide-react';
import { useRpaStore } from '../../../store/useRpaStore';
import { rpaApi } from '../../../utils/rpaApi';
import { SyntaxHighlightEditor } from '../../../components/notes/SyntaxHighlightEditor';
import type { RpaConfigKind } from '../../../types/rpa';
import KnowledgeBasePanel from './KnowledgeBasePanel';

const AGENT_PORT_KEY = 'dcm_agent_port';
const AGENT_TOKEN_KEY = 'dcm_agent_token';
const RIGHT_DRAWER_WIDTH_KEY = 'rpa_right_drawer_width';
const DEFAULT_DRAWER_WIDTH = 400;
const WIDE_DRAWER_WIDTH = 640;
const MIN_DRAWER_WIDTH = 300;
const MAX_DRAWER_WIDTH = 860;

function readInitialDrawerWidth(): number {
  try {
    const raw = Number(localStorage.getItem(RIGHT_DRAWER_WIDTH_KEY) || '');
    if (Number.isFinite(raw) && raw >= MIN_DRAWER_WIDTH && raw <= MAX_DRAWER_WIDTH) {
      return Math.round(raw);
    }
  } catch {
    // ignore storage errors
  }
  return DEFAULT_DRAWER_WIDTH;
}

function persistDrawerWidth(w: number): void {
  try {
    localStorage.setItem(RIGHT_DRAWER_WIDTH_KEY, String(Math.round(w)));
  } catch {
    // ignore storage errors
  }
}

/** 下拉显示去冗余前缀：modules/config_loader.py -> config_loader.py */
function formatModuleDropdownLabel(filename: string): string {
  return (filename || '')
    .trim()
    .replace(/^\.?\//, '')
    .replace(/^modules\//i, '');
}

/** 仅提取纯模块名（不含 modules/ 与 .py 后缀），适配 RPA 设计器新建模块命名 */
function extractModuleBareName(filename: string): string {
  return formatModuleDropdownLabel(filename).replace(/\.py$/i, '');
}

/** 保存时统一补齐 modules/<name>.py 存储路径 */
function normalizeNewModulePath(raw: string): string {
  const clean = (raw || '').trim().replace(/\\/g, '/').replace(/^\.?\//, '').replace(/^\/+/, '');
  if (!clean || clean.includes('..')) return '';
  const withPrefix = clean.toLowerCase().startsWith('modules/') ? clean : `modules/${clean}`;
  return withPrefix.toLowerCase().endsWith('.py') ? withPrefix : `${withPrefix}.py`;
}

interface CapturedUiaElement {
  name?: string;
  process_name?: string;
  window_class?: string;
  window_title?: string;
  control_type?: string;
  control_path?: unknown;
  notes?: string;
  sanitized_warnings?: string[];
}

type DrawerTab = 'modules' | 'configs' | 'elements' | 'kb';

const MODULE_TEMPLATE = `"""
1. 模块概述与路径: modules/new_task.py - 一句话描述模块核心职责
2. 依赖包: Python 标准库
3. 入口函数与 importlib 示例:
   import importlib
   mod = importlib.import_module("modules.new_task")
   self.task_result = mod.start_task({})
4. 入参说明: params (dict)
5. 出参说明: {"status": bool, "msg": str, "data": dict | None}
6. 对接注意事项: 严禁硬编码路径或凭据，统一通过 config.ini 或云端资产变量传入
"""

from typing import Any, Dict


class TaskProcessor:
    def execute(self, params: Dict[str, Any]) -> Dict[str, Any]:
        return {"status": True, "msg": "执行成功", "data": params}


def start_task(params: Dict[str, Any]) -> Dict[str, Any]:
    try:
        return TaskProcessor().execute(params or {})
    except Exception as exc:
        return {"status": False, "msg": f"执行异常: {exc}", "data": None}
`;

export default function RightDrawer() {
  const {
    detail,
    bridgeStatus,
    upsertModule,
    deleteModule,
    upsertConfig,
    deleteConfig,
    createUiElement,
    deleteUiElement,
    insertUiaNodeToActiveSubflow,
    showToast,
  } = useRpaStore();

  const [collapsed, setCollapsed] = useState(false);
  const [drawerWidth, setDrawerWidth] = useState<number>(readInitialDrawerWidth);
  const [isResizing, setIsResizing] = useState(false);
  const [activeTab, setActiveTab] = useState<DrawerTab>('modules');
  const [copiedCodeOnly, setCopiedCodeOnly] = useState(false);
  const [isCopyingSeq, setIsCopyingSeq] = useState(false);

  // Python 模块编辑状态（按模块 ID 绑定草稿，避免 useEffect 同步 setState）
  const modules = useMemo(() => detail?.modules || [], [detail?.modules]);
  const [selectedModId, setSelectedModId] = useState<string>('');
  const [isCreatingMod, setIsCreatingMod] = useState(false);
  const [modDraft, setModDraft] = useState<{
    key: string;
    filename: string;
    summary: string;
    code: string;
  } | null>(null);

  // 参数账本状态
  const [configFilter, setConfigFilter] = useState<RpaConfigKind>('config_ini');
  const [cfgSection, setCfgSection] = useState('paths');
  const [cfgKey, setCfgKey] = useState('');
  const [cfgValue, setCfgValue] = useState('');
  const [cfgDesc, setCfgDesc] = useState('');
  const [iniPreviewOpen, setIniPreviewOpen] = useState(false);

  // UI 元素库状态
  const [elName, setElName] = useState('');
  const [elProc, setElProc] = useState('');
  const [elWinClass, setElWinClass] = useState('');
  const [elTitle, setElTitle] = useState('');
  const [elPath, setElPath] = useState('[]');
  const [elNotes, setElNotes] = useState('');

  // Phase 4: DCM_RemoteAgent UIA 实时拾取状态
  const [agentPort, setAgentPort] = useState<string>(() => {
    try {
      return localStorage.getItem(AGENT_PORT_KEY) || '19876';
    } catch {
      return '19876';
    }
  });
  const [agentToken, setAgentToken] = useState<string>(() => {
    try {
      return localStorage.getItem(AGENT_TOKEN_KEY) || 'dcm_remote_2026';
    } catch {
      return 'dcm_remote_2026';
    }
  });
  const [agentStatus, setAgentStatus] = useState<'disconnected' | 'connecting' | 'connected'>('disconnected');
  const [agentVersion, setAgentVersion] = useState('');
  const [autoSaveCaptured, setAutoSaveCaptured] = useState(true);
  const [captureCountdown, setCaptureCountdown] = useState(0);
  const autoSaveRef = useRef(true);
  const agentWsRef = useRef<WebSocket | null>(null);
  const countdownTimerRef = useRef<number | null>(null);

  useEffect(() => {
    autoSaveRef.current = autoSaveCaptured;
  }, [autoSaveCaptured]);

  useEffect(() => {
    return useRpaStore.subscribe((state, prevState) => {
      if (state.kbLearnModalToken > prevState.kbLearnModalToken) {
        setCollapsed(false);
        setActiveTab('kb');
      }
    });
  }, []);

  useEffect(() => {
    return () => {
      if (countdownTimerRef.current !== null) {
        window.clearInterval(countdownTimerRef.current);
      }
      if (agentWsRef.current) {
        agentWsRef.current.close();
        agentWsRef.current = null;
      }
    };
  }, []);

  const activeModule = useMemo(
    () => modules.find((m) => m.id === selectedModId) || modules[0] || null,
    [modules, selectedModId]
  );

  const currentModKey = isCreatingMod
    ? '__new__'
    : activeModule
      ? `${activeModule.id}:${activeModule.updated_at}`
      : '__empty__';

  const modFilename =
    modDraft && modDraft.key === currentModKey
      ? modDraft.filename
      : activeModule?.filename || '';
  const modSummary =
    modDraft && modDraft.key === currentModKey
      ? modDraft.summary
      : activeModule?.summary || '';
  const modCode =
    modDraft && modDraft.key === currentModKey
      ? modDraft.code
      : activeModule?.code || '';

  const updateModDraft = (patch: Partial<{ filename: string; summary: string; code: string }>) => {
    setModDraft({
      key: currentModKey,
      filename: patch.filename !== undefined ? patch.filename : modFilename,
      summary: patch.summary !== undefined ? patch.summary : modSummary,
      code: patch.code !== undefined ? patch.code : modCode,
    });
  };

  const filteredConfigs = useMemo(
    () => (detail?.configs || []).filter((c) => c.kind === configFilter),
    [detail?.configs, configFilter]
  );

  const iniPreviewText = useMemo(() => {
    const iniItems = (detail?.configs || []).filter((c) => c.kind === 'config_ini');
    const grouped: Record<string, typeof iniItems> = {};
    for (const item of iniItems) {
      const sec = item.section || 'general';
      if (!grouped[sec]) grouped[sec] = [];
      grouped[sec].push(item);
    }
    return Object.entries(grouped)
      .map(([sec, items]) => {
        const lines = items.map(
          (i) => `; ${i.description || i.key_name}\n${i.key_name} = ${i.default_value}`
        );
        return `[${sec}]\n${lines.join('\n')}`;
      })
      .join('\n\n');
  }, [detail?.configs]);

  const handleToggleWide = () => {
    const dynamicMax = Math.min(MAX_DRAWER_WIDTH, Math.max(480, window.innerWidth - 420));
    const targetWide = Math.min(WIDE_DRAWER_WIDTH, dynamicMax);
    const nextW = drawerWidth >= targetWide - 30 ? DEFAULT_DRAWER_WIDTH : targetWide;
    setDrawerWidth(nextW);
    persistDrawerWidth(nextW);
  };

  const handleResizeMouseDown = (e: ReactMouseEvent<HTMLDivElement>) => {
    e.preventDefault();
    const startX = e.clientX;
    const startW = drawerWidth;
    const dynamicMax = Math.min(MAX_DRAWER_WIDTH, Math.max(480, window.innerWidth - 420));
    let latestW = startW;

    setIsResizing(true);
    document.body.style.cursor = 'col-resize';
    document.body.style.userSelect = 'none';

    const onMouseMove = (moveEvt: MouseEvent) => {
      const delta = startX - moveEvt.clientX;
      const clamped = Math.round(Math.max(MIN_DRAWER_WIDTH, Math.min(dynamicMax, startW + delta)));
      latestW = clamped;
      setDrawerWidth(clamped);
    };

    const onMouseUp = () => {
      window.removeEventListener('mousemove', onMouseMove);
      window.removeEventListener('mouseup', onMouseUp);
      document.body.style.cursor = '';
      document.body.style.userSelect = '';
      setIsResizing(false);
      persistDrawerWidth(latestW);
    };

    window.addEventListener('mousemove', onMouseMove);
    window.addEventListener('mouseup', onMouseUp);
  };

  const isWide = drawerWidth >= 520;

  if (collapsed) {
    return (
      <div
        style={{ backgroundColor: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
        className="w-11 border-l flex flex-col items-center py-2.5 gap-3 shrink-0"
      >
        <button
          type="button"
          onClick={() => setCollapsed(false)}
          title="展开右侧工作区（模块 / 参数 / 元素 / 知识库）"
          style={{ borderColor: 'var(--border-main)', backgroundColor: 'var(--bg-input)' }}
          className="px-1.5 py-2 rounded-lg border text-gray-300 hover:text-blue-400 hover:border-blue-500/50 flex flex-col items-center gap-1 transition-colors"
        >
          <PanelRightOpen size={15} />
          <span className="text-[10px] leading-tight font-medium">展开</span>
        </button>

        <div className="flex flex-col items-center gap-1.5 pt-1 border-t border-gray-700/30 w-full">
          {(
            [
              ['modules', FileCode2, '展开并查看 Python 模块'],
              ['configs', Sliders, '展开并查看参数账本'],
              ['elements', Crosshair, '展开并查看元素库'],
              ['kb', BookMarked, '展开并查看知识库'],
            ] as Array<[DrawerTab, typeof FileCode2, string]>
          ).map(([tabKey, TabIcon, tip]) => (
            <button
              key={tabKey}
              type="button"
              onClick={() => {
                setActiveTab(tabKey);
                setCollapsed(false);
              }}
              title={tip}
              className={`p-1.5 rounded-lg transition-colors ${
                activeTab === tabKey
                  ? 'bg-blue-600/20 text-blue-400'
                  : 'text-gray-400 hover:text-gray-200 hover:bg-gray-700/30'
              }`}
            >
              <TabIcon size={14} />
            </button>
          ))}
        </div>
      </div>
    );
  }

  const handleSaveModule = async () => {
    const normalized = normalizeNewModulePath(modFilename);
    if (!normalized) {
      showToast('err', '请输入合法的模块名称（如 email_sender）');
      return;
    }
    const saved = await upsertModule({
      filename: normalized,
      summary: modSummary.trim(),
      code: modCode,
    });
    setIsCreatingMod(false);
    setSelectedModId(saved.id);
    setModDraft(null);
  };

  const handleCopyCodeOnly = async () => {
    try {
      await navigator.clipboard.writeText(modCode || '');
      setCopiedCodeOnly(true);
      window.setTimeout(() => setCopiedCodeOnly(false), 1800);
      showToast('ok', `已复制「${extractModuleBareName(modFilename) || '当前模块'}」全部代码`);
    } catch {
      showToast('err', '写入剪贴板失败，请检查浏览器权限');
    }
  };

  const handleCopyNameAndCodeAndNext = async () => {
    const bareName = extractModuleBareName(modFilename);
    if (!bareName) {
      showToast('err', '当前模块名称为空，无法复制');
      return;
    }
    setIsCopyingSeq(true);
    let viaBridge = false;
    try {
      if (bridgeStatus?.online) {
        try {
          const res = await rpaApi.pushBridgeClipboardQueue([bareName, modCode || '']);
          viaBridge = Boolean(res?.via_bridge);
        } catch {
          viaBridge = false;
        }
      }

      if (!viaBridge) {
        if (modCode) {
          try {
            await navigator.clipboard.writeText(modCode);
          } catch {
            // ignore
          }
          await new Promise((resolve) => window.setTimeout(resolve, 260));
        }
        try {
          await navigator.clipboard.writeText(bareName);
        } catch {
          showToast('err', '写入剪贴板失败，请检查浏览器剪贴板权限');
          return;
        }
      }

      let nextSuffix = '';
      if (!isCreatingMod && modules.length > 1) {
        const curIdx = modules.findIndex((m) => m.id === activeModule?.id);
        if (curIdx >= 0 && curIdx < modules.length - 1) {
          const nextMod = modules[curIdx + 1];
          setSelectedModId(nextMod.id);
          setModDraft(null);
          nextSuffix = ` → 已切至下一个「${extractModuleBareName(nextMod.filename)}」`;
        } else {
          nextSuffix = '（已是最后一个模块）';
        }
      }

      if (viaBridge) {
        showToast(
          'ok',
          `顺序剪贴板就绪：第1次 Ctrl+V 贴名「${bareName}」，第2次 Ctrl+V 自动贴代码${nextSuffix}`
        );
      } else {
        showToast(
          'ok',
          `已复制「${bareName}」与代码（当前未连桥接：第1次 Ctrl+V 贴名称，第2次按 Win+V 选代码）${nextSuffix}`
        );
      }
    } finally {
      setIsCopyingSeq(false);
    }
  };

  const handleAddConfig = async () => {
    if (!cfgKey.trim()) {
      showToast('err', '请输入参数键名');
      return;
    }
    await upsertConfig({
      kind: configFilter,
      section: configFilter === 'config_ini' ? cfgSection.trim() || 'general' : configFilter,
      key_name: cfgKey.trim(),
      default_value: cfgValue,
      var_type: configFilter === 'cloud_var' ? 'password' : 'string',
      description: cfgDesc.trim(),
    });
    setCfgKey('');
    setCfgValue('');
    setCfgDesc('');
  };

  const handleAddElement = async () => {
    if (!elName.trim()) {
      showToast('err', '请输入元素名称');
      return;
    }
    let parsedPath: unknown;
    try {
      parsedPath = JSON.parse(elPath || '[]');
    } catch {
      parsedPath = elPath;
    }
    await createUiElement({
      name: elName.trim(),
      process_name: elProc.trim(),
      window_class: elWinClass.trim(),
      window_title: elTitle.trim(),
      control_path: parsedPath,
      notes: elNotes.trim(),
    });
    setElName('');
    setElProc('');
    setElWinClass('');
    setElTitle('');
    setElPath('[]');
    setElNotes('');
  };

  const handleDisconnectAgent = () => {
    if (agentWsRef.current) {
      agentWsRef.current.close();
      agentWsRef.current = null;
    }
    setAgentStatus('disconnected');
    setAgentVersion('');
  };

  const handleConnectAgent = () => {
    if (agentStatus === 'connected' || agentStatus === 'connecting') {
      handleDisconnectAgent();
      return;
    }
    const cleanPort = agentPort.trim() || '19876';
    const cleanToken = agentToken.trim();
    try {
      localStorage.setItem(AGENT_PORT_KEY, cleanPort);
      localStorage.setItem(AGENT_TOKEN_KEY, cleanToken);
    } catch {
      // ignore storage error
    }

    const wsUrl = `ws://127.0.0.1:${encodeURIComponent(cleanPort)}/?token=${encodeURIComponent(cleanToken)}`;
    setAgentStatus('connecting');
    try {
      const ws = new WebSocket(wsUrl);
      agentWsRef.current = ws;

      ws.onopen = () => {
        setAgentStatus('connected');
        ws.send(JSON.stringify({ t: 'get_capabilities' }));
        showToast('ok', '已连接本机 DCM_RemoteAgent UIA 拾取代理');
      };

      ws.onmessage = (evt) => {
        try {
          const msg = JSON.parse(String(evt.data || '{}')) as {
            type?: string;
            version?: string;
            element?: CapturedUiaElement;
            message?: string;
          };
          if (msg.type === 'capabilities' || msg.type === 'pong') {
            if (msg.version) setAgentVersion(msg.version);
          } else if (msg.type === 'uia_captured' && msg.element) {
            const el = msg.element;
            const warns = Array.isArray(el.sanitized_warnings) ? el.sanitized_warnings : [];
            const payload = {
              name: (el.name || '捕获控件').trim(),
              process_name: (el.process_name || '').trim(),
              window_class: (el.window_class || '').trim(),
              window_title: (el.window_title || '').trim(),
              control_path: el.control_path ?? [],
              notes: (el.notes || '').trim(),
            };
            const store = useRpaStore.getState();
            if (autoSaveRef.current && store.detail) {
              void store.createUiElement(payload).then(() => {
                if (warns.length > 0) {
                  store.showToast('ok', `已拾取并自动脱敏入库：${payload.name}`);
                }
              });
            } else {
              setElName(payload.name);
              setElProc(payload.process_name);
              setElWinClass(payload.window_class);
              setElTitle(payload.window_title);
              setElPath(JSON.stringify(payload.control_path, null, 2));
              setElNotes(payload.notes);
              store.showToast('ok', `已回填捕获元素「${payload.name}」到下方表单`);
            }
          } else if (msg.type === 'uia_error') {
            useRpaStore.getState().showToast('err', `UIA 拾取失败：${msg.message || '未知错误'}`);
          }
        } catch {
          // ignore non-json message
        }
      };

      ws.onerror = () => {
        setAgentStatus('disconnected');
        setAgentVersion('');
        showToast('err', `无法连接本机代理 (${cleanPort})，请先启动 DCM_RemoteAgent`);
      };

      ws.onclose = () => {
        if (agentWsRef.current === ws) {
          agentWsRef.current = null;
        }
        setAgentStatus('disconnected');
        setAgentVersion('');
      };
    } catch {
      setAgentStatus('disconnected');
      showToast('err', '创建本机代理 WebSocket 连接失败');
    }
  };

  const handleDelayedCapture = () => {
    const ws = agentWsRef.current;
    if (!ws || ws.readyState !== WebSocket.OPEN) {
      showToast('err', '请先连接本机 DCM_RemoteAgent');
      return;
    }
    if (captureCountdown > 0) return;
    setCaptureCountdown(3);
    if (countdownTimerRef.current !== null) {
      window.clearInterval(countdownTimerRef.current);
    }
    countdownTimerRef.current = window.setInterval(() => {
      setCaptureCountdown((prev) => {
        if (prev <= 1) {
          if (countdownTimerRef.current !== null) {
            window.clearInterval(countdownTimerRef.current);
            countdownTimerRef.current = null;
          }
          return 0;
        }
        return prev - 1;
      });
    }, 1000);
    ws.send(JSON.stringify({ t: 'capture_now', delay_ms: 3000 }));
  };

  return (
    <aside
      style={{
        width: `${drawerWidth}px`,
        backgroundColor: 'var(--bg-panel)',
        borderColor: 'var(--border-subtle)',
      }}
      className="relative border-l flex flex-col shrink-0 h-full overflow-hidden"
    >
      {/* 左侧拖拽调宽手柄 */}
      <div
        role="separator"
        aria-orientation="vertical"
        aria-label="拖动调整右侧抽屉宽度"
        onMouseDown={handleResizeMouseDown}
        onDoubleClick={handleToggleWide}
        title="向左拖动拉宽代码视窗，双击快速切换宽窄模式"
        className={`absolute top-0 left-0 bottom-0 w-1.5 cursor-col-resize z-20 transition-colors ${
          isResizing ? 'bg-blue-500/70' : 'hover:bg-blue-500/45'
        }`}
      />

      {/* Tab 顶栏 */}
      <div
        style={{ borderColor: 'var(--border-subtle)' }}
        className="px-2.5 py-2 border-b flex items-center justify-between gap-1"
      >
        <div className="flex items-center gap-1 min-w-0">
          <button
            type="button"
            onClick={() => setActiveTab('modules')}
            className={`inline-flex items-center gap-1 px-2 py-1.5 rounded-lg text-[11px] font-medium whitespace-nowrap ${
              activeTab === 'modules' ? 'bg-blue-600/20 text-blue-400' : 'text-gray-400 hover:text-gray-200'
            }`}
          >
            <FileCode2 size={12} />
            <span>模块 ({modules.length})</span>
          </button>
          <button
            type="button"
            onClick={() => setActiveTab('configs')}
            className={`inline-flex items-center gap-1 px-2 py-1.5 rounded-lg text-[11px] font-medium whitespace-nowrap ${
              activeTab === 'configs' ? 'bg-blue-600/20 text-blue-400' : 'text-gray-400 hover:text-gray-200'
            }`}
          >
            <Sliders size={12} />
            <span>参数 ({detail?.configs.length || 0})</span>
          </button>
          <button
            type="button"
            onClick={() => setActiveTab('elements')}
            className={`inline-flex items-center gap-1 px-2 py-1.5 rounded-lg text-[11px] font-medium whitespace-nowrap ${
              activeTab === 'elements' ? 'bg-blue-600/20 text-blue-400' : 'text-gray-400 hover:text-gray-200'
            }`}
          >
            <Crosshair size={12} />
            <span>元素 ({detail?.ui_elements.length || 0})</span>
          </button>
          <button
            type="button"
            onClick={() => setActiveTab('kb')}
            className={`inline-flex items-center gap-1 px-2 py-1.5 rounded-lg text-[11px] font-medium whitespace-nowrap ${
              activeTab === 'kb' ? 'bg-blue-600/20 text-blue-400' : 'text-gray-400 hover:text-gray-200'
            }`}
          >
            <BookMarked size={12} />
            <span>知识库</span>
          </button>
        </div>

        <div className="flex items-center gap-1 shrink-0">
          <button
            type="button"
            onClick={handleToggleWide}
            title={isWide ? '恢复右侧标准宽度 (400px)' : '加宽右侧抽屉以查看完整代码 (640px)'}
            className="p-1.5 rounded-lg text-gray-400 hover:text-blue-400 hover:bg-blue-500/12 transition-colors"
          >
            {isWide ? <Minimize2 size={13} /> : <Maximize2 size={13} />}
          </button>
          <button
            type="button"
            onClick={() => setCollapsed(true)}
            title="折叠右侧抽屉，扩大中间画布视窗"
            className="inline-flex items-center gap-1 px-1.5 py-1 rounded-lg text-[11px] text-gray-400 hover:text-gray-200 hover:bg-gray-700/30 shrink-0 transition-colors"
          >
            <PanelRightClose size={14} />
            <span>折叠</span>
          </button>
        </div>
      </div>

      {/* Tab 4: RPA 知识库（L1~L4 检索、版本管理、旧项目导入与一键复用） */}
      {activeTab === 'kb' && <KnowledgeBasePanel />}

      {/* Tab 1: Python 模块 (复用 SyntaxHighlightEditor CodeMirror 6) */}
      {activeTab === 'modules' && (
        <div className="flex-1 flex flex-col overflow-hidden p-3 gap-2.5">
          <div className="flex items-center gap-1.5">
            <select
              value={isCreatingMod ? '__new__' : activeModule?.id || ''}
              onChange={(e) => {
                const val = e.target.value;
                if (val === '__new__') {
                  setIsCreatingMod(true);
                  setModDraft({
                    key: '__new__',
                    filename: 'modules/new_task.py',
                    summary: '',
                    code: MODULE_TEMPLATE,
                  });
                } else {
                  setIsCreatingMod(false);
                  setSelectedModId(val);
                  setModDraft(null);
                }
              }}
              style={{
                backgroundColor: 'var(--bg-input)',
                borderColor: 'var(--border-main)',
                color: 'var(--text-primary)',
              }}
              className="flex-1 rounded-lg border px-2.5 py-1.5 text-xs focus:outline-none focus:border-blue-500"
            >
              {modules.map((m) => (
                <option key={m.id} value={m.id}>
                  {formatModuleDropdownLabel(m.filename)}
                </option>
              ))}
              {isCreatingMod && <option value="__new__">+ 新建模块</option>}
            </select>

            <button
              type="button"
              onClick={() => {
                setIsCreatingMod(true);
                setModDraft({
                  key: '__new__',
                  filename: 'custom_task.py',
                  summary: '',
                  code: MODULE_TEMPLATE,
                });
              }}
              className="p-1.5 rounded-lg bg-blue-600/20 text-blue-400 hover:bg-blue-600/30"
              title="新增 Python 模块"
            >
              <Plus size={14} />
            </button>

            {activeModule && !isCreatingMod && (
              <button
                type="button"
                onClick={() => {
                  if (window.confirm(`确认删除模块 ${formatModuleDropdownLabel(activeModule.filename)}？`)) {
                    void deleteModule(activeModule.id);
                  }
                }}
                className="p-1.5 rounded-lg text-rose-400 hover:bg-rose-500/15"
                title="删除当前模块"
              >
                <Trash2 size={14} />
              </button>
            )}
          </div>

          {isCreatingMod && (
            <div className="flex items-center gap-1.5">
              <input
                value={formatModuleDropdownLabel(modFilename)}
                onChange={(e) => updateModDraft({ filename: e.target.value })}
                placeholder="输入新建模块名，如 email_sender（默认存至 modules）"
                style={{
                  backgroundColor: 'var(--bg-input)',
                  borderColor: 'var(--border-main)',
                  color: 'var(--text-primary)',
                }}
                className="flex-1 rounded-lg border px-2.5 py-1.5 text-xs font-mono focus:outline-none focus:border-blue-500"
              />
              <button
                type="button"
                onClick={() => {
                  setIsCreatingMod(false);
                  setModDraft(null);
                }}
                className="p-1.5 rounded-lg text-gray-400 hover:text-white"
                title="取消新建"
              >
                <X size={13} />
              </button>
            </div>
          )}

          <div className="flex-1 min-h-0">
            <SyntaxHighlightEditor
              value={modCode}
              onChange={(nextCode) => updateModDraft({ code: nextCode })}
              language="python"
              placeholder="# 按 6 要素规范编写模块代码..."
            />
          </div>

          <div className="flex items-center justify-between gap-1.5 flex-wrap">
            <div className="flex items-center gap-1.5 flex-wrap">
              <button
                type="button"
                onClick={() => void handleCopyNameAndCodeAndNext()}
                disabled={!detail || isCopyingSeq || !extractModuleBareName(modFilename)}
                className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-xl bg-emerald-600/20 hover:bg-emerald-600/30 border border-emerald-500/40 text-emerald-300 disabled:opacity-40 text-xs font-medium transition-colors"
                title={
                  bridgeStatus?.online
                    ? '先写模块名(第1次 Ctrl+V 粘贴)→ 再自动写代码(第2次 Ctrl+V 粘贴)，随后自动跳至下一个代码块'
                    : '复制模块名与代码（当前未连桥接：第1次 Ctrl+V 贴模块名，第2次用 Win+V 选代码），随后切至下一个代码块'
                }
              >
                <ClipboardList size={13} />
                <span>{modules.length > 1 && !isCreatingMod ? '复制名+码 → 下一个' : '复制名+码'}</span>
                {modules.length > 1 && !isCreatingMod && <ChevronRight size={12} />}
              </button>

              <button
                type="button"
                onClick={() => void handleCopyCodeOnly()}
                disabled={!detail || !modCode}
                style={{
                  backgroundColor: 'var(--bg-input)',
                  borderColor: 'var(--border-main)',
                  color: copiedCodeOnly ? '#34d399' : 'var(--text-primary)',
                }}
                className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-xl border hover:border-blue-500/50 disabled:opacity-40 text-xs font-medium transition-colors"
                title="一键仅复制当前页面的 Python 代码"
              >
                {copiedCodeOnly ? <Check size={13} className="text-emerald-400" /> : <Copy size={13} />}
                <span>{copiedCodeOnly ? '已复制' : '复制代码'}</span>
              </button>
            </div>

            <button
              type="button"
              onClick={() => void handleSaveModule()}
              disabled={!detail}
              className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl bg-blue-600 hover:bg-blue-500 disabled:opacity-40 text-white text-xs font-medium shrink-0"
            >
              <Save size={13} />
              <span>保存源码</span>
            </button>
          </div>
        </div>
      )}

      {/* Tab 2: 双层参数账本 */}
      {activeTab === 'configs' && (
        <div className="flex-1 flex flex-col overflow-hidden p-3 gap-2.5 text-xs">
          <div className="flex items-center justify-between gap-1">
            <div className="flex items-center gap-1 flex-wrap">
              {(
                [
                  ['config_ini', 'config.ini'],
                  ['cloud_var', '云端变量'],
                  ['node_ptag', 'NodePTag'],
                  ['self_var', 'self.*'],
                ] as Array<[RpaConfigKind, string]>
              ).map(([kind, label]) => (
                <button
                  key={kind}
                  type="button"
                  onClick={() => setConfigFilter(kind)}
                  style={
                    configFilter === kind
                      ? undefined
                      : { backgroundColor: 'var(--bg-input)', color: 'var(--text-muted)' }
                  }
                  className={`px-2 py-1 rounded-lg text-[11px] font-medium ${
                    configFilter === kind ? 'bg-blue-600 text-white' : ''
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>
            {configFilter === 'config_ini' && (
              <button
                type="button"
                onClick={() => setIniPreviewOpen(true)}
                className="inline-flex items-center gap-1 text-[11px] text-blue-400 hover:underline shrink-0"
              >
                <FileText size={12} />
                <span>预览 INI</span>
              </button>
            )}
          </div>

          {/* 参数列表 */}
          <div className="flex-1 overflow-y-auto space-y-1.5">
            {filteredConfigs.length === 0 && (
              <div style={{ color: 'var(--text-muted)' }} className="text-center py-8">
                该分类下暂无参数条目
              </div>
            )}
            {filteredConfigs.map((c) => (
              <div
                key={c.id}
                style={{ backgroundColor: 'var(--bg-surface)', borderColor: 'var(--border-main)' }}
                className="rounded-xl border p-2.5 flex items-start justify-between gap-2"
              >
                <div className="min-w-0 space-y-0.5">
                  <div className="font-mono font-semibold text-blue-400 truncate">
                    {c.section ? `[${c.section}] ` : ''}
                    {c.key_name}
                  </div>
                  {c.default_value && (
                    <div style={{ color: 'var(--text-secondary)' }} className="font-mono text-[11px] truncate">
                      = {c.default_value}
                    </div>
                  )}
                  {c.description && (
                    <div style={{ color: 'var(--text-muted)' }} className="text-[11px]">
                      {c.description}
                    </div>
                  )}
                </div>
                <button
                  type="button"
                  onClick={() => void deleteConfig(c.id)}
                  className="p-1 rounded text-gray-400 hover:text-rose-400 shrink-0"
                >
                  <Trash2 size={13} />
                </button>
              </div>
            ))}
          </div>

          {/* 新增参数表单 */}
          <div
            style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
            className="rounded-xl border p-2.5 space-y-2"
          >
            <div className="grid grid-cols-2 gap-1.5">
              {configFilter === 'config_ini' && (
                <input
                  value={cfgSection}
                  onChange={(e) => setCfgSection(e.target.value)}
                  placeholder="Section (如 paths)"
                  style={{ backgroundColor: 'var(--bg-surface)', borderColor: 'var(--border-subtle)' }}
                  className="rounded-lg border px-2 py-1 text-xs font-mono"
                />
              )}
              <input
                value={cfgKey}
                onChange={(e) => setCfgKey(e.target.value)}
                placeholder="键名 / 变量名"
                style={{ backgroundColor: 'var(--bg-surface)', borderColor: 'var(--border-subtle)' }}
                className={`rounded-lg border px-2 py-1 text-xs font-mono ${
                  configFilter === 'config_ini' ? '' : 'col-span-2'
                }`}
              />
            </div>
            <div className="grid grid-cols-2 gap-1.5">
              <input
                value={cfgValue}
                onChange={(e) => setCfgValue(e.target.value)}
                placeholder="默认值 / 说明值"
                style={{ backgroundColor: 'var(--bg-surface)', borderColor: 'var(--border-subtle)' }}
                className="rounded-lg border px-2 py-1 text-xs font-mono"
              />
              <input
                value={cfgDesc}
                onChange={(e) => setCfgDesc(e.target.value)}
                placeholder="用途说明"
                style={{ backgroundColor: 'var(--bg-surface)', borderColor: 'var(--border-subtle)' }}
                className="rounded-lg border px-2 py-1 text-xs"
              />
            </div>
            <button
              type="button"
              onClick={() => void handleAddConfig()}
              disabled={!detail}
              className="w-full py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 text-white font-medium"
            >
              添加 / 更新参数条目
            </button>
          </div>
        </div>
      )}

      {/* Tab 3: UI 元素库 */}
      {activeTab === 'elements' && (
        <div className="flex-1 flex flex-col overflow-hidden p-3 gap-2.5 text-xs">
          {/* DCM_RemoteAgent 本机 UIA 实时拾取连接区 */}
          <div
            style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
            className="rounded-xl border p-2.5 space-y-2"
          >
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-1.5 font-semibold">
                {agentStatus === 'connected' ? (
                  <Wifi size={13} className="text-emerald-400" />
                ) : (
                  <WifiOff size={13} className="text-gray-400" />
                )}
                <span>
                  {agentStatus === 'connected'
                    ? `DCM_RemoteAgent 在线${agentVersion ? ` v${agentVersion}` : ''}`
                    : agentStatus === 'connecting'
                      ? '正在连接本机代理...'
                      : '连接本机 UIA 拾取代理'}
                </span>
              </div>
              <button
                type="button"
                onClick={handleConnectAgent}
                className={`px-2.5 py-1 rounded-lg text-[11px] font-medium ${
                  agentStatus === 'connected'
                    ? 'bg-rose-600/20 text-rose-300 border border-rose-500/40 hover:bg-rose-600/30'
                    : 'bg-indigo-600 hover:bg-indigo-500 text-white'
                }`}
              >
                {agentStatus === 'connected' ? '断开' : '连接代理'}
              </button>
            </div>

            <div className="grid grid-cols-2 gap-1.5">
              <input
                value={agentPort}
                onChange={(e) => setAgentPort(e.target.value)}
                disabled={agentStatus === 'connected'}
                placeholder="端口 19876"
                style={{ backgroundColor: 'var(--bg-surface)', borderColor: 'var(--border-subtle)' }}
                className="rounded-lg border px-2 py-1 text-[11px] font-mono disabled:opacity-60"
              />
              <input
                value={agentToken}
                onChange={(e) => setAgentToken(e.target.value)}
                disabled={agentStatus === 'connected'}
                placeholder="配对口令"
                style={{ backgroundColor: 'var(--bg-surface)', borderColor: 'var(--border-subtle)' }}
                className="rounded-lg border px-2 py-1 text-[11px] font-mono disabled:opacity-60"
              />
            </div>

            <div className="flex items-center justify-between gap-2 flex-wrap">
              <label className="inline-flex items-center gap-1.5 text-[11px] cursor-pointer select-none">
                <input
                  type="checkbox"
                  checked={autoSaveCaptured}
                  onChange={(e) => setAutoSaveCaptured(e.target.checked)}
                />
                <span>拾取后自动脱敏入库</span>
              </label>
              <button
                type="button"
                disabled={agentStatus !== 'connected' || captureCountdown > 0}
                onClick={handleDelayedCapture}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-40 text-white text-[11px] font-medium"
                title="点击后请在 3 秒内将鼠标移到目标软件控件上；也可随时按全局热键 Ctrl+Alt+Shift+C"
              >
                <Timer size={12} />
                <span>{captureCountdown > 0 ? `请悬停目标 (${captureCountdown}s)...` : '3 秒延迟拾取'}</span>
              </button>
            </div>

            <div style={{ color: 'var(--text-muted)' }} className="text-[10px] leading-relaxed">
              快捷键：连接后将鼠标悬停于桌面软件/浏览器控件并按 <code className="font-mono">Ctrl+Alt+Shift+C</code> 即可抓取艺赛旗 UIA 选择器。
            </div>
          </div>

          <div className="flex-1 overflow-y-auto space-y-1.5">
            {(detail?.ui_elements || []).length === 0 && (
              <div style={{ color: 'var(--text-muted)' }} className="text-center py-6 text-[11px]">
                暂无 UI 元素，可连接本机 DCM_RemoteAgent 抓取或下方手动录入。
              </div>
            )}
            {(detail?.ui_elements || []).map((el) => {
              const depth = Array.isArray(el.control_path) ? el.control_path.length : 0;
              return (
                <div
                  key={el.id}
                  style={{ backgroundColor: 'var(--bg-surface)', borderColor: 'var(--border-main)' }}
                  className="rounded-xl border p-2.5 space-y-1.5"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0 space-y-0.5">
                      <div className="font-semibold truncate">{el.name}</div>
                      <div style={{ color: 'var(--text-muted)' }} className="text-[11px] truncate">
                        {el.process_name || '未知进程'} · {el.window_title || el.window_class || '未指定窗口'}
                        {depth > 0 ? ` · ${depth} 层路径` : ''}
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={() => void deleteUiElement(el.id)}
                      className="p-1 rounded text-gray-400 hover:text-rose-400 shrink-0"
                      title="删除元素"
                    >
                      <Trash2 size={13} />
                    </button>
                  </div>
                  <div className="flex items-center gap-1.5 flex-wrap pt-0.5">
                    <button
                      type="button"
                      disabled={!detail}
                      onClick={() => void insertUiaNodeToActiveSubflow(el, 'uia_click')}
                      className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-blue-600/20 border border-blue-500/40 text-blue-300 text-[10px] hover:bg-blue-600/30"
                      title="将此元素作为 UIA鼠标点击 节点插入当前子流程画布"
                    >
                      <MousePointerClick size={10} />
                      <span>插入 UIA点击</span>
                    </button>
                    <button
                      type="button"
                      disabled={!detail}
                      onClick={() => void insertUiaNodeToActiveSubflow(el, 'uia_gettext')}
                      className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-emerald-600/20 border border-emerald-500/40 text-emerald-300 text-[10px] hover:bg-emerald-600/30"
                      title="将此元素作为 UIA获取文本 节点插入当前子流程画布"
                    >
                      <Type size={10} />
                      <span>插入 UIA取文本</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        void navigator.clipboard.writeText(JSON.stringify(el.control_path ?? [], null, 2));
                        showToast('ok', `已复制「${el.name}」选择器 JSON`);
                      }}
                      style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-subtle)', color: 'var(--text-secondary)' }}
                      className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md border text-[10px] hover:border-blue-500/40"
                    >
                      <Copy size={10} />
                      <span>复制路径</span>
                    </button>
                  </div>
                </div>
              );
            })}
          </div>

          <div
            style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
            className="rounded-xl border p-2.5 space-y-1.5"
          >
            <input
              value={elName}
              onChange={(e) => setElName(e.target.value)}
              placeholder="元素名称（如 Button_登录）"
              style={{ backgroundColor: 'var(--bg-surface)', borderColor: 'var(--border-subtle)' }}
              className="w-full rounded-lg border px-2 py-1 text-xs"
            />
            <div className="grid grid-cols-2 gap-1.5">
              <input
                value={elProc}
                onChange={(e) => setElProc(e.target.value)}
                placeholder="进程名 (如 EXCEL.EXE)"
                style={{ backgroundColor: 'var(--bg-surface)', borderColor: 'var(--border-subtle)' }}
                className="rounded-lg border px-2 py-1 text-xs"
              />
              <input
                value={elTitle}
                onChange={(e) => setElTitle(e.target.value)}
                placeholder="窗口标题关键字"
                style={{ backgroundColor: 'var(--bg-surface)', borderColor: 'var(--border-subtle)' }}
                className="rounded-lg border px-2 py-1 text-xs"
              />
            </div>
            <input
              value={elPath}
              onChange={(e) => setElPath(e.target.value)}
              placeholder="UIA 选择器 JSON"
              style={{ backgroundColor: 'var(--bg-surface)', borderColor: 'var(--border-subtle)' }}
              className="w-full rounded-lg border px-2 py-1 text-xs font-mono"
            />
            <button
              type="button"
              onClick={() => void handleAddElement()}
              disabled={!detail}
              className="w-full py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 text-white font-medium"
            >
              手动录入元素
            </button>
          </div>
        </div>
      )}

      {/* config.ini 预览弹窗 */}
      {iniPreviewOpen && (
        <div className="fixed inset-0 bg-black/65 backdrop-blur-xs flex items-center justify-center z-50 p-4">
          <div
            style={{
              backgroundColor: 'var(--bg-surface)',
              borderColor: 'var(--border-main)',
              color: 'var(--text-primary)',
            }}
            className="w-full max-w-lg rounded-2xl border p-5 shadow-2xl space-y-3"
          >
            <div className="flex items-center justify-between">
              <span className="font-bold text-sm">config.ini 导出预览</span>
              <button
                type="button"
                onClick={() => setIniPreviewOpen(false)}
                className="text-gray-400 hover:text-white"
              >
                <X size={16} />
              </button>
            </div>
            <pre
              style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
              className="rounded-xl border p-3 text-xs font-mono whitespace-pre-wrap max-h-72 overflow-y-auto"
            >
              {iniPreviewText || '; 暂无 config_ini 条目'}
            </pre>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => {
                  void navigator.clipboard.writeText(iniPreviewText);
                  showToast('ok', '已复制 config.ini 内容');
                }}
                className="px-3.5 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-xs font-medium"
              >
                复制到剪贴板
              </button>
            </div>
          </div>
        </div>
      )}
    </aside>
  );
}
