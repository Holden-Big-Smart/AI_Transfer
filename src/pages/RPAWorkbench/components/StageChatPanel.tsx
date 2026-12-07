// src/pages/RPAWorkbench/components/StageChatPanel.tsx
import { useState, useRef, useEffect, type MouseEvent as ReactMouseEvent } from 'react';
import {
  ArrowUp,
  Braces,
  Cpu,
  Gauge,
  Maximize2,
  Minimize2,
  RefreshCw,
  Square,
  Trash2,
  ShieldAlert,
  CheckSquare,
  Square as UncheckedBox,
  ChevronDown,
  ChevronRight,
  Sparkles,
  AlertTriangle,
  Paperclip,
  FileText,
  Image as ImageIcon,
  X,
} from 'lucide-react';
import { useRpaStore } from '../../../store/useRpaStore';
import type { RpaChatAttachmentInput, RpaModelOption, RpaQuotaItem, RpaStage } from '../../../types/rpa';
import MarkdownMessage from './MarkdownMessage';

const STAGE_ITEMS: Array<{ key: RpaStage; label: string; hint: string }> = [
  { key: 'requirements', label: '需求对齐', hint: '梳理业务边界、异常弹窗与 98 层钩子' },
  { key: 'planning', label: '开发规划', hint: '按 5 层骨架拆解子流程与 modules/*.py' },
  { key: 'development', label: '子流程开发', hint: '生成 Flow IR 与 6 要素模块代码' },
  { key: 'debugging', label: '联调排错', hint: '粘贴组件或右键节点切片定位根因' },
  { key: 'delivery', label: '交付', hint: '核对验收状态与参数账本零硬编码' },
];

const MAX_ATTACHMENTS = 5;
const MAX_SINGLE_FILE_BYTES = 8 * 1024 * 1024;
const MAX_TOTAL_BYTES = 12 * 1024 * 1024;

const CHAT_PANEL_WIDTH_KEY = 'rpa_chat_panel_width';
const DEFAULT_PANEL_WIDTH = 400;
const WIDE_PANEL_WIDTH = 640;
const MIN_PANEL_WIDTH = 320;
const MAX_PANEL_WIDTH = 860;

function readInitialPanelWidth(): number {
  try {
    const raw = Number(localStorage.getItem(CHAT_PANEL_WIDTH_KEY) || '');
    if (Number.isFinite(raw) && raw >= MIN_PANEL_WIDTH && raw <= MAX_PANEL_WIDTH) {
      return Math.round(raw);
    }
  } catch {
    // ignore storage errors
  }
  return DEFAULT_PANEL_WIDTH;
}

const FALLBACK_AGY_MODELS: RpaModelOption[] = [
  { id: 'gemini-4-neon-high', label: 'Gemini 4 Neon (High)', family: 'gemini' },
  { id: 'gemini-4-neon-medium', label: 'Gemini 4 Neon (Medium)', family: 'gemini' },
  { id: 'gemini-4-hydrogen-high', label: 'Gemini 4 Hydrogen (High)', family: 'gemini' },
  { id: 'gemini-pro-orchestrator-neon', label: 'Orchestrator (Neon)', family: 'gemini' },
  { id: 'claude-sonnet-5-5-high', label: 'Claude Sonnet 5.5 (High)', family: 'claude' },
  { id: 'claude-opus-5-5-high', label: 'Claude Opus 5.5 (High)', family: 'claude' },
];

function formatResetTime(iso: string): string {
  if (!iso) return '';
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return iso;
  const month = String(dt.getMonth() + 1).padStart(2, '0');
  const day = String(dt.getDate()).padStart(2, '0');
  const hh = String(dt.getHours()).padStart(2, '0');
  const mm = String(dt.getMinutes()).padStart(2, '0');
  return `${month}-${day} ${hh}:${mm}`;
}

function getQuotaTone(pct: number): { dot: string; text: string } {
  if (pct >= 50) return { dot: 'bg-emerald-400', text: 'text-emerald-400' };
  if (pct >= 20) return { dot: 'bg-amber-400', text: 'text-amber-400' };
  return { dot: 'bg-rose-400', text: 'text-rose-400' };
}

function formatFileSize(bytes: number): string {
  if (!bytes || bytes <= 0) return '0 B';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

async function fileToBase64(file: Blob): Promise<string> {
  const buf = await file.arrayBuffer();
  const bytes = new Uint8Array(buf);
  let binary = '';
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode.apply(null, Array.from(bytes.subarray(i, i + chunk)));
  }
  return btoa(binary);
}

function isImageFile(name: string, mimeType: string): boolean {
  if (mimeType.toLowerCase().startsWith('image/')) return true;
  return /\.(png|jpe?g|webp|gif|bmp)$/i.test(name);
}

