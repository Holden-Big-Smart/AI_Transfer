from pathlib import Path
import os
import json
import secrets
import string
from typing import List
from pydantic import BaseModel, Field
from fastapi import File, UploadFile, APIRouter, Depends, HTTPException, status
from fastapi.responses import FileResponse
from app.database import get_db
from app.config import USERS_DIR
from app.utils.security import (
    verify_password,
    hash_password,
    create_access_token,
    get_current_user,
    require_admin,
    require_super_admin,
    is_super_admin,
    is_any_admin,
)

router = APIRouter(prefix="/api/auth", tags=["Authentication"])

ALLOWED_THEMES = {"dark", "light", "eyecare"}
ASSIGNABLE_ROLES = {"user", "sub_admin"}


class LoginRequest(BaseModel):
    username: str
    password: str


class ChangePasswordRequest(BaseModel):
    new_password: str = Field(..., min_length=6, description="新密码不得少于6位")


class UpdateThemeRequest(BaseModel):
    theme: str = Field(..., description="主题风格: dark | light | eyecare")


class UpdateNoteAutoSaveRequest(BaseModel):
    note_auto_save: bool = Field(..., description="是否开启笔记自动保存")


class UpdateNoteToolbarCollapsedRequest(BaseModel):
    note_toolbar_collapsed: bool = Field(..., description="是否默认收起笔记富文本编辑栏")


class CreateUserRequest(BaseModel):
    username: str = Field(..., min_length=2, max_length=32)
    name: str = Field(..., min_length=1, max_length=32)
    allowed_projects: List[str] = []
    role: str = "user"


class UpdateUserRoleReq(BaseModel):
    role: str = Field(..., description="目标角色: user | sub_admin")


class UpdateUserProjectsReq(BaseModel):
    allowed_projects: List[str]


# 1. 账号密码登录
@router.post("/login")
def login(req: LoginRequest):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM users WHERE username = ?", (req.username.strip(),))
    user = cursor.fetchone()
    conn.close()

    if not user or not verify_password(req.password, user["password_hash"]):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="账号或密码错误")

    user_dict = dict(user)
    try:
        allowed_projs = json.loads(user_dict["allowed_projects"])
    except Exception:
        allowed_projs = []

    user_theme = user_dict.get("theme") or "dark"
    if user_theme not in ALLOWED_THEMES:
        user_theme = "dark"

    access_token = create_access_token(
        data={"sub": user_dict["id"], "username": user_dict["username"], "role": user_dict["role"]}
    )

    return {
        "access_token": access_token,
        "token_type": "bearer",
        "user": {
            "id": user_dict["id"],
            "username": user_dict["username"],
            "name": user_dict["name"],
            "role": user_dict["role"],
            "mustChangePassword": bool(user_dict["must_change_password"]),
            "allowedProjects": allowed_projs,
            "theme": user_theme,
            "noteAutoSave": bool(user_dict.get("note_auto_save", 0)),
            "noteToolbarCollapsed": bool(user_dict.get("note_toolbar_collapsed", 0)),
            "avatarUrl": user_dict.get("avatar_url"),
        },
    }


# 2. 获取当前个人资料
@router.get("/me")
def get_me(current_user: dict = Depends(get_current_user)):
    user_theme = current_user.get("theme") or "dark"
    if user_theme not in ALLOWED_THEMES:
        user_theme = "dark"
    return {
        "id": current_user["id"],
        "username": current_user["username"],
        "name": current_user["name"],
        "role": current_user["role"],
        "mustChangePassword": bool(current_user["must_change_password"]),
        "allowedProjects": current_user["allowed_projects"],
        "theme": user_theme,
        "noteAutoSave": bool(current_user.get("note_auto_save", 0)),
        "noteToolbarCollapsed": bool(current_user.get("note_toolbar_collapsed", 0)),
        "avatarUrl": current_user.get("avatar_url"),
    }


