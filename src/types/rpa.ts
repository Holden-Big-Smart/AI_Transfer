// src/types/rpa.ts

export type RpaStage =
  | 'requirements'
  | 'env_probe'
  | 'planning'
  | 'development'
  | 'debugging'
  | 'delivery';

export interface RpaClientAgentInfo {
  agent_id: string;
  hostname: string;
  os_user?: string;
  isrpa_dir?: string;
  python_version?: string;
  studio_running?: boolean;
  capabilities?: string[];
  worker_pid?: number | null;
  connected_at?: number;
  last_seen?: number;
  online: boolean;
}

export interface RpaEnvProbeCheckItem {
  id: string;
  title: string;
  status: 'ok' | 'warn' | 'error';
  detail: string;
}

export interface RpaEnvProbeReport {
  ok?: boolean;
  probed_at?: string;
  host?: {
    hostname?: string;
    os?: string;
    os_version?: string;
    os_release?: string;
    architecture?: string;
    username?: string;
    python_version?: string;
    screen_width?: number;
    screen_height?: number;
    is_screen_locked?: number | null;
  };
  isrpa?: {
    installed?: boolean;
    root_dir?: string;
    studio_exe?: string;
    player_exe?: string;
    python_exe?: string;
    studio_running?: boolean;
    player_running?: boolean;
    packages?: Record<string, boolean>;
  };
  office_and_apps?: {
    outlook?: { registered?: boolean | null; running?: boolean };
    excel?: { registered?: boolean | null; running?: boolean };
    browser_running?: { chrome?: boolean; msedge?: boolean };
    target_apps?: Array<{
      name: string;
      running: boolean;
      matched_processes: string[];
      matched_windows: string[];
    }>;
  };
  pro_dir_check?: {
    path: string;
    exists: boolean;
    is_dir: boolean;
    writable: boolean;
    has_project_pro?: boolean;
    free_gb?: number | null;
  } | null;
  target_paths?: Array<{
    path: string;
    exists: boolean;
    is_dir: boolean;
    writable: boolean;
  }>;
  visible_windows?: Array<{
    hwnd?: number;
    pid?: number;
    process_name?: string;
    window_class?: string;
    title: string;
  }>;
  summary_checks?: RpaEnvProbeCheckItem[];
}

export interface RpaProjectEnvProbeResponse {
  ok: boolean;
  agent_id: string;
  report: RpaEnvProbeReport;
  screenshot?: {
    ok?: boolean;
    mime_type?: string;
    width?: number;
    height?: number;
    image_base64?: string;
    error?: string;
  } | null;
}

export type RpaSyncToAgentResponse = {
  ok: boolean;
  agent_id: string;
  code?: string;
  message?: string;
  target_dir?: string;
  written_files?: number;
  backup_zip?: string;
  config_preserved?: boolean;
  project_pro_path?: string;
  studio_running?: boolean;
  studio_opened?: boolean;
  studio_reopened?: boolean;
};

export type RpaAutonomyMode = 'segmented' | 'full_auto';
export type RpaRunEngine = 'studio' | 'headless';
export type RpaStudioReloadMode = 'manual_prompt' | 'auto_reload';
export type RpaStudioRunMode = 'auto' | 'f5' | 'f6' | 'f7' | 'f8';

export interface RpaRefDocItem {
  id: string;
  source_key: string;
  title: string;
  doc_type: 'docx_manual' | 'ubpa_sdk' | 'markdown' | string;
  version: string;
  chunk_count: number;
  total_chars: number;
  updated_by?: string;
  created_at?: string;
  updated_at?: string;
}

export interface RpaRefChunkHit {
  id: string;
  source_key: string;
  doc_type: string;
  section_path: string;
  title: string;
  content: string;
  _score?: number;
}

export interface RpaConsoleAssetsTodo {
  project_id: string;
  config_filename: string;
  markdown: string;
  cloud_vars: RpaConfigItem[];
}

