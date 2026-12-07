import json
import sqlite3
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel

from app.database import get_db
from app.utils.security import get_current_user

router = APIRouter(prefix="/api/ai", tags=["ai"])

LOCAL_AGENT_URL = "http://127.0.0.1:18001"
TOKEN_FILE = Path("/home/ubuntu/netdisk_server/.frp_token")


def _get_agent_token() -> str:
    if TOKEN_FILE.exists():
        return TOKEN_FILE.read_text(encoding="utf-8").strip()
    return ""


def _agent_headers() -> Dict[str, str]:
    token = _get_agent_token()
    return {"X-Agent-Token": token} if token else {}


def _parse_allowed_projects(user: dict) -> List[str]:
    raw = user.get("allowed_projects") or user.get("allowedProjects") or "[]"
    if isinstance(raw, list):
        return [str(x).strip() for x in raw if str(x).strip()]
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                return [str(x).strip() for x in parsed if str(x).strip()]
        except Exception:
            pass
    return []


def _require_ai_user_and_project(current_user: dict, project: Optional[str] = None) -> List[str]:
    role = (current_user.get("role") or "").lower()
    if role == "guest":
        raise HTTPException(status_code=403, detail="访客账号无权使用 AI 助手模块")

    allowed = _parse_allowed_projects(current_user)
    if role in ("admin", "sub_admin"):
        if not allowed:
            allowed = ["通用公用库"]
        if project:
            p = project.strip()
            if not p or ".." in p or "/" in p or "\\" in p or p.startswith("_"):
                raise HTTPException(status_code=400, detail="非法项目名称")
            if p not in allowed:
                allowed.append(p)
        return allowed

    if not allowed:
        allowed = ["通用公用库"]

    if project:
        p = project.strip()
        if not p or ".." in p or "/" in p or "\\" in p or p.startswith("_"):
            raise HTTPException(status_code=400, detail="非法项目名称")
        if p not in allowed:
            raise HTTPException(status_code=403, detail=f"当前账号无权访问项目【{p}】的知识库")
    return allowed


def _offline_payload(detail: str = "本地算力离线") -> Dict[str, Any]:
    return {
        "online": False,
        "ollama_online": False,
        "status": "offline",
        "message": detail,
    }


class CreateSessionReq(BaseModel):
    project_name: str
    title: Optional[str] = None


class DeletePairReq(BaseModel):
    message_id: str


class AttachmentPayload(BaseModel):
    name: str
    content_base64: str


class ChatRequest(BaseModel):
    session_id: str
    project_name: str
    content: str
    attachments: List[AttachmentPayload] = []
    generate_docx: bool = False
    docx_title: Optional[str] = None
    deep_thinking: bool = False


class KbSyncReq(BaseModel):
    project_name: str


class KbDeleteReq(BaseModel):
    project_name: str
    rel_path: str


class SaveNoteReq(BaseModel):
    title: str
    content: str
    folder_id: Optional[str] = None
    is_public: bool = False


@router.get("/status")
async def get_ai_status(
    project: Optional[str] = Query(default=None),
    current_user: dict = Depends(get_current_user),
):
    allowed = _require_ai_user_and_project(current_user, project)
    try:
        async with httpx.AsyncClient(timeout=2.5) as client:
            resp = await client.get(f"{LOCAL_AGENT_URL}/health", headers=_agent_headers())
            if resp.status_code == 200:
                data = resp.json()
                return {
                    "online": True,
                    "ollama_online": bool(data.get("ollama_online", True)),
                    "status": "online",
                    "message": "本地算力在线",
                    "chat_model": data.get("chat_model", "qwen2.5:7b"),
                    "embed_model": data.get("embed_model", "bge-m3"),
                    "allowed_projects": allowed,
                }
    except Exception:
        pass
    return {
        **_offline_payload("本地算力离线"),
        "allowed_projects": allowed,
    }