export default function StageChatPanel() {
  const {
    detail,
    activeCanvasMode,
    activeSubflowId,
    bridgeStatus,
    engineMode,
    selectedModel,
    isStreaming,
    streamingStatusText,
    streamingAssistantText,
    streamingUserMsg,
    pendingConfirm,
    sendChat,
    dismissPendingConfirm,
    cancelStreamingChat,
    clearChatHistory,
    updateProjectMeta,
    setSelectedModel,
    fetchBridgeStatus,
    showToast,
  } = useRpaStore();

  const [inputText, setInputText] = useState('');
  const [attachments, setAttachments] = useState<RpaChatAttachmentInput[]>([]);
  const [isDragging, setIsDragging] = useState(false);
  const [useFlowIrSchema, setUseFlowIrSchema] = useState(false);
  const [ledgerExpanded, setLedgerExpanded] = useState(true);
  const [panelWidth, setPanelWidth] = useState<number>(readInitialPanelWidth);
  const [isResizing, setIsResizing] = useState(false);
  const bottomRef = useRef<HTMLDivElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  const project = detail?.project;
  const activeSubflow = detail?.subflows.find((s) => s.id === activeSubflowId);
  const currentStage: RpaStage = project?.stage || 'requirements';
  const messages = detail?.messages || [];
  const checklist = project?.requirements_ledger?.checklist || [];

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages.length, streamingAssistantText, isStreaming]);

  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = 'auto';
    const nextHeight = Math.min(Math.max(el.scrollHeight, 54), 156);
    el.style.height = `${nextHeight}px`;
  }, [inputText]);

  const appendFiles = async (rawFiles: File[]) => {
    if (rawFiles.length === 0) return;
    const currentTotal = attachments.reduce((sum, a) => sum + a.size, 0);
    let runningTotal = currentTotal;
    const nextList: RpaChatAttachmentInput[] = [...attachments];

    for (const f of rawFiles) {
      if (nextList.length >= MAX_ATTACHMENTS) {
        showToast('err', `单次最多附带 ${MAX_ATTACHMENTS} 个文件/图片`);
        break;
      }
      if (f.size > MAX_SINGLE_FILE_BYTES) {
        showToast('err', `「${f.name}」超过单文件 8MB 限制`);
        continue;
      }
      if (runningTotal + f.size > MAX_TOTAL_BYTES) {
        showToast('err', '所有附件总大小超过 12MB 限制');
        continue;
      }

      const b64 = await fileToBase64(f);
      const imgFlag = isImageFile(f.name, f.type);
      const previewUrl = imgFlag ? URL.createObjectURL(f) : undefined;
      runningTotal += f.size;
      nextList.push({
        name: f.name,
        mime_type: f.type || 'application/octet-stream',
        content_base64: b64,
        size: f.size,
        is_image: imgFlag,
        preview_url: previewUrl,
      });
    }
    setAttachments(nextList);
  };

  const handleRemoveAttachment = (idx: number) => {
    setAttachments((prev) => {
      const target = prev[idx];
      if (target?.preview_url) {
        URL.revokeObjectURL(target.preview_url);
      }
      return prev.filter((_, i) => i !== idx);
    });
  };

  const clearPendingAttachments = (revokeUrls: boolean) => {
    setAttachments((prev) => {
      if (revokeUrls) {
        for (const item of prev) {
          if (item.preview_url) URL.revokeObjectURL(item.preview_url);
        }
      }
      return [];
    });
  };

  const handlePickFiles = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const picked = Array.from(e.target.files || []);
    e.target.value = '';
    await appendFiles(picked);
  };

  const handlePaste = async (e: React.ClipboardEvent<HTMLTextAreaElement>) => {
    const items = Array.from(e.clipboardData?.items || []);
    const pastedFiles: File[] = [];
    for (const item of items) {
      if (item.kind === 'file') {
        const blob = item.getAsFile();
        if (blob) {
          if (blob.type.startsWith('image/') && (!blob.name || blob.name === 'image.png')) {
            const now = new Date();
            const pad = (n: number) => String(n).padStart(2, '0');
            const stamp = `${pad(now.getHours())}${pad(now.getMinutes())}${pad(now.getSeconds())}`;
            const ext = blob.type.split('/')[1]?.split('+')[0] || 'png';
            pastedFiles.push(new File([blob], `screenshot_${stamp}.${ext}`, { type: blob.type }));
          } else {
            pastedFiles.push(blob);
          }
        }
      }
    }
    if (pastedFiles.length > 0) {
      e.preventDefault();
      await appendFiles(pastedFiles);
    }
  };

  const handleDrop = async (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setIsDragging(false);
    const dropped = Array.from(e.dataTransfer?.files || []);
    await appendFiles(dropped);
  };

  const handleSend = async () => {
    const trimmed = inputText.trim();
    if ((!trimmed && attachments.length === 0) || isStreaming) return;
    const sendingAttachments = [...attachments];
    setInputText('');
    clearPendingAttachments(false);
    const sent = await sendChat({
      message: trimmed,
      attachments: sendingAttachments,
      confirmed: false,
      useFlowIrSchema,
    });
    if (sent) {
      for (const att of sendingAttachments) {
        if (att.preview_url) URL.revokeObjectURL(att.preview_url);
      }
    }
  };

  const handleConfirmSend = async () => {
    if (!pendingConfirm || isStreaming) return;
    const saved = pendingConfirm;
    dismissPendingConfirm();
    await sendChat({
      message: saved.message,
      attachments: saved.attachments,
      confirmed: true,
      useFlowIrSchema: saved.useFlowIrSchema,
    });
    for (const att of saved.attachments) {
      if (att.preview_url) URL.revokeObjectURL(att.preview_url);
    }
  };

  const handleToggleChecklistItem = async (itemId: string) => {
    if (!project) return;
    const nextList = checklist.map((item) =>
      item.id === itemId ? { ...item, checked: !item.checked } : item
    );
    await updateProjectMeta({
      requirements_ledger: {
        ...project.requirements_ledger,
        checklist: nextList,
      },
    });
  };

  const bridgeOnline = Boolean(bridgeStatus?.online);
  const availableModels =
    bridgeStatus?.available_models && bridgeStatus.available_models.length > 0
      ? bridgeStatus.available_models
      : FALLBACK_AGY_MODELS;
  const geminiModels = availableModels.filter(
    (m) => m.family === 'gemini' || m.id.toLowerCase().includes('gemini') || m.id.toLowerCase().includes('orchestrator')
  );
  const claudeModels = availableModels.filter(
    (m) => m.family === 'claude' || m.id.toLowerCase().includes('claude')
  );
  const otherAgyModels = availableModels.filter(
    (m) => !geminiModels.includes(m) && !claudeModels.includes(m)
  );

  const isSelectedClaude = selectedModel.toLowerCase().includes('claude');
  const activeQuotaFamily = isSelectedClaude ? 'claude' : 'gemini';
  const allQuotas: RpaQuotaItem[] = bridgeStatus?.quota || [];
  const visibleQuotas = allQuotas.filter((q) => q.family === activeQuotaFamily);
  const fiveHourQuota = visibleQuotas.find((q) => q.window_key === 'five_hour');
  const weeklyQuota = visibleQuotas.find((q) => q.window_key === 'weekly');
  const quotaTooltip = visibleQuotas
    .map((q) => {
      const resetTxt = q.reset_at ? `（重置: ${formatResetTime(q.reset_at)}）` : '';
      return `${q.window_label}: 剩余 ${q.remaining_pct}%${resetTxt}`;
    })
    .join('\n');

  const persistPanelWidth = (w: number) => {
    try {
      localStorage.setItem(CHAT_PANEL_WIDTH_KEY, String(Math.round(w)));
    } catch {
      // ignore storage errors
    }
  };

  const handleToggleWide = () => {
    const dynamicMax = Math.min(MAX_PANEL_WIDTH, Math.max(480, window.innerWidth - 420));
    const targetWide = Math.min(WIDE_PANEL_WIDTH, dynamicMax);
    const nextWidth = panelWidth >= targetWide - 30 ? DEFAULT_PANEL_WIDTH : targetWide;
    setPanelWidth(nextWidth);
    persistPanelWidth(nextWidth);
  };

  const handleResizeMouseDown = (e: ReactMouseEvent<HTMLDivElement>) => {
    e.preventDefault();
    const startX = e.clientX;
    const startW = panelWidth;
    const dynamicMax = Math.min(MAX_PANEL_WIDTH, Math.max(480, window.innerWidth - 420));
    let latestWidth = startW;

    setIsResizing(true);
    document.body.style.cursor = 'col-resize';
    document.body.style.userSelect = 'none';

    const onMouseMove = (moveEvt: MouseEvent) => {
      const delta = moveEvt.clientX - startX;
      const clamped = Math.round(Math.max(MIN_PANEL_WIDTH, Math.min(dynamicMax, startW + delta)));
      latestWidth = clamped;
      setPanelWidth(clamped);
    };

    const onMouseUp = () => {
      window.removeEventListener('mousemove', onMouseMove);
      window.removeEventListener('mouseup', onMouseUp);
      document.body.style.cursor = '';
      document.body.style.userSelect = '';
      setIsResizing(false);
      persistPanelWidth(latestWidth);
    };

    window.addEventListener('mousemove', onMouseMove);
    window.addEventListener('mouseup', onMouseUp);
  };

  const isWide = panelWidth >= 520;

  return (
    <aside
      style={{
        width: `${panelWidth}px`,
        backgroundColor: 'var(--bg-panel)',
        borderColor: 'var(--border-subtle)',
      }}
      className="relative border-r flex flex-col shrink-0 h-full overflow-hidden"
    >
      {/* 5 阶段状态条 */}
      <div style={{ borderColor: 'var(--border-subtle)' }} className="p-3 border-b space-y-2">
        <div className="flex items-center justify-between text-[11px] gap-2">
          <span style={{ color: 'var(--text-muted)' }} className="font-semibold shrink-0">
            工程开发阶段
          </span>
          <div className="flex items-center gap-1.5 min-w-0">
            {project?.agy_conversation_id && (
              <span
                style={{
                  backgroundColor: 'var(--bg-input)',
                  borderColor: 'var(--border-subtle)',
                  color: 'var(--text-subtle)',
                }}
                className="font-mono text-[10px] px-1.5 py-0.5 rounded border truncate max-w-[96px]"
                title={`agy 会话续接 ID: ${project.agy_conversation_id}`}
              >
                conv:{project.agy_conversation_id.slice(0, 8)}
              </span>
            )}
            <button
              type="button"
              onClick={handleToggleWide}
              style={{ color: 'var(--text-muted)' }}
              className="p-1 rounded hover:bg-blue-500/12 hover:text-blue-400 shrink-0 transition-colors"
              title={isWide ? '恢复标准宽度 (400px)' : '加宽对话区以完整查看表格 (640px)'}
            >
              {isWide ? <Minimize2 size={12} /> : <Maximize2 size={12} />}
            </button>
            <button
              type="button"
              onClick={() => {
                if (window.confirm('确认清空当前项目对话历史并开启新的 agy 会话？')) {
                  void clearChatHistory();
                }
              }}
              disabled={isStreaming || messages.length === 0}
              style={{ color: 'var(--text-muted)' }}
              className="inline-flex items-center gap-1 text-[11px] hover:text-rose-400 disabled:opacity-40 shrink-0 transition-colors"
              title="清空对话并重置 agy_conversation_id"
            >
              <Trash2 size={12} />
              <span>清空会话</span>
            </button>
          </div>
        </div>

        <div className="grid grid-cols-5 gap-1">
          {STAGE_ITEMS.map((item) => {
            const active = currentStage === item.key;
            return (
              <button
                key={item.key}
                type="button"
                onClick={() => void updateProjectMeta({ stage: item.key })}
                title={item.hint}
                style={
                  active
                    ? undefined
                    : { backgroundColor: 'var(--bg-input)', color: 'var(--text-muted)' }
                }
                className={`py-1.5 px-1 rounded-lg text-[11px] font-medium text-center transition-colors truncate ${
                  active
                    ? 'bg-blue-600 text-white shadow-sm'
                    : 'hover:opacity-90 border border-transparent'
                }`}
              >
                {item.label}
              </button>
            );
          })}
        </div>

        {/* AI 上下文作用域指示条（Main 架构 vs 分段子流程开发） */}
        {project && (
          <div
            style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-subtle)' }}
            className="rounded-lg border px-2.5 py-1 flex items-center justify-between gap-2 text-[10px]"
          >
            <span style={{ color: 'var(--text-muted)' }} className="shrink-0">
              AI 作用域
            </span>
            {activeCanvasMode === 'main' ? (
              <span className="text-blue-400 font-medium truncate">
                Main 主画布（规划子流程拆解与上下游传参）
              </span>
            ) : (
              <span className="text-emerald-400 font-medium truncate">
                分段开发 · {activeSubflow?.name || activeSubflowId}
              </span>
            )}
          </div>
        )}

        {/* 需求预审检查清单（需求对齐阶段默认展开） */}
        {currentStage === 'requirements' && checklist.length > 0 && (
          <div
            style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
            className="rounded-xl border overflow-hidden"
          >
            <button
              type="button"
              onClick={() => setLedgerExpanded((v) => !v)}
              className="w-full px-2.5 py-1.5 flex items-center justify-between text-[11px] font-semibold text-amber-400"
            >
              <span>企业级需求预审清单（{checklist.filter((c) => c.checked).length}/{checklist.length}）</span>
              {ledgerExpanded ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
            </button>
            {ledgerExpanded && (
              <div className="px-2.5 pb-2 space-y-1.5 max-h-40 overflow-y-auto">
                {checklist.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => void handleToggleChecklistItem(item.id)}
                    className="w-full text-left flex items-start gap-1.5 text-[11px] hover:opacity-90"
                  >
                    {item.checked ? (
                      <CheckSquare size={13} className="text-emerald-400 shrink-0 mt-0.5" />
                    ) : (
                      <UncheckedBox size={13} className="text-gray-500 shrink-0 mt-0.5" />
                    )}
                    <span style={{ color: item.checked ? 'var(--text-secondary)' : 'var(--text-muted)' }}>
                      {item.title}
                    </span>
                  </button>
                ))}
              </div>
            )}
          </div>
        )}
      </div>

      {/* 对话消息流 */}
      <div className="flex-1 overflow-y-auto p-3 space-y-3">
        {messages.length === 0 && !isStreaming && (
          <div
            style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-subtle)', color: 'var(--text-muted)' }}
            className="rounded-xl border p-3.5 text-xs space-y-2 leading-relaxed"
          >
            <div className="flex items-center gap-1.5 font-semibold text-blue-400">
              <Sparkles size={14} />
              <span>RPA 工程助手已就绪</span>
            </div>
            <p>
              当前阶段：<strong className="text-blue-400">{STAGE_ITEMS.find((s) => s.key === currentStage)?.label}</strong>
              —— {STAGE_ITEMS.find((s) => s.key === currentStage)?.hint}
            </p>
            <p className="text-[11px] opacity-85">
              支持直接 <strong>Ctrl+V 粘贴截图</strong> 或点击左下角回形针上传 <strong>.docx / .xlsx / .pdf / .md</strong> 需求手册。
            </p>
          </div>
        )}

        {messages.map((msg) => (
          <div
            key={msg.id}
            className={`flex flex-col min-w-0 ${msg.role === 'user' ? 'items-end' : 'items-start'}`}
          >
            <div
              style={
                msg.role === 'user'
                  ? undefined
                  : {
                      backgroundColor: 'var(--bg-surface)',
                      borderColor: 'var(--border-main)',
                      color: 'var(--text-primary)',
                    }
              }
              className={`rounded-2xl px-3.5 py-2.5 text-xs leading-relaxed break-words min-w-0 ${
                msg.role === 'user'
                  ? 'max-w-[90%] bg-blue-600 text-white shadow-xs whitespace-pre-wrap'
                  : 'w-full max-w-[98%] border shadow-xs overflow-hidden'
              }`}
            >
              {msg.meta?.attachments && msg.meta.attachments.length > 0 && (
                <div className="flex flex-wrap gap-1.5 mb-1.5">
                  {msg.meta.attachments.map((att, idx) => (
                    <span
                      key={`${att.name}_${idx}`}
                      className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-md border text-[10px] ${
                        msg.role === 'user'
                          ? 'bg-white/15 border-white/25 text-white'
                          : 'bg-blue-500/10 border-blue-500/30 text-blue-400'
                      }`}
                    >
                      {att.is_image ? <ImageIcon size={10} /> : <FileText size={10} />}
                      <span className="truncate max-w-[140px]">{att.name}</span>
                    </span>
                  ))}
                </div>
              )}

              {msg.role === 'assistant' ? (
                <MarkdownMessage content={msg.content} />
              ) : (
                msg.content
              )}

              {(msg.meta?.applied_summary || msg.meta?.model || (msg.meta?.kb_matches && msg.meta.kb_matches.length > 0)) && (
                <div
                  style={{ borderColor: 'var(--border-subtle)', color: 'var(--text-muted)' }}
                  className="mt-2 pt-1.5 border-t space-y-1 text-[10px]"
                >
                  {msg.meta?.kb_matches && msg.meta.kb_matches.length > 0 && (
                    <div className="flex items-center gap-1 flex-wrap">
                      <span className="text-indigo-400">知识库注入:</span>
                      {msg.meta.kb_matches.map((km) => (
                        <span
                          key={km.id}
                          className="px-1.5 py-0.5 rounded bg-indigo-500/15 border border-indigo-500/30 text-indigo-300 font-mono"
                          title={km.match_reason || km.name}
                        >
                          [{km.layer}] {km.name} v{km.current_version}
                        </span>
                      ))}
                    </div>
                  )}
                  {(msg.meta?.applied_summary || msg.meta?.model) && (
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-emerald-400 truncate">
                        {msg.meta?.applied_summary
                          ? `已同步至画布${
                              msg.meta.applied_summary.modules && msg.meta.applied_summary.modules.length > 0
                                ? ` · ${msg.meta.applied_summary.modules.join(', ')}`
                                : ''
                            }`
                          : ''}
                      </span>
                      {msg.meta?.model && (
                        <span className="font-mono opacity-80 shrink-0 truncate max-w-[140px]">
                          {msg.meta.model}
                        </span>
                      )}
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>
        ))}

        {/* 流式临时气泡 */}
        {isStreaming && streamingUserMsg && (
          <div className="flex flex-col items-end">
            <div className="max-w-[94%] rounded-2xl px-3.5 py-2.5 text-xs leading-relaxed whitespace-pre-wrap bg-blue-600 text-white shadow-xs">
              {streamingUserMsg.meta?.attachments && streamingUserMsg.meta.attachments.length > 0 && (
                <div className="flex flex-wrap gap-1.5 mb-1.5">
                  {streamingUserMsg.meta.attachments.map((att, idx) => (
                    <span
                      key={`${att.name}_${idx}`}
                      className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-white/15 border border-white/25 text-[10px] text-white"
                    >
                      {att.is_image ? <ImageIcon size={10} /> : <FileText size={10} />}
                      <span className="truncate max-w-[140px]">{att.name}</span>
                    </span>
                  ))}
                </div>
              )}
              {streamingUserMsg.content}
            </div>
          </div>
        )}

        {isStreaming && (
          <div className="flex flex-col items-start min-w-0">
            <div
              style={{
                backgroundColor: 'var(--bg-surface)',
                borderColor: 'var(--border-main)',
                color: 'var(--text-primary)',
              }}
              className="w-full max-w-[98%] min-w-0 overflow-hidden rounded-2xl px-3.5 py-2.5 text-xs leading-relaxed border shadow-xs space-y-2"
            >
              {streamingStatusText && (
                <div className="text-[11px] text-blue-400 font-medium flex items-center gap-1.5">
                  <span className="w-2 h-2 rounded-full bg-blue-400 animate-pulse shrink-0" />
                  <span>{streamingStatusText}</span>
                </div>
              )}
              {streamingAssistantText && <MarkdownMessage content={streamingAssistantText} />}
            </div>
          </div>
        )}
        <div ref={bottomRef} />
      </div>

      {/* 底部一体化输入卡片（支持拖拽、Ctrl+V 粘贴截图、附件、模型切换与实时额度） */}
      <div
        onDragOver={(e) => {
          e.preventDefault();
          if (!isDragging) setIsDragging(true);
        }}
        onDragLeave={() => setIsDragging(false)}
        onDrop={(e) => void handleDrop(e)}
        style={{ borderColor: isDragging ? '#3b82f6' : 'var(--border-subtle)' }}
        className={`p-2.5 border-t space-y-1.5 transition-colors ${isDragging ? 'bg-blue-500/10' : ''}`}
      >
        {/* Gemini / Claude 实时额度状态条（仅在线且探得额度时显示） */}
        {bridgeOnline && engineMode !== 'fallback' && visibleQuotas.length > 0 && (
          <div
            style={{
              backgroundColor: 'var(--bg-surface-alt)',
              borderColor: 'var(--border-subtle)',
              color: 'var(--text-muted)',
            }}
            className="px-2.5 py-1 rounded-xl border flex items-center justify-between gap-2 text-[10px]"
            title={quotaTooltip}
          >
            <div className="flex items-center gap-1.5 min-w-0">
              <Gauge size={11} className="text-blue-400 shrink-0" />
              <span className="font-medium truncate">
                {activeQuotaFamily === 'claude' ? 'Claude 额度' : 'Gemini 额度'}
              </span>
            </div>
            <div className="flex items-center gap-2 shrink-0">
              {fiveHourQuota && (
                <span className="inline-flex items-center gap-1 font-mono">
                  <span
                    className={`w-1.5 h-1.5 rounded-full ${getQuotaTone(fiveHourQuota.remaining_pct).dot}`}
                  />
                  <span>5h</span>
                  <strong className={getQuotaTone(fiveHourQuota.remaining_pct).text}>
                    {fiveHourQuota.remaining_pct}%
                  </strong>
                </span>
              )}
              {weeklyQuota && (
                <span className="inline-flex items-center gap-1 font-mono">
                  <span
                    className={`w-1.5 h-1.5 rounded-full ${getQuotaTone(weeklyQuota.remaining_pct).dot}`}
                  />
                  <span>周</span>
                  <strong className={getQuotaTone(weeklyQuota.remaining_pct).text}>
                    {weeklyQuota.remaining_pct}%
                  </strong>
                </span>
              )}
              <button
                type="button"
                onClick={() => void fetchBridgeStatus(true)}
                className="p-0.5 rounded hover:text-blue-400 transition-colors"
                title="刷新模型列表与剩余额度"
              >
                <RefreshCw size={10} />
              </button>
            </div>
          </div>
        )}

        <input
          ref={fileInputRef}
          type="file"
          multiple
          accept="image/*,.docx,.xlsx,.pdf,.md,.txt,.csv,.json,.py,.ini,.cfg,.log,.yaml,.yml,.xml"
          onChange={(e) => void handlePickFiles(e)}
          className="hidden"
        />

        {/* 现代化一体化输入卡片 */}
        <div
          style={{
            backgroundColor: 'var(--bg-input)',
            borderColor: isDragging ? '#3b82f6' : 'var(--border-main)',
          }}
          className="rounded-2xl border transition-all focus-within:border-blue-500/75 focus-within:ring-2 focus-within:ring-blue-500/15 overflow-hidden"
        >
          {/* 卡片顶部：待发送附件预览条 */}
          {attachments.length > 0 && (
            <div
              style={{ borderColor: 'var(--border-subtle)' }}
              className="px-2.5 pt-2 pb-1.5 border-b flex flex-wrap gap-1.5 max-h-24 overflow-y-auto"
            >
              {attachments.map((att, idx) => (
                <div
                  key={`${att.name}_${idx}`}
                  style={{
                    backgroundColor: 'var(--bg-surface)',
                    borderColor: 'var(--border-main)',
                    color: 'var(--text-primary)',
                  }}
                  className="rounded-lg border pl-1.5 pr-1 py-1 flex items-center gap-1.5 text-[11px] max-w-[170px]"
                >
                  {att.is_image && att.preview_url ? (
                    <img
                      src={att.preview_url}
                      alt={att.name}
                      className="w-6 h-6 rounded object-cover shrink-0"
                    />
                  ) : (
                    <FileText size={13} className="text-blue-400 shrink-0" />
                  )}
                  <div className="min-w-0">
                    <div className="truncate font-medium leading-tight">{att.name}</div>
                    <div style={{ color: 'var(--text-muted)' }} className="text-[9px] leading-tight">
                      {formatFileSize(att.size)}
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => handleRemoveAttachment(idx)}
                    className="p-0.5 rounded text-gray-400 hover:text-rose-400 shrink-0"
                    title="移除附件"
                  >
                    <X size={11} />
                  </button>
                </div>
              ))}
            </div>
          )}

          {/* 卡片中部：全宽自适应文本域 */}
          <textarea
            ref={textareaRef}
            value={inputText}
            onChange={(e) => setInputText(e.target.value)}
            onPaste={(e) => void handlePaste(e)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault();
                void handleSend();
              }
            }}
            rows={2}
            disabled={!project || isStreaming}
            placeholder="输入流程需求、粘贴截图 (Ctrl+V) 或拖拽文档..."
            style={{ color: 'var(--text-primary)' }}
            className="w-full bg-transparent px-3 pt-2.5 pb-1.5 text-xs leading-relaxed focus:outline-none resize-none placeholder:opacity-60"
          />

          {/* 卡片底部操作栏：左侧 [附件] [Flow IR 开关] [模型下拉] · 右侧 [发送/停止] */}
          <div
            style={{ borderColor: 'var(--border-subtle)' }}
            className="px-2 pb-2 pt-1.5 border-t flex items-center justify-between gap-1.5"
          >
            <div className="flex items-center gap-1 min-w-0 flex-1">
              <button
                type="button"
                onClick={() => fileInputRef.current?.click()}
                disabled={!project || isStreaming}
                style={{ color: 'var(--text-secondary)' }}
                className="w-7 h-7 rounded-lg hover:bg-blue-500/12 hover:text-blue-400 disabled:opacity-40 flex items-center justify-center shrink-0 transition-colors"
                title="上传截图或需求文档 (.docx / .xlsx / .pdf / .md / .txt)"
              >
                <Paperclip size={14} />
              </button>

              <button
                type="button"
                onClick={() => setUseFlowIrSchema((v) => !v)}
                disabled={!project || isStreaming}
                style={
                  useFlowIrSchema
                    ? undefined
                    : {
                        backgroundColor: 'var(--bg-surface)',
                        borderColor: 'var(--border-subtle)',
                        color: 'var(--text-muted)',
                      }
                }
                className={`h-7 px-2 rounded-lg border text-[11px] font-medium inline-flex items-center gap-1 shrink-0 transition-colors ${
                  useFlowIrSchema
                    ? 'bg-blue-600/20 border-blue-500/50 text-blue-400'
                    : 'hover:border-blue-500/40'
                }`}
                title="强制 AI 返回结构化 Flow IR Schema 并自动同步至画布"
              >
                <Braces size={12} />
                <span>IR</span>
              </button>

              <div
                style={{
                  backgroundColor: 'var(--bg-surface)',
                  borderColor: 'var(--border-subtle)',
                  color: 'var(--text-secondary)',
                }}
                className="h-7 rounded-lg border px-1.5 flex items-center gap-1 min-w-0 flex-1 max-w-[260px]"
                title="选择推理模型（agy CLI 将携带 --model 参数执行）"
              >
                <Cpu size={11} className="text-blue-400 shrink-0" />
                <select
                  value={selectedModel}
                  onChange={(e) => setSelectedModel(e.target.value)}
                  disabled={!project || isStreaming}
                  style={{ color: 'var(--text-primary)' }}
                  className="w-full bg-transparent text-[11px] focus:outline-none truncate cursor-pointer"
                >
                  <option value="" style={{ backgroundColor: 'var(--bg-surface)' }}>
                    默认模型 (agy 自动)
                  </option>
                  {geminiModels.length > 0 && (
                    <optgroup label="Gemini" style={{ backgroundColor: 'var(--bg-surface)' }}>
                      {geminiModels.map((m) => (
                        <option key={m.id} value={m.id} style={{ backgroundColor: 'var(--bg-surface)' }}>
                          {m.label}
                        </option>
                      ))}
                    </optgroup>
                  )}
                  {claudeModels.length > 0 && (
                    <optgroup label="Claude" style={{ backgroundColor: 'var(--bg-surface)' }}>
                      {claudeModels.map((m) => (
                        <option key={m.id} value={m.id} style={{ backgroundColor: 'var(--bg-surface)' }}>
                          {m.label}
                        </option>
                      ))}
                    </optgroup>
                  )}
                  {otherAgyModels.length > 0 && (
                    <optgroup label="其他 agy 模型" style={{ backgroundColor: 'var(--bg-surface)' }}>
                      {otherAgyModels.map((m) => (
                        <option key={m.id} value={m.id} style={{ backgroundColor: 'var(--bg-surface)' }}>
                          {m.label}
                        </option>
                      ))}
                    </optgroup>
                  )}
                  {bridgeStatus?.fallback_configured && bridgeStatus.fallback_model && (
                    <optgroup label="云端降级 API" style={{ backgroundColor: 'var(--bg-surface)' }}>
                      <option
                        value={bridgeStatus.fallback_model}
                        style={{ backgroundColor: 'var(--bg-surface)' }}
                      >
                        {bridgeStatus.fallback_model} (Fallback)
                      </option>
                    </optgroup>
                  )}
                </select>
              </div>
            </div>

            <div className="shrink-0 flex items-center">
              {isStreaming ? (
                <button
                  type="button"
                  onClick={() => void cancelStreamingChat()}
                  className="h-7 px-2.5 rounded-lg bg-rose-600 hover:bg-rose-500 text-white text-[11px] font-medium inline-flex items-center gap-1 transition-colors"
                  title="立即中止推理"
                >
                  <Square size={11} />
                  <span>停止</span>
                </button>
              ) : (
                <button
                  type="button"
                  onClick={() => void handleSend()}
                  disabled={!project || (!inputText.trim() && attachments.length === 0)}
                  className="h-7 w-7 rounded-lg bg-blue-600 hover:bg-blue-500 disabled:opacity-35 text-white flex items-center justify-center transition-colors"
                  title="发送消息 (Enter)"
                >
                  <ArrowUp size={15} />
                </button>
              )}
            </div>
          </div>
        </div>
      </div>

      {/* 敏感信息前置扫描预警确认弹窗 */}
      {pendingConfirm && (
        <div className="fixed inset-0 bg-black/65 backdrop-blur-xs flex items-center justify-center z-50 p-4">
          <div
            style={{
              backgroundColor: 'var(--bg-surface)',
              borderColor: 'var(--border-main)',
              color: 'var(--text-primary)',
            }}
            className="w-full max-w-md rounded-2xl border p-5 shadow-2xl space-y-4"
          >
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 text-amber-400 font-bold text-sm">
                <ShieldAlert size={18} />
                <span>敏感信息安全预警</span>
              </div>
              <button
                type="button"
                onClick={() => {
                  setInputText(pendingConfirm.message);
                  setAttachments(pendingConfirm.attachments);
                  dismissPendingConfirm();
                }}
                className="text-gray-400 hover:text-white"
              >
                <X size={16} />
              </button>
            </div>

            <p style={{ color: 'var(--text-secondary)' }} className="text-xs leading-relaxed">
              {pendingConfirm.promptHint}
            </p>

            <div className="space-y-1.5 max-h-52 overflow-y-auto">
              {pendingConfirm.findings.map((f, idx) => (
                <div
                  key={`${f.category}_${idx}`}
                  className="rounded-xl border border-amber-500/35 bg-amber-500/10 px-3 py-2 text-xs space-y-0.5"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-semibold text-amber-300 inline-flex items-center gap-1">
                      <AlertTriangle size={12} />
                      <span>{f.label}</span>
                    </span>
                    <code className="font-mono text-[11px] text-amber-200">{f.match}</code>
                  </div>
                  <div style={{ color: 'var(--text-muted)' }} className="text-[11px]">
                    {f.suggestion}
                  </div>
                </div>
              ))}
            </div>

            <div className="flex justify-end gap-2 pt-1">
              <button
                type="button"
                onClick={() => {
                  setInputText(pendingConfirm.message);
                  setAttachments(pendingConfirm.attachments);
                  dismissPendingConfirm();
                }}
                style={{ color: 'var(--text-secondary)' }}
                className="px-3 py-1.5 rounded-lg text-xs hover:bg-gray-700/40"
              >
                返回修改脱敏
              </button>
              <button
                type="button"
                onClick={() => void handleConfirmSend()}
                className="px-3.5 py-1.5 rounded-lg text-xs bg-amber-600 hover:bg-amber-500 text-white font-medium"
              >
                已确认脱敏，继续发送
              </button>
            </div>
          </div>
        </div>
      )}

      {/* 右侧拖拽调宽手柄 */}
      <div
        role="separator"
        aria-orientation="vertical"
        aria-label="拖动调整左侧 AI 对话栏宽度"
        onMouseDown={handleResizeMouseDown}
        onDoubleClick={handleToggleWide}
        title="拖动调整宽度，双击快速切换宽窄模式"
        className={`absolute top-0 right-0 bottom-0 w-1.5 cursor-col-resize z-20 transition-colors ${
          isResizing ? 'bg-blue-500/70' : 'hover:bg-blue-500/45'
        }`}
      />
    </aside>
  );
}
