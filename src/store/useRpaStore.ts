// src/store/useRpaStore.ts
import { create } from 'zustand';
import { rpaApi } from '../utils/rpaApi';
import type {
  CompileResult,
  DecompileResult,
  HardcodeWarning,
  RpaBridgeStatus,
  RpaChatAttachmentInput,
  RpaChatMessage,
  RpaConfigItem,
  RpaConfigKind,
  RpaEngineMode,
  RpaKbAsset,
  RpaKbLayer,
  RpaKbStatus,
  RpaMainFlow,
  RpaModuleItem,
  RpaProjectDetail,
  RpaProjectSummary,
  RpaRequirementsLedger,
  RpaStage,
  RpaSubflowIr,
  RpaSubflowItem,
  RpaSubflowParamContract,
  RpaUiElementItem,
  SensitiveFinding,
} from '../types/rpa';

export interface PendingSensitiveConfirm {
  message: string;
  attachments: RpaChatAttachmentInput[];
  findings: SensitiveFinding[];
  promptHint: string;
  useFlowIrSchema: boolean;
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
  decompileWarnings: HardcodeWarning[];
  lastDecompileStats: DecompileResult['stats'] | null;

  bridgeStatus: RpaBridgeStatus | null;
  engineMode: RpaEngineMode;
  selectedModel: string;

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

  toast: { type: 'ok' | 'err'; text: string } | null;
  showToast: (type: 'ok' | 'err', text: string) => void;

  fetchBridgeStatus: (refresh?: boolean) => Promise<void>;
  fetchProjects: (autoSelectFirst?: boolean) => Promise<void>;
  selectProject: (projectId: string) => Promise<void>;
  createProject: (name: string, description: string, proDir: string) => Promise<void>;
  deleteProject: (projectId: string) => Promise<void>;
  updateProjectMeta: (patch: {
    name?: string;
    description?: string;
    pro_dir?: string;
    stage?: RpaStage;
    requirements_ledger?: RpaRequirementsLedger;
    main_flow?: RpaMainFlow;
    reset_conversation?: boolean;
  }) => Promise<void>;

  enterMainCanvas: () => void;
  enterSubflowCanvas: (subflowId: string) => void;
  setActiveSubflowId: (id: string) => void;
  setSelectedNodeIds: (ids: string[]) => void;
  setEngineMode: (mode: RpaEngineMode) => void;
  setSelectedModel: (model: string) => void;

  saveMainFlow: (mainFlow: RpaMainFlow, silent?: boolean) => Promise<void>;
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
  closeCompileModal: () => void;
  decompileAndApplyFlowCopy: (flowCopy: Record<string, unknown>) => Promise<DecompileResult | null>;

  sendChat: (options: {
    message: string;
    attachments?: RpaChatAttachmentInput[];
    confirmed?: boolean;
    useFlowIrSchema?: boolean;
    resetConversation?: boolean;
  }) => Promise<boolean>;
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
  decompileWarnings: [],
  lastDecompileStats: null,

  bridgeStatus: null,
  engineMode: 'auto',
  selectedModel: localStorage.getItem(SELECTED_MODEL_KEY) || '',

  isStreaming: false,
  activeTaskId: null,
  streamingStatusText: '',
  streamingAssistantText: '',
  streamingUserMsg: null,
  pendingConfirm: null,
  chatAbortController: null,

  compileResult: null,
  compileCopied: false,

  kbAssets: [],
  isLoadingKb: false,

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

