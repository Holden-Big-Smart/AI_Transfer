import os
import re
import time
import shutil
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from pydantic import BaseModel
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
from app.database import get_db
from app.config import USERS_DIR, PUBLIC_DIR, CHUNKS_DIR
from app.utils.security import get_current_user, get_optional_user, is_any_admin
from app.utils.storage import resolve_physical_path, get_node_info, safe_soft_delete
from app.routers.audit import record_audit_log

router = APIRouter(prefix="/api/files", tags=["Files"])

UPLOAD_ID_PATTERN = re.compile(r"^[a-zA-Z0-9_-]{4,100}$")
_STORAGE_STATS_CACHE: Dict[Tuple[str, str], Tuple[float, dict]] = {}
_STORAGE_STATS_TTL = 20.0
_LAST_CHUNK_GC_TS = 0.0


def _invalidate_storage_cache() -> None:
    _STORAGE_STATS_CACHE.clear()


def _validate_upload_id(upload_id: str) -> str:
    clean = (upload_id or "").strip()
    if not UPLOAD_ID_PATTERN.match(clean):
        raise HTTPException(status_code=400, detail="非法的上传任务标识 upload_id")
    return clean


def _gc_stale_chunks() -> None:
    """定时清理超过 24 小时未合并的废弃分片目录（节流为每小时最多执行一次）"""
    global _LAST_CHUNK_GC_TS
    now = time.time()
    if now - _LAST_CHUNK_GC_TS < 3600:
        return
    _LAST_CHUNK_GC_TS = now
    if not CHUNKS_DIR.exists():
        return
    cutoff = now - 24 * 3600
    for d in CHUNKS_DIR.iterdir():
        if not d.is_dir():
            continue
        try:
            if d.stat().st_mtime < cutoff:
                shutil.rmtree(d, ignore_errors=True)
        except OSError:
            pass


class CreateFolderReq(BaseModel):
    name: str
    parent_path: str = ""
    is_public: bool = False


class RenameReq(BaseModel):
    virtual_path: str
    new_name: str
    is_public: bool = False


class MoveReq(BaseModel):
    source_virtual_path: Optional[str] = None
    source_virtual_paths: Optional[List[str]] = None
    target_virtual_path: str = ""
    source_is_public: bool = False
    target_is_public: bool = False


class CopyReq(BaseModel):
    source_virtual_paths: List[str]
    target_virtual_path: str = ""
    source_is_public: bool = False
    target_is_public: bool = False


class BatchDeleteReq(BaseModel):
    virtual_paths: List[str]
    is_public: bool = False


class BatchDownloadReq(BaseModel):
    virtual_paths: List[str]
    is_public: bool = False


class SetShareReq(BaseModel):
    virtual_path: Optional[str] = None
    virtual_paths: Optional[List[str]] = None
    shared_user_ids: List[str]


class MergeChunksReq(BaseModel):
    upload_id: str
    filename: str
    relative_path: Optional[str] = None
    parent_path: str = ""
    is_public: bool = False
    total_chunks: int


def _cleanup_temp_file(path: str) -> None:
    try:
        if path and os.path.exists(path):
            os.unlink(path)
    except OSError:
        pass


def _resolve_owner(rel_path: str, owners_map: dict) -> str:
    parts = rel_path.strip("/").split("/")
    for i in range(len(parts), 0, -1):
        prefix = "/".join(parts[:i])
        if prefix in owners_map:
            return owners_map[prefix]
    return "u_admin"


def _resolve_effective_shares(rel_path: str, shares_map: dict) -> List[str]:
    parts = rel_path.strip("/").split("/")
    for i in range(len(parts), 0, -1):
        prefix = "/".join(parts[:i])
        if prefix in shares_map and len(shares_map[prefix]) > 0:
            return shares_map[prefix]
    return []


def _has_shared_descendant(rel_path: str, shares_map: dict, user_id: str) -> bool:
    prefix = rel_path.strip("/") + "/"
    for path_key, uids in shares_map.items():
        if path_key.startswith(prefix):
            if "ALL" in uids or user_id in uids:
                return True
    return False


