# -*- coding: utf-8 -*-
"""API Key 静态加密存储模块（Python 3.8 兼容，纯标准库：PBKDF2 + SHA-256 CTR + HMAC-SHA256）。"""

import base64
import hashlib
import hmac
import os
import secrets
from typing import Optional, Tuple

ENCRYPTED_PREFIX = "enc_v1:"
_PBKDF2_ITERATIONS = 60000
_DEFAULT_FALLBACK_KEY = "dcm_rpa_default_secret_key_v1"


def _resolve_master_key(master_key: Optional[str] = None) -> bytes:
    if isinstance(master_key, str) and master_key.strip():
        return master_key.strip().encode("utf-8")

    env_key = os.environ.get("RPA_SECRET_MASTER_KEY", "").strip()
    if env_key:
        return env_key.encode("utf-8")

    try:
        from app.config import get_rpa_bridge_token

        bridge_tok = (get_rpa_bridge_token() or "").strip()
        if bridge_tok:
            return bridge_tok.encode("utf-8")
    except Exception:
        pass

    try:
        from app.config import SECRET_KEY

        cfg_key = str(SECRET_KEY or "").strip()
        if cfg_key:
            return cfg_key.encode("utf-8")
    except Exception:
        pass

    return _DEFAULT_FALLBACK_KEY.encode("utf-8")


def _derive_subkeys(master: bytes, salt: bytes) -> Tuple[bytes, bytes]:
    raw = hashlib.pbkdf2_hmac("sha256", master, salt, _PBKDF2_ITERATIONS, dklen=64)
    return raw[:32], raw[32:]


def _keystream(enc_key: bytes, nonce: bytes, length: int) -> bytes:
    if length <= 0:
        return b""
    blocks = []
    counter = 0
    total = 0
    while total < length:
        digest = hashlib.sha256(enc_key + nonce + counter.to_bytes(4, "big")).digest()
        blocks.append(digest)
        total += len(digest)
        counter += 1
    return b"".join(blocks)[:length]


def _xor_bytes(data: bytes, stream: bytes) -> bytes:
    return bytes(a ^ b for a, b in zip(data, stream))


def is_encrypted_secret(value: str) -> bool:
    """判断凭证字符串是否已带有 enc_v1: 加密前缀。"""
    return isinstance(value, str) and value.startswith(ENCRYPTED_PREFIX)


def encrypt_secret(plaintext: str, master_key: Optional[str] = None) -> str:
    """将明文 API Key 加密为带完整性校验标签的 enc_v1:... 字符串。"""
    if not plaintext:
        return ""
    if is_encrypted_secret(plaintext):
        return plaintext

    pt_bytes = plaintext.encode("utf-8")
    master = _resolve_master_key(master_key)
    salt = secrets.token_bytes(16)
    nonce = secrets.token_bytes(16)
    enc_key, mac_key = _derive_subkeys(master, salt)

    ct_bytes = _xor_bytes(pt_bytes, _keystream(enc_key, nonce, len(pt_bytes)))
    tag = hmac.new(mac_key, b"enc_v1" + salt + nonce + ct_bytes, hashlib.sha256).digest()
    blob = base64.urlsafe_b64encode(salt + nonce + tag + ct_bytes).decode("ascii")
    return f"{ENCRYPTED_PREFIX}{blob}"


def decrypt_secret(stored: str, master_key: Optional[str] = None) -> str:
    """解密 enc_v1:... 密文；对历史明文记录透明兼容直返。"""
    if not stored:
        return ""
    if not is_encrypted_secret(stored):
        return str(stored)

    encoded = stored[len(ENCRYPTED_PREFIX) :].strip()
    try:
        raw = base64.urlsafe_b64decode(encoded.encode("ascii"))
    except Exception as exc:
        raise ValueError("密钥密文校验失败") from exc

    if len(raw) < 64:
        raise ValueError("密钥密文校验失败")

    salt = raw[:16]
    nonce = raw[16:32]
    tag = raw[32:64]
    ct_bytes = raw[64:]

    master = _resolve_master_key(master_key)
    enc_key, mac_key = _derive_subkeys(master, salt)
    expected_tag = hmac.new(mac_key, b"enc_v1" + salt + nonce + ct_bytes, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expected_tag):
        raise ValueError("密钥密文校验失败")

    pt_bytes = _xor_bytes(ct_bytes, _keystream(enc_key, nonce, len(ct_bytes)))
    try:
        return pt_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("密钥密文校验失败") from exc
