// src/pages/RPAWorkbench/components/StageChatPanel.tsx
import { useState, useRef, useEffect, type MouseEvent as ReactMouseEvent } from 'react';
import {
  ArrowDown,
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
  RotateCcw,
  Play,
  Zap,
  Copy,
  Check,
  GitBranch,
  KeyRound,
  ShieldCheck,
  Wrench,
  BookMarked,
  History,
  Monitor,
  Undo2,
  Rocket,
  Bell,
  BellOff,
  Volume2,
  VolumeX,
  Loader2,
} from 'lucide-react';
import { useRpaStore } from '../../../store/useRpaStore';
import type { RpaChatAttachmentInput, RpaChatMessage, RpaModelOption, RpaQuotaItem, RpaStage } from '../../../types/rpa';
import MarkdownMessage from './MarkdownMessage';
import SyncManifestCard from './SyncManifestCard';
import ClarificationFormCard from './ClarificationFormCard';

const STAGE_ITEMS: Array<{ key: RpaStage; label: string; hint: string }> = [
  { key: 'requirements', label: '需求对齐', hint: '梳理业务边界、异常弹窗与 98 层钩子' },
  { key: 'env_probe', label: '环境探测', hint: '连接客户机免安装代理探测实机环境、ADSR 与目录权限' },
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

function extractUsageTokens(usage?: Record<string, unknown>): {
  input: number;
  output: number;
  total: number;
} | null {
  if (!usage || typeof usage !== 'object') return null;
  const readSingle = (obj: unknown): { input: number; output: number; total: number } => {
    if (!obj || typeof obj !== 'object') return { input: 0, output: 0, total: 0 };
    const rec = obj as Record<string, unknown>;
    const inp = Number(rec.input_tokens ?? 0) || 0;
    const out = Number(rec.output_tokens ?? 0) || 0;
    const tot = Number(rec.total_tokens ?? inp + out) || 0;
    return { input: inp, output: out, total: tot };
  };
  if ('planner' in usage || 'worker' in usage) {
    const p = readSingle((usage as Record<string, unknown>).planner);
    const w = readSingle((usage as Record<string, unknown>).worker);
    const total = p.total + w.total;
    if (total <= 0 && p.input + w.input <= 0 && p.output + w.output <= 0) return null;
    return {
      input: p.input + w.input,
      output: p.output + w.output,
      total: total || p.input + w.input + p.output + w.output,
    };
  }
  const single = readSingle(usage);
  if (single.total <= 0 && single.input <= 0 && single.output <= 0) return null;
  return single;
}

function formatCompactTokens(n: number): string {
  if (!Number.isFinite(n) || n <= 0) return '0';
  if (n >= 10000) return `${(n / 1000).toFixed(1)}k`;
  if (n >= 1000) return `${(n / 1000).toFixed(2)}k`;
  return String(Math.round(n));
}

function computeCollapseBoundaryIndex(messages: RpaChatMessage[], keepTurns = 3): number {
  let userTurns = 0;
  for (let i = messages.length - 1; i >= 0; i -= 1) {
    if (messages[i].role === 'user') {
      userTurns += 1;
      if (userTurns >= keepTurns) {
        return i;
      }
    }
  }
  return 0;
}

function summarizeCollapsedMessage(content: string, maxChars = 15): string {
  const plain = (content || '')
    .replace(/```[\s\S]*?```/g, ' [代码] ')
    .replace(/`([^`]+)`/g, '$1')
    .replace(/^#{1,6}\s+/gm, '')
    .replace(/[*_~>|[\]]/g, '')
    .replace(/\s+/g, ' ')
    .trim();
  if (!plain) return '（空消息）';
  if (plain.length <= maxChars) return plain;
  return `${plain.slice(0, maxChars)}…`;
}

function shouldRenderUserMessageAsMarkdown(content: string): boolean {
  if (!content) return false;
  return content.includes('```') || /^#{1,4}\s+/m.test(content);
}

interface StageChatPanelProps {
  onOpenModelProviders?: () => void;
  onOpenClientAgent?: () => void;
}