def _get_unique_copy_path(dest_dir: Path, orig_name: str, is_dir: bool) -> Path:
    candidate = dest_dir / orig_name
    if not candidate.exists():
        return candidate

    if is_dir:
        base_stem = re.sub(r" \(\d+\)$", "", orig_name)
        suffix = ""
    else:
        p = Path(orig_name)
        base_stem = re.sub(r" \(\d+\)$", "", p.stem)
        suffix = p.suffix

    idx = 1
    while True:
        new_name = f"{base_stem} ({idx}){suffix}"
        candidate = dest_dir / new_name
        if not candidate.exists():
            return candidate
        idx += 1


def _can_access_public_rel(rel_path: str, current_user: dict, owners_map: dict, shares_map: dict) -> bool:
    if is_any_admin(current_user):
        return True
    owner_id = _resolve_owner(rel_path, owners_map)
    if current_user["id"] == owner_id:
        return True
    effective_shares = _resolve_effective_shares(rel_path, shares_map)
    if "ALL" in effective_shares:
        return True
    if current_user["role"] != "guest" and current_user["id"] in effective_shares:
        return True
    return False


@router.get("/shareable-users")
def get_shareable_users(current_user: dict = Depends(get_current_user)):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT id, username, name, role FROM users ORDER BY created_at ASC")
    users = [dict(r) for r in cursor.fetchall()]
    conn.close()
    return users


@router.get("/list")
def list_files(
    is_public: bool = False,
    sub_path: str = "",
    current_user: dict = Depends(get_optional_user),
):
    if not is_public and current_user["role"] == "guest":
        return []

    target_dir = resolve_physical_path(current_user["id"], sub_path, is_public=is_public)
    if not target_dir.exists() or not target_dir.is_dir():
        return []

    base_dir = PUBLIC_DIR if is_public else (USERS_DIR / current_user["id"])
    conn = get_db()
    cursor = conn.cursor()

    owners_map = {}
    shares_map = {}
    if is_public:
        cursor.execute("SELECT file_path, owner_id FROM file_owners")
        owners_map = {row["file_path"]: row["owner_id"] for row in cursor.fetchall()}

        cursor.execute("SELECT file_path, shared_user_id FROM file_shares")
        for row in cursor.fetchall():
            shares_map.setdefault(row["file_path"], []).append(row["shared_user_id"])

    nodes = []
    for item in target_dir.iterdir():
        if item.name.startswith("."):
            continue

        rel_path = item.relative_to(base_dir).as_posix()

        if is_public:
            owner_id = _resolve_owner(rel_path, owners_map)
            direct_shares = shares_map.get(rel_path, [])
            effective_shares = _resolve_effective_shares(rel_path, shares_map)

            is_admin = is_any_admin(current_user)
            is_owner = current_user["id"] == owner_id
            is_shared_to_all = "ALL" in effective_shares
            is_shared_to_me = current_user["id"] in effective_shares
            has_descendant = item.is_dir() and _has_shared_descendant(rel_path, shares_map, current_user["id"])

            if not (is_admin or is_owner or is_shared_to_all or is_shared_to_me or has_descendant):
                continue

            node = get_node_info(item, base_dir, owner_id=owner_id, is_public=True)
            node["sharedWith"] = direct_shares if direct_shares else effective_shares
        else:
            node = get_node_info(item, base_dir, owner_id=current_user["id"], is_public=False)

        nodes.append(node)

    conn.close()
    return nodes