@router.get("/sessions")
def list_sessions(
    project: Optional[str] = Query(default=None),
    current_user: dict = Depends(get_current_user),
):
    allowed = _require_ai_user_and_project(current_user, project)
    conn = get_db()
    try:
        cur = conn.cursor()
        if project:
            cur.execute(
                """
                SELECT id, user_id, project_name, title, created_at, updated_at
                FROM ai_sessions
                WHERE user_id = ? AND project_name = ?
                ORDER BY updated_at DESC, created_at DESC
                """,
                (current_user["id"], project.strip()),
            )
        else:
            cur.execute(
                """
                SELECT id, user_id, project_name, title, created_at, updated_at
                FROM ai_sessions
                WHERE user_id = ?
                ORDER BY updated_at DESC, created_at DESC
                """,
                (current_user["id"],),
            )
        rows = [dict(r) for r in cur.fetchall()]
        return {"sessions": rows, "allowed_projects": allowed}
    finally:
        conn.close()


@router.post("/sessions")
def create_session(
    req: CreateSessionReq,
    current_user: dict = Depends(get_current_user),
):
    _require_ai_user_and_project(current_user, req.project_name)
    sid = f"sess_{uuid.uuid4().hex[:12]}"
    title = (req.title or "").strip() or f"{req.project_name} - 新对话"
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO ai_sessions (id, user_id, project_name, title)
            VALUES (?, ?, ?, ?)
            """,
            (sid, current_user["id"], req.project_name.strip(), title),
        )
        conn.commit()
        cur.execute(
            "SELECT id, user_id, project_name, title, created_at, updated_at FROM ai_sessions WHERE id = ?",
            (sid,),
        )
        row = dict(cur.fetchone())
        return {"session": row}
    finally:
        conn.close()


@router.delete("/sessions/{session_id}")
def delete_session(
    session_id: str,
    current_user: dict = Depends(get_current_user),
):
    _require_ai_user_and_project(current_user)
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute("SELECT id, user_id FROM ai_sessions WHERE id = ?", (session_id,))
        row = cur.fetchone()
        if not row or row["user_id"] != current_user["id"]:
            raise HTTPException(status_code=404, detail="会话不存在或无权操作")
        cur.execute("DELETE FROM ai_messages WHERE session_id = ? AND user_id = ?", (session_id, current_user["id"]))
        cur.execute("DELETE FROM ai_sessions WHERE id = ? AND user_id = ?", (session_id, current_user["id"]))
        conn.commit()
        return {"ok": True, "deleted_session_id": session_id}
    finally:
        conn.close()


@router.get("/sessions/{session_id}/messages")
def get_session_messages(
    session_id: str,
    current_user: dict = Depends(get_current_user),
):
    _require_ai_user_and_project(current_user)
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute("SELECT id, user_id, project_name, title FROM ai_sessions WHERE id = ?", (session_id,))
        sess = cur.fetchone()
        if not sess or sess["user_id"] != current_user["id"]:
            raise HTTPException(status_code=404, detail="会话不存在或无权访问")
        cur.execute(
            """
            SELECT id, session_id, role, content, meta_json, seq_no, created_at
            FROM ai_messages
            WHERE session_id = ? AND user_id = ?
            ORDER BY seq_no ASC, created_at ASC
            """,
            (session_id, current_user["id"]),
        )
        msgs = []
        for r in cur.fetchall():
            item = dict(r)
            try:
                item["meta"] = json.loads(item.get("meta_json") or "{}")
            except Exception:
                item["meta"] = {}
            msgs.append(item)
        return {"session": dict(sess), "messages": msgs}
    finally:
        conn.close()


@router.post("/sessions/{session_id}/messages/delete-pair")
def delete_message_pair(
    session_id: str,
    req: DeletePairReq,
    current_user: dict = Depends(get_current_user),
):
    """成对删除一轮问答（用户提问 + 对应的助手回复），精准裁剪上下文记忆。"""
    _require_ai_user_and_project(current_user)
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute("SELECT id, user_id FROM ai_sessions WHERE id = ?", (session_id,))
        sess = cur.fetchone()
        if not sess or sess["user_id"] != current_user["id"]:
            raise HTTPException(status_code=404, detail="会话不存在")

        cur.execute(
            """
            SELECT id, role, seq_no
            FROM ai_messages
            WHERE session_id = ? AND user_id = ?
            ORDER BY seq_no ASC, created_at ASC
            """,
            (session_id, current_user["id"]),
        )
        rows = [dict(r) for r in cur.fetchall()]
        target_idx = next((i for i, m in enumerate(rows) if m["id"] == req.message_id), -1)
        if target_idx == -1:
            raise HTTPException(status_code=404, detail="目标消息不存在")

        ids_to_delete = {rows[target_idx]["id"]}
        target_role = rows[target_idx]["role"]
        if target_role == "user" and target_idx + 1 < len(rows) and rows[target_idx + 1]["role"] == "assistant":
            ids_to_delete.add(rows[target_idx + 1]["id"])
        elif target_role == "assistant" and target_idx - 1 >= 0 and rows[target_idx - 1]["role"] == "user":
            ids_to_delete.add(rows[target_idx - 1]["id"])

        placeholders = ",".join("?" for _ in ids_to_delete)
        cur.execute(
            f"DELETE FROM ai_messages WHERE session_id = ? AND user_id = ? AND id IN ({placeholders})",
            (session_id, current_user["id"], *ids_to_delete),
        )
        conn.commit()
        return {"ok": True, "deleted_ids": list(ids_to_delete)}
    finally:
        conn.close()


@router.post("/chat/stream")
async def chat_stream(
    req: ChatRequest,
    current_user: dict = Depends(get_current_user),
):
    _require_ai_user_and_project(current_user, req.project_name)
    user_text = (req.content or "").strip()
    if not user_text and not req.attachments:
        raise HTTPException(status_code=400, detail="请输入问题或上传附件")

    # 校验会话并读取历史上下文
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute("SELECT id, user_id, project_name, title FROM ai_sessions WHERE id = ?", (req.session_id,))
        sess = cur.fetchone()
        if not sess or sess["user_id"] != current_user["id"]:
            raise HTTPException(status_code=404, detail="会话不存在或无权使用")

        cur.execute(
            """
            SELECT role, content FROM ai_messages
            WHERE session_id = ? AND user_id = ?
            ORDER BY seq_no DESC, created_at DESC LIMIT 12
            """,
            (req.session_id, current_user["id"]),
        )
        history_rows = list(reversed([dict(r) for r in cur.fetchall()]))

        cur.execute(
            "SELECT COALESCE(MAX(seq_no), 0) AS max_seq FROM ai_messages WHERE session_id = ?",
            (req.session_id,),
        )
        next_seq = int(cur.fetchone()["max_seq"] or 0) + 1

        user_msg_id = f"msg_{uuid.uuid4().hex[:12]}"
        att_names = [a.name for a in req.attachments]
        user_meta = {"attachments": att_names} if att_names else {}
        display_user_content = user_text or f"[上传附件: {', '.join(att_names)}]"

        cur.execute(
            """
            INSERT INTO ai_messages (id, session_id, user_id, role, content, meta_json, seq_no)
            VALUES (?, ?, ?, 'user', ?, ?, ?)
            """,
            (
                user_msg_id,
                req.session_id,
                current_user["id"],
                display_user_content,
                json.dumps(user_meta, ensure_ascii=False),
                next_seq,
            ),
        )

        # 若首轮仍为默认标题，自动提炼简短会话标题
        if sess["title"].endswith(" - 新对话") and user_text:
            short_title = user_text[:22].replace("\n", " ")
            cur.execute(
                "UPDATE ai_sessions SET title = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (short_title, req.session_id),
            )
        else:
            cur.execute(
                "UPDATE ai_sessions SET updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (req.session_id,),
            )
        conn.commit()
    finally:
        conn.close()

    agent_messages = [{"role": m["role"], "content": m["content"]} for m in history_rows if m.get("role") in {"user", "assistant"}]
    agent_messages.append({"role": "user", "content": user_text or "请总结附件内容"})

    agent_payload = {
        "project": req.project_name.strip(),
        "messages": agent_messages,
        "attachments": [{"name": a.name, "content_base64": a.content_base64} for a in req.attachments],
        "generate_docx": req.generate_docx,
        "docx_title": req.docx_title,
        "deep_thinking": req.deep_thinking,
    }

    async def sse_proxy():
        assistant_msg_id = f"msg_{uuid.uuid4().hex[:12]}"
        chunks: List[str] = []
        generated_docx: Optional[str] = None
        output_folder_rel: Optional[str] = None
        final_error: Optional[str] = None

        try:
            async with httpx.AsyncClient(timeout=300.0) as client:
                async with client.stream(
                    "POST",
                    f"{LOCAL_AGENT_URL}/chat/stream",
                    json=agent_payload,
                    headers=_agent_headers(),
                ) as resp:
                    if resp.status_code != 200:
                        raise RuntimeError(f"本地 Agent 返回异常状态 {resp.status_code}")

                    async for line in resp.aiter_lines():
                        if not line:
                            continue
                        if line.startswith("data: "):
                            raw_data = line[6:]
                            try:
                                evt = json.loads(raw_data)
                                etype = evt.get("type")
                                if etype == "delta":
                                    delta = evt.get("content") or ""
                                    chunks.append(delta)
                                    yield f"data: {json.dumps({'type': 'delta', 'content': delta, 'user_message_id': user_msg_id}, ensure_ascii=False)}\n\n"
                                elif etype == "done":
                                    generated_docx = evt.get("generatedDocx")
                                    output_folder_rel = evt.get("outputFolder")
                                elif etype == "error":
                                    final_error = evt.get("message") or "本地推理出错"
                                    yield f"data: {json.dumps({'type': 'error', 'message': final_error, 'user_message_id': user_msg_id}, ensure_ascii=False)}\n\n"
                            except Exception:
                                pass
        except Exception:
            final_error = "本地算力离线"
            err_evt = json.dumps(
                {"type": "error", "message": "本地算力离线", "offline": True, "user_message_id": user_msg_id},
                ensure_ascii=False,
            )
            yield f"data: {err_evt}\n\n"

        full_answer = "".join(chunks).strip()
        if not full_answer and final_error:
            full_answer = f"[{final_error}]"

        meta_obj: Dict[str, Any] = {}
        if generated_docx:
            meta_obj["generatedDocx"] = generated_docx
            meta_obj["outputFolder"] = output_folder_rel
        if final_error:
            meta_obj["error"] = final_error

        db_conn = get_db()
        try:
            c = db_conn.cursor()
            c.execute(
                "SELECT COALESCE(MAX(seq_no), 0) AS max_seq FROM ai_messages WHERE session_id = ?",
                (req.session_id,),
            )
            asst_seq = int(c.fetchone()["max_seq"] or 0) + 1
            c.execute(
                """
                INSERT INTO ai_messages (id, session_id, user_id, role, content, meta_json, seq_no)
                VALUES (?, ?, ?, 'assistant', ?, ?, ?)
                """,
                (
                    assistant_msg_id,
                    req.session_id,
                    current_user["id"],
                    full_answer,
                    json.dumps(meta_obj, ensure_ascii=False),
                    asst_seq,
                ),
            )
            c.execute(
                "UPDATE ai_sessions SET updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (req.session_id,),
            )
            db_conn.commit()
        finally:
            db_conn.close()

        done_evt = json.dumps(
            {
                "type": "done",
                "user_message_id": user_msg_id,
                "assistant_message_id": assistant_msg_id,
                "generatedDocx": generated_docx,
                "outputFolder": output_folder_rel,
            },
            ensure_ascii=False,
        )
        yield f"data: {done_evt}\n\n"

    return StreamingResponse(sse_proxy(), media_type="text/event-stream")


@router.get("/kb/tree")
async def kb_tree(
    project: str = Query(...),
    current_user: dict = Depends(get_current_user),
):
    _require_ai_user_and_project(current_user, project)
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.get(
                f"{LOCAL_AGENT_URL}/kb/tree",
                params={"project": project.strip()},
                headers=_agent_headers(),
            )
            resp.raise_for_status()
            return {"online": True, **resp.json()}
    except Exception:
        return {
            **_offline_payload("本地算力离线"),
            "project": project.strip(),
            "kbFiles": [],
            "outputFiles": [],
            "lastSync": "离线不可用",
            "chunkCount": 0,
        }


@router.post("/kb/sync")
async def kb_sync(
    req: KbSyncReq,
    current_user: dict = Depends(get_current_user),
):
    _require_ai_user_and_project(current_user, req.project_name)
    try:
        async with httpx.AsyncClient(timeout=180.0) as client:
            resp = await client.post(
                f"{LOCAL_AGENT_URL}/kb/sync",
                json={"project": req.project_name.strip()},
                headers=_agent_headers(),
            )
            if resp.status_code >= 400:
                raise HTTPException(status_code=resp.status_code, detail=resp.text)
            return {"online": True, **resp.json()}
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=503, detail="本地算力离线")


@router.post("/kb/delete")
async def kb_delete(
    req: KbDeleteReq,
    current_user: dict = Depends(get_current_user),
):
    _require_ai_user_and_project(current_user, req.project_name)
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                f"{LOCAL_AGENT_URL}/kb/delete",
                json={"project": req.project_name.strip(), "rel_path": req.rel_path},
                headers=_agent_headers(),
            )
            if resp.status_code >= 400:
                raise HTTPException(status_code=resp.status_code, detail=resp.text)
            return {"online": True, **resp.json()}
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=503, detail="本地算力离线")


@router.get("/kb/download")
async def kb_download(
    project: str = Query(...),
    rel_path: str = Query(...),
    current_user: dict = Depends(get_current_user),
):
    _require_ai_user_and_project(current_user, project)
    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.get(
                f"{LOCAL_AGENT_URL}/kb/download",
                params={"project": project.strip(), "rel_path": rel_path},
                headers=_agent_headers(),
            )
            if resp.status_code != 200:
                raise HTTPException(status_code=resp.status_code, detail="文件下载失败")
            filename = Path(rel_path).name or "download.bin"
            return Response(
                content=resp.content,
                media_type="application/octet-stream",
                headers={"Content-Disposition": f'attachment; filename="{filename}"'},
            )
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=503, detail="本地算力离线")


@router.post("/save-to-note")
def save_ai_output_to_note(
    req: SaveNoteReq,
    current_user: dict = Depends(get_current_user),
):
    _require_ai_user_and_project(current_user)
    note_id = f"note_{uuid.uuid4().hex[:12]}"
    title = (req.title or "AI 助手整理笔记").strip()[:80]
    content = req.content or ""
    author_name = current_user.get("name") or current_user.get("username") or "用户"

    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO notes (id, user_id, folder_id, title, content, code_pages, is_public, author_name, updated_at)
            VALUES (?, ?, ?, ?, ?, '[]', ?, ?, CURRENT_TIMESTAMP)
            """,
            (
                note_id,
                current_user["id"],
                req.folder_id,
                title,
                content,
                1 if req.is_public else 0,
                author_name,
            ),
        )
        conn.commit()
        return {"ok": True, "note_id": note_id, "title": title}
    except sqlite3.Error as e:
        raise HTTPException(status_code=500, detail=f"转存笔记失败: {e}")
    finally:
        conn.close()


