import os
import re
import json
import uuid
import hashlib
import sqlite3
import tempfile
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple
from pydantic import BaseModel
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
from app.database import get_db
from app.config import STORAGE_DIR
from app.utils.security import get_current_user, get_optional_user, is_any_admin

router = APIRouter(prefix="/api/notes", tags=["Notes"])

NOTE_IMAGES_DIR = STORAGE_DIR / "note_images"
NOTE_IMAGES_DIR.mkdir(parents=True, exist_ok=True)

PRIORITY_MD_TAG = {
    "high": "[紧急] ",
    "medium": "[重要] ",
    "normal": "",
    "low": "[低] ",
}


def _cleanup_temp_file(path: str) -> None:
    try:
        if path and os.path.exists(path):
            os.unlink(path)
    except OSError:
        pass


def _init_note_extra_tables() -> None:
    conn = get_db()
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS note_shares (
                note_id TEXT NOT NULL,
                user_id TEXT NOT NULL,
                permission TEXT NOT NULL DEFAULT 'read',
                updated_at TEXT NOT NULL,
                PRIMARY KEY (note_id, user_id)
            )
            """
        )
        try:
            conn.execute("ALTER TABLE notes ADD COLUMN revision INTEGER NOT NULL DEFAULT 1")
        except sqlite3.OperationalError:
            pass
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS note_snapshots (
                id TEXT PRIMARY KEY,
                note_id TEXT NOT NULL,
                user_id TEXT NOT NULL,
                author_name TEXT NOT NULL DEFAULT '',
                message TEXT NOT NULL DEFAULT '',
                title TEXT NOT NULL DEFAULT '',
                code_pages TEXT NOT NULL DEFAULT '[]',
                revision INTEGER NOT NULL DEFAULT 1,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_note_snapshots_note_id ON note_snapshots(note_id, created_at DESC)"
        )
        conn.commit()
    finally:
        conn.close()


_init_note_extra_tables()


class NoteFolderReq(BaseModel):
    name: str


class NoteSubBlock(BaseModel):
    id: str
    type: str = "text"
    content: str = ""
    language: str = "python"
    collapsed: bool = False
    title: str = ""
    imageUrl: Optional[str] = None
    imageWidth: Optional[int] = 100


class CodePageItem(BaseModel):
    id: str
    title: str
    pageType: Optional[str] = "code"
    language: str = "python"
    code: str = ""
    blocks: Optional[List[NoteSubBlock]] = None
    richContent: Optional[str] = None

    class Config:
        extra = "allow"


class SaveNoteReq(BaseModel):
    id: Optional[str] = None
    folder_id: Optional[str] = None
    title: str = ""
    content: str = ""
    code_pages: List[CodePageItem] = []
    is_public: Optional[bool] = None
    base_revision: Optional[int] = None
    force: bool = False


class TogglePublicReq(BaseModel):
    note_id: str
    is_public: bool


class NoteShareEntryReq(BaseModel):
    user_id: str
    permission: str = "read"


class UpdateNoteSharesReq(BaseModel):
    note_id: str
    is_public: Optional[bool] = None
    shares: List[NoteShareEntryReq] = []


class MoveNoteFolderReq(BaseModel):
    note_id: str
    folder_id: Optional[str] = None


class MoveNotePageReq(BaseModel):
    source_note_id: str
    target_note_id: str
    page_id: str
    page_payload: Optional[CodePageItem] = None
    delete_empty_source: bool = False


class CreateSnapshotReq(BaseModel):
    message: str = ""
    title: Optional[str] = None
    code_pages: Optional[List[CodePageItem]] = None


def _ensure_unique_page_ids(pages: Any) -> List[Dict[str, Any]]:
    if not isinstance(pages, list):
        return []
    seen = set()
    cleaned: List[Dict[str, Any]] = []
    for idx, item_raw in enumerate(pages):
        if not isinstance(item_raw, dict):
            continue
        item = dict(item_raw)
        pid = str(item.get("id") or "").strip()
        if not pid or pid in seen:
            p_type = "note" if item.get("pageType") == "note" else "code"
            pid = f"pg_{p_type}_{uuid.uuid4().hex[:10]}_{idx}"
            item["id"] = pid
        seen.add(pid)
        cleaned.append(item)
    return cleaned


def _generate_default_note_title() -> str:
    now = datetime.now()
    return now.strftime("Note_%Y年%m月%d日_%H点%M分%S秒")


def _load_note_shares_map(cursor, note_ids: List[str]) -> Dict[str, List[Dict[str, Any]]]:
    if not note_ids:
        return {}
    placeholders = ",".join(["?"] * len(note_ids))
    cursor.execute(
        f"""
        SELECT ns.note_id, ns.user_id, ns.permission, u.username, u.name
        FROM note_shares ns
        LEFT JOIN users u ON u.id = ns.user_id
        WHERE ns.note_id IN ({placeholders})
        ORDER BY ns.updated_at ASC, ns.user_id ASC
        """,
        tuple(note_ids),
    )
    shares_map: Dict[str, List[Dict[str, Any]]] = {}
    for r in cursor.fetchall():
        perm = "edit" if str(r["permission"]).lower() == "edit" else "read"
        shares_map.setdefault(r["note_id"], []).append({
            "userId": str(r["user_id"]),
            "username": r["username"] or "",
            "name": r["name"] or r["username"] or str(r["user_id"]),
            "permission": perm,
        })
    return shares_map


def _format_note_row(
    row: sqlite3.Row,
    uid: str,
    is_guest: bool,
    is_admin: bool,
    shares_map: Dict[str, List[Dict[str, Any]]],
) -> Dict[str, Any]:
    item = dict(row)
    note_id = item["id"]
    try:
        code_pages = _ensure_unique_page_ids(json.loads(item.get("code_pages") or "[]"))
    except Exception:
        code_pages = []
    owner_id = str(item.get("user_id") or "")
    is_public = bool(item.get("is_public", 0))
    is_owner = (not is_guest) and (owner_id == uid or is_admin)
    note_shares = shares_map.get(note_id, [])
    my_share = next((s for s in note_shares if s["userId"] == uid), None)

    if is_owner:
        share_perm = "owner"
        can_edit = True
    elif my_share:
        share_perm = my_share["permission"]
        can_edit = share_perm == "edit"
    else:
        share_perm = "public" if is_public else "read"
        can_edit = False

    return {
        "id": note_id,
        "folderId": item.get("folder_id") if owner_id == uid else None,
        "title": item.get("title") or "未命名笔记",
        "content": item.get("content") or "",
        "codePages": code_pages,
        "isPublic": is_public,
        "isOwner": is_owner,
        "canEdit": can_edit,
        "sharePermission": share_perm,
        "shares": note_shares if is_owner else [],
        "authorName": item.get("author_name") or "管理员",
        "updatedAt": item.get("updated_at") or "",
        "revision": int(item.get("revision") or 1),
    }


def _check_note_permission(cursor, note_id: str, current_user: dict) -> Tuple[sqlite3.Row, bool, bool, bool]:
    """返回 (note_row, is_owner, can_edit, can_read)"""
    cursor.execute(
        "SELECT id, user_id, folder_id, title, content, code_pages, is_public, author_name, revision, updated_at FROM notes WHERE id = ?",
        (note_id,),
    )
    row = cursor.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="笔记不存在")

    is_guest = current_user.get("role") == "guest"
    uid = str(current_user["id"])
    owner_id = str(row["user_id"])
    is_owner = (not is_guest) and (owner_id == uid or is_any_admin(current_user))
    if is_owner:
        return row, True, True, True

    if not is_guest:
        cursor.execute(
            "SELECT permission FROM note_shares WHERE note_id = ? AND user_id = ?",
            (note_id, uid),
        )
        share_row = cursor.fetchone()
        if share_row:
            perm = str(share_row["permission"]).lower()
            return row, False, perm == "edit", True

    if bool(row["is_public"]):
        return row, False, False, True

    return row, False, False, False


def _insert_snapshot(
    cursor,
    note_id: str,
    user_id: str,
    author_name: str,
    message: str,
    title: str,
    code_pages_json: str,
    revision: int,
) -> Dict[str, Any]:
    snap_id = f"snap_{uuid.uuid4().hex[:10]}"
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cursor.execute(
        """
        INSERT INTO note_snapshots (id, note_id, user_id, author_name, message, title, code_pages, revision, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (snap_id, note_id, user_id, author_name, message, title, code_pages_json, int(revision), now_str),
    )
    # 每篇笔记最多保留 50 份快照
    cursor.execute(
        """
        DELETE FROM note_snapshots
        WHERE note_id = ? AND id NOT IN (
            SELECT id FROM note_snapshots WHERE note_id = ? ORDER BY created_at DESC, rowid DESC LIMIT 50
        )
        """,
        (note_id, note_id),
    )
    return {
        "id": snap_id,
        "noteId": note_id,
        "authorName": author_name,
        "message": message,
        "title": title,
        "revision": int(revision),
        "createdAt": now_str,
    }


