# -*- coding: utf-8 -*-
"""RPA 工作台 Pydantic 请求/响应模型与 Flow IR JSON Schema 导出（Python 3.8 兼容）。"""

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from app.rpa.agy_parser import export_flow_ir_json_schema


class CompileRequest(BaseModel):
    flow_ir: Dict[str, Any] = Field(..., description="Flow IR 顶层对象或 subflow 对象")
    pro_dir: str = Field(default="", description="艺赛旗项目本地 ProDir 路径")
    selected_node_ids: Optional[List[str]] = Field(
        default=None, description="可选框选节点 ID 列表，为空则编译全量节点"
    )
    strict_hardcode: bool = Field(
        default=False, description="为 True 时命中 error 级硬编码直接拦截"
    )


class DecompileRequest(BaseModel):
    flow_copy: Dict[str, Any] = Field(..., description="从艺赛旗设计器复制的 flow_copy JSON")


class SliceDebugRequest(BaseModel):
    flow_ir: Dict[str, Any] = Field(..., description="当前子流程 Flow IR")
    error_node_id: str = Field(..., description="报错节点 ID 或原始 NodeTag")
    error_traceback: str = Field(default="", description="控制台报错堆栈文本")
    python_modules: List[Dict[str, Any]] = Field(default_factory=list)
    configs: List[Dict[str, Any]] = Field(default_factory=list)
    upstream_hops: int = Field(default=2, ge=0, le=5)
    downstream_hops: int = Field(default=1, ge=0, le=5)
    max_tokens_budget: int = Field(default=2000, ge=400, le=8000)


class BridgeTestStreamRequest(BaseModel):
    prompt: str = Field(..., min_length=1, description="发送给 agy 或降级模型的测试提示词")
    conversation_id: Optional[str] = Field(default=None, description="可选续接会话 ID")
    model: Optional[str] = Field(default=None, max_length=128, description="可选指定推理模型 ID")
    use_flow_ir_schema: bool = Field(
        default=False, description="是否附加 --json-schema 强制输出 Flow IR 1.0"
    )
    engine: str = Field(
        default="auto", description="推理引擎策略: auto | agy | fallback"
    )
    timeout_seconds: int = Field(default=300, ge=10, le=600)


class ClipboardQueueRequest(BaseModel):
    items: List[str] = Field(..., min_length=1, max_length=10, description="按粘贴顺序排列的文本列表")
    timeout_seconds: int = Field(default=180, ge=15, le=600)


class CreateProjectRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=64)
    description: str = Field(default="", max_length=500)
    pro_dir: str = Field(default="D:/RPA/Project/default", max_length=255)
    config_filename: Optional[str] = Field(default=None, max_length=80)


class UpdateProjectRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=64)
    description: Optional[str] = Field(default=None, max_length=500)
    pro_dir: Optional[str] = Field(default=None, max_length=255)
    config_filename: Optional[str] = Field(default=None, max_length=80)
    stage: Optional[str] = Field(default=None)
    requirements_ledger: Optional[Dict[str, Any]] = Field(default=None)
    main_flow: Optional[Dict[str, Any]] = Field(default=None)
    sync_subflows: bool = Field(
        default=False,
        description="为 True 时同步从数据库删除已在 main_flow 中移除的子流程",
    )
    target_agent_id: Optional[str] = Field(default=None, max_length=128)
    autonomy_mode: Optional[str] = Field(default=None, max_length=32)
    run_engine: Optional[str] = Field(default=None, max_length=24)
    studio_reload_mode: Optional[str] = Field(default=None, max_length=32)
    reset_conversation: bool = Field(default=False)


class ClientAgentRpcRequest(BaseModel):
    action: str = Field(..., min_length=1, max_length=64)
    params: Dict[str, Any] = Field(default_factory=dict)
    timeout_seconds: int = Field(default=60, ge=5, le=180)


class ProjectEnvProbeRequest(BaseModel):
    agent_id: Optional[str] = Field(default=None, max_length=128)
    target_apps: List[str] = Field(default_factory=list)
    target_paths: List[str] = Field(default_factory=list)
    capture_screenshot: bool = Field(default=False)


class SyncProjectToAgentRequest(BaseModel):
    agent_id: Optional[str] = Field(default=None, max_length=128)
    target_dir: Optional[str] = Field(default=None, max_length=255)
    preserve_config: bool = Field(default=True)
    force_when_studio_running: bool = Field(default=False)
    auto_reload_studio: Optional[bool] = Field(default=None)
    open_studio_after: bool = Field(default=False)