@router.post("/folder")
def create_folder(req: CreateFolderReq, current_user: dict = Depends(get_current_user)):
    target_dir = resolve_physical_path(current_user["id"], req.parent_path, is_public=req.is_public)
    new_dir = target_dir / req.name.strip()

    if new_dir.exists():
        raise HTTPException(status_code=400, detail="该文件夹已存在")

    new_dir.mkdir(parents=True, exist_ok=True)

    if req.is_public:
        rel_path = new_dir.relative_to(PUBLIC_DIR).as_posix()
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute(
            "INSERT OR REPLACE INTO file_owners (file_path, owner_id) VALUES (?, ?)",
            (rel_path, current_user["id"]),
        )
        conn.commit()
        conn.close()

        record_audit_log(
            current_user["name"],
            current_user["username"],
            "创建文件夹",
            req.name,
            details=f"路径: {req.parent_path or '/'}",
        )

    return {"message": "创建成功"}


@router.get("/upload-status")
def get_upload_status(
    upload_id: str,
    current_user: dict = Depends(get_current_user),
):
    """查询指定上传任务已落盘的分片序号，支持断点续传与失败重试"""
    safe_id = _validate_upload_id(upload_id)
    chunk_folder = CHUNKS_DIR / safe_id
    if not chunk_folder.exists() or not chunk_folder.is_dir():
        return {"upload_id": safe_id, "uploaded_chunks": []}

    uploaded: List[int] = []
    for p in chunk_folder.iterdir():
        if p.is_file() and p.name.endswith(".part"):
            stem = p.name[:-5]
            if stem.isdigit():
                uploaded.append(int(stem))
    uploaded.sort()
    return {"upload_id": safe_id, "uploaded_chunks": uploaded}


@router.post("/upload-chunk")
async def upload_chunk(
    upload_id: str = Form(...),
    chunk_index: int = Form(...),
    file: UploadFile = File(...),
    current_user: dict = Depends(get_current_user),
):
    safe_id = _validate_upload_id(upload_id)
    if chunk_index < 0:
        raise HTTPException(status_code=400, detail="无效的分片索引")

    _gc_stale_chunks()

    chunk_folder = CHUNKS_DIR / safe_id
    chunk_folder.mkdir(parents=True, exist_ok=True)
    chunk_path = chunk_folder / f"{chunk_index}.part"
    tmp_path = chunk_folder / f"{chunk_index}.part.tmp_{os.getpid()}_{int(time.time() * 1000)}"

    try:
        content = await file.read()
        with open(tmp_path, "wb") as f:
            f.write(content)
        os.replace(str(tmp_path), str(chunk_path))
    except Exception:
        _cleanup_temp_file(str(tmp_path))
        raise

    return {"upload_id": safe_id, "chunk_index": chunk_index, "status": "chunk_received"}


@router.post("/merge-chunks")
def merge_chunks(req: MergeChunksReq, current_user: dict = Depends(get_current_user)):
    safe_id = _validate_upload_id(req.upload_id)
    chunk_folder = CHUNKS_DIR / safe_id
    if not chunk_folder.exists():
        raise HTTPException(status_code=400, detail="未找到该任务的分片缓存，请重新上传")

    missing = [i for i in range(req.total_chunks) if not (chunk_folder / f"{i}.part").exists()]
    if missing:
        raise HTTPException(
            status_code=400,
            detail=f"缺失 {len(missing)} 个分片（首个缺失分片 #{missing[0]}），请点击断点重试补传",
        )

    sub_rel = (req.relative_path or req.filename).strip("/\\")
    clean_parent = req.parent_path.strip("/\\")
    combined_virtual = f"{clean_parent}/{sub_rel}".strip("/")
    final_file_path = resolve_physical_path(current_user["id"], combined_virtual, is_public=req.is_public)
    final_file_path.parent.mkdir(parents=True, exist_ok=True)

    tmp_merge_path = final_file_path.with_name(f".merging_{safe_id}_{final_file_path.name}")
    try:
        with open(tmp_merge_path, "wb") as target_file:
            for i in range(req.total_chunks):
                chunk_file = chunk_folder / f"{i}.part"
                with open(chunk_file, "rb") as cf:
                    shutil.copyfileobj(cf, target_file, length=1024 * 1024)
        os.replace(str(tmp_merge_path), str(final_file_path))
    except Exception:
        _cleanup_temp_file(str(tmp_merge_path))
        raise

    shutil.rmtree(chunk_folder, ignore_errors=True)
    _invalidate_storage_cache()

    if req.is_public:
        conn = get_db()
        cursor = conn.cursor()
        parts = combined_virtual.split("/")
        for idx in range(1, len(parts) + 1):
            p_key = "/".join(parts[:idx])
            cursor.execute(
                "INSERT OR IGNORE INTO file_owners (file_path, owner_id) VALUES (?, ?)",
                (p_key, current_user["id"]),
            )
        conn.commit()
        conn.close()

        record_audit_log(
            current_user["name"],
            current_user["username"],
            "上传",
            sub_rel,
            details=f"保存至公共目录: {req.parent_path or '/'}",
        )

    return {"message": "分片合并成功，文件已落盘", "filename": req.filename}