def _compute_notes_version(cursor, user_id: str, is_guest: bool) -> str:
    if is_guest:
        cursor.execute(
            "SELECT id, folder_id, title, content, code_pages, is_public, revision, updated_at FROM notes WHERE is_public = 1 ORDER BY id ASC"
        )
        note_rows = cursor.fetchall()
        folder_rows = []
        share_rows = []
    else:
        cursor.execute(
            """
            SELECT id, folder_id, title, content, code_pages, is_public, revision, updated_at
            FROM notes
            WHERE user_id = ?
               OR is_public = 1
               OR id IN (SELECT note_id FROM note_shares WHERE user_id = ?)
            ORDER BY id ASC
            """,
            (user_id, user_id),
        )
        note_rows = cursor.fetchall()
        cursor.execute(
            "SELECT id, name FROM note_folders WHERE user_id = ? ORDER BY id ASC",
            (user_id,),
        )
        folder_rows = cursor.fetchall()
        cursor.execute(
            """
            SELECT ns.note_id, ns.user_id, ns.permission, ns.updated_at
            FROM note_shares ns
            WHERE ns.user_id = ?
               OR ns.note_id IN (SELECT id FROM notes WHERE user_id = ?)
            ORDER BY ns.note_id ASC, ns.user_id ASC
            """,
            (user_id, user_id),
        )
        share_rows = cursor.fetchall()

    sig_parts = []
    for r in note_rows:
        sig_parts.append(
            f"N:{r['id']}:{r['folder_id']}:{r['revision']}:{r['title']}:{r['is_public']}:{r['updated_at']}:{r['content']}:{r['code_pages']}"
        )
    for f in folder_rows:
        sig_parts.append(f"F:{f['id']}:{f['name']}")
    for s in share_rows:
        sig_parts.append(f"S:{s['note_id']}:{s['user_id']}:{s['permission']}:{s['updated_at']}")

    raw_sig = "|".join(sig_parts)
    return hashlib.md5(raw_sig.encode("utf-8")).hexdigest()