export default function StageChatPanel({ onOpenModelProviders, onOpenClientAgent }: StageChatPanelProps) {
  const {
    detail,
    activeCanvasMode,
    activeSubflowId,
    selectedNodeIds,
    aiSelectionScopeEnabled,
    chatFocusToken,
    autoDevRunning,
    autoDevProgress,
    chatSendMode,
    setChatSendMode,
    bridgeStatus,
    clientAgents,
    isRunningOnAgent,
    isStoppingAgentRun,
    isReactLoopRunning,
    sitExecutions,
    isRunningSitSuite,
    runCurrentProjectOnAgent,
    stopCurrentAgentRun,
    exportCurrentProjectDeliveryZip,
    snapshots,
    isRestoringSnapshot,
    fetchProjectSnapshots,
    restoreProjectSnapshot,
    deduplicateCurrentProjectSubflows,
    engineMode,
    selectedModel,
    executionMode,
    plannerModel,
    workerModel,
    orchestratorRequireConfirm,
    modelProviders,
    isStreaming,
    activeTaskId,
    streamingStatusText,
    streamingAssistantText,
    streamingUserMsg,
    pendingConfirm,
    sendChat,
    approveOrchestratorPlan,
    regenerateAssistantMessage,
    continueInterruptedMessage,
    dismissPendingConfirm,
    cancelStreamingChat,
    clearChatHistory,
    updateProjectMeta,
    setSelectedModel,
    setExecutionMode,
    setPlannerModel,
    setWorkerModel,
    setOrchestratorRequireConfirm,
    openKbLearnModal,
    setAiSelectionScopeEnabled,
    startAutoDevQueue,
    stopAutoDev,
    fetchBridgeStatus,
    showToast,
    desktopNotifyEnabled,
    notifySoundEnabled,
    desktopNotifyPermission,
    toggleDesktopNotify,
    toggleNotifySound,
    autopilotRunning,
    autopilotStep,
    autopilotLogs,
    startAutopilotPipeline,
    stopAutopilotPipeline,
    clearAutopilotLogs,
  } = useRpaStore();

  const [inputText, setInputText] = useState('');
  const [attachments, setAttachments] = useState<RpaChatAttachmentInput[]>([]);
  const [isDragging, setIsDragging] = useState(false);
  const [useFlowIrSchema, setUseFlowIrSchema] = useState(false);
  const [ledgerExpanded, setLedgerExpanded] = useState(false);
  const [autopilotLogsOpen, setAutopilotLogsOpen] = useState(false);
  const [copiedMsgId, setCopiedMsgId] = useState<string | null>(null);
  const [planDrafts, setPlanDrafts] = useState<Record<string, string>>({});
  const [panelWidth, setPanelWidth] = useState<number>(readInitialPanelWidth);
  const [isResizing, setIsResizing] = useState(false);
  const [showScrollBottom, setShowScrollBottom] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [foldState, setFoldState] = useState<{
    projId: string;
    expandAll: boolean;
    expandedIds: Record<string, boolean>;
  }>({ projId: '', expandAll: false, expandedIds: {} });
  const scrollContainerRef = useRef<HTMLDivElement>(null);
  const lastAutoScrolledProjectIdRef = useRef<string>('');
  const fileInputRef = useRef<HTMLInputElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  const project = detail?.project;
  const activeSubflow = detail?.subflows.find((s) => s.id === activeSubflowId);
  const currentStage: RpaStage = project?.stage || 'requirements';
  const messages = detail?.messages || [];
  const checklist = project?.requirements_ledger?.checklist || [];
  const duplicateSubflowCount = (() => {
    const sfs = detail?.subflows || [];
    const seen = new Set<string>();
    let dups = 0;
    for (const s of sfs) {
      const k = (s.name || '').trim().toLowerCase();
      if (!k) continue;
      if (seen.has(k)) dups += 1;
      else seen.add(k);
    }
    return dups;
  })();
  const cumulativeTokens = messages.reduce((sum, m) => {
    const t = extractUsageTokens(m.meta?.usage);
    return sum + (t ? t.total : 0);
  }, 0);

  const updateScrollBottomVisibility = () => {
    const el = scrollContainerRef.current;
    if (!el) return;
    const distance = el.scrollHeight - el.scrollTop - el.clientHeight;
    setShowScrollBottom(distance > 72);
  };

  useEffect(() => {
    const pid = project?.id || '';
    if (!pid || messages.length === 0) return;
    if (lastAutoScrolledProjectIdRef.current === pid) return;
    lastAutoScrolledProjectIdRef.current = pid;
    let raf2 = 0;
    const raf1 = window.requestAnimationFrame(() => {
      raf2 = window.requestAnimationFrame(() => {
        const el = scrollContainerRef.current;
        if (el) {
          el.scrollTop = el.scrollHeight;
          setShowScrollBottom(false);
        }
      });
    });
    return () => {
      window.cancelAnimationFrame(raf1);
      if (raf2) window.cancelAnimationFrame(raf2);
    };
  }, [project?.id, messages.length]);

  useEffect(() => {
    const rafId = window.requestAnimationFrame(() => {
      const el = scrollContainerRef.current;
      if (!el) return;
      const distance = el.scrollHeight - el.scrollTop - el.clientHeight;
      setShowScrollBottom(distance > 72);
    });
    return () => window.cancelAnimationFrame(rafId);
  }, [messages.length, streamingAssistantText, isStreaming]);

  const handleScrollToBottom = () => {
    const el = scrollContainerRef.current;
    if (!el) return;
    el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' });
    setShowScrollBottom(false);
  };

  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = 'auto';
    const nextHeight = Math.min(Math.max(el.scrollHeight, 54), 156);
    el.style.height = `${nextHeight}px`;
  }, [inputText]);

  useEffect(() => {
    if (chatFocusToken > 0) {
      textareaRef.current?.focus();
    }
  }, [chatFocusToken]);

  useEffect(() => {
    if (project?.id && !isStreaming) {
      void fetchProjectSnapshots();
    }
  }, [project?.id, messages.length, isStreaming, fetchProjectSnapshots]);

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
    if (isStreaming || autoDevRunning || autopilotRunning || isReactLoopRunning) return;
    if (chatSendMode === 'chat' && !trimmed && attachments.length === 0) return;

    const sendingAttachments = [...attachments];
    setInputText('');
    clearPendingAttachments(false);

    if (chatSendMode === 'auto_dev') {
      const ok = await startAutoDevQueue({
        onlyEmpty: true,
        onlyDraft: false,
        userMessage: trimmed || undefined,
        attachments: sendingAttachments,
        useFlowIrSchema,
      });
      for (const att of sendingAttachments) {
        if (att.preview_url) URL.revokeObjectURL(att.preview_url);
      }
      if (ok) {
        window.requestAnimationFrame(() => handleScrollToBottom());
      }
      return;
    }

    if (chatSendMode === 'autopilot') {
      await startAutopilotPipeline({
        userMessage: trimmed || undefined,
        attachments: sendingAttachments,
        useFlowIrSchema,
        includeSit: true,
      });
      for (const att of sendingAttachments) {
        if (att.preview_url) URL.revokeObjectURL(att.preview_url);
      }
      window.requestAnimationFrame(() => handleScrollToBottom());
      return;
    }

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
      window.requestAnimationFrame(() => handleScrollToBottom());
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
      selectedNodeIds: saved.selectedNodeIds,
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

  const handleCopyAssistantMsg = async (msgId: string, content: string) => {
    try {
      await navigator.clipboard.writeText(content || '');
      setCopiedMsgId(msgId);
      window.setTimeout(() => {
        setCopiedMsgId((prev) => (prev === msgId ? null : prev));
      }, 1800);
    } catch {
      showToast('err', '写入系统剪贴板失败，请检查浏览器权限');
    }
  };

  const bridgeOnline = Boolean(bridgeStatus?.online);
  const availableModels =
    bridgeStatus?.available_models && bridgeStatus.available_models.length > 0
      ? bridgeStatus.available_models
      : FALLBACK_AGY_MODELS;
  const lastAssistantMsg = [...messages].reverse().find((m) => m.role === 'assistant');
  const hasInterruptedLast = Boolean(
    !isStreaming && lastAssistantMsg && (lastAssistantMsg.meta?.interrupted || lastAssistantMsg.meta?.error)
  );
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

  const nonStartSelectedIds = selectedNodeIds.filter((id) => id !== 'start');
  const activeSelectionActive = aiSelectionScopeEnabled && nonStartSelectedIds.length > 0;
  const activeSelectionLabels: string[] = [];
  if (activeSelectionActive && detail) {
    const selSet = new Set(nonStartSelectedIds);
    if (activeCanvasMode === 'main') {
      const sfById = new Map(detail.subflows.map((s) => [s.id, s]));
      for (const mn of detail.project.main_flow?.nodes || []) {
        const sid = mn.subflow_id || '';
        if (selSet.has(mn.id) || (sid && selSet.has(sid))) {
          activeSelectionLabels.push((sid && sfById.get(sid)?.name) || mn.title || mn.id);
        }
      }
    } else if (activeSubflow) {
      for (const inNode of activeSubflow.flow_ir?.nodes || []) {
        if (selSet.has(inNode.id)) {
          activeSelectionLabels.push(inNode.title || inNode.id);
        }
      }
    }
  }

  const isWide = panelWidth >= 520;

  const enabledProviders = modelProviders.filter((p) => p.enabled);

  const renderModelOptionGroups = () => (
    <>
      {enabledProviders.length > 0 && (
        <optgroup label="已保存外部 API" style={{ backgroundColor: 'var(--bg-surface)' }}>
          {enabledProviders.map((p) => (
            <option
              key={p.id}
              value={`api:${p.id}`}
              style={{ backgroundColor: 'var(--bg-surface)' }}
            >
              [API] {p.name} ({p.model_id})
            </option>
          ))}
        </optgroup>
      )}
      {geminiModels.length > 0 && (
        <optgroup label="Gemini (agy)" style={{ backgroundColor: 'var(--bg-surface)' }}>
          {geminiModels.map((m) => (
            <option key={m.id} value={m.id} style={{ backgroundColor: 'var(--bg-surface)' }}>
              {m.label}
            </option>
          ))}
        </optgroup>
      )}
      {claudeModels.length > 0 && (
        <optgroup label="Claude (agy)" style={{ backgroundColor: 'var(--bg-surface)' }}>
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
            value={`fallback:${bridgeStatus.fallback_model}`}
            style={{ backgroundColor: 'var(--bg-surface)' }}
          >
            {bridgeStatus.fallback_model} (Fallback)
          </option>
        </optgroup>
      )}
    </>
  );

  return (
    <aside
      style={{
        width: `${panelWidth}px`,
        backgroundColor: 'var(--bg-panel)',
        borderColor: 'var(--border-subtle)',
      }}
      className="relative border-r flex flex-col shrink-0 h-full overflow-hidden"
    >
      {/* 紧凑 2 行头部：6 阶段 + 作用域/开关风格图标控制栏 */}
      <div style={{ borderColor: 'var(--border-subtle)' }} className="px-2.5 py-2 border-b space-y-1.5">
        <div className="grid grid-cols-6 gap-1">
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
                className={`py-1 px-1 rounded-lg text-[10.5px] font-medium text-center transition-colors truncate ${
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

        {project && (
          <div className="flex items-center justify-between gap-1.5 text-[10px]">
            <div className="flex items-center gap-1.5 min-w-0">
              <span
                style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-subtle)' }}
                className={`px-1.5 py-0.5 rounded-md border font-medium truncate max-w-[140px] ${
                  activeCanvasMode === 'main' ? 'text-blue-400' : 'text-emerald-400'
                }`}
                title={
                  activeCanvasMode === 'main'
                    ? 'AI 作用域：Main 主画布'
                    : `AI 作用域：${activeSubflow?.name || activeSubflowId}`
                }
              >
                {activeCanvasMode === 'main' ? 'Main' : activeSubflow?.name || activeSubflowId}
              </span>
              {cumulativeTokens > 0 && (
                <span
                  style={{ color: 'var(--text-subtle)' }}
                  className="font-mono text-[9.5px] shrink-0"
                  title="本项目对话累计 Token 消耗"
                >
                  {formatCompactTokens(cumulativeTokens)} tok
                </span>
              )}
              {autoDevRunning && autoDevProgress && (
                <span className="text-blue-400 font-mono text-[9.5px] truncate max-w-[90px]">
                  {autoDevProgress.currentIndex}/{autoDevProgress.total}
                </span>
              )}
            </div>

            {/* 笔记页同款紧凑开关风格操作组 */}
            <div className="flex items-center gap-1 shrink-0">
              {(isRunningOnAgent || isReactLoopRunning || isRunningSitSuite) ? (
                <div className="relative group/sw inline-flex items-center">
                  <button
                    type="button"
                    disabled={isStoppingAgentRun}
                    onClick={() => void stopCurrentAgentRun()}
                    aria-label="强制停止实机试跑"
                    className="w-6 h-6 rounded-lg inline-flex items-center justify-center bg-rose-600 hover:bg-rose-500 text-white shadow-xs cursor-pointer"
                  >
                    <Square size={11} />
                  </button>
                  <div className="theme-switch-tooltip pointer-events-none opacity-0 group-hover/sw:opacity-100 transition-opacity duration-150 absolute top-full right-0 mt-1.5 px-2 py-1 rounded-lg text-[10px] font-medium whitespace-nowrap z-50">
                    {isStoppingAgentRun ? '正在停止...' : '强制停止实机试跑'}
                  </div>
                </div>
              ) : clientAgents.length > 0 ? (
                <div className="relative group/sw inline-flex items-center">
                  <button
                    type="button"
                    onClick={() =>
                      void runCurrentProjectOnAgent({
                        entryFlow: activeSubflow?.name || 'Main',
                        requireDraftMail: true,
                      })
                    }
                    aria-label="实机试跑"
                    className="theme-switch-btn w-6 h-6 rounded-lg inline-flex items-center justify-center cursor-pointer"
                  >
                    <Play size={11} className="text-emerald-400" />
                  </button>
                  <div className="theme-switch-tooltip pointer-events-none opacity-0 group-hover/sw:opacity-100 transition-opacity duration-150 absolute top-full right-0 mt-1.5 px-2 py-1 rounded-lg text-[10px] font-medium whitespace-nowrap z-50">
                    实机试跑 ({activeSubflow?.name || 'Main'})
                  </div>
                </div>
              ) : null}

              <div className="relative group/sw inline-flex items-center">
                <button
                  type="button"
                  onClick={() => onOpenClientAgent?.()}
                  aria-label="试跑与 ReAct 控制台"
                  className={`theme-switch-btn w-6 h-6 rounded-lg inline-flex items-center justify-center cursor-pointer ${
                    clientAgents.length > 0 ? 'is-active' : 'opacity-85 hover:opacity-100'
                  }`}
                >
                  <Monitor size={11} />
                </button>
                <div className="theme-switch-tooltip pointer-events-none opacity-0 group-hover/sw:opacity-100 transition-opacity duration-150 absolute top-full right-0 mt-1.5 px-2 py-1 rounded-lg text-[10px] font-medium whitespace-nowrap z-50">
                  {clientAgents.length > 0
                    ? `客户机控制台 (${clientAgents.length} 在线)`
                    : '客户机代理 / 试跑控制台'}
                </div>
              </div>

              <div className="relative group/sw inline-flex items-center">
                <button
                  type="button"
                  onClick={() => void toggleDesktopNotify()}
                  aria-label="桌面通知开关"
                  className={`theme-switch-btn w-6 h-6 rounded-lg inline-flex items-center justify-center cursor-pointer ${
                    desktopNotifyEnabled ? 'is-active' : 'opacity-85 hover:opacity-100'
                  }`}
                >
                  {desktopNotifyEnabled ? (
                    <Bell size={11} className="text-amber-400" />
                  ) : (
                    <BellOff size={11} />
                  )}
                </button>
                <div className="theme-switch-tooltip pointer-events-none opacity-0 group-hover/sw:opacity-100 transition-opacity duration-150 absolute top-full right-0 mt-1.5 px-2 py-1 rounded-lg text-[10px] font-medium whitespace-nowrap z-50">
                  {desktopNotifyEnabled
                    ? '电脑右下角通知：已开启'
                    : desktopNotifyPermission === 'denied'
                      ? '桌面通知被浏览器拦截（点击重试）'
                      : '电脑右下角通知：已关闭'}
                </div>
              </div>

              <div className="relative group/sw inline-flex items-center">
                <button
                  type="button"
                  onClick={() => toggleNotifySound()}
                  aria-label="提示音开关"
                  className={`theme-switch-btn w-6 h-6 rounded-lg inline-flex items-center justify-center cursor-pointer ${
                    notifySoundEnabled ? 'is-active' : 'opacity-85 hover:opacity-100'
                  }`}
                >
                  {notifySoundEnabled ? (
                    <Volume2 size={11} className="text-sky-400" />
                  ) : (
                    <VolumeX size={11} />
                  )}
                </button>
                <div className="theme-switch-tooltip pointer-events-none opacity-0 group-hover/sw:opacity-100 transition-opacity duration-150 absolute top-full right-0 mt-1.5 px-2 py-1 rounded-lg text-[10px] font-medium whitespace-nowrap z-50">
                  任务完成提示音: {notifySoundEnabled ? '已开启' : '已关闭'}
                </div>
              </div>

              <div className="relative group/sw inline-flex items-center">
                <button
                  type="button"
                  onClick={() => {
                    if (!historyOpen) void fetchProjectSnapshots();
                    setHistoryOpen((v) => !v);
                  }}
                  disabled={!project}
                  aria-label="历史快照还原"
                  className={`theme-switch-btn relative w-6 h-6 rounded-lg inline-flex items-center justify-center cursor-pointer disabled:opacity-40 ${
                    historyOpen ? 'is-active' : 'opacity-85 hover:opacity-100'
                  }`}
                >
                  <History size={11} />
                  {snapshots.length > 0 && (
                    <span className="absolute -top-1 -right-1 min-w-[13px] h-[13px] px-0.5 rounded-full bg-blue-600 text-white text-[8.5px] font-mono leading-[13px] text-center">
                      {snapshots.length > 9 ? '9+' : snapshots.length}
                    </span>
                  )}
                </button>
                <div className="theme-switch-tooltip pointer-events-none opacity-0 group-hover/sw:opacity-100 transition-opacity duration-150 absolute top-full right-0 mt-1.5 px-2 py-1 rounded-lg text-[10px] font-medium whitespace-nowrap z-50">
                  历史状态快照 ({snapshots.length})
                </div>
              </div>

              <div className="relative group/sw inline-flex items-center">
                <button
                  type="button"
                  onClick={handleToggleWide}
                  aria-label="切换对话宽度"
                  className="theme-switch-btn w-6 h-6 rounded-lg inline-flex items-center justify-center cursor-pointer opacity-85 hover:opacity-100"
                >
                  {isWide ? <Minimize2 size={11} /> : <Maximize2 size={11} />}
                </button>
                <div className="theme-switch-tooltip pointer-events-none opacity-0 group-hover/sw:opacity-100 transition-opacity duration-150 absolute top-full right-0 mt-1.5 px-2 py-1 rounded-lg text-[10px] font-medium whitespace-nowrap z-50">
                  {isWide ? '恢复标准宽度 (400px)' : '加宽对话区 (640px)'}
                </div>
              </div>

              <div className="relative group/sw inline-flex items-center">
                <button
                  type="button"
                  onClick={() => {
                    if (window.confirm('确认清空当前项目对话历史并开启新的 agy 会话？')) {
                      void clearChatHistory();
                    }
                  }}
                  disabled={isStreaming || messages.length === 0}
                  aria-label="清空会话"
                  className="theme-switch-btn w-6 h-6 rounded-lg inline-flex items-center justify-center cursor-pointer opacity-85 hover:opacity-100 hover:text-rose-400 disabled:opacity-35"
                >
                  <Trash2 size={11} />
                </button>
                <div className="theme-switch-tooltip pointer-events-none opacity-0 group-hover/sw:opacity-100 transition-opacity duration-150 absolute top-full right-0 mt-1.5 px-2 py-1 rounded-lg text-[10px] font-medium whitespace-nowrap z-50">
                  清空会话并重置上下文
                </div>
              </div>
            </div>
          </div>
        )}

        {currentStage === 'delivery' && sitExecutions[0] && (
          <div className="rounded-lg border border-sky-500/35 bg-sky-500/8 px-2 py-1 flex items-center justify-between gap-2 text-[10px]">
            <span className="text-sky-400 truncate">
              最近 SIT：Pass {sitExecutions[0].passed_cases}/{sitExecutions[0].total_cases} ({sitExecutions[0].status})
            </span>
            <button
              type="button"
              onClick={() => void exportCurrentProjectDeliveryZip()}
              className="text-sky-400 hover:underline shrink-0 font-medium"
            >
              导出交付包
            </button>
          </div>
        )}

        {(autopilotRunning || isReactLoopRunning || autopilotLogs.length > 0) && (
          <div
            style={{ backgroundColor: 'var(--bg-surface)', borderColor: 'var(--border-main)' }}
            className="rounded-lg border px-2.5 py-1.5 space-y-1.5 text-[10px]"
          >
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-1.5 min-w-0">
                {autopilotRunning || isReactLoopRunning ? (
                  <Loader2 size={11} className="animate-spin text-violet-400 shrink-0" />
                ) : (
                  <Rocket size={11} className="text-violet-400 shrink-0" />
                )}
                <span className="px-1.5 py-0.5 rounded bg-violet-500/15 border border-violet-500/30 text-violet-300 font-semibold shrink-0">
                  {isReactLoopRunning && !autopilotRunning
                    ? 'ReAct 自动修复中'
                    : autopilotStep?.label || '一条龙自主闭环'}
                </span>
                <span style={{ color: 'var(--text-muted)' }} className="truncate">
                  {autopilotStep?.detail ||
                    (isReactLoopRunning
                      ? '正在实机试跑并由 AI 自动诊断修复...'
                      : autopilotLogs[autopilotLogs.length - 1]?.text || '')}
                </span>
              </div>
              <div className="flex items-center gap-1.5 shrink-0">
                {onOpenClientAgent && (
                  <button
                    type="button"
                    onClick={() => onOpenClientAgent()}
                    className="text-sky-400 hover:underline font-medium"
                  >
                    控制台
                  </button>
                )}
                {autopilotLogs.length > 0 && (
                  <button
                    type="button"
                    onClick={() => setAutopilotLogsOpen((v) => !v)}
                    style={{ color: 'var(--text-muted)' }}
                    className="hover:text-violet-400"
                  >
                    {autopilotLogsOpen ? '收起日志' : `日志(${autopilotLogs.length})`}
                  </button>
                )}
                {autopilotRunning && (
                  <button
                    type="button"
                    onClick={() => void stopAutopilotPipeline()}
                    className="px-1.5 py-0.5 rounded bg-rose-600 hover:bg-rose-500 text-white font-medium"
                  >
                    停止
                  </button>
                )}
                {!autopilotRunning && !isReactLoopRunning && autopilotLogs.length > 0 && (
                  <button
                    type="button"
                    onClick={() => clearAutopilotLogs()}
                    style={{ color: 'var(--text-subtle)' }}
                    className="hover:text-rose-400"
                  >
                    清空
                  </button>
                )}
              </div>
            </div>
            {autopilotLogsOpen && autopilotLogs.length > 0 && (
              <div
                style={{ borderColor: 'var(--border-subtle)' }}
                className="border-t pt-1 space-y-0.5 max-h-32 overflow-y-auto font-mono text-[9.5px]"
              >
                {autopilotLogs.map((log) => (
                  <div
                    key={log.id}
                    className={`flex items-start gap-1.5 ${
                      log.status === 'ok'
                        ? 'text-emerald-400'
                        : log.status === 'err'
                          ? 'text-rose-400'
                          : log.status === 'warn'
                            ? 'text-amber-400'
                            : 'opacity-80'
                    }`}
                  >
                    <span className="opacity-60 shrink-0">[{log.time}]</span>
                    <span className="break-words">{log.text}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {duplicateSubflowCount > 0 && (
          <div className="rounded-lg border border-amber-500/45 bg-amber-500/12 px-2.5 py-1.5 flex items-center justify-between gap-2 text-[10px]">
            <span className="text-amber-300 font-medium truncate">
              检测到 {duplicateSubflowCount} 个重名重复子流程
            </span>
            <button
              type="button"
              disabled={isRestoringSnapshot || isStreaming}
              onClick={() => {
                if (
                  window.confirm(
                    `检测到 ${duplicateSubflowCount} 个重名重复子流程。点击确认将自动留档备份并保留节点最丰富的唯一子流程，重映射 Main 主画布连线？`
                  )
                ) {
                  void deduplicateCurrentProjectSubflows();
                }
              }}
              className="px-2 py-0.5 rounded bg-amber-600 hover:bg-amber-500 disabled:opacity-45 text-white font-medium shrink-0 transition-colors"
            >
              一键合并去重
            </button>
          </div>
        )}

        {historyOpen && (
          <div
            style={{ backgroundColor: 'var(--bg-surface)', borderColor: 'var(--border-main)' }}
            className="rounded-lg border p-2 space-y-1.5 text-[10px] max-h-52 overflow-y-auto"
          >
            <div className="flex items-center justify-between">
              <span className="font-semibold text-blue-400">历史状态快照（还原前会自动备份当前）</span>
              <button
                type="button"
                onClick={() => setHistoryOpen(false)}
                style={{ color: 'var(--text-muted)' }}
                className="hover:text-gray-200"
              >
                <X size={11} />
              </button>
            </div>
            {snapshots.length === 0 ? (
              <div style={{ color: 'var(--text-muted)' }} className="py-1">
                暂无历史快照（后续每次 AI 修改画布前会自动保存快照）
              </div>
            ) : (
              snapshots.map((snap) => (
                <div
                  key={snap.id}
                  style={{ borderColor: 'var(--border-subtle)', backgroundColor: 'var(--bg-input)' }}
                  className="rounded border px-2 py-1 flex items-center justify-between gap-2"
                >
                  <div className="min-w-0">
                    <div className="font-medium truncate" title={snap.label}>
                      {snap.label || snap.kind}
                    </div>
                    <div style={{ color: 'var(--text-muted)' }} className="text-[9px] font-mono truncate">
                      {snap.created_at} · {snap.subflow_count}子流程 · {snap.module_count}模块
                    </div>
                  </div>
                  <button
                    type="button"
                    disabled={isRestoringSnapshot || isStreaming}
                    onClick={() => {
                      if (window.confirm(`确认还原至「${snap.label || snap.created_at}」？（当前状态会自动存为新快照）`)) {
                        void restoreProjectSnapshot(snap.id).then((ok) => {
                          if (ok) setHistoryOpen(false);
                        });
                      }
                    }}
                    className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-blue-600/25 hover:bg-blue-600/40 border border-blue-500/45 text-blue-400 shrink-0 transition-colors"
                  >
                    <Undo2 size={10} />
                    <span>还原</span>
                  </button>
                </div>
              ))
            )}
          </div>
        )}

        {/* 需求预审检查清单（默认折叠，点击展开） */}
        {currentStage === 'requirements' && checklist.length > 0 && (
          <div
            style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-main)' }}
            className="rounded-xl border overflow-hidden"
          >
            <button
              type="button"
              onClick={() => setLedgerExpanded((v) => !v)}
              className="w-full px-2.5 py-1 flex items-center justify-between text-[10.5px] font-semibold text-amber-400"
            >
              <span>企业级需求预审清单（{checklist.filter((c) => c.checked).length}/{checklist.length}）</span>
              {ledgerExpanded ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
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
      <div className="relative flex-1 min-h-0 flex flex-col">
        <div
          ref={scrollContainerRef}
          onScroll={updateScrollBottomVisibility}
          className="flex-1 overflow-y-auto p-3 space-y-3"
        >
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

        {(() => {
          const curPid = project?.id || '';
          const effectiveExpandAll = foldState.projId === curPid ? foldState.expandAll : false;
          const effectiveExpandedIds = foldState.projId === curPid ? foldState.expandedIds : {};
          const collapseBeforeIdx = computeCollapseBoundaryIndex(messages, 3);
          const hasOldMessages = collapseBeforeIdx > 0;

          return (
            <>
              {hasOldMessages && (
                <div
                  style={{ backgroundColor: 'var(--bg-surface-alt)', borderColor: 'var(--border-subtle)' }}
                  className="rounded-lg border px-2.5 py-1 flex items-center justify-between gap-2 text-[10px]"
                >
                  <span style={{ color: 'var(--text-muted)' }}>
                    3 轮前的历史对话（{collapseBeforeIdx} 条）已精简折叠
                  </span>
                  <button
                    type="button"
                    onClick={() =>
                      setFoldState((prev) => ({
                        projId: curPid,
                        expandAll: !(prev.projId === curPid && prev.expandAll),
                        expandedIds: prev.projId === curPid ? prev.expandedIds : {},
                      }))
                    }
                    className="text-blue-400 hover:underline font-medium shrink-0"
                  >
                    {effectiveExpandAll ? '全部折叠' : '全部展开'}
                  </button>
                </div>
              )}

              {messages.map((msg, msgIdx) => {
                const isOld = msgIdx < collapseBeforeIdx;
                const isExpanded = !isOld || effectiveExpandAll || Boolean(effectiveExpandedIds[msg.id]);

                if (!isExpanded) {
                  const summary = summarizeCollapsedMessage(msg.content, 15);
                  return (
                    <div
                      key={msg.id}
                      style={{
                        backgroundColor: 'var(--bg-input)',
                        borderColor: 'var(--border-subtle)',
                      }}
                      className="rounded-xl border px-2.5 py-1.5 flex items-center justify-between gap-2 text-[11px]"
                    >
                      <div className="flex items-center gap-1.5 min-w-0">
                        <span
                          className={`px-1.5 py-0.2 rounded text-[9.5px] font-semibold shrink-0 ${
                            msg.role === 'user'
                              ? 'bg-blue-500/18 text-blue-400'
                              : 'bg-emerald-500/15 text-emerald-400'
                          }`}
                        >
                          {msg.role === 'user' ? '我' : 'AI'}
                        </span>
                        <span
                          style={{ color: 'var(--text-secondary)' }}
                          className="truncate"
                          title={msg.content.slice(0, 200)}
                        >
                          {summary}
                        </span>
                        {msg.meta?.applied_summary && (
                          <span className="px-1 py-0.2 rounded bg-emerald-500/12 text-emerald-400 text-[9px] shrink-0">
                            同步画布
                          </span>
                        )}
                        {msg.meta?.clarification_form && (
                          <span className="px-1 py-0.2 rounded bg-blue-500/12 text-blue-400 text-[9px] shrink-0">
                            表单
                          </span>
                        )}
                      </div>
                      <button
                        type="button"
                        onClick={() =>
                          setFoldState((prev) => ({
                            projId: curPid,
                            expandAll: prev.projId === curPid ? prev.expandAll : false,
                            expandedIds: {
                              ...(prev.projId === curPid ? prev.expandedIds : {}),
                              [msg.id]: true,
                            },
                          }))
                        }
                        className="inline-flex items-center gap-0.5 text-[10px] text-blue-400 hover:underline shrink-0"
                      >
                        <ChevronRight size={11} />
                        <span>展开</span>
                      </button>
                    </div>
                  );
                }

                const userUseMarkdown = msg.role === 'user' && shouldRenderUserMessageAsMarkdown(msg.content);

                return (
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
                          ? `max-w-[92%] rpa-user-bubble shadow-xs ${userUseMarkdown ? 'overflow-hidden' : 'whitespace-pre-wrap'}`
                          : 'w-full max-w-[98%] border shadow-xs overflow-hidden'
                      }`}
                    >
                      {isOld && !effectiveExpandAll && (
                        <div className="flex justify-end mb-1">
                          <button
                            type="button"
                            onClick={() =>
                              setFoldState((prev) => ({
                                projId: curPid,
                                expandAll: false,
                                expandedIds: {
                                  ...(prev.projId === curPid ? prev.expandedIds : {}),
                                  [msg.id]: false,
                                },
                              }))
                            }
                            style={{ color: 'var(--text-muted)' }}
                            className="inline-flex items-center gap-0.5 text-[10px] hover:text-blue-400"
                          >
                            <ChevronDown size={11} />
                            <span>收起</span>
                          </button>
                        </div>
                      )}
                      {msg.role === 'assistant' && (msg.meta?.react_summary || msg.meta?.react_round) && (
                        <div className="flex items-center gap-1.5 flex-wrap mb-1.5">
                          <span
                            className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-semibold border ${
                              msg.meta.react_status === 'SUCCESS'
                                ? 'bg-emerald-500/15 border-emerald-500/35 text-emerald-400'
                                : msg.meta.react_status === 'MAX_ROUNDS' ||
                                    msg.meta.react_status === 'ERROR' ||
                                    msg.meta.react_status === 'BLOCKED' ||
                                    msg.meta.react_status === 'NO_PATCH'
                                  ? 'bg-rose-500/15 border-rose-500/35 text-rose-400'
                                  : 'bg-violet-500/15 border-violet-500/35 text-violet-300'
                            }`}
                          >
                            <Wrench size={10} />
                            <span>
                              {msg.meta.react_summary
                                ? msg.meta.react_status === 'SUCCESS'
                                  ? 'ReAct 闭环结论 · 已通过'
                                  : `ReAct 闭环结束 · ${msg.meta.react_status || '已记录'}`
                                : `ReAct 第 ${msg.meta.react_round} 轮自动修复`}
                            </span>
                          </span>
                          {msg.meta.entry_flow && (
                            <span
                              style={{ color: 'var(--text-subtle)' }}
                              className="text-[10px] font-mono"
                            >
                              入口: {msg.meta.entry_flow}
                            </span>
                          )}
                        </div>
                      )}
                      {msg.role === 'assistant' && msg.meta?.requirement_audit && (
                        <div className="flex items-center gap-1.5 flex-wrap mb-1.5">
                          <span
                            className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-semibold border ${
                              msg.meta.audit_passed
                                ? 'bg-emerald-500/15 border-emerald-500/35 text-emerald-400'
                                : 'bg-amber-500/15 border-amber-500/35 text-amber-300'
                            }`}
                          >
                            <ShieldCheck size={10} />
                            <span>
                              {msg.meta.audit_passed
                                ? `需求对标验收 · 全部满足 (第 ${msg.meta.audit_attempt || 1} 轮)`
                                : `需求对标验收 · 发现 ${msg.meta.gap_count || 1} 项缺口 (第 ${msg.meta.audit_attempt || 1} 轮)`}
                            </span>
                          </span>
                        </div>
                      )}
                      {msg.meta?.selected_node_labels && msg.meta.selected_node_labels.length > 0 && (
                        <div className="flex flex-wrap gap-1 mb-1.5">
                          <span
                            className={`inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[10px] border ${
                              msg.role === 'user'
                                ? 'rpa-user-badge'
                                : 'bg-violet-500/15 border-violet-500/30 text-violet-300'
                            }`}
                          >
                            <Sparkles size={9} />
                            <span>
                              定向修改: {msg.meta.selected_node_labels.slice(0, 3).join('、')}
                              {msg.meta.selected_node_labels.length > 3
                                ? ` 等${msg.meta.selected_node_labels.length}项`
                                : ''}
                            </span>
                          </span>
                        </div>
                      )}

                      {msg.meta?.attachments && msg.meta.attachments.length > 0 && (
                        <div className="flex flex-wrap gap-1.5 mb-1.5">
                          {msg.meta.attachments.map((att, idx) => (
                            <span
                              key={`${att.name}_${idx}`}
                              className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-md border text-[10px] ${
                                msg.role === 'user'
                                  ? 'rpa-user-badge'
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
                      ) : userUseMarkdown ? (
                        <div className="max-h-72 overflow-y-auto pr-1">
                          <MarkdownMessage content={msg.content} />
                        </div>
                      ) : (
                        msg.content
                      )}

                      {msg.role === 'assistant' &&
                        msg.meta?.clarification_form &&
                        msg.meta.clarification_form.items &&
                        msg.meta.clarification_form.items.length > 0 && (
                          <ClarificationFormCard
                            messageId={msg.id}
                            form={msg.meta.clarification_form}
                            disabled={isStreaming}
                            onSubmit={async (formattedAnswer) => {
                              const ok = await sendChat({
                                message: formattedAnswer,
                                confirmed: true,
                                useFlowIrSchema,
                              });
                              if (ok) {
                                window.requestAnimationFrame(() => handleScrollToBottom());
                              }
                            }}
                          />
                        )}

              {(msg.meta?.applied_summary ||
                msg.meta?.model ||
                msg.meta?.interrupted ||
                msg.meta?.error ||
                (msg.meta?.kb_matches && msg.meta.kb_matches.length > 0) ||
                msg.role === 'assistant') && (
                <div
                  style={{ borderColor: 'var(--border-subtle)', color: 'var(--text-muted)' }}
                  className="mt-2 pt-1.5 border-t space-y-1.5 text-[10px]"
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
                  {(msg.meta?.applied_summary || msg.meta?.model || msg.meta?.usage || msg.meta?.interrupted || msg.meta?.error) && (
                    <div className="flex items-center justify-between gap-2 flex-wrap">
                      <span className="text-emerald-400 truncate">
                        {msg.meta?.applied_summary
                          ? `已同步至画布${
                              msg.meta.applied_summary.modules && msg.meta.applied_summary.modules.length > 0
                                ? ` · ${msg.meta.applied_summary.modules.join(', ')}`
                                : ''
                            }`
                          : ''}
                        {(msg.meta?.interrupted || msg.meta?.error) && (
                          <span className="text-amber-400">
                            {msg.meta?.applied_summary ? ' · ' : ''}
                            输出曾中断{msg.meta?.error ? `（${msg.meta.error}）` : ''}
                          </span>
                        )}
                      </span>
                      <div className="flex items-center gap-1.5 shrink-0 max-w-full">
                        {(() => {
                          const tok = extractUsageTokens(msg.meta?.usage);
                          if (!tok) return null;
                          return (
                            <span
                              style={{ backgroundColor: 'var(--bg-input)', borderColor: 'var(--border-subtle)', color: 'var(--text-muted)' }}
                              className="px-1.5 py-0.2 rounded border font-mono text-[9px]"
                              title={`本轮 Token 消耗：输入 ${tok.input} / 输出 ${tok.output} / 合计 ${tok.total}`}
                            >
                              ↑{formatCompactTokens(tok.input)} ↓{formatCompactTokens(tok.output)}
                            </span>
                          );
                        })()}
                        {msg.meta?.model && (
                          <span className="inline-flex items-center gap-1 font-mono opacity-85 shrink-0 truncate max-w-[180px]">
                            {msg.meta.execution_mode === 'orchestrator' && (
                              <span className="px-1 py-0.2 rounded bg-violet-500/20 text-violet-300 border border-violet-500/35 text-[9px] font-sans">
                                编排
                              </span>
                            )}
                            <span className="truncate">{msg.meta.model}</span>
                          </span>
                        )}
                      </div>
                    </div>
                  )}
                  {msg.meta?.sync_manifest?.has_changes && (
                    <SyncManifestCard messageId={msg.id} manifest={msg.meta.sync_manifest} />
                  )}
                      {msg.meta?.quality_check && (
                        msg.meta.quality_check.passed ? (
                          <div className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-emerald-500/12 border border-emerald-500/30 text-emerald-400 text-[10px]">
                            <ShieldCheck size={11} />
                            <span>预编译 / 语法 / 依赖 / 邮件门控 / 连线自检通过</span>
                          </div>
                        ) : (
                      <div
                        className={`rounded-lg border p-2 space-y-1.5 ${
                          msg.meta.quality_check.error_count > 0
                            ? 'border-rose-500/40 bg-rose-500/10'
                            : 'border-amber-500/40 bg-amber-500/10'
                        }`}
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span
                            className={`inline-flex items-center gap-1 font-medium ${
                              msg.meta.quality_check.error_count > 0 ? 'text-rose-300' : 'text-amber-300'
                            }`}
                          >
                            <AlertTriangle size={11} />
                            <span>
                              落库自检发现 {msg.meta.quality_check.error_count} 个错误 /{' '}
                              {msg.meta.quality_check.warning_count} 个告警
                            </span>
                          </span>
                          {!isStreaming && (
                            <button
                              type="button"
                              onClick={() =>
                                void sendChat({
                                  message:
                                    msg.meta?.quality_check?.fix_prompt ||
                                    '请修复上述静态自检发现的语法/模块引用/返回值绑定问题并重新输出完整 Flow IR',
                                  useFlowIrSchema,
                                })
                              }
                              className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-rose-600 hover:bg-rose-500 text-white text-[10px] font-medium shrink-0"
                            >
                              <Wrench size={10} />
                              <span>一键让 AI 修复</span>
                            </button>
                          )}
                        </div>
                        <ul className="space-y-0.5 pl-1">
                          {msg.meta.quality_check.issues.slice(0, 6).map((iss, idx) => (
                            <li
                              key={`${iss.rule}_${idx}`}
                              style={{ color: 'var(--text-secondary)' }}
                              className="text-[10px] leading-snug"
                            >
                              <span
                                className={
                                  iss.severity === 'error' ? 'text-rose-400 font-semibold' : 'text-amber-400 font-semibold'
                                }
                              >
                                [{iss.severity === 'error' ? '错误' : '告警'}]
                              </span>{' '}
                              <span className="font-mono">{iss.location}</span>：{iss.message}
                            </li>
                          ))}
                        </ul>
                      </div>
                    )
                  )}
                  {msg.meta?.awaiting_plan_approval && msg.meta?.pending_plan_brief && (
                    <div className="rounded-lg border border-violet-500/45 bg-violet-500/10 p-2 space-y-1.5">
                      <div className="flex items-center justify-between gap-2 text-violet-300 font-medium">
                        <span className="inline-flex items-center gap-1">
                          <GitBranch size={11} />
                          <span>执行工单待审核（可微调指令后派发执行模型）</span>
                        </span>
                      </div>
                      <textarea
                        rows={4}
                        disabled={isStreaming}
                        value={planDrafts[msg.id] ?? msg.meta.pending_plan_brief}
                        onChange={(e) =>
                          setPlanDrafts((prev) => ({ ...prev, [msg.id]: e.target.value }))
                        }
                        style={{
                          backgroundColor: 'var(--bg-input)',
                          borderColor: 'var(--border-main)',
                          color: 'var(--text-primary)',
                        }}
                        className="w-full rounded-md border px-2 py-1.5 text-[11px] font-sans leading-relaxed focus:outline-none focus:border-violet-500"
                      />
                      <div className="flex justify-end">
                        <button
                          type="button"
                          disabled={isStreaming}
                          onClick={() =>
                            void approveOrchestratorPlan(
                              planDrafts[msg.id] ?? msg.meta?.pending_plan_brief ?? '',
                              useFlowIrSchema
                            )
                          }
                          className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-violet-600 hover:bg-violet-500 disabled:opacity-45 text-white text-[10px] font-medium"
                        >
                          <Play size={10} />
                          <span>确认并派发执行者落地</span>
                        </button>
                      </div>
                    </div>
                  )}
                  {msg.role === 'assistant' && (
                    <div className="flex items-center gap-2 pt-0.5 flex-wrap">
                      <button
                        type="button"
                        onClick={() => void handleCopyAssistantMsg(msg.id, msg.content)}
                        style={{ borderColor: 'var(--border-main)', backgroundColor: 'var(--bg-input)' }}
                        className={`inline-flex items-center gap-1 px-2 py-0.5 rounded border transition-colors ${
                          copiedMsgId === msg.id
                            ? 'border-emerald-500/50 text-emerald-400'
                            : 'hover:border-blue-500/50 hover:text-blue-400'
                        }`}
                        title="复制整段回答内容到剪贴板"
                      >
                        {copiedMsgId === msg.id ? <Check size={10} /> : <Copy size={10} />}
                        <span>{copiedMsgId === msg.id ? '已复制' : '复制'}</span>
                      </button>
                      <button
                        type="button"
                        onClick={openKbLearnModal}
                        style={{ borderColor: 'var(--border-main)', backgroundColor: 'var(--bg-input)' }}
                        className="inline-flex items-center gap-1 px-2 py-0.5 rounded border hover:border-cyan-500/50 hover:text-cyan-300 transition-colors"
                        title="将艺赛旗设计器组件 Ctrl+C 教给 AI（L5 知识库契约卡）"
                      >
                        <BookMarked size={10} />
                        <span>教组件</span>
                      </button>
                      {!isStreaming && msg.meta?.before_snapshot_id && (
                        <>
                          <button
                            type="button"
                            disabled={isRestoringSnapshot}
                            onClick={() => {
                              const snapId = msg.meta?.before_snapshot_id;
                              if (!snapId) return;
                              if (
                                window.confirm(
                                  '确认撤销本轮 AI 修改，将主画布、子流程与 Python 模块还原至本轮修改前？（当前状态会自动留档备份）'
                                )
                              ) {
                                void restoreProjectSnapshot(snapId);
                              }
                            }}
                            className="inline-flex items-center gap-1 px-2 py-0.5 rounded border border-amber-500/45 bg-amber-500/12 text-amber-600 dark:text-amber-300 hover:bg-amber-500/25 disabled:opacity-45 transition-colors"
                            title="将工程还原到这轮 AI 修改前的状态（主画布、全部子流程、模块源码与参数账本）"
                          >
                            <Undo2 size={10} />
                            <span>撤销此轮修改</span>
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              void fetchProjectSnapshots();
                              setHistoryOpen(true);
                            }}
                            className="inline-flex items-center gap-1 px-2 py-0.5 rounded border border-blue-500/40 bg-blue-500/10 text-blue-600 dark:text-blue-300 hover:bg-blue-500/20 transition-colors"
                            title="展开顶部「历史还原」快照列表以还原到任意历史版本"
                          >
                            <History size={10} />
                            <span>历史快照</span>
                          </button>
                        </>
                      )}
                      {!isStreaming && (
                        <>
                          <button
                            type="button"
                            onClick={() => void regenerateAssistantMessage(msg.id, useFlowIrSchema)}
                            style={{ borderColor: 'var(--border-main)', backgroundColor: 'var(--bg-input)' }}
                            className="inline-flex items-center gap-1 px-2 py-0.5 rounded border hover:border-blue-500/50 hover:text-blue-400 transition-colors"
                            title="按当前上下文重新生成这条回答"
                          >
                            <RotateCcw size={10} />
                            <span>重新回答</span>
                          </button>
                          {(msg.meta?.interrupted || msg.meta?.error || msg.id === lastAssistantMsg?.id) && (
                            <button
                              type="button"
                              onClick={() => void continueInterruptedMessage(msg.id, useFlowIrSchema)}
                              className={`inline-flex items-center gap-1 px-2 py-0.5 rounded border transition-colors ${
                                msg.meta?.interrupted || msg.meta?.error
                                  ? 'border-amber-500/50 bg-amber-500/15 text-amber-300 hover:bg-amber-500/25 font-medium'
                                  : 'border-emerald-500/35 bg-emerald-500/10 text-emerald-400 hover:bg-emerald-500/20'
                              }`}
                              title="从中断位置无缝续写并恢复当前工程画布"
                            >
                              <Play size={10} />
                              <span>
                                {msg.meta?.interrupted || msg.meta?.error ? '继续完成 / 恢复工程' : '继续补充'}
                              </span>
                            </button>
                          )}
                        </>
                      )}
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>
                );
              })}
            </>
          );
        })()}

        {/* 流式临时气泡 */}
        {isStreaming && streamingUserMsg && (
          <div className="flex flex-col items-end">
            <div className="max-w-[94%] rounded-2xl px-3.5 py-2.5 text-xs leading-relaxed whitespace-pre-wrap rpa-user-bubble shadow-xs">
              {streamingUserMsg.meta?.selected_node_labels &&
                streamingUserMsg.meta.selected_node_labels.length > 0 && (
                  <div className="flex flex-wrap gap-1 mb-1.5">
                    <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded rpa-user-badge text-[10px]">
                      <Sparkles size={9} />
                      <span>
                        定向修改: {streamingUserMsg.meta.selected_node_labels.slice(0, 3).join('、')}
                        {streamingUserMsg.meta.selected_node_labels.length > 3
                          ? ` 等${streamingUserMsg.meta.selected_node_labels.length}项`
                          : ''}
                      </span>
                    </span>
                  </div>
                )}
              {streamingUserMsg.meta?.attachments && streamingUserMsg.meta.attachments.length > 0 && (
                <div className="flex flex-wrap gap-1.5 mb-1.5">
                  {streamingUserMsg.meta.attachments.map((att, idx) => (
                    <span
                      key={`${att.name}_${idx}`}
                      className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md rpa-user-badge text-[10px]"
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
                <div className="text-[11px] text-blue-400 font-medium flex items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5 min-w-0">
                    <span className="w-2 h-2 rounded-full bg-blue-400 animate-pulse shrink-0" />
                    <span className="truncate">{streamingStatusText}</span>
                  </div>
                  {activeTaskId && (
                    <span style={{ color: 'var(--text-muted)' }} className="font-mono text-[9px] shrink-0">
                      {activeTaskId}
                    </span>
                  )}
                </div>
              )}
              {streamingAssistantText && <MarkdownMessage content={streamingAssistantText} />}
            </div>
          </div>
        )}
        </div>

        {showScrollBottom && (
          <button
            type="button"
            onClick={handleScrollToBottom}
            style={{
              backgroundColor: 'var(--bg-surface)',
              borderColor: isStreaming ? 'rgba(59, 130, 246, 0.55)' : 'var(--border-main)',
              color: 'var(--text-primary)',
            }}
            className="absolute right-3 bottom-3 z-20 inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-full border shadow-lg text-[11px] font-medium hover:border-blue-500 hover:text-blue-400 transition-colors backdrop-blur-xs"
            title="一键跳转至最新对话底部"
          >
            {isStreaming && <span className="w-1.5 h-1.5 rounded-full bg-blue-400 animate-pulse shrink-0" />}
            <ArrowDown size={12} className="text-blue-400 shrink-0" />
            <span>{isStreaming ? '新输出 · 回到底部' : '回到底部'}</span>
          </button>
        )}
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
        {/* 上次中断恢复快捷条 */}
        {hasInterruptedLast && lastAssistantMsg && (
          <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 px-2.5 py-1.5 flex items-center justify-between gap-2 text-[11px]">
            <span className="text-amber-300 truncate">
              检测到上次输出未完整结束，可一键续写恢复工程
            </span>
            <div className="flex items-center gap-1.5 shrink-0">
              <button
                type="button"
                onClick={() => void continueInterruptedMessage(lastAssistantMsg.id, useFlowIrSchema)}
                className="px-2 py-0.5 rounded bg-amber-500 hover:bg-amber-400 text-slate-950 font-semibold inline-flex items-center gap-1"
              >
                <Play size={10} />
                <span>继续恢复</span>
              </button>
              <button
                type="button"
                onClick={() => void regenerateAssistantMessage(lastAssistantMsg.id, useFlowIrSchema)}
                style={{ borderColor: 'var(--border-main)', color: 'var(--text-secondary)' }}
                className="px-2 py-0.5 rounded border hover:border-blue-400 inline-flex items-center gap-1"
              >
                <RotateCcw size={10} />
                <span>重试</span>
              </button>
            </div>
          </div>
        )}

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

        {/* 编排器模式：高级指挥官 -> 低级执行者 双模型选择条 */}
        {executionMode === 'orchestrator' && (
          <div
            style={{
              backgroundColor: 'var(--bg-surface-alt)',
              borderColor: 'rgba(139, 92, 246, 0.35)',
            }}
            className="rounded-xl border px-2.5 py-2 space-y-1.5 text-[10px]"
          >
            <div className="flex items-center justify-between gap-2 flex-wrap">
              <span className="inline-flex items-center gap-1 font-semibold text-violet-300">
                <GitBranch size={11} />
                <span>编排器：指挥 → 执行</span>
              </span>
              <div className="flex items-center gap-2.5">
                <label
                  className="inline-flex items-center gap-1 cursor-pointer select-none text-[10px]"
                  style={{ color: 'var(--text-secondary)' }}
                  title="开启后：指挥官生成执行工单先暂停，由你确认或修改后再派发低级模型写代码"
                >
                  <input
                    type="checkbox"
                    checked={orchestratorRequireConfirm}
                    onChange={(e) => setOrchestratorRequireConfirm(e.target.checked)}
                    disabled={!project || isStreaming}
                    className="rounded border-violet-500/50 bg-transparent text-violet-500 focus:ring-0"
                  />
                  <span>先审工单</span>
                </label>
                {onOpenModelProviders && (
                  <button
                    type="button"
                    onClick={onOpenModelProviders}
                    className="text-violet-300 hover:text-white inline-flex items-center gap-0.5 underline-offset-2 hover:underline"
                    title="接入 DeepSeek / Qwen / Kimi 等外部低成本执行 API"
                  >
                    <KeyRound size={10} />
                    <span>API ({enabledProviders.length})</span>
                  </button>
                )}
              </div>
            </div>
            <div className="grid grid-cols-2 gap-1.5">
              <div className="min-w-0">
                <div style={{ color: 'var(--text-muted)' }} className="text-[9px] mb-0.5">
                  🎯 高级指挥者（出方案/发工单）
                </div>
                <select
                  value={plannerModel}
                  onChange={(e) => setPlannerModel(e.target.value)}
                  disabled={!project || isStreaming}
                  style={{
                    backgroundColor: 'var(--bg-input)',
                    borderColor: 'var(--border-main)',
                    color: 'var(--text-primary)',
                  }}
                  className="w-full rounded-lg border px-1.5 py-1 text-[10px] focus:outline-none focus:border-violet-500 truncate"
                >
                  <option value="" style={{ backgroundColor: 'var(--bg-surface)' }}>
                    默认高级模型 (跟随当前)
                  </option>
                  {renderModelOptionGroups()}
                </select>
              </div>
              <div className="min-w-0">
                <div style={{ color: 'var(--text-muted)' }} className="text-[9px] mb-0.5">
                  ⚙️ 低级执行者（写代码/Flow IR）
                </div>
                <select
                  value={workerModel}
                  onChange={(e) => setWorkerModel(e.target.value)}
                  disabled={!project || isStreaming}
                  style={{
                    backgroundColor: 'var(--bg-input)',
                    borderColor: 'var(--border-main)',
                    color: 'var(--text-primary)',
                  }}
                  className="w-full rounded-lg border px-1.5 py-1 text-[10px] focus:outline-none focus:border-emerald-500 truncate"
                >
                  <option value="" style={{ backgroundColor: 'var(--bg-surface)' }}>
                    请选择执行模型（如 Flash / DeepSeek）
                  </option>
                  {renderModelOptionGroups()}
                </select>
              </div>
            </div>
            {!workerModel && (
              <div className="text-[9px] text-amber-400">
                提示：尚未选定「低级执行者」，发送时将临时退回直接模式；建议选轻量模型或外部 API 省额度。
              </div>
            )}
          </div>
        )}

        {/* 现代化一体化输入卡片 */}
        <div
          style={{
            backgroundColor: 'var(--bg-input)',
            borderColor: isDragging ? '#3b82f6' : 'var(--border-main)',
          }}
          className="rounded-2xl border transition-all focus-within:border-blue-500/75 focus-within:ring-2 focus-within:ring-blue-500/15 overflow-hidden"
        >
          {/* 卡片顶部 0：画布框选定向修改范围条 */}
          {activeSelectionActive && (
            <div
              style={{ borderColor: 'var(--border-subtle)' }}
              className="px-2.5 py-1.5 border-b bg-violet-500/10 flex items-center justify-between gap-2 text-[11px]"
            >
              <div className="flex items-center gap-1.5 min-w-0 text-violet-300">
                <Sparkles size={12} className="text-violet-400 shrink-0" />
                <span className="truncate font-medium">
                  已框选 {nonStartSelectedIds.length} 个模块：
                  {(activeSelectionLabels.length > 0
                    ? activeSelectionLabels
                    : nonStartSelectedIds
                  )
                    .slice(0, 4)
                    .join('、')}
                  {nonStartSelectedIds.length > 4 ? ` 等` : ''}
                </span>
              </div>
              <button
                type="button"
                onClick={() => setAiSelectionScopeEnabled(false)}
                className="text-violet-300 hover:text-white p-0.5 rounded shrink-0"
                title="清除本轮框选定向范围（改为对当前画布整体对话）"
              >
                <X size={12} />
              </button>
            </div>
          )}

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
            disabled={!project || isStreaming || autopilotRunning || autoDevRunning}
            placeholder={
              activeSelectionActive
                ? `输入针对已框选 ${nonStartSelectedIds.length} 个模块的修改需求...`
                : chatSendMode === 'autopilot'
                  ? '可选：输入补充要求或附带文档后点「一条龙」（留空直接点将分析当前阶段自动推进）...'
                  : chatSendMode === 'auto_dev'
                    ? '可选：输入开发补充说明后点「续开发」（留空直接点将续写未完成子流程）...'
                    : '输入流程需求、粘贴截图 (Ctrl+V) 或拖拽文档...'
            }
            style={{ color: 'var(--text-primary)' }}
            className="w-full bg-transparent px-3 pt-2.5 pb-1.5 text-xs leading-relaxed focus:outline-none resize-none placeholder:opacity-60"
          />

          {/* 卡片底部操作栏：左侧 [附件/IR/编排/模型/API] · 右侧 [对话|续开发|一条龙 + 发送/停止] */}
          <div
            style={{ borderColor: 'var(--border-subtle)' }}
            className="px-2 pb-2 pt-1.5 border-t flex items-center justify-between gap-1.5 flex-wrap"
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
                }}
                className="h-7 p-0.5 rounded-lg border inline-flex items-center shrink-0"
                title="切换直接执行或高级指挥 -> 低级执行的编排器模式"
              >
                <button
                  type="button"
                  disabled={!project || isStreaming}
                  onClick={() => setExecutionMode('direct')}
                  className={`h-full px-1.5 rounded-md text-[10px] font-medium transition-colors ${
                    executionMode === 'direct'
                      ? 'bg-blue-600 text-white'
                      : 'text-gray-400 hover:text-gray-200'
                  }`}
                >
                  直接
                </button>
                <button
                  type="button"
                  disabled={!project || isStreaming}
                  onClick={() => setExecutionMode('orchestrator')}
                  className={`h-full px-1.5 rounded-md text-[10px] font-medium inline-flex items-center gap-0.5 transition-colors ${
                    executionMode === 'orchestrator'
                      ? 'bg-violet-600 text-white'
                      : 'text-gray-400 hover:text-gray-200'
                  }`}
                >
                  <GitBranch size={10} />
                  <span>编排</span>
                </button>
              </div>

              {executionMode === 'direct' && (
                <div
                  style={{
                    backgroundColor: 'var(--bg-surface)',
                    borderColor: 'var(--border-subtle)',
                    color: 'var(--text-secondary)',
                  }}
                  className="h-7 rounded-lg border px-1.5 flex items-center gap-1 min-w-0 flex-1 max-w-[230px]"
                  title="选择直接推理模型（支持本地 agy 与已保存外部 API）"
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
                    {renderModelOptionGroups()}
                  </select>
                </div>
              )}

              {onOpenModelProviders && (
                <button
                  type="button"
                  onClick={onOpenModelProviders}
                  disabled={isStreaming}
                  style={{ color: 'var(--text-secondary)' }}
                  className="w-7 h-7 rounded-lg hover:bg-violet-500/15 hover:text-violet-300 disabled:opacity-40 flex items-center justify-center shrink-0 transition-colors"
                  title="接入/管理自定义外部模型 API（首次保存后自动持久化）"
                >
                  <KeyRound size={13} />
                </button>
              )}
            </div>

            <div className="shrink-0 flex items-center gap-1.5">
              <div
                style={{
                  backgroundColor: 'var(--bg-surface)',
                  borderColor: 'var(--border-subtle)',
                }}
                className="h-7 p-0.5 rounded-lg border inline-flex items-center shrink-0"
                title="选择发送动作：单轮对话 / 续开发未完成子流程 / 智能阶段一条龙"
              >
                <button
                  type="button"
                  disabled={!project || isStreaming || autopilotRunning || autoDevRunning}
                  onClick={() => setChatSendMode('chat')}
                  className={`h-full px-1.5 rounded-md text-[10px] font-medium transition-colors ${
                    chatSendMode === 'chat'
                      ? 'bg-blue-600 text-white'
                      : 'text-gray-400 hover:text-gray-200'
                  }`}
                >
                  对话
                </button>
                <button
                  type="button"
                  disabled={!project || isStreaming || autopilotRunning || autoDevRunning}
                  onClick={() => setChatSendMode('auto_dev')}
                  className={`h-full px-1.5 rounded-md text-[10px] font-medium transition-colors ${
                    chatSendMode === 'auto_dev'
                      ? 'bg-emerald-600 text-white'
                      : 'text-gray-400 hover:text-gray-200'
                  }`}
                >
                  续开发
                </button>
                <button
                  type="button"
                  disabled={!project || isStreaming || autopilotRunning || autoDevRunning}
                  onClick={() => setChatSendMode('autopilot')}
                  className={`h-full px-1.5 rounded-md text-[10px] font-medium transition-colors ${
                    chatSendMode === 'autopilot'
                      ? 'bg-violet-600 text-white'
                      : 'text-gray-400 hover:text-gray-200'
                  }`}
                >
                  一条龙
                </button>
              </div>

              {isStreaming || autopilotRunning || autoDevRunning || isReactLoopRunning ? (
                <button
                  type="button"
                  onClick={() => {
                    if (autopilotRunning) {
                      void stopAutopilotPipeline();
                    } else if (autoDevRunning) {
                      stopAutoDev();
                    } else if (isReactLoopRunning) {
                      void stopCurrentAgentRun();
                    } else {
                      void cancelStreamingChat();
                    }
                  }}
                  className="h-7 px-2.5 rounded-lg bg-rose-600 hover:bg-rose-500 text-white text-[11px] font-medium inline-flex items-center gap-1 transition-colors"
                  title="立即中止当前任务"
                >
                  <Square size={11} />
                  <span>停止</span>
                </button>
              ) : chatSendMode === 'autopilot' ? (
                <button
                  type="button"
                  onClick={() => void handleSend()}
                  disabled={!project}
                  className="h-7 px-2.5 rounded-lg bg-violet-600 hover:bg-violet-500 disabled:opacity-35 text-white text-[11px] font-medium inline-flex items-center gap-1 transition-colors"
                  title="携带当前输入（如有）并分析阶段自动推进一条龙闭环"
                >
                  <Rocket size={12} />
                  <span>一条龙</span>
                </button>
              ) : chatSendMode === 'auto_dev' ? (
                <button
                  type="button"
                  onClick={() => void handleSend()}
                  disabled={!project}
                  className="h-7 px-2.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-35 text-white text-[11px] font-medium inline-flex items-center gap-1 transition-colors"
                  title="携带当前输入（如有）并继续开发未完成子流程"
                >
                  <Zap size={12} />
                  <span>续开发</span>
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