export interface RpaFetchStudioLogResponse {
  ok: boolean;
  agent_id?: string;
  log?: {
    ok?: boolean;
    run_ok?: boolean;
    run_engine?: string;
    session_id?: string;
    proc_name?: string;
    log_path?: string;
    executor_log_path?: string;
    cmd_code?: string;
    cmd_msg?: string;
    last_step?: RpaRunLastStep | null;
    steps_count?: number;
    executed_steps?: RpaRunLastStep[];
    traceback?: string;
    stdout?: string;
    stderr?: string;
    screenshot_b64?: string;
    main_py_excerpt?: string;
    message?: string;
  };
  record?: RpaRunRecord | null;
}

export interface RpaRunLastStep {
  flow?: string;
  node_id?: string;
  title?: string;
}

export interface RpaRunRecord {
  id: string;
  project_id: string;
  agent_id: string;
  entry_flow: string;
  autonomy_mode: RpaAutonomyMode | string;
  round_no: number;
  status: 'success' | 'error' | 'timeout' | 'blocked' | 'cancelled';
  returncode: number;
  last_step?: RpaRunLastStep | null;
  stdout: string;
  stderr: string;
  traceback: string;
  screenshot_b64: string;
  main_py_excerpt?: string;
  evidence_files: Array<{ name?: string; path?: string; size?: number }>;
  duration_ms: number;
  created_at: string;
}

export interface RpaRunOnAgentResponse {
  ok: boolean;
  phase: 'sync' | 'run';
  agent_id: string;
  target_dir: string;
  code?: string;
  message?: string;
  sync?: RpaSyncToAgentResponse;
  run?: Record<string, unknown> | null;
  record?: RpaRunRecord | null;
}

export interface RpaReactLoopEvent {
  type:
    | 'react_start'
    | 'round_start'
    | 'run_result'
    | 'react_blocked'
    | 'diagnosing'
    | 'ai_delta'
    | 'patched'
    | 'react_done'
    | 'react_error';
  project_id?: string;
  round_no?: number;
  max_rounds?: number;
  entry_flow?: string;
  autonomy_mode?: string;
  model_label?: string;
  status_text?: string;
  ok?: boolean;
  phase?: string;
  code?: string;
  status?: string;
  message?: string;
  target_subflow?: string;
  last_step?: RpaRunLastStep | null;
  content?: string;
  snapshot_id?: string;
  message_id?: string;
  applied?: Record<string, unknown>;
  sync_manifest?: Record<string, unknown>;
  quality_check?: RpaQualityCheckResult | null;
  record?: RpaRunRecord | null;
  summary_message_id?: string;
  has_screenshot?: boolean;
}

export type RpaChatSendMode = 'chat' | 'auto_dev' | 'autopilot';

export type RpaAutopilotPhase =
  | 'analyze'
  | 'env_probe'
  | 'dev_subflows'
  | 'precompile'
  | 'react_fix'
  | 'verify_reqs'
  | 'sit_test'
  | 'done'
  | 'failed'
  | 'stopped';

export interface RpaRequirementAuditItem {
  req: string;
  status: 'pass' | 'partial' | 'gap' | string;
  evidence: string;
  fix_suggestion?: string;
}

export interface RpaRequirementAuditResponse {
  ok: boolean;
  overall_passed: boolean;
  summary: string;
  items: RpaRequirementAuditItem[];
  gap_count: number;
  gap_fix_prompt: string;
  report_markdown: string;
  message_id: string;
}

export interface RpaAutopilotStep {
  phase: RpaAutopilotPhase;
  label: string;
  detail?: string;
}

export interface RpaAutopilotLogEntry {
  id: string;
  time: string;
  phase: RpaAutopilotPhase;
  status: 'info' | 'ok' | 'warn' | 'err';
  text: string;
}

export interface RpaSitCaseResult {
  case_no: string;
  flow_name: string;
  spec_ref: string;
  status: 'Pass' | 'Fail' | 'Blocked' | string;
  actual_result: string;
  error_summary?: string;
  duration_ms: number;
  executor: string;
  executed_at: string;
  evidence_names?: string[];
}

export interface RpaSitEvidenceItem {
  name: string;
  rel_path: string;
  kind: 'screenshot' | 'log' | 'mail_msg' | 'data' | 'other' | string;
  size: number;
  mtime?: number;
  preview_b64?: string;
  mime_type?: string;
  excerpt?: string;
}