class RunProjectOnAgentRequest(BaseModel):
    agent_id: Optional[str] = Field(default=None, max_length=128)
    target_dir: Optional[str] = Field(default=None, max_length=255)
    entry_flow: str = Field(default="Main", max_length=128)
    sync_before_run: bool = Field(default=True)
    preserve_config: bool = Field(default=True)
    force_when_studio_running: bool = Field(default=False)
    auto_reload_studio: Optional[bool] = Field(default=None)
    require_draft_mail: bool = Field(default=True)
    enforce_mail_draft: Optional[bool] = Field(default=None)
    capture_on_failure: bool = Field(default=True)
    run_engine: Optional[str] = Field(default=None, max_length=24, description="studio | headless")
    studio_run_mode: str = Field(default="auto", max_length=16, description="auto | f5 | f6 | f7 | f8")
    timeout_seconds: int = Field(default=120, ge=5, le=300)


class ReactAutoFixRequest(BaseModel):
    agent_id: Optional[str] = Field(default=None, max_length=128)
    target_dir: Optional[str] = Field(default=None, max_length=255)
    entry_flow: str = Field(default="Main", max_length=128)
    autonomy_mode: str = Field(default="segmented", description="segmented | full_auto")
    max_rounds: int = Field(default=3, ge=1, le=5)
    require_draft_mail: bool = Field(default=True)
    enforce_mail_draft: Optional[bool] = Field(default=None)
    preserve_config: bool = Field(default=True)
    force_when_studio_running: bool = Field(default=False)
    auto_reload_studio: Optional[bool] = Field(default=None)
    run_engine: Optional[str] = Field(default=None, max_length=24, description="studio | headless")
    studio_run_mode: str = Field(default="auto", max_length=16, description="auto | f5 | f6 | f7 | f8")
    timeout_seconds: int = Field(default=120, ge=5, le=300)
    engine: str = Field(default="auto", description="auto | agy | fallback")
    model: Optional[str] = Field(default=None, max_length=128)


class CompileMainRequest(BaseModel):
    selected_node_ids: Optional[List[str]] = Field(
        default=None,
        description="主画布框选节点 ID 列表（可包含子流程与逻辑节点），为空则编译全部节点",
    )
    strict_hardcode: bool = Field(
        default=False,
        description="为 True 时命中 error 级硬编码直接拦截",
    )


class ImportProjectBundleRequest(BaseModel):
    bundle: Dict[str, Any] = Field(..., description="导出的完整工程包 JSON 对象")
    name_override: Optional[str] = Field(default=None, max_length=64)


class CreateSubflowRequest(BaseModel):
    layer_code: str = Field(default="02", max_length=8)
    name: str = Field(..., min_length=1, max_length=64)
    description: str = Field(default="", max_length=500)
    inputs: List[Dict[str, Any]] = Field(default_factory=list)
    outputs: List[Dict[str, Any]] = Field(default_factory=list)
    sort_order: int = Field(default=10)
    flow_ir: Optional[Dict[str, Any]] = Field(default=None)


class UpdateSubflowRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=64)
    layer_code: Optional[str] = Field(default=None, max_length=8)
    description: Optional[str] = Field(default=None, max_length=500)
    inputs: Optional[List[Dict[str, Any]]] = Field(default=None)
    outputs: Optional[List[Dict[str, Any]]] = Field(default=None)
    flow_ir: Optional[Dict[str, Any]] = Field(default=None)
    acceptance_status: Optional[str] = Field(default=None)


class UpsertConfigRequest(BaseModel):
    kind: str = Field(..., description="config_ini | cloud_var | node_ptag | self_var")
    section: str = Field(default="", max_length=64)
    key_name: str = Field(..., min_length=1, max_length=128)
    default_value: str = Field(default="", max_length=1000)
    var_type: str = Field(default="string", max_length=32)
    description: str = Field(default="", max_length=500)


class UpsertModuleRequest(BaseModel):
    filename: str = Field(..., min_length=1, max_length=128)
    summary: str = Field(default="", max_length=300)
    code: str = Field(default="")


class UpsertUiElementRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    process_name: str = Field(default="", max_length=100)
    window_class: str = Field(default="", max_length=120)
    window_title: str = Field(default="", max_length=200)
    control_path: Any = Field(default_factory=list)
    notes: str = Field(default="", max_length=500)


