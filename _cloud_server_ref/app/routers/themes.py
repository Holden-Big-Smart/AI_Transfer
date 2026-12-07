import json
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.routers.auth import get_current_user


def _resolve_db_path() -> Path:
    base_dir = Path(__file__).resolve().parents[2]
    for candidate in (
        base_dir / "netdisk.db",
        Path("netdisk.db").resolve(),
    ):
        if candidate.exists():
            return candidate
    return base_dir / "netdisk.db"


DB_PATH = _resolve_db_path()
router = APIRouter(prefix="/api/themes", tags=["themes"])

ALLOWED_CSS_VARS = {
    "--bg-base",
    "--bg-surface",
    "--bg-surface-alt",
    "--bg-sidebar",
    "--bg-panel",
    "--bg-input",
    "--bg-hover",
    "--bg-hover-strong",
    "--text-primary",
    "--text-secondary",
    "--text-muted",
    "--text-subtle",
    "--border-main",
    "--border-subtle",
    "--chart-free",
}

ALLOWED_LOGO_ICONS = {"ring", "sparkle", "cube", "shield", "pulse", "hexagon", "layers", "zap", "star", "flame", "compass", "target"}

DEFAULT_BUILTIN_THEMES: List[Dict[str, Any]] = [
    {
        "id": "dark",
        "name": "暗色",
        "description": "默认暗色主题（锁定不可修改）",
        "logo": {"icon": "ring", "bg": "#2563eb", "fg": "#ffffff", "border": "#60a5fa"},
        "colors": {
            "--bg-base": "#1e2128",
            "--bg-surface": "#2a2d35",
            "--bg-surface-alt": "#252830",
            "--bg-sidebar": "#16181d",
            "--bg-panel": "#191b22",
            "--bg-input": "#1a1c23",
            "--bg-hover": "#323640",
            "--bg-hover-strong": "#374151",
            "--text-primary": "#f3f4f6",
            "--text-secondary": "#d1d5db",
            "--text-muted": "#9ca3af",
            "--text-subtle": "#6b7280",
            "--border-main": "#374151",
            "--border-subtle": "#1f2937",
            "--chart-free": "#374151",
        },
        "activeInMenu": True,
        "isBuiltin": True,
        "readonly": True,
    },
    {
        "id": "light",
        "name": "亮色",
        "description": "独立亮色日间风格（可独立调色）",
        "logo": {"icon": "sparkle", "bg": "#1d4ed8", "fg": "#ffffff", "border": "#93c5fd"},
        "colors": {
            "--bg-base": "#f3f4f6",
            "--bg-surface": "#ffffff",
            "--bg-surface-alt": "#ffffff",
            "--bg-sidebar": "#ffffff",
            "--bg-panel": "#f8fafc",
            "--bg-input": "#f9fafb",
            "--bg-hover": "#e5e7eb",
            "--bg-hover-strong": "#d1d5db",
            "--text-primary": "#111827",
            "--text-secondary": "#1f2937",
            "--text-muted": "#4b5563",
            "--text-subtle": "#6b7280",
            "--border-main": "#d1d5db",
            "--border-subtle": "#e5e7eb",
            "--chart-free": "#e5e7eb",
        },
        "activeInMenu": True,
        "isBuiltin": True,
        "readonly": False,
    },
    {
        "id": "eyecare",
        "name": "护眼",
        "description": "独立护眼暖纸风格（可独立调色）",
        "logo": {"icon": "shield", "bg": "#059669", "fg": "#ffffff", "border": "#6ee7b7"},
        "colors": {
            "--bg-base": "#ede7d9",
            "--bg-surface": "#f7f3e8",
            "--bg-surface-alt": "#f5f0e3",
            "--bg-sidebar": "#e6dfd0",
            "--bg-panel": "#efe9dc",
            "--bg-input": "#faf7ef",
            "--bg-hover": "#dfd7c5",
            "--bg-hover-strong": "#d3c9b4",
            "--text-primary": "#2c2820",
            "--text-secondary": "#3f3a30",
            "--text-muted": "#655e50",
            "--text-subtle": "#7e7666",
            "--border-main": "#cfc6b2",
            "--border-subtle": "#dcd4c2",
            "--chart-free": "#dcd4c2",
        },
        "activeInMenu": True,
        "isBuiltin": True,
        "readonly": False,
    },
]