# 3. 更新当前用户的界面主题偏好
@router.post("/theme")
def update_theme(req: UpdateThemeRequest, current_user: dict = Depends(get_current_user)):
    if req.theme not in ALLOWED_THEMES:
        raise HTTPException(status_code=400, detail="不支持的主题类型，可选值: dark / light / eyecare")

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("UPDATE users SET theme = ? WHERE id = ?", (req.theme, current_user["id"]))
    conn.commit()
    conn.close()

    return {"message": "主题偏好已保存", "theme": req.theme}


# 4. 更新当前用户的笔记自动保存开关偏好
@router.post("/note-auto-save")
def update_note_auto_save(req: UpdateNoteAutoSaveRequest, current_user: dict = Depends(get_current_user)):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(
        "UPDATE users SET note_auto_save = ? WHERE id = ?",
        (1 if req.note_auto_save else 0, current_user["id"]),
    )
    conn.commit()
    conn.close()

    return {"message": "自动保存设置已更新", "noteAutoSave": bool(req.note_auto_save)}


# 4b. 更新当前用户的笔记富文本编辑栏折叠偏好（账户级全局生效）
@router.post("/note-toolbar-collapsed")
def update_note_toolbar_collapsed(
    req: UpdateNoteToolbarCollapsedRequest,
    current_user: dict = Depends(get_current_user),
):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(
        "UPDATE users SET note_toolbar_collapsed = ? WHERE id = ?",
        (1 if req.note_toolbar_collapsed else 0, current_user["id"]),
    )
    conn.commit()
    conn.close()

    return {
        "message": "编辑栏折叠设置已更新",
        "noteToolbarCollapsed": bool(req.note_toolbar_collapsed),
    }


# 5. 修改自身密码
@router.post("/change-password")
def change_password(req: ChangePasswordRequest, current_user: dict = Depends(get_current_user)):
    conn = get_db()
    cursor = conn.cursor()
    new_hash = hash_password(req.new_password)

    cursor.execute(
        "UPDATE users SET password_hash = ?, must_change_password = 0 WHERE id = ?",
        (new_hash, current_user["id"]),
    )
    conn.commit()
    conn.close()

    return {"message": "密码修改成功", "mustChangePassword": False}


# 6. 管理员获取全量用户列表（超管与普通管理员均可访问）
@router.get("/users")
def list_users(_: dict = Depends(require_admin)):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id, username, name, role, must_change_password, allowed_projects, theme, note_auto_save, avatar_url, created_at FROM users ORDER BY created_at ASC"
    )
    rows = cursor.fetchall()
    conn.close()

    result = []
    for r in rows:
        d = dict(r)
        try:
            projs = json.loads(d["allowed_projects"])
        except Exception:
            projs = []
        d["allowed_projects"] = projs
        d["allowedProjects"] = projs
        d["must_change_password"] = bool(d["must_change_password"])
        d["mustChangePassword"] = d["must_change_password"]
        d["theme"] = d.get("theme") or "dark"
        d["noteAutoSave"] = bool(d.get("note_auto_save", 0))
        d["avatarUrl"] = d.get("avatar_url")
        result.append(d)
    return result