class ProjectManageReq(BaseModel):
    project_name: str


@router.get("/projects")
async def list_accessible_projects(current_user: dict = Depends(get_current_user)):
    allowed = _require_ai_user_and_project(current_user)
    all_known = list(dict.fromkeys(["通用公用库", *allowed]))
    try:
        async with httpx.AsyncClient(timeout=4.0) as client:
            resp = await client.get(f"{LOCAL_AGENT_URL}/projects", headers=_agent_headers())
            if resp.status_code == 200:
                local_list = resp.json().get("projects") or []
                for p in local_list:
                    if p not in all_known:
                        all_known.append(p)
    except Exception:
        pass

    conn = get_db()
    try:
        cur = conn.cursor()
        rows = cur.execute("SELECT project_name, status FROM ai_projects").fetchall()
        recycled_set = {r["project_name"] for r in rows if r["status"] == "recycled"}
    finally:
        conn.close()

    role = (current_user.get("role") or "").lower()
    if role in ("admin", "sub_admin"):
        visible = [p for p in all_known if p not in recycled_set or p in allowed]
    else:
        visible = [p for p in allowed if p not in recycled_set]
    if "通用公用库" not in visible:
        visible.insert(0, "通用公用库")
    return {"projects": visible, "allowed_projects": allowed}


