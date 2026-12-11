# -*- coding: utf-8 -*-
"""RPA 自动化工作台 FastAPI 路由聚合入口（Python 3.8 兼容）。

各领域接口按职责拆分至 app/rpa/routers/{bridge_and_compiler,models,kb,projects,chat}.py，
本文件对外保持 router 与 ws_alias_router 导出契约不变（app/main.py 零改动）。
"""

from fastapi import APIRouter

from app.rpa.routers.bridge_and_compiler import bridge_router, ws_alias_router
from app.rpa.routers.chat import chat_router
from app.rpa.routers.kb import kb_router
from app.rpa.routers.models import models_router
from app.rpa.routers.projects import projects_router

router = APIRouter(prefix="/api/rpa", tags=["RPA"])

router.include_router(bridge_router)
router.include_router(models_router)
router.include_router(kb_router)
router.include_router(projects_router)
router.include_router(chat_router)

__all__ = ["router", "ws_alias_router"]