export interface RpaSitOutlookDraft {
  subject: string;
  to: string;
  cc?: string;
  created_at?: string;
  body_preview?: string;
  saved_msg_rel_path?: string;
}

export interface RpaSitExecutionRecord {
  id: string;
  project_id: string;
  agent_id: string;
  status: 'passed' | 'failed' | 'blocked' | string;
  total_cases: number;
  passed_cases: number;
  failed_cases: number;
  blocked_cases: number;
  results: RpaSitCaseResult[];
  evidence?: {
    ok?: boolean;
    collected_at?: string;
    summary?: Record<string, number>;
    items?: RpaSitEvidenceItem[];
    outlook_drafts?: RpaSitOutlookDraft[];
    outlook_drafts_note?: string;
    final_screenshot_b64?: string;
    message?: string;
  };
  created_at: string;
}

export type RpaConfigKind = 'config_ini' | 'cloud_var' | 'node_ptag' | 'self_var';

export type RpaEngineMode = 'auto' | 'agy' | 'fallback';

export interface RpaFlowNode {
  id: string;
  original_tag?: string;
  type: string;
  title: string;
  note?: string;
  params: Record<string, unknown>;
  pos: { x: number; y: number };
  needs_pickup?: boolean;
}

export interface RpaFlowEdge {
  source: string;
  source_pin: string;
  target: string;
  target_pin: string;
  kind: 'flow' | 'data';
}

export interface RpaSubflowIr {
  subflow_id: string;
  name: string;
  nodes: RpaFlowNode[];
  edges: RpaFlowEdge[];
  external_edges?: RpaFlowEdge[];
}

export interface RpaRequirementChecklistItem {
  id: string;
  title: string;
  desc: string;
  checked: boolean;
}

export interface RpaRequirementsLedger {
  checklist: RpaRequirementChecklistItem[];
  notes?: string;
}

export interface RpaSubflowParamContract {
  name: string;
  type?: string;
  desc?: string;
}

export type RpaMainNodeKind = 'start' | 'subflow' | 'logic';

export interface RpaMainFlowNode {
  id: string;
  node_kind?: RpaMainNodeKind;
  subflow_id?: string;
  type?: string;
  title?: string;
  note?: string;
  params?: Record<string, unknown>;
  pos: { x: number; y: number };
}

export interface RpaMainFlowEdge {
  id: string;
  source?: string;
  target?: string;
  source_subflow_id?: string;
  target_subflow_id?: string;
  source_pin?: string;
  target_pin?: string;
  kind?: 'flow' | 'exception';
  data_contract?: string;
}

export interface RpaMainFlow {
  nodes: RpaMainFlowNode[];
  edges: RpaMainFlowEdge[];
}

export interface RpaProjectSummary {
  id: string;
  owner_user_id: string;
  owner_name: string;
  name: string;
  description: string;
  pro_dir: string;
  stage: RpaStage;
  agy_conversation_id: string;
  requirements_ledger: RpaRequirementsLedger;
  main_flow?: RpaMainFlow;
  env_probe_report?: RpaEnvProbeReport;
  target_agent_id?: string;
  autonomy_mode?: RpaAutonomyMode;
  config_filename?: string;
  run_engine?: RpaRunEngine;
  studio_reload_mode?: RpaStudioReloadMode;
  subflow_count?: number;
  module_count?: number;
  created_at: string;
  updated_at: string;
}

export interface RpaSubflowItem {
  id: string;
  project_id: string;
  layer_code: string;
  name: string;
  description?: string;
  inputs?: RpaSubflowParamContract[];
  outputs?: RpaSubflowParamContract[];
  sort_order: number;
  flow_ir: RpaSubflowIr;
  acceptance_status: 'draft' | 'verified';
  updated_at: string;
}

export interface RpaConfigItem {
  id: string;
  project_id: string;
  kind: RpaConfigKind;
  section: string;
  key_name: string;
  default_value: string;
  var_type: string;
  description: string;
  updated_at: string;
}

export interface RpaModuleItem {
  id: string;
  project_id: string;
  filename: string;
  summary: string;
  code: string;
  updated_at: string;
}