# 7. 管理员创建账号并分配随机密码（仅超管可直接创建 sub_admin）
@router.post("/users")
def create_user(req: CreateUserRequest, current_user: dict = Depends(require_admin)):
    target_role = (req.role or "user").strip().lower()
    if target_role not in ASSIGNABLE_ROLES:
        raise HTTPException(status_code=400, detail="不支持的目标角色，可选值: user / sub_admin")

    if target_role != "user" and not is_super_admin(current_user):
        raise HTTPException(status_code=403, detail="仅超级管理员可创建管理员身份账号")

    conn = get_db()
    cursor = conn.cursor()

    cursor.execute("SELECT id FROM users WHERE username = ?", (req.username.strip(),))
    if cursor.fetchone():
        conn.close()
        raise HTTPException(status_code=400, detail="该登录账号已存在")

    alphabet = string.ascii_letters + string.digits
    initial_password = "".join(secrets.choice(alphabet) for _ in range(8))
    password_hash = hash_password(initial_password)

    user_id = f"u_{secrets.token_hex(4)}"
    projs = req.allowed_projects if req.allowed_projects else ["通用公用库"]
    projs_json = json.dumps(projs, ensure_ascii=False)

    cursor.execute(
        """
        INSERT INTO users (id, username, name, password_hash, role, must_change_password, allowed_projects, theme, note_auto_save)
        VALUES (?, ?, ?, ?, ?, 1, ?, 'dark', 0)
        """,
        (user_id, req.username.strip(), req.name.strip(), password_hash, target_role, projs_json),
    )

    conn.commit()
    conn.close()

    user_storage_path = USERS_DIR / user_id
    user_storage_path.mkdir(parents=True, exist_ok=True)

    return {
        "user": {
            "id": user_id,
            "username": req.username.strip(),
            "name": req.name.strip(),
            "role": target_role,
            "mustChangePassword": True,
            "allowedProjects": projs,
            "theme": "dark",
            "noteAutoSave": False,
            "avatarUrl": None,
        },
        "initialPassword": initial_password,
    }


