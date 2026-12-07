# -*- coding: utf-8 -*-
"""RPA 对话附件解析器：纯 Python 3.8 标准库解析 .docx / .xlsx / 文本，并对图片/PDF 透传至 agy 沙盒。"""

import base64
import io
import os
import re
from typing import Any, Dict, List
import xml.etree.ElementTree as ET
import zipfile

MAX_ATTACHMENTS = 5
MAX_SINGLE_FILE_BYTES = 8 * 1024 * 1024
MAX_TOTAL_BYTES = 12 * 1024 * 1024
MAX_INLINE_TEXT_CHARS = 20000

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
TEXT_EXTS = {
    ".txt",
    ".md",
    ".py",
    ".json",
    ".ini",
    ".cfg",
    ".csv",
    ".log",
    ".yaml",
    ".yml",
    ".xml",
    ".html",
    ".sql",
}

_ILLEGAL_FNAME_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def sanitize_attachment_filename(name: str, fallback_index: int = 1) -> str:
    """清理文件名防止路径穿越或非法字符，保留中文与扩展名。"""
    base = os.path.basename((name or "").strip().replace("\\", "/"))
    cleaned = _ILLEGAL_FNAME_RE.sub("_", base).strip(". ")
    if not cleaned:
        return f"attachment_{fallback_index}.bin"
    return cleaned[:120]


def decode_text_bytes(raw_bytes: bytes) -> str:
    """按常见中文编码顺序解码纯文本字节流。"""
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw_bytes.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw_bytes.decode("utf-8", errors="replace")


def extract_docx_text(raw_bytes: bytes) -> str:
    """纯标准库解析 .docx（提取段落与表格文本，保持阅读顺序）。"""
    try:
        with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
            if "word/document.xml" not in zf.namelist():
                return ""
            xml_data = zf.read("word/document.xml")
    except Exception:
        return ""

    try:
        root = ET.fromstring(xml_data)
    except Exception:
        return ""

    ns_w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    body = root.find(f"{ns_w}body")
    if body is None:
        return ""

    lines: List[str] = []

    def _collect_para_text(p_elem: ET.Element) -> str:
        chunks: List[str] = []
        for elem in p_elem.iter():
            if elem.tag == f"{ns_w}t" and elem.text:
                chunks.append(elem.text)
            elif elem.tag == f"{ns_w}tab":
                chunks.append("\t")
            elif elem.tag == f"{ns_w}br":
                chunks.append("\n")
        return "".join(chunks).strip()

    for child in list(body):
        if child.tag == f"{ns_w}p":
            txt = _collect_para_text(child)
            if txt:
                lines.append(txt)
        elif child.tag == f"{ns_w}tbl":
            for tr in child.findall(f"{ns_w}tr"):
                cells: List[str] = []
                for tc in tr.findall(f"{ns_w}tc"):
                    cell_parts = [_collect_para_text(p) for p in tc.findall(f".//{ns_w}p")]
                    cell_txt = " ".join(c for c in cell_parts if c).strip()
                    cells.append(cell_txt)
                if any(cells):
                    lines.append(" | ".join(cells))

    return "\n".join(lines)


def _col_letters_to_index(ref: str) -> int:
    letters = "".join(ch for ch in ref if ch.isalpha()).upper()
    idx = 0
    for ch in letters:
        idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return max(0, idx - 1)


def extract_xlsx_text(raw_bytes: bytes, max_sheets: int = 10, max_rows_per_sheet: int = 300) -> str:
    """纯标准库解析 .xlsx（提取共享字符串表与前若干个 Sheet 单元格内容）。"""
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw_bytes))
    except Exception:
        return ""

    with zf:
        names = set(zf.namelist())
        shared_strings: List[str] = []
        if "xl/sharedStrings.xml" in names:
            try:
                ss_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
                for si in ss_root:
                    t_chunks = [el.text for el in si.iter() if el.tag.endswith("}t") and el.text]
                    shared_strings.append("".join(t_chunks))
            except Exception:
                shared_strings = []

        sheet_names = sorted(
            n for n in names if n.startswith("xl/worksheets/sheet") and n.endswith(".xml")
        )[:max_sheets]

        sections: List[str] = []
        for s_path in sheet_names:
            try:
                s_root = ET.fromstring(zf.read(s_path))
            except Exception:
                continue
            sheet_title = os.path.basename(s_path)[:-4]
            row_lines: List[str] = [f"### Sheet: {sheet_title}"]
            row_count = 0
            for row_el in s_root.iter():
                if not row_el.tag.endswith("}row"):
                    continue
                if row_count >= max_rows_per_sheet:
                    row_lines.append("... [超出预览行数上限，已截断]")
                    break
                cells_map: Dict[int, str] = {}
                max_col = -1
                for c_el in row_el:
                    if not c_el.tag.endswith("}c"):
                        continue
                    ref = c_el.attrib.get("r", "")
                    col_idx = _col_letters_to_index(ref) if ref else (max_col + 1)
                    max_col = max(max_col, col_idx)
                    ctype = c_el.attrib.get("t", "")

                    val_text = ""
                    if ctype == "inlineStr":
                        val_text = "".join(
                            el.text for el in c_el.iter() if el.tag.endswith("}t") and el.text
                        )
                    else:
                        v_el = None
                        for sub in c_el:
                            if sub.tag.endswith("}v"):
                                v_el = sub
                                break
                        raw_v = (v_el.text or "") if v_el is not None else ""
                        if ctype == "s" and raw_v.isdigit():
                            s_idx = int(raw_v)
                            val_text = shared_strings[s_idx] if 0 <= s_idx < len(shared_strings) else raw_v
                        else:
                            val_text = raw_v
                    cells_map[col_idx] = val_text.replace("\n", " ").strip()

                if max_col >= 0:
                    ordered = [cells_map.get(i, "") for i in range(max_col + 1)]
                    if any(ordered):
                        row_lines.append(" | ".join(ordered))
                        row_count += 1
            if len(row_lines) > 1:
                sections.append("\n".join(row_lines))

        return "\n\n".join(sections)