export interface RpaUiElementItem {
  id: string;
  project_id: string;
  name: string;
  process_name: string;
  window_class: string;
  window_title: string;
  control_path: unknown;
  notes: string;
  updated_at: string;
}

export interface RpaChatAttachmentInput {
  name: string;
  mime_type: string;
  content_base64: string;
  size: number;
  is_image: boolean;
  preview_url?: string;
}

export interface RpaChatAttachmentMeta {
  name: string;
  mime_type: string;
  size: number;
  is_image: boolean;
  extracted_chars?: number;
}

export interface RpaQualityIssue {
  severity: 'error' | 'warning';
  rule: string;
  location: string;
  message: string;
}

export interface RpaQualityCheckResult {
  passed: boolean;
  error_count: number;
  warning_count: number;
  issues: RpaQualityIssue[];
  fix_prompt?: string;
}

export interface RpaClarificationOption {
  value: string;
  label: string;
  recommended?: boolean;
}

export interface RpaClarificationItem {
  id: string;
  question: string;
  type: 'single' | 'multi' | 'text';
  required?: boolean;
  options?: RpaClarificationOption[];
  note_placeholder?: string;
}

export interface RpaClarificationForm {
  title: string;
  description?: string;
  items: RpaClarificationItem[];
}

export interface RpaSyncModuleChange {
  filename: string;
  bare_name: string;
  action: 'added' | 'modified';
  added_lines: number;
  removed_lines: number;
  summary?: string;
}

export interface RpaSyncSubflowNodeRef {
  id: string;
  title: string;
  type?: string;
  changed_fields?: string[];
}

export interface RpaSyncSubflowChange {
  subflow_id: string;
  name: string;
  action: 'added' | 'modified';
  added_nodes: RpaSyncSubflowNodeRef[];
  modified_nodes: RpaSyncSubflowNodeRef[];
  removed_nodes: RpaSyncSubflowNodeRef[];
  edges_changed: boolean;
  sync_hint: string;
}

export interface RpaSyncConfigChange {
  kind: string;
  section: string;
  key_name: string;
  action: 'added' | 'modified';
  default_value: string;
  description: string;
}

export interface RpaSyncManifest {
  has_changes: boolean;
  total_items: number;
  modules_changed: RpaSyncModuleChange[];
  subflows_changed: RpaSyncSubflowChange[];
  configs_changed: RpaSyncConfigChange[];
  main_flow_changed: boolean;
  main_flow_summary: string;
  summary_text: string;
}

export interface RpaProjectSnapshotSummary {
  id: string;
  message_id: string;
  kind: string;
  label: string;
  created_at: string;
  subflow_count: number;
  module_count: number;
  main_node_count: number;
}

export interface RpaChatMessage {
  id: string;
  project_id: string;
  user_id: string;
  stage: RpaStage;
  role: 'user' | 'assistant';
  content: string;
  meta?: {
    subflow_id?: string | null;
    attachments?: RpaChatAttachmentMeta[];
    has_flow_ir?: boolean;
    applied_summary?: {
      subflow_id?: string | null;
      modules?: string[];
      configs?: string[];
    } | null;
    sync_manifest?: RpaSyncManifest | null;
    before_snapshot_id?: string | null;
    quality_check?: RpaQualityCheckResult | null;
    clarification_form?: RpaClarificationForm | null;
    error?: string;
    interrupted?: boolean;
    mode?: 'normal' | 'regenerate' | 'continue';
    selected_node_ids?: string[];
    selected_node_labels?: string[];
    usage?: Record<string, unknown>;
    model?: string;
    execution_mode?: RpaExecutionMode;
    planner_model?: string;
    worker_model?: string;
    worker_skipped?: boolean;
    awaiting_plan_approval?: boolean;
    pending_plan_brief?: string;
    planner_skipped_approved?: boolean;
    kb_matches?: RpaKbMatchSummary[];
    react_round?: number;
    react_summary?: boolean;
    react_status?: string;
    entry_flow?: string;
    record_id?: string;
    model_label?: string;
    snapshot_id?: string;
    requirement_audit?: boolean;
    audit_passed?: boolean;
    audit_attempt?: number;
    audit_summary?: string;
    gap_count?: number;
  };
  seq_no: number;
  created_at?: string;
}