@router.post("/rename")
def rename_item(req: RenameReq, current_user: dict = Depends(get_current_user)):
    source_path = resolve_physical_path(current_user["id"], req.virtual_path, is_public=req.is_public)
    if not source_path.exists():
        raise HTTPException(status_code=404, detail="目标文件不存在")

    new_path = source_path.parent / req.new_name.strip()
    if new_path.exists():
        raise HTTPException(status_code=400, detail="新名称已被占用")

    old_rel = source_path.relative_to(PUBLIC_DIR).as_posix() if req.is_public else ""
    source_path.rename(new_path)

    if req.is_public:
        new_rel = new_path.relative_to(PUBLIC_DIR).as_posix()
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute("UPDATE file_owners SET file_path = ? WHERE file_path = ?", (new_rel, old_rel))
        cursor.execute("UPDATE file_shares SET file_path = ? WHERE file_path = ?", (new_rel, old_rel))
        conn.commit()
        conn.close()

        record_audit_log(
            current_user["name"],
            current_user["username"],
            "重命名",
            f"{source_path.name} -> {req.new_name}",
        )

    return {"message": "重命名成功"}


@router.post("/move")
def move_item(req: MoveReq, current_user: dict = Depends(get_current_user)):
    src_list = req.source_virtual_paths if req.source_virtual_paths else (
        [req.source_virtual_path] if req.source_virtual_path else []
    )
    if not src_list:
        raise HTTPException(status_code=400, detail="未提供要移动的源文件路径")

    dest_dir = resolve_physical_path(current_user["id"], req.target_virtual_path, is_public=req.target_is_public)
    if not dest_dir.exists() or not dest_dir.is_dir():
        raise HTTPException(status_code=400, detail="目标目录不存在")

    conn = get_db()
    cursor = conn.cursor()
    moved_names = []

    for svp in src_list:
        src_path = resolve_physical_path(current_user["id"], svp, is_public=req.source_is_public)
        if not src_path.exists():
            continue

        if src_path.parent == dest_dir:
            continue

        if src_path.is_dir() and str(dest_dir.resolve()).startswith(str(src_path.resolve()) + os.sep):
            conn.close()
            raise HTTPException(status_code=400, detail=f"不能将文件夹【{src_path.name}】移动到其自身子目录中")

        dest_path = dest_dir / src_path.name
        if dest_path.exists():
            conn.close()
            raise HTTPException(status_code=400, detail=f"目标目录中已存在同名项目: {src_path.name}")

        old_pub_rel = src_path.relative_to(PUBLIC_DIR).as_posix() if req.source_is_public else None
        shutil.move(str(src_path), str(dest_path))
        moved_names.append(src_path.name)

        if req.source_is_public and not req.target_is_public and old_pub_rel:
            cursor.execute(
                "DELETE FROM file_owners WHERE file_path = ? OR file_path LIKE ?",
                (old_pub_rel, f"{old_pub_rel}/%"),
            )
            cursor.execute(
                "DELETE FROM file_shares WHERE file_path = ? OR file_path LIKE ?",
                (old_pub_rel, f"{old_pub_rel}/%"),
            )
        elif req.target_is_public:
            new_pub_rel = dest_path.relative_to(PUBLIC_DIR).as_posix()
            if old_pub_rel:
                cursor.execute("UPDATE file_owners SET file_path = ? WHERE file_path = ?", (new_pub_rel, old_pub_rel))
                cursor.execute("UPDATE file_shares SET file_path = ? WHERE file_path = ?", (new_pub_rel, old_pub_rel))
            else:
                cursor.execute(
                    "INSERT OR REPLACE INTO file_owners (file_path, owner_id) VALUES (?, ?)",
                    (new_pub_rel, current_user["id"]),
                )

    conn.commit()
    conn.close()
    _invalidate_storage_cache()

    if moved_names and (req.source_is_public or req.target_is_public):
        space_label = "[公共空间] " if req.target_is_public else "[私有空间] "
        target_label = req.target_virtual_path or "/"
        target_summary = moved_names[0] if len(moved_names) == 1 else f"批量 {len(moved_names)} 项 ({moved_names[0]} 等)"
        record_audit_log(
            current_user["name"],
            current_user["username"],
            "移动",
            target_summary,
            details=f"移入目录: {space_label}{target_label}",
        )

    return {"message": "移动成功", "moved_count": len(moved_names)}


