import json
import os
from pathlib import Path
from typing import Dict

BASE_DIR = Path(__file__).resolve().parent.parent

# 物理存储路径映射
STORAGE_DIR = BASE_DIR / "storage"
USERS_DIR = STORAGE_DIR / "users"
PUBLIC_DIR = STORAGE_DIR / "public"
RECYCLE_DIR = STORAGE_DIR / "recycle_bin"
CHUNKS_DIR = STORAGE_DIR / "temp_chunks"

# 安全凭证配置
SECRET_KEY = "HOLDEN_NETDISK_SUPER_SECRET_KEY_REPLACE_IN_PROD"
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24 * 30  # Token 有效期 30 天

# Redis 与 RPA 桥接/降级大模型配置
REDIS_URL = os.environ.get("REDIS_URL", "redis://127.0.0.1:6379/0")
RPA_BRIDGE_TOKEN_FILE = BASE_DIR / ".rpa_bridge_token"
RPA_FALLBACK_LLM_FILE = BASE_DIR / ".rpa_fallback_llm.json"


def get_rpa_bridge_token() -> str:
    """优先读取环境变量 RPA_BRIDGE_TOKEN，回退读取 BASE_DIR/.rpa_bridge_token。"""
    env_val = os.environ.get("RPA_BRIDGE_TOKEN", "").strip()
    if env_val:
        return env_val
    if RPA_BRIDGE_TOKEN_FILE.exists():
        try:
            return RPA_BRIDGE_TOKEN_FILE.read_text(encoding="utf-8").strip()
        except Exception:
            return ""
    return ""


def get_rpa_fallback_llm_config() -> Dict[str, str]:
    """读取降级 OpenAI 兼容 API 配置（env 优先，回退 BASE_DIR/.rpa_fallback_llm.json）。"""
    cfg: Dict[str, str] = {
        "base_url": os.environ.get("RPA_FALLBACK_BASE_URL", "").strip(),
        "api_key": os.environ.get("RPA_FALLBACK_API_KEY", "").strip(),
        "model": os.environ.get("RPA_FALLBACK_MODEL", "").strip(),
    }
    if RPA_FALLBACK_LLM_FILE.exists():
        try:
            raw = json.loads(RPA_FALLBACK_LLM_FILE.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for key in ("base_url", "api_key", "model"):
                    if not cfg[key] and raw.get(key):
                        cfg[key] = str(raw.get(key)).strip()
        except Exception:
            pass
    if not cfg["model"]:
        cfg["model"] = "qwen-plus"
    return cfg