export interface RpaActiveTaskState {
  job_id: string;
  task_id: string;
  project_id: string;
  user_id: string;
  status: 'queued' | 'running' | 'done' | 'error' | 'cancelled';
  mode?: 'normal' | 'regenerate' | 'continue';
  stage: string;
  subflow_id?: string;
  canvas_scope?: 'main' | 'subflow';
  model?: string;
  status_text?: string;
  partial_text?: string;
  started_at?: number;
  updated_at?: number;
  user_message_id?: string;
  assistant_message_id?: string;
  applied_summary?: {
    subflow_id?: string | null;
    modules?: string[];
    configs?: string[];
  } | null;
  sync_manifest?: RpaSyncManifest | null;
  before_snapshot_id?: string | null;
  error_message?: string;
}

export interface RpaServiceLogItem {
  ts: string;
  ts_epoch: number;
  service: string;
  action: string;
  status: string;
  level: string;
  duration_ms: number | null;
  project_id: string;
  task_id: string;
  user_id: string;
  detail: Record<string, unknown>;
}

export interface RpaServiceLogsResponse {
  logs: RpaServiceLogItem[];
  retention_days: number;
  log_files: string[];
}

export type RpaKbLayer = 'L1' | 'L2' | 'L3' | 'L4' | 'L5';

export type RpaKbStatus = 'draft' | 'verified';

export interface RpaKbMatchSummary {
  id: string;
  layer: RpaKbLayer;
  name: string;
  current_version: string;
  match_reason?: string;
}

export interface RpaKbAsset {
  id: string;
  layer: RpaKbLayer;
  name: string;
  summary: string;
  tags: string[];
  content: Record<string, unknown>;
  status: RpaKbStatus;
  use_count: number;
  current_version: string;
  owner_user_id: string;
  created_at?: string;
  updated_at?: string;
  _score?: number;
  _match_reason?: string;
}

export interface RpaKbVersion {
  id: string;
  asset_id: string;
  version: string;
  changelog: string;
  content: Record<string, unknown>;
  author_user_id: string;
  created_at?: string;
}

export interface RpaKbQualityGate {
  passed: boolean;
  target_status: RpaKbStatus;
  issues: string[];
  warnings: HardcodeWarning[];
}

export interface RpaLegacyCandidate {
  layer: RpaKbLayer;
  name: string;
  summary: string;
  tags: string[];
  content: Record<string, unknown>;
  sanitized_replacements: Array<{ field: string; rule: string; original: string; replaced: string }>;
  quality_gate: RpaKbQualityGate;
}

export interface RpaParsedComponentSpec {
  title: string;
  node_subtype: string;
  ir_type: string;
  note: string;
  ret_pins: string[];
  output_var_example: string;
  input_params: Record<string, unknown>;
  data_edges: Array<{ source: string; source_pin: string; target: string; target_pin: string }>;
  suggested_name: string;
  suggested_tags: string[];
  suggested_binding_guide: string;
  sample_flow_ir: Record<string, unknown>;
}

export type RpaManualType = 'user' | 'test' | 'ops' | 'sit';

export interface RpaManualExportResult {
  manual_type?: RpaManualType;
  title: string;
  manual_markdown: string;
  manual_html: string;
  config_ini_text: string;
  stats: {
    subflow_count: number;
    node_count: number;
    module_count: number;
    config_count: number;
    pickup_count: number;
    hardcode_warning_count: number;
  };
  saved_note?: {
    id: string;
    title: string;
    folder_id: string;
    folder_name: string;
  } | null;
  docx_base64?: string;
  docx_filename?: string;
  xlsx_base64?: string;
  xlsx_filename?: string;
}

export interface RpaModelOption {
  id: string;
  label: string;
  family?: string;
}

export interface RpaQuotaItem {
  group: string;
  family: string;
  window_key: string;
  window_label: string;
  remaining_pct: number;
  reset_at: string;
}

export interface RpaProjectDetail {
  project: RpaProjectSummary;
  subflows: RpaSubflowItem[];
  configs: RpaConfigItem[];
  modules: RpaModuleItem[];
  ui_elements: RpaUiElementItem[];
  messages: RpaChatMessage[];
}

