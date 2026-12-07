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


class CreateProjectRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=64)
    description: str = Field(default="", max_length=500)
    pro_dir: str = Field(default="D:/RPA/Project/default", max_length=255)


class UpdateProjectRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=64)
    description: Optional[str] = Field(default=None, max_length=500)
    pro_dir: Optional[str] = Field(default=None, max_length=255)
    stage: Optional[str] = Field(default=None)
    requirements_ledger: Optional[Dict[str, Any]] = Field(default=None)
    main_flow: Optional[Dict[str, Any]] = Field(default=None)
    reset_conversation: bool = Field(default=False)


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
    use_flow_ir_schema: bool = Field(default=False)
    auto_apply_ir: bool = Field(default=True)
    reset_conversation: bool = Field(default=False)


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


__all__ = [
    "CompileRequest",
    "DecompileRequest",
    "SliceDebugRequest",
    "BridgeTestStreamRequest",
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
    "ApplyKbAssetRequest",
    "ExportManualRequest",
    "export_flow_ir_json_schema",
]
