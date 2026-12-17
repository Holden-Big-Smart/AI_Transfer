// src/store/useRpaStore.ts
import { create } from 'zustand';
import { rpaApi } from '../utils/rpaApi';
import {
  normalizeSubflowName,
  type CompileResult,
  type DecompileResult,
  type HardcodeWarning,
  type RpaAutonomyMode,
  type RpaBridgeStatus,
  type RpaChatAttachmentInput,
  type RpaChatMessage,
  type RpaClientAgentInfo,
  type RpaConfigItem,
  type RpaConfigKind,
  type RpaConsoleAssetsTodo,
  type RpaCustomModelProvider,
  type RpaEngineMode,
  type RpaEnvProbeReport,
  type RpaExecutionMode,
  type RpaFetchStudioLogResponse,
  type RpaKbAsset,
  type RpaKbLayer,
  type RpaKbStatus,
  type RpaMainFlow,
  type RpaModuleItem,
  type RpaProjectDetail,
  type RpaProjectSnapshotSummary,
  type RpaProjectSummary,
  type RpaQualityCheckResult,
  type RpaReactLoopEvent,
  type RpaRefDocItem,
  type RpaRequirementsLedger,
  type RpaRunEngine,
  type RpaRunOnAgentResponse,
  type RpaRunRecord,
  type RpaSitExecutionRecord,
  type RpaStage,
  type RpaStudioReloadMode,
  type RpaStudioRunMode,
  type RpaSubflowIr,
  type RpaSubflowItem,
  type RpaSubflowParamContract,
  type RpaSyncToAgentResponse,
  type RpaUiElementItem,
  type SensitiveFinding,
} from '../types/rpa';

export interface PendingSensitiveConfirm {
  message: string;
  attachments: RpaChatAttachmentInput[];
  findings: SensitiveFinding[];
  promptHint: string;
  useFlowIrSchema: boolean;
  selectedNodeIds?: string[];
}

export interface AutoDevProgressState {
  currentIndex: number;
  total: number;
  currentSubflowId: string;
  currentName: string;
}

interface RpaStoreState {
  projects: RpaProjectSummary[];
  isLoadingProjects: boolean;
  projectsError: string | null;

  activeProjectId: string;
  detail: RpaProjectDetail | null;
  isLoadingDetail: boolean;
  detailError: string | null;

  activeCanvasMode: 'main' | 'subflow';
  activeSubflowId: string;
  selectedNodeIds: string[];
  canvasRenderNonce: number;
  aiSelectionScopeEnabled: boolean;
  chatFocusToken: number;
  decompileWarnings: HardcodeWarning[];
  lastDecompileStats: DecompileResult['stats'] | null;

  autoDevMode: boolean;
  autoDevRunning: boolean;
  autoDevProgress: AutoDevProgressState | null;

  bridgeStatus: RpaBridgeStatus | null;
  clientAgents: RpaClientAgentInfo[];
  selectedAgentId: string;
  isProbingEnv: boolean;
  isSyncingToAgent: boolean;
  lastProbeScreenshot: string;
  runRecords: RpaRunRecord[];
  isRunningOnAgent: boolean;
  runAbortController: AbortController | null;
  isStoppingAgentRun: boolean;
  isPrecompiling: boolean;
  lastPrecompileReport: RpaQualityCheckResult | null;
  isReactLoopRunning: boolean;
  reactLoopEvents: RpaReactLoopEvent[];
  reactAbortController: AbortController | null;
  sitExecutions: RpaSitExecutionRecord[];
  isRunningSitSuite: boolean;
  engineMode: RpaEngineMode;
  selectedModel: string;
  executionMode: RpaExecutionMode;
  plannerModel: string;
  workerModel: string;
  orchestratorRequireConfirm: boolean;
  modelProviders: RpaCustomModelProvider[];
  isLoadingProviders: boolean;

  kbLearnModalToken: number;
  openKbLearnModal: () => void;

  isStreaming: boolean;
  activeTaskId: string | null;
  streamingStatusText: string;
  streamingAssistantText: string;
  streamingUserMsg: RpaChatMessage | null;
  pendingConfirm: PendingSensitiveConfirm | null;
  chatAbortController: AbortController | null;

  compileResult: CompileResult | null;
  compileCopied: boolean;

  kbAssets: RpaKbAsset[];
  isLoadingKb: boolean;
  refDocs: RpaRefDocItem[];
  isLoadingRefDocs: boolean;
  consoleAssetsTodo: RpaConsoleAssetsTodo | null;

  toast: { type: 'ok' | 'err'; text: string } | null;
  showToast: (type: 'ok' | 'err', text: string) => void;

  fetchBridgeStatus: (refresh?: boolean) => Promise<void>;
  fetchClientAgents: () => Promise<void>;
  setSelectedAgentId: (agentId: string) => void;
  runProjectEnvProbe: (options?: {
    agentId?: string;
    targetApps?: string[];
    targetPaths?: string[];
    captureScreenshot?: boolean;
  }) => Promise<RpaEnvProbeReport | null>;
  syncCurrentProjectToAgent: (options?: {
    agentId?: string;
    targetDir?: string;
    preserveConfig?: boolean;
    forceWhenStudioRunning?: boolean;
    autoReloadStudio?: boolean;
    openStudioAfter?: boolean;
  }) => Promise<RpaSyncToAgentResponse | null>;
  fetchRunRecords: (projectId?: string) => Promise<void>;
  runCurrentProjectOnAgent: (options?: {
    agentId?: string;
    targetDir?: string;
    entryFlow?: string;
    timeoutSeconds?: number;
    preserveConfig?: boolean;
    forceWhenStudioRunning?: boolean;
    autoReloadStudio?: boolean;
    requireDraftMail?: boolean;
    runEngine?: RpaRunEngine;
    studioRunMode?: RpaStudioRunMode;
  }) => Promise<RpaRunOnAgentResponse | null>;
  startReactAutoFixLoop: (options?: {
    agentId?: string;
    targetDir?: string;
    entryFlow?: string;
    maxRounds?: number;
    timeoutSeconds?: number;
    forceWhenStudioRunning?: boolean;
    autoReloadStudio?: boolean;
    requireDraftMail?: boolean;
    runEngine?: RpaRunEngine;
    studioRunMode?: RpaStudioRunMode;
  }) => Promise<void>;
  stopReactAutoFixLoop: () => void;
  stopCurrentAgentRun: () => Promise<void>;
  runPrecompileCheck: () => Promise<RpaQualityCheckResult | null>;
  clearPrecompileReport: () => void;
  fetchSitExecutions: (projectId?: string) => Promise<void>;
  runCurrentProjectSitSuite: (options?: {
    agentId?: string;
    targetDir?: string;
    caseScope?: 'all_subflows' | 'main_only';
    timeoutSeconds?: number;
    requireDraftMail?: boolean;
    collectOutlookDrafts?: boolean;
    captureFinalScreenshot?: boolean;
    forceWhenStudioRunning?: boolean;
    autoReloadStudio?: boolean;
    runEngine?: RpaRunEngine;
  }) => Promise<RpaSitExecutionRecord | null>;
  loadConsoleAssetsTodo: () => Promise<RpaConsoleAssetsTodo | null>;
  fetchLatestStudioLog: (options?: {
    agentId?: string;
    entryFlow?: string;
    captureScreenshot?: boolean;
  }) => Promise<RpaFetchStudioLogResponse | null>;
  loadRefDocs: () => Promise<void>;
  importRefDoc: (payload: {
    source_key?: string;
    title: string;
    doc_type?: string;
    version?: string;
    filename?: string;
    content_base64?: string;
    content_text?: string;
  }) => Promise<RpaRefDocItem | null>;
  deleteRefDoc: (docId: string) => Promise<void>;
  downloadBackfilledSitXlsx: () => Promise<void>;
  downloadClientAgentPackage: () => Promise<void>;
  fetchProjects: (autoSelectFirst?: boolean) => Promise<void>;
  selectProject: (projectId: string, options?: { silent?: boolean; forceFresh?: boolean }) => Promise<void>;
  refreshCanvasFromServer: () => Promise<void>;
  attachActiveTaskIfRunning: (projectId: string) => Promise<void>;
  createProject: (name: string, description: string, proDir: string) => Promise<void>;
  deleteProject: (projectId: string) => Promise<void>;
  updateProjectMeta: (patch: {
    name?: string;
    description?: string;
    pro_dir?: string;
    stage?: RpaStage;
    requirements_ledger?: RpaRequirementsLedger;
    main_flow?: RpaMainFlow;
    target_agent_id?: string;
    autonomy_mode?: RpaAutonomyMode;
    config_filename?: string;
    run_engine?: RpaRunEngine;
    studio_reload_mode?: RpaStudioReloadMode;
    reset_conversation?: boolean;
  }) => Promise<void>;

  enterMainCanvas: () => void;
  enterSubflowCanvas: (subflowId: string) => void;
  setActiveSubflowId: (id: string) => void;
  setSelectedNodeIds: (ids: string[]) => void;
  setAiSelectionScopeEnabled: (enabled: boolean) => void;
  triggerAiModifySelection: () => void;
  setEngineMode: (mode: RpaEngineMode) => void;
  setSelectedModel: (model: string) => void;
  setExecutionMode: (mode: RpaExecutionMode) => void;
  setPlannerModel: (model: string) => void;
  setWorkerModel: (model: string) => void;
  setOrchestratorRequireConfirm: (enabled: boolean) => void;
  fetchModelProviders: () => Promise<void>;
  setAutoDevMode: (enabled: boolean) => void;
  stopAutoDev: () => void;
  startAutoDevQueue: (options?: { afterSubflowId?: string; onlyDraft?: boolean }) => Promise<void>;

  saveMainFlow: (mainFlow: RpaMainFlow, silent?: boolean, syncSubflows?: boolean) => Promise<void>;
  saveSubflowIr: (subflowId: string, flowIr: RpaSubflowIr, silent?: boolean) => Promise<void>;
  updateSubflowContract: (
    subflowId: string,
    patch: {
      name?: string;
      layer_code?: string;
      description?: string;
      inputs?: RpaSubflowParamContract[];
      outputs?: RpaSubflowParamContract[];
    }
  ) => Promise<void>;
  toggleSubflowAcceptance: (subflow: RpaSubflowItem) => Promise<void>;
  createSubflow: (
    layerCode: string,
    name: string,
    extra?: { description?: string; inputs?: RpaSubflowParamContract[]; outputs?: RpaSubflowParamContract[] }
  ) => Promise<void>;
  deleteSubflow: (subflowId: string) => Promise<void>;

  upsertConfig: (payload: {
    kind: RpaConfigKind;
    section: string;
    key_name: string;
    default_value: string;
    var_type: string;
    description: string;
  }) => Promise<void>;
  deleteConfig: (configId: string) => Promise<void>;

  upsertModule: (payload: { filename: string; summary: string; code: string }) => Promise<RpaModuleItem>;
  deleteModule: (moduleId: string) => Promise<void>;

  createUiElement: (payload: {
    name: string;
    process_name: string;
    window_class: string;
    window_title: string;
    control_path: unknown;
    notes: string;
  }) => Promise<void>;
  deleteUiElement: (elementId: string) => Promise<void>;
  insertUiaNodeToActiveSubflow: (
    el: RpaUiElementItem,
    actionType: 'uia_click' | 'uia_gettext'
  ) => Promise<void>;