@router.post("/projects/create")
async def create_project(
    req: ProjectManageReq,
    current_user: dict = Depends(get_current_user),
):
    _require_ai_user_and_project(current_user)
    proj_name = (req.project_name or "").strip()
    if not proj_name or len(proj_name) > 40 or proj_name.startswith("_") or proj_name.startswith(".") or "/" in proj_name or "\\" in proj_name or ".." in proj_name:
        raise HTTPException(status_code=400, detail="项目名称不合法")

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                f"{LOCAL_AGENT_URL}/projects/create",
                json={"project": proj_name},
                headers=_agent_headers(),
            )
            if resp.status_code >= 400:
                detail = resp.text
                try:
                    detail = resp.json().get("detail", detail)
                except Exception:
                    pass
                raise HTTPException(status_code=resp.status_code, detail=detail)
            agent_data = resp.json()
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=503, detail="本地算力离线")

    conn = get_db()
    try:
        cur = conn.cursor()
        row = cur.execute("SELECT allowed_projects FROM users WHERE id = ?", (current_user["id"],)).fetchone()
        cur_allowed: List[str] = []
        if row:
            try:
                parsed = json.loads(row["allowed_projects"] or "[]")
                if isinstance(parsed, list):
                    cur_allowed = [str(x).strip() for x in parsed if str(x).strip()]
            except Exception:
                cur_allowed = []
        if proj_name not in cur_allowed:
            cur_allowed.append(proj_name)
        cur.execute(
            "UPDATE users SET allowed_projects = ? WHERE id = ?",
            (json.dumps(cur_allowed, ensure_ascii=False), current_user["id"]),
        )
        owner_name = current_user.get("name") or current_user.get("username") or ""
        cur.execute(
            """
            INSERT INTO ai_projects (project_name, owner_user_id, owner_name, status, recycled_path, updated_at)
            VALUES (?, ?, ?, 'active', NULL, CURRENT_TIMESTAMP)
            ON CONFLICT(project_name) DO UPDATE SET
                status = 'active',
                recycled_path = NULL,
                updated_at = CURRENT_TIMESTAMP
            """,
            (proj_name, current_user["id"], owner_name),
        )
        conn.commit()
        return {
            "ok": True,
            "project": proj_name,
            "allowed_projects": cur_allowed,
            "agent": agent_data,
        }
    finally:
        conn.close()