# ============================================================================
# HTML -> Markdown 转换器（供单篇带图导出 ZIP 使用，零额外依赖）
# ============================================================================
class _RichHtmlToMarkdownParser(HTMLParser):
    def __init__(self, image_collector):
        super().__init__(convert_charrefs=True)
        self.image_collector = image_collector
        self.out: List[str] = []
        self.list_stack: List[Dict[str, Any]] = []
        self.link_stack: List[str] = []
        self.in_blockquote = False
        self.in_table = False
        self.table_rows: List[List[str]] = []
        self.current_row: Optional[List[str]] = None
        self.cell_buf: Optional[List[str]] = None

    def _emit(self, text: str) -> None:
        if self.cell_buf is not None:
            self.cell_buf.append(text)
        else:
            self.out.append(text)

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        attr = {k.lower(): (v or "") for k, v in attrs}
        data_type = attr.get("data-type", "")

        if t == "div" and data_type == "collapsible-code-block":
            lang = attr.get("data-language") or "python"
            code = attr.get("data-code") or ""
            self._emit(f"\n```{lang}\n{code}\n```\n\n")
            return

        if t == "div" and data_type == "collapsible-image-block":
            src = attr.get("data-src") or ""
            title = attr.get("data-title") or "image.png"
            mapped = self.image_collector(src, title)
            self._emit(f"\n![{title}]({mapped})\n\n")
            return

        if t == "img":
            src = attr.get("src") or ""
            title = attr.get("alt") or "image.png"
            if src:
                mapped = self.image_collector(src, title)
                self._emit(f"![{title}]({mapped})")
            return

        if t == "table":
            self.in_table = True
            self.table_rows = []
            return
        if t == "tr" and self.in_table:
            self.current_row = []
            return
        if t in ("td", "th") and self.in_table:
            self.cell_buf = []
            return

        if t == "h1":
            self._emit("\n# ")
        elif t == "h2":
            self._emit("\n## ")
        elif t == "h3":
            self._emit("\n### ")
        elif t == "hr":
            self._emit("\n---\n\n")
        elif t == "br":
            self._emit("\n")
        elif t == "blockquote":
            self.in_blockquote = True
            self._emit("\n> ")
        elif t == "ul":
            kind = "task" if data_type == "tasklist" else "ul"
            self.list_stack.append({"kind": kind, "index": 0})
        elif t == "ol":
            self.list_stack.append({"kind": "ol", "index": 0})
        elif t == "li":
            depth = max(0, len(self.list_stack) - 1)
            indent = "  " * depth
            top = self.list_stack[-1] if self.list_stack else {"kind": "ul", "index": 0}
            if top["kind"] == "task" or data_type == "taskitem":
                checked = attr.get("data-checked") == "true"
                prio = attr.get("data-priority") or "normal"
                prio_tag = PRIORITY_MD_TAG.get(prio, "")
                self._emit(f"\n{indent}- [{'x' if checked else ' '}] {prio_tag}")
            elif top["kind"] == "ol":
                top["index"] += 1
                self._emit(f"\n{indent}{top['index']}. ")
            else:
                self._emit(f"\n{indent}- ")
        elif t in ("strong", "b"):
            self._emit("**")
        elif t in ("em", "i"):
            self._emit("*")
        elif t in ("s", "del", "strike"):
            self._emit("~~")
        elif t == "code":
            self._emit("`")
        elif t == "u":
            self._emit("<u>")
        elif t == "a":
            self.link_stack.append(attr.get("href") or "")
            self._emit("[")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("td", "th") and self.in_table and self.cell_buf is not None:
            cell_text = "".join(self.cell_buf).replace("\n", " ").replace("|", "\\|").strip()
            if self.current_row is not None:
                self.current_row.append(cell_text)
            self.cell_buf = None
            return
        if t == "tr" and self.in_table and self.current_row is not None:
            if self.current_row:
                self.table_rows.append(self.current_row)
            self.current_row = None
            return
        if t == "table" and self.in_table:
            self.in_table = False
            if self.table_rows:
                col_cnt = max(len(r) for r in self.table_rows)
                lines = []
                for idx, r in enumerate(self.table_rows):
                    padded = r + [""] * (col_cnt - len(r))
                    lines.append("| " + " | ".join(padded) + " |")
                    if idx == 0:
                        lines.append("| " + " | ".join(["---"] * col_cnt) + " |")
                self._emit("\n" + "\n".join(lines) + "\n\n")
            self.table_rows = []
            return

        if t in ("h1", "h2", "h3"):
            self._emit("\n\n")
        elif t == "p":
            if not self.list_stack and self.cell_buf is None:
                self._emit("\n\n")
        elif t == "blockquote":
            self.in_blockquote = False
            self._emit("\n\n")
        elif t in ("ul", "ol"):
            if self.list_stack:
                self.list_stack.pop()
            if not self.list_stack:
                self._emit("\n\n")
        elif t in ("strong", "b"):
            self._emit("**")
        elif t in ("em", "i"):
            self._emit("*")
        elif t in ("s", "del", "strike"):
            self._emit("~~")
        elif t == "code":
            self._emit("`")
        elif t == "u":
            self._emit("</u>")
        elif t == "a":
            href = self.link_stack.pop() if self.link_stack else ""
            self._emit(f"]({href})" if href else "]")

    def handle_data(self, data: str) -> None:
        if not data:
            return
        if self.in_blockquote and "\n" in data:
            data = data.replace("\n", "\n> ")
        self._emit(data)

    def get_markdown(self) -> str:
        raw = "".join(self.out)
        raw = re.sub(r"\n{3,}", "\n\n", raw)
        return raw.strip()


def _sanitize_filename(name: str, fallback: str = "note") -> str:
    cleaned = re.sub(r'[\\/:*?"<>|]+', "_", (name or "").strip()).strip(". ")
    return cleaned or fallback


# 0. 跨端实时同步版本探针
@router.get("/version")
def get_notes_version(current_user: dict = Depends(get_optional_user)):
    conn = get_db()
    cursor = conn.cursor()
    is_guest = current_user.get("role") == "guest"
    version_hash = _compute_notes_version(cursor, current_user["id"], is_guest)
    conn.close()
    return {"version": version_hash}