@router.post("/copy")
def copy_items(req: CopyReq, current_user: dict = Depends(get_current_user)):
    if not req.source_virtual_paths:
        raise HTTPException(status_code=400, detail="未提供要复制的源文件路径")

    dest_dir = resolve_physical_path(current_user["id"], req.target_virtual_path, is_public=req.target_is_public)
    if not dest_dir.exists() or not dest_dir.is_dir():
        raise HTTPException(status_code=400, detail="目标目录不存在")

    conn = get_db()
    cursor = conn.cursor()
    copied_names = []

    for svp in req.source_virtual_paths:
        src_path = resolve_physical_path(current_user["id"], svp, is_public=req.source_is_public)
        if not src_path.exists():
            continue

        is_dir = src_path.is_dir()
        if is_dir and str(dest_dir.resolve()).startswith(str(src_path.resolve()) + os.sep):
            conn.close()
            raise HTTPException(status_code=400, detail=f"不能将文件夹【{src_path.name}】复制到其自身子目录中")

        dest_path = _get_unique_copy_path(dest_dir, src_path.name, is_dir)

        if is_dir:
            shutil.copytree(str(src_path), str(dest_path))
        else:
            shutil.copy2(str(src_path), str(dest_path))

        copied_names.append(dest_path.name)

        if req.target_is_public:
            new_pub_rel = dest_path.relative_to(PUBLIC_DIR).as_posix()
            cursor.execute(
                "INSERT OR REPLACE INTO file_owners (file_path, owner_id) VALUES (?, ?)",
                (new_pub_rel, current_user["id"]),
            )

    conn.commit()
    conn.close()
    _invalidate_storage_cache()

    if copied_names and req.target_is_public:
        target_label = req.target_virtual_path or "/"
        target_summary = copied_names[0] if len(copied_names) == 1 else f"批量 {len(copied_names)} 项 ({copied_names[0]} 等)"
        record_audit_log(
            current_user["name"],
            current_user["username"],
            "上传",
            target_summary,
            details=f"复制至公共目录: {target_label}",
        )

    return {"message": "复制成功", "copied_names": copied_names}


@router.delete("/delete")
def delete_item(
    virtual_path: str,
    is_public: bool = False,
    current_user: dict = Depends(get_current_user),
):
    target_path = resolve_physical_path(current_user["id"], virtual_path, is_public=is_public)
    if not target_path.exists():
        raise HTTPException(status_code=404, detail="文件不存在")

    item_name = target_path.name
    safe_soft_delete(target_path)
    _invalidate_storage_cache()

    if is_public:
        clean_rel = virtual_path.strip("/\\")
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute(
            "DELETE FROM file_owners WHERE file_path = ? OR file_path LIKE ?",
            (clean_rel, f"{clean_rel}/%"),
        )
        cursor.execute(
            "DELETE FROM file_shares WHERE file_path = ? OR file_path LIKE ?",
            (clean_rel, f"{clean_rel}/%"),
        )
        conn.commit()
        conn.close()

        record_audit_log(
            current_user["name"],
            current_user["username"],
            "删除",
            item_name,
            details="已安全归档至 Web_Recycle_Bin 回收站",
        )

    return {"message": "已安全移入独立回收站"}


