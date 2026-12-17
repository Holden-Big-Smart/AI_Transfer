# -*- coding: utf-8 -*-
"""可扩展官方参考知识库引擎（APAStudio_2026.1.0 手册 + 210 模块 ubpa SDK + Markdown 文档，Python 3.8 兼容）。"""

import gzip
import io
import json
from pathlib import Path
import re
import sqlite3
from typing import Any, Dict, List, Optional, Tuple
import uuid
import xml.etree.ElementTree as ET
import zipfile

_REF_SEEDS_DIR = Path(__file__).resolve().parent / "assets" / "ref_seeds"
_TOKEN_RE = re.compile(r"[A-Za-z0-9_.]{2,}|[\u4e00-\u9fff]{2,}")


def _extract_search_tokens(text: str) -> List[str]:
    low = (text or "").lower()
    raw = _TOKEN_RE.findall(low)
    out: List[str] = []
    seen: set = set()
    for tok in raw:
        if tok not in seen:
            seen.add(tok)
            out.append(tok)
        # 对较长中文短语追加 2-gram，提高中文检索召回率
        if re.fullmatch(r"[\u4e00-\u9fff]{4,}", tok):
            for i in range(0, min(len(tok) - 1, 10)):
                bg = tok[i : i + 2]
                if bg not in seen:
                    seen.add(bg)
                    out.append(bg)
    return out[:60]


def _make_keywords_str(title: str, section_path: str, extra: str = "") -> str:
    tokens = _extract_search_tokens(f"{section_path} {title} {extra}")
    return " ".join(tokens[:40])