# 1. 获取笔记文件夹与笔记列表
@router.get("/all")
def get_all_notes_data(current_user: dict = Depends(get_optional_user)):
    conn = get_db()
    cursor = conn.cursor()
    is_guest = current_user.get("role") == "guest"
    uid = str(current_user["id"])
    is_admin = (not is_guest) and is_any_admin(current_user)

    if is_guest:
        folders = []
        cursor.execute(
            "SELECT id, user_id, folder_id, title, content, code_pages, is_public, author_name, revision, updated_at FROM notes WHERE is_public = 1 ORDER BY updated_at DESC"
        )
    else:
        cursor.execute(
            "SELECT id, name, created_at FROM note_folders WHERE user_id = ? ORDER BY created_at ASC",
            (uid,),
        )
        folders = [dict(r) for r in cursor.fetchall()]

        cursor.execute(
            """
            SELECT id, user_id, folder_id, title, content, code_pages, is_public, author_name, revision, updated_at
            FROM notes
            WHERE user_id = ?
               OR is_public = 1
               OR id IN (SELECT note_id FROM note_shares WHERE user_id = ?)
            ORDER BY updated_at DESC
            """,
            (uid, uid),
        )

    raw_rows = cursor.fetchall()
    note_ids = [r["id"] for r in raw_rows]
    shares_map = {} if is_guest else _load_note_shares_map(cursor, note_ids)

    notes = [_format_note_row(row, uid, is_guest, is_admin, shares_map) for row in raw_rows]

    version_hash = _compute_notes_version(cursor, uid, is_guest)
    conn.close()
    return {"folders": folders, "notes": notes, "version": version_hash}


# 2. 创建笔记文件夹
@router.post("/folder")
def create_note_folder(req: NoteFolderReq, current_user: dict = Depends(get_current_user)):
    folder_id = f"nf_{uuid.uuid4().hex[:10]}"
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(
        "INSERT INTO note_folders (id, user_id, name, created_at) VALUES (?, ?, ?, ?)",
        (folder_id, current_user["id"], req.name.strip(), now_str),
    )
    conn.commit()
    conn.close()
    return {"id": folder_id, "name": req.name.strip(), "created_at": now_str}


# 3. 删除笔记文件夹
@router.delete("/folder/{folder_id}")
def delete_note_folder(folder_id: str, current_user: dict = Depends(get_current_user)):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(
        "DELETE FROM note_shares WHERE note_id IN (SELECT id FROM notes WHERE folder_id = ? AND user_id = ?)",
        (folder_id, current_user["id"]),
    )
    cursor.execute(
        "DELETE FROM note_snapshots WHERE note_id IN (SELECT id FROM notes WHERE folder_id = ? AND user_id = ?)",
        (folder_id, current_user["id"]),
    )
    cursor.execute("DELETE FROM notes WHERE folder_id = ? AND user_id = ?", (folder_id, current_user["id"]))
    cursor.execute("DELETE FROM note_folders WHERE id = ? AND user_id = ?", (folder_id, current_user["id"]))
    conn.commit()
    conn.close()
    return {"message": "笔记文件夹已删除"}


# 4. 保存或更新笔记（支持乐观锁 revision 冲突检测与强制覆盖前自动快照）
@router.post("/save")
def save_note(req: SaveNoteReq, current_user: dict = Depends(get_current_user)):
    final_title = req.title.strip() if req.title and req.title.strip() else _generate_default_note_title()
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    serialized_pages = _ensure_unique_page_ids([p.dict() for p in req.code_pages])
    code_pages_json = json.dumps(serialized_pages, ensure_ascii=False)
    uid = str(current_user["id"])
    is_admin = is_any_admin(current_user)

    conn = get_db()
    cursor = conn.cursor()

    if req.id:
        cursor.execute(
            "SELECT id, user_id, folder_id, title, content, code_pages, is_public, author_name, revision, updated_at FROM notes WHERE id = ?",
            (req.id,),
        )
        existing = cursor.fetchone()
        if existing:
            owner_id = str(existing["user_id"])
            is_owner = (owner_id == uid) or is_admin
            has_edit_share = False
            if not is_owner:
                cursor.execute(
                    "SELECT permission FROM note_shares WHERE note_id = ? AND user_id = ?",
                    (req.id, uid),
                )
                share_row = cursor.fetchone()
                has_edit_share = bool(share_row and str(share_row["permission"]).lower() == "edit")

            if not is_owner and not has_edit_share:
                conn.close()
                raise HTTPException(status_code=403, detail="无权修改他人创建的笔记")

            current_rev = int(existing["revision"] or 1)
            if req.base_revision is not None and int(req.base_revision) != current_rev:
                if not req.force:
                    shares_map = _load_note_shares_map(cursor, [req.id])
                    server_note = _format_note_row(existing, uid, False, is_admin, shares_map)
                    conn.close()
                    raise HTTPException(
                        status_code=409,
                        detail={
                            "code": "NOTE_CONFLICT",
                            "message": f"云端已被另一端更新（云端版本 r{current_rev}，本地基于 r{req.base_revision}），为防止内容丢失已拦截覆盖。",
                            "serverRevision": current_rev,
                            "baseRevision": int(req.base_revision),
                            "serverUpdatedAt": existing["updated_at"],
                            "serverNote": server_note,
                        },
                    )
                else:
                    # 强行覆盖前自动留存云端快照，确保可随时回滚
                    _insert_snapshot(
                        cursor,
                        note_id=req.id,
                        user_id=uid,
                        author_name=current_user["name"],
                        message=f"[自动备份] 冲突覆盖前留存 (r{current_rev})",
                        title=existing["title"] or "",
                        code_pages_json=existing["code_pages"] or "[]",
                        revision=current_rev,
                    )

            next_rev = current_rev + 1
            next_folder_id = req.folder_id if is_owner else existing["folder_id"]
            next_public = (
                int(req.is_public)
                if (is_owner and req.is_public is not None)
                else int(existing["is_public"] or 0)
            )
            cursor.execute(
                """
                UPDATE notes
                SET folder_id = ?, title = ?, content = ?, code_pages = ?, is_public = ?, revision = ?, updated_at = ?
                WHERE id = ?
                """,
                (next_folder_id, final_title, req.content, code_pages_json, next_public, next_rev, now_str, req.id),
            )
            conn.commit()
            shares_map = _load_note_shares_map(cursor, [req.id])
            version_hash = _compute_notes_version(cursor, uid, False)
            conn.close()
            return {
                "id": req.id,
                "folderId": next_folder_id if owner_id == uid else None,
                "title": final_title,
                "content": req.content,
                "codePages": serialized_pages,
                "isPublic": bool(next_public),
                "isOwner": is_owner,
                "canEdit": True,
                "sharePermission": "owner" if is_owner else "edit",
                "shares": shares_map.get(req.id, []) if is_owner else [],
                "authorName": existing["author_name"] or current_user["name"],
                "updatedAt": now_str,
                "revision": next_rev,
                "version": version_hash,
            }

    note_id = f"note_{uuid.uuid4().hex[:10]}"
    next_public = int(bool(req.is_public))
    cursor.execute(
        """
        INSERT INTO notes (id, user_id, folder_id, title, content, code_pages, is_public, author_name, revision, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
        """,
        (note_id, uid, req.folder_id, final_title, req.content, code_pages_json, next_public, current_user["name"], now_str),
    )
    conn.commit()
    version_hash = _compute_notes_version(cursor, uid, False)
    conn.close()

    return {
        "id": note_id,
        "folderId": req.folder_id,
        "title": final_title,
        "content": req.content,
        "codePages": serialized_pages,
        "isPublic": bool(next_public),
        "isOwner": True,
        "canEdit": True,
        "sharePermission": "owner",
        "shares": [],
        "authorName": current_user["name"],
        "updatedAt": now_str,
        "revision": 1,
        "version": version_hash,
    }


