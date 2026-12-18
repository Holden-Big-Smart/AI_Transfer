// src/utils/rpaApi.ts
import { API_BASE_URL, ApiError } from './api';
import type {
  CompileResult,
  DecompileResult,
  RpaActiveTaskState,
  RpaAutonomyMode,
  RpaBridgeStatus,
  RpaClientAgentInfo,
  RpaConfigItem,
  RpaConfigKind,
  RpaConsoleAssetsTodo,
  RpaCustomModelProvider,
  RpaEngineMode,
  RpaExecutionMode,
  RpaFetchStudioLogResponse,
  RpaKbAsset,
  RpaKbLayer,
  RpaKbQualityGate,
  RpaKbStatus,
  RpaKbVersion,
  RpaLegacyCandidate,
  RpaMainFlow,
  RpaManualExportResult,
  RpaManualType,
  RpaModelProtocol,
  RpaModelProviderTestResult,
  RpaModelRoleHint,
  RpaModuleItem,
  RpaParsedComponentSpec,
  RpaProjectBundle,
  RpaProjectDetail,
  RpaProjectEnvProbeResponse,
  RpaProjectSnapshotSummary,
  RpaProjectSummary,
  RpaQualityCheckResult,
  RpaReactLoopEvent,
  RpaRefChunkHit,
  RpaRefDocItem,
  RpaRequirementAuditResponse,
  RpaRequirementsLedger,
  RpaRunEngine,
  RpaRunOnAgentResponse,
  RpaRunRecord,
  RpaServiceLogsResponse,
  RpaSitExecutionRecord,
  RpaSseEvent,
  RpaStage,
  RpaStudioReloadMode,
  RpaStudioRunMode,
  RpaSubflowIr,
  RpaSubflowItem,
  RpaSubflowParamContract,
  RpaSyncToAgentResponse,
  RpaUiElementItem,
  SensitiveFinding,
  SliceDebugResult,
} from '../types/rpa';

function getAuthHeaders(withJson = true): HeadersInit {
  const token = localStorage.getItem('access_token');
  return {
    ...(withJson ? { 'Content-Type': 'application/json' } : {}),
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
  };
}

async function parseJsonResponse<T>(res: Response): Promise<T> {
  if (!res.ok) {
    const errBody = await res.json().catch(() => ({}));
    const rawDetail = errBody?.detail;
    if (typeof rawDetail === 'string') {
      throw new ApiError(rawDetail || `请求失败: HTTP ${res.status}`, res.status, rawDetail);
    }
    if (rawDetail && typeof rawDetail === 'object') {
      const msg =
        typeof rawDetail.message === 'string'
          ? rawDetail.message
          : `请求失败: HTTP ${res.status}`;
      throw new ApiError(msg, res.status, msg, rawDetail);
    }
    throw new ApiError(`请求失败: HTTP ${res.status}`, res.status);
  }
  return res.json();
}

async function consumeSseResponse<T = RpaSseEvent>(
  res: Response,
  onEvent: (evt: T) => void
): Promise<void> {
  if (!res.body) {
    throw new Error('SSE 响应流为空');
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder('utf-8');
  let buffer = '';

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split('\n\n');
    buffer = parts.pop() || '';

    for (const part of parts) {
      const lines = part.split('\n');
      for (const rawLine of lines) {
        const line = rawLine.trim();
        if (!line || line.startsWith(':')) continue;
        if (!line.startsWith('data:')) continue;
        const jsonStr = line.slice(5).trim();
        if (!jsonStr) continue;
        try {
          const evt = JSON.parse(jsonStr) as T;
          onEvent(evt);
        } catch {
          // ignore malformed chunk
        }
      }
    }
  }
}

export type ProjectChatResult =
  | {
      kind: 'need_confirm';
      findings: SensitiveFinding[];
      message: string;
    }
  | {
      kind: 'stream_finished';
    };