# 7b. 仅超级管理员可修改成员身份（普通成员 <-> 普通管理员）
@router.put("/users/{user_id}/role")
def update_user_role(
    user_id: str,
    req: UpdateUserRoleReq,
    current_user: dict = Depends(require_super_admin),
):
    target_role = (req.role or "").strip().lower()
    if target_role not in ASSIGNABLE_ROLES:
        raise HTTPException(status_code=400, detail="目标角色仅支持 user 或 sub_admin")

    if str(user_id) == str(current_user["id"]):
        raise HTTPException(status_code=400, detail="不能修改当前超级管理员自身身份")

    conn = get_db()
    try:
        cur = conn.cursor()
        row = cur.execute(
            "SELECT id, username, name, role FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="目标用户不存在")
        if str(row["role"]).lower() == "admin":
            raise HTTPException(status_code=400, detail="禁止修改超级管理员身份")

        old_role = row["role"]
        cur.execute("UPDATE users SET role = ? WHERE id = ?", (target_role, user_id))
        conn.commit()
    finally:
        conn.close()

    try:
        from app.routers.audit import record_audit_log
        role_label = {"user": "普通成员", "sub_admin": "管理员"}
        record_audit_log(
            current_user["name"],
            current_user["username"],
            "权限变更",
            f"@{row['username']}",
            details=f"身份变更: {role_label.get(old_role, old_role)} -> {role_label.get(target_role, target_role)}",
        )
    except Exception:
        pass

    return {
        "ok": True,
        "user_id": user_id,
        "role": target_role,
        "message": "账户身份已更新",
    }


# 8. 管理员删除用户账号
@router.delete("/users/{user_id}")
def delete_user(user_id: str, current_user: dict = Depends(require_admin)):
    if str(user_id) == str(current_user["id"]):
        raise HTTPException(status_code=400, detail="不能删除当前登录账号")

    conn = get_db()
    cursor = conn.cursor()

    cursor.execute("SELECT role FROM users WHERE id = ?", (user_id,))
    target = cursor.fetchone()
    if not target:
        conn.close()
        raise HTTPException(status_code=404, detail="目标用户不存在")

    target_role = str(target["role"] or "").lower()
    if target_role == "admin":
        conn.close()
        raise HTTPException(status_code=400, detail="禁止删除超级管理员账号")

    if target_role == "sub_admin" and not is_super_admin(current_user):
        conn.close()
        raise HTTPException(status_code=403, detail="仅超级管理员可删除管理员账号")

    cursor.execute("DELETE FROM users WHERE id = ?", (user_id,))
    conn.commit()
    conn.close()

    return {"message": "用户已成功删除"}


@router.put("/users/{user_id}/projects")
def update_user_projects(
    user_id: str,
    req: UpdateUserProjectsReq,
    current_user: dict = Depends(get_current_user),
):
    if not is_any_admin(current_user):
        raise HTTPException(status_code=403, detail="仅管理员可调整成员项目权限")

    cleaned = []
    for p in (req.allowed_projects or []):
        name = str(p or "").strip()
        if name and ".." not in name and "/" not in name and "\\" not in name and name not in cleaned:
            cleaned.append(name)
    if not cleaned:
        cleaned = ["通用公用库"]

    conn = get_db()
    try:
        cur = conn.cursor()
        row = cur.execute(
            "SELECT id, username, name, role, allowed_projects FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="目标用户不存在")
        cur.execute(
            "UPDATE users SET allowed_projects = ? WHERE id = ?",
            (json.dumps(cleaned, ensure_ascii=False), user_id),
        )
        conn.commit()
        return {
            "ok": True,
            "user_id": user_id,
            "allowedProjects": cleaned,
        }
    finally:
        conn.close()


AVATAR_DIR = Path("data/avatars")
AVATAR_DIR.mkdir(parents=True, exist_ok=True)
ALLOWED_AVATAR_EXTS = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}
MAX_AVATAR_BYTES = 2 * 1024 * 1024


@router.post("/avatar")
async def upload_avatar(
    file: UploadFile = File(...),
    current_user: dict = Depends(get_current_user),
):
    if (current_user.get("role") or "").lower() == "guest":
        raise HTTPException(status_code=403, detail="访客不支持修改头像")

    orig_name = Path(file.filename or "avatar.png").name
    ext = Path(orig_name).suffix.lower()
    if ext not in ALLOWED_AVATAR_EXTS:
        raise HTTPException(status_code=400, detail="仅支持 PNG、JPG、JPEG、WEBP 格式图片")

    content = await file.read()
    if not content or len(content) > MAX_AVATAR_BYTES:
        raise HTTPException(status_code=400, detail="头像大小不能超过 2MB")

    AVATAR_DIR.mkdir(parents=True, exist_ok=True)
    uid = str(current_user["id"])
    for old_f in AVATAR_DIR.glob(f"{uid}.*"):
        try:
            old_f.unlink()
        except Exception:
            pass

    saved_name = f"{uid}{ext}"
    saved_path = AVATAR_DIR / saved_name
    saved_path.write_bytes(content)

    avatar_url = f"/api/auth/avatar/{saved_name}?v={int(os.path.getmtime(saved_path))}"
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute("UPDATE users SET avatar_url = ? WHERE id = ?", (avatar_url, uid))
        conn.commit()
    finally:
        conn.close()

    return {"ok": True, "avatarUrl": avatar_url}


@router.get("/avatar/{filename}")
def get_avatar_file(filename: str):
    safe_name = Path(filename).name
    if safe_name != filename or ".." in safe_name:
        raise HTTPException(status_code=400, detail="非法文件名")
    target = AVATAR_DIR / safe_name
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="头像不存在")
    ext = target.suffix.lower()
    media_type = ALLOWED_AVATAR_EXTS.get(ext, "application/octet-stream")
    return FileResponse(path=str(target), media_type=media_type)


@router.delete("/avatar")
def reset_avatar(current_user: dict = Depends(get_current_user)):
    if (current_user.get("role") or "").lower() == "guest":
        raise HTTPException(status_code=403, detail="访客不支持修改头像")
    uid = str(current_user["id"])
    for old_f in AVATAR_DIR.glob(f"{uid}.*"):
        try:
            old_f.unlink()
        except Exception:
            pass

    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute("UPDATE users SET avatar_url = NULL WHERE id = ?", (uid,))
        conn.commit()
    finally:
        conn.close()

    return {"ok": True, "avatarUrl": None}