# 4b. 拖动笔记至分类文件夹（轻量归属移动）
@router.post("/move-folder")
def move_note_folder(req: MoveNoteFolderReq, current_user: dict = Depends(get_current_user)):
    uid = str(current_user["id"])
    is_admin = is_any_admin(current_user)
    conn = get_db()
    cursor = conn.cursor()
    try:
        row, is_owner, _, _ = _check_note_permission(cursor, req.note_id, current_user)
        if not is_owner:
            raise HTTPException(status_code=403, detail="仅笔记作者或管理员可调整分类文件夹")

        target_folder_id = req.folder_id.strip() if isinstance(req.folder_id, str) and req.folder_id.strip() else None
        if target_folder_id:
            cursor.execute("SELECT id, user_id FROM note_folders WHERE id = ?", (target_folder_id,))
            folder_row = cursor.fetchone()
            if not folder_row:
                raise HTTPException(status_code=404, detail="目标分类文件夹不存在")
            if str(folder_row["user_id"]) != str(row["user_id"]) and not is_admin:
                raise HTTPException(status_code=403, detail="无权移动至他人文件夹")

        next_rev = int(row["revision"] or 1) + 1
        cursor.execute(
            "UPDATE notes SET folder_id = ?, revision = ? WHERE id = ?",
            (target_folder_id, next_rev, req.note_id),
        )
        conn.commit()

        cursor.execute(
            "SELECT id, user_id, folder_id, title, content, code_pages, is_public, author_name, revision, updated_at FROM notes WHERE id = ?",
            (req.note_id,),
        )
        updated_row = cursor.fetchone()
        shares_map = _load_note_shares_map(cursor, [req.note_id])
        version_hash = _compute_notes_version(cursor, uid, False)
        note_obj = _format_note_row(updated_row, uid, False, is_admin, shares_map)
        return {"message": "笔记分类已更新", "note": note_obj, "version": version_hash}
    finally:
        conn.close()


