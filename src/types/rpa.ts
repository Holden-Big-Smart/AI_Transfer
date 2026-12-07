// src/types/rpa.ts

export type RpaStage = 'requirements' | 'planning' | 'development' | 'debugging' | 'delivery';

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

export interface RpaMainFlowNode {
  id: string;
  subflow_id: string;
  pos: { x: number; y: number };
}

export interface RpaMainFlowEdge {
  id: string;
  source_subflow_id: string;
  target_subflow_id: string;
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
    error?: string;
    usage?: Record<string, unknown>;
    model?: string;
    kb_matches?: RpaKbMatchSummary[];
  };
  seq_no: number;
  created_at?: string;
}

export type RpaKbLayer = 'L1' | 'L2' | 'L3' | 'L4';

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

export interface RpaSseEvent {
  type: 'queued' | 'started' | 'init' | 'delta' | 'step_done' | 'done' | 'error' | 'cancelled';
  task_id?: string;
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
  kb_matches?: RpaKbMatchSummary[];
  message?: string;
  offline?: boolean;
  user_message_id?: string;
  assistant_message_id?: string;
}
