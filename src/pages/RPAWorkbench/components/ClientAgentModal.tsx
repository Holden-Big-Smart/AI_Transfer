// src/pages/RPAWorkbench/components/ClientAgentModal.tsx
import { useEffect, useState } from 'react';
import {
  AlertTriangle,
  Camera,
  CheckCircle2,
  Download,
  FolderSync,
  Monitor,
  Play,
  Radar,
  RefreshCw,
  Send,
  Terminal,
  X,
} from 'lucide-react';
import { useRpaStore } from '../../../store/useRpaStore';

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
    fetchClientAgents,
    setSelectedAgentId,
    runProjectEnvProbe,
    syncCurrentProjectToAgent,
    downloadClientAgentPackage,
    sendChat,
  } = useRpaStore();

  const [targetAppsInput, setTargetAppsInput] = useState('OUTLOOK.EXE, EXCEL.EXE, ADSR');
  const [targetPathsInput, setTargetPathsInput] = useState('');
  const [captureScreenshot, setCaptureScreenshot] = useState(true);
  const [syncDirOverride, setSyncDirOverride] = useState<{ projId: string; value: string } | null>(null);
  const [preserveConfig, setPreserveConfig] = useState(true);
  const [openStudioAfter, setOpenStudioAfter] = useState(false);
  const [showCliHelp, setShowCliHelp] = useState(false);
  const [lastSyncError, setLastSyncError] = useState<{ code?: string; message?: string } | null>(null);

  useEffect(() => {
    if (open) {
      void fetchClientAgents();
    }
  }, [open, fetchClientAgents]);

  if (!open) return null;

  const activeAgent =
    clientAgents.find((a) => a.agent_id === selectedAgentId) || clientAgents[0] || null;
  const probeReport = detail?.project.env_probe_report;
  const hasProbe = Boolean(probeReport && probeReport.probed_at);
  const syncTargetDir =
    syncDirOverride && syncDirOverride.projId === detail?.project.id
      ? syncDirOverride.value
      : detail?.project.pro_dir || '';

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
      openStudioAfter,
    });
    if (res && !res.ok) {
      setLastSyncError({ code: res.code, message: res.message });
    }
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
              <h3 className="text-sm font-bold truncate">客户机免安装绿色代理 & 实机环境探测中心 (M2)</h3>
              <p style={{ color: 'var(--text-muted)' }} className="text-[11px] truncate">
                直接基于艺赛旗自带 ISRPA\Python\pythons.exe 运行 · 零额外软件审批 · 支持实时环境探测与原生工程直推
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
                className="rounded-lg border p-3 font-mono text-[11px] space-y-1 text-emerald-300 overflow-x-auto"
              >
                <div className="text-[10px] text-gray-400">
                  客户机无需安装任何软件，解压下载包双击「启动客户机代理.bat」或直接在客户机执行：
                </div>
                <div>
                  &quot;D:\Program Files (x86)\ISRPA\Python\pythons.exe&quot; dcm_client_agent.py --token
                  &quot;CbfdDuYFdxAv3KTiezDXzJcY475B9GKNewVcI0cFHKA&quot;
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

              <div className="flex items-center gap-5 flex-wrap text-[11px]">
                <label className="inline-flex items-center gap-2 cursor-pointer select-none">
                  <input
                    type="checkbox"
                    checked={preserveConfig}
                    onChange={(e) => setPreserveConfig(e.target.checked)}
                    className="rounded"
                  />
                  <span>保留客户机已有 conf/config.ini（新版配置存为 config.ini.latest）</span>
                </label>
                <label className="inline-flex items-center gap-2 cursor-pointer select-none">
                  <input
                    type="checkbox"
                    checked={openStudioAfter}
                    onChange={(e) => setOpenStudioAfter(e.target.checked)}
                    className="rounded"
                  />
                  <Play size={11} className="text-emerald-400" />
                  <span>同步完成后自动用 RPAStudio.exe 打开工程</span>
                </label>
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
        </div>
      </div>
    </div>
  );
}