  selectProject: async (projectId: string) => {
    if (!projectId) return;
    localStorage.setItem(LAST_PROJ_KEY, projectId);
    set({
      activeProjectId: projectId,
      isLoadingDetail: true,
      detailError: null,
      selectedNodeIds: [],
      decompileWarnings: [],
      lastDecompileStats: null,
    });
    try {
      const detail = await rpaApi.getProjectDetail(projectId);
      const prevSf = get().activeSubflowId;
      const validSf = detail.subflows.find((s) => s.id === prevSf) || detail.subflows[0];
      set({
        detail,
        activeSubflowId: validSf ? validSf.id : '',
        isLoadingDetail: false,
      });
    } catch (err) {
      set({
        isLoadingDetail: false,
        detailError: err instanceof Error ? err.message : '加载项目详情失败',
      });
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

  enterMainCanvas: () => set({ activeCanvasMode: 'main', selectedNodeIds: [] }),
  enterSubflowCanvas: (subflowId) =>
    set({ activeCanvasMode: 'subflow', activeSubflowId: subflowId, selectedNodeIds: [], decompileWarnings: [] }),
  setActiveSubflowId: (id) =>
    set({ activeCanvasMode: 'subflow', activeSubflowId: id, selectedNodeIds: [], decompileWarnings: [] }),
  setSelectedNodeIds: (ids) => set({ selectedNodeIds: ids }),
  setEngineMode: (mode) => set({ engineMode: mode }),
  setSelectedModel: (model) => {
    if (model) {
      localStorage.setItem(SELECTED_MODEL_KEY, model);
    } else {
      localStorage.removeItem(SELECTED_MODEL_KEY);
    }
    set({ selectedModel: model });
  },

  saveMainFlow: async (mainFlow, silent = false) => {
    const detail = get().detail;
    if (!detail) return;
    const { project } = await rpaApi.updateProject(detail.project.id, { main_flow: mainFlow });
    set((s) => ({
      detail: s.detail ? { ...s.detail, project } : null,
      projects: s.projects.map((p) => (p.id === project.id ? { ...p, ...project } : p)),
    }));
    if (!silent) {
      get().showToast('ok', '已保存 Main 主流程架构与传参连线');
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
  }) => {
    const { detail, activeCanvasMode, activeSubflowId, engineMode, selectedModel, isStreaming, showToast } = get();
    if (!detail || isStreaming) return false;
    const trimmed = message.trim();
    if (!trimmed && attachments.length === 0) return false;

    const controller = new AbortController();
    const attMeta = attachments.map((a) => ({
      name: a.name,
      mime_type: a.mime_type,
      size: a.size,
      is_image: a.is_image,
    }));
    const displayUserText =
      trimmed || `[上传附件: ${attachments.map((a) => a.name).join(', ')}]`;
    const tempUserMsg: RpaChatMessage = {
      id: `tmp_u_${Date.now()}`,
      project_id: detail.project.id,
      user_id: '',
      stage: detail.project.stage,
      role: 'user',
      content: displayUserText,
      meta: attMeta.length > 0 ? { attachments: attMeta } : undefined,
      seq_no: (detail.messages[detail.messages.length - 1]?.seq_no || 0) + 1,
    };

    set({
      isStreaming: true,
      activeTaskId: null,
      streamingStatusText: '正在校验并派发任务...',
      streamingAssistantText: '',
      streamingUserMsg: tempUserMsg,
      pendingConfirm: null,
      chatAbortController: controller,
    });

    try {
      const result = await rpaApi.streamProjectChat(
        detail.project.id,
        {
          message: trimmed,
          attachments: attachments.map((a) => ({
            name: a.name,
            mime_type: a.mime_type,
            content_base64: a.content_base64,
          })),
          stage: detail.project.stage,
          subflow_id: activeCanvasMode === 'subflow' ? activeSubflowId || undefined : undefined,
          canvas_scope: activeCanvasMode,
          confirmed,
          engine: engineMode,
          model: selectedModel || undefined,
          use_flow_ir_schema: useFlowIrSchema,
          auto_apply_ir: true,
          reset_conversation: resetConversation,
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
            showToast('err', evt.message || '推理异常');
          } else if (evt.type === 'cancelled') {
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
          },
        });
        return false;
      }

      // 刷新完整项目状态（同步最新消息、conversation_id、画布 IR、模块与参数账本）
      await get().selectProject(detail.project.id);
      void get().fetchBridgeStatus(false);
      window.setTimeout(() => {
        void get().fetchBridgeStatus(false);
      }, 2200);
      return true;
    } catch (err) {
      if (err instanceof DOMException && err.name === 'AbortError') {
        await get().selectProject(detail.project.id);
      } else {
        showToast('err', err instanceof Error ? err.message : '发送消息失败');
      }
      return false;
    } finally {
      set({
        isStreaming: false,
        activeTaskId: null,
        streamingStatusText: '',
        streamingAssistantText: '',
        streamingUserMsg: null,
        chatAbortController: null,
      });
    }
  },

  dismissPendingConfirm: () => set({ pendingConfirm: null }),

  cancelStreamingChat: async () => {
    const { activeTaskId, chatAbortController } = get();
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
}));