@router.post("/projects/delete")
async def delete_project(
    req: ProjectManageReq,
    current_user: dict = Depends(get_current_user),
):
    proj_name = (req.project_name or "").strip()
    if proj_name == "通用公用库":
        raise HTTPException(status_code=400, detail="通用公用库为系统默认项目，不支持删除")

    allowed = _require_ai_user_and_project(current_user, proj_name)
    role = (current_user.get("role") or "").lower()
    if role not in ("admin", "sub_admin") and proj_name not in allowed:
        raise HTTPException(status_code=403, detail="你没有该项目权限，无法删除")

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                f"{LOCAL_AGENT_URL}/projects/delete",
                json={"project": proj_name},
                headers=_agent_headers(),
            )
            if resp.status_code >= 400:
                detail = resp.text
                try:
                    detail = resp.json().get("detail", detail)
                except Exception:
                    pass
                raise HTTPException(status_code=resp.status_code, detail=detail)
            agent_data = resp.json()
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=503, detail="本地算力离线")

    conn = get_db()
    try:
        cur = conn.cursor()
        user_rows = cur.execute("SELECT id, allowed_projects FROM users").fetchall()
        updated_self_allowed: List[str] = ["通用公用库"]
        for u in user_rows:
            try:
                arr = json.loads(u["allowed_projects"] or "[]")
                if not isinstance(arr, list):
                    arr = []
            except Exception:
                arr = []
            if proj_name in arr:
                new_arr = [x for x in arr if x != proj_name] or ["通用公用库"]
                cur.execute(
                    "UPDATE users SET allowed_projects = ? WHERE id = ?",
                    (json.dumps(new_arr, ensure_ascii=False), u["id"]),
                )
                if u["id"] == current_user["id"]:
                    updated_self_allowed = new_arr
            elif u["id"] == current_user["id"] and arr:
                updated_self_allowed = [str(x) for x in arr]

        cur.execute(
            """
            INSERT INTO ai_projects (project_name, owner_user_id, owner_name, status, recycled_path, updated_at)
            VALUES (?, ?, '', 'recycled', ?, CURRENT_TIMESTAMP)
            ON CONFLICT(project_name) DO UPDATE SET
                status = 'recycled',
                recycled_path = excluded.recycled_path,
                updated_at = CURRENT_TIMESTAMP
            """,
            (proj_name, current_user["id"], agent_data.get("recycledPath")),
        )
        conn.commit()
        return {
            "ok": True,
            "project": proj_name,
            "recycledPath": agent_data.get("recycledPath"),
            "allowed_projects": updated_self_allowed,
        }
    finally:
        conn.close()