# 4c. 单页签跨笔记原子拖拽迁移
@router.post("/move-page")
def move_note_page(req: MoveNotePageReq, current_user: dict = Depends(get_current_user)):
    if req.source_note_id == req.target_note_id:
        raise HTTPException(status_code=400, detail="源笔记与目标笔记不能相同")

    uid = str(current_user["id"])
    is_admin = is_any_admin(current_user)
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    conn = get_db()
    cursor = conn.cursor()
    try:
        src_row, _, src_can_edit, _ = _check_note_permission(cursor, req.source_note_id, current_user)
        tgt_row, _, tgt_can_edit, _ = _check_note_permission(cursor, req.target_note_id, current_user)

        if not src_can_edit or not tgt_can_edit:
            raise HTTPException(status_code=403, detail="源笔记或目标笔记缺少编辑权限")

        try:
            src_pages = json.loads(src_row["code_pages"] or "[]")
        except Exception:
            src_pages = []
        try:
            tgt_pages = json.loads(tgt_row["code_pages"] or "[]")
        except Exception:
            tgt_pages = []

        src_idx = next((i for i, p in enumerate(src_pages) if str(p.get("id")) == str(req.page_id)), -1)
        if src_idx == -1 and req.page_payload is None:
            raise HTTPException(status_code=404, detail="未在源笔记中找到该页签")

        moved_page = req.page_payload.dict() if req.page_payload is not None else dict(src_pages[src_idx])
        if src_idx != -1:
            src_pages.pop(src_idx)

        # 避免页签 ID 与目标笔记冲突
        tgt_ids = {str(p.get("id")) for p in tgt_pages}
        if not moved_page.get("id") or str(moved_page.get("id")) in tgt_ids:
            moved_page["id"] = f"pg_mv_{uuid.uuid4().hex[:10]}"

        tgt_pages.insert(0, moved_page)

        source_deleted = False
        if len(src_pages) == 0:
            if req.delete_empty_source:
                cursor.execute("DELETE FROM note_shares WHERE note_id = ?", (req.source_note_id,))
                cursor.execute("DELETE FROM note_snapshots WHERE note_id = ?", (req.source_note_id,))
                cursor.execute("DELETE FROM notes WHERE id = ?", (req.source_note_id,))
                source_deleted = True
            else:
                src_pages = [{
                    "id": f"pg_blank_{uuid.uuid4().hex[:8]}",
                    "title": "笔记_1",
                    "pageType": "note",
                    "language": "python",
                    "code": "",
                    "blocks": [],
                    "richContent": "<p></p>",
                }]

        if not source_deleted:
            src_next_rev = int(src_row["revision"] or 1) + 1
            cursor.execute(
                "UPDATE notes SET code_pages = ?, revision = ?, updated_at = ? WHERE id = ?",
                (json.dumps(src_pages, ensure_ascii=False), src_next_rev, now_str, req.source_note_id),
            )

        tgt_next_rev = int(tgt_row["revision"] or 1) + 1
        cursor.execute(
            "UPDATE notes SET code_pages = ?, revision = ?, updated_at = ? WHERE id = ?",
            (json.dumps(tgt_pages, ensure_ascii=False), tgt_next_rev, now_str, req.target_note_id),
        )
        conn.commit()

        query_ids = [req.target_note_id] if source_deleted else [req.source_note_id, req.target_note_id]
        shares_map = _load_note_shares_map(cursor, query_ids)

        source_note_obj = None
        if not source_deleted:
            cursor.execute(
                "SELECT id, user_id, folder_id, title, content, code_pages, is_public, author_name, revision, updated_at FROM notes WHERE id = ?",
                (req.source_note_id,),
            )
            source_note_obj = _format_note_row(cursor.fetchone(), uid, False, is_admin, shares_map)

        cursor.execute(
            "SELECT id, user_id, folder_id, title, content, code_pages, is_public, author_name, revision, updated_at FROM notes WHERE id = ?",
            (req.target_note_id,),
        )
        target_note_obj = _format_note_row(cursor.fetchone(), uid, False, is_admin, shares_map)
        version_hash = _compute_notes_version(cursor, uid, False)

        return {
            "message": "页签已成功迁移",
            "sourceDeleted": source_deleted,
            "sourceNote": source_note_obj,
            "targetNote": target_note_obj,
            "movedPageId": moved_page["id"],
            "version": version_hash,
        }
    finally:
        conn.close()


# 4d. Git 式快照管理（查看 / 提交快照 / 回滚恢复 / 删除）
@router.get("/{note_id}/snapshots")
def list_note_snapshots(note_id: str, current_user: dict = Depends(get_current_user)):
    conn = get_db()
    cursor = conn.cursor()
    try:
        _, _, _, can_read = _check_note_permission(cursor, note_id, current_user)
        if not can_read:
            raise HTTPException(status_code=403, detail="无权查看该笔记历史快照")

        cursor.execute(
            """
            SELECT id, note_id, author_name, message, title, code_pages, revision, created_at
            FROM note_snapshots
            WHERE note_id = ?
            ORDER BY created_at DESC, rowid DESC
            LIMIT 50
            """,
            (note_id,),
        )
        items = []
        for r in cursor.fetchall():
            try:
                pages = json.loads(r["code_pages"] or "[]")
            except Exception:
                pages = []
            items.append({
                "id": r["id"],
                "noteId": r["note_id"],
                "authorName": r["author_name"] or "",
                "message": r["message"] or "手动提交快照",
                "title": r["title"] or "",
                "pageCount": len(pages),
                "revision": int(r["revision"] or 1),
                "createdAt": r["created_at"] or "",
            })
        return {"snapshots": items}
    finally:
        conn.close()


@router.post("/{note_id}/snapshots")
def create_note_snapshot(
    note_id: str,
    req: CreateSnapshotReq,
    current_user: dict = Depends(get_current_user),
):
    conn = get_db()
    cursor = conn.cursor()
    try:
        row, _, can_edit, _ = _check_note_permission(cursor, note_id, current_user)
        if not can_edit:
            raise HTTPException(status_code=403, detail="无权为该笔记创建快照")

        snap_title = req.title.strip() if req.title and req.title.strip() else (row["title"] or "")
        if req.code_pages is not None:
            snap_pages_json = json.dumps([p.dict() for p in req.code_pages], ensure_ascii=False)
        else:
            snap_pages_json = row["code_pages"] or "[]"

        msg = (req.message or "").strip() or f"手动提交快照 ({datetime.now().strftime('%m-%d %H:%M')})"
        snap = _insert_snapshot(
            cursor,
            note_id=note_id,
            user_id=str(current_user["id"]),
            author_name=current_user["name"],
            message=msg,
            title=snap_title,
            code_pages_json=snap_pages_json,
            revision=int(row["revision"] or 1),
        )
        conn.commit()
        return {"message": "快照已提交保存", "snapshot": snap}
    finally:
        conn.close()