@router.post("/batch-delete")
def batch_delete_items(req: BatchDeleteReq, current_user: dict = Depends(get_current_user)):
    conn = get_db()
    cursor = conn.cursor()
    deleted_names = []

    for vp in req.virtual_paths:
        target_path = resolve_physical_path(current_user["id"], vp, is_public=req.is_public)
        if not target_path.exists():
            continue
        deleted_names.append(target_path.name)
        safe_soft_delete(target_path)

        if req.is_public:
            clean_rel = vp.strip("/\\")
            cursor.execute(
                "DELETE FROM file_owners WHERE file_path = ? OR file_path LIKE ?",
                (clean_rel, f"{clean_rel}/%"),
            )
            cursor.execute(
                "DELETE FROM file_shares WHERE file_path = ? OR file_path LIKE ?",
                (clean_rel, f"{clean_rel}/%"),
            )

    conn.commit()
    conn.close()
    _invalidate_storage_cache()

    if deleted_names and req.is_public:
        summary = deleted_names[0] if len(deleted_names) == 1 else f"批量 {len(deleted_names)} 项 ({deleted_names[0]} 等)"
        record_audit_log(
            current_user["name"],
            current_user["username"],
            "删除",
            summary,
            details="已批量安全归档至 Web_Recycle_Bin 回收站",
        )

    return {"message": "批量删除成功", "deleted_count": len(deleted_names)}


@router.get("/download")
def download_file(
    virtual_path: str,
    is_public: bool = False,
    current_user: dict = Depends(get_optional_user),
):
    if not is_public and current_user["role"] == "guest":
        raise HTTPException(status_code=403, detail="访客无权下载私有文件")

    file_path = resolve_physical_path(current_user["id"], virtual_path, is_public=is_public)
    if not file_path.exists() or not file_path.is_file():
        raise HTTPException(status_code=404, detail="文件不存在或不是普通文件")

    if is_public and current_user["role"] == "guest":
        rel_path = file_path.relative_to(PUBLIC_DIR).as_posix()
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute("SELECT file_path, shared_user_id FROM file_shares")
        shares_map = {}
        for row in cursor.fetchall():
            shares_map.setdefault(row["file_path"], []).append(row["shared_user_id"])
        conn.close()
        effective_shares = _resolve_effective_shares(rel_path, shares_map)
        if "ALL" not in effective_shares:
            raise HTTPException(status_code=403, detail="该文件未开放公共访客访问权限")

    return FileResponse(
        path=file_path,
        filename=file_path.name,
        media_type="application/octet-stream",
    )