export interface RpaBridgeStatus {
  online: boolean;
  busy: boolean;
  current_task_id?: string | null;
  queue_length: number;
  bridge: {
    bridge_id: string;
    hostname: string;
    agy_version: string;
    worker_pid?: number;
    connected_at?: number;
    last_seen?: number;
  } | null;
  available_models?: RpaModelOption[];
  quota?: RpaQuotaItem[];
  quota_updated_at?: number;
  fallback_configured: boolean;
  fallback_model: string;
}

export interface SensitiveFinding {
  category: string;
  label: string;
  severity: 'high' | 'medium';
  match: string;
  suggestion: string;
}

export interface HardcodeWarning {
  rule: string;
  severity: 'error' | 'warning';
  location: string;
  node_id: string;
  line: number;
  match: string;
  suggestion: string;
}

export interface ManualChecklistItem {
  node_id: string;
  title: string;
  kind: string;
  action: string;
}

export interface RpaSubflowCompileExport {
  subflow_id: string;
  name: string;
  flow_copy: Record<string, unknown>;
  manual_checklist?: ManualChecklistItem[];
  hardcode_warnings?: HardcodeWarning[];
  stats: {
    compiled_nodes: number;
    compiled_edges: number;
  };
}

export interface CompileResult {
  flow_copy: Record<string, unknown>;
  manual_checklist: ManualChecklistItem[];
  hardcode_warnings: HardcodeWarning[];
  stats: {
    compiled_nodes: number;
    compiled_edges: number;
    checklist_count: number;
    warning_count: number;
  };
  subflow_exports?: RpaSubflowCompileExport[];
}

export interface RpaProjectBundle {
  format: string;
  version: string;
  exported_at: string;
  project: {
    name: string;
    description: string;
    pro_dir: string;
    stage: RpaStage;
    requirements_ledger: RpaRequirementsLedger;
  };
  main_flow: RpaMainFlow;
  subflows: RpaSubflowItem[];
  configs: RpaConfigItem[];
  modules: RpaModuleItem[];
  ui_elements: RpaUiElementItem[];
}

export interface DecompileResult {
  schema_version: string;
  pro_dir: string;
  subflow: RpaSubflowIr;
  hardcode_warnings: HardcodeWarning[];
  stats: {
    raw_chars: number;
    ir_chars: number;
    compression_ratio: number;
    node_count: number;
    edge_count: number;
    external_edge_count: number;
  };
}

export interface SliceDebugResult {
  error_node_id: string;
  sliced_nodes: Array<RpaFlowNode & { hop_distance: number; is_error_node: boolean }>;
  sliced_edges: RpaFlowEdge[];
  related_modules: Array<{ filename: string; summary: string; code: string }>;
  related_configs: Array<{
    kind: string;
    section: string;
    key: string;
    value_preview: string;
    desc: string;
  }>;
  traceback: string;
  estimated_tokens: number;
  diagnostic_prompt: string;
  matched_kb_cases?: Array<{
    id: string;
    name: string;
    current_version: string;
    summary: string;
    root_cause: string;
    fix_solution: string;
    match_reason?: string;
  }>;
}

export type RpaExecutionMode = 'direct' | 'orchestrator';

export type RpaModelProtocol = 'openai' | 'anthropic';

export type RpaModelRoleHint = 'any' | 'planner' | 'worker';

export interface RpaCustomModelProvider {
  id: string;
  owner_user_id: string;
  name: string;
  protocol: RpaModelProtocol;
  base_url: string;
  model_id: string;
  role_hint: RpaModelRoleHint;
  extra_headers: Record<string, string>;
  enabled: boolean;
  api_key_masked: string;
  has_api_key: boolean;
  created_at?: string;
  updated_at?: string;
}

export interface RpaModelProviderTestResult {
  ok: boolean;
  latency_ms: number;
  model_id: string;
  reply_preview: string;
  error: string;
}