def parse_docx_to_ref_chunks(
    docx_bytes: bytes,
    source_name: str = "APAStudio_Manual.docx",
    max_chunk_chars: int = 1000,
) -> List[Dict[str, Any]]:
    """流式解析原生 Word .docx（跳过内嵌图片），按标题层级切分为适合 RAG 注入的语义块。"""
    if not docx_bytes:
        return []
    with zipfile.ZipFile(io.BytesIO(docx_bytes), "r") as zf:
        if "word/document.xml" not in zf.namelist():
            raise ValueError("无效 .docx 文件：缺少 word/document.xml")
        xml_bytes = zf.read("word/document.xml")

    root = ET.fromstring(xml_bytes)
    ns_uri = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    ns = {"w": ns_uri}
    style_attr = f"{{{ns_uri}}}val"

    chunks: List[Dict[str, Any]] = []
    h_stack: List[Tuple[int, str]] = []
    buf_lines: List[str] = []
    buf_chars = 0
    cur_title = source_name

    def _flush() -> None:
        nonlocal buf_lines, buf_chars
        text = "\n".join(buf_lines).strip()
        buf_lines = []
        buf_chars = 0
        if len(text) < 25:
            return
        sec_path = " > ".join(t for _, t in h_stack) if h_stack else source_name
        chunks.append(
            {
                "section_path": sec_path[:200],
                "title": (cur_title or source_name)[:120],
                "content": text[:1600],
                "keywords": _make_keywords_str(cur_title, sec_path, text[:300]),
                "token_est": max(1, len(text) // 2),
            }
        )

    for el in root.findall(".//w:p", ns):
        txt = "".join(t.text or "" for t in el.findall(".//w:t", ns)).strip()
        if not txt:
            continue
        style_el = el.find("./w:pPr/w:pStyle", ns)
        style_val = style_el.attrib.get(style_attr, "") if style_el is not None else ""

        heading_level = 0
        if style_val in ("1", "2", "3", "4"):
            heading_level = int(style_val)
        else:
            hm = re.search(r"(?:heading|标题)\s*(\d)", style_val, re.IGNORECASE)
            if hm:
                heading_level = int(hm.group(1))

        if heading_level > 0 and len(txt) <= 80:
            if buf_lines:
                _flush()
            while h_stack and h_stack[-1][0] >= heading_level:
                h_stack.pop()
            h_stack.append((heading_level, txt))
            cur_title = txt
            continue

        buf_lines.append(txt)
        buf_chars += len(txt) + 1
        if buf_chars >= max_chunk_chars:
            _flush()

    if buf_lines:
        _flush()
    return chunks


def parse_ubpa_catalog_to_ref_chunks(
    catalog_obj: Dict[str, Any],
    source_name: str = "ubpa_sdk_catalog",
    funcs_per_chunk: int = 24,
) -> List[Dict[str, Any]]:
    """将从艺赛旗设计器导出的 200+ 模块 ubpa_sdk_catalog.json 切片为函数签名/docstring 索引块。"""
    _ = source_name
    mods = catalog_obj.get("modules") if isinstance(catalog_obj, dict) else None
    if not isinstance(mods, list):
        raise ValueError("ubpa_sdk_catalog JSON 格式无效：缺少 modules 数组")

    chunks: List[Dict[str, Any]] = []
    for mod in mods:
        if not isinstance(mod, dict):
            continue
        mod_name = str(mod.get("module") or "").strip()
        if not mod_name:
            continue
        mod_doc = str(mod.get("doc") or "").strip()[:240]
        funcs = [f for f in (mod.get("functions") or []) if isinstance(f, dict)]
        classes = [c for c in (mod.get("classes") or []) if isinstance(c, dict)]

        if not funcs and not classes and not mod_doc:
            continue

        cls_lines: List[str] = []
        for cls in classes[:20]:
            cname = str(cls.get("name") or "")
            cdoc = str(cls.get("doc") or "").strip().splitlines()[0][:120] if cls.get("doc") else ""
            methods = [str(m.get("name") or "") for m in (cls.get("methods") or [])[:15] if isinstance(m, dict)]
            cls_lines.append(
                f"class {cname}: {cdoc} | methods: {', '.join(methods)}"
            )

        if not funcs:
            body_parts = [f"模块 `{mod_name}`"]
            if mod_doc:
                body_parts.append(f"概述: {mod_doc}")
            if cls_lines:
                body_parts.extend(cls_lines)
            content = "\n".join(body_parts)[:1600]
            chunks.append(
                {
                    "section_path": f"ubpa_sdk > {mod_name}",
                    "title": f"{mod_name} SDK 参考",
                    "content": content,
                    "keywords": _make_keywords_str(mod_name, mod_name, " ".join(c.get("name", "") for c in classes)),
                    "token_est": max(1, len(content) // 2),
                }
            )
            continue

        for start in range(0, len(funcs), max(1, funcs_per_chunk)):
            batch = funcs[start : start + funcs_per_chunk]
            part_no = (start // funcs_per_chunk) + 1
            total_parts = ((len(funcs) - 1) // funcs_per_chunk) + 1
            suffix = f" ({part_no}/{total_parts})" if total_parts > 1 else ""
            lines: List[str] = [f"模块 `{mod_name}`{suffix}"]
            if start == 0 and mod_doc:
                lines.append(f"概述: {mod_doc}")
            if start == 0 and cls_lines:
                lines.extend(cls_lines[:8])
            fn_names: List[str] = []
            for fn in batch:
                fname = str(fn.get("name") or "").strip()
                sig = str(fn.get("signature") or "(...)").strip()
                fdoc = str(fn.get("doc") or "").strip().replace("\r", " ").replace("\n", " ")[:140]
                if not fname:
                    continue
                fn_names.append(fname)
                lines.append(f"- `{fname}{sig}`" + (f" : {fdoc}" if fdoc else ""))
            content = "\n".join(lines)[:1600]
            chunks.append(
                {
                    "section_path": f"ubpa_sdk > {mod_name}",
                    "title": f"{mod_name}{suffix}",
                    "content": content,
                    "keywords": _make_keywords_str(mod_name, "ubpa_sdk", " ".join(fn_names)),
                    "token_est": max(1, len(content) // 2),
                }
            )
    return chunks


def parse_markdown_to_ref_chunks(
    md_text: str,
    source_name: str = "reference.md",
    max_chunk_chars: int = 1000,
) -> List[Dict[str, Any]]:
    """解析 Markdown / 纯文本参考文档为结构化索引切片。"""
    chunks: List[Dict[str, Any]] = []
    h_stack: List[Tuple[int, str]] = []
    buf: List[str] = []
    buf_len = 0
    cur_title = source_name

    def _flush() -> None:
        nonlocal buf, buf_len
        txt = "\n".join(buf).strip()
        buf = []
        buf_len = 0
        if len(txt) < 20:
            return
        sec_path = " > ".join(t for _, t in h_stack) if h_stack else source_name
        chunks.append(
            {
                "section_path": sec_path[:200],
                "title": (cur_title or source_name)[:120],
                "content": txt[:1600],
                "keywords": _make_keywords_str(cur_title, sec_path, txt[:300]),
                "token_est": max(1, len(txt) // 2),
            }
        )

    for raw_ln in (md_text or "").replace("\r\n", "\n").splitlines():
        hm = re.match(r"^(#{1,4})\s+(.+)$", raw_ln.strip())
        if hm:
            if buf:
                _flush()
            lvl = len(hm.group(1))
            htxt = hm.group(2).strip()
            while h_stack and h_stack[-1][0] >= lvl:
                h_stack.pop()
            h_stack.append((lvl, htxt))
            cur_title = htxt
            continue
        buf.append(raw_ln)
        buf_len += len(raw_ln) + 1
        if buf_len >= max_chunk_chars:
            _flush()
    if buf:
        _flush()
    return chunks


def upsert_ref_doc(
    conn: sqlite3.Connection,
    source_key: str,
    title: str,
    doc_type: str,
    version: str,
    chunks: List[Dict[str, Any]],
    updated_by: str = "",
) -> Dict[str, Any]:
    """按 source_key 幂等新增或覆盖更新官方参考文档及其切片索引。"""
    clean_key = re.sub(r"[^A-Za-z0-9_.\-]+", "_", (source_key or "").strip()) or f"ref_{uuid.uuid4().hex[:8]}"
    clean_type = (doc_type or "docx_manual").strip()[:32]
    cur = conn.cursor()

    existing = cur.execute("SELECT id FROM rpa_ref_docs WHERE source_key = ?", (clean_key,)).fetchone()
    doc_id = str(existing["id"]) if existing else f"rpa_refdoc_{uuid.uuid4().hex[:10]}"
    total_chars = sum(len(str(c.get("content") or "")) for c in chunks)

    if existing:
        cur.execute(
            """
            UPDATE rpa_ref_docs
            SET title = ?, doc_type = ?, version = ?, chunk_count = ?, total_chars = ?,
                updated_by = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (title[:120], clean_type, version[:32], len(chunks), total_chars, updated_by[:64], doc_id),
        )
        cur.execute("DELETE FROM rpa_ref_chunks WHERE doc_id = ?", (doc_id,))
    else:
        cur.execute(
            """
            INSERT INTO rpa_ref_docs (
                id, source_key, title, doc_type, version, chunk_count, total_chars, updated_by
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (doc_id, clean_key, title[:120], clean_type, version[:32], len(chunks), total_chars, updated_by[:64]),
        )

    rows_to_insert: List[Tuple[Any, ...]] = []
    for idx, ch in enumerate(chunks):
        c_txt = str(ch.get("content") or "")
        rows_to_insert.append(
            (
                f"rpa_rch_{uuid.uuid4().hex[:12]}",
                doc_id,
                clean_key,
                clean_type,
                str(ch.get("section_path") or "")[:200],
                str(ch.get("title") or "")[:120],
                c_txt[:1600],
                str(ch.get("keywords") or "")[:400],
                int(ch.get("token_est") or max(1, len(c_txt) // 2)),
                idx,
            )
        )
    if rows_to_insert:
        cur.executemany(
            """
            INSERT INTO rpa_ref_chunks (
                id, doc_id, source_key, doc_type, section_path, title, content, keywords, token_est, sort_order
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows_to_insert,
        )
    conn.commit()
    return {
        "id": doc_id,
        "source_key": clean_key,
        "title": title[:120],
        "doc_type": clean_type,
        "version": version[:32],
        "chunk_count": len(chunks),
        "total_chars": total_chars,
    }


def list_ref_docs(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT id, source_key, title, doc_type, version, chunk_count, total_chars, updated_by, created_at, updated_at
        FROM rpa_ref_docs
        ORDER BY updated_at DESC, created_at DESC
        """
    ).fetchall()
    return [
        {
            "id": r["id"],
            "source_key": r["source_key"],
            "title": r["title"],
            "doc_type": r["doc_type"],
            "version": r["version"],
            "chunk_count": int(r["chunk_count"] or 0),
            "total_chars": int(r["total_chars"] or 0),
            "updated_by": r["updated_by"],
            "created_at": r["created_at"],
            "updated_at": r["updated_at"],
        }
        for r in rows
    ]


def delete_ref_doc(conn: sqlite3.Connection, doc_id: str) -> bool:
    cur = conn.cursor()
    cur.execute("DELETE FROM rpa_ref_chunks WHERE doc_id = ?", (doc_id,))
    cur.execute("DELETE FROM rpa_ref_docs WHERE id = ?", (doc_id,))
    conn.commit()
    return cur.rowcount > 0


def seed_builtin_ref_docs(conn: sqlite3.Connection) -> int:
    """从 assets/ref_seeds/*.json.gz 幂等预置内置官方手册与 ubpa SDK 种子。"""
    if not _REF_SEEDS_DIR.is_dir():
        return 0
    existing_keys = {
        str(r["source_key"])
        for r in conn.execute("SELECT source_key FROM rpa_ref_docs").fetchall()
    }
    seeded = 0
    for gz_path in sorted(_REF_SEEDS_DIR.glob("*.json.gz")):
        try:
            with gzip.open(str(gz_path), "rt", encoding="utf-8") as gf:
                obj = json.load(gf)
            skey = str(obj.get("source_key") or gz_path.stem.split(".")[0]).strip()
            if skey in existing_keys:
                continue
            chunks = obj.get("chunks") or []
            if not isinstance(chunks, list) or not chunks:
                continue
            upsert_ref_doc(
                conn=conn,
                source_key=skey,
                title=str(obj.get("title") or skey),
                doc_type=str(obj.get("doc_type") or "docx_manual"),
                version=str(obj.get("version") or "1.0"),
                chunks=chunks,
                updated_by="builtin_seed",
            )
            seeded += 1
        except Exception:
            continue
    return seeded


def search_ref_chunks(
    conn: sqlite3.Connection,
    query: str,
    doc_type_filter: str = "",
    top_k: int = 5,
) -> List[Dict[str, Any]]:
    """按标题/路径/函数关键字/正文加权打分检索官方参考切片。"""
    q_tokens = _extract_search_tokens(query)
    if not q_tokens:
        return []

    sql = "SELECT id, doc_id, source_key, doc_type, section_path, title, content, keywords FROM rpa_ref_chunks"
    params: Tuple[Any, ...] = ()
    if doc_type_filter and doc_type_filter.strip():
        sql += " WHERE doc_type = ?"
        params = (doc_type_filter.strip(),)

    rows = conn.execute(sql, params).fetchall()
    scored: List[Tuple[float, Dict[str, Any]]] = []
    for r in rows:
        title_l = str(r["title"] or "").lower()
        sec_l = str(r["section_path"] or "").lower()
        kw_l = str(r["keywords"] or "").lower()
        body_l = str(r["content"] or "").lower()
        score = 0.0
        for tok in q_tokens:
            if tok in title_l:
                score += 6.0
            if tok in sec_l:
                score += 4.5
            if tok in kw_l:
                score += 3.5
            if tok in body_l:
                score += 1.5
        if score > 0.0:
            # 略微倾向精确命中 SDK 函数与平台操作块
            if str(r["doc_type"] or "") == "ubpa_sdk" and any("ubpa." in t or "_" in t for t in q_tokens):
                score += 2.0
            scored.append(
                (
                    score,
                    {
                        "id": r["id"],
                        "source_key": r["source_key"],
                        "doc_type": r["doc_type"],
                        "section_path": r["section_path"],
                        "title": r["title"],
                        "content": r["content"],
                        "_score": round(score, 2),
                    },
                )
            )
    scored.sort(key=lambda x: x[0], reverse=True)
    return [item for _, item in scored[: max(1, min(20, int(top_k or 5)))]]


def format_ref_rag_context(hits: List[Dict[str, Any]], max_chars: int = 2200) -> str:
    """将命中的官方手册/ubpa SDK 切片排版为紧凑上下文。"""
    if not hits:
        return ""
    lines: List[str] = ["【官方平台参考手册 & ubpa SDK 检索命中（按需参考）】"]
    cur_len = len(lines[0])
    for h in hits:
        head = f"\n### [{h.get('doc_type')}] {h.get('section_path') or h.get('title')}"
        body = str(h.get("content") or "").strip()
        if len(body) > 550:
            body = body[:550] + "..."
        block = f"{head}\n{body}"
        if cur_len + len(block) > max_chars:
            break
        lines.append(block)
        cur_len += len(block)
    return "\n".join(lines) if len(lines) > 1 else ""
