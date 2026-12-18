// src/pages/RPAWorkbench/components/ClientAgentModal.tsx
import { useEffect, useState } from 'react';
import {
  AlertTriangle,
  Bell,
  BellOff,
  BookOpen,
  Bot,
  Bug,
  Camera,
  CheckCircle2,
  Copy,
  Download,
  FileText,
  FolderSync,
  History,
  Loader2,
  MessageSquare,
  Monitor,
  Play,
  Radar,
  RefreshCw,
  Rocket,
  Send,
  ShieldCheck,
  Square,
  Terminal,
  Volume2,
  VolumeX,
  Wrench,
  X,
} from 'lucide-react';
import { useRpaStore } from '../../../store/useRpaStore';
import type {
  RpaAutonomyMode,
  RpaRunEngine,
  RpaRunRecord,
  RpaSitExecutionRecord,
  RpaStudioReloadMode,
  RpaStudioRunMode,
} from '../../../types/rpa';

interface ClientAgentModalProps {
  open: boolean;
  onClose: () => void;
}

export default function ClientAgentModal({ open, onClose }: ClientAgentModalProps) {
  const {
    detail,
    clientAgents,
    selectedAgentId,
    isProbingEnv,
    isSyncingToAgent,
    lastProbeScreenshot,
    runRecords,
    isRunningOnAgent,
    isStoppingAgentRun,
    isReactLoopRunning,
    reactLoopEvents,
    sitExecutions,
    isRunningSitSuite,
    fetchClientAgents,
    setSelectedAgentId,
    runProjectEnvProbe,
    syncCurrentProjectToAgent,
    fetchRunRecords,
    runCurrentProjectOnAgent,
    stopCurrentAgentRun,
    startReactAutoFixLoop,
    stopReactAutoFixLoop,
    fetchSitExecutions,
    runCurrentProjectSitSuite,
    downloadBackfilledSitXlsx,
    exportCurrentProjectDeliveryZip,
    consoleAssetsTodo,
    loadConsoleAssetsTodo,
    fetchLatestStudioLog,
    updateProjectMeta,
    downloadClientAgentPackage,
    sendChat,
    showToast,
    desktopNotifyEnabled,
    notifySoundEnabled,
    desktopNotifyPermission,
    toggleDesktopNotify,
    toggleNotifySound,
    testDesktopNotify,
    autopilotRunning,
    startAutopilotPipeline,
    stopAutopilotPipeline,
  } = useRpaStore();

  const [targetAppsInput, setTargetAppsInput] = useState('OUTLOOK.EXE, EXCEL.EXE, ADSR');
  const [targetPathsInput, setTargetPathsInput] = useState('');
  const [captureScreenshot, setCaptureScreenshot] = useState(true);
  const [syncDirOverride, setSyncDirOverride] = useState<{ projId: string; value: string } | null>(null);
  const [preserveConfig, setPreserveConfig] = useState(true);
  const [openStudioAfter, setOpenStudioAfter] = useState(false);
  const [showCliHelp, setShowCliHelp] = useState(false);
  const [lastSyncError, setLastSyncError] = useState<{ code?: string; message?: string } | null>(null);
  const [entryFlowOverride, setEntryFlowOverride] = useState<{ projId: string; value: string } | null>(null);
  const [maxReactRounds, setMaxReactRounds] = useState(3);
  const [requireDraftMail, setRequireDraftMail] = useState(true);
  const [selectedRecordId, setSelectedRecordId] = useState('');
  const [sitScope, setSitScope] = useState<'all_subflows' | 'main_only'>('all_subflows');
  const [collectOutlookDrafts, setCollectOutlookDrafts] = useState(true);
  const [captureSitFinalShot, setCaptureSitFinalShot] = useState(true);
  const [configFilenameOverride, setConfigFilenameOverride] = useState<{ projId: string; value: string } | null>(null);
  const [studioRunMode, setStudioRunMode] = useState<RpaStudioRunMode>('auto');
  const [isFetchingStudioLog, setIsFetchingStudioLog] = useState(false);
  const [isLoadingTodo, setIsLoadingTodo] = useState(false);

  const projectId = detail?.project.id || '';

  useEffect(() => {
    if (open) {
      void fetchClientAgents();
      if (projectId) {
        void fetchRunRecords(projectId);
        void fetchSitExecutions(projectId);
      }
    }
  }, [open, projectId, fetchClientAgents, fetchRunRecords, fetchSitExecutions]);

  if (!open) return null;

  const activeAgent =
    clientAgents.find((a) => a.agent_id === selectedAgentId) || clientAgents[0] || null;
  const probeReport = detail?.project.env_probe_report;
  const hasProbe = Boolean(probeReport && probeReport.probed_at);
  const syncTargetDir =
    syncDirOverride && syncDirOverride.projId === detail?.project.id
      ? syncDirOverride.value
      : detail?.project.pro_dir || '';
  const entryFlow =
    entryFlowOverride && entryFlowOverride.projId === detail?.project.id
      ? entryFlowOverride.value
      : 'Main';
  const autonomyMode: RpaAutonomyMode =
    detail?.project.autonomy_mode === 'full_auto' ? 'full_auto' : 'segmented';
  const runEngine: RpaRunEngine =
    detail?.project.run_engine === 'headless' ? 'headless' : 'studio';
  const studioReloadMode: RpaStudioReloadMode =
    detail?.project.studio_reload_mode === 'auto_reload' ? 'auto_reload' : 'manual_prompt';
  const autoReloadStudio = studioReloadMode === 'auto_reload';
  const configFilename =
    configFilenameOverride && configFilenameOverride.projId === detail?.project.id
      ? configFilenameOverride.value
      : detail?.project.config_filename || '';
  const activeRunRecord: RpaRunRecord | null =
    runRecords.find((r) => r.id === selectedRecordId) || runRecords[0] || null;
  const latestSitExec: RpaSitExecutionRecord | null = sitExecutions[0] || null;

  const handleRunSitSuite = async () => {
    setLastSyncError(null);
    await runCurrentProjectSitSuite({
      agentId: activeAgent?.agent_id,
      targetDir: syncTargetDir.trim() || detail?.project.pro_dir,
      caseScope: sitScope,
      timeoutSeconds: 120,
      requireDraftMail,
      collectOutlookDrafts,
      captureFinalScreenshot: captureSitFinalShot,
      forceWhenStudioRunning: false,
      autoReloadStudio,
      runEngine,
    });
  };

  const handleRunProbe = async () => {
    const apps = targetAppsInput
      .split(/[,，\n]/)
      .map((s) => s.trim())
      .filter(Boolean);
    const paths = targetPathsInput
      .split(/[,，\n]/)
      .map((s) => s.trim())
      .filter(Boolean);
    await runProjectEnvProbe({
      agentId: activeAgent?.agent_id,
      targetApps: apps,
      targetPaths: paths,
      captureScreenshot,
    });
  };

  const handleSyncProject = async () => {
    setLastSyncError(null);
    const res = await syncCurrentProjectToAgent({
      agentId: activeAgent?.agent_id,
      targetDir: syncTargetDir.trim() || detail?.project.pro_dir,
      preserveConfig,
      forceWhenStudioRunning: false,
      autoReloadStudio,
      openStudioAfter,
    });
    if (res && !res.ok) {
      setLastSyncError({ code: res.code, message: res.message });
    }
  };

  const handleRunOnce = async () => {
    setLastSyncError(null);
    const res = await runCurrentProjectOnAgent({
      agentId: activeAgent?.agent_id,
      targetDir: syncTargetDir.trim() || detail?.project.pro_dir,
      entryFlow,
      timeoutSeconds: 120,
      preserveConfig,
      forceWhenStudioRunning: false,
      autoReloadStudio,
      requireDraftMail,
      runEngine,
      studioRunMode,
    });
    if (res?.record?.id) {
      setSelectedRecordId(res.record.id);
    }
    if (res && !res.ok && res.phase === 'sync') {
      setLastSyncError({ code: res.code, message: res.message });
    }
  };

  const handleStartReactLoop = async () => {
    setLastSyncError(null);
    await startReactAutoFixLoop({
      agentId: activeAgent?.agent_id,
      targetDir: syncTargetDir.trim() || detail?.project.pro_dir,
      entryFlow,
      maxRounds: maxReactRounds,
      timeoutSeconds: 120,
      forceWhenStudioRunning: false,
      autoReloadStudio,
      requireDraftMail,
      runEngine,
      studioRunMode,
    });
  };

  const handleFetchLatestStudioLog = async () => {
    setIsFetchingStudioLog(true);
    try {
      const res = await fetchLatestStudioLog({
        agentId: activeAgent?.agent_id,
        entryFlow,
        captureScreenshot: true,
      });
      if (res?.record?.id) {
        setSelectedRecordId(res.record.id);
      }
    } finally {
      setIsFetchingStudioLog(false);
    }
  };

  const handleLoadConsoleTodo = async () => {
    setIsLoadingTodo(true);
    try {
      await loadConsoleAssetsTodo();
    } finally {
      setIsLoadingTodo(false);
    }
  };

  const handleCopyTodoMd = async () => {
    if (!consoleAssetsTodo?.markdown) return;
    try {
      await navigator.clipboard.writeText(consoleAssetsTodo.markdown);
      showToast('ok', '已复制《APA Console 上线资产清单》到剪贴板');
    } catch {
      showToast('err', '复制失败，请手动选中文本复制');
    }
  };

  const handleSendRunErrorToAi = (rec: RpaRunRecord) => {
    const stepText = rec.last_step
      ? `${rec.last_step.flow || rec.entry_flow} / ${rec.last_step.node_id || '-'} (${rec.last_step.title || '-'})`
      : '未捕获到具体节点';
    const msg = [
      `请分析以下【客户机 pythons.exe 实机试跑报错】并给出修复方案与补丁：`,
      `- 入口流程: ${rec.entry_flow} | 状态: ${rec.status} | 退出码: ${rec.returncode} | 耗时: ${Math.round(rec.duration_ms)}ms`,
      `- 最后执行步骤: ${stepText}`,
      rec.traceback ? `\n### Traceback\n\`\`\`text\n${rec.traceback.slice(-3000)}\n\`\`\`` : '',
      rec.main_py_excerpt
        ? `\n### 客户机编译生成的 codes/Main.py 报错上下文\n\`\`\`python\n${rec.main_py_excerpt.slice(-4500)}\n\`\`\``
        : '',
      rec.stderr ? `\n### stderr\n\`\`\`text\n${rec.stderr.slice(-1500)}\n\`\`\`` : '',
      rec.stdout ? `\n### stdout (末尾)\n\`\`\`text\n${rec.stdout.slice(-1500)}\n\`\`\`` : '',
    ]
      .filter(Boolean)
      .join('\n');
    onClose();
    void sendChat({
      message: msg,
      confirmed: true,
      overrideStage: 'debugging',
    });
  };

  const handleSendProbeToAi = () => {
    if (!probeReport || !probeReport.probed_at) return;
    const summaryText = [
      '请根据以下【目标客户机实机环境探测报告】评估当前工程环境就绪度，指出缺失前提条件或路径风险，并在进入「开发规划」前给出需要注意的业务环境约束：',
      `主机: ${probeReport.host?.hostname || ''} | 系统: ${probeReport.host?.os || ''} ${probeReport.host?.os_release || ''} | ISRPA: ${probeReport.isrpa?.root_dir || '未探测到'}`,
      ...(probeReport.summary_checks || []).map(
        (c) => `- [${c.status.toUpperCase()}] ${c.title}: ${c.detail}`
      ),
    ].join('\n');
    onClose();
    void sendChat({
      message: summaryText,
      confirmed: true,
      overrideStage: 'env_probe',
      overrideCanvasScope: 'main',
    });
  };

  return (
    <div className="fixed inset-0 bg-black/65 backdrop-blur-xs flex items-center justify-center z-50 p-4">
      <div
        style={{
          backgroundColor: 'var(--bg-surface)',
          borderColor: 'var(--border-main)',
          color: 'var(--text-primary)',
        }}
        className="w-full max-w-4xl max-h-[90vh] rounded-2xl border shadow-2xl flex flex-col overflow-hidden"
      >
        {/* 弹窗头部 */}
        <div
          style={{ borderColor: 'var(--border-subtle)', backgroundColor: 'var(--bg-panel)' }}
          className="px-5 py-3.5 border-b flex items-center justify-between gap-3 shrink-0"
        >
          <div className="flex items-center gap-2.5 min-w-0">
            <Monitor size={18} className="text-emerald-400 shrink-0" />
            <div className="min-w-0">
              <h3 className="text-sm font-bold truncate">客户机免安装代理 · 环境探测 · 实机试跑与 ReAct 自动修复中心 (M2/M3)</h3>
              <p style={{ color: 'var(--text-muted)' }} className="text-[11px] truncate">
                直接基于艺赛旗自带 ISRPA\Python\pythons.exe 运行 · 支持原生工程直推、无头试跑取证与 AI 自动诊断修复闭环
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg text-gray-400 hover:text-white hover:bg-white/10"
          >
            <X size={16} />
          </button>
        </div>

        {/* 主体滚动区 */}
        <div className="flex-1 overflow-y-auto p-5 space-y-5 text-xs">
          {/* 1. 在线客户机列表 & 一键下载 */}
          <section
            style={{ backgroundColor: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
            className="rounded-xl border p-4 space-y-3"
          >
            <div className="flex items-center justify-between gap-2 flex-wrap">
              <div className="flex items-center gap-2 font-semibold text-xs">
                <span>1. 在线目标客户机 ({clientAgents.length})</span>
                <button
                  type="button"
                  onClick={() => void fetchClientAgents()}
                  style={{ borderColor: 'var(--border-main)', backgroundColor: 'var(--bg-input)' }}
                  className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md border text-[11px] hover:border-blue-500"
                >
                  <RefreshCw size={11} />
                  <span>刷新</span>
                </button>
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setShowCliHelp((v) => !v)}
                  style={{ borderColor: 'var(--border-main)', backgroundColor: 'var(--bg-input)' }}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border text-[11px] hover:border-blue-500"
                >
                  <Terminal size={12} />
                  <span>{showCliHelp ? '收起命令行' : '手动命令行'}</span>
                </button>
                <button
                  type="button"
                  onClick={() => void downloadClientAgentPackage()}
                  className="inline-flex items-center gap-1.5 px-3 py-1 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-[11px] font-medium"
                >
                  <Download size={12} />
                  <span>下载免安装绿色代理包 (.zip)</span>
                </button>
              </div>
            </div>

            {showCliHelp && (
              <div
                style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                className="rounded-lg border p-3 font-mono text-[11px] space-y-2 text-emerald-300 overflow-x-auto"
              >
                <div className="flex items-center justify-between gap-2 flex-wrap">
                  <div className="text-[10.5px] font-sans text-gray-300">
                    客户机无需安装任何软件：解压后建议直接双击 <span className="font-mono text-amber-300">启动客户机代理.bat</span>；若在{' '}
                    <span className="font-semibold text-white">PowerShell</span> 手动启动，请先 <span className="font-mono">cd</span> 到解压目录（或把 <span className="font-mono">.\dcm_client_agent.py</span> 改为完整路径），然后执行：
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      const cmd =
                        '& "D:\\Program Files (x86)\\ISRPA\\Python\\pythons.exe" ".\\dcm_client_agent.py" --server "wss://www.dacsmy.online:8443/api/rpa/ws/client-agent" --token "CbfdDuYFdxAv3KTiezDXzJcY475B9GKNewVcI0cFHKA"';
                      void navigator.clipboard
                        .writeText(cmd)
                        .then(() => showToast('ok', '已复制 PowerShell 启动命令'))
                        .catch(() => showToast('err', '复制失败，请手动选中复制'));
                    }}
                    className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-emerald-600/25 hover:bg-emerald-600/40 border border-emerald-500/40 text-emerald-200 font-sans text-[10.5px] shrink-0"
                  >
                    <Copy size={11} />
                    <span>一键复制命令</span>
                  </button>
                </div>
                <div className="select-all break-all">
                  &amp; &quot;D:\Program Files (x86)\ISRPA\Python\pythons.exe&quot; &quot;.\dcm_client_agent.py&quot; --server &quot;wss://www.dacsmy.online:8443/api/rpa/ws/client-agent&quot; --token &quot;CbfdDuYFdxAv3KTiezDXzJcY475B9GKNewVcI0cFHKA&quot;
                </div>
                <div className="text-[10px] font-sans text-gray-400">
                  注：Windows PowerShell 中执行带双引号的程序路径必须在最前面加调用符 <span className="font-mono text-emerald-300">&amp; </span>；传统 CMD 可去掉 <span className="font-mono">&amp; </span> 直接运行。
                </div>
              </div>
            )}

            {clientAgents.length === 0 ? (
              <div
                style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
                className="rounded-lg border border-dashed p-4 text-center space-y-1.5"
              >
                <div className="text-amber-400 font-medium">当前暂无在线目标客户机代理</div>
                <div style={{ color: 'var(--text-muted)' }} className="text-[11px]">
                  点击右上角「下载免安装绿色代理包 (.zip)」，传至客户机解压后双击「启动客户机代理.bat」即可上线（支持同时连接多台客户机）。
                </div>
              </div>
            ) : (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                {clientAgents.map((ag) => {
                  const isSelected = ag.agent_id === activeAgent?.agent_id;
                  return (
                    <button
                      key={ag.agent_id}
                      type="button"
                      onClick={() => setSelectedAgentId(ag.agent_id)}
                      style={{
                        backgroundColor: isSelected ? 'rgba(16, 185, 129, 0.12)' : 'var(--bg-input)',
                        borderColor: isSelected ? 'rgba(16, 185, 129, 0.55)' : 'var(--border-main)',
                      }}
                      className="text-left rounded-xl border p-3 space-y-1 transition-colors"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-bold text-xs flex items-center gap-1.5 truncate">
                          <span className="w-2 h-2 rounded-full bg-emerald-400 shrink-0" />
                          <span>{ag.hostname || ag.agent_id}</span>
                        </span>
                        {ag.studio_running ? (
                          <span className="px-1.5 py-0.5 rounded bg-amber-500/20 text-amber-300 border border-amber-500/40 text-[10px]">
                            设计器运行中
                          </span>
                        ) : (
                          <span className="px-1.5 py-0.5 rounded bg-emerald-500/15 text-emerald-400 border border-emerald-500/30 text-[10px]">
                            空闲可写回
                          </span>
                        )}
                      </div>
                      <div style={{ color: 'var(--text-muted)' }} className="text-[10px] font-mono truncate">
                        ID: {ag.agent_id} · 用户: {ag.os_user || '-'} · Python {ag.python_version || '3.8'}
                      </div>
                      <div style={{ color: 'var(--text-muted)' }} className="text-[10px] font-mono truncate">
                        ISRPA: {ag.isrpa_dir || '未探测到安装目录'}
                      </div>
                    </button>
                  );
                })}
              </div>
            )}
          </section>

          {/* 2. 目标客户机环境探测 (Env Probe) */}
          <section
            style={{ backgroundColor: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
            className="rounded-xl border p-4 space-y-3"
          >
            <div className="flex items-center justify-between gap-2 flex-wrap">
              <div className="flex items-center gap-2 font-semibold text-xs">
                <Radar size={14} className="text-blue-400" />
                <span>2. 实机环境探测 (Env Probe)</span>
              </div>
              <div className="flex items-center gap-2">
                {hasProbe && (
                  <button
                    type="button"
                    onClick={handleSendProbeToAi}
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-blue-600/20 border border-blue-500/45 text-blue-300 hover:bg-blue-600/30 text-[11px] font-medium"
                  >
                    <Send size={11} />
                    <span>发给 AI 审阅环境报告</span>
                  </button>
                )}
                <button
                  type="button"
                  disabled={!activeAgent || !detail || isProbingEnv}
                  onClick={() => void handleRunProbe()}
                  className="inline-flex items-center gap-1.5 px-3 py-1 rounded-lg bg-blue-600 hover:bg-blue-500 disabled:opacity-45 text-white text-[11px] font-medium"
                >
                  <Radar size={12} />
                  <span>{isProbingEnv ? '正在探测实机环境...' : '立即探测目标机环境'}</span>
                </button>
              </div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              <div>
                <label style={{ color: 'var(--text-muted)' }} className="block text-[11px] mb-1">
                  重点检测业务应用/进程（逗号分隔）
                </label>
                <input
                  value={targetAppsInput}
                  onChange={(e) => setTargetAppsInput(e.target.value)}
                  placeholder="例如: OUTLOOK.EXE, EXCEL.EXE, ADSR"
                  style={{
                    backgroundColor: 'var(--bg-input)',
                    borderColor: 'var(--border-main)',
                    color: 'var(--text-primary)',
                  }}
                  className="w-full rounded-lg border px-2.5 py-1.5 text-xs font-mono focus:outline-none focus:border-blue-500"
                />
              </div>
              <div>
                <label style={{ color: 'var(--text-muted)' }} className="block text-[11px] mb-1">
                  重点检查业务目录/文件（逗号分隔，可选）
                </label>
                <input
                  value={targetPathsInput}
                  onChange={(e) => setTargetPathsInput(e.target.value)}
                  placeholder="例如: D:\RPA_Data\Input, C:\Temp"
                  style={{
                    backgroundColor: 'var(--bg-input)',
                    borderColor: 'var(--border-main)',
                    color: 'var(--text-primary)',
                  }}
                  className="w-full rounded-lg border px-2.5 py-1.5 text-xs font-mono focus:outline-none focus:border-blue-500"
                />
              </div>
            </div>

            <label className="inline-flex items-center gap-2 text-[11px] cursor-pointer select-none">
              <input
                type="checkbox"
                checked={captureScreenshot}
                onChange={(e) => setCaptureScreenshot(e.target.checked)}
                className="rounded"
              />
              <Camera size={12} className="text-blue-400" />
              <span>同时截取客户机当前桌面状态图（便于核对业务系统登录与弹窗界面）</span>
            </label>

            {hasProbe && probeReport && (
              <div className="space-y-3 pt-1">
                <div
                  style={{ color: 'var(--text-muted)' }}
                  className="flex items-center justify-between text-[11px] flex-wrap gap-2"
                >
                  <span>
                    最近探测：{probeReport.probed_at} · 主机 {probeReport.host?.hostname} ({probeReport.host?.os}{' '}
                    {probeReport.host?.os_release}) · 分辨率 {probeReport.host?.screen_width}x
                    {probeReport.host?.screen_height}
                  </span>
                  <span>
                    预装库：{Object.entries(probeReport.isrpa?.packages || {})
                      .filter(([, ok]) => ok)
                      .map(([k]) => k)
                      .slice(0, 8)
                      .join(', ')}
                  </span>
                </div>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
                  {(probeReport.summary_checks || []).map((chk) => {
                    const isOk = chk.status === 'ok';
                    return (
                      <div
                        key={chk.id}
                        style={{
                          backgroundColor: isOk ? 'rgba(16, 185, 129, 0.08)' : 'rgba(245, 158, 11, 0.1)',
                          borderColor: isOk ? 'rgba(16, 185, 129, 0.3)' : 'rgba(245, 158, 11, 0.35)',
                        }}
                        className="rounded-lg border px-3 py-2 space-y-0.5"
                      >
                        <div className="flex items-center gap-1.5 font-semibold text-[11px]">
                          {isOk ? (
                            <CheckCircle2 size={12} className="text-emerald-400 shrink-0" />
                          ) : (
                            <AlertTriangle size={12} className="text-amber-400 shrink-0" />
                          )}
                          <span className="truncate">{chk.title}</span>
                        </div>
                        <div style={{ color: 'var(--text-muted)' }} className="text-[11px] leading-snug">
                          {chk.detail}
                        </div>
                      </div>
                    );
                  })}
                </div>

                {lastProbeScreenshot && (
                  <div className="space-y-1">
                    <div style={{ color: 'var(--text-muted)' }} className="text-[11px] font-medium">
                      客户机实机桌面截图预览：
                    </div>
                    <img
                      src={lastProbeScreenshot}
                      alt="客户机桌面截图"
                      className="rounded-xl border border-gray-700/60 max-h-64 w-auto object-contain shadow-md"
                    />
                  </div>
                )}
              </div>
            )}
          </section>

          {/* 3. 直推原生艺赛旗工程到客户机 */}
          {detail && (
            <section
              style={{ backgroundColor: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
              className="rounded-xl border p-4 space-y-3"
            >
              <div className="flex items-center justify-between gap-2 flex-wrap">
                <div className="flex items-center gap-2 font-semibold text-xs">
                  <FolderSync size={14} className="text-cyan-400" />
                  <span>3. 直推当前项目原生工程到客户机（Project.pro + *.seq + modules）</span>
                </div>
                <button
                  type="button"
                  disabled={!activeAgent || isSyncingToAgent}
                  onClick={() => void handleSyncProject()}
                  className="inline-flex items-center gap-1.5 px-3 py-1 rounded-lg bg-cyan-600 hover:bg-cyan-500 disabled:opacity-45 text-white text-[11px] font-medium"
                >
                  <FolderSync size={12} />
                  <span>{isSyncingToAgent ? '正在直推写入...' : '一键同步工程到客户机'}</span>
                </button>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                <div>
                  <label style={{ color: 'var(--text-muted)' }} className="block text-[11px] mb-1">
                    客户机目标工程目录（写入前自动备份原目录为 *_backup_*.zip）
                  </label>
                  <input
                    value={syncTargetDir}
                    onChange={(e) =>
                      setSyncDirOverride({ projId: detail.project.id, value: e.target.value })
                    }
                    placeholder="例如: D:/RPA/Project/NewBot"
                    style={{
                      backgroundColor: 'var(--bg-input)',
                      borderColor: 'var(--border-main)',
                      color: 'var(--text-primary)',
                    }}
                    className="w-full rounded-lg border px-2.5 py-1.5 text-xs font-mono focus:outline-none focus:border-cyan-500"
                  />
                </div>
                <div>
                  <label style={{ color: 'var(--text-muted)' }} className="block text-[11px] mb-1">
                    项目专属纯英文配置文件名（conf/ 目录下防控制台冲突）
                  </label>
                  <div className="flex items-center gap-1.5">
                    <input
                      value={configFilename}
                      onChange={(e) =>
                        setConfigFilenameOverride({ projId: detail.project.id, value: e.target.value })
                      }
                      placeholder="例如: demo_bot_config.ini"
                      style={{
                        backgroundColor: 'var(--bg-input)',
                        borderColor: 'var(--border-main)',
                        color: 'var(--text-primary)',
                      }}
                      className="flex-1 rounded-lg border px-2.5 py-1.5 text-xs font-mono focus:outline-none focus:border-cyan-500"
                    />
                    <button
                      type="button"
                      onClick={() =>
                        void updateProjectMeta({ config_filename: configFilename.trim() }).then(() =>
                          showToast('ok', '已保存项目配置文件名（将随工程一同同步）')
                        )
                      }
                      style={{ borderColor: 'var(--border-main)', backgroundColor: 'var(--bg-input)' }}
                      className="px-2.5 py-1.5 rounded-lg border text-[11px] hover:border-cyan-500 shrink-0"
                    >
                      保存文件名
                    </button>
                  </div>
                </div>
              </div>

              <div className="flex items-center gap-4 flex-wrap text-[11px]">
                <label className="inline-flex items-center gap-2 cursor-pointer select-none">
                  <input
                    type="checkbox"
                    checked={preserveConfig}
                    onChange={(e) => setPreserveConfig(e.target.checked)}
                    className="rounded"
                  />
                  <span>保留客户机已有 conf/*_config.ini（新版存为 *.ini.latest）</span>
                </label>
                <label className="inline-flex items-center gap-2 cursor-pointer select-none">
                  <input
                    type="checkbox"
                    checked={openStudioAfter}
                    onChange={(e) => setOpenStudioAfter(e.target.checked)}
                    className="rounded"
                  />
                  <Play size={11} className="text-emerald-400" />
                  <span>同步后打开 RPAStudio.exe</span>
                </label>
                <div className="inline-flex items-center gap-1.5">
                  <span style={{ color: 'var(--text-muted)' }}>设计器重载策略：</span>
                  <button
                    type="button"
                    onClick={() => void updateProjectMeta({ studio_reload_mode: 'manual_prompt' })}
                    className={`px-2 py-0.5 rounded border text-[10.5px] ${
                      studioReloadMode === 'manual_prompt'
                        ? 'bg-cyan-600 border-cyan-500 text-white'
                        : 'border-gray-600 opacity-75 hover:opacity-100'
                    }`}
                  >
                    手动关闭提示（默认）
                  </button>
                  <button
                    type="button"
                    onClick={() => void updateProjectMeta({ studio_reload_mode: 'auto_reload' })}
                    className={`px-2 py-0.5 rounded border text-[10.5px] ${
                      studioReloadMode === 'auto_reload'
                        ? 'bg-amber-600 border-amber-500 text-white'
                        : 'border-gray-600 opacity-75 hover:opacity-100'
                    }`}
                  >
                    自动保存关闭并重载
                  </button>
                </div>
              </div>

              {lastSyncError && (
                <div className="rounded-lg border border-rose-500/45 bg-rose-500/12 px-3 py-2 text-[11px] text-rose-300 flex items-center gap-2">
                  <AlertTriangle size={14} className="shrink-0" />
                  <span>
                    {lastSyncError.code === 'STUDIO_RUNNING'
                      ? '检测到客户机 RPAStudio.exe 正在运行：请先在客户机保存当前流程并关闭设计器，再点「一键同步工程到客户机」。'
                      : lastSyncError.message}
                  </span>
                </div>
              )}
            </section>
          )}

          {/* 4. 实机试跑 & AI 自主 ReAct 自动诊断修复闭环 (M3) */}
          {detail && (
            <section
              style={{ backgroundColor: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
              className="rounded-xl border p-4 space-y-3"
            >
              <div className="flex items-center justify-between gap-2 flex-wrap">
                <div className="flex items-center gap-2 font-semibold text-xs">
                  <Bot size={14} className="text-violet-400" />
                  <span>4. 实机试跑 &amp; AI 自主 ReAct 迭代修复闭环 (M3)</span>
                </div>
                <div className="flex items-center gap-2 flex-wrap">
                  <button
                    type="button"
                    disabled={!activeAgent || isRunningOnAgent || isReactLoopRunning}
                    onClick={() => void handleRunOnce()}
                    className="inline-flex items-center gap-1.5 px-3 py-1 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-45 text-white text-[11px] font-medium"
                  >
                    {isRunningOnAgent ? <Loader2 size={12} className="animate-spin" /> : <Play size={12} />}
                    <span>{isRunningOnAgent ? '试跑执行中...' : '单次实机试跑'}</span>
                  </button>
                  {(isRunningOnAgent || isReactLoopRunning || isRunningSitSuite) && (
                    <button
                      type="button"
                      disabled={isStoppingAgentRun}
                      onClick={() => void stopCurrentAgentRun()}
                      className="inline-flex items-center gap-1.5 px-3 py-1 rounded-lg bg-rose-600 hover:bg-rose-500 disabled:opacity-50 text-white text-[11px] font-semibold shadow-sm"
                      title="立即向客户机发送强制停止指令（中断无头进程或设计器运行）"
                    >
                      <Square size={11} />
                      <span>{isStoppingAgentRun ? '正在停止...' : '强制停止'}</span>
                    </button>
                  )}
                  {isReactLoopRunning ? (
                    <button
                      type="button"
                      onClick={() => stopReactAutoFixLoop()}
                      className="inline-flex items-center gap-1.5 px-3 py-1 rounded-lg bg-rose-600 hover:bg-rose-500 text-white text-[11px] font-medium"
                    >
                      <Square size={11} />
                      <span>停止 ReAct 循环</span>
                    </button>
                  ) : (
                    <button
                      type="button"
                      disabled={!activeAgent || isRunningOnAgent || autopilotRunning}
                      onClick={() => void handleStartReactLoop()}
                      className="inline-flex items-center gap-1.5 px-3 py-1 rounded-lg bg-violet-600 hover:bg-violet-500 disabled:opacity-45 text-white text-[11px] font-medium"
                    >
                      <Wrench size={12} />
                      <span>启动 ReAct 自动修复</span>
                    </button>
                  )}
                  {autopilotRunning ? (
                    <button
                      type="button"
                      onClick={() => void stopAutopilotPipeline()}
                      className="inline-flex items-center gap-1.5 px-3 py-1 rounded-lg bg-rose-600 hover:bg-rose-500 text-white text-[11px] font-medium"
                    >
                      <Square size={11} />
                      <span>停止一条龙闭环</span>
                    </button>
                  ) : (
                    <button
                      type="button"
                      disabled={!activeAgent || isRunningOnAgent || isReactLoopRunning}
                      onClick={() =>
                        void startAutopilotPipeline({
                          includeSit: true,
                          maxReactRounds,
                          entryFlow,
                        })
                      }
                      className="inline-flex items-center gap-1.5 px-3 py-1 rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-45 text-white text-[11px] font-medium"
                      title="智能分析当前阶段 → 补齐未完成开发(如有) → 预编译 → 同步本地试跑/ReAct → 对标需求验收 → SIT"
                    >
                      <Rocket size={11} />
                      <span>一条龙自主闭环</span>
                    </button>
                  )}
                  <button
                    type="button"
                    disabled={!activeAgent || isFetchingStudioLog}
                    onClick={() => void handleFetchLatestStudioLog()}
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-sky-600/80 hover:bg-sky-500 disabled:opacity-45 text-white text-[11px] font-medium"
                    title="从客户机 ISRPA/Logs 读取最新一次手动 F5/F6/F7/F8 运行日志并入库"
                  >
                    <FileText size={11} />
                    <span>{isFetchingStudioLog ? '拉取日志中...' : '拉取最新设计器日志'}</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => void fetchRunRecords(detail.project.id)}
                    style={{ borderColor: 'var(--border-main)', backgroundColor: 'var(--bg-input)' }}
                    className="inline-flex items-center gap-1 px-2 py-1 rounded-lg border text-[11px] hover:border-violet-500"
                  >
                    <History size={11} />
                    <span>刷新记录</span>
                  </button>
                </div>
              </div>

              {/* M5 设计器原生运行引擎与热键模式选择 */}
              <div
                style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-subtle)' }}
                className="rounded-lg border px-3 py-2 flex items-center justify-between gap-3 flex-wrap text-[11px]"
              >
                <div className="flex items-center gap-2 flex-wrap">
                  <span style={{ color: 'var(--text-muted)' }} className="font-medium">
                    实机执行引擎：
                  </span>
                  <button
                    type="button"
                    onClick={() => void updateProjectMeta({ run_engine: 'studio' })}
                    className={`px-2 py-0.5 rounded border text-[10.5px] font-medium ${
                      runEngine === 'studio'
                        ? 'bg-emerald-600 border-emerald-500 text-white'
                        : 'border-gray-600 opacity-75 hover:opacity-100'
                    }`}
                  >
                    设计器原生运行（推荐·完整授权上下文）
                  </button>
                  <button
                    type="button"
                    onClick={() => void updateProjectMeta({ run_engine: 'headless' })}
                    className={`px-2 py-0.5 rounded border text-[10.5px] font-medium ${
                      runEngine === 'headless'
                        ? 'bg-blue-600 border-blue-500 text-white'
                        : 'border-gray-600 opacity-75 hover:opacity-100'
                    }`}
                  >
                    pythons 无头直跑（纯脚本级）
                  </button>
                </div>
                {runEngine === 'studio' && (
                  <div className="flex items-center gap-1.5">
                    <span style={{ color: 'var(--text-muted)' }}>设计器热键：</span>
                    <select
                      value={studioRunMode}
                      onChange={(e) => setStudioRunMode(e.target.value as RpaStudioRunMode)}
                      style={{
                        backgroundColor: 'var(--bg-panel)',
                        borderColor: 'var(--border-main)',
                        color: 'var(--text-primary)',
                      }}
                      className="rounded border px-2 py-0.5 text-[11px]"
                    >
                      <option value="auto">自动（Main=F5 / 子流程=F6）</option>
                      <option value="f5">F5 运行 Main 全流程</option>
                      <option value="f6">F6 运行当前激活流程</option>
                      <option value="f7">F7 从当前步骤继续运行</option>
                      <option value="f8">F8 只运行当前选中组件</option>
                    </select>
                  </div>
                )}
              </div>

              {/* 自主程度与运行参数配置 */}
              <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                <div>
                  <label style={{ color: 'var(--text-muted)' }} className="block text-[11px] mb-1">
                    AI 开发自主程度开关
                  </label>
                  <div className="grid grid-cols-2 gap-1.5">
                    <button
                      type="button"
                      onClick={() => void updateProjectMeta({ autonomy_mode: 'segmented' })}
                      style={
                        autonomyMode === 'segmented'
                          ? undefined
                          : { backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }
                      }
                      className={`px-2 py-1.5 rounded-lg text-[11px] font-medium border transition-colors ${
                        autonomyMode === 'segmented'
                          ? 'bg-blue-600 border-blue-500 text-white'
                          : 'hover:border-blue-500'
                      }`}
                    >
                      分段验证 (complex)
                    </button>
                    <button
                      type="button"
                      onClick={() => void updateProjectMeta({ autonomy_mode: 'full_auto' })}
                      style={
                        autonomyMode === 'full_auto'
                          ? undefined
                          : { backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }
                      }
                      className={`px-2 py-1.5 rounded-lg text-[11px] font-medium border transition-colors ${
                        autonomyMode === 'full_auto'
                          ? 'bg-violet-600 border-violet-500 text-white'
                          : 'hover:border-violet-500'
                      }`}
                    >
                      全自动闭环 (simple)
                    </button>
                  </div>
                  <div style={{ color: 'var(--text-subtle)' }} className="text-[10px] mt-1">
                    {autonomyMode === 'full_auto'
                      ? '后台开发完成后自动衔接：预编译 → 同步 → ReAct 修复 → SIT 验收'
                      : '每个子流程开发后暂停，由人工确认或手动触发试跑与修复'}
                  </div>
                </div>

                <div>
                  <label style={{ color: 'var(--text-muted)' }} className="block text-[11px] mb-1">
                    试跑入口流程（支持单子流程分段验证）
                  </label>
                  <select
                    value={entryFlow}
                    onChange={(e) =>
                      setEntryFlowOverride({ projId: detail.project.id, value: e.target.value })
                    }
                    style={{
                      backgroundColor: 'var(--bg-input)',
                      borderColor: 'var(--border-main)',
                      color: 'var(--text-primary)',
                    }}
                    className="w-full rounded-lg border px-2.5 py-1.5 text-xs focus:outline-none focus:border-violet-500"
                  >
                    <option value="Main">Main（完整主干编排）</option>
                    {detail.subflows.map((sf) => (
                      <option key={sf.id} value={sf.name}>
                        {sf.name}（[{sf.layer_code}] 单独试跑）
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label style={{ color: 'var(--text-muted)' }} className="block text-[11px] mb-1">
                    ReAct 最大自愈轮次 (1~5)
                  </label>
                  <div className="flex items-center gap-2">
                    <select
                      value={maxReactRounds}
                      onChange={(e) => setMaxReactRounds(Number(e.target.value) || 3)}
                      style={{
                        backgroundColor: 'var(--bg-input)',
                        borderColor: 'var(--border-main)',
                        color: 'var(--text-primary)',
                      }}
                      className="rounded-lg border px-2.5 py-1.5 text-xs focus:outline-none"
                    >
                      {[1, 2, 3, 4, 5].map((n) => (
                        <option key={n} value={n}>
                          最多 {n} 轮
                        </option>
                      ))}
                    </select>
                    <label className="inline-flex items-center gap-1.5 cursor-pointer select-none text-[11px]">
                      <input
                        type="checkbox"
                        checked={requireDraftMail}
                        onChange={(e) => setRequireDraftMail(e.target.checked)}
                        className="rounded"
                      />
                      <ShieldCheck size={12} className="text-emerald-400 shrink-0" />
                      <span>强制邮件草稿门控</span>
                    </label>
                  </div>
                </div>
              </div>

              {/* 桌面右下角通知与提示音开关 */}
              <div
                style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-subtle)' }}
                className="rounded-lg border px-3 py-2 flex items-center justify-between gap-3 flex-wrap text-[11px]"
              >
                <div className="flex items-center gap-2 flex-wrap">
                  <span style={{ color: 'var(--text-muted)' }} className="font-medium">
                    任务完成提醒：
                  </span>
                  <button
                    type="button"
                    onClick={() => void toggleDesktopNotify()}
                    className={`inline-flex items-center gap-1 px-2.5 py-0.5 rounded border text-[10.5px] font-medium ${
                      desktopNotifyEnabled
                        ? 'bg-amber-600 border-amber-500 text-white'
                        : 'border-gray-600 opacity-80 hover:opacity-100'
                    }`}
                  >
                    {desktopNotifyEnabled ? <Bell size={11} /> : <BellOff size={11} />}
                    <span>电脑右下角通知：{desktopNotifyEnabled ? '已开启' : '已关闭'}</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => toggleNotifySound()}
                    className={`inline-flex items-center gap-1 px-2.5 py-0.5 rounded border text-[10.5px] font-medium ${
                      notifySoundEnabled
                        ? 'bg-sky-600 border-sky-500 text-white'
                        : 'border-gray-600 opacity-80 hover:opacity-100'
                    }`}
                  >
                    {notifySoundEnabled ? <Volume2 size={11} /> : <VolumeX size={11} />}
                    <span>完成提示音：{notifySoundEnabled ? '已开启' : '已关闭'}</span>
                  </button>
                  {desktopNotifyPermission === 'denied' && (
                    <span className="text-[10px] text-rose-400">
                      浏览器已拦截通知权限（请点地址栏左侧图标允许通知）
                    </span>
                  )}
                </div>
                <button
                  type="button"
                  onClick={() => void testDesktopNotify()}
                  style={{ borderColor: 'var(--border-main)', backgroundColor: 'var(--bg-panel)' }}
                  className="px-2 py-0.5 rounded border text-[10.5px] hover:border-sky-500"
                >
                  测试通知
                </button>
              </div>

              {/* 实时 ReAct 事件流 */}
              {reactLoopEvents.length > 0 && (
                <div
                  style={{ backgroundColor: 'var(--bg-surface)', borderColor: 'var(--border-main)' }}
                  className="rounded-lg border p-2.5 space-y-1.5 max-h-48 overflow-y-auto"
                >
                  <div className="text-[11px] font-semibold text-violet-300 flex items-center justify-between gap-2">
                    <span>ReAct 自动修复实时时间轴</span>
                    <div className="flex items-center gap-2">
                      {isReactLoopRunning && (
                        <span className="inline-flex items-center gap-1 text-emerald-400 text-[10px]">
                          <Loader2 size={10} className="animate-spin" />
                          闭环执行中...
                        </span>
                      )}
                      {!isReactLoopRunning && (
                        <button
                          type="button"
                          onClick={() => onClose()}
                          className="inline-flex items-center gap-1 text-[10px] text-sky-400 hover:underline"
                        >
                          <MessageSquare size={10} />
                          <span>查看对话修复记录</span>
                        </button>
                      )}
                    </div>
                  </div>
                  {reactLoopEvents.map((ev, idx) => {
                    const isErrEvt =
                      ev.type === 'react_error' ||
                      ev.type === 'react_blocked' ||
                      (ev.type === 'run_result' && ev.ok === false) ||
                      (ev.type === 'react_done' && ev.status !== 'SUCCESS');
                    const isOkEvt =
                      ev.type === 'patched' ||
                      (ev.type === 'run_result' && ev.ok === true) ||
                      (ev.type === 'react_done' && ev.status === 'SUCCESS');
                    const badgeCls = isOkEvt
                      ? 'bg-emerald-500/20 text-emerald-300'
                      : isErrEvt
                        ? 'bg-rose-500/20 text-rose-300'
                        : ev.type === 'diagnosing'
                          ? 'bg-sky-500/20 text-sky-300'
                          : 'bg-violet-500/20 text-violet-300';
                    return (
                      <div
                        key={`${ev.type}_${ev.round_no || 0}_${idx}`}
                        style={{ borderColor: 'var(--border-subtle)' }}
                        className="border-l-2 pl-2 py-0.5 text-[11px]"
                      >
                        <div className="font-medium flex items-center gap-1.5">
                          <span className={`px-1 py-0.2 rounded font-mono text-[10px] ${badgeCls}`}>
                            {ev.round_no ? `R${ev.round_no}` : 'INIT'} · {ev.type}
                          </span>
                          <span className={`truncate ${isErrEvt ? 'text-rose-300' : isOkEvt ? 'text-emerald-300' : ''}`}>
                            {ev.status_text || ev.message || (ev.type === 'ai_delta' ? 'AI 修复输出：' : '')}
                          </span>
                        </div>
                        {ev.type === 'ai_delta' && ev.content && (
                          <pre className="mt-1 whitespace-pre-wrap text-[10px] font-mono opacity-80 max-h-24 overflow-y-auto">
                            {ev.content.slice(-800)}
                          </pre>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}

              {/* 历史试跑记录选择器与详情 */}
              {runRecords.length > 0 && activeRunRecord && (
                <div
                  style={{ backgroundColor: 'var(--bg-surface)', borderColor: 'var(--border-main)' }}
                  className="rounded-lg border p-3 space-y-2.5"
                >
                  <div className="flex items-center justify-between gap-2 flex-wrap">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span
                        className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                          activeRunRecord.status === 'success'
                            ? 'bg-emerald-500/20 text-emerald-300'
                            : activeRunRecord.status === 'blocked' || activeRunRecord.status === 'cancelled'
                              ? 'bg-amber-500/20 text-amber-300'
                              : 'bg-rose-500/20 text-rose-300'
                        }`}
                      >
                        {activeRunRecord.status.toUpperCase()} · rc={activeRunRecord.returncode}
                      </span>
                      <select
                        value={activeRunRecord.id}
                        onChange={(e) => setSelectedRecordId(e.target.value)}
                        style={{
                          backgroundColor: 'var(--bg-input)',
                          borderColor: 'var(--border-main)',
                          color: 'var(--text-primary)',
                        }}
                        className="rounded border px-2 py-0.5 text-[11px] font-mono"
                      >
                        {runRecords.map((rec) => (
                          <option key={rec.id} value={rec.id}>
                            [{rec.status}] R{rec.round_no} {rec.entry_flow} ({Math.round(rec.duration_ms)}ms) ·{' '}
                            {rec.created_at}
                          </option>
                        ))}
                      </select>
                    </div>
                    <button
                      type="button"
                      onClick={() => handleSendRunErrorToAi(activeRunRecord)}
                      className={`inline-flex items-center gap-1 px-2.5 py-1 rounded text-white text-[11px] font-medium ${
                        activeRunRecord.status !== 'success'
                          ? 'bg-rose-600 hover:bg-rose-500'
                          : 'bg-sky-600 hover:bg-sky-500'
                      }`}
                    >
                      <Bug size={11} />
                      <span>
                        {activeRunRecord.status !== 'success'
                          ? '将本次报错发往对话排错'
                          : '将本次日志发往对话分析'}
                      </span>
                    </button>
                  </div>

                  {activeRunRecord.last_step && (activeRunRecord.last_step.node_id || activeRunRecord.last_step.flow) && (
                    <div
                      style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-subtle)' }}
                      className="rounded border px-2.5 py-1.5 text-[11px] flex items-center gap-2 flex-wrap"
                    >
                      <span className="font-semibold text-cyan-300">最后到达步骤 [DCM_STEP]：</span>
                      <span className="font-mono">
                        {activeRunRecord.last_step.flow || '-'} / {activeRunRecord.last_step.node_id || '-'}
                      </span>
                      {activeRunRecord.last_step.title && (
                        <span style={{ color: 'var(--text-muted)' }}>({activeRunRecord.last_step.title})</span>
                      )}
                    </div>
                  )}

                  {activeRunRecord.traceback && (
                    <div className="space-y-1">
                      <div className="text-[11px] font-semibold text-rose-300">异常堆栈 (Traceback)：</div>
                      <pre className="rounded bg-black/50 border border-rose-500/35 p-2 text-[10.5px] font-mono text-rose-200 whitespace-pre-wrap max-h-40 overflow-y-auto">
                        {activeRunRecord.traceback}
                      </pre>
                    </div>
                  )}

                  {activeRunRecord.main_py_excerpt && (
                    <details className="text-[11px]">
                      <summary className="cursor-pointer font-medium select-none text-cyan-300 hover:opacity-90">
                        查看设计器编译生成的 codes/Main.py 报错上下文
                      </summary>
                      <pre className="mt-1.5 rounded bg-black/50 border border-cyan-500/30 p-2 text-[10.5px] font-mono text-cyan-100 whitespace-pre-wrap max-h-48 overflow-y-auto">
                        {activeRunRecord.main_py_excerpt}
                      </pre>
                    </details>
                  )}

                  {(activeRunRecord.stdout || activeRunRecord.stderr) && (
                    <details className="text-[11px]">
                      <summary className="cursor-pointer font-medium select-none opacity-85 hover:opacity-100">
                        查看 stdout / stderr 执行输出日志
                      </summary>
                      <div className="mt-1.5 space-y-1.5">
                        {activeRunRecord.stdout && (
                          <pre className="rounded bg-black/45 p-2 text-[10px] font-mono whitespace-pre-wrap max-h-40 overflow-y-auto">
                            {activeRunRecord.stdout}
                          </pre>
                        )}
                        {activeRunRecord.stderr && (
                          <pre className="rounded bg-black/45 p-2 text-[10px] font-mono text-amber-200 whitespace-pre-wrap max-h-32 overflow-y-auto">
                            {activeRunRecord.stderr}
                          </pre>
                        )}
                      </div>
                    </details>
                  )}

                  {activeRunRecord.evidence_files && activeRunRecord.evidence_files.length > 0 && (
                    <div className="text-[11px] space-y-1">
                      <div style={{ color: 'var(--text-muted)' }} className="font-medium">
                        本次扫描到工作/证据文件 ({activeRunRecord.evidence_files.length})：
                      </div>
                      <div className="flex flex-wrap gap-1.5">
                        {activeRunRecord.evidence_files.slice(0, 12).map((ef, i) => (
                          <span
                            key={`${ef.path || ef.name}_${i}`}
                            style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-subtle)' }}
                            className="px-2 py-0.5 rounded border font-mono text-[10px]"
                          >
                            {ef.path || ef.name}
                          </span>
                        ))}
                      </div>
                    </div>
                  )}

                  {activeRunRecord.screenshot_b64 && (
                    <div className="space-y-1">
                      <div style={{ color: 'var(--text-muted)' }} className="text-[11px] font-medium">
                        失败现场客户机桌面截图：
                      </div>
                      <img
                        src={`data:image/jpeg;base64,${activeRunRecord.screenshot_b64}`}
                        alt="失败现场桌面截图"
                        className="rounded-xl border border-rose-500/40 max-h-56 w-auto object-contain shadow-md"
                      />
                    </div>
                  )}
                </div>
              )}
            </section>
          )}

          {/* 5. M4 SIT 自动化测试、实机取证与报告自动回填 */}
          {detail && (
            <section
              style={{ backgroundColor: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
              className="rounded-xl border p-4 space-y-3"
            >
              <div className="flex items-center justify-between gap-2 flex-wrap">
                <div className="flex items-center gap-2 font-semibold text-xs">
                  <CheckCircle2 size={14} className="text-sky-400" />
                  <span>5. SIT 自动化测试、实机取证与报告自动回填 (M4)</span>
                </div>
                <div className="flex items-center gap-2 flex-wrap">
                  <button
                    type="button"
                    disabled={!activeAgent || isRunningSitSuite || isRunningOnAgent || isReactLoopRunning}
                    onClick={() => void handleRunSitSuite()}
                    className="inline-flex items-center gap-1.5 px-3 py-1 rounded-lg bg-sky-600 hover:bg-sky-500 disabled:opacity-45 text-white text-[11px] font-medium"
                  >
                    {isRunningSitSuite ? <Loader2 size={12} className="animate-spin" /> : <Play size={12} />}
                    <span>{isRunningSitSuite ? '正在执行 SIT 与取证...' : '一键执行 SIT 测试 & 取证'}</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => void downloadBackfilledSitXlsx()}
                    style={{ borderColor: 'var(--border-main)', backgroundColor: 'var(--bg-input)' }}
                    className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg border text-[11px] font-medium hover:border-sky-500"
                  >
                    <Download size={12} />
                    <span>下载 SIT 报告 (.xlsx)</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => void exportCurrentProjectDeliveryZip()}
                    style={{ borderColor: 'var(--border-main)', backgroundColor: 'var(--bg-input)' }}
                    className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg border text-[11px] font-medium hover:border-emerald-500"
                  >
                    <Download size={12} />
                    <span>导出含证据交付包 (.zip)</span>
                  </button>
                </div>
              </div>

              <div className="flex items-center gap-4 flex-wrap text-[11px]">
                <div className="flex items-center gap-2">
                  <span style={{ color: 'var(--text-muted)' }}>测试范围：</span>
                  <select
                    value={sitScope}
                    onChange={(e) => setSitScope(e.target.value as 'all_subflows' | 'main_only')}
                    style={{
                      backgroundColor: 'var(--bg-input)',
                      borderColor: 'var(--border-main)',
                      color: 'var(--text-primary)',
                    }}
                    className="rounded-lg border px-2 py-1 text-[11px]"
                  >
                    <option value="all_subflows">逐子流程 + Main 全链路 + 安全合规</option>
                    <option value="main_only">仅 Main 全链路 + 安全合规</option>
                  </select>
                </div>
                <label className="inline-flex items-center gap-1.5 cursor-pointer select-none">
                  <input
                    type="checkbox"
                    checked={collectOutlookDrafts}
                    onChange={(e) => setCollectOutlookDrafts(e.target.checked)}
                    className="rounded"
                  />
                  <span>采集 Outlook 草稿箱验证留痕</span>
                </label>
                <label className="inline-flex items-center gap-1.5 cursor-pointer select-none">
                  <input
                    type="checkbox"
                    checked={captureSitFinalShot}
                    onChange={(e) => setCaptureSitFinalShot(e.target.checked)}
                    className="rounded"
                  />
                  <span>保留收尾桌面截图</span>
                </label>
              </div>

              {latestSitExec && (
                <div
                  style={{ backgroundColor: 'var(--bg-surface)', borderColor: 'var(--border-main)' }}
                  className="rounded-lg border p-3 space-y-2.5"
                >
                  <div className="flex items-center justify-between gap-2 flex-wrap">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span
                        className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                          latestSitExec.status === 'passed'
                            ? 'bg-emerald-500/20 text-emerald-300'
                            : latestSitExec.status === 'blocked'
                              ? 'bg-amber-500/20 text-amber-300'
                              : 'bg-rose-500/20 text-rose-300'
                        }`}
                      >
                        SIT {latestSitExec.status.toUpperCase()}
                      </span>
                      <span className="text-[11px] font-medium">
                        Pass {latestSitExec.passed_cases} / Fail {latestSitExec.failed_cases} / Blocked{' '}
                        {latestSitExec.blocked_cases}（共 {latestSitExec.total_cases} 项 · 通过率{' '}
                        {latestSitExec.total_cases > 0
                          ? ((latestSitExec.passed_cases / latestSitExec.total_cases) * 100).toFixed(1)
                          : '0.0'}
                        %）
                      </span>
                    </div>
                    <span style={{ color: 'var(--text-muted)' }} className="text-[10px] font-mono">
                      {latestSitExec.agent_id} · {latestSitExec.created_at}
                    </span>
                  </div>

                  {/* 逐条 SIT 用例实测结果 */}
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-[11px] border-collapse">
                      <thead>
                        <tr style={{ color: 'var(--text-muted)', borderColor: 'var(--border-subtle)' }} className="border-b">
                          <th className="py-1 pr-2">编号</th>
                          <th className="py-1 pr-2">流程 / 规范项</th>
                          <th className="py-1 pr-2">结论</th>
                          <th className="py-1">实测结果说明</th>
                        </tr>
                      </thead>
                      <tbody>
                        {latestSitExec.results.map((r) => (
                          <tr key={r.case_no} style={{ borderColor: 'var(--border-subtle)' }} className="border-b last:border-b-0">
                            <td className="py-1 pr-2 font-mono text-[10px] whitespace-nowrap">{r.case_no}</td>
                            <td className="py-1 pr-2 font-medium whitespace-nowrap">{r.flow_name}</td>
                            <td className="py-1 pr-2 whitespace-nowrap">
                              <span
                                className={`px-1.5 py-0.5 rounded text-[10px] font-bold ${
                                  r.status === 'Pass'
                                    ? 'bg-emerald-500/20 text-emerald-300'
                                    : r.status === 'Blocked'
                                      ? 'bg-amber-500/20 text-amber-300'
                                      : 'bg-rose-500/20 text-rose-300'
                                }`}
                              >
                                {r.status}
                              </span>
                            </td>
                            <td className="py-1 opacity-90">{r.actual_result}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>

                  {/* 实机取证详情（Outlook 草稿 + 文件摘录 + 截图） */}
                  {latestSitExec.evidence && (
                    <div className="space-y-2 pt-1">
                      {latestSitExec.evidence.outlook_drafts_note && (
                        <div style={{ color: 'var(--text-muted)' }} className="text-[11px]">
                          Outlook 草稿验证：{latestSitExec.evidence.outlook_drafts_note}
                        </div>
                      )}
                      {latestSitExec.evidence.outlook_drafts && latestSitExec.evidence.outlook_drafts.length > 0 && (
                        <div className="space-y-1">
                          {latestSitExec.evidence.outlook_drafts.slice(0, 5).map((d, idx) => (
                            <div
                              key={`${d.subject}_${idx}`}
                              style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-subtle)' }}
                              className="rounded border px-2.5 py-1 text-[10.5px]"
                            >
                              <span className="font-semibold text-sky-300">{d.subject || '(无主题)'}</span>
                              <span style={{ color: 'var(--text-muted)' }}> · 收件人: {d.to || '-'}</span>
                              {d.saved_msg_rel_path && (
                                <span className="ml-2 font-mono text-[10px] text-emerald-400">[{d.saved_msg_rel_path}]</span>
                              )}
                            </div>
                          ))}
                        </div>
                      )}
                      {latestSitExec.evidence.items && latestSitExec.evidence.items.length > 0 && (
                        <details className="text-[11px]">
                          <summary className="cursor-pointer font-medium select-none opacity-85 hover:opacity-100">
                            查看采集证据文件 ({latestSitExec.evidence.items.length} 项：截图 / 日志 / CSV / 邮件)
                          </summary>
                          <div className="mt-2 space-y-2">
                            {latestSitExec.evidence.items.map((it, idx) => (
                              <div
                                key={`${it.rel_path}_${idx}`}
                                style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-subtle)' }}
                                className="rounded border p-2 space-y-1"
                              >
                                <div className="flex items-center justify-between text-[10.5px] font-mono">
                                  <span>
                                    [{it.kind}] {it.rel_path}
                                  </span>
                                  <span style={{ color: 'var(--text-muted)' }}>{it.size} B</span>
                                </div>
                                {it.preview_b64 && (
                                  <img
                                    src={`data:${it.mime_type || 'image/jpeg'};base64,${it.preview_b64}`}
                                    alt={it.name}
                                    className="rounded border border-gray-700/60 max-h-44 w-auto object-contain"
                                  />
                                )}
                                {it.excerpt && (
                                  <pre className="rounded bg-black/45 p-1.5 text-[10px] whitespace-pre-wrap max-h-32 overflow-y-auto">
                                    {it.excerpt}
                                  </pre>
                                )}
                              </div>
                            ))}
                          </div>
                        </details>
                      )}
                    </div>
                  )}
                </div>
              )}
            </section>
          )}

          {/* 6. APA Console 控制平台资产创建与上线切换清单 (M5) */}
          {detail && (
            <section
              style={{ backgroundColor: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
              className="rounded-xl border p-4 space-y-3"
            >
              <div className="flex items-center justify-between gap-2 flex-wrap">
                <div className="flex items-center gap-2 font-semibold text-xs">
                  <BookOpen size={14} className="text-amber-400" />
                  <span>
                    6. APA Console 控制台资产与上线切换清单（本地开关：
                    <span className="font-mono text-amber-300">use_console_data = False</span>）
                  </span>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    disabled={isLoadingTodo}
                    onClick={() => void handleLoadConsoleTodo()}
                    className="inline-flex items-center gap-1.5 px-3 py-1 rounded-lg bg-amber-600 hover:bg-amber-500 disabled:opacity-45 text-white text-[11px] font-medium"
                  >
                    <RefreshCw size={11} className={isLoadingTodo ? 'animate-spin' : ''} />
                    <span>{isLoadingTodo ? '生成中...' : '生成/刷新控制台资产清单'}</span>
                  </button>
                  {consoleAssetsTodo?.markdown && (
                    <button
                      type="button"
                      onClick={() => void handleCopyTodoMd()}
                      style={{ borderColor: 'var(--border-main)', backgroundColor: 'var(--bg-input)' }}
                      className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border text-[11px] hover:border-amber-500"
                    >
                      <Copy size={11} />
                      <span>复制上线清单</span>
                    </button>
                  )}
                </div>
              </div>
              <div style={{ color: 'var(--text-muted)' }} className="text-[11px] leading-relaxed">
                开发与 SIT 期间工程默认从本地{' '}
                <span className="font-mono text-cyan-300">conf/{configFilename || '<project>_config.ini'}</span>{' '}
                与本地调试凭据段读取参数，避免被 Console 阻塞；待您在艺赛旗控制平台创建好配置文件及云端凭据后，将设计器全局变量{' '}
                <span className="font-mono text-amber-300">use_console_data</span> 改为{' '}
                <span className="font-mono text-emerald-400">True</span> 即可无缝上线。
              </div>
              {consoleAssetsTodo && consoleAssetsTodo.project_id === detail.project.id && (
                <pre
                  style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-subtle)' }}
                  className="rounded-lg border p-3 text-[11px] font-mono whitespace-pre-wrap max-h-64 overflow-y-auto leading-relaxed"
                >
                  {consoleAssetsTodo.markdown}
                </pre>
              )}
            </section>
          )}
        </div>
      </div>
    </div>
  );
}
