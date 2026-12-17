// src/pages/RPAWorkbench/index.tsx
import { Component, useEffect, useRef, useState, type ErrorInfo, type ReactNode } from 'react';
import {
  Workflow,
  Plus,
  Trash2,
  Wifi,
  WifiOff,
  CheckCircle2,
  AlertTriangle,
  RefreshCw,
  Check,
  X,
  BookOpen,
  Sparkles,
  ShieldCheck,
  Layers,
  Activity,
  Download,
  Upload,
  KeyRound,
  Monitor,
  Package,
  FolderArchive,
  Settings2,
  ChevronUp,
  ChevronDown,
} from 'lucide-react';
import { useRpaStore } from '../../store/useRpaStore';
import { rpaApi } from '../../utils/rpaApi';
import ViewStatePanel from '../../components/common/ViewStatePanel';
import StageChatPanel from './components/StageChatPanel';
import FlowCanvas from './components/FlowCanvas';
import MainFlowCanvas from './components/MainFlowCanvas';
import RightDrawer from './components/RightDrawer';
import CompileResultModal from './components/CompileResultModal';
import ExportManualModal from './components/ExportManualModal';
import ServiceLogModal from './components/ServiceLogModal';
import ModelProviderModal from './components/ModelProviderModal';
import ClientAgentModal from './components/ClientAgentModal';
import { normalizeSubflowName, type RpaEngineMode, type RpaLegacyCandidate, type RpaSubflowItem } from '../../types/rpa';

class RpaErrorBoundary extends Component<
  { children: ReactNode },
  { error: Error | null }