@router.post("/batch-download")
def batch_download_files(
    req: BatchDownloadReq,
    current_user: dict = Depends(get_optional_user),
):
    if not req.is_public and current_user["role"] == "guest":
        raise HTTPException(status_code=403, detail="访客无权下载私有文件")

    clean_paths = [p.strip("/\\") for p in (req.virtual_paths or []) if p and p.strip("/\\")]
    if not clean_paths:
        raise HTTPException(status_code=400, detail="请至少选择一个文件或文件夹")

    owners_map = {}
    shares_map = {}
    if req.is_public:
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute("SELECT file_path, owner_id FROM file_owners")
        owners_map = {row["file_path"]: row["owner_id"] for row in cursor.fetchall()}
        cursor.execute("SELECT file_path, shared_user_id FROM file_shares")
        for row in cursor.fetchall():
            shares_map.setdefault(row["file_path"], []).append(row["shared_user_id"])
        conn.close()

    tmp_fd, tmp_zip_path = tempfile.mkstemp(prefix="netdisk_batch_", suffix=".zip")
    os.close(tmp_fd)

    added_count = 0
    used_arcnames = set()
    first_item_name = ""

    def _unique_arcname(raw_arc: str) -> str:
        if raw_arc not in used_arcnames:
            used_arcnames.add(raw_arc)
            return raw_arc
        p = Path(raw_arc)
        idx = 1
        while True:
            cand = str(p.with_name(f"{p.stem}_{idx}{p.suffix}")).replace("\\", "/")
            if cand not in used_arcnames:
                used_arcnames.add(cand)
                return cand
            idx += 1

    try:
        with zipfile.ZipFile(tmp_zip_path, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as zf:
            for vp in clean_paths:
                target_path = resolve_physical_path(current_user["id"], vp, is_public=req.is_public)
                if not target_path.exists():
                    continue
                if not first_item_name:
                    first_item_name = target_path.name

                if target_path.is_file():
                    if req.is_public:
                        pub_rel = target_path.relative_to(PUBLIC_DIR).as_posix()
                        if not _can_access_public_rel(pub_rel, current_user, owners_map, shares_map):
                            continue
                    zf.write(str(target_path), arcname=_unique_arcname(target_path.name))
                    added_count += 1
                elif target_path.is_dir():
                    dir_added = 0
                    for child in sorted(target_path.rglob("*")):
                        if child.name.startswith(".") or not child.is_file():
                            continue
                        if req.is_public:
                            pub_rel = child.relative_to(PUBLIC_DIR).as_posix()
                            if not _can_access_public_rel(pub_rel, current_user, owners_map, shares_map):
                                continue
                        rel_inside = child.relative_to(target_path.parent).as_posix()
                        zf.write(str(child), arcname=_unique_arcname(rel_inside))
                        added_count += 1
                        dir_added += 1
                    if dir_added == 0:
                        if not req.is_public or _can_access_public_rel(
                            target_path.relative_to(PUBLIC_DIR).as_posix(),
                            current_user,
                            owners_map,
                            shares_map,
                        ):
                            zf.writestr(f"{target_path.name}/", "")
                            added_count += 1
    except Exception:
        _cleanup_temp_file(tmp_zip_path)
        raise

    if added_count == 0:
        _cleanup_temp_file(tmp_zip_path)
        raise HTTPException(status_code=404, detail="所选项目不存在或无权下载")

    ts_tag = datetime.now().strftime("%Y%m%d_%H%M%S")
    if len(clean_paths) == 1 and first_item_name:
        zip_filename = f"{first_item_name}.zip"
    else:
        zip_filename = f"批量下载_{len(clean_paths)}项_{ts_tag}.zip"

    return FileResponse(
        path=tmp_zip_path,
        filename=zip_filename,
        media_type="application/zip",
        background=BackgroundTask(_cleanup_temp_file, tmp_zip_path),
    )


@router.post("/share")
def set_file_share(req: SetShareReq, current_user: dict = Depends(get_current_user)):
    paths = req.virtual_paths if req.virtual_paths else ([req.virtual_path] if req.virtual_path else [])
    paths = [p.strip("/\\") for p in paths if p and p.strip("/\\")]
    if not paths:
        raise HTTPException(status_code=400, detail="未指定要共享的文件路径")

    conn = get_db()
    cursor = conn.cursor()

    for v_path in paths:
        cursor.execute("DELETE FROM file_shares WHERE file_path = ?", (v_path,))
        for uid in req.shared_user_ids:
            cursor.execute("INSERT INTO file_shares (file_path, shared_user_id) VALUES (?, ?)", (v_path, uid))

    conn.commit()
    conn.close()

    share_desc = "所有人可见(含访客)" if "ALL" in req.shared_user_ids else (
        f"指定 {len(req.shared_user_ids)} 位用户可见" if req.shared_user_ids else "仅自己可见(私密)"
    )
    record_audit_log(
        current_user["name"],
        current_user["username"],
        "权限变更",
        f"批量 {len(paths)} 项" if len(paths) > 1 else paths[0],
        details=f"共享状态更新为: {share_desc}",
    )

    return {"message": "共享权限已更新"}


def _safe_dir_bytes(target_dir: Path) -> int:
    total = 0
    if not target_dir.exists():
        return 0
    for p in target_dir.rglob("*"):
        try:
            if p.is_file():
                total += p.stat().st_size
        except OSError:
            pass
    return total


@router.get("/storage-stats")
def get_storage_stats(current_user: dict = Depends(get_optional_user)):
    from app.config import STORAGE_DIR
    role = str(current_user.get("role") or "guest")
    user_id = str(current_user.get("id") or "guest")
    cache_key = (role, user_id)
    now = time.time()

    cached = _STORAGE_STATS_CACHE.get(cache_key)
    if cached and (now - cached[0] < _STORAGE_STATS_TTL):
        return cached[1]

    total_quota = 50 * 1024 * 1024 * 1024  # 50 GB

    conn = get_db()
    cursor = conn.cursor()

    files_bytes = 0
    if is_any_admin(current_user):
        files_bytes = _safe_dir_bytes(USERS_DIR / user_id) + _safe_dir_bytes(PUBLIC_DIR)
    elif role == "guest":
        files_bytes = _safe_dir_bytes(PUBLIC_DIR)
    else:
        files_bytes = _safe_dir_bytes(USERS_DIR / user_id)
        cursor.execute("SELECT file_path FROM file_owners WHERE owner_id = ?", (user_id,))
        owned_paths = [row["file_path"] for row in cursor.fetchall()]
        counted_files = set()
        for rel in owned_paths:
            p = PUBLIC_DIR / rel
            if not p.exists():
                continue
            if p.is_file():
                resolved = str(p.resolve())
                if resolved not in counted_files:
                    counted_files.add(resolved)
                    try:
                        files_bytes += p.stat().st_size
                    except OSError:
                        pass
            elif p.is_dir():
                for child in p.rglob("*"):
                    if child.is_file():
                        resolved = str(child.resolve())
                        if resolved not in counted_files:
                            counted_files.add(resolved)
                            try:
                                files_bytes += child.stat().st_size
                            except OSError:
                                pass

    notes_bytes = 0
    note_images_dir = STORAGE_DIR / "note_images"

    if is_any_admin(current_user):
        cursor.execute("SELECT title, content, code_pages FROM notes")
        rows = cursor.fetchall()
        for r in rows:
            notes_bytes += len((r["title"] or "").encode("utf-8"))
            notes_bytes += len((r["content"] or "").encode("utf-8"))
            notes_bytes += len((r["code_pages"] or "").encode("utf-8"))
        notes_bytes += _safe_dir_bytes(note_images_dir)
    else:
        if role == "guest":
            cursor.execute("SELECT title, content, code_pages FROM notes WHERE is_public = 1")
        else:
            cursor.execute("SELECT title, content, code_pages FROM notes WHERE user_id = ?", (user_id,))
        rows = cursor.fetchall()
        referenced_imgs = set()
        for r in rows:
            t = r["title"] or ""
            c = r["content"] or ""
            cp = r["code_pages"] or ""
            notes_bytes += len(t.encode("utf-8")) + len(c.encode("utf-8")) + len(cp.encode("utf-8"))
            for img_name in re.findall(r"/api/notes/image/([a-zA-Z0-9_.-]+)", c + cp):
                referenced_imgs.add(img_name)
        for img_name in referenced_imgs:
            img_path = note_images_dir / img_name
            if img_path.exists() and img_path.is_file():
                try:
                    notes_bytes += img_path.stat().st_size
                except OSError:
                    pass

    conn.close()
    used_bytes = files_bytes + notes_bytes
    result = {
        "filesBytes": files_bytes,
        "notesBytes": notes_bytes,
        "usedBytes": used_bytes,
        "totalQuotaBytes": total_quota,
    }
    _STORAGE_STATS_CACHE[cache_key] = (now, result)
    return result