HEX_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")
FUNC_COLOR_RE = re.compile(r"^(?:rgba?|hsla?)\(\s*[^;{}()]+\s*\)$", re.IGNORECASE)
FORBIDDEN_RE = re.compile(r"[;{}()]|url\s*\(|expression\s*\(|javascript:", re.IGNORECASE)


def _get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    return conn


def _init_table() -> None:
    conn = _get_conn()
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS custom_themes (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                logo_json TEXT NOT NULL DEFAULT '{}',
                colors_json TEXT NOT NULL,
                active_in_menu INTEGER NOT NULL DEFAULT 1,
                updated_at TEXT NOT NULL
            )
            """
        )
        cols = {
            r["name"]
            for r in conn.execute("PRAGMA table_info(custom_themes)").fetchall()
        }
        if "logo_json" not in cols:
            conn.execute(
                "ALTER TABLE custom_themes ADD COLUMN logo_json TEXT NOT NULL DEFAULT '{}'"
            )
        if "active_in_menu" not in cols:
            conn.execute(
                "ALTER TABLE custom_themes ADD COLUMN active_in_menu INTEGER NOT NULL DEFAULT 1"
            )
        conn.commit()
    finally:
        conn.close()


_init_table()


def _require_admin(current_user: Dict[str, Any]) -> None:
    if (current_user.get("role") or "").lower() not in ("admin", "sub_admin"):
        raise HTTPException(status_code=403, detail="仅超级管理员可管理全局风格配色")


def _sanitize_color_value(key: str, val: str) -> str:
    v = (val or "").strip()
    if not v or FORBIDDEN_RE.search(v):
        raise HTTPException(status_code=400, detail=f"非法色值配置: {key}")
    if HEX_RE.match(v) or FUNC_COLOR_RE.match(v):
        return v
    raise HTTPException(status_code=400, detail=f"不支持的颜色格式 ({key}): {v}")


def _sanitize_colors(raw_colors: Any, fallback_colors: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    if not isinstance(raw_colors, dict):
        raise HTTPException(status_code=400, detail="colors 必须为键值对象")
    cleaned: Dict[str, str] = dict(fallback_colors or {})
    for k, v in raw_colors.items():
        key = str(k or "").strip()
        if key not in ALLOWED_CSS_VARS:
            continue
        cleaned[key] = _sanitize_color_value(key, str(v or ""))
    if not cleaned:
        raise HTTPException(status_code=400, detail="未包含任何有效的 CSS 颜色变量")
    return cleaned


def _sanitize_logo(raw_logo: Any, fallback_logo: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    base = dict(fallback_logo or {"icon": "ring", "bg": "#2563eb", "fg": "#ffffff", "border": "#60a5fa"})
    if not isinstance(raw_logo, dict):
        return base
    icon_raw = str(raw_logo.get("icon") or base["icon"]).strip().lower()
    if icon_raw in ALLOWED_LOGO_ICONS:
        base["icon"] = icon_raw
    for field in ("bg", "fg", "border"):
        v = str(raw_logo.get(field) or "").strip()
        if v:
            base[field] = _sanitize_color_value(f"logo.{field}", v)
    return base


def _parse_logo_json(raw_json: Optional[str], fallback_logo: Dict[str, str]) -> Dict[str, str]:
    if not raw_json:
        return dict(fallback_logo)
    try:
        parsed = json.loads(raw_json)
        if isinstance(parsed, dict):
            return _sanitize_logo(parsed, fallback_logo)
    except Exception:
        pass
    return dict(fallback_logo)


def _builtin_map() -> Dict[str, Dict[str, Any]]:
    return {item["id"]: item for item in DEFAULT_BUILTIN_THEMES}


class ThemePayload(BaseModel):
    id: Optional[str] = None
    name: str
    description: Optional[str] = ""
    logo: Optional[Dict[str, Any]] = None
    colors: Dict[str, str]
    activeInMenu: Optional[bool] = True


class ThemeActivePayload(BaseModel):
    activeInMenu: bool


@router.get("")
def list_themes(current_user: Dict[str, Any] = Depends(get_current_user)):
    _ = current_user
    builtins = _builtin_map()
    conn = _get_conn()
    try:
        rows = conn.execute(
            "SELECT id, name, description, logo_json, colors_json, active_in_menu, updated_at FROM custom_themes ORDER BY updated_at DESC"
        ).fetchall()
    finally:
        conn.close()

    stored_by_id: Dict[str, Dict[str, Any]] = {}
    custom_items: List[Dict[str, Any]] = []

    for r in rows:
        tid = r["id"]
        try:
            colors = json.loads(r["colors_json"] or "{}")
        except Exception:
            colors = {}
        active_flag = bool(r["active_in_menu"]) if "active_in_menu" in r.keys() and r["active_in_menu"] is not None else True

        if tid in builtins:
            b = builtins[tid]
            if b["id"] == "dark":
                # 暗色主题保持默认，不可修改
                stored_by_id[tid] = {
                    **b,
                    "activeInMenu": active_flag,
                    "updatedAt": r["updated_at"],
                }
            else:
                merged_colors = {**b["colors"], **(colors if isinstance(colors, dict) else {})}
                logo = _parse_logo_json(r["logo_json"] if "logo_json" in r.keys() else "{}", b["logo"])
                stored_by_id[tid] = {
                    **b,
                    "name": r["name"] or b["name"],
                    "description": r["description"] if r["description"] is not None else b["description"],
                    "logo": logo,
                    "colors": merged_colors,
                    "activeInMenu": active_flag,
                    "updatedAt": r["updated_at"],
                }
        else:
            logo = _parse_logo_json(
                r["logo_json"] if "logo_json" in r.keys() else "{}",
                {"icon": "ring", "bg": "#2563eb", "fg": "#ffffff", "border": "#60a5fa"},
            )
            custom_items.append({
                "id": tid,
                "name": r["name"],
                "description": r["description"] or "",
                "logo": logo,
                "colors": colors if isinstance(colors, dict) else {},
                "activeInMenu": active_flag,
                "updatedAt": r["updated_at"],
                "isBuiltin": False,
                "readonly": False,
            })

    ordered_builtins: List[Dict[str, Any]] = []
    for b in DEFAULT_BUILTIN_THEMES:
        ordered_builtins.append(stored_by_id.get(b["id"], {**b, "updatedAt": ""}))

        seen_ids = set()
    final_list: List[Dict[str, Any]] = []
    for item in (ordered_builtins + custom_items):
        tid = str(item.get("id") or "")
        if not tid or tid in seen_ids:
            continue
        seen_ids.add(tid)
        final_list.append(item)
    return {"themes": final_list}


@router.patch("/{theme_id}/active")
def set_theme_active_in_menu(
    theme_id: str,
    payload: ThemeActivePayload,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    _require_admin(current_user)
    builtins = _builtin_map()
    active_int = 1 if payload.activeInMenu else 0
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    conn = _get_conn()
    try:
        if theme_id in builtins:
            b = builtins[theme_id]
            conn.execute(
                """
                INSERT INTO custom_themes (id, name, description, logo_json, colors_json, active_in_menu, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    active_in_menu = excluded.active_in_menu,
                    updated_at = excluded.updated_at
                """,
                (
                    b["id"],
                    b["name"],
                    b["description"],
                    json.dumps(b["logo"], ensure_ascii=False),
                    json.dumps(b["colors"], ensure_ascii=False),
                    active_int,
                    now_str,
                ),
            )
            conn.commit()
        else:
            cur = conn.execute(
                "UPDATE custom_themes SET active_in_menu = ?, updated_at = ? WHERE id = ?",
                (active_int, now_str, theme_id),
            )
            conn.commit()
            if cur.rowcount == 0:
                raise HTTPException(status_code=404, detail="目标主题不存在")
    finally:
        conn.close()

    return {"ok": True, "id": theme_id, "activeInMenu": bool(payload.activeInMenu)}


@router.post("/import")
def import_or_create_theme(
    payload: ThemePayload,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    _require_admin(current_user)
    name = (payload.name or "").strip()[:40]
    if not name:
        raise HTTPException(status_code=400, detail="风格名称不能为空")
    desc = (payload.description or "").strip()[:100]
    logo = _sanitize_logo(payload.logo)
    colors = _sanitize_colors(payload.colors)
    active_in_menu = True if payload.activeInMenu is None else bool(payload.activeInMenu)

    raw_id = (payload.id or "").strip()
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", raw_id).strip("_")[:32]
    if not slug or slug in ("dark", "light", "eyecare"):
        slug = f"theme_{datetime.now().strftime('%Y%m%d%H%M%S')}"
    theme_id = slug if slug.startswith("theme_") else f"theme_{slug}"

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = _get_conn()
    try:
        conn.execute(
            """
            INSERT INTO custom_themes (id, name, description, logo_json, colors_json, active_in_menu, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name = excluded.name,
                description = excluded.description,
                logo_json = excluded.logo_json,
                colors_json = excluded.colors_json,
                active_in_menu = excluded.active_in_menu,
                updated_at = excluded.updated_at
            """,
            (
                theme_id,
                name,
                desc,
                json.dumps(logo, ensure_ascii=False),
                json.dumps(colors, ensure_ascii=False),
                1 if active_in_menu else 0,
                now_str,
            ),
        )
        conn.commit()
    finally:
        conn.close()

    return {
        "ok": True,
        "theme": {
            "id": theme_id,
            "name": name,
            "description": desc,
            "logo": logo,
            "colors": colors,
            "activeInMenu": active_in_menu,
            "updatedAt": now_str,
            "isBuiltin": False,
            "readonly": False,
        },
    }


@router.put("/{theme_id}")
def update_theme(
    theme_id: str,
    payload: ThemePayload,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    _require_admin(current_user)
    if theme_id == "dark":
        raise HTTPException(status_code=400, detail="暗色主题为默认主题，不可修改")

    builtins = _builtin_map()
    name = (payload.name or "").strip()[:40]
    if not name:
        raise HTTPException(status_code=400, detail="风格名称不能为空")
    desc = (payload.description or "").strip()[:100]
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    active_in_menu = True if payload.activeInMenu is None else bool(payload.activeInMenu)

    conn = _get_conn()
    try:
        if theme_id in builtins:
            b = builtins[theme_id]
            logo = _sanitize_logo(payload.logo, b["logo"])
            colors = _sanitize_colors(payload.colors, b["colors"])
            conn.execute(
                """
                INSERT INTO custom_themes (id, name, description, logo_json, colors_json, active_in_menu, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name = excluded.name,
                    description = excluded.description,
                    logo_json = excluded.logo_json,
                    colors_json = excluded.colors_json,
                    active_in_menu = excluded.active_in_menu,
                    updated_at = excluded.updated_at
                """,
                (
                    theme_id,
                    name,
                    desc,
                    json.dumps(logo, ensure_ascii=False),
                    json.dumps(colors, ensure_ascii=False),
                    1 if active_in_menu else 0,
                    now_str,
                ),
            )
            conn.commit()
            is_builtin = True
        else:
            existing = conn.execute(
                "SELECT logo_json, colors_json FROM custom_themes WHERE id = ?",
                (theme_id,),
            ).fetchone()
            if not existing:
                raise HTTPException(status_code=404, detail="目标自定义风格不存在")
            try:
                old_colors = json.loads(existing["colors_json"] or "{}")
            except Exception:
                old_colors = {}
            old_logo = _parse_logo_json(
                existing["logo_json"] if "logo_json" in existing.keys() else "{}",
                {"icon": "ring", "bg": "#2563eb", "fg": "#ffffff", "border": "#60a5fa"},
            )
            logo = _sanitize_logo(payload.logo, old_logo)
            colors = _sanitize_colors(payload.colors, old_colors if isinstance(old_colors, dict) else {})
            conn.execute(
                """
                UPDATE custom_themes
                SET name = ?, description = ?, logo_json = ?, colors_json = ?, active_in_menu = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    name,
                    desc,
                    json.dumps(logo, ensure_ascii=False),
                    json.dumps(colors, ensure_ascii=False),
                    1 if active_in_menu else 0,
                    now_str,
                    theme_id,
                ),
            )
            conn.commit()
            is_builtin = False
    finally:
        conn.close()

    return {
        "ok": True,
        "theme": {
            "id": theme_id,
            "name": name,
            "description": desc,
            "logo": logo,
            "colors": colors,
            "activeInMenu": active_in_menu,
            "updatedAt": now_str,
            "isBuiltin": is_builtin,
            "readonly": False,
        },
    }


@router.delete("/{theme_id}")
def delete_theme(
    theme_id: str,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    _require_admin(current_user)
    if theme_id in ("dark", "light", "eyecare"):
        raise HTTPException(status_code=400, detail="内置主题不可删除")
    conn = _get_conn()
    try:
        cur = conn.execute("DELETE FROM custom_themes WHERE id = ?", (theme_id,))
        conn.commit()
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="目标自定义风格不存在")
    finally:
        conn.close()
    return {"ok": True, "deletedId": theme_id}