class RpaAttachmentPayload(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    mime_type: str = Field(default="", max_length=128)
    content_base64: str = Field(..., min_length=1)


class ProjectChatRequest(BaseModel):
    message: str = Field(default="")
    attachments: List[RpaAttachmentPayload] = Field(default_factory=list)
    stage: Optional[str] = Field(default=None)
    subflow_id: Optional[str] = Field(default=None)
    canvas_scope: str = Field(default="subflow", description="main | subflow")
    confirmed: bool = Field(default=False, description="敏感信息确认后放行标记")
    engine: str = Field(default="auto", description="auto | agy | fallback")
    model: Optional[str] = Field(default=None, max_length=128, description="可选指定推理模型 ID")
    execution_mode: str = Field(default="direct", description="direct | orchestrator")
    planner_model: Optional[str] = Field(
        default=None,
        max_length=128,
        description="编排模式下负责规划拆解的高级指挥模型（支持 agy:<id> 或 api:<provider_id>）",
    )
    worker_model: Optional[str] = Field(
        default=None,
        max_length=128,
        description="编排模式下负责代码与 Flow IR 落地的低级执行模型（支持 agy:<id> 或 api:<provider_id>）",
    )
    orchestrator_require_confirm: bool = Field(
        default=False,
        description="编排模式下为 True 时，指挥官生成执行工单后暂停等待用户审核，确认后再派发给执行者",
    )
    approved_plan_brief: Optional[str] = Field(
        default=None,
        description="用户审核/微调后的执行工单；传入时跳过指挥官阶段直接派发给执行者落地",
    )
    use_flow_ir_schema: bool = Field(default=False)
    auto_apply_ir: bool = Field(default=True)
    reset_conversation: bool = Field(default=False)
    mode: str = Field(default="normal", description="normal | regenerate | continue")
    target_message_id: Optional[str] = Field(
        default=None,
        description="重新回答或继续生成时指向的助手消息 ID",
    )
    selected_node_ids: Optional[List[str]] = Field(
        default=None,
        description="画布框选的定向修改节点 ID 列表",
    )


class CreateKbAssetRequest(BaseModel):
    layer: str = Field(..., description="L1 | L2 | L3 | L4")
    name: str = Field(..., min_length=1, max_length=128)
    summary: str = Field(default="", max_length=400)
    tags: List[str] = Field(default_factory=list)
    content: Dict[str, Any] = Field(default_factory=dict)
    user_confirmed: bool = Field(default=False)
    changelog: str = Field(default="初始入库", max_length=300)


class UpdateKbAssetRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=128)
    summary: Optional[str] = Field(default=None, max_length=400)
    tags: Optional[List[str]] = Field(default=None)
    content: Optional[Dict[str, Any]] = Field(default=None)
    user_confirmed: bool = Field(default=False)
    changelog: str = Field(default="迭代更新", max_length=300)
    force_status: Optional[str] = Field(default=None)


class PromoteProjectToKbRequest(BaseModel):
    project_id: str = Field(..., min_length=1)
    subflow_id: Optional[str] = Field(default=None)
    module_ids: List[str] = Field(default_factory=list)
    ui_element_ids: List[str] = Field(default_factory=list)
    tags: List[str] = Field(default_factory=list)
    user_confirmed: bool = Field(default=False)
    dry_run: bool = Field(default=False)


class ImportLegacyKbRequest(BaseModel):
    flow_copies: List[Dict[str, Any]] = Field(default_factory=list)
    python_modules: List[Dict[str, Any]] = Field(default_factory=list)
    tags: List[str] = Field(default_factory=list)
    user_confirmed: bool = Field(default=False)
    dry_run: bool = Field(default=True)


class ParseComponentFlowCopyRequest(BaseModel):
    flow_copy: Dict[str, Any] = Field(...)


class ApplyKbAssetRequest(BaseModel):
    project_id: str = Field(..., min_length=1)
    target_subflow_id: Optional[str] = Field(default=None)
    create_new_subflow: bool = Field(default=False)


class ExportManualRequest(BaseModel):
    manual_type: str = Field(default="user", description="user | test | ops | sit")
    title: Optional[str] = Field(default=None, max_length=160)
    save_to_notes: bool = Field(default=False)
    folder_name: str = Field(default="RPA 交付手册", max_length=80)
    include_module_code_pages: bool = Field(default=True)
    include_docx: bool = Field(default=False)
    include_xlsx: bool = Field(default=False)


class CreateModelProviderRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    protocol: str = Field(default="openai", description="openai | anthropic")
    base_url: str = Field(..., min_length=4, max_length=300)
    api_key: str = Field(..., min_length=1, max_length=512)
    model_id: str = Field(..., min_length=1, max_length=160)
    role_hint: str = Field(default="any", description="any | planner | worker")
    extra_headers: Dict[str, str] = Field(default_factory=dict)
    enabled: bool = Field(default=True)


class UpdateModelProviderRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=80)
    protocol: Optional[str] = Field(default=None)
    base_url: Optional[str] = Field(default=None, min_length=4, max_length=300)
    api_key: Optional[str] = Field(default=None, max_length=512)
    model_id: Optional[str] = Field(default=None, min_length=1, max_length=160)
    role_hint: Optional[str] = Field(default=None)
    extra_headers: Optional[Dict[str, str]] = Field(default=None)
    enabled: Optional[bool] = Field(default=None)


class TestModelProviderRequest(BaseModel):
    provider_id: Optional[str] = Field(default=None, max_length=64)
    protocol: str = Field(default="openai")
    base_url: str = Field(default="", max_length=300)
    api_key: str = Field(default="", max_length=512)
    model_id: str = Field(default="", max_length=160)
    extra_headers: Dict[str, str] = Field(default_factory=dict)


class RunSitSuiteRequest(BaseModel):
    agent_id: Optional[str] = Field(default=None, max_length=128)
    target_dir: Optional[str] = Field(default=None, max_length=255)
    case_scope: str = Field(default="all_subflows", max_length=32)
    timeout_seconds: int = Field(default=120, ge=15, le=300)
    require_draft_mail: bool = True
    collect_outlook_drafts: bool = True
    capture_final_screenshot: bool = True
    force_when_studio_running: bool = False
    auto_reload_studio: Optional[bool] = Field(default=None)
    run_engine: Optional[str] = Field(default=None, max_length=24, description="studio | headless")


class ImportRefDocRequest(BaseModel):
    source_key: Optional[str] = Field(default=None, max_length=80)
    title: str = Field(..., min_length=1, max_length=120)
    doc_type: str = Field(default="docx_manual", max_length=32, description="docx_manual | ubpa_sdk | markdown")
    version: str = Field(default="1.0", max_length=32)
    filename: str = Field(default="", max_length=160)
    content_base64: Optional[str] = Field(default=None)
    content_text: Optional[str] = Field(default=None)


class FetchStudioLogRequest(BaseModel):
    agent_id: Optional[str] = Field(default=None, max_length=128)
    entry_flow: str = Field(default="Main", max_length=128)
    capture_screenshot: bool = Field(default=True)


class StopAgentRunRequest(BaseModel):
    agent_id: Optional[str] = Field(default=None, max_length=128)
    force_kill_executor: bool = Field(default=True)


class VerifyRequirementsRequest(BaseModel):
    user_note: str = Field(default="", max_length=4000)
    engine: str = Field(default="auto", max_length=32)
    model: Optional[str] = Field(default=None, max_length=128)
    run_record_id: Optional[str] = Field(default=None, max_length=64)
    attempt: int = Field(default=1, ge=1, le=3)


__all__ = [
    "CompileRequest",
    "DecompileRequest",
    "SliceDebugRequest",
    "BridgeTestStreamRequest",
    "ClipboardQueueRequest",
    "CreateProjectRequest",
    "UpdateProjectRequest",
    "CreateSubflowRequest",
    "UpdateSubflowRequest",
    "UpsertConfigRequest",
    "UpsertModuleRequest",
    "UpsertUiElementRequest",
    "RpaAttachmentPayload",
    "ProjectChatRequest",
    "CreateKbAssetRequest",
    "UpdateKbAssetRequest",
    "PromoteProjectToKbRequest",
    "ImportLegacyKbRequest",
    "ParseComponentFlowCopyRequest",
    "ApplyKbAssetRequest",
    "ExportManualRequest",
    "CreateModelProviderRequest",
    "UpdateModelProviderRequest",
    "TestModelProviderRequest",
    "ClientAgentRpcRequest",
    "ProjectEnvProbeRequest",
    "SyncProjectToAgentRequest",
    "RunProjectOnAgentRequest",
    "ReactAutoFixRequest",
    "RunSitSuiteRequest",
    "ImportRefDocRequest",
    "FetchStudioLogRequest",
    "StopAgentRunRequest",
    "VerifyRequirementsRequest",
    "export_flow_ir_json_schema",
]