class SaveMemoryReq(BaseModel):
    project_name: str
    title: Optional[str] = None
    content: str


class DeleteMemoryReq(BaseModel):
    project_name: str
    filename: str


@router.get("/memories")
async def list_project_user_memories(
    project: str,
    current_user: dict = Depends(get_current_user),
):
    _require_ai_user_and_project(current_user, project)
    uid = str(current_user.get("id") or "")
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(
                f"{LOCAL_AGENT_URL}/memories/list",
                params={"project": project, "user_id": uid},
                headers=_agent_headers(),
            )
            if resp.status_code >= 400:
                detail = resp.text
                try:
                    detail = resp.json().get("detail", detail)
                except Exception:
                    pass
                raise HTTPException(status_code=resp.status_code, detail=detail)
            return resp.json()
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=503, detail="本地算力离线")


@router.post("/memories/save")
async def save_project_user_memory(
    req: SaveMemoryReq,
    current_user: dict = Depends(get_current_user),
):
    _require_ai_user_and_project(current_user, req.project_name)
    if not (req.content or "").strip():
        raise HTTPException(status_code=400, detail="记忆内容不能为空")
    uid = str(current_user.get("id") or "")
    uname = str(current_user.get("name") or current_user.get("username") or uid)
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                f"{LOCAL_AGENT_URL}/memories/save",
                json={
                    "project": req.project_name,
                    "user_id": uid,
                    "user_name": uname,
                    "title": req.title,
                    "content": req.content,
                },
                headers=_agent_headers(),
            )
            if resp.status_code >= 400:
                detail = resp.text
                try:
                    detail = resp.json().get("detail", detail)
                except Exception:
                    pass
                raise HTTPException(status_code=resp.status_code, detail=detail)
            return resp.json()
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=503, detail="本地算力离线")


@router.post("/memories/delete")
async def delete_project_user_memory(
    req: DeleteMemoryReq,
    current_user: dict = Depends(get_current_user),
):
    _require_ai_user_and_project(current_user, req.project_name)
    uid = str(current_user.get("id") or "")
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                f"{LOCAL_AGENT_URL}/memories/delete",
                json={
                    "project": req.project_name,
                    "user_id": uid,
                    "filename": req.filename,
                },
                headers=_agent_headers(),
            )
            if resp.status_code >= 400:
                detail = resp.text
                try:
                    detail = resp.json().get("detail", detail)
                except Exception:
                    pass
                raise HTTPException(status_code=resp.status_code, detail=detail)
            return resp.json()
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=503, detail="本地算力离线")
