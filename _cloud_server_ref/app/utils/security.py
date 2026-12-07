import json
from datetime import datetime, timedelta
from typing import Optional
from jose import JWTError, jwt
from passlib.context import CryptContext
from fastapi import Depends, HTTPException, status, Query
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from app.config import SECRET_KEY, ALGORITHM, ACCESS_TOKEN_EXPIRE_MINUTES
from app.database import get_db

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
security_bearer = HTTPBearer(auto_error=False)

ADMIN_ROLES = {"admin", "sub_admin"}


def is_super_admin(user: Optional[dict]) -> bool:
    return bool(user and str(user.get("role") or "").lower() == "admin")


def is_any_admin(user: Optional[dict]) -> bool:
    return bool(user and str(user.get("role") or "").lower() in ADMIN_ROLES)


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password, hashed_password)


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()
    expire = datetime.utcnow() + (expires_delta or timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES))
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security_bearer),
    token: Optional[str] = Query(None),
):
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="认证凭据无效或已过期，请重新登录",
        headers={"WWW-Authenticate": "Bearer"},
    )

    raw_token = None
    if credentials:
        raw_token = credentials.credentials
    elif token and token != "null" and token != "undefined":
        raw_token = token

    if not raw_token:
        raise credentials_exception

    try:
        payload = jwt.decode(raw_token, SECRET_KEY, algorithms=[ALGORITHM])
        user_id: str = payload.get("sub")
        if user_id is None:
            raise credentials_exception
    except JWTError:
        raise credentials_exception

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM users WHERE id = ?", (user_id,))
    user = cursor.fetchone()
    conn.close()

    if user is None:
        raise credentials_exception

    user_dict = dict(user)
    try:
        user_dict["allowed_projects"] = json.loads(user_dict["allowed_projects"])
    except Exception:
        user_dict["allowed_projects"] = []

    return user_dict


def get_optional_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security_bearer),
    token: Optional[str] = Query(None),
) -> dict:
    """允许未持 Token 的公共访客访问受控接口"""
    try:
        return get_current_user(credentials=credentials, token=token)
    except HTTPException:
        return {
            "id": "guest",
            "username": "guest",
            "name": "访客",
            "role": "guest",
            "allowed_projects": [],
        }


def require_admin(current_user: dict = Depends(get_current_user)):
    """超级管理员与普通管理员均可访问"""
    if not is_any_admin(current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="权限不足：需要管理员权限",
        )
    return current_user


def require_super_admin(current_user: dict = Depends(get_current_user)):
    """仅超级管理员可访问（用于分配或修改管理员身份）"""
    if not is_super_admin(current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="权限不足：仅超级管理员可修改账户身份",
        )
    return current_user


def require_member(current_user: dict = Depends(get_current_user)):
    """允许超级管理员、管理员与普通成员访问，禁止访客账号访问。"""
    role = str(current_user.get("role") or "").lower()
    if role == "guest":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="访客账号无权访问 RPA 自动化工作台",
        )
    return current_user
