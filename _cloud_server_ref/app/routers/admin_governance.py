import sqlite3
from pathlib import Path
from typing import Any, Dict, List

import httpx
from fastapi import APIRouter, Depends, HTTPException

from app.config import CHUNKS_DIR, PUBLIC_DIR, USERS_DIR
from app.routers.ai import LOCAL_AGENT_URL, _agent_headers
from app.routers.auth import get_current_user

router = APIRouter(prefix="/api/admin", tags=["admin_governance"])


def _resolve_db_path() -> Path:
    base_dir = Path(__file__).resolve().parents[2]
    for candidate in (base_dir / "netdisk.db", Path("netdisk.db").resolve()):
        if candidate.exists():
            return candidate
    return base_dir / "netdisk.db"


DB_PATH = _resolve_db_path()


def _require_admin(current_user: Dict[str, Any]) -> None:
    if (current_user.get("role") or "").lower() not in ("admin", "sub_admin"):
        raise HTTPException(status_code=403, detail="仅超级管理员可访问系统治理接口")


def _format_audits(conn: sqlite3.Connection, keyword: str = "", limit: int = 50) -> List[Dict[str, Any]]:
    tables = {
        r["name"]
        for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }
    if "audit_logs" not in tables:
        return []
    kw = (keyword or "").strip().lower()
    rows = conn.execute(
        """
        SELECT id, timestamp, operator_name, operator_username, action, target_name, details
        FROM audit_logs
        ORDER BY id DESC
        LIMIT ?
        """,
        (max(limit * 2, 100),),
    ).fetchall()
    result: List[Dict[str, Any]] = []
    for r in rows:
        username = r["operator_name"] or r["operator_username"] or "系统"
        action = r["action"] or "操作"
        target = r["target_name"] or ""
        detail = r["details"] or ""
        created_at = r["timestamp"] or ""
        hay = f"{username} {action} {target} {detail}".lower()
        if kw and kw not in hay:
            continue
        result.append({
            "id": r["id"],
            "username": username,
            "action": action,
            "target": target,
            "detail": detail,
            "created_at": created_at,
        })
        if len(result) >= limit:
            break
    return result