@router.post("/{note_id}/snapshots/{snapshot_id}/restore")
def restore_note_snapshot(
    note_id: str,
    snapshot_id: str,
    current_user: dict = Depends(get_current_user),
):
    uid = str(current_user["id"])
    is_admin = is_any_admin(current_user)
    conn = get_db()
    cursor = conn.cursor()
    try:
        row, _, can_edit, _ = _check_note_permission(cursor, note_id, current_user)
        if not can_edit:
            raise HTTPException(status_code=403, detail="无权回滚该笔记")

        cursor.execute(
            "SELECT id, title, code_pages, revision, message, created_at FROM note_snapshots WHERE id = ? AND note_id = ?",
            (snapshot_id, note_id),
        )
        snap = cursor.fetchone()
        if not snap:
            raise HTTPException(status_code=404, detail="目标快照不存在")

        current_rev = int(row["revision"] or 1)
        # 回滚前先自动备份当前状态，避免误操作不可逆
        _insert_snapshot(
            cursor,
            note_id=note_id,
            user_id=uid,
            author_name=current_user["name"],
            message=f"[自动备份] 回滚前自动保存 (r{current_rev})",
            title=row["title"] or "",
            code_pages_json=row["code_pages"] or "[]",
            revision=current_rev,
        )

        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        next_rev = current_rev + 1
        cursor.execute(
            "UPDATE notes SET title = ?, code_pages = ?, revision = ?, updated_at = ? WHERE id = ?",
            (snap["title"], snap["code_pages"], next_rev, now_str, note_id),
        )
        conn.commit()

        cursor.execute(
            "SELECT id, user_id, folder_id, title, content, code_pages, is_public, author_name, revision, updated_at FROM notes WHERE id = ?",
            (note_id,),
        )
        updated_row = cursor.fetchone()
        shares_map = _load_note_shares_map(cursor, [note_id])
        version_hash = _compute_notes_version(cursor, uid, False)
        return {
            "message": "已恢复至选定快照",
            "note": _format_note_row(updated_row, uid, False, is_admin, shares_map),
            "version": version_hash,
        }
    finally:
        conn.close()


@router.delete("/{note_id}/snapshots/{snapshot_id}")
def delete_note_snapshot(
    note_id: str,
    snapshot_id: str,
    current_user: dict = Depends(get_current_user),
):
    conn = get_db()
    cursor = conn.cursor()
    try:
        _, is_owner, _, _ = _check_note_permission(cursor, note_id, current_user)
        if not is_owner:
            raise HTTPException(status_code=403, detail="仅笔记作者或管理员可删除快照")
        cursor.execute("DELETE FROM note_snapshots WHERE id = ? AND note_id = ?", (snapshot_id, note_id))
        conn.commit()
        return {"message": "快照已删除"}
    finally:
        conn.close()


# 5. 快速切换笔记公开/私密状态
@router.post("/toggle-public")
def toggle_note_public(req: TogglePublicReq, current_user: dict = Depends(get_current_user)):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT user_id FROM notes WHERE id = ?", (req.note_id,))
    row = cursor.fetchone()
    if not row:
        conn.close()
        raise HTTPException(status_code=404, detail="笔记不存在")
    if str(row["user_id"]) != str(current_user["id"]) and not is_any_admin(current_user):
        conn.close()
        raise HTTPException(status_code=403, detail="无权修改此笔记的公开状态")

    cursor.execute("UPDATE notes SET is_public = ? WHERE id = ?", (int(req.is_public), req.note_id))
    conn.commit()
    version_hash = _compute_notes_version(cursor, str(current_user["id"]), False)
    conn.close()
    return {"message": "权限已更新", "isPublic": req.is_public, "version": version_hash}


# 5b. 统一更新笔记共享设置
@router.post("/shares")
def update_note_shares(req: UpdateNoteSharesReq, current_user: dict = Depends(get_current_user)):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT user_id, is_public FROM notes WHERE id = ?", (req.note_id,))
    row = cursor.fetchone()
    if not row:
        conn.close()
        raise HTTPException(status_code=404, detail="笔记不存在")

    owner_id = str(row["user_id"])
    uid = str(current_user["id"])
    if owner_id != uid and not is_any_admin(current_user):
        conn.close()
        raise HTTPException(status_code=403, detail="仅笔记作者或管理员可配置共享权限")

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    next_public = int(req.is_public) if req.is_public is not None else int(row["is_public"] or 0)
    cursor.execute("UPDATE notes SET is_public = ? WHERE id = ?", (next_public, req.note_id))

    dedup_shares: Dict[str, str] = {}
    for entry in req.shares:
        target_uid = str(entry.user_id or "").strip()
        if not target_uid or target_uid == owner_id:
            continue
        perm = str(entry.permission or "").strip().lower()
        if perm in ("read", "edit"):
            dedup_shares[target_uid] = perm

    cursor.execute("DELETE FROM note_shares WHERE note_id = ?", (req.note_id,))
    for target_uid, perm in dedup_shares.items():
        cursor.execute(
            "INSERT INTO note_shares (note_id, user_id, permission, updated_at) VALUES (?, ?, ?, ?)",
            (req.note_id, target_uid, perm, now_str),
        )

    conn.commit()
    shares_map = _load_note_shares_map(cursor, [req.note_id])
    version_hash = _compute_notes_version(cursor, uid, False)
    conn.close()
    return {
        "message": "共享权限已更新",
        "isPublic": bool(next_public),
        "shares": shares_map.get(req.note_id, []),
        "version": version_hash,
    }