  compileSelectionToClipboard: (strictHardcode?: boolean) => Promise<void>;
  copySubflowNameAndFlowCopy: (subflowId: string) => Promise<boolean>;
  copyModuleNameAndCode: (filenameOrBare: string) => Promise<boolean>;
  syncedManifestKeys: Record<string, boolean>;
  toggleSyncManifestItem: (key: string) => void;
  markSyncManifestAllDone: (keys: string[]) => void;
  snapshots: RpaProjectSnapshotSummary[];
  isRestoringSnapshot: boolean;
  fetchProjectSnapshots: (projectId?: string) => Promise<void>;
  restoreProjectSnapshot: (snapshotId: string) => Promise<boolean>;
  deduplicateCurrentProjectSubflows: () => Promise<boolean>;
  exportCurrentProjectBundle: () => Promise<void>;
  exportCurrentProjectDeliveryZip: () => Promise<void>;
  exportCurrentProjectIsearchZip: () => Promise<void>;
  importProjectBundleFile: (
    bundle: Record<string, unknown>,
    nameOverride?: string
  ) => Promise<void>;
  closeCompileModal: () => void;
  decompileAndApplyFlowCopy: (flowCopy: Record<string, unknown>) => Promise<DecompileResult | null>;

  sendChat: (options: {
    message: string;
    attachments?: RpaChatAttachmentInput[];
    confirmed?: boolean;
    useFlowIrSchema?: boolean;
    resetConversation?: boolean;
    mode?: 'normal' | 'regenerate' | 'continue';
    targetMessageId?: string;
    selectedNodeIds?: string[];
    autoTriggered?: boolean;
    overrideProjectId?: string;
    overrideCanvasScope?: 'main' | 'subflow';
    overrideSubflowId?: string;
    overrideStage?: RpaStage;
    approvedPlanBrief?: string;
    orchestratorRequireConfirm?: boolean;
  }) => Promise<boolean>;
  approveOrchestratorPlan: (brief: string, useFlowIrSchema?: boolean) => Promise<boolean>;
  regenerateAssistantMessage: (assistantMsgId: string, useFlowIrSchema?: boolean) => Promise<boolean>;
  continueInterruptedMessage: (assistantMsgId?: string, useFlowIrSchema?: boolean) => Promise<boolean>;
  dismissPendingConfirm: () => void;
  cancelStreamingChat: () => Promise<void>;
  clearChatHistory: () => Promise<void>;

  fetchKbAssets: (params?: { layer?: RpaKbLayer | ''; status?: RpaKbStatus | ''; q?: string }) => Promise<void>;
  applyKbAssetToProject: (
    assetId: string,
    options?: { createNewSubflow?: boolean }
  ) => Promise<Record<string, unknown> | null>;
}

const LAST_PROJ_KEY = 'rpa_last_active_project_id';
const SELECTED_MODEL_KEY = 'rpa_selected_model';
const EXECUTION_MODE_KEY = 'rpa_execution_mode';
const PLANNER_MODEL_KEY = 'rpa_planner_model';
const WORKER_MODEL_KEY = 'rpa_worker_model';
const ORCHESTRATOR_CONFIRM_KEY = 'rpa_orchestrator_require_confirm';
const VIEW_STATE_KEY_PREFIX = 'rpa_view_state_';
const AUTO_DEV_MODE_KEY = 'rpa_auto_dev_mode';
const SYNCED_MANIFEST_STORAGE_KEY = 'rpa_synced_manifest_v1';

function readInitialSyncedManifestKeys(): Record<string, boolean> {
  try {
    const raw = localStorage.getItem(SYNCED_MANIFEST_STORAGE_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw) as unknown;
    if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
      return parsed as Record<string, boolean>;
    }
    return {};
  } catch {
    return {};
  }
}

function persistSyncedManifestKeys(map: Record<string, boolean>): void {
  try {
    const entries = Object.entries(map).filter(([, v]) => Boolean(v));
    const trimmed = entries.slice(-400);
    localStorage.setItem(SYNCED_MANIFEST_STORAGE_KEY, JSON.stringify(Object.fromEntries(trimmed)));
  } catch {
    // ignore storage quota error
  }
}

function triggerBlobDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.style.display = 'none';
  a.rel = 'noopener';
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  window.setTimeout(() => {
    a.remove();
    URL.revokeObjectURL(url);
  }, 10000);
}

function readInitialExecutionMode(): RpaExecutionMode {
  try {
    return localStorage.getItem(EXECUTION_MODE_KEY) === 'orchestrator' ? 'orchestrator' : 'direct';
  } catch {
    return 'direct';
  }
}

function readInitialOrchestratorConfirm(): boolean {
  try {
    return localStorage.getItem(ORCHESTRATOR_CONFIRM_KEY) === 'true';
  } catch {
    return false;
  }
}

function readInitialAutoDevMode(): boolean {
  try {
    return localStorage.getItem(AUTO_DEV_MODE_KEY) === 'true';
  } catch {
    return false;
  }
}

function getOrderedSubflowsForAutoDev(detail: RpaProjectDetail): RpaSubflowItem[] {
  const sfs = detail.subflows || [];
  if (sfs.length <= 1) return sfs;
  const sfById = new Map(sfs.map((s) => [s.id, s]));
  const mf = detail.project.main_flow;
  const edges = Array.isArray(mf?.edges) ? mf.edges : [];
  const adj = new Map<string, string[]>();
  for (const e of edges) {
    const src = String(e.source || e.source_subflow_id || '');
    const tgt = String(e.target || e.target_subflow_id || '');
    if (!src || !tgt) continue;
    const arr = adj.get(src) || [];
    arr.push(tgt);
    adj.set(src, arr);
  }
  const visitedNodes = new Set<string>(['start']);
  const queue: string[] = ['start'];
  const orderedSfs: RpaSubflowItem[] = [];
  const seenSf = new Set<string>();
  while (queue.length > 0) {
    const curr = queue.shift() || '';
    const nextList = adj.get(curr) || [];
    for (const nxt of nextList) {
      if (sfById.has(nxt) && !seenSf.has(nxt)) {
        seenSf.add(nxt);
        const sfItem = sfById.get(nxt);
        if (sfItem) orderedSfs.push(sfItem);
      }
      if (!visitedNodes.has(nxt)) {
        visitedNodes.add(nxt);
        queue.push(nxt);
      }
    }
  }
  for (const sf of sfs) {
    if (!seenSf.has(sf.id)) {
      orderedSfs.push(sf);
    }
  }
  return orderedSfs;
}

function readSavedViewState(projectId: string): { canvasMode?: 'main' | 'subflow'; subflowId?: string } {
  if (!projectId) return {};
  try {
    const raw = localStorage.getItem(`${VIEW_STATE_KEY_PREFIX}${projectId}`);
    if (!raw) return {};
    const obj = JSON.parse(raw) as { canvasMode?: string; subflowId?: string };
    return {
      canvasMode: obj.canvasMode === 'subflow' ? 'subflow' : 'main',
      subflowId: typeof obj.subflowId === 'string' ? obj.subflowId : undefined,
    };
  } catch {
    return {};
  }
}

function writeSavedViewState(projectId: string, canvasMode: 'main' | 'subflow', subflowId: string): void {
  if (!projectId) return;
  try {
    localStorage.setItem(
      `${VIEW_STATE_KEY_PREFIX}${projectId}`,
      JSON.stringify({ canvasMode, subflowId })
    );
  } catch {
    // ignore storage errors
  }
}