def process_attachments(raw_attachments: List[Dict[str, Any]]) -> Dict[str, Any]:
    """校验并处理请求附件列表，产出内联文档文本、桥接沙盒文件、降级多模态图片及消息元数据。"""
    if len(raw_attachments) > MAX_ATTACHMENTS:
        raise ValueError(f"单次最多上传 {MAX_ATTACHMENTS} 个附件")

    inline_docs: List[Dict[str, Any]] = []
    bridge_files: List[Dict[str, Any]] = []
    fallback_images: List[Dict[str, Any]] = []
    meta_list: List[Dict[str, Any]] = []
    seen_names: Dict[str, int] = {}
    total_bytes = 0

    for idx, item in enumerate(raw_attachments, start=1):
        raw_name = str(item.get("name") or f"file_{idx}")
        mime_type = str(item.get("mime_type") or "").strip().lower()
        b64_str = str(item.get("content_base64") or "").strip()
        if b64_str.startswith("data:") and "," in b64_str:
            b64_str = b64_str.split(",", 1)[1].strip()

        if not b64_str:
            raise ValueError(f"附件 {raw_name} 内容为空")

        try:
            raw_bytes = base64.b64decode(b64_str)
        except Exception:
            raise ValueError(f"附件 {raw_name} Base64 解码失败")

        file_size = len(raw_bytes)
        if file_size > MAX_SINGLE_FILE_BYTES:
            raise ValueError(f"附件 {raw_name} 超过单文件 8MB 限制")
        total_bytes += file_size
        if total_bytes > MAX_TOTAL_BYTES:
            raise ValueError("所有附件总大小超过 12MB 限制")

        safe_name = sanitize_attachment_filename(raw_name, fallback_index=idx)
        if safe_name in seen_names:
            seen_names[safe_name] += 1
            stem, ext = os.path.splitext(safe_name)
            safe_name = f"{stem}_{seen_names[safe_name]}{ext}"
        else:
            seen_names[safe_name] = 1

        ext = os.path.splitext(safe_name)[1].lower()
        is_image = mime_type.startswith("image/") or ext in IMAGE_EXTS

        extracted_text = ""
        pass_to_bridge = False

        if is_image:
            pass_to_bridge = True
            eff_mime = mime_type if mime_type.startswith("image/") else f"image/{ext.lstrip('.') or 'png'}"
            fallback_images.append(
                {
                    "name": safe_name,
                    "mime_type": eff_mime,
                    "content_base64": base64.b64encode(raw_bytes).decode("ascii"),
                }
            )
        elif ext == ".docx":
            extracted_text = extract_docx_text(raw_bytes)
            if not extracted_text:
                pass_to_bridge = True
        elif ext == ".xlsx":
            extracted_text = extract_xlsx_text(raw_bytes)
            if not extracted_text:
                pass_to_bridge = True
        elif ext in TEXT_EXTS or mime_type.startswith("text/"):
            extracted_text = decode_text_bytes(raw_bytes)
        else:
            # .pdf 或其他复杂文档直接送入 agy 沙盒文件供其工具原生读取
            pass_to_bridge = True

        truncated = False
        if extracted_text:
            if len(extracted_text) > MAX_INLINE_TEXT_CHARS:
                truncated = True
                pass_to_bridge = True
                inline_docs.append(
                    {
                        "name": safe_name,
                        "text": extracted_text[:MAX_INLINE_TEXT_CHARS],
                        "full_text": extracted_text,
                        "truncated": True,
                    }
                )
            else:
                inline_docs.append(
                    {
                        "name": safe_name,
                        "text": extracted_text,
                        "full_text": extracted_text,
                        "truncated": False,
                    }
                )

        if pass_to_bridge:
            if extracted_text and ext in (".docx", ".xlsx"):
                # 超长 Office 文档同时写入可读 .txt 副本到沙盒，方便 agy 直接读取全文
                txt_b64 = base64.b64encode(extracted_text.encode("utf-8")).decode("ascii")
                bridge_files.append(
                    {
                        "name": f"{safe_name}.extracted.txt",
                        "mime_type": "text/plain",
                        "content_base64": txt_b64,
                        "is_image": False,
                    }
                )
            else:
                bridge_files.append(
                    {
                        "name": safe_name,
                        "mime_type": mime_type or "application/octet-stream",
                        "content_base64": base64.b64encode(raw_bytes).decode("ascii"),
                        "is_image": is_image,
                    }
                )

        meta_list.append(
            {
                "name": safe_name,
                "mime_type": mime_type,
                "size": file_size,
                "is_image": is_image,
                "extracted_chars": len(extracted_text),
            }
        )

    return {
        "inline_docs": inline_docs,
        "bridge_files": bridge_files,
        "fallback_images": fallback_images,
        "meta_list": meta_list,
    }