export interface RpaSseEvent {
  type:
    | 'queued'
    | 'started'
    | 'init'
    | 'delta'
    | 'step_done'
    | 'done'
    | 'error'
    | 'cancelled'
    | 'resume_snapshot'
    | 'orchestrator_phase';
  phase?: 'planning' | 'executing';
  planner_label?: string;
  worker_label?: string;
  job_id?: string;
  task_id?: string;
  status?: string;
  status_text?: string;
  partial_text?: string;
  position?: number;
  conversation_id?: string;
  step_index?: number;
  step_type?: string;
  content?: string;
  response?: string;
  display_content?: string;
  flow_ir?: Record<string, unknown> | null;
  applied?: boolean;
  applied_summary?: {
    subflow_id?: string | null;
    modules?: string[];
    configs?: string[];
  } | null;
  quality_check?: RpaQualityCheckResult | null;
  clarification_form?: RpaClarificationForm | null;
  awaiting_plan_approval?: boolean;
  kb_matches?: RpaKbMatchSummary[];
  message?: string;
  offline?: boolean;
  user_message_id?: string;
  assistant_message_id?: string;
}

const SUBFLOW_TERM_MAP: Array<[string, string]> = [
  ['初始化与环境校验', 'init_env'],
  ['初始化环境', 'init_env'],
  ['环境校验', 'init_env'],
  ['初始化', 'init_env'],
  ['前置数据准备', 'prepare_data'],
  ['前置准备', 'prepare_data'],
  ['数据准备', 'prepare_data'],
  ['核心业务流程', 'core_business'],
  ['核心业务处理', 'core_business'],
  ['核心业务', 'core_business'],
  ['后置扩展钩子', 'post_hooks'],
  ['扩展钩子', 'post_hooks'],
  ['后置钩子', 'post_hooks'],
  ['全局异常与清理', 'error_cleanup'],
  ['全局异常', 'error_cleanup'],
  ['异常与清理', 'error_cleanup'],
  ['异常清理', 'error_cleanup'],
  ['锁屏', 'screen_lock'],
  ['批量', 'batch'],
  ['定时', 'scheduled'],
  ['登录', 'login'],
  ['邮件', 'mail'],
  ['转发', 'forward'],
  ['下载', 'download'],
  ['导出', 'export'],
  ['导入', 'import'],
  ['归档', 'archive'],
  ['通知', 'notify'],
  ['校验', 'check'],
  ['检查', 'check'],
  ['配置', 'config'],
  ['计划', 'schedule'],
  ['文件', 'file'],
  ['目录', 'file'],
  ['数据', 'data'],
  ['报表', 'report'],
  ['报告', 'report'],
  ['清理', 'cleanup'],
  ['异常', 'error'],
  ['发送', 'send'],
  ['读取', 'read'],
  ['处理', 'process'],
  ['生成', 'generate'],
];

/** 规范化子流程命名：统一纯 ASCII 小写蛇形（sf_<layer>_<english_snake_case>），防跨环境乱码 */
export function normalizeSubflowName(rawName: string, layerCode = '02'): string {
  const lcClean = (layerCode || '02').trim().toLowerCase().replace(/[^a-z0-9]/g, '') || '02';
  let working = (rawName || '').trim();
  if (!working) {
    return `sf_${lcClean}_subflow`.slice(0, 64);
  }
  for (const [cnTerm, enSlug] of SUBFLOW_TERM_MAP) {
    if (working.includes(cnTerm)) {
      working = working.split(cnTerm).join(`_${enSlug}_`);
    }
  }
  let cleaned = working
    .toLowerCase()
    .replace(/[^a-z0-9_]+/g, '_')
    .replace(/_+/g, '_')
    .replace(/^_+|_+$/g, '');

  if (!cleaned || cleaned === 'sf') {
    return `sf_${lcClean}_subflow`.slice(0, 64);
  }
  if (/^\d+$/.test(cleaned)) {
    return `sf_${cleaned}_subflow`.slice(0, 64);
  }
  if (/^sf_\d+$/.test(cleaned)) {
    return `${cleaned}_subflow`.slice(0, 64);
  }
  if (/^[0-9]/.test(cleaned)) {
    cleaned = `sf_${cleaned}`;
  } else if (!/^[a-z]/.test(cleaned)) {
    cleaned = `sf_${lcClean}_${cleaned}`;
  }
  return (cleaned.slice(0, 64).replace(/_+$/g, '') || `sf_${lcClean}_subflow`);
}