export const useRpaStore = create<RpaStoreState>((set, get) => ({
  projects: [],
  isLoadingProjects: false,
  projectsError: null,

  activeProjectId: localStorage.getItem(LAST_PROJ_KEY) || '',
  detail: null,
  isLoadingDetail: false,
  detailError: null,

  activeCanvasMode: 'main',
  activeSubflowId: '',
  selectedNodeIds: [],
  canvasRenderNonce: 0,
  aiSelectionScopeEnabled: true,
  chatFocusToken: 0,
  decompileWarnings: [],
  lastDecompileStats: null,

  autoDevMode: readInitialAutoDevMode(),
  autoDevRunning: false,
  autoDevProgress: null,

  bridgeStatus: null,
  clientAgents: [],
  selectedAgentId: '',
  isProbingEnv: false,
  isSyncingToAgent: false,
  lastProbeScreenshot: '',
  runRecords: [],
  isRunningOnAgent: false,
  runAbortController: null,
  isStoppingAgentRun: false,
  isPrecompiling: false,
  lastPrecompileReport: null,
  isReactLoopRunning: false,
  reactLoopEvents: [],
  reactAbortController: null,
  sitExecutions: [],
  isRunningSitSuite: false,
  engineMode: 'auto',
  selectedModel: localStorage.getItem(SELECTED_MODEL_KEY) || '',
  executionMode: readInitialExecutionMode(),
  plannerModel: localStorage.getItem(PLANNER_MODEL_KEY) || '',
  workerModel: localStorage.getItem(WORKER_MODEL_KEY) || '',
  orchestratorRequireConfirm: readInitialOrchestratorConfirm(),
  modelProviders: [],
  isLoadingProviders: false,
  kbLearnModalToken: 0,
  openKbLearnModal: () => set((s) => ({ kbLearnModalToken: s.kbLearnModalToken + 1 })),

  isStreaming: false,
  activeTaskId: null,
  streamingStatusText: '',
  streamingAssistantText: '',
  streamingUserMsg: null,
  pendingConfirm: null,
  chatAbortController: null,

  compileResult: null,
  compileCopied: false,
  syncedManifestKeys: readInitialSyncedManifestKeys(),
  snapshots: [],
  isRestoringSnapshot: false,

  kbAssets: [],
  isLoadingKb: false,
  refDocs: [],
  isLoadingRefDocs: false,
  consoleAssetsTodo: null,

  toast: null,
  showToast: (type, text) => {
    set({ toast: { type, text } });
    window.setTimeout(() => {
      set((s) => (s.toast?.text === text ? { toast: null } : s));
    }, 3600);
  },

  fetchBridgeStatus: async (refresh = false) => {
    try {
      const status = await rpaApi.getBridgeStatus(refresh);
      set({ bridgeStatus: status });
      if (refresh) {
        window.setTimeout(() => {
          void rpaApi
            .getBridgeStatus(false)
            .then((latest) => set({ bridgeStatus: latest }))
            .catch(() => undefined);
        }, 1800);
      }
    } catch {
      // ignore polling hiccup
    }
  },

  fetchClientAgents: async () => {
    try {
      const { agents } = await rpaApi.listClientAgents();
      const list = Array.isArray(agents) ? agents : [];
      const curSelected = get().selectedAgentId;
      const projTarget = get().detail?.project.target_agent_id || '';
      const stillOnline = list.some((a) => a.agent_id === curSelected);
      const nextSelected = stillOnline
        ? curSelected
        : list.find((a) => a.agent_id === projTarget)?.agent_id || list[0]?.agent_id || '';
      set({ clientAgents: list, selectedAgentId: nextSelected });
    } catch {
      // ignore polling hiccup
    }
  },

  setSelectedAgentId: (agentId) => {
    set({ selectedAgentId: agentId });
  },

  runProjectEnvProbe: async (options) => {
    const detail = get().detail;
    if (!detail) return null;
    const agentId = options?.agentId || get().selectedAgentId || detail.project.target_agent_id || undefined;
    set({ isProbingEnv: true });
    try {
      const res = await rpaApi.runProjectEnvProbe(detail.project.id, {
        agent_id: agentId,
        target_apps: options?.targetApps || [],
        target_paths: options?.targetPaths || [],
        capture_screenshot: Boolean(options?.captureScreenshot),
      });
      const shotUrl =
        res.screenshot?.ok && res.screenshot.image_base64
          ? `data:${res.screenshot.mime_type || 'image/jpeg'};base64,${res.screenshot.image_base64}`
          : '';
      set((s) => ({
        isProbingEnv: false,
        selectedAgentId: res.agent_id || s.selectedAgentId,
        lastProbeScreenshot: shotUrl || s.lastProbeScreenshot,
        detail: s.detail
          ? {
              ...s.detail,
              project: {
                ...s.detail.project,
                target_agent_id: res.agent_id,
                env_probe_report: res.report,
              },
            }
          : null,
      }));
      const checks = res.report?.summary_checks || [];
      const warns = checks.filter((c) => c.status !== 'ok').length;
      get().showToast(
        'ok',
        `目标客户机环境探测完成（${checks.length - warns}/${checks.length} 项就绪${warns > 0 ? `，${warns} 项待核对` : ''}）`
      );
      return res.report;
    } catch (err) {
      set({ isProbingEnv: false });
      get().showToast('err', err instanceof Error ? err.message : '客户机环境探测失败');
      return null;
    }
  },

  syncCurrentProjectToAgent: async (options) => {
    const detail = get().detail;
    if (!detail) return null;
    const agentId = options?.agentId || get().selectedAgentId || detail.project.target_agent_id || undefined;
    set({ isSyncingToAgent: true });
    try {
      const res = await rpaApi.syncProjectToAgent(detail.project.id, {
        agent_id: agentId,
        target_dir: options?.targetDir || detail.project.pro_dir,
        preserve_config: options?.preserveConfig ?? true,
        force_when_studio_running: Boolean(options?.forceWhenStudioRunning),
        auto_reload_studio: options?.autoReloadStudio,
        open_studio_after: Boolean(options?.openStudioAfter),
      });
      set({ isSyncingToAgent: false });
      if (res.ok) {
        get().showToast(
          'ok',
          `已直推 ${res.written_files || 0} 个原生工程文件到客户机 ${res.target_dir || ''}${res.studio_opened ? '，已拉起设计器' : ''}`
        );
      } else {
        get().showToast('err', res.message || '直推工程失败');
      }
      return res;
    } catch (err) {
      set({ isSyncingToAgent: false });
      get().showToast('err', err instanceof Error ? err.message : '直推工程至客户机失败');
      return null;
    }
  },

  fetchRunRecords: async (projectId) => {
    const pid = projectId || get().detail?.project.id || get().activeProjectId;
    if (!pid) return;
    try {
      const res = await rpaApi.listRunRecords(pid, 20);
      set({ runRecords: Array.isArray(res.records) ? res.records : [] });
    } catch {
      // ignore initial load error
    }
  },

  runCurrentProjectOnAgent: async (options) => {
    const detail = get().detail;
    if (!detail) return null;
    const agentId = options?.agentId || get().selectedAgentId || detail.project.target_agent_id || undefined;
    const controller = new AbortController();
    set({ isRunningOnAgent: true, runAbortController: controller });
    try {
      const res = await rpaApi.runProjectOnAgent(
        detail.project.id,
        {
          agent_id: agentId,
          target_dir: options?.targetDir,
          entry_flow: options?.entryFlow || 'Main',
          timeout_seconds: options?.timeoutSeconds ?? 120,
          preserve_config: options?.preserveConfig ?? true,
          force_when_studio_running: options?.forceWhenStudioRunning ?? false,
          auto_reload_studio: options?.autoReloadStudio,
          require_draft_mail: options?.requireDraftMail ?? true,
          run_engine: options?.runEngine,
          studio_run_mode: options?.studioRunMode || 'auto',
        },
        controller.signal
      );
      set((s) => ({
        isRunningOnAgent: false,
        runAbortController: null,
        runRecords: res.record ? [res.record, ...s.runRecords.filter((r) => r.id !== res.record?.id)].slice(0, 30) : s.runRecords,
      }));
      if (res.ok) {
        get().showToast('ok', `实机试跑通过（入口: ${options?.entryFlow || 'Main'}）`);
      } else {
        get().showToast('err', res.message || '实机试跑失败，请查看运行日志与 Traceback');
      }
      return res;
    } catch (err) {
      const aborted = err instanceof Error && err.name === 'AbortError';
      set({ isRunningOnAgent: false, runAbortController: null });
      if (aborted) {
        get().showToast('ok', '已停止本次实机试跑');
        void get().fetchRunRecords(detail.project.id);
      } else {
        get().showToast('err', err instanceof Error ? err.message : '实机试跑调用失败');
      }
      return null;
    }
  },

  startReactAutoFixLoop: async (options) => {
    const detail = get().detail;
    if (!detail || get().isReactLoopRunning) return;
    const controller = new AbortController();
    const agentId = options?.agentId || get().selectedAgentId || detail.project.target_agent_id || undefined;
    set({
      isReactLoopRunning: true,
      reactLoopEvents: [],
      reactAbortController: controller,
    });
    try {
      await rpaApi.streamProjectReactLoop(
        detail.project.id,
        {
          agent_id: agentId,
          target_dir: options?.targetDir,
          entry_flow: options?.entryFlow || 'Main',
          max_rounds: options?.maxRounds ?? 3,
          timeout_seconds: options?.timeoutSeconds ?? 120,
          force_when_studio_running: options?.forceWhenStudioRunning ?? false,
          auto_reload_studio: options?.autoReloadStudio,
          require_draft_mail: options?.requireDraftMail ?? true,
          run_engine: options?.runEngine,
          studio_run_mode: options?.studioRunMode || 'auto',
          engine: get().engineMode,
          model: get().selectedModel || undefined,
        },
        (evt) => {
          set((s) => {
            // 将连续 ai_delta 合并到上一条 ai_delta 项中避免列表爆炸
            const prev = s.reactLoopEvents;
            if (evt.type === 'ai_delta' && prev.length > 0 && prev[prev.length - 1].type === 'ai_delta' && prev[prev.length - 1].round_no === evt.round_no) {
              const last = prev[prev.length - 1];
              const merged: RpaReactLoopEvent = {
                ...last,
                content: `${last.content || ''}${evt.content || ''}`,
              };
              return { reactLoopEvents: [...prev.slice(0, -1), merged] };
            }
            const nextRecords =
              evt.type === 'run_result' && evt.record
                ? [evt.record, ...s.runRecords.filter((r) => r.id !== evt.record?.id)].slice(0, 30)
                : s.runRecords;
            return {
              reactLoopEvents: [...prev, evt],
              runRecords: nextRecords,
            };
          });
          if (evt.type === 'patched') {
            void get().selectProject(detail.project.id, { silent: true, forceFresh: true });
            void get().fetchProjectSnapshots(detail.project.id);
          } else if (evt.type === 'react_done') {
            get().showToast(evt.status === 'SUCCESS' ? 'ok' : 'err', evt.message || 'ReAct 闭环结束');
          } else if (evt.type === 'react_blocked' || evt.type === 'react_error') {
            get().showToast('err', evt.message || 'ReAct 闭环中断');
          }
        },
        controller.signal
      );
      set({ isReactLoopRunning: false, reactAbortController: null });
      await get().selectProject(detail.project.id, { silent: true, forceFresh: true });
      void get().fetchRunRecords(detail.project.id);
    } catch (err) {
      const aborted = err instanceof Error && err.name === 'AbortError';
      set({ isReactLoopRunning: false, reactAbortController: null });
      if (aborted) {
        get().showToast('ok', '已手动停止 ReAct 自动修复循环');
      } else {
        get().showToast('err', err instanceof Error ? err.message : 'ReAct 自动修复循环异常');
      }
    }
  },

  stopReactAutoFixLoop: () => {
    const ctrl = get().reactAbortController;
    if (ctrl) {
      ctrl.abort();
    }
    const detail = get().detail;
    if (detail) {
      const agentId = get().selectedAgentId || detail.project.target_agent_id || undefined;
      void rpaApi.stopProjectAgentRun(detail.project.id, { agent_id: agentId, force_kill_executor: true }).catch(() => undefined);
    }
    set({ isReactLoopRunning: false, reactAbortController: null });
  },

  stopCurrentAgentRun: async () => {
    const detail = get().detail;
    if (!detail) return;
    const agentId = get().selectedAgentId || detail.project.target_agent_id || undefined;
    set({ isStoppingAgentRun: true });
    try {
      await rpaApi.stopProjectAgentRun(detail.project.id, {
        agent_id: agentId,
        force_kill_executor: true,
      });
    } catch {
      // ignore if agent already finished or offline; still abort local HTTP streams
    } finally {
      const runCtrl = get().runAbortController;
      if (runCtrl) runCtrl.abort();
      const reactCtrl = get().reactAbortController;
      if (reactCtrl) reactCtrl.abort();
      set({
        isRunningOnAgent: false,
        runAbortController: null,
        isReactLoopRunning: false,
        reactAbortController: null,
        isStoppingAgentRun: false,
      });
      get().showToast('ok', '已下发强制停止指令并终止当前试跑');
      void get().fetchRunRecords(detail.project.id);
    }
  },

  runPrecompileCheck: async () => {
    const detail = get().detail;
    if (!detail) return null;
    set({ isPrecompiling: true });
    try {
      const res = await rpaApi.precompileCheckProject(detail.project.id);
      set({ isPrecompiling: false, lastPrecompileReport: res.quality_check });
      if (res.quality_check.passed) {
        get().showToast('ok', '预编译与全量图/Python 3.8 语法检查通过');
      } else {
        get().showToast(
          'err',
          `预编译发现 ${res.quality_check.error_count} 个错误 / ${res.quality_check.warning_count} 个告警`
        );
      }
      return res.quality_check;
    } catch (err) {
      set({ isPrecompiling: false });
      get().showToast('err', err instanceof Error ? err.message : '预编译检查失败');
      return null;
    }
  },

  clearPrecompileReport: () => set({ lastPrecompileReport: null }),

  fetchSitExecutions: async (projectId) => {
    const pid = projectId || get().detail?.project.id || get().activeProjectId;
    if (!pid) return;
    try {
      const res = await rpaApi.listSitExecutions(pid, 10);
      set({ sitExecutions: Array.isArray(res.executions) ? res.executions : [] });
    } catch {
      // ignore load error
    }
  },

  runCurrentProjectSitSuite: async (options) => {
    const detail = get().detail;
    if (!detail) return null;
    const agentId = options?.agentId || get().selectedAgentId || detail.project.target_agent_id || undefined;
    set({ isRunningSitSuite: true });
    try {
      const res = await rpaApi.runProjectSitSuite(detail.project.id, {
        agent_id: agentId,
        target_dir: options?.targetDir,
        case_scope: options?.caseScope || 'all_subflows',
        timeout_seconds: options?.timeoutSeconds ?? 120,
        require_draft_mail: options?.requireDraftMail ?? true,
        collect_outlook_drafts: options?.collectOutlookDrafts ?? true,
        capture_final_screenshot: options?.captureFinalScreenshot ?? true,
        force_when_studio_running: options?.forceWhenStudioRunning ?? false,
        auto_reload_studio: options?.autoReloadStudio,
        run_engine: options?.runEngine,
      });
      const execObj = res.execution || null;
      set((s) => ({
        isRunningSitSuite: false,
        sitExecutions: execObj
          ? [execObj, ...s.sitExecutions.filter((x) => x.id !== execObj.id)].slice(0, 15)
          : s.sitExecutions,
      }));
      void get().fetchRunRecords(detail.project.id);
      if (res.ok) {
        get().showToast('ok', res.message || 'SIT 自动化测试与实机取证全部通过');
      } else {
        get().showToast('err', res.message || 'SIT 测试存在失败或阻断项');
      }
      return execObj;
    } catch (err) {
      set({ isRunningSitSuite: false });
      get().showToast('err', err instanceof Error ? err.message : 'SIT 自动化测试调度失败');
      return null;
    }
  },

  downloadBackfilledSitXlsx: async () => {
    const detail = get().detail;
    if (!detail) return;
    try {
      const res = await rpaApi.exportProjectManual(detail.project.id, {
        manual_type: 'sit',
        save_to_notes: false,
        include_module_code_pages: false,
        include_docx: false,
        include_xlsx: true,
      });
      if (!res.xlsx_base64) {
        get().showToast('err', '未生成 SIT Excel 文件');
        return;
      }
      const binStr = atob(res.xlsx_base64);
      const bytes = new Uint8Array(binStr.length);
      for (let i = 0; i < binStr.length; i++) {
        bytes[i] = binStr.charCodeAt(i);
      }
      const blob = new Blob([bytes], {
        type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
      });
      triggerBlobDownload(blob, res.xlsx_filename || `${detail.project.name}_SIT测试报告.xlsx`);
      get().showToast('ok', `已下载自动回填的 SIT 测试报告 ${res.xlsx_filename || ''}`);
    } catch (err) {
      get().showToast('err', err instanceof Error ? err.message : '导出 SIT 报告失败');
    }
  },

  downloadClientAgentPackage: async () => {
    try {
      const { blob, filename } = await rpaApi.downloadClientAgentPackage();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 10000);
      get().showToast('ok', `已下载客户机免安装绿色代理包 ${filename}`);
    } catch (err) {
      get().showToast('err', err instanceof Error ? err.message : '下载绿色代理包失败');
    }
  },

  fetchProjects: async (autoSelectFirst = true) => {
    set({ isLoadingProjects: true, projectsError: null });
    try {
      const { projects } = await rpaApi.listProjects();
      set({ projects, isLoadingProjects: false });
      if (autoSelectFirst && projects.length > 0) {
        const currentId = get().activeProjectId;
        const matched = projects.find((p) => p.id === currentId) || projects[0];
        if (matched && (!get().detail || get().detail?.project.id !== matched.id)) {
          await get().selectProject(matched.id);
        }
      } else if (projects.length === 0) {
        set({ detail: null, activeProjectId: '', activeSubflowId: '' });
      }
    } catch (err) {
      set({
        isLoadingProjects: false,
        projectsError: err instanceof Error ? err.message : '加载 RPA 项目列表失败',
      });
    }
  },

  selectProject: async (projectId: string, options?: { silent?: boolean; forceFresh?: boolean }) => {
    if (!projectId) return;
    const silent = Boolean(options?.silent);
    const forceFresh = Boolean(options?.forceFresh);
    localStorage.setItem(LAST_PROJ_KEY, projectId);
    if (!silent) {
      set({
        activeProjectId: projectId,
        isLoadingDetail: true,
        detailError: null,
        selectedNodeIds: [],
        decompileWarnings: [],
        lastDecompileStats: null,
      });
    }
    try {
      const detail = await rpaApi.getProjectDetail(projectId);
      const prevDetail = silent && !forceFresh ? get().detail : null;
      let mergedDetail = detail;
      let graphChanged = forceFresh;
      if (silent && !forceFresh && prevDetail && prevDetail.project.id === detail.project.id) {
        const prevSfMap = new Map(prevDetail.subflows.map((s) => [s.id, s]));
        const nextSubflows = detail.subflows.map((nextSf) => {
          const prevSf = prevSfMap.get(nextSf.id);
          if (prevSf && JSON.stringify(prevSf.flow_ir) === JSON.stringify(nextSf.flow_ir)) {
            return { ...nextSf, flow_ir: prevSf.flow_ir };
          }
          graphChanged = true;
          return nextSf;
        });
        if (nextSubflows.length !== prevDetail.subflows.length) {
          graphChanged = true;
        }
        const sameMain =
          JSON.stringify(prevDetail.project.main_flow) === JSON.stringify(detail.project.main_flow);
        if (!sameMain) {
          graphChanged = true;
        }
        const nextProject = sameMain
          ? { ...detail.project, main_flow: prevDetail.project.main_flow }
          : detail.project;
        mergedDetail = {
          ...detail,
          project: nextProject,
          subflows: nextSubflows,
        };
      }

      if (silent && get().activeProjectId !== projectId) {
        return;
      }

      const savedView = !silent ? readSavedViewState(projectId) : {};
      const prevSf = savedView.subflowId || get().activeSubflowId;
      const validSf = mergedDetail.subflows.find((s) => s.id === prevSf) || mergedDetail.subflows[0];
      const nextMode =
        !silent && savedView.canvasMode
          ? savedView.canvasMode === 'subflow' && validSf
            ? 'subflow'
            : 'main'
          : get().activeCanvasMode;
      const nextSelectedAgent =
        !silent && mergedDetail.project.target_agent_id
          ? get().clientAgents.some((a) => a.agent_id === mergedDetail.project.target_agent_id)
            ? mergedDetail.project.target_agent_id
            : get().selectedAgentId
          : get().selectedAgentId;
      set((s) => ({
        detail: mergedDetail,
        selectedAgentId: nextSelectedAgent,
        activeCanvasMode: nextMode,
        activeSubflowId: validSf ? validSf.id : '',
        isLoadingDetail: false,
        canvasRenderNonce: graphChanged || !silent ? s.canvasRenderNonce + 1 : s.canvasRenderNonce,
      }));
      void get().fetchProjectSnapshots(projectId);
      if (!silent) {
        void get().attachActiveTaskIfRunning(projectId);
      }
    } catch (err) {
      set({
        isLoadingDetail: false,
        detailError: silent
          ? get().detailError
          : err instanceof Error
            ? err.message
            : '加载项目详情失败',
      });
    }
  },

  refreshCanvasFromServer: async () => {
    const pid = get().detail?.project.id || get().activeProjectId;
    if (!pid) return;
    await get().selectProject(pid, { silent: true, forceFresh: true });
    set({ selectedNodeIds: [] });
    get().showToast('ok', '已从服务端重新加载工程 JSON 并清空重绘当前画布');
  },

  attachActiveTaskIfRunning: async (projectId: string) => {
    if (!projectId || get().isStreaming) return;
    try {
      const { active_task: task } = await rpaApi.getActiveProjectTask(projectId);
      if (!task) return;
      if (task.status !== 'queued' && task.status !== 'running') {
        return;
      }

      const controller = new AbortController();
      set({
        isStreaming: true,
        activeTaskId: task.task_id || null,
        streamingStatusText: task.status_text || '正在自动恢复刷新前未完成的对话任务...',
        streamingAssistantText: task.partial_text || '',
        streamingUserMsg: null,
        chatAbortController: controller,
      });

      try {
        await rpaApi.attachProjectTaskStream(
          projectId,
          task.job_id,
          (evt) => {
            if (evt.task_id) {
              set({ activeTaskId: evt.task_id });
            }
            if (evt.type === 'resume_snapshot') {
              set({
                streamingStatusText: evt.status_text || '已恢复任务连接，等待继续输出...',
                streamingAssistantText: evt.partial_text ?? get().streamingAssistantText,
              });
            } else if (evt.type === 'queued') {
              set({ streamingStatusText: `排队中（第 ${evt.position || 1} 位）...` });
            } else if (evt.type === 'started') {
              set({ streamingStatusText: 'agy 已接单，正在建立上下文...' });
            } else if (evt.type === 'init') {
              set({ streamingStatusText: '模型推理中...' });
            } else if (evt.type === 'step_done') {
              set({
                streamingStatusText: `完成第 ${(evt.step_index ?? 0) + 1} 步 (${evt.step_type || 'step'})`,
              });
            } else if (evt.type === 'orchestrator_phase') {
            set({
              streamingStatusText:
                evt.phase === 'planning'
                  ? `🎯 指挥官规划中 (${evt.planner_label || '高级模型'})...`
                  : `⚙️ 执行者落地中 (${evt.worker_label || '执行模型'})...`,
            });
          } else if (evt.type === 'delta') {
              set((s) => ({
                streamingStatusText: '正在流式生成...',
                streamingAssistantText: s.streamingAssistantText + (evt.content || ''),
              }));
            } else if (evt.type === 'done') {
              if (evt.applied) {
                const modCount = evt.applied_summary?.modules?.length || 0;
                get().showToast(
                  'ok',
                  `已自动恢复并同步画布 Flow IR${modCount > 0 ? ` 及 ${modCount} 个模块` : ''}`
                );
              } else {
                get().showToast('ok', '刷新前的对话任务已完成并同步');
              }
            } else if (evt.type === 'error') {
              get().showToast('err', evt.message || '恢复的任务推理异常');
            } else if (evt.type === 'cancelled') {
              get().showToast('ok', evt.message || '已中止推理');
            }
          },
          controller.signal
        );
      } finally {
        set({
          isStreaming: false,
          activeTaskId: null,
          streamingStatusText: '',
          streamingAssistantText: '',
          streamingUserMsg: null,
          chatAbortController: null,
        });
        await get().selectProject(projectId, { silent: true });
        void get().fetchBridgeStatus(false);
      }
    } catch {
      // ignore attach hiccup
    }
  },

  createProject: async (name: string, description: string, proDir: string) => {
    const created = await rpaApi.createProject({ name, description, pro_dir: proDir });
    localStorage.setItem(LAST_PROJ_KEY, created.project.id);
    set((s) => ({
      projects: [
        { ...created.project, subflow_count: created.subflows.length, module_count: created.modules.length },
        ...s.projects,
      ],
      activeProjectId: created.project.id,
      detail: created,
      activeSubflowId: created.subflows[0]?.id || '',
      selectedNodeIds: [],
      decompileWarnings: [],
      lastDecompileStats: null,
    }));
    get().showToast('ok', `已创建项目「${created.project.name}」并注入 5 层标准骨架`);
  },

  deleteProject: async (projectId: string) => {
    await rpaApi.deleteProject(projectId);
    const remaining = get().projects.filter((p) => p.id !== projectId);
    set({ projects: remaining });
    if (get().activeProjectId === projectId) {
      if (remaining.length > 0) {
        await get().selectProject(remaining[0].id);
      } else {
        localStorage.removeItem(LAST_PROJ_KEY);
        set({ activeProjectId: '', detail: null, activeSubflowId: '' });
      }
    }
    get().showToast('ok', '项目已删除');
  },

  updateProjectMeta: async (patch) => {
    const detail = get().detail;
    if (!detail) return;
    const { project } = await rpaApi.updateProject(detail.project.id, patch);
    set((s) => ({
      detail: s.detail ? { ...s.detail, project } : null,
      projects: s.projects.map((p) => (p.id === project.id ? { ...p, ...project } : p)),
    }));
  },

  enterMainCanvas: () => {
    const { activeProjectId, activeSubflowId } = get();
    writeSavedViewState(activeProjectId, 'main', activeSubflowId);
    set({ activeCanvasMode: 'main', selectedNodeIds: [] });
  },
  enterSubflowCanvas: (subflowId) => {
    const { activeProjectId } = get();
    writeSavedViewState(activeProjectId, 'subflow', subflowId);
    set({ activeCanvasMode: 'subflow', activeSubflowId: subflowId, selectedNodeIds: [], decompileWarnings: [] });
  },
  setActiveSubflowId: (id) => {
    const { activeProjectId } = get();
    writeSavedViewState(activeProjectId, 'subflow', id);
    set({ activeCanvasMode: 'subflow', activeSubflowId: id, selectedNodeIds: [], decompileWarnings: [] });
  },
  setSelectedNodeIds: (ids) =>
    set((s) => ({
      selectedNodeIds: ids,
      aiSelectionScopeEnabled: ids.some((id) => id !== 'start') ? true : s.aiSelectionScopeEnabled,
    })),
  setAiSelectionScopeEnabled: (enabled) => set({ aiSelectionScopeEnabled: enabled }),
  triggerAiModifySelection: () =>
    set((s) => ({
      aiSelectionScopeEnabled: true,
      chatFocusToken: s.chatFocusToken + 1,
    })),
  setEngineMode: (mode) => set({ engineMode: mode }),
  setSelectedModel: (model) => {
    if (model) {
      localStorage.setItem(SELECTED_MODEL_KEY, model);
    } else {
      localStorage.removeItem(SELECTED_MODEL_KEY);
    }
    set({ selectedModel: model });
  },
  setExecutionMode: (mode) => {
    try {
      localStorage.setItem(EXECUTION_MODE_KEY, mode);
    } catch {
      // ignore storage errors
    }
    set({ executionMode: mode });
  },
  setPlannerModel: (model) => {
    try {
      if (model) localStorage.setItem(PLANNER_MODEL_KEY, model);
      else localStorage.removeItem(PLANNER_MODEL_KEY);
    } catch {
      // ignore storage errors
    }
    set({ plannerModel: model });
  },
  setWorkerModel: (model) => {
    try {
      if (model) localStorage.setItem(WORKER_MODEL_KEY, model);
      else localStorage.removeItem(WORKER_MODEL_KEY);
    } catch {
      // ignore storage errors
    }
    set({ workerModel: model });
  },
  setOrchestratorRequireConfirm: (enabled) => {
    try {
      localStorage.setItem(ORCHESTRATOR_CONFIRM_KEY, String(enabled));
    } catch {
      // ignore storage errors
    }
    set({ orchestratorRequireConfirm: enabled });
  },
  fetchModelProviders: async () => {
    set({ isLoadingProviders: true });
    try {
      const res = await rpaApi.listModelProviders();
      set({ modelProviders: res.providers || [], isLoadingProviders: false });
    } catch {
      set({ isLoadingProviders: false });
    }
  },
  setAutoDevMode: (enabled) => {
    try {
      localStorage.setItem(AUTO_DEV_MODE_KEY, String(enabled));
    } catch {
      // ignore storage errors
    }
    set((s) => ({
      autoDevMode: enabled,
      autoDevRunning: enabled ? s.autoDevRunning : false,
      autoDevProgress: enabled ? s.autoDevProgress : null,
    }));
  },
  stopAutoDev: () => set({ autoDevRunning: false, autoDevProgress: null }),

  startAutoDevQueue: async (options) => {
    const { detail, autoDevRunning, isStreaming, showToast } = get();
    if (!detail || autoDevRunning || isStreaming) return;

    const hasCommunication = (detail.messages || []).some((m) => m.role === 'assistant');
    if (!hasCommunication || detail.project.stage === 'requirements') {
      showToast(
        'err',
        '请先在「需求对齐」完成需求沟通并切至「开发规划 / 子流程开发」阶段，再启动后台自动开发'
      );
      return;
    }

    const projId = detail.project.id;
    let queue = getOrderedSubflowsForAutoDev(detail);
    if (options?.afterSubflowId) {
      const idx = queue.findIndex((s) => s.id === options.afterSubflowId);
      if (idx >= 0) {
        queue = queue.slice(idx + 1);
      }
    }
    if (options?.onlyDraft !== false) {
      queue = queue.filter((s) => s.acceptance_status !== 'verified');
    }
    if (queue.length === 0) {
      showToast('ok', '没有待开发的后续子流程（其余子流程均已验收通过）');
      return;
    }

    try {
      localStorage.setItem(AUTO_DEV_MODE_KEY, 'true');
    } catch {
      // ignore
    }
    set({
      autoDevMode: true,
      autoDevRunning: true,
      autoDevProgress: {
        currentIndex: 0,
        total: queue.length,
        currentSubflowId: queue[0].id,
        currentName: queue[0].name,
      },
    });

    if (detail.project.stage !== 'development') {
      try {
        await get().updateProjectMeta({ stage: 'development' });
      } catch {
        // ignore meta update failure
      }
    }

    showToast('ok', `已启动后台自动连续开发（共 ${queue.length} 个子流程，可自由切换画布或页面）`);
    for (let i = 0; i < queue.length; i += 1) {
      const stateNow = get();
      if (!stateNow.autoDevRunning || !stateNow.autoDevMode || stateNow.activeProjectId !== projId) {
        return;
      }
      const targetSf = queue[i];
      set({
        autoDevProgress: {
          currentIndex: i + 1,
          total: queue.length,
          currentSubflowId: targetSf.id,
          currentName: targetSf.name,
        },
      });

      const insTxt =
        (targetSf.inputs || [])
          .map((p) => `${p.name}${p.desc ? `(${p.desc})` : ''}`)
          .join('、') || '无';
      const outsTxt =
        (targetSf.outputs || [])
          .map((p) => `${p.name}${p.desc ? `(${p.desc})` : ''}`)
          .join('、') || '无';
      const autoPrompt = [
        `【后台自动开发 第 ${i + 1}/${queue.length} 个子流程】请完成子流程「${targetSf.name}」（layer_code=${targetSf.layer_code}）的内部逻辑与模块实现。`,
        `职责备注：${targetSf.description || '请按子流程定位与整体工程需求实现完整流程'}`,
        `输入契约：${insTxt} | 输出契约：${outsTxt}`,
        '请保持起点「开始」(start) 节点并连接首节点，遵循「轻画布重 Python 模块」与 6 要素文档字符串规范（严禁硬编码），并在回复中输出完整可解析的 ```json Flow IR 1.0``` 代码块以自动更新画布与 modules/*.py。',
      ].join('\n');

      const ok = await get().sendChat({
        message: autoPrompt,
        confirmed: true,
        useFlowIrSchema: false,
        autoTriggered: true,
        selectedNodeIds: [],
        overrideProjectId: projId,
        overrideCanvasScope: 'subflow',
        overrideSubflowId: targetSf.id,
        overrideStage: 'development',
      });
      if (!ok || !get().autoDevRunning || !get().autoDevMode) {
        get().stopAutoDev();
        showToast('err', `后台自动开发已在「${targetSf.name}」暂停`);
        return;
      }
      await new Promise((resolve) => window.setTimeout(resolve, 450));
    }

    if (get().autoDevRunning) {
      set({ autoDevRunning: false, autoDevProgress: null });
      showToast('ok', `后台自动连续开发已完成全部 ${queue.length} 个子流程`);
    }
  },

  saveMainFlow: async (mainFlow, silent = false, syncSubflows = true) => {
    const detail = get().detail;
    if (!detail) return;
    try {
      const { project, subflows } = await rpaApi.updateProject(detail.project.id, {
        main_flow: mainFlow,
        sync_subflows: syncSubflows,
      });
      set((s) => {
        const nextSubflows = Array.isArray(subflows) ? subflows : s.detail?.subflows || [];
        const stillValid = nextSubflows.some((sf) => sf.id === s.activeSubflowId);
        const nextActiveSf = stillValid ? s.activeSubflowId : nextSubflows[0]?.id || '';
        return {
          detail: s.detail ? { ...s.detail, project, subflows: nextSubflows } : null,
          projects: s.projects.map((p) =>
            p.id === project.id ? { ...p, ...project, subflow_count: nextSubflows.length } : p
          ),
          activeSubflowId: nextActiveSf,
        };
      });
      if (!silent) {
        get().showToast('ok', '已保存 Main 主流程架构与子流程关联');
      }
    } catch (err) {
      get().showToast('err', err instanceof Error ? err.message : '保存主画布失败');
      throw err;
    }
  },

  updateSubflowContract: async (subflowId, patch) => {
    const detail = get().detail;
    if (!detail) return;
    const { subflow } = await rpaApi.updateSubflow(detail.project.id, subflowId, patch);
    set((s) => ({
      detail: s.detail
        ? {
            ...s.detail,
            subflows: s.detail.subflows.map((item) => (item.id === subflow.id ? subflow : item)),
          }
        : null,
    }));
    get().showToast('ok', `已更新子流程「${subflow.name}」功能备注与入出参契约`);
  },

  saveSubflowIr: async (subflowId, flowIr, silent = false) => {
    const detail = get().detail;
    if (!detail) return;
    const { subflow } = await rpaApi.updateSubflow(detail.project.id, subflowId, { flow_ir: flowIr });
    set((s) => ({
      detail: s.detail
        ? {
            ...s.detail,
            subflows: s.detail.subflows.map((item) => (item.id === subflow.id ? subflow : item)),
          }
        : null,
    }));
    if (!silent) {
      get().showToast('ok', `已保存子流程「${subflow.name}」`);
    }
  },

  toggleSubflowAcceptance: async (sf) => {
    const detail = get().detail;
    if (!detail) return;
    const nextStatus = sf.acceptance_status === 'verified' ? 'draft' : 'verified';
    const { subflow } = await rpaApi.updateSubflow(detail.project.id, sf.id, {
      acceptance_status: nextStatus,
    });
    set((s) => ({
      detail: s.detail
        ? {
            ...s.detail,
            subflows: s.detail.subflows.map((item) => (item.id === subflow.id ? subflow : item)),
          }
        : null,
    }));
    get().showToast('ok', nextStatus === 'verified' ? '已标记本子流程验收通过' : '已恢复为草稿状态');
  },

  createSubflow: async (layerCode, name, extra) => {
    const detail = get().detail;
    if (!detail) return;
    const { subflow, main_flow } = await rpaApi.createSubflow(detail.project.id, {
      layer_code: layerCode,
      name,
      description: extra?.description || '',
      inputs: extra?.inputs || [],
      outputs: extra?.outputs || [],
      sort_order: detail.subflows.length,
    });
    set((s) => ({
      detail: s.detail
        ? {
            ...s.detail,
            subflows: [...s.detail.subflows, subflow],
            project: main_flow ? { ...s.detail.project, main_flow } : s.detail.project,
          }
        : null,
      activeSubflowId: subflow.id,
    }));
    get().showToast('ok', `已新建子流程「${subflow.name}」并接入 Main 主画布`);
  },

  deleteSubflow: async (subflowId) => {
    const detail = get().detail;
    if (!detail) return;
    try {
      const res = await rpaApi.deleteSubflow(detail.project.id, subflowId);
      set((s) => {
        const nextSfs =
          res.subflows || (s.detail?.subflows || []).filter((sf) => sf.id !== subflowId);
        const nextActive =
          s.activeSubflowId === subflowId ? nextSfs[0]?.id || '' : s.activeSubflowId;
        return {
          detail: s.detail
            ? {
                ...s.detail,
                subflows: nextSfs,
                project: res.main_flow
                  ? { ...s.detail.project, main_flow: res.main_flow }
                  : s.detail.project,
              }
            : null,
          activeSubflowId: nextActive,
        };
      });
      get().showToast('ok', '子流程已从项目与主画布中删除');
    } catch (err) {
      get().showToast('err', err instanceof Error ? err.message : '删除子流程失败');
    }
  },

  upsertConfig: async (payload) => {
    const detail = get().detail;
    if (!detail) return;
    const { config } = await rpaApi.upsertConfig(detail.project.id, payload);
    set((s) => {
      if (!s.detail) return s;
      const exists = s.detail.configs.some((c) => c.id === config.id);
      const nextConfigs: RpaConfigItem[] = exists
        ? s.detail.configs.map((c) => (c.id === config.id ? config : c))
        : [...s.detail.configs, config];
      return { detail: { ...s.detail, configs: nextConfigs } };
    });
    get().showToast('ok', `已保存参数「${config.key_name}」`);
  },

  deleteConfig: async (configId) => {
    const detail = get().detail;
    if (!detail) return;
    await rpaApi.deleteConfig(detail.project.id, configId);
    set((s) => ({
      detail: s.detail
        ? { ...s.detail, configs: s.detail.configs.filter((c) => c.id !== configId) }
        : null,
    }));
  },

  upsertModule: async (payload) => {
    const detail = get().detail;
    if (!detail) throw new Error('未选择项目');
    const { module: mod } = await rpaApi.upsertModule(detail.project.id, payload);
    set((s) => {
      if (!s.detail) return s;
      const exists = s.detail.modules.some((m) => m.id === mod.id);
      const nextMods: RpaModuleItem[] = exists
        ? s.detail.modules.map((m) => (m.id === mod.id ? mod : m))
        : [...s.detail.modules, mod];
      return { detail: { ...s.detail, modules: nextMods } };
    });
    get().showToast('ok', `已保存模块 ${mod.filename}`);
    return mod;
  },

  deleteModule: async (moduleId) => {
    const detail = get().detail;
    if (!detail) return;
    await rpaApi.deleteModule(detail.project.id, moduleId);
    set((s) => ({
      detail: s.detail
        ? { ...s.detail, modules: s.detail.modules.filter((m) => m.id !== moduleId) }
        : null,
    }));
    get().showToast('ok', '模块已删除');
  },

  createUiElement: async (payload) => {
    const detail = get().detail;
    if (!detail) return;
    const { ui_element: el } = await rpaApi.createUiElement(detail.project.id, payload);
    set((s) => ({
      detail: s.detail ? { ...s.detail, ui_elements: [el, ...s.detail.ui_elements] } : null,
    }));
    get().showToast('ok', `已录入元素「${el.name}」`);
  },

  deleteUiElement: async (elementId) => {
    const detail = get().detail;
    if (!detail) return;
    await rpaApi.deleteUiElement(detail.project.id, elementId);
    set((s) => ({
      detail: s.detail
        ? { ...s.detail, ui_elements: s.detail.ui_elements.filter((e) => e.id !== elementId) }
        : null,
    }));
  },

  insertUiaNodeToActiveSubflow: async (el, actionType) => {
    const { detail, activeSubflowId, activeCanvasMode, enterSubflowCanvas, saveSubflowIr, showToast } =
      get();
    if (!detail || detail.subflows.length === 0) {
      showToast('err', '当前项目没有可用的子流程画布');
      return;
    }

    let targetSf = detail.subflows.find((s) => s.id === activeSubflowId);
    if (!targetSf || activeCanvasMode === 'main') {
      targetSf =
        targetSf ||
        detail.subflows.find((s) => s.layer_code === '02') ||
        detail.subflows[0];
    }
    if (!targetSf) return;

    const existingNodes = Array.isArray(targetSf.flow_ir?.nodes) ? targetSf.flow_ir.nodes : [];
    const existingIds = new Set(existingNodes.map((n) => n.id));
    let k = existingNodes.length + 1;
    let candidateId = `n${k}`;
    while (existingIds.has(candidateId)) {
      k += 1;
      candidateId = `n${k}`;
    }

    const posX = 160 + (existingNodes.length % 5) * 240;
    const posY = 140 + Math.floor(existingNodes.length / 5) * 140;
    const actionLabel = actionType === 'uia_click' ? 'UIA点击' : 'UIA取文本';
    const nextNode = {
      id: candidateId,
      type: actionType,
      title: `${actionLabel} - ${el.name}`.slice(0, 60),
      note: `${el.process_name || '桌面应用'} | ${el.window_title || '目标窗口'}`,
      params: {
        control_path: el.control_path ?? [],
        window_class: el.window_class || '',
        window_title: el.window_title || '',
      },
      pos: { x: posX, y: posY },
    };

    const nextIr: RpaSubflowIr = {
      subflow_id: targetSf.flow_ir?.subflow_id || targetSf.id,
      name: targetSf.flow_ir?.name || targetSf.name,
      nodes: [...existingNodes, nextNode],
      edges: Array.isArray(targetSf.flow_ir?.edges) ? targetSf.flow_ir.edges : [],
    };

    if (activeCanvasMode === 'main' || activeSubflowId !== targetSf.id) {
      enterSubflowCanvas(targetSf.id);
    }
    await saveSubflowIr(targetSf.id, nextIr, true);
    showToast('ok', `已向「${targetSf.name}」插入 ${actionLabel} 节点（${candidateId}）`);
  },

  compileSelectionToClipboard: async (strictHardcode = false) => {
    const { detail, activeSubflowId, selectedNodeIds, showToast } = get();
    if (!detail) return;
    const activeSf = detail.subflows.find((s) => s.id === activeSubflowId);
    if (!activeSf) {
      showToast('err', '请先选择要编译的子流程');
      return;
    }
    try {
      const res = await rpaApi.compileFlow({
        flow_ir: {
          subflow: activeSf.flow_ir,
          python_modules: detail.modules,
        },
        pro_dir: detail.project.pro_dir,
        selected_node_ids: selectedNodeIds.length > 0 ? selectedNodeIds : undefined,
        strict_hardcode: strictHardcode,
      });

      const jsonText = JSON.stringify(res.flow_copy, null, 4);
      let copied = false;
      try {
        await navigator.clipboard.writeText(jsonText);
        copied = true;
      } catch {
        copied = false;
      }
      set({ compileResult: res, compileCopied: copied });
      showToast(
        'ok',
        copied
          ? `已复制 ${res.stats.compiled_nodes} 个艺赛旗组件到剪贴板，可在设计器 Ctrl+V 粘贴`
          : `编译成功（${res.stats.compiled_nodes} 个组件），请手动复制弹窗中的 JSON`
      );
    } catch (err) {
      showToast('err', err instanceof Error ? err.message : '编译失败');
    }
  },

  copySubflowNameAndFlowCopy: async (subflowId: string) => {
    const { detail, bridgeStatus, showToast } = get();
    if (!detail) return false;
    const targetSf = detail.subflows.find((s) => s.id === subflowId);
    if (!targetSf) {
      showToast('err', '未找到要复制的子流程');
      return false;
    }

    const safeName = normalizeSubflowName(targetSf.name, targetSf.layer_code);
    try {
      const res = await rpaApi.compileFlow({
        flow_ir: {
          subflow: targetSf.flow_ir,
          python_modules: detail.modules,
        },
        pro_dir: detail.project.pro_dir,
        strict_hardcode: false,
      });

      const jsonText = JSON.stringify(res.flow_copy, null, 4);
      let viaBridge = false;
      if (bridgeStatus?.online) {
        try {
          const queueRes = await rpaApi.pushBridgeClipboardQueue([safeName, jsonText]);
          viaBridge = Boolean(queueRes?.via_bridge);
        } catch {
          viaBridge = false;
        }
      }

      if (!viaBridge) {
        try {
          await navigator.clipboard.writeText(jsonText);
        } catch {
          // ignore
        }
        await new Promise((resolve) => window.setTimeout(resolve, 260));
        try {
          await navigator.clipboard.writeText(safeName);
        } catch {
          showToast('err', '写入系统剪贴板失败，请检查浏览器权限');
          return false;
        }
      }

      if (viaBridge) {
        showToast(
          'ok',
          `子流程「${safeName}」已写入顺序剪贴板（${res.stats.compiled_nodes} 组件）：第1次 Ctrl+V 贴名，第2次 Ctrl+V 贴内容`
        );
      } else {
        showToast(
          'ok',
          `已复制子流程「${safeName}」与组件（未连桥接：第1次 Ctrl+V 贴名，第2次按 Win+V 选组件 JSON）`
        );
      }
      return true;
    } catch (err) {
      showToast('err', err instanceof Error ? err.message : '编译并复制子流程失败');
      return false;
    }
  },

  copyModuleNameAndCode: async (filenameOrBare: string) => {
    const { detail, bridgeStatus, showToast } = get();
    if (!detail) return false;
    const normStem = (raw: string) =>
      raw
        .trim()
        .replace(/\\/g, '/')
        .replace(/^modules\//, '')
        .replace(/\.py$/i, '');
    const targetStem = normStem(filenameOrBare);
    const mod = detail.modules.find((m) => normStem(m.filename) === targetStem);
    if (!mod) {
      showToast('err', `未在当前项目模块库中找到 ${filenameOrBare}`);
      return false;
    }

    const bareName = normStem(mod.filename);
    const code = mod.code || '';
    let viaBridge = false;
    if (bridgeStatus?.online) {
      try {
        const res = await rpaApi.pushBridgeClipboardQueue([bareName, code]);
        viaBridge = Boolean(res?.via_bridge);
      } catch {
        viaBridge = false;
      }
    }

    if (!viaBridge) {
      if (code) {
        try {
          await navigator.clipboard.writeText(code);
        } catch {
          // ignore
        }
        await new Promise((resolve) => window.setTimeout(resolve, 260));
      }
      try {
        await navigator.clipboard.writeText(bareName);
      } catch {
        showToast('err', '写入剪贴板失败，请检查浏览器剪贴板权限');
        return false;
      }
    }

    showToast(
      'ok',
      viaBridge
        ? `模块「${bareName}」已写入顺序剪贴板：第1次 Ctrl+V 贴模块名，第2次 Ctrl+V 自动贴代码`
        : `已复制模块「${bareName}」与源码（未连桥接：第1次 Ctrl+V 贴名称，第2次 Win+V 选源码）`
    );
    return true;
  },

  toggleSyncManifestItem: (key: string) => {
    set((s) => {
      const next = { ...s.syncedManifestKeys };
      if (next[key]) {
        delete next[key];
      } else {
        next[key] = true;
      }
      persistSyncedManifestKeys(next);
      return { syncedManifestKeys: next };
    });
  },

  markSyncManifestAllDone: (keys: string[]) => {
    set((s) => {
      const next = { ...s.syncedManifestKeys };
      for (const k of keys) {
        next[k] = true;
      }
      persistSyncedManifestKeys(next);
      return { syncedManifestKeys: next };
    });
  },

  fetchProjectSnapshots: async (projectId?: string) => {
    const pid = projectId || get().detail?.project.id || get().activeProjectId;
    if (!pid) {
      set({ snapshots: [] });
      return;
    }
    try {
      const res = await rpaApi.listProjectSnapshots(pid, 25);
      set({ snapshots: res.snapshots || [] });
    } catch {
      // ignore snapshot list hiccup
    }
  },

  restoreProjectSnapshot: async (snapshotId: string) => {
    const { detail, showToast } = get();
    if (!detail || !snapshotId) return false;
    set({ isRestoringSnapshot: true });
    try {
      const res = await rpaApi.restoreProjectSnapshot(detail.project.id, snapshotId);
      const nextDetail = res.detail;
      const validSf = nextDetail.subflows.some((s) => s.id === get().activeSubflowId);
      set((s) => ({
        detail: nextDetail,
        activeSubflowId: validSf ? s.activeSubflowId : nextDetail.subflows[0]?.id || '',
        selectedNodeIds: [],
        canvasRenderNonce: s.canvasRenderNonce + 1,
        projects: s.projects.map((p) =>
          p.id === nextDetail.project.id
            ? {
                ...p,
                ...nextDetail.project,
                subflow_count: nextDetail.subflows.length,
                module_count: nextDetail.modules.length,
              }
            : p
        ),
      }));
      await get().fetchProjectSnapshots(detail.project.id);
      showToast(
        'ok',
        `已撤销还原至修改前状态（${res.restore.subflow_count} 个子流程 / ${res.restore.module_count} 个模块，已自动留档备份）`
      );
      return true;
    } catch (err) {
      showToast('err', err instanceof Error ? err.message : '还原快照失败');
      return false;
    } finally {
      set({ isRestoringSnapshot: false });
    }
  },

  deduplicateCurrentProjectSubflows: async () => {
    const { detail, showToast } = get();
    if (!detail) return false;
    set({ isRestoringSnapshot: true });
    try {
      const res = await rpaApi.deduplicateSubflows(detail.project.id);
      const nextDetail = res.detail;
      const validSf = nextDetail.subflows.some((s) => s.id === get().activeSubflowId);
      set((s) => ({
        detail: nextDetail,
        activeSubflowId: validSf ? s.activeSubflowId : nextDetail.subflows[0]?.id || '',
        selectedNodeIds: [],
        canvasRenderNonce: s.canvasRenderNonce + 1,
        projects: s.projects.map((p) =>
          p.id === nextDetail.project.id
            ? {
                ...p,
                ...nextDetail.project,
                subflow_count: nextDetail.subflows.length,
                module_count: nextDetail.modules.length,
              }
            : p
        ),
      }));
      await get().fetchProjectSnapshots(detail.project.id);
      if (res.dedup.removed_count > 0) {
        showToast(
          'ok',
          `已清理合并 ${res.dedup.removed_count} 个重复子流程，保留 ${res.dedup.kept_count} 个（已存快照可随时撤销）`
        );
      } else {
        showToast('ok', '当前项目无重复子流程');
      }
      return true;
    } catch (err) {
      showToast('err', err instanceof Error ? err.message : '去重子流程失败');
      return false;
    } finally {
      set({ isRestoringSnapshot: false });
    }
  },

  exportCurrentProjectBundle: async () => {
    const { detail, showToast } = get();
    if (!detail) return;
    try {
      const bundle = await rpaApi.exportProjectBundle(detail.project.id);
      const blob = new Blob([JSON.stringify(bundle, null, 2)], {
        type: 'application/json;charset=utf-8',
      });
      const safeName = (detail.project.name || 'RPA_Project').replace(/[<>:"/\\|?*]/g, '_');
      const dlName = `${safeName}.rpa-project.json`;
      triggerBlobDownload(blob, dlName);
      showToast('ok', `已导出完整工程包：${dlName}`);
    } catch (err) {
      showToast('err', err instanceof Error ? err.message : '导出工程失败');
    }
  },

  exportCurrentProjectDeliveryZip: async () => {
    const { detail, showToast } = get();
    if (!detail) return;
    try {
      const { blob, filename } = await rpaApi.exportProjectDeliveryZip(detail.project.id);
      triggerBlobDownload(blob, filename);
      showToast('ok', `已打包下载完整交付包：${filename}`);
    } catch (err) {
      showToast('err', err instanceof Error ? err.message : '导出交付包失败');
    }
  },

  exportCurrentProjectIsearchZip: async () => {
    const { detail, showToast } = get();
    if (!detail) return;
    try {
      const { blob, filename } = await rpaApi.exportProjectIsearchZip(detail.project.id);
      triggerBlobDownload(blob, filename);
      showToast('ok', `已导出原生艺赛旗工程包（解压后可直接用 RPAStudio 打开）：${filename}`);
    } catch (err) {
      showToast('err', err instanceof Error ? err.message : '导出原生艺赛旗工程失败');
    }
  },

  importProjectBundleFile: async (bundle, nameOverride) => {
    const { showToast } = get();
    try {
      const created = await rpaApi.importProjectBundle(bundle, nameOverride);
      localStorage.setItem(LAST_PROJ_KEY, created.project.id);
      set((s) => ({
        projects: [
          {
            ...created.project,
            subflow_count: created.subflows.length,
            module_count: created.modules.length,
          },
          ...s.projects,
        ],
        activeProjectId: created.project.id,
        detail: created,
        activeCanvasMode: 'main',
        activeSubflowId: created.subflows[0]?.id || '',
        selectedNodeIds: [],
        decompileWarnings: [],
        lastDecompileStats: null,
      }));
      showToast('ok', `已导入完整工程「${created.project.name}」（共 ${created.subflows.length} 个子流程）`);
    } catch (err) {
      showToast('err', err instanceof Error ? err.message : '导入工程失败');
    }
  },

  closeCompileModal: () => set({ compileResult: null, compileCopied: false }),

  decompileAndApplyFlowCopy: async (flowCopy) => {
    const { detail, activeSubflowId, saveSubflowIr, showToast } = get();
    if (!detail || !activeSubflowId) return null;
    try {
      const res = await rpaApi.decompileFlow(flowCopy);
      const currentSf = detail.subflows.find((s) => s.id === activeSubflowId);
      const mergedIr: RpaSubflowIr = {
        ...res.subflow,
        subflow_id: currentSf?.flow_ir?.subflow_id || res.subflow.subflow_id,
        name: currentSf?.name || res.subflow.name,
      };
      await saveSubflowIr(activeSubflowId, mergedIr, true);
      set({
        decompileWarnings: res.hardcode_warnings,
        lastDecompileStats: res.stats,
      });
      showToast(
        'ok',
        `反编译成功：${res.stats.node_count} 节点 / ${res.stats.edge_count} 连线，压缩率 ${res.stats.compression_ratio}%`
      );
      return res;
    } catch (err) {
      showToast('err', err instanceof Error ? err.message : '反编译失败');
      return null;
    }
  },

  sendChat: async ({
    message,
    attachments = [],
    confirmed = false,
    useFlowIrSchema = false,
    resetConversation = false,
    mode = 'normal',
    targetMessageId,
    selectedNodeIds: explicitSelectedNodeIds,
    autoTriggered = false,
    overrideProjectId,
    overrideCanvasScope,
    overrideSubflowId,
    overrideStage,
    approvedPlanBrief,
    orchestratorRequireConfirm: overrideRequireConfirm,
  }) => {
    const {
      detail,
      activeCanvasMode,
      activeSubflowId,
      selectedNodeIds,
      aiSelectionScopeEnabled,
      engineMode,
      selectedModel,
      executionMode,
      plannerModel,
      workerModel,
      orchestratorRequireConfirm: storeRequireConfirm,
      isStreaming,
      showToast,
    } = get();
    if (!detail || isStreaming) return false;
    const trimmed = message.trim();
    const cleanApprovedBrief = (approvedPlanBrief || '').trim();
    if (mode === 'normal' && !trimmed && attachments.length === 0 && !cleanApprovedBrief) return false;

    const targetProjectId = overrideProjectId || detail.project.id;
    const targetScope = overrideCanvasScope || activeCanvasMode;
    const targetSubflowId =
      targetScope === 'subflow' ? (overrideSubflowId || activeSubflowId || undefined) : undefined;
    const targetStage = overrideStage || detail.project.stage;

    const effectiveSelectedIds =
      mode === 'normal'
        ? (explicitSelectedNodeIds !== undefined
            ? explicitSelectedNodeIds
            : aiSelectionScopeEnabled
              ? selectedNodeIds
              : []
          ).filter((id) => id && id !== 'start')
        : [];

    const effectiveSelectedLabels: string[] = [];
    if (effectiveSelectedIds.length > 0) {
      const selSet = new Set(effectiveSelectedIds);
      if (targetScope === 'main') {
        const mfNodes = detail.project.main_flow?.nodes || [];
        const sfById = new Map(detail.subflows.map((s) => [s.id, s]));
        for (const mn of mfNodes) {
          const sid = mn.subflow_id || '';
          if (selSet.has(mn.id) || (sid && selSet.has(sid))) {
            const lbl = (sid && sfById.get(sid)?.name) || mn.title || mn.id;
            if (lbl) effectiveSelectedLabels.push(lbl);
          }
        }
      } else {
        const targetSf = detail.subflows.find((s) => s.id === targetSubflowId);
        for (const inNode of targetSf?.flow_ir?.nodes || []) {
          if (selSet.has(inNode.id)) {
            effectiveSelectedLabels.push(inNode.title || inNode.id);
          }
        }
      }
    }

    const controller = new AbortController();
    const attMeta = attachments.map((a) => ({
      name: a.name,
      mime_type: a.mime_type,
      size: a.size,
      is_image: a.is_image,
    }));
    const displayUserText =
      mode === 'regenerate'
        ? '正在重新生成回答...'
        : mode === 'continue'
          ? '正在继续完成并恢复当前工程...'
          : trimmed || `[上传附件: ${attachments.map((a) => a.name).join(', ')}]`;
    const tempUserMsg: RpaChatMessage | null =
      mode === 'normal'
        ? {
            id: `tmp_u_${Date.now()}`,
            project_id: targetProjectId,
            user_id: '',
            stage: targetStage,
            role: 'user',
            content: displayUserText,
            meta:
              attMeta.length > 0 || effectiveSelectedIds.length > 0
                ? {
                    ...(attMeta.length > 0 ? { attachments: attMeta } : {}),
                    ...(effectiveSelectedIds.length > 0
                      ? {
                          selected_node_ids: effectiveSelectedIds,
                          selected_node_labels: effectiveSelectedLabels,
                        }
                      : {}),
                  }
                : undefined,
            seq_no: (detail.messages[detail.messages.length - 1]?.seq_no || 0) + 1,
          }
        : null;

    set({
      isStreaming: true,
      activeTaskId: null,
      streamingStatusText:
        mode === 'regenerate'
          ? '正在重新派发推理任务...'
          : mode === 'continue'
            ? '正在续接并恢复工程任务...'
            : '正在校验并派发任务...',
      streamingAssistantText: '',
      streamingUserMsg: tempUserMsg,
      pendingConfirm: null,
      chatAbortController: controller,
    });

    let hadStreamFailure = false;
    try {
      const result = await rpaApi.streamProjectChat(
        targetProjectId,
        {
          message: trimmed,
          attachments: attachments.map((a) => ({
            name: a.name,
            mime_type: a.mime_type,
            content_base64: a.content_base64,
          })),
          stage: targetStage,
          subflow_id: targetSubflowId,
          canvas_scope: targetScope,
          confirmed,
          engine: engineMode,
          model: selectedModel || undefined,
          execution_mode: executionMode,
          planner_model:
            executionMode === 'orchestrator' ? plannerModel || selectedModel || undefined : undefined,
          worker_model: executionMode === 'orchestrator' ? workerModel || undefined : undefined,
          orchestrator_require_confirm:
            executionMode === 'orchestrator'
              ? Boolean(
                  overrideRequireConfirm !== undefined ? overrideRequireConfirm : storeRequireConfirm
                )
              : false,
          approved_plan_brief: cleanApprovedBrief || undefined,
          use_flow_ir_schema: useFlowIrSchema,
          auto_apply_ir: true,
          reset_conversation: resetConversation,
          mode,
          target_message_id: targetMessageId,
          selected_node_ids: effectiveSelectedIds.length > 0 ? effectiveSelectedIds : undefined,
        },
        (evt) => {
          if (evt.task_id) {
            set({ activeTaskId: evt.task_id });
          }
          if (evt.type === 'queued') {
            set({ streamingStatusText: `排队中（第 ${evt.position || 1} 位）...` });
          } else if (evt.type === 'started') {
            set({ streamingStatusText: 'agy 已接单，正在建立上下文...' });
          } else if (evt.type === 'init') {
            set({ streamingStatusText: '模型推理中...' });
          } else if (evt.type === 'step_done') {
            set({
              streamingStatusText: `完成第 ${(evt.step_index ?? 0) + 1} 步 (${evt.step_type || 'step'})`,
            });
          } else if (evt.type === 'orchestrator_phase') {
            set({
              streamingStatusText:
                evt.phase === 'planning'
                  ? `🎯 指挥官规划中 (${evt.planner_label || '高级模型'})...`
                  : `⚙️ 执行者落地中 (${evt.worker_label || '执行模型'})...`,
            });
          } else if (evt.type === 'delta') {
            set((s) => ({
              streamingStatusText: '正在流式生成...',
              streamingAssistantText: s.streamingAssistantText + (evt.content || ''),
            }));
          } else if (evt.type === 'done') {
            if (evt.applied) {
              const modCount = evt.applied_summary?.modules?.length || 0;
              showToast('ok', `已自动更新画布 Flow IR${modCount > 0 ? ` 及 ${modCount} 个模块` : ''}`);
            }
          } else if (evt.type === 'error') {
            hadStreamFailure = true;
            showToast('err', evt.message || '推理异常');
          } else if (evt.type === 'cancelled') {
            hadStreamFailure = true;
            showToast('ok', evt.message || '已中止本次推理');
          }
        },
        controller.signal
      );

      if (result.kind === 'need_confirm') {
        set({
          isStreaming: false,
          activeTaskId: null,
          streamingStatusText: '',
          streamingAssistantText: '',
          streamingUserMsg: null,
          chatAbortController: null,
          pendingConfirm: {
            message: trimmed,
            attachments,
            findings: result.findings,
            promptHint: result.message,
            useFlowIrSchema,
            selectedNodeIds: effectiveSelectedIds,
          },
        });
        return false;
      }

      // 静默刷新项目状态，不卸载或覆盖当前查看的画布
      await get().selectProject(targetProjectId, { silent: true });
      void get().fetchBridgeStatus(false);
      window.setTimeout(() => {
        void get().fetchBridgeStatus(false);
      }, 2200);

      if (
        !hadStreamFailure &&
        !autoTriggered &&
        mode === 'normal' &&
        get().autoDevMode &&
        !get().autoDevRunning &&
        targetScope === 'subflow' &&
        targetStage === 'development'
      ) {
        window.setTimeout(() => {
          void get().startAutoDevQueue({
            afterSubflowId: targetSubflowId,
            onlyDraft: true,
          });
        }, 500);
      }

      return !hadStreamFailure;
    } catch (err) {
      const isAbort = err instanceof DOMException && err.name === 'AbortError';
      set({
        isStreaming: false,
        activeTaskId: null,
        streamingStatusText: '',
        streamingAssistantText: '',
        streamingUserMsg: null,
        chatAbortController: null,
      });
      if (isAbort) {
        await get().selectProject(targetProjectId, { silent: true });
      } else {
        // 若流因网络波动中断，尝试无缝重连后台仍在运行的任务
        await get().attachActiveTaskIfRunning(targetProjectId);
        await get().selectProject(targetProjectId, { silent: true });
        showToast('err', err instanceof Error ? err.message : '连接中断，已尝试同步/恢复当前任务');
      }
      return false;
    } finally {
      if (get().isStreaming) {
        set({
          isStreaming: false,
          activeTaskId: null,
          streamingStatusText: '',
          streamingAssistantText: '',
          streamingUserMsg: null,
          chatAbortController: null,
        });
      }
    }
  },

  approveOrchestratorPlan: async (brief, useFlowIrSchema = false) => {
    const clean = brief.trim();
    if (!clean) return false;
    return get().sendChat({
      message: '已确认执行工单，派发执行模型落地完整 Flow IR 与 Python 模块代码',
      confirmed: true,
      approvedPlanBrief: clean,
      orchestratorRequireConfirm: false,
      useFlowIrSchema,
    });
  },

  regenerateAssistantMessage: async (assistantMsgId, useFlowIrSchema = false) => {
    return get().sendChat({
      message: '',
      mode: 'regenerate',
      targetMessageId: assistantMsgId,
      confirmed: true,
      useFlowIrSchema,
    });
  },

  continueInterruptedMessage: async (assistantMsgId, useFlowIrSchema = false) => {
    return get().sendChat({
      message: '',
      mode: 'continue',
      targetMessageId: assistantMsgId,
      confirmed: true,
      useFlowIrSchema,
    });
  },

  dismissPendingConfirm: () => set({ pendingConfirm: null }),

  cancelStreamingChat: async () => {
    const { activeTaskId, chatAbortController } = get();
    get().stopAutoDev();
    if (activeTaskId) {
      try {
        await rpaApi.cancelTask(activeTaskId);
      } catch {
        // ignore
      }
    }
    if (chatAbortController) {
      chatAbortController.abort();
    }
  },

  clearChatHistory: async () => {
    const detail = get().detail;
    if (!detail) return;
    await rpaApi.clearMessages(detail.project.id);
    set((s) => ({
      detail: s.detail
        ? {
            ...s.detail,
            messages: [],
            project: { ...s.detail.project, agy_conversation_id: '' },
          }
        : null,
    }));
    get().showToast('ok', '已清空项目对话记录并重置 agy 会话');
  },

  fetchKbAssets: async (params) => {
    set({ isLoadingKb: true });
    try {
      const res = await rpaApi.listKbAssets(params);
      set({ kbAssets: res.assets || [], isLoadingKb: false });
    } catch (err) {
      set({ isLoadingKb: false });
      get().showToast('err', err instanceof Error ? err.message : '加载 RPA 知识库失败');
    }
  },

  applyKbAssetToProject: async (assetId, options) => {
    const { detail, activeSubflowId, selectProject, fetchKbAssets, showToast } = get();
    if (!detail) {
      showToast('err', '请先打开一个 RPA 项目再复用知识库资产');
      return null;
    }
    try {
      const res = await rpaApi.applyKbAsset(assetId, {
        project_id: detail.project.id,
        target_subflow_id: activeSubflowId || undefined,
        create_new_subflow: Boolean(options?.createNewSubflow),
      });
      const applied = res.applied || {};
      const layer = String(applied.layer || '');
      if (layer === 'L4' && typeof applied.diagnostic_tip === 'string') {
        showToast('ok', `已引用排错方案：${String(applied.asset_name || '')}`);
      } else {
        await selectProject(detail.project.id);
        if (typeof applied.subflow_id === 'string' && applied.subflow_id) {
          set({ activeSubflowId: applied.subflow_id });
        }
        showToast('ok', `已将 [${layer}] ${String(applied.asset_name || '')} 复用到当前项目`);
      }
      void fetchKbAssets();
      return applied;
    } catch (err) {
      showToast('err', err instanceof Error ? err.message : '复用知识库资产失败');
      return null;
    }
  },

  loadConsoleAssetsTodo: async () => {
    const detail = get().detail;
    if (!detail) return null;
    try {
      const todo = await rpaApi.getConsoleAssetsTodo(detail.project.id);
      set({ consoleAssetsTodo: todo });
      return todo;
    } catch (err) {
      get().showToast('err', err instanceof Error ? err.message : '生成控制台资产清单失败');
      return null;
    }
  },

  fetchLatestStudioLog: async (options) => {
    const detail = get().detail;
    if (!detail) return null;
    const agentId = options?.agentId || get().selectedAgentId || detail.project.target_agent_id || undefined;
    try {
      const res = await rpaApi.fetchLatestStudioLog(detail.project.id, {
        agent_id: agentId,
        entry_flow: options?.entryFlow || 'Main',
        capture_screenshot: options?.captureScreenshot ?? true,
      });
      if (res.record) {
        set((s) => ({
          runRecords: [res.record as RpaRunRecord, ...s.runRecords.filter((r) => r.id !== res.record?.id)].slice(0, 30),
        }));
      }
      if (res.ok) {
        const lastTitle = res.log?.last_step?.title ? `（最后步骤: ${res.log.last_step.title}）` : '';
        get().showToast('ok', `已拉取最新设计器日志${lastTitle}`);
      } else {
        get().showToast('err', res.log?.message || '未获取到设计器日志');
      }
      return res;
    } catch (err) {
      get().showToast('err', err instanceof Error ? err.message : '拉取设计器日志失败');
      return null;
    }
  },

  loadRefDocs: async () => {
    set({ isLoadingRefDocs: true });
    try {
      const res = await rpaApi.listRefDocs();
      set({ refDocs: Array.isArray(res.docs) ? res.docs : [], isLoadingRefDocs: false });
    } catch (err) {
      set({ isLoadingRefDocs: false });
      get().showToast('err', err instanceof Error ? err.message : '加载官方参考知识库失败');
    }
  },

  importRefDoc: async (payload) => {
    try {
      const res = await rpaApi.importRefDoc(payload);
      await get().loadRefDocs();
      get().showToast('ok', `已入库/更新官方参考文档「${res.doc.title}」（${res.doc.chunk_count} 切片）`);
      return res.doc;
    } catch (err) {
      get().showToast('err', err instanceof Error ? err.message : '上传官方参考文档失败');
      return null;
    }
  },

  deleteRefDoc: async (docId: string) => {
    try {
      await rpaApi.deleteRefDoc(docId);
      set((s) => ({ refDocs: s.refDocs.filter((d) => d.id !== docId) }));
      get().showToast('ok', '已删除该参考文档');
    } catch (err) {
      get().showToast('err', err instanceof Error ? err.message : '删除参考文档失败');
    }
  },
}));