> {
  constructor(props: { children: ReactNode }) {
    super(props);
    this.state = { error: null };
  }

  static getDerivedStateFromError(error: Error): { error: Error } {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('[RPAWorkbench] 渲染异常:', error, info);
  }

  render() {
    if (this.state.error) {
      return (
        <div
          style={{ backgroundColor: 'var(--bg-base)', color: 'var(--text-primary)' }}
          className="flex-1 h-full flex items-center justify-center p-6"
        >
          <div
            style={{ backgroundColor: 'var(--bg-surface)', borderColor: 'var(--border-main)' }}
            className="max-w-lg w-full rounded-2xl border p-6 space-y-4 shadow-2xl"
          >
            <div className="flex items-center gap-2 text-rose-400 font-bold text-sm">
              <AlertTriangle size={18} />
              <span>RPA 工作台视图出现异常</span>
            </div>
            <p
              style={{ color: 'var(--text-secondary)', backgroundColor: 'var(--bg-input)' }}
              className="text-xs font-mono p-3 rounded-xl break-all border border-rose-500/25"
            >
              {this.state.error.message || '未知渲染错误'}
            </p>
            <div className="flex items-center justify-end gap-2">
              <button
                type="button"
                onClick={() => this.setState({ error: null })}
                className="px-3 py-1.5 rounded-lg border border-gray-600 text-xs hover:border-blue-500"
              >
                尝试恢复
              </button>
              <button
                type="button"
                onClick={() => window.location.reload()}
                className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-xs font-medium"
              >
                <RefreshCw size={12} />
                <span>重新加载页面</span>
              </button>
            </div>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}

function RPAWorkbenchInner() {
  const {
    projects,
    isLoadingProjects,
    projectsError,
    activeProjectId,
    detail,
    isLoadingDetail,
    detailError,
    activeCanvasMode,
    activeSubflowId,
    bridgeStatus,
    clientAgents,
    engineMode,
    autoDevRunning,
    autoDevProgress,
    compileResult,
    compileCopied,
    toast,
    fetchBridgeStatus,
    fetchClientAgents,
    fetchProjects,
    selectProject,
    createProject,
    deleteProject,
    updateProjectMeta,
    enterMainCanvas,
    enterSubflowCanvas,
    setEngineMode,
    modelProviders,
    fetchModelProviders,
    toggleSubflowAcceptance,
    createSubflow,
    exportCurrentProjectBundle,
    exportCurrentProjectDeliveryZip,
    exportCurrentProjectIsearchZip,
    importProjectBundleFile,
    closeCompileModal,
    fetchKbAssets,
    showToast,
  } = useRpaStore();

  const [createProjOpen, setCreateProjOpen] = useState(false);
  const [newProjName, setNewProjName] = useState('');
  const [newProjDesc, setNewProjDesc] = useState('');
  const [newProDir, setNewProDir] = useState('D:/RPA/Project/NewBot');
  const [isCreating, setIsCreating] = useState(false);

  const [newSfOpen, setNewSfOpen] = useState(false);
  const [newSfLayer, setNewSfLayer] = useState('02');
  const [newSfName, setNewSfName] = useState('');
  const [newSfDesc, setNewSfDesc] = useState('');
  const [newSfInputsText, setNewSfInputsText] = useState('');
  const [newSfOutputsText, setNewSfOutputsText] = useState('');

  // Phase 3: Flow-to-Doc 手册弹窗 & 验收沉淀至知识库确认弹窗 & 服务日志弹窗 & 外部模型 API 弹窗
  const [exportManualOpen, setExportManualOpen] = useState(false);
  const [serviceLogOpen, setServiceLogOpen] = useState(false);
  const [modelProviderOpen, setModelProviderOpen] = useState(false);
  const [clientAgentOpen, setClientAgentOpen] = useState(false);
  const [transferMenuOpen, setTransferMenuOpen] = useState(false);
  const [settingsMenuOpen, setSettingsMenuOpen] = useState(false);
  const [subflowBarCollapsed, setSubflowBarCollapsed] = useState<boolean>(() => {
    try {
      return localStorage.getItem('rpa_subflow_bar_collapsed') === '1';
    } catch {
      return false;
    }
  });
  const importFileRef = useRef<HTMLInputElement>(null);
  const [promotePromptState, setPromotePromptState] = useState<{
    subflow: RpaSubflowItem;
    candidates: RpaLegacyCandidate[];
  } | null>(null);
  const [isPromoting, setIsPromoting] = useState(false);

  const [proDirEditing, setProDirEditing] = useState<{ projId: string; value: string } | null>(null);
  const proDirDraft =
    proDirEditing && proDirEditing.projId === detail?.project.id
      ? proDirEditing.value
      : detail?.project.pro_dir || '';

  useEffect(() => {
    void fetchProjects(true);
    void fetchBridgeStatus();
    void fetchClientAgents();
    void fetchModelProviders();
    const timer = window.setInterval(() => {
      void fetchBridgeStatus();
      void fetchClientAgents();
    }, 15000);
    return () => window.clearInterval(timer);
  }, [fetchProjects, fetchBridgeStatus, fetchClientAgents, fetchModelProviders]);

  const handleCreateProject = async () => {
    const clean = newProjName.trim();
    if (!clean) return;
    setIsCreating(true);
    try {
      await createProject(clean, newProjDesc.trim(), newProDir.trim() || 'D:/RPA/Project/NewBot');
      setCreateProjOpen(false);
      setNewProjName('');
      setNewProjDesc('');
    } finally {
      setIsCreating(false);
    }
  };

  const handleCreateSubflow = async () => {
    const clean = normalizeSubflowName(newSfName.trim(), newSfLayer);
    if (!newSfName.trim()) return;
    const parseNames = (raw: string) =>
      raw
        .split(/[,，\n]/)
        .map((s) => s.trim())
        .filter(Boolean)
        .map((name) => ({ name, type: 'str', desc: '' }));
    await createSubflow(newSfLayer, clean, {
      description: newSfDesc.trim(),
      inputs: parseNames(newSfInputsText),
      outputs: parseNames(newSfOutputsText),
    });
    setNewSfOpen(false);
    setNewSfName('');
    setNewSfDesc('');
    setNewSfInputsText('');
    setNewSfOutputsText('');
  };

  const handleToggleAcceptanceWithPromote = async (sf: RpaSubflowItem) => {
    const wasDraft = sf.acceptance_status !== 'verified';
    await toggleSubflowAcceptance(sf);
    if (wasDraft && detail) {
      try {
        const preview = await rpaApi.promoteProjectToKb({
          project_id: detail.project.id,
          subflow_id: sf.id,
          module_ids: detail.modules.map((m) => m.id),
          user_confirmed: true,
          dry_run: true,
        });
        if (preview.candidates && preview.candidates.length > 0) {
          setPromotePromptState({ subflow: sf, candidates: preview.candidates });
        }
      } catch {
        // ignore promote preview hiccup
      }
    }
  };

  const handleConfirmPromote = async () => {
    if (!detail || !promotePromptState) return;
    setIsPromoting(true);
    try {
      const res = await rpaApi.promoteProjectToKb({
        project_id: detail.project.id,
        subflow_id: promotePromptState.subflow.id,
        module_ids: detail.modules.map((m) => m.id),
        user_confirmed: true,
        dry_run: false,
      });
      setPromotePromptState(null);
      await fetchKbAssets();
      showToast('ok', `已成功脱敏并沉淀 ${res.saved_count || 0} 条资产至 RPA 知识库`);
    } catch (err) {
      showToast('err', err instanceof Error ? err.message : '沉淀知识库失败');
    } finally {
      setIsPromoting(false);
    }
  };

  const toggleSubflowBarCollapsed = () => {
    setSubflowBarCollapsed((prev) => {
      const next = !prev;
      try {
        localStorage.setItem('rpa_subflow_bar_collapsed', next ? '1' : '0');
      } catch {
        // ignore storage errors
      }
      return next;
    });
  };

  const bridgeOnline = Boolean(bridgeStatus?.online);

  return (
    <div
      onClick={() => {
        if (transferMenuOpen) setTransferMenuOpen(false);
        if (settingsMenuOpen) setSettingsMenuOpen(false);
      }}
      style={{ backgroundColor: 'var(--bg-base)', color: 'var(--text-primary)' }}
      className="flex flex-col h-full w-full overflow-hidden relative"
    >
      {/* 全局 Toast */}
      {toast && (
        <div
          className={`fixed top-4 right-5 z-[100] flex items-center gap-2 px-3.5 py-2 rounded-xl text-xs font-medium shadow-xl border ${
            toast.type === 'ok'
              ? 'bg-emerald-950/90 border-emerald-500/40 text-emerald-200'
              : 'bg-rose-950/90 border-rose-500/40 text-rose-200'
          }`}
        >
          {toast.type === 'ok' ? <CheckCircle2 size={15} /> : <AlertTriangle size={15} />}
          <span>{toast.text}</span>
        </div>
      )}

      {/* 极简单行顶部工作台工具栏 */}
      <header
        style={{ backgroundColor: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
        className="px-3 py-1.5 border-b flex items-center justify-between gap-2 shrink-0 relative z-40"
      >
        <div className="flex items-center gap-2 min-w-0">
          <div className="flex items-center gap-1.5 font-bold text-xs shrink-0">
            <Workflow size={16} className="text-blue-400" />
            <span className="hidden sm:inline">RPA 工作台</span>
          </div>

          <select
            value={activeProjectId}
            onChange={(e) => void selectProject(e.target.value)}
            style={{
              backgroundColor: 'var(--bg-input)',
              borderColor: 'var(--border-main)',
              color: 'var(--text-primary)',
            }}
            className="rounded-lg border px-2.5 py-1 text-xs min-w-[160px] max-w-[240px] focus:outline-none focus:border-blue-500"
          >
            {projects.length === 0 && <option value="">暂无 RPA 项目</option>}
            {projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>

          <div className="relative group/sw inline-flex items-center">
            <button
              type="button"
              onClick={() => setCreateProjOpen(true)}
              aria-label="新建 RPA 项目"
              className="theme-switch-btn w-7 h-7 rounded-lg inline-flex items-center justify-center cursor-pointer"
            >
              <Plus size={14} className="text-blue-400" />
            </button>
            <div className="theme-switch-tooltip pointer-events-none opacity-0 group-hover/sw:opacity-100 transition-opacity duration-150 absolute top-full left-0 mt-1.5 px-2 py-1 rounded-lg text-[10.5px] font-medium whitespace-nowrap z-50">
              新建 RPA 项目
            </div>
          </div>

          <input
            ref={importFileRef}
            type="file"
            accept=".json,.rpa-project.json"
            className="hidden"
            onChange={(e) => {
              const file = e.target.files?.[0];
              e.target.value = '';
              if (!file) return;
              void file.text().then(async (txt) => {
                try {
                  const parsed = JSON.parse(txt) as Record<string, unknown>;
                  await importProjectBundleFile(parsed);
                } catch {
                  showToast('err', '导入工程失败：文件不是有效的 .rpa-project.json');
                }
              });
            }}
          />
        </div>

        {/* 右侧：笔记页同款紧凑开关风格图标组 + 聚合菜单 */}
        <div
          className="flex items-center gap-1.5 shrink-0"
          onClick={(e) => e.stopPropagation()}
        >
          {/* 客户机代理开关 */}
          <div className="relative group/sw inline-flex items-center">
            <button
              type="button"
              onClick={() => setClientAgentOpen(true)}
              aria-label="客户机代理与试跑中心"
              className={`theme-switch-btn relative w-7 h-7 rounded-lg inline-flex items-center justify-center cursor-pointer ${
                clientAgents.length > 0 ? 'is-active' : 'opacity-85 hover:opacity-100'
              }`}
            >
              <Monitor size={14} className={clientAgents.length > 0 ? 'text-emerald-400' : ''} />
              {clientAgents.length > 0 && (
                <span className="absolute -top-1 -right-1 min-w-[14px] h-[14px] px-0.5 rounded-full bg-emerald-500 text-white text-[9px] font-mono leading-[14px] text-center">
                  {clientAgents.length}
                </span>
              )}
            </button>
            <div className="theme-switch-tooltip pointer-events-none opacity-0 group-hover/sw:opacity-100 transition-opacity duration-150 absolute top-full right-0 mt-1.5 px-2.5 py-1 rounded-lg text-[11px] font-medium whitespace-nowrap z-50">
              {clientAgents.length > 0
                ? `客户机 ${clientAgents.length} 在线 · 点击打开探测/试跑控制台`
                : '客户机代理离线 · 点击下载或配置'}
            </div>
          </div>

          {/* agy 桥接状态开关 */}
          <div className="relative group/sw inline-flex items-center">
            <button
              type="button"
              onClick={() => void fetchBridgeStatus(true)}
              aria-label="agy 桥接状态"
              className={`theme-switch-btn relative w-7 h-7 rounded-lg inline-flex items-center justify-center cursor-pointer ${
                bridgeOnline ? 'is-active' : 'opacity-85 hover:opacity-100'
              }`}
            >
              {bridgeOnline ? (
                <Wifi size={14} className="text-emerald-400" />
              ) : (
                <WifiOff size={14} className="text-rose-400" />
              )}
            </button>
            <div className="theme-switch-tooltip pointer-events-none opacity-0 group-hover/sw:opacity-100 transition-opacity duration-150 absolute top-full right-0 mt-1.5 px-2.5 py-1 rounded-lg text-[11px] font-medium whitespace-nowrap z-50">
              {bridgeOnline
                ? `agy 在线 (${bridgeStatus?.bridge?.hostname || '笔记本'})${bridgeStatus?.busy ? ' · 推理中' : ''} · 点击刷新`
                : 'agy 离线 · 点击刷新状态'}
            </div>
          </div>

          {/* 导入 / 导出 / 交付聚合菜单 */}
          <div className="relative group/sw inline-flex items-center">
            <button
              type="button"
              onClick={() => {
                setSettingsMenuOpen(false);
                setTransferMenuOpen((v) => !v);
              }}
              aria-label="导入导出与交付"
              className={`theme-switch-btn w-7 h-7 rounded-lg inline-flex items-center justify-center cursor-pointer ${
                transferMenuOpen ? 'is-active' : 'opacity-85 hover:opacity-100'
              }`}
            >
              <Package size={14} />
            </button>
            <div className="theme-switch-tooltip pointer-events-none opacity-0 group-hover/sw:opacity-100 transition-opacity duration-150 absolute top-full right-0 mt-1.5 px-2.5 py-1 rounded-lg text-[11px] font-medium whitespace-nowrap z-50">
              导入 / 导出 / 交付包 / 生成手册
            </div>
            {transferMenuOpen && (
              <div
                style={{
                  backgroundColor: 'var(--bg-surface)',
                  borderColor: 'var(--border-main)',
                  color: 'var(--text-primary)',
                }}
                className="absolute right-0 top-full mt-2 w-52 rounded-xl border shadow-2xl py-1.5 z-50 text-xs"
              >
                <button
                  type="button"
                  onClick={() => {
                    setTransferMenuOpen(false);
                    importFileRef.current?.click();
                  }}
                  className="w-full text-left px-3 py-1.5 hover:bg-blue-500/12 flex items-center gap-2"
                >
                  <Upload size={13} className="text-blue-400" />
                  <span>导入工程 (.json)</span>
                </button>
                {detail && (
                  <>
                    <button
                      type="button"
                      onClick={() => {
                        setTransferMenuOpen(false);
                        void exportCurrentProjectBundle();
                      }}
                      className="w-full text-left px-3 py-1.5 hover:bg-blue-500/12 flex items-center gap-2"
                    >
                      <Download size={13} />
                      <span>导出工程 (.json)</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setTransferMenuOpen(false);
                        void exportCurrentProjectIsearchZip();
                      }}
                      className="w-full text-left px-3 py-1.5 hover:bg-cyan-500/12 text-cyan-400 flex items-center gap-2"
                    >
                      <FolderArchive size={13} />
                      <span>导出艺赛旗原生工程</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setTransferMenuOpen(false);
                        void exportCurrentProjectDeliveryZip();
                      }}
                      className="w-full text-left px-3 py-1.5 hover:bg-blue-500/12 text-blue-400 flex items-center gap-2"
                    >
                      <Package size={13} />
                      <span>导出标准交付包 (.zip)</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setTransferMenuOpen(false);
                        setExportManualOpen(true);
                      }}
                      className="w-full text-left px-3 py-1.5 hover:bg-emerald-500/12 text-emerald-400 border-t border-gray-700/30 mt-1 pt-2 flex items-center gap-2"
                    >
                      <BookOpen size={13} />
                      <span>Flow-to-Doc 生成手册</span>
                    </button>
                  </>
                )}
              </div>
            )}
          </div>

          {/* 工程设置与工具聚合菜单 */}
          <div className="relative group/sw inline-flex items-center">
            <button
              type="button"
              onClick={() => {
                setTransferMenuOpen(false);
                setSettingsMenuOpen((v) => !v);
              }}
              aria-label="工程设置与工具"
              className={`theme-switch-btn w-7 h-7 rounded-lg inline-flex items-center justify-center cursor-pointer ${
                settingsMenuOpen ? 'is-active' : 'opacity-85 hover:opacity-100'
              }`}
            >
              <Settings2 size={14} />
            </button>
            <div className="theme-switch-tooltip pointer-events-none opacity-0 group-hover/sw:opacity-100 transition-opacity duration-150 absolute top-full right-0 mt-1.5 px-2.5 py-1 rounded-lg text-[11px] font-medium whitespace-nowrap z-50">
              工程配置 · ProDir · 引擎 · 模型 API · 日志
            </div>
            {settingsMenuOpen && (
              <div
                style={{
                  backgroundColor: 'var(--bg-surface)',
                  borderColor: 'var(--border-main)',
                  color: 'var(--text-primary)',
                }}
                className="absolute right-0 top-full mt-2 w-64 rounded-xl border shadow-2xl p-3 z-50 text-xs space-y-2.5"
              >
                {detail && (
                  <div>
                    <label style={{ color: 'var(--text-muted)' }} className="block text-[10.5px] mb-1">
                      客户机工程目录 (ProDir)
                    </label>
                    <input
                      value={proDirDraft}
                      onChange={(e) =>
                        setProDirEditing({ projId: detail.project.id, value: e.target.value })
                      }
                      onBlur={() => {
                        if (proDirDraft.trim() && proDirDraft.trim() !== detail.project.pro_dir) {
                          void updateProjectMeta({ pro_dir: proDirDraft.trim() });
                        }
                        setProDirEditing(null);
                      }}
                      style={{
                        backgroundColor: 'var(--bg-input)',
                        borderColor: 'var(--border-main)',
                        color: 'var(--text-primary)',
                      }}
                      className="w-full rounded-lg border px-2 py-1 text-[11px] font-mono focus:outline-none focus:border-blue-500"
                    />
                  </div>
                )}

                <div>
                  <label style={{ color: 'var(--text-muted)' }} className="block text-[10.5px] mb-1">
                    AI 推理引擎
                  </label>
                  <select
                    value={engineMode}
                    onChange={(e) => setEngineMode(e.target.value as RpaEngineMode)}
                    style={{
                      backgroundColor: 'var(--bg-input)',
                      borderColor: 'var(--border-main)',
                      color: 'var(--text-primary)',
                    }}
                    className="w-full rounded-lg border px-2 py-1 text-[11px] focus:outline-none focus:border-blue-500"
                  >
                    <option value="auto">自动（优先 agy）</option>
                    <option value="agy">强制 agy 笔记本</option>
                    <option value="fallback">直连降级 API</option>
                  </select>
                </div>

                <div className="pt-1 border-t border-gray-700/30 space-y-1">
                  <button
                    type="button"
                    onClick={() => {
                      setSettingsMenuOpen(false);
                      setModelProviderOpen(true);
                    }}
                    className="w-full text-left px-2 py-1.5 rounded-lg hover:bg-violet-500/12 flex items-center justify-between"
                  >
                    <span className="inline-flex items-center gap-2">
                      <KeyRound size={13} className="text-violet-400" />
                      <span>外部模型 API</span>
                    </span>
                    <span className="text-[10px] font-mono text-violet-400">{modelProviders.length}</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setSettingsMenuOpen(false);
                      setServiceLogOpen(true);
                    }}
                    className="w-full text-left px-2 py-1.5 rounded-lg hover:bg-blue-500/12 flex items-center gap-2"
                  >
                    <Activity size={13} className="text-blue-400" />
                    <span>服务调用日志</span>
                  </button>
                  {detail && (
                    <button
                      type="button"
                      onClick={() => {
                        setSettingsMenuOpen(false);
                        if (window.confirm(`确认删除 RPA 项目「${detail.project.name}」及其所有流程与模块？`)) {
                          void deleteProject(detail.project.id);
                        }
                      }}
                      className="w-full text-left px-2 py-1.5 rounded-lg hover:bg-rose-500/12 text-rose-400 flex items-center gap-2"
                    >
                      <Trash2 size={13} />
                      <span>删除当前项目</span>
                    </button>
                  )}
                </div>
              </div>
            )}
          </div>
        </div>
      </header>

      {/* Main 主画布 + 5 层标准骨架子流程切换栏（支持笔记页同款居中扁平拉手折叠） */}
      {detail && (
        <div className="shrink-0 flex flex-col">
          {!subflowBarCollapsed && (
            <div
              style={{ backgroundColor: 'var(--bg-surface-alt)', borderColor: 'var(--border-subtle)' }}
              className="px-3 py-1 border-b flex items-center gap-1.5 overflow-x-auto"
            >
              <button
                type="button"
                onClick={enterMainCanvas}
                style={
                  activeCanvasMode === 'main'
                    ? undefined
                    : { backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-subtle)' }
                }
                className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg border text-xs shrink-0 transition-colors ${
                  activeCanvasMode === 'main'
                    ? 'bg-indigo-600/25 border-indigo-500/60 text-indigo-300 font-semibold'
                    : 'text-gray-400 hover:text-gray-200'
                }`}
                title="顶层 Main 主编排画布：查看与编排子流程之间的调用连线与参数传递"
              >
                <Layers size={12} />
                <span>Main (主画布)</span>
              </button>

              <span style={{ color: 'var(--border-main)' }} className="text-xs px-0.5 select-none">
                |
              </span>

              {detail.subflows.map((sf) => {
                const active = activeCanvasMode === 'subflow' && sf.id === activeSubflowId;
                return (
                  <div
                    key={sf.id}
                    style={
                      active
                        ? undefined
                        : { backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-subtle)' }
                    }
                    className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg border text-xs shrink-0 transition-colors ${
                      active
                        ? 'bg-blue-600/20 border-blue-500/50 text-blue-400 font-semibold'
                        : 'text-gray-400 hover:text-gray-200'
                    }`}
                  >
                    <button
                      type="button"
                      onClick={() => enterSubflowCanvas(sf.id)}
                      className="text-left inline-flex items-center gap-1.5"
                    >
                      {autoDevRunning && autoDevProgress?.currentSubflowId === sf.id && (
                        <span
                          className="w-2 h-2 rounded-full bg-emerald-400 animate-ping shrink-0"
                          title="自动连续开发正在执行此子流程"
                        />
                      )}
                      <span>{sf.name}</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => void handleToggleAcceptanceWithPromote(sf)}
                      title={sf.acceptance_status === 'verified' ? '已验收通过（点击恢复草稿）' : '点击标记验收通过并可一键沉淀至知识库'}
                      className={`p-0.5 rounded ${
                        sf.acceptance_status === 'verified'
                          ? 'text-emerald-400 bg-emerald-500/15'
                          : 'text-gray-500 hover:text-emerald-400'
                      }`}
                    >
                      <Check size={11} />
                    </button>
                  </div>
                );
              })}

              <button
                type="button"
                onClick={() => setNewSfOpen(true)}
                className="inline-flex items-center gap-1 px-2 py-1 rounded-lg text-xs text-blue-400 hover:bg-blue-500/10 shrink-0"
              >
                <Plus size={12} />
                <span>新增子流程</span>
              </button>
            </div>
          )}

          <div
            style={{ backgroundColor: 'var(--bg-base)', borderColor: 'var(--border-subtle)' }}
            className="h-3.5 border-b flex items-center justify-center select-none"
          >
            <button
              type="button"
              onClick={toggleSubflowBarCollapsed}
              aria-label={subflowBarCollapsed ? '展开子流程页签栏' : '收起子流程页签栏'}
              title={subflowBarCollapsed ? '展开 Main / 子流程页签栏' : '收起 Main / 子流程页签栏'}
              style={{ backgroundColor: 'var(--bg-surface)', borderColor: 'var(--border-main)', color: 'var(--text-muted)' }}
              className="inline-flex items-center justify-center w-24 h-3 rounded-full border hover:border-blue-500/60 hover:text-blue-400 transition-colors cursor-pointer"
            >
              {subflowBarCollapsed ? <ChevronDown size={10} /> : <ChevronUp size={10} />}
            </button>
          </div>
        </div>
      )}

      {/* 主体三栏区 */}
      {isLoadingProjects || isLoadingDetail ? (
        <div className="flex-1 flex items-center justify-center">
          <ViewStatePanel
            status="loading"
            title="正在加载 RPA 工程工作台..."
            message="同步 5 层骨架、Flow IR 画布与双层参数账本"
          />
        </div>
      ) : projectsError || detailError ? (
        <div className="flex-1 flex items-center justify-center">
          <ViewStatePanel
            status="error"
            title="工作台加载失败"
            message={projectsError || detailError || undefined}
            onRetry={() => void fetchProjects(true)}
          />
        </div>
      ) : !detail ? (
        <div className="flex-1 flex items-center justify-center p-6">
          <div
            style={{ backgroundColor: 'var(--bg-surface)', borderColor: 'var(--border-main)' }}
            className="max-w-md w-full rounded-2xl border p-6 text-center space-y-3 shadow-xl"
          >
            <Workflow size={32} className="text-blue-400 mx-auto" />
            <h2 className="text-sm font-bold">欢迎使用艺赛旗 RPA 自动化工作台</h2>
            <p style={{ color: 'var(--text-muted)' }} className="text-xs leading-relaxed">
              点击上方「新建项目」即可自动注入标准 5 层生命周期骨架、双层参数账本与 6 要素 Python 模块模板。
            </p>
            <button
              type="button"
              onClick={() => setCreateProjOpen(true)}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-blue-600 hover:bg-blue-500 text-white text-xs font-medium"
            >
              <Plus size={14} />
              <span>创建第一个 RPA 项目</span>
            </button>
          </div>
        </div>
      ) : (
        <div className="flex-1 flex min-h-0 overflow-hidden">
          <StageChatPanel
            onOpenModelProviders={() => setModelProviderOpen(true)}
            onOpenClientAgent={() => setClientAgentOpen(true)}
          />
          {activeCanvasMode === 'main' ? <MainFlowCanvas /> : <FlowCanvas />}
          <RightDrawer />
        </div>
      )}

      {/* 新建项目弹窗 */}
      {createProjOpen && (
        <div className="fixed inset-0 bg-black/65 backdrop-blur-xs flex items-center justify-center z-50 p-4">
          <div
            style={{
              backgroundColor: 'var(--bg-surface)',
              borderColor: 'var(--border-main)',
              color: 'var(--text-primary)',
            }}
            className="w-full max-w-md rounded-2xl border p-5 shadow-2xl space-y-3.5"
          >
            <div className="flex items-center justify-between">
              <span className="font-bold text-sm">新建 RPA 工程项目</span>
              <button type="button" onClick={() => setCreateProjOpen(false)} className="text-gray-400 hover:text-white">
                <X size={16} />
              </button>
            </div>
            <div className="space-y-2.5 text-xs">
              <div>
                <label style={{ color: 'var(--text-muted)' }} className="block mb-1">
                  项目名称
                </label>
                <input
                  value={newProjName}
                  onChange={(e) => setNewProjName(e.target.value)}
                  placeholder="例如：电网日终对账机器人"
                  style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                  className="w-full rounded-xl border px-3 py-2 focus:outline-none focus:border-blue-500"
                />
              </div>
              <div>
                <label style={{ color: 'var(--text-muted)' }} className="block mb-1">
                  艺赛旗项目 ProDir（用于编译 flow_copy）
                </label>
                <input
                  value={newProDir}
                  onChange={(e) => setNewProDir(e.target.value)}
                  placeholder="D:/RPA/Project/MyBot"
                  style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                  className="w-full rounded-xl border px-3 py-2 font-mono focus:outline-none focus:border-blue-500"
                />
              </div>
              <div>
                <label style={{ color: 'var(--text-muted)' }} className="block mb-1">
                  业务简述（可选）
                </label>
                <textarea
                  value={newProjDesc}
                  onChange={(e) => setNewProjDesc(e.target.value)}
                  rows={2}
                  placeholder="简述目标系统与核心自动化动作..."
                  style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                  className="w-full rounded-xl border px-3 py-2 focus:outline-none focus:border-blue-500"
                />
              </div>
            </div>
            <div className="flex justify-end gap-2 pt-1">
              <button
                type="button"
                onClick={() => setCreateProjOpen(false)}
                className="px-3 py-1.5 rounded-lg text-xs text-gray-400"
              >
                取消
              </button>
              <button
                type="button"
                disabled={isCreating || !newProjName.trim()}
                onClick={() => void handleCreateProject()}
                className="px-4 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 disabled:opacity-40 text-white text-xs font-medium"
              >
                {isCreating ? '创建中...' : '创建并注入 5 层骨架'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* 新增子流程弹窗 */}
      {newSfOpen && (
        <div className="fixed inset-0 bg-black/65 backdrop-blur-xs flex items-center justify-center z-50 p-4">
          <div
            style={{
              backgroundColor: 'var(--bg-surface)',
              borderColor: 'var(--border-main)',
              color: 'var(--text-primary)',
            }}
            className="w-full max-w-sm rounded-2xl border p-5 shadow-2xl space-y-3"
          >
            <div className="flex items-center justify-between">
              <span className="font-bold text-sm">新增子流程</span>
              <button type="button" onClick={() => setNewSfOpen(false)} className="text-gray-400 hover:text-white">
                <X size={16} />
              </button>
            </div>
            <div className="space-y-2 text-xs">
              <select
                value={newSfLayer}
                onChange={(e) => setNewSfLayer(e.target.value)}
                style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                className="w-full rounded-xl border px-3 py-2"
              >
                <option value="00">00 层 - 初始化与环境校验</option>
                <option value="01">01 层 - 前置数据准备</option>
                <option value="02">02 层 - 核心业务流程</option>
                <option value="98">98 层 - 后置扩展钩子</option>
                <option value="99">99 层 - 全局异常与清理</option>
              </select>
              <div>
                <input
                  value={newSfName}
                  onChange={(e) => setNewSfName(e.target.value)}
                  placeholder="例如：sf_02_登录并导出报表（禁止数字开头）"
                  style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                  className="w-full rounded-xl border px-3 py-2"
                />
                <p style={{ color: 'var(--text-muted)' }} className="text-[10px] mt-1 px-0.5">
                  命名不可数字开头；若以数字开头，保存时将自动添加 <code className="text-blue-400">sf_</code> 前缀。
                </p>
              </div>
              <textarea
                value={newSfDesc}
                onChange={(e) => setNewSfDesc(e.target.value)}
                rows={2}
                placeholder="职责备注（可选）：说明该子流程干什么，AI 分段开发时将按此执行"
                style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                className="w-full rounded-xl border px-3 py-2"
              />
              <input
                value={newSfInputsText}
                onChange={(e) => setNewSfInputsText(e.target.value)}
                placeholder="输入参数（可选，逗号分隔，如 env_ctx, trade_date）"
                style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                className="w-full rounded-xl border px-3 py-2 font-mono"
              />
              <input
                value={newSfOutputsText}
                onChange={(e) => setNewSfOutputsText(e.target.value)}
                placeholder="输出参数（可选，逗号分隔，如 report_path, row_count）"
                style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                className="w-full rounded-xl border px-3 py-2 font-mono"
              />
            </div>
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setNewSfOpen(false)} className="px-3 py-1.5 rounded-lg text-xs text-gray-400">
                取消
              </button>
              <button
                type="button"
                disabled={!newSfName.trim()}
                onClick={() => void handleCreateSubflow()}
                className="px-4 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 disabled:opacity-40 text-white text-xs font-medium"
              >
                创建子流程
              </button>
            </div>
          </div>
        </div>
      )}

      {/* 编译成功与《人工补线清单》弹窗 */}
      <CompileResultModal
        result={compileResult}
        copied={compileCopied}
        onClose={closeCompileModal}
      />

      {/* Flow-to-Doc 手册生成与云端笔记归档弹窗 */}
      <ExportManualModal
        open={exportManualOpen}
        onClose={() => setExportManualOpen(false)}
      />

      {/* 验收通过后沉淀至 RPA 知识库确认弹窗 */}
      {promotePromptState && (
        <div className="fixed inset-0 bg-black/65 backdrop-blur-xs flex items-center justify-center z-50 p-4">
          <div
            style={{
              backgroundColor: 'var(--bg-surface)',
              borderColor: 'var(--border-main)',
              color: 'var(--text-primary)',
            }}
            className="w-full max-w-lg rounded-2xl border p-5 shadow-2xl space-y-3.5"
          >
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 font-bold text-sm text-emerald-400">
                <Sparkles size={17} />
                <span>子流程已验收通过 — 是否沉淀至 RPA 知识库？</span>
              </div>
              <button
                type="button"
                onClick={() => setPromotePromptState(null)}
                className="text-gray-400 hover:text-white"
              >
                <X size={16} />
              </button>
            </div>
            <p style={{ color: 'var(--text-muted)' }} className="text-xs leading-relaxed">
              系统已自动对子流程「{promotePromptState.subflow.name}」及关联 Python 模块执行泛化脱敏（剥离具体盘符路径、凭据、邮箱与 NodePTag），预览如下：
            </p>
            <div className="space-y-1.5 max-h-56 overflow-y-auto">
              {promotePromptState.candidates.map((cand, idx) => (
                <div
                  key={`${cand.name}_${idx}`}
                  style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                  className="rounded-xl border p-2.5 text-xs space-y-1"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-semibold">
                      [{cand.layer}] {cand.name}
                    </span>
                    <span className="text-[10px] text-emerald-400">
                      脱敏 {cand.sanitized_replacements.length} 处
                    </span>
                  </div>
                  {cand.quality_gate.issues.length > 0 ? (
                    <div className="text-[11px] text-amber-400">
                      门禁提示（将以草稿入库）：{cand.quality_gate.issues.join('；')}
                    </div>
                  ) : (
                    <div className="text-[11px] text-emerald-400 flex items-center gap-1">
                      <ShieldCheck size={12} />
                      <span>质量门禁通过，将以 verified 状态入库参与全局 RAG 复用</span>
                    </div>
                  )}
                </div>
              ))}
            </div>
            <div className="flex justify-end gap-2 pt-1">
              <button
                type="button"
                onClick={() => setPromotePromptState(null)}
                className="px-3 py-1.5 rounded-lg text-xs text-gray-400"
              >
                暂不沉淀
              </button>
              <button
                type="button"
                disabled={isPromoting}
                onClick={() => void handleConfirmPromote()}
                className="px-4 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white text-xs font-medium"
              >
                {isPromoting ? '正在入库...' : '一键脱敏并沉淀至知识库'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* 服务调用日志排查弹窗 */}
      <ServiceLogModal
        open={serviceLogOpen}
        onClose={() => setServiceLogOpen(false)}
      />

      {/* 自定义外部模型 API 管理弹窗 */}
      <ModelProviderModal
        open={modelProviderOpen}
        onClose={() => setModelProviderOpen(false)}
      />

      {/* M2 客户机免安装绿色代理与实机环境探测弹窗 */}
      <ClientAgentModal
        open={clientAgentOpen}
        onClose={() => setClientAgentOpen(false)}
      />
    </div>
  );
}

export default function RPAWorkbench() {
  return (
    <RpaErrorBoundary>
      <RPAWorkbenchInner />
    </RpaErrorBoundary>
  );
}
