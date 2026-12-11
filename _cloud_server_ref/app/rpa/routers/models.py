# -*- coding: utf-8 -*-
"""自定义外部模型 API 提供商管理路由（Python 3.8 兼容，api_key 自动静态加密落库）。"""

import json
import uuid
from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException

from app.database import get_db
from app.rpa.llm_providers import (
    VALID_PROTOCOLS,
    VALID_ROLE_HINTS,
    test_custom_provider_connection,
)
from app.rpa.routers.common import _row_to_model_provider
from app.rpa.schemas import (
    CreateModelProviderRequest,
    TestModelProviderRequest,
    UpdateModelProviderRequest,
)
from app.rpa.secret_crypto import encrypt_secret
from app.rpa.service_log import log_service_event
from app.utils.security import is_any_admin, require_member

models_router = APIRouter()


@models_router.get("/models/providers")
def list_rpa_model_providers(
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """列出当前用户已保存的外部模型 API 配置（api_key 解密后脱敏返回）。"""
    conn = get_db()
    try:
        if is_any_admin(current_user):
            rows = conn.execute(
                "SELECT * FROM rpa_model_providers ORDER BY enabled DESC, updated_at DESC"
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM rpa_model_providers WHERE owner_user_id = ? ORDER BY enabled DESC, updated_at DESC",
                (str(current_user.get("id") or ""),),
            ).fetchall()
        return {"providers": [_row_to_model_provider(r, include_secret=False) for r in rows]}
    finally:
        conn.close()


@models_router.post("/models/providers")
def create_rpa_model_provider(
    req: CreateModelProviderRequest,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """新增并加密持久化保存自定义外部模型 API 配置。"""
    proto = (req.protocol or "openai").strip().lower()
    if proto not in VALID_PROTOCOLS:
        raise HTTPException(status_code=400, detail=f"protocol 必须为 {VALID_PROTOCOLS}")
    role_hint = (req.role_hint or "any").strip().lower()
    if role_hint not in VALID_ROLE_HINTS:
        role_hint = "any"
    base_url = req.base_url.strip()
    if not (base_url.startswith("http://") or base_url.startswith("https://")):
        raise HTTPException(status_code=400, detail="base_url 必须以 http:// 或 https:// 开头")

    pid = f"rpa_mp_{uuid.uuid4().hex[:10]}"
    uid = str(current_user.get("id") or "")
    encrypted_key = encrypt_secret(req.api_key.strip()[:512])
    conn = get_db()
    try:
        conn.execute(
            """
            INSERT INTO rpa_model_providers (
                id, owner_user_id, name, protocol, base_url, api_key,
                model_id, role_hint, extra_headers_json, enabled
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                pid,
                uid,
                req.name.strip()[:80],
                proto,
                base_url[:300],
                encrypted_key,
                req.model_id.strip()[:160],
                role_hint,
                json.dumps(req.extra_headers or {}, ensure_ascii=False),
                1 if req.enabled else 0,
            ),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM rpa_model_providers WHERE id = ?", (pid,)).fetchone()
        log_service_event(
            service="model_provider",
            action="create",
            status="ok",
            detail={"provider_id": pid, "name": req.name.strip(), "protocol": proto, "model_id": req.model_id.strip()},
            user_id=uid,
        )
        return {"provider": _row_to_model_provider(row, include_secret=False)}
    finally:
        conn.close()


@models_router.put("/models/providers/{provider_id}")
def update_rpa_model_provider(
    provider_id: str,
    req: UpdateModelProviderRequest,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """更新外部模型 API 配置（api_key 留空时保留旧值，传入新值时加密保存）。"""
    uid = str(current_user.get("id") or "")
    conn = get_db()
    try:
        row = conn.execute("SELECT * FROM rpa_model_providers WHERE id = ?", (provider_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="模型 API 配置不存在")
        if not is_any_admin(current_user) and str(row["owner_user_id"] or "") != uid:
            raise HTTPException(status_code=403, detail="无权修改他人的模型 API 配置")

        next_name = req.name.strip()[:80] if req.name is not None and req.name.strip() else row["name"]
        next_proto = req.protocol.strip().lower() if req.protocol is not None else row["protocol"]
        if next_proto not in VALID_PROTOCOLS:
            raise HTTPException(status_code=400, detail=f"protocol 必须为 {VALID_PROTOCOLS}")
        next_base = req.base_url.strip()[:300] if req.base_url is not None and req.base_url.strip() else row["base_url"]
        if not (next_base.startswith("http://") or next_base.startswith("https://")):
            raise HTTPException(status_code=400, detail="base_url 必须以 http:// 或 https:// 开头")
        if req.api_key is not None and req.api_key.strip():
            next_key = encrypt_secret(req.api_key.strip()[:512])
        else:
            next_key = row["api_key"]
        next_model = req.model_id.strip()[:160] if req.model_id is not None and req.model_id.strip() else row["model_id"]
        next_role = req.role_hint.strip().lower() if req.role_hint is not None else row["role_hint"]
        if next_role not in VALID_ROLE_HINTS:
            next_role = "any"
        next_headers = (
            json.dumps(req.extra_headers, ensure_ascii=False)
            if req.extra_headers is not None
            else row["extra_headers_json"]
        )
        next_enabled = (1 if req.enabled else 0) if req.enabled is not None else int(row["enabled"] or 0)

        conn.execute(
            """
            UPDATE rpa_model_providers
            SET name = ?, protocol = ?, base_url = ?, api_key = ?,
                model_id = ?, role_hint = ?, extra_headers_json = ?, enabled = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (next_name, next_proto, next_base, next_key, next_model, next_role, next_headers, next_enabled, provider_id),
        )
        conn.commit()
        updated = conn.execute("SELECT * FROM rpa_model_providers WHERE id = ?", (provider_id,)).fetchone()
        return {"provider": _row_to_model_provider(updated, include_secret=False)}
    finally:
        conn.close()


@models_router.delete("/models/providers/{provider_id}")
def delete_rpa_model_provider(
    provider_id: str,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """删除自定义外部模型 API 配置。"""
    uid = str(current_user.get("id") or "")
    conn = get_db()
    try:
        row = conn.execute("SELECT * FROM rpa_model_providers WHERE id = ?", (provider_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="模型 API 配置不存在")
        if not is_any_admin(current_user) and str(row["owner_user_id"] or "") != uid:
            raise HTTPException(status_code=403, detail="无权删除他人的模型 API 配置")
        conn.execute("DELETE FROM rpa_model_providers WHERE id = ?", (provider_id,))
        conn.commit()
        return {"ok": True, "deleted_id": provider_id}
    finally:
        conn.close()


@models_router.post("/models/providers/test")
async def test_rpa_model_provider(
    req: TestModelProviderRequest,
    current_user: Dict[str, Any] = Depends(require_member),
) -> Dict[str, Any]:
    """测试外部模型 API 连通性（支持传 provider_id 测已保存配置，或直接传临时参数测草稿）。"""
    proto = (req.protocol or "openai").strip().lower()
    base_url = (req.base_url or "").strip()
    api_key = (req.api_key or "").strip()
    model_id = (req.model_id or "").strip()
    extra_headers = dict(req.extra_headers or {})

    if req.provider_id:
        conn = get_db()
        try:
            row = conn.execute("SELECT * FROM rpa_model_providers WHERE id = ?", (req.provider_id,)).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="模型 API 配置不存在")
            if not is_any_admin(current_user) and str(row["owner_user_id"] or "") != str(current_user.get("id") or ""):
                raise HTTPException(status_code=403, detail="无权测试他人的模型 API 配置")
            saved = _row_to_model_provider(row, include_secret=True)
            proto = proto if req.base_url.strip() else str(saved["protocol"])
            base_url = base_url or str(saved["base_url"])
            api_key = api_key or str(saved["api_key"])
            model_id = model_id or str(saved["model_id"])
            if not extra_headers:
                extra_headers = dict(saved.get("extra_headers") or {})
        finally:
            conn.close()

    res = await test_custom_provider_connection(
        protocol=proto,
        base_url=base_url,
        api_key=api_key,
        model_id=model_id,
        extra_headers=extra_headers,
    )
    log_service_event(
        service="model_provider",
        action="test",
        status="ok" if res.get("ok") else "error",
        duration_ms=float(res.get("latency_ms") or 0),
        detail={"protocol": proto, "model_id": model_id, "ok": bool(res.get("ok"))},
        user_id=str(current_user.get("id") or ""),
    )
    return res