# 6. 删除单篇笔记（同步清理关联共享与快照）
@router.delete("/item/{note_id}")
def delete_note(note_id: str, current_user: dict = Depends(get_current_user)):
    conn = get_db()
    cursor = conn.cursor()
    if is_any_admin(current_user):
        cursor.execute("DELETE FROM note_shares WHERE note_id = ?", (note_id,))
        cursor.execute("DELETE FROM note_snapshots WHERE note_id = ?", (note_id,))
        cursor.execute("DELETE FROM notes WHERE id = ?", (note_id,))
    else:
        cursor.execute("SELECT user_id FROM notes WHERE id = ?", (note_id,))
        row = cursor.fetchone()
        if row and str(row["user_id"]) == str(current_user["id"]):
            cursor.execute("DELETE FROM note_shares WHERE note_id = ?", (note_id,))
            cursor.execute("DELETE FROM note_snapshots WHERE note_id = ?", (note_id,))
            cursor.execute("DELETE FROM notes WHERE id = ? AND user_id = ?", (note_id, current_user["id"]))
    conn.commit()
    conn.close()
    return {"message": "笔记已删除"}


# 6b. 单篇笔记带图片打包 ZIP 导出（Markdown + ./images/*）
@router.get("/export/{note_id}")
def export_note_with_images(note_id: str, current_user: dict = Depends(get_optional_user)):
    conn = get_db()
    cursor = conn.cursor()
    try:
        row, _, _, can_read = _check_note_permission(cursor, note_id, current_user)
        if not can_read:
            raise HTTPException(status_code=403, detail="无权导出此笔记")
    finally:
        conn.close()

    title = row["title"] or "未命名笔记"
    safe_title = _sanitize_filename(title, "note")
    try:
        pages = json.loads(row["code_pages"] or "[]")
    except Exception:
        pages = []

    # 收集并映射笔记内嵌图片（自动去重并指向本地相对路径 ./images/xxx）
    img_map: Dict[str, Tuple[str, Path]] = {}  # orig_filename -> (zip_rel_path, disk_path)

    def collect_image(src: str, img_title: str = "image.png") -> str:
        m = re.search(r"/api/notes/image/([a-zA-Z0-9_.-]+)", src or "")
        if not m:
            return src
        orig_fname = Path(m.group(1)).name
        disk_path = NOTE_IMAGES_DIR / orig_fname
        if not disk_path.exists() or not disk_path.is_file():
            return src
        if orig_fname not in img_map:
            idx = len(img_map) + 1
            ext = disk_path.suffix.lower() or ".png"
            clean_stem = _sanitize_filename(Path(img_title).stem if img_title else "image", "image")[:40]
            arc_rel = f"images/{idx:02d}_{clean_stem}{ext}"
            img_map[orig_fname] = (arc_rel, disk_path)
        return f"./{img_map[orig_fname][0]}"

    md_sections: List[str] = [f"# {title}\n"]

    if not pages and (row["content"] or "").strip():
        md_sections.append((row["content"] or "").strip() + "\n")

    for idx, page in enumerate(pages, 1):
        p_type = page.get("pageType") or "code"
        p_title = page.get("title") or f"页面_{idx}"
        md_sections.append(f"## 第 {idx} 页: {p_title} ({'笔记页' if p_type == 'note' else '代码页'})\n")

        if p_type == "code":
            lang = page.get("language") or "python"
            code = page.get("code") or ""
            md_sections.append(f"```{lang}\n{code}\n```\n")
        else:
            rich_html = page.get("richContent")
            if isinstance(rich_html, str) and rich_html.strip():
                parser = _RichHtmlToMarkdownParser(collect_image)
                parser.feed(rich_html)
                parser.close()
                md_sections.append(parser.get_markdown() + "\n")
            else:
                blocks = page.get("blocks") or []
                blk_lines: List[str] = []
                for blk in blocks:
                    b_type = blk.get("type")
                    if b_type == "code":
                        b_lang = blk.get("language") or "python"
                        blk_lines.append(f"```{b_lang}\n{blk.get('content') or ''}\n```")
                    elif b_type == "image" and blk.get("imageUrl"):
                        mapped = collect_image(blk.get("imageUrl") or "", blk.get("title") or "image.png")
                        blk_lines.append(f"![{blk.get('title') or 'image.png'}]({mapped})")
                    else:
                        if blk.get("content"):
                            blk_lines.append(str(blk.get("content")))
                md_sections.append("\n\n".join(blk_lines) + "\n")

    final_md = "\n".join(md_sections).strip() + "\n"

    tmp_fd, tmp_zip_path = tempfile.mkstemp(prefix="note_export_", suffix=".zip")
    os.close(tmp_fd)

    try:
        with zipfile.ZipFile(tmp_zip_path, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as zf:
            zf.writestr(f"{safe_title}.md", final_md.encode("utf-8"))
            for arc_rel, disk_path in img_map.values():
                zf.write(str(disk_path), arcname=arc_rel)
    except Exception:
        _cleanup_temp_file(tmp_zip_path)
        raise

    return FileResponse(
        path=tmp_zip_path,
        filename=f"{safe_title}.zip",
        media_type="application/zip",
        background=BackgroundTask(_cleanup_temp_file, tmp_zip_path),
    )


# 7. 上传笔记内嵌图片
@router.post("/upload-image")
async def upload_note_image(
    file: UploadFile = File(...),
    current_user: dict = Depends(get_current_user),
):
    ext = Path(file.filename or "image.png").suffix.lower()
    if ext not in [".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg"]:
        ext = ".png"
    filename = f"nimg_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:8]}{ext}"
    save_path = NOTE_IMAGES_DIR / filename

    content = await file.read()
    with open(save_path, "wb") as f:
        f.write(content)

    return {"url": f"/api/notes/image/{filename}", "filename": filename}


# 8. 获取笔记内嵌图片
@router.get("/image/{filename}")
def get_note_image(filename: str):
    safe_name = Path(filename).name
    img_path = NOTE_IMAGES_DIR / safe_name
    if not img_path.exists() or not img_path.is_file():
        raise HTTPException(status_code=404, detail="图片不存在")
    return FileResponse(path=img_path)
