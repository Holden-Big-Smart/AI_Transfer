import os
import shutil
from pathlib import Path
from typing import Optional, Tuple
from fastapi import HTTPException
from app.config import USERS_DIR, PUBLIC_DIR, RECYCLE_DIR

def resolve_physical_path(user_id: str, virtual_path: str, is_public: bool = False) -> Path:
    """
    根据用户 ID 与虚拟路径，安全解析出服务器上的实际物理绝对路径。
    自动杜绝 ../ 越狱漏洞。
    """
    # 清理路径前导斜杠
    clean_path = virtual_path.strip("/\\")
    base_dir = PUBLIC_DIR if is_public else (USERS_DIR / user_id)
    target_path = (base_dir / clean_path).resolve()

    # 安全检查：必须在根存储基准目录内
    if not str(target_path).startswith(str(base_dir.resolve())):
        raise HTTPException(status_code=400, detail="非法路径访问：禁止越权穿透")

    return target_path

def get_node_info(path: Path, base_dir: Path, owner_id: str, is_public: bool = False) -> dict:
    """
    解析文件/文件夹的元数据对象，格式与前端 Zustand 结构完全对齐。
    """
    stat = path.stat()
    rel_path = path.relative_to(base_dir).as_posix()
    parent_rel = path.parent.relative_to(base_dir).as_posix()
    
    parent_id = None
    if parent_rel != ".":
        parent_id = f"pub_{parent_rel}" if is_public else f"pri_{parent_rel}"
    elif is_public:
        parent_id = "folder_public_root"

    node_id = f"pub_{rel_path}" if is_public else f"pri_{rel_path}"

    return {
        "id": node_id,
        "name": path.name,
        "size": stat.st_size if path.is_file() else None,
        "isFolder": path.is_dir(),
        "uploadTime": format_timestamp(stat.st_mtime),
        "parentId": parent_id,
        "ownerId": owner_id,
        "isPublicFolder": is_public,
        "virtualPath": rel_path
    }

def format_timestamp(ts: float) -> str:
    import datetime
    return datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")

def safe_soft_delete(target_path: Path) -> Path:
    """
    软删除：绝不物理销毁，自动移入云端独立防丢回收站 (Web_Recycle_Bin)
    """
    import datetime
    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    recycle_target = RECYCLE_DIR / f"{timestamp}_{target_path.name}"
    
    # 移动到回收站
    shutil.move(str(target_path), str(recycle_target))
    return recycle_target