export const rpaApi = {
  getBridgeStatus: (refresh = false): Promise<RpaBridgeStatus> =>
    fetch(`${API_BASE_URL}/api/rpa/bridge/status${refresh ? '?refresh=1' : ''}`, {
      method: 'GET',
      headers: getAuthHeaders(),
    }).then((res) => parseJsonResponse<RpaBridgeStatus>(res)),

  pushBridgeClipboardQueue: (
    items: string[],
    timeoutSeconds = 180
  ): Promise<{ ok: boolean; via_bridge: boolean }> =>
    fetch(`${API_BASE_URL}/api/rpa/bridge/clipboard-queue`, {
      method: 'POST',
      headers: getAuthHeaders(),
      body: JSON.stringify({ items, timeout_seconds: timeoutSeconds }),
    }).then((res) => parseJsonResponse<{ ok: boolean; via_bridge: boolean }>(res)),

  cancelTask: (taskId: string): Promise<{ ok: boolean; task_id: string }> =>
    fetch(`${API_BASE_URL}/api/rpa/tasks/${encodeURIComponent(taskId)}/cancel`, {
      method: 'POST',
      headers: getAuthHeaders(),
    }).then((res) => parseJsonResponse<{ ok: boolean; task_id: string }>(res)),

  compileFlow: (payload: {
    flow_ir: Record<string, unknown>;
    pro_dir: string;
    selected_node_ids?: string[];
    strict_hardcode?: boolean;
  }): Promise<CompileResult> =>
    fetch(`${API_BASE_URL}/api/rpa/compile`, {
      method: 'POST',
      headers: getAuthHeaders(),
      body: JSON.stringify(payload),
    }).then((res) => parseJsonResponse<CompileResult>(res)),

  decompileFlow: (flowCopy: Record<string, unknown>): Promise<DecompileResult> =>
    fetch(`${API_BASE_URL}/api/rpa/decompile`, {
      method: 'POST',
      headers: getAuthHeaders(),
      body: JSON.stringify({ flow_copy: flowCopy }),
    }).then((res) => parseJsonResponse<DecompileResult>(res)),

  sliceDebug: (payload: {
    flow_ir: Record<string, unknown>;
    error_node_id: string;
    error_traceback: string;
    python_modules: Array<{ filename: string; summary: string; code: string }>;
    configs: Array<Record<string, unknown>>;
    upstream_hops?: number;
    downstream_hops?: number;
    max_tokens_budget?: number;
  }): Promise<SliceDebugResult> =>
    fetch(`${API_BASE_URL}/api/rpa/slice-debug`, {
      method: 'POST',
      headers: getAuthHeaders(),
      body: JSON.stringify(payload),
    }).then((res) => parseJsonResponse<SliceDebugResult>(res)),

  listProjects: (): Promise<{ projects: RpaProjectSummary[] }> =>
    fetch(`${API_BASE_URL}/api/rpa/projects`, {
      method: 'GET',
      headers: getAuthHeaders(),
    }).then((res) => parseJsonResponse<{ projects: RpaProjectSummary[] }>(res)),

  createProject: (payload: {
    name: string;
    description?: string;
    pro_dir?: string;
    config_filename?: string;
  }): Promise<RpaProjectDetail> =>
    fetch(`${API_BASE_URL}/api/rpa/projects`, {
      method: 'POST',
      headers: getAuthHeaders(),
      body: JSON.stringify(payload),
    }).then((res) => parseJsonResponse<RpaProjectDetail>(res)),

  getProjectDetail: (projectId: string): Promise<RpaProjectDetail> =>
    fetch(`${API_BASE_URL}/api/rpa/projects/${encodeURIComponent(projectId)}`, {
      method: 'GET',
      headers: getAuthHeaders(),
    }).then((res) => parseJsonResponse<RpaProjectDetail>(res)),

  updateProject: (
    projectId: string,
    payload: {
      name?: string;
      description?: string;
      pro_dir?: string;
      stage?: RpaStage;
      requirements_ledger?: RpaRequirementsLedger;
      main_flow?: RpaMainFlow;
      sync_subflows?: boolean;
      target_agent_id?: string;
      autonomy_mode?: RpaAutonomyMode;
      config_filename?: string;
      run_engine?: RpaRunEngine;
      studio_reload_mode?: RpaStudioReloadMode;
      reset_conversation?: boolean;
    }
  ): Promise<{ project: RpaProjectSummary; subflows?: RpaSubflowItem[] }> =>
    fetch(`${API_BASE_URL}/api/rpa/projects/${encodeURIComponent(projectId)}`, {
      method: 'PATCH',
      headers: getAuthHeaders(),
      body: JSON.stringify(payload),
    }).then((res) =>
      parseJsonResponse<{ project: RpaProjectSummary; subflows?: RpaSubflowItem[] }>(res)
    ),

  exportProjectBundle: (projectId: string): Promise<RpaProjectBundle> =>
    fetch(`${API_BASE_URL}/api/rpa/projects/${encodeURIComponent(projectId)}/export-bundle`, {
      method: 'GET',
      headers: getAuthHeaders(),
    }).then((res) => parseJsonResponse<RpaProjectBundle>(res)),

  exportProjectDeliveryZip: async (
    projectId: string
  ): Promise<{ blob: Blob; filename: string }> => {
    const res = await fetch(
      `${API_BASE_URL}/api/rpa/projects/${encodeURIComponent(projectId)}/export-delivery-zip`,
      {
        method: 'GET',
        headers: getAuthHeaders(false),
      }
    );
    if (!res.ok) {
      await parseJsonResponse(res);
    }
    const cd = res.headers.get('content-disposition') || '';
    let filename = 'RPA_Delivery.zip';
    const utf8Match = cd.match(/filename\*=UTF-8''([^;\s]+)/i);
    if (utf8Match?.[1]) {
      try {
        filename = decodeURIComponent(utf8Match[1]);
      } catch {
        filename = 'RPA_Delivery.zip';
      }
    } else {
      const asciiMatch = cd.match(/filename="([^"]+)"/i);
      if (asciiMatch?.[1]) {
        filename = asciiMatch[1];
      }
    }
    return { blob: await res.blob(), filename };
  },

  exportProjectIsearchZip: async (
    projectId: string
  ): Promise<{ blob: Blob; filename: string }> => {
    const res = await fetch(
      `${API_BASE_URL}/api/rpa/projects/${encodeURIComponent(projectId)}/export-isearch-project`,
      {
        method: 'GET',
        headers: getAuthHeaders(false),
      }
    );
    if (!res.ok) {
      await parseJsonResponse(res);
    }
    const cd = res.headers.get('content-disposition') || '';
    let filename = 'iSearch_Project.zip';
    const utf8Match = cd.match(/filename\*=UTF-8''([^;\s]+)/i);
    if (utf8Match?.[1]) {
      try {
        filename = decodeURIComponent(utf8Match[1]);
      } catch {
        filename = 'iSearch_Project.zip';
      }
    } else {
      const asciiMatch = cd.match(/filename="([^"]+)"/i);
      if (asciiMatch?.[1]) {
        filename = asciiMatch[1];
      }
    }
    return { blob: await res.blob(), filename };
  },

  importProjectBundle: (
    bundle: Record<string, unknown>,
    nameOverride?: string
  ): Promise<RpaProjectDetail> =>
    fetch(`${API_BASE_URL}/api/rpa/projects/import-bundle`, {
      method: 'POST',
      headers: getAuthHeaders(),
      body: JSON.stringify({ bundle, name_override: nameOverride }),
    }).then((res) => parseJsonResponse<RpaProjectDetail>(res)),

  listProjectSnapshots: (
    projectId: string,
    limit = 20
  ): Promise<{ snapshots: RpaProjectSnapshotSummary[] }> =>
    fetch(
      `${API_BASE_URL}/api/rpa/projects/${encodeURIComponent(projectId)}/snapshots?limit=${limit}`,
      {
        method: 'GET',
        headers: getAuthHeaders(),
      }
    ).then((res) => parseJsonResponse<{ snapshots: RpaProjectSnapshotSummary[] }>(res)),

  restoreProjectSnapshot: (
    projectId: string,
    snapshotId: string
  ): Promise<{
    ok: boolean;
    restore: {
      restored_snapshot_id: string;
      backup_snapshot_id: string;
      label: string;
      subflow_count: number;
      module_count: number;
      config_count: number;
    };
    detail: RpaProjectDetail;
  }> =>
    fetch(
      `${API_BASE_URL}/api/rpa/projects/${encodeURIComponent(projectId)}/snapshots/${encodeURIComponent(snapshotId)}/restore`,
      {
        method: 'POST',
        headers: getAuthHeaders(),
      }
    ).then((res) =>
      parseJsonResponse<{
        ok: boolean;
        restore: {
          restored_snapshot_id: string;
          backup_snapshot_id: string;
          label: string;
          subflow_count: number;
          module_count: number;
          config_count: number;
        };
        detail: RpaProjectDetail;
      }>(res)
    ),

  deduplicateSubflows: (
    projectId: string
  ): Promise<{
    ok: boolean;
    dedup: {
      removed_count: number;
      kept_count: number;
      backup_snapshot_id: string | null;
      removed_names: string[];
    };
    detail: RpaProjectDetail;
  }> =>
    fetch(
      `${API_BASE_URL}/api/rpa/projects/${encodeURIComponent(projectId)}/deduplicate-subflows`,
      {
        method: 'POST',
        headers: getAuthHeaders(),
      }
    ).then((res) =>
      parseJsonResponse<{
        ok: boolean;
        dedup: {
          removed_count: number;
          kept_count: number;
          backup_snapshot_id: string | null;
          removed_names: string[];
        };
        detail: RpaProjectDetail;
      }>(res)
    ),

  deleteSubflow: (
    projectId: string,
    subflowId: string
  ): Promise<{ ok: boolean; main_flow?: RpaMainFlow; subflows?: RpaSubflowItem[] }> =>
    fetch(
      `${API_BASE_URL}/api/rpa/projects/${encodeURIComponent(projectId)}/subflows/${encodeURIComponent(subflowId)}`,
      {
        method: 'DELETE',
        headers: getAuthHeaders(),
      }
    ).then((res) =>
      parseJsonResponse<{ ok: boolean; main_flow?: RpaMainFlow; subflows?: RpaSubflowItem[] }>(res)
    ),

  deleteProject: (projectId: string): Promise<{ ok: boolean }> =>
    fetch(`${API_BASE_URL}/api/rpa/projects/${encodeURIComponent(projectId)}`, {
      method: 'DELETE',
      headers: getAuthHeaders(),
    }).then((res) => parseJsonResponse<{ ok: boolean }>(res)),

  createSubflow: (
    projectId: string,
    payload: {
      layer_code: string;
      name: string;
      description?: string;
      inputs?: RpaSubflowParamContract[];
      outputs?: RpaSubflowParamContract[];
      sort_order?: number;
      flow_ir?: RpaSubflowIr;
    }
  ): Promise<{ subflow: RpaSubflowItem; main_flow?: RpaMainFlow }> =>
    fetch(`${API_BASE_URL}/api/rpa/projects/${encodeURIComponent(projectId)}/subflows`, {
      method: 'POST',
      headers: getAuthHeaders(),
      body: JSON.stringify(payload),
    }).then((res) => parseJsonResponse<{ subflow: RpaSubflowItem; main_flow?: RpaMainFlow }>(res)),

  updateSubflow: (
    projectId: string,
    subflowId: string,
    payload: {
      name?: string;
      layer_code?: string;
      description?: string;
      inputs?: RpaSubflowParamContract[];
      outputs?: RpaSubflowParamContract[];
      flow_ir?: RpaSubflowIr;
      acceptance_status?: 'draft' | 'verified';
    }
  ): Promise<{ subflow: RpaSubflowItem }> =>
    fetch(
      `${API_BASE_URL}/api/rpa/projects/${encodeURIComponent(projectId)}/subflows/${encodeURIComponent(subflowId)}`,
      {
        method: 'PUT',
        headers: getAuthHeaders(),
        body: JSON.stringify(payload),
      }
    ).then((res) => parseJsonResponse<{ subflow: RpaSubflowItem }>(res)),

  upsertConfig: (
    projectId: string,
    payload: {
      kind: RpaConfigKind;
      section: string;
      key_name: string;
      default_value: string;
      var_type: string;
      description: string;
    }
  ): Promise<{ config: RpaConfigItem }> =>
    fetch(`${API_BASE_URL}/api/rpa/projects/${encodeURIComponent(projectId)}/configs`, {
      method: 'POST',
      headers: getAuthHeaders(),
      body: JSON.stringify(payload),
    }).then((res) => parseJsonResponse<{ config: RpaConfigItem }>(res)),

  deleteConfig: (projectId: string, configId: string): Promise<{ ok: boolean }> =>
    fetch(
      `${API_BASE_URL}/api/rpa/projects/${encodeURIComponent(projectId)}/configs/${encodeURIComponent(configId)}`,
      {
        method: 'DELETE',
        headers: getAuthHeaders(),
      }
    ).then((res) => parseJsonResponse<{ ok: boolean }>(res)),

  upsertModule: (
    projectId: string,
    payload: { filename: string; summary: string; code: string }
  ): Promise<{ module: RpaModuleItem }> =>
    fetch(`${API_BASE_URL}/api/rpa/projects/${encodeURIComponent(projectId)}/modules`, {
      method: 'POST',
      headers: getAuthHeaders(),
      body: JSON.stringify(payload),
    }).then((res) => parseJsonResponse<{ module: RpaModuleItem }>(res)),

  updateModule: (
    projectId: string,
    moduleId: string,
    payload: { filename: string; summary: string; code: string }
  ): Promise<{ module: RpaModuleItem }> =>
    fetch(
      `${API_BASE_URL}/api/rpa/projects/${encodeURIComponent(projectId)}/modules/${encodeURIComponent(moduleId)}`,
      {
        method: 'PUT',
        headers: getAuthHeaders(),
        body: JSON.stringify(payload),
      }
    ).then((res) => parseJsonResponse<{ module: RpaModuleItem }>(res)),

  deleteModule: (projectId: string, moduleId: string): Promise<{ ok: boolean }> =>
    fetch(
      `${API_BASE_URL}/api/rpa/projects/${encodeURIComponent(projectId)}/modules/${encodeURIComponent(moduleId)}`,
      {
        method: 'DELETE',
        headers: getAuthHeaders(),
      }
    ).then((res) => parseJsonResponse<{ ok: boolean }>(res)),

  createUiElement: (
    projectId: string,
    payload: {
      name: string;
      process_name: string;
      window_class: string;
      window_title: string;
      control_path: unknown;
      notes: string;
    }
  ): Promise<{ ui_element: RpaUiElementItem }> =>
    fetch(`${API_BASE_URL}/api/rpa/projects/${encodeURIComponent(projectId)}/ui-elements`, {
      method: 'POST',
      headers: getAuthHeaders(),
      body: JSON.stringify(payload),
    }).then((res) => parseJsonResponse<{ ui_element: RpaUiElementItem }>(res)),

  deleteUiElement: (projectId: string, elementId: string): Promise<{ ok: boolean }> =>
    fetch(
      `${API_BASE_URL}/api/rpa/projects/${encodeURIComponent(projectId)}/ui-elements/${encodeURIComponent(elementId)}`,
      {
        method: 'DELETE',
        headers: getAuthHeaders(),
      }
    ).then((res) => parseJsonResponse<{ ok: boolean }>(res)),

  clearMessages: (projectId: string): Promise<{ ok: boolean }> =>
    fetch(`${API_BASE_URL}/api/rpa/projects/${encodeURIComponent(projectId)}/messages`, {
      method: 'DELETE',
      headers: getAuthHeaders(),
    }).then((res) => parseJsonResponse<{ ok: boolean }>(res)),

  streamProjectChat: async (
    projectId: string,
    payload: {
      message: string;
      attachments?: Array<{ name: string; mime_type: string; content_base64: string }>;
      stage?: RpaStage;
      subflow_id?: string;
      canvas_scope?: 'main' | 'subflow';
      confirmed?: boolean;
      engine?: RpaEngineMode;
      model?: string;
      execution_mode?: RpaExecutionMode;
      planner_model?: string;
      worker_model?: string;
      orchestrator_require_confirm?: boolean;
      approved_plan_brief?: string;
      use_flow_ir_schema?: boolean;
      auto_apply_ir?: boolean;
      reset_conversation?: boolean;
      mode?: 'normal' | 'regenerate' | 'continue';
      target_message_id?: string;
      selected_node_ids?: string[];
    },
    onEvent: (evt: RpaSseEvent) => void,
    signal?: AbortSignal
  ): Promise<ProjectChatResult> => {
    const res = await fetch(
      `${API_BASE_URL}/api/rpa/projects/${encodeURIComponent(projectId)}/chat`,
      {
        method: 'POST',
        headers: getAuthHeaders(),
        body: JSON.stringify(payload),
        signal,
      }
    );

    if (!res.ok) {
      await parseJsonResponse(res);
    }

    const contentType = (res.headers.get('content-type') || '').toLowerCase();
    if (contentType.includes('application/json')) {
      const json = (await res.json()) as {
        need_confirm?: boolean;
        findings?: SensitiveFinding[];
        message?: string;
      };
      if (json.need_confirm) {
        return {
          kind: 'need_confirm',
          findings: json.findings || [],
          message: json.message || '检测到潜在敏感信息，请确认后再发送',
        };
      }
      return { kind: 'stream_finished' };
    }

    await consumeSseResponse(res, onEvent);
    return { kind: 'stream_finished' };
  },

  getActiveProjectTask: (projectId: string): Promise<{ active_task: RpaActiveTaskState | null }> =>
    fetch(`${API_BASE_URL}/api/rpa/projects/${encodeURIComponent(projectId)}/active-task`, {
      method: 'GET',
      headers: getAuthHeaders(),
    }).then((res) => parseJsonResponse<{ active_task: RpaActiveTaskState | null }>(res)),

  attachProjectTaskStream: async (
    projectId: string,
    jobOrTaskId: string,
    onEvent: (evt: RpaSseEvent) => void,
    signal?: AbortSignal
  ): Promise<void> => {
    const res = await fetch(
      `${API_BASE_URL}/api/rpa/projects/${encodeURIComponent(projectId)}/tasks/${encodeURIComponent(jobOrTaskId)}/stream`,
      {
        method: 'GET',
        headers: getAuthHeaders(false),
        signal,
      }
    );
    if (!res.ok) {
      await parseJsonResponse(res);
    }
    await consumeSseResponse(res, onEvent);
  },

  getServiceLogs: (params?: {
    limit?: number;
    service?: string;
    status?: string;
    q?: string;
    project_id?: string;
  }): Promise<RpaServiceLogsResponse> => {
    const qs = new URLSearchParams();
    if (params?.limit) qs.set('limit', String(params.limit));
    if (params?.service) qs.set('service', params.service);
    if (params?.status) qs.set('status', params.status);
    if (params?.q) qs.set('q', params.q);
    if (params?.project_id) qs.set('project_id', params.project_id);
    const qStr = qs.toString();
    return fetch(`${API_BASE_URL}/api/rpa/service-logs${qStr ? `?${qStr}` : ''}`, {
      method: 'GET',
      headers: getAuthHeaders(),
    }).then((res) => parseJsonResponse<RpaServiceLogsResponse>(res));
  },

  clearServiceLogs: (expiredOnly = false): Promise<{ ok: boolean; removed_files: number; retention_days: number }> =>
    fetch(`${API_BASE_URL}/api/rpa/service-logs?expired_only=${expiredOnly ? 'true' : 'false'}`, {
      method: 'DELETE',
      headers: getAuthHeaders(),
    }).then((res) =>
      parseJsonResponse<{ ok: boolean; removed_files: number; retention_days: number }>(res)
    ),

  // ---------- Phase 3：RPA 知识库（L1~L4）与 Flow-to-Doc ----------

  listKbAssets: (params?: {
    layer?: RpaKbLayer | '';
    status?: RpaKbStatus | '';
    q?: string;
    limit?: number;
  }): Promise<{ assets: RpaKbAsset[]; total: number }> => {
    const qs = new URLSearchParams();
    if (params?.layer) qs.set('layer', params.layer);
    if (params?.status) qs.set('status', params.status);
    if (params?.q) qs.set('q', params.q);
    if (params?.limit) qs.set('limit', String(params.limit));
    const qStr = qs.toString();
    return fetch(`${API_BASE_URL}/api/rpa/kb/assets${qStr ? `?${qStr}` : ''}`, {
      method: 'GET',
      headers: getAuthHeaders(),
    }).then((res) => parseJsonResponse<{ assets: RpaKbAsset[]; total: number }>(res));
  },

  createKbAsset: (payload: {
    layer: RpaKbLayer;
    name: string;
    summary?: string;
    tags?: string[];
    content: Record<string, unknown>;
    user_confirmed?: boolean;
    changelog?: string;
  }): Promise<{
    asset: RpaKbAsset;
    sanitized_replacements: Array<{ field: string; rule: string; original: string; replaced: string }>;
    quality_gate: RpaKbQualityGate;
  }> =>
    fetch(`${API_BASE_URL}/api/rpa/kb/assets`, {
      method: 'POST',
      headers: getAuthHeaders(),
      body: JSON.stringify(payload),
    }).then((res) =>
      parseJsonResponse<{
        asset: RpaKbAsset;
        sanitized_replacements: Array<{ field: string; rule: string; original: string; replaced: string }>;
        quality_gate: RpaKbQualityGate;
      }>(res)
    ),

  getKbAssetDetail: (assetId: string): Promise<{ asset: RpaKbAsset; versions: RpaKbVersion[] }> =>
    fetch(`${API_BASE_URL}/api/rpa/kb/assets/${encodeURIComponent(assetId)}`, {
      method: 'GET',
      headers: getAuthHeaders(),
    }).then((res) => parseJsonResponse<{ asset: RpaKbAsset; versions: RpaKbVersion[] }>(res)),

  updateKbAsset: (
    assetId: string,
    payload: {
      name?: string;
      summary?: string;
      tags?: string[];
      content?: Record<string, unknown>;
      user_confirmed?: boolean;
      changelog?: string;
      force_status?: RpaKbStatus;
    }
  ): Promise<{
    asset: RpaKbAsset;
    versions: RpaKbVersion[];
    sanitized_replacements: Array<{ field: string; rule: string; original: string; replaced: string }>;
    quality_gate: RpaKbQualityGate;
  }> =>
    fetch(`${API_BASE_URL}/api/rpa/kb/assets/${encodeURIComponent(assetId)}`, {
      method: 'PUT',
      headers: getAuthHeaders(),
      body: JSON.stringify(payload),
    }).then((res) =>
      parseJsonResponse<{
        asset: RpaKbAsset;
        versions: RpaKbVersion[];
        sanitized_replacements: Array<{ field: string; rule: string; original: string; replaced: string }>;
        quality_gate: RpaKbQualityGate;
      }>(res)
    ),

  deleteKbAsset: (assetId: string): Promise<{ ok: boolean }> =>
    fetch(`${API_BASE_URL}/api/rpa/kb/assets/${encodeURIComponent(assetId)}`, {
      method: 'DELETE',
      headers: getAuthHeaders(),
    }).then((res) => parseJsonResponse<{ ok: boolean }>(res)),

  diffKbVersions: (
    assetId: string,
    fromVersion: string,
    toVersion: string
  ): Promise<{ asset_id: string; from_version: string; to_version: string; diff: string }> =>
    fetch(
      `${API_BASE_URL}/api/rpa/kb/assets/${encodeURIComponent(assetId)}/diff?from_version=${encodeURIComponent(fromVersion)}&to_version=${encodeURIComponent(toVersion)}`,
      {
        method: 'GET',
        headers: getAuthHeaders(),
      }
    ).then((res) =>
      parseJsonResponse<{ asset_id: string; from_version: string; to_version: string; diff: string }>(res)
    ),

  promoteProjectToKb: (payload: {
    project_id: string;
    subflow_id?: string;
    module_ids?: string[];
    ui_element_ids?: string[];
    tags?: string[];
    user_confirmed?: boolean;
    dry_run?: boolean;
  }): Promise<{
    dry_run: boolean;
    saved_count?: number;
    assets?: RpaKbAsset[];
    candidates: RpaLegacyCandidate[];
  }> =>
    fetch(`${API_BASE_URL}/api/rpa/kb/promote-from-project`, {
      method: 'POST',
      headers: getAuthHeaders(),
      body: JSON.stringify(payload),
    }).then((res) =>
      parseJsonResponse<{
        dry_run: boolean;
        saved_count?: number;
        assets?: RpaKbAsset[];
        candidates: RpaLegacyCandidate[];
      }>(res)
    ),

  importLegacyKb: (payload: {
    flow_copies?: Array<Record<string, unknown>>;
    python_modules?: Array<{ filename: string; summary?: string; code: string }>;
    tags?: string[];
    user_confirmed?: boolean;
    dry_run?: boolean;
  }): Promise<{
    dry_run: boolean;
    saved_count?: number;
    assets?: RpaKbAsset[];
    candidates?: RpaLegacyCandidate[];
  }> =>
    fetch(`${API_BASE_URL}/api/rpa/kb/import-legacy`, {
      method: 'POST',
      headers: getAuthHeaders(),
      body: JSON.stringify(payload),
    }).then((res) =>
      parseJsonResponse<{
        dry_run: boolean;
        saved_count?: number;
        assets?: RpaKbAsset[];
        candidates?: RpaLegacyCandidate[];
      }>(res)
    ),

  applyKbAsset: (
    assetId: string,
    payload: {
      project_id: string;
      target_subflow_id?: string;
      create_new_subflow?: boolean;
    }
  ): Promise<{ ok: boolean; applied: Record<string, unknown> }> =>
    fetch(`${API_BASE_URL}/api/rpa/kb/assets/${encodeURIComponent(assetId)}/apply`, {
      method: 'POST',
      headers: getAuthHeaders(),
      body: JSON.stringify(payload),
    }).then((res) => parseJsonResponse<{ ok: boolean; applied: Record<string, unknown> }>(res)),

  parseKbComponent: (
    flowCopy: Record<string, unknown>
  ): Promise<{
    components: RpaParsedComponentSpec[];
    primary: RpaParsedComponentSpec | null;
    node_count: number;
  }> =>
    fetch(`${API_BASE_URL}/api/rpa/kb/parse-component`, {
      method: 'POST',
      headers: getAuthHeaders(),
      body: JSON.stringify({ flow_copy: flowCopy }),
    }).then((res) =>
      parseJsonResponse<{
        components: RpaParsedComponentSpec[];
        primary: RpaParsedComponentSpec | null;
        node_count: number;
      }>(res)
    ),

  // ---------- 自定义外部模型 API 提供商管理 ----------

  listModelProviders: (): Promise<{ providers: RpaCustomModelProvider[] }> =>
    fetch(`${API_BASE_URL}/api/rpa/models/providers`, {
      method: 'GET',
      headers: getAuthHeaders(),
    }).then((res) => parseJsonResponse<{ providers: RpaCustomModelProvider[] }>(res)),

  createModelProvider: (payload: {
    name: string;
    protocol: RpaModelProtocol;
    base_url: string;
    api_key: string;
    model_id: string;
    role_hint?: RpaModelRoleHint;
    extra_headers?: Record<string, string>;
    enabled?: boolean;
  }): Promise<{ provider: RpaCustomModelProvider }> =>
    fetch(`${API_BASE_URL}/api/rpa/models/providers`, {
      method: 'POST',
      headers: getAuthHeaders(),
      body: JSON.stringify(payload),
    }).then((res) => parseJsonResponse<{ provider: RpaCustomModelProvider }>(res)),

  updateModelProvider: (
    providerId: string,
    payload: {
      name?: string;
      protocol?: RpaModelProtocol;
      base_url?: string;
      api_key?: string;
      model_id?: string;
      role_hint?: RpaModelRoleHint;
      extra_headers?: Record<string, string>;
      enabled?: boolean;
    }
  ): Promise<{ provider: RpaCustomModelProvider }> =>
    fetch(`${API_BASE_URL}/api/rpa/models/providers/${encodeURIComponent(providerId)}`, {
      method: 'PUT',
      headers: getAuthHeaders(),
      body: JSON.stringify(payload),
    }).then((res) => parseJsonResponse<{ provider: RpaCustomModelProvider }>(res)),

  deleteModelProvider: (providerId: string): Promise<{ ok: boolean; deleted_id: string }> =>
    fetch(`${API_BASE_URL}/api/rpa/models/providers/${encodeURIComponent(providerId)}`, {
      method: 'DELETE',
      headers: getAuthHeaders(),
    }).then((res) => parseJsonResponse<{ ok: boolean; deleted_id: string }>(res)),

  testModelProvider: (payload: {
    provider_id?: string;
    protocol?: RpaModelProtocol;
    base_url?: string;
    api_key?: string;
    model_id?: string;
    extra_headers?: Record<string, string>;
  }): Promise<RpaModelProviderTestResult> =>
    fetch(`${API_BASE_URL}/api/rpa/models/providers/test`, {
      method: 'POST',
      headers: getAuthHeaders(),
      body: JSON.stringify(payload),
    }).then((res) => parseJsonResponse<RpaModelProviderTestResult>(res)),

  exportProjectManual: (
    projectId: string,
    payload: {
      manual_type?: RpaManualType;
      title?: string;
      save_to_notes?: boolean;
      folder_name?: string;
      include_module_code_pages?: boolean;
      include_docx?: boolean;
      include_xlsx?: boolean;
    }
  ): Promise<RpaManualExportResult> =>
    fetch(`${API_BASE_URL}/api/rpa/projects/${encodeURIComponent(projectId)}/export-manual`, {
      method: 'POST',
      headers: getAuthHeaders(),
      body: JSON.stringify(payload),
    }).then((res) => parseJsonResponse<RpaManualExportResult>(res)),

  // ---------- M2 客户机免安装绿色代理 & 目标环境探测 / 直推工程 ----------

  listClientAgents: (): Promise<{ agents: RpaClientAgentInfo[] }> =>
    fetch(`${API_BASE_URL}/api/rpa/client-agents`, {
      method: 'GET',
      headers: getAuthHeaders(),
    }).then((res) => parseJsonResponse<{ agents: RpaClientAgentInfo[] }>(res)),

  callClientAgentRpc: (
    agentId: string,
    payload: { action: string; params?: Record<string, unknown>; timeout_seconds?: number }
  ): Promise<{ ok: boolean; agent_id: string; result: Record<string, unknown> }> =>
    fetch(`${API_BASE_URL}/api/rpa/client-agents/${encodeURIComponent(agentId)}/rpc`, {
      method: 'POST',
      headers: getAuthHeaders(),
      body: JSON.stringify(payload),
    }).then((res) =>
      parseJsonResponse<{ ok: boolean; agent_id: string; result: Record<string, unknown> }>(res)
    ),

  downloadClientAgentPackage: async (): Promise<{ blob: Blob; filename: string }> => {
    const loc = typeof window !== 'undefined' ? window.location : null;
    const isLocalHost =
      !loc || loc.hostname === 'localhost' || loc.hostname === '127.0.0.1';
    const qs = !isLocalHost && loc?.origin ? `?origin=${encodeURIComponent(loc.origin)}` : '';
    const res = await fetch(`${API_BASE_URL}/api/rpa/client-agents/download-package${qs}`, {
      method: 'GET',
      headers: getAuthHeaders(false),
    });
    if (!res.ok) {
      await parseJsonResponse(res);
    }
    const blob = await res.blob();
    return { blob, filename: 'DCM_ClientAgent.zip' };
  },

  runProjectEnvProbe: (
    projectId: string,
    payload: {
      agent_id?: string;
      target_apps?: string[];
      target_paths?: string[];
      capture_screenshot?: boolean;
    }
  ): Promise<RpaProjectEnvProbeResponse> =>
    fetch(`${API_BASE_URL}/api/rpa/projects/${encodeURIComponent(projectId)}/env-probe`, {
      method: 'POST',
      headers: getAuthHeaders(),
      body: JSON.stringify(payload),
    }).then((res) => parseJsonResponse<RpaProjectEnvProbeResponse>(res)),

  syncProjectToAgent: (
    projectId: string,
    payload: {
      agent_id?: string;
      target_dir?: string;
      preserve_config?: boolean;
      force_when_studio_running?: boolean;
      auto_reload_studio?: boolean;
      open_studio_after?: boolean;
    }
  ): Promise<RpaSyncToAgentResponse> =>
    fetch(`${API_BASE_URL}/api/rpa/projects/${encodeURIComponent(projectId)}/sync-to-agent`, {
      method: 'POST',
      headers: getAuthHeaders(),
      body: JSON.stringify(payload),
    }).then((res) => parseJsonResponse<RpaSyncToAgentResponse>(res)),

  // ---------- M3 / M5 客户机实机试跑（设计器原生 / 无头）与 AI ReAct 自动修复 ----------

  listRunRecords: (
    projectId: string,
    limit = 20
  ): Promise<{ records: RpaRunRecord[] }> =>
    fetch(
      `${API_BASE_URL}/api/rpa/projects/${encodeURIComponent(projectId)}/run-records?limit=${limit}`,
      {
        method: 'GET',
        headers: getAuthHeaders(),
      }
    ).then((res) => parseJsonResponse<{ records: RpaRunRecord[] }>(res)),

  runProjectOnAgent: (
    projectId: string,
    payload: {
      agent_id?: string;
      target_dir?: string;
      entry_flow?: string;
      timeout_seconds?: number;
      preserve_config?: boolean;
      force_when_studio_running?: boolean;
      auto_reload_studio?: boolean;
      require_draft_mail?: boolean;
      run_engine?: RpaRunEngine;
      studio_run_mode?: RpaStudioRunMode;
    },
    signal?: AbortSignal
  ): Promise<RpaRunOnAgentResponse> =>
    fetch(`${API_BASE_URL}/api/rpa/projects/${encodeURIComponent(projectId)}/run-on-agent`, {
      method: 'POST',
      headers: getAuthHeaders(),
      body: JSON.stringify(payload),
      signal,
    }).then((res) => parseJsonResponse<RpaRunOnAgentResponse>(res)),

  stopProjectAgentRun: (
    projectId: string,
    payload?: { agent_id?: string; force_kill_executor?: boolean }
  ): Promise<{ ok: boolean; stopped?: boolean; message?: string; actions?: string[] }> =>
    fetch(`${API_BASE_URL}/api/rpa/projects/${encodeURIComponent(projectId)}/stop-agent-run`, {
      method: 'POST',
      headers: getAuthHeaders(),
      body: JSON.stringify(payload || {}),
    }).then((res) =>
      parseJsonResponse<{ ok: boolean; stopped?: boolean; message?: string; actions?: string[] }>(res)
    ),

  precompileCheckProject: (
    projectId: string
  ): Promise<{ ok: boolean; quality_check: RpaQualityCheckResult }> =>
    fetch(`${API_BASE_URL}/api/rpa/projects/${encodeURIComponent(projectId)}/precompile-check`, {
      method: 'POST',
      headers: getAuthHeaders(),
    }).then((res) =>
      parseJsonResponse<{ ok: boolean; quality_check: RpaQualityCheckResult }>(res)
    ),

  streamProjectReactLoop: async (
    projectId: string,
    payload: {
      agent_id?: string;
      target_dir?: string;
      entry_flow?: string;
      max_rounds?: number;
      timeout_seconds?: number;
      force_when_studio_running?: boolean;
      auto_reload_studio?: boolean;
      require_draft_mail?: boolean;
      run_engine?: RpaRunEngine;
      studio_run_mode?: RpaStudioRunMode;
      engine?: RpaEngineMode;
      model?: string;
    },
    onEvent: (evt: RpaReactLoopEvent) => void,
    signal?: AbortSignal
  ): Promise<void> => {
    const res = await fetch(
      `${API_BASE_URL}/api/rpa/projects/${encodeURIComponent(projectId)}/react-loop`,
      {
        method: 'POST',
        headers: getAuthHeaders(),
        body: JSON.stringify(payload),
        signal,
      }
    );
    if (!res.ok) {
      await parseJsonResponse(res);
    }
    await consumeSseResponse<RpaReactLoopEvent>(res, onEvent);
  },

  // ---------- M4 / M5 SIT 自动化测试、日志回传与控制台资产清单 ----------

  listSitExecutions: (
    projectId: string,
    limit = 10
  ): Promise<{ executions: RpaSitExecutionRecord[] }> =>
    fetch(
      `${API_BASE_URL}/api/rpa/projects/${encodeURIComponent(projectId)}/sit-executions?limit=${limit}`,
      {
        method: 'GET',
        headers: getAuthHeaders(),
      }
    ).then((res) => parseJsonResponse<{ executions: RpaSitExecutionRecord[] }>(res)),

  runProjectSitSuite: (
    projectId: string,
    payload: {
      agent_id?: string;
      target_dir?: string;
      case_scope?: 'all_subflows' | 'main_only';
      timeout_seconds?: number;
      require_draft_mail?: boolean;
      collect_outlook_drafts?: boolean;
      capture_final_screenshot?: boolean;
      force_when_studio_running?: boolean;
      auto_reload_studio?: boolean;
      run_engine?: RpaRunEngine;
    }
  ): Promise<{ ok: boolean; code?: string; message?: string; execution?: RpaSitExecutionRecord | null }> =>
    fetch(`${API_BASE_URL}/api/rpa/projects/${encodeURIComponent(projectId)}/run-sit-suite`, {
      method: 'POST',
      headers: getAuthHeaders(),
      body: JSON.stringify(payload),
    }).then((res) =>
      parseJsonResponse<{ ok: boolean; code?: string; message?: string; execution?: RpaSitExecutionRecord | null }>(res)
    ),

  getConsoleAssetsTodo: (projectId: string): Promise<RpaConsoleAssetsTodo> =>
    fetch(
      `${API_BASE_URL}/api/rpa/projects/${encodeURIComponent(projectId)}/console-assets-todo`,
      {
        method: 'GET',
        headers: getAuthHeaders(),
      }
    ).then((res) => parseJsonResponse<RpaConsoleAssetsTodo>(res)),

  fetchLatestStudioLog: (
    projectId: string,
    payload: {
      agent_id?: string;
      entry_flow?: string;
      capture_screenshot?: boolean;
    }
  ): Promise<RpaFetchStudioLogResponse> =>
    fetch(
      `${API_BASE_URL}/api/rpa/projects/${encodeURIComponent(projectId)}/fetch-studio-log`,
      {
        method: 'POST',
        headers: getAuthHeaders(),
        body: JSON.stringify(payload),
      }
    ).then((res) => parseJsonResponse<RpaFetchStudioLogResponse>(res)),

  verifyProjectRequirements: (
    projectId: string,
    payload: {
      user_note?: string;
      engine?: RpaEngineMode;
      model?: string;
      run_record_id?: string;
      attempt?: number;
    }
  ): Promise<RpaRequirementAuditResponse> =>
    fetch(
      `${API_BASE_URL}/api/rpa/projects/${encodeURIComponent(projectId)}/verify-requirements`,
      {
        method: 'POST',
        headers: getAuthHeaders(),
        body: JSON.stringify(payload),
      }
    ).then((res) => parseJsonResponse<RpaRequirementAuditResponse>(res)),

  // ---------- M5 官方参考手册 & ubpa SDK 扩展知识库 ----------

  listRefDocs: (): Promise<{ docs: RpaRefDocItem[] }> =>
    fetch(`${API_BASE_URL}/api/rpa/kb/ref-docs`, {
      method: 'GET',
      headers: getAuthHeaders(),
    }).then((res) => parseJsonResponse<{ docs: RpaRefDocItem[] }>(res)),

  searchRefDocs: (
    q: string,
    docType = '',
    topK = 8
  ): Promise<{ hits: RpaRefChunkHit[]; total: number }> => {
    const qs = new URLSearchParams({ q, doc_type: docType, top_k: String(topK) }).toString();
    return fetch(`${API_BASE_URL}/api/rpa/kb/ref-docs/search?${qs}`, {
      method: 'GET',
      headers: getAuthHeaders(),
    }).then((res) => parseJsonResponse<{ hits: RpaRefChunkHit[]; total: number }>(res));
  },

  importRefDoc: (payload: {
    source_key?: string;
    title: string;
    doc_type?: string;
    version?: string;
    filename?: string;
    content_base64?: string;
    content_text?: string;
  }): Promise<{ ok: boolean; doc: RpaRefDocItem }> =>
    fetch(`${API_BASE_URL}/api/rpa/kb/ref-docs/import`, {
      method: 'POST',
      headers: getAuthHeaders(),
      body: JSON.stringify(payload),
    }).then((res) => parseJsonResponse<{ ok: boolean; doc: RpaRefDocItem }>(res)),

  deleteRefDoc: (docId: string): Promise<{ ok: boolean }> =>
    fetch(`${API_BASE_URL}/api/rpa/kb/ref-docs/${encodeURIComponent(docId)}`, {
      method: 'DELETE',
      headers: getAuthHeaders(),
    }).then((res) => parseJsonResponse<{ ok: boolean }>(res)),
};