@router.get("/overview")
async def get_governance_overview(current_user: Dict[str, Any] = Depends(get_current_user)):
    _require_admin(current_user)

    db_stats: Dict[str, Any] = {
        "usersCount": 0,
        "notesCount": 0,
        "auditLogsCount": 0,
        "recentAudits": [],
    }
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    try:
        tables = {
            r["name"]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        if "users" in tables:
            db_stats["usersCount"] = conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"]
        if "notes" in tables:
            db_stats["notesCount"] = conn.execute("SELECT COUNT(*) AS c FROM notes").fetchone()["c"]
        if "audit_logs" in tables:
            db_stats["auditLogsCount"] = conn.execute("SELECT COUNT(*) AS c FROM audit_logs").fetchone()["c"]
            db_stats["recentAudits"] = _format_audits(conn, keyword="", limit=30)
    finally:
        conn.close()

    agent_info: Dict[str, Any] = {
        "online": False,
        "agentUrl": LOCAL_AGENT_URL,
        "projects": [],
        "detail": "未连接",
    }
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            health_resp = await client.get(f"{LOCAL_AGENT_URL}/health", headers=_agent_headers())
            if health_resp.status_code < 400:
                agent_info["online"] = True
                try:
                    agent_info["detail"] = health_resp.json()
                except Exception:
                    agent_info["detail"] = "在线"
            proj_resp = await client.get(f"{LOCAL_AGENT_URL}/projects", headers=_agent_headers())
            if proj_resp.status_code < 400:
                p_data = proj_resp.json()
                if isinstance(p_data, list):
                    agent_info["projects"] = p_data
                elif isinstance(p_data, dict) and isinstance(p_data.get("projects"), list):
                    agent_info["projects"] = p_data["projects"]
    except Exception as exc:
        agent_info["detail"] = f"离线或不可达: {str(exc)[:80]}"

    return {
        "db": db_stats,
        "agent": agent_info,
    }


@router.get("/memories/inspect")
async def inspect_project_memories(
    project: str,
    user_id: str,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    _require_admin(current_user)
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(
                f"{LOCAL_AGENT_URL}/memories/list",
                params={"project": project, "user_id": user_id},
                headers=_agent_headers(),
            )
            if resp.status_code >= 400:
                raise HTTPException(status_code=resp.status_code, detail=resp.text)
            return resp.json()
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=503, detail="本地算力离线")


@router.get("/memories/overview")
async def admin_memories_overview(
    project: str,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    _require_admin(current_user)
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(
                f"{LOCAL_AGENT_URL}/memories/overview",
                params={"project": project},
                headers=_agent_headers(),
            )
            if resp.status_code == 404:
                return {"project": project, "users": [], "totalFiles": 0}
            if resp.status_code >= 400:
                raise HTTPException(status_code=resp.status_code, detail="本地记忆总览接口暂不可用")
            return resp.json()
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=503, detail="本地算力离线")


@router.post("/memories/cleanup-orphan")
async def admin_cleanup_orphan_memories(
    payload: Dict[str, Any],
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    _require_admin(current_user)
    project = str((payload or {}).get("project") or "").strip()
    if not project:
        raise HTTPException(status_code=400, detail="缺少 project 参数")

    active_ids: List[str] = []
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    try:
        tables = {
            r["name"]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        if "users" in tables:
            for r in conn.execute("SELECT id, username FROM users").fetchall():
                if r["id"] is not None:
                    active_ids.append(str(r["id"]))
                if r["username"]:
                    active_ids.append(str(r["username"]))
    finally:
        conn.close()

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                f"{LOCAL_AGENT_URL}/memories/cleanup-orphan",
                json={"project": project, "active_user_ids": active_ids},
                headers=_agent_headers(),
            )
            if resp.status_code >= 400:
                raise HTTPException(status_code=resp.status_code, detail=resp.text)
            return resp.json()
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=503, detail="本地算力离线")


def _iter_storage_roots() -> List[Path]:
    roots: List[Path] = []
    for p in (Path(USERS_DIR), Path(PUBLIC_DIR), Path(CHUNKS_DIR)):
        rp = p.resolve()
        if rp.exists() and rp.is_dir() and rp not in roots:
            roots.append(rp)
    return roots


@router.get("/governance/detail")
async def get_governance_detail(
    q: str = "",
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    _require_admin(current_user)
    keyword = (q or "").strip().lower()

    file_entries: List[Dict[str, Any]] = []
    total_bytes = 0
    for root in _iter_storage_roots():
        root_tag = root.name
        for fpath in root.rglob("*"):
            if not fpath.is_file():
                continue
            try:
                st = fpath.stat()
                rel = f"{root_tag}/{str(fpath.relative_to(root)).replace(chr(92), '/')}"
                total_bytes += st.st_size
                if not keyword or keyword in rel.lower():
                    file_entries.append({
                        "path": rel,
                        "size": st.st_size,
                        "updatedAt": int(st.st_mtime),
                    })
            except Exception:
                continue
    file_entries.sort(key=lambda x: x["size"], reverse=True)

    notes_list: List[Dict[str, Any]] = []
    audits_list: List[Dict[str, Any]] = []
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    try:
        tables = {
            r["name"]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        if "notes" in tables:
            rows = conn.execute(
                "SELECT id, title, author_name, user_id, updated_at FROM notes ORDER BY rowid DESC LIMIT 50"
            ).fetchall()
            for r in rows:
                title_str = str(r["title"] or f"笔记 #{r['id']}")
                owner_str = str(r["author_name"] or r["user_id"] or "-")
                if not keyword or keyword in title_str.lower() or keyword in owner_str.lower():
                    notes_list.append({
                        "id": r["id"],
                        "title": title_str,
                        "owner": owner_str,
                        "updatedAt": str(r["updated_at"] or "-"),
                    })
        audits_list = _format_audits(conn, keyword=keyword, limit=50)
    finally:
        conn.close()

    return {
        "storage": {
            "root": ", ".join(str(r) for r in _iter_storage_roots()) or "未初始化",
            "totalFiles": len(file_entries),
            "totalBytes": total_bytes,
            "topFiles": file_entries[:15],
        },
        "notes": notes_list[:25],
        "audits": audits_list[:50],
    }


@router.post("/governance/files/delete")
async def delete_storage_file(
    payload: Dict[str, Any],
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    _require_admin(current_user)
    raw_path = str((payload or {}).get("path") or "").strip().lstrip("/\\")
    if not raw_path or "/" not in raw_path:
        raise HTTPException(status_code=400, detail="缺少合法文件路径")

    prefix, rel_sub = raw_path.split("/", 1)
    matched_root = None
    for root in _iter_storage_roots():
        if root.name == prefix:
            matched_root = root
            break
    if matched_root is None:
        raise HTTPException(status_code=400, detail="无效存储根目录")

    target = (matched_root / rel_sub).resolve()
    if matched_root not in target.parents or not target.is_file():
        raise HTTPException(status_code=400, detail="非法文件路径或文件不存在")

    target.unlink()
    return {"ok": True, "deletedPath": raw_path}


@router.post("/governance/notes/delete")
async def delete_note_record(
    payload: Dict[str, Any],
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    _require_admin(current_user)
    note_id = (payload or {}).get("id")
    if note_id is None:
        raise HTTPException(status_code=400, detail="缺少笔记 ID")

    conn = sqlite3.connect(str(DB_PATH))
    try:
        cur = conn.execute("DELETE FROM notes WHERE id = ?", (note_id,))
        conn.commit()
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="笔记不存在")
    finally:
        conn.close()

    return {"ok": True, "deletedId": note_id}


@router.post("/governance/audits/prune")
async def prune_old_audits(
    payload: Dict[str, Any],
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    _require_admin(current_user)
    keep_latest = int((payload or {}).get("keepLatest") or 200)
    if keep_latest < 0:
        keep_latest = 0

    conn = sqlite3.connect(str(DB_PATH))
    try:
        if keep_latest == 0:
            cur = conn.execute("DELETE FROM audit_logs")
        else:
            cur = conn.execute(
                """
                DELETE FROM audit_logs
                WHERE id NOT IN (
                    SELECT id FROM audit_logs ORDER BY id DESC LIMIT ?
                )
                """,
                (keep_latest,),
            )
        conn.commit()
        removed = cur.rowcount
    finally:
        conn.close()

    return {"ok": True, "removedCount": removed}
