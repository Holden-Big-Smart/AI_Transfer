# -*- coding: utf-8 -*-
"""艺赛旗（i-Search）Python 3.8 官方 SDK、预装依赖白名单与导入检查器（Python 3.8 兼容，纯标准库）。

基于实机 `D:\\Program Files (x86)\\ISRPA\\Python\\Lib\\site-packages` 与 `Lib\\ubpa` 实测提取。
"""

import ast
import sys
from typing import List, Optional, Set

# Python 3.8 标准库顶层模块集合（Python 3.8 无 sys.stdlib_module_names，显式内置）
PY38_STDLIB_MODULES: Set[str] = set(getattr(sys, "builtin_module_names", ())) | {
    "__future__",
    "_thread",
    "abc",
    "aifc",
    "argparse",
    "array",
    "ast",
    "asynchat",
    "asyncio",
    "asyncore",
    "atexit",
    "audioop",
    "base64",
    "bdb",
    "binascii",
    "binhex",
    "bisect",
    "builtins",
    "bz2",
    "calendar",
    "cgi",
    "cgitb",
    "chunk",
    "cmath",
    "cmd",
    "code",
    "codecs",
    "codeop",
    "collections",
    "colorsys",
    "compileall",
    "concurrent",
    "configparser",
    "contextlib",
    "contextvars",
    "copy",
    "copyreg",
    "cProfile",
    "csv",
    "ctypes",
    "curses",
    "dataclasses",
    "datetime",
    "dbm",
    "decimal",
    "difflib",
    "dis",
    "distutils",
    "doctest",
    "dummy_threading",
    "email",
    "encodings",
    "ensurepip",
    "enum",
    "errno",
    "faulthandler",
    "filecmp",
    "fileinput",
    "fnmatch",
    "formatter",
    "fractions",
    "ftplib",
    "functools",
    "gc",
    "getopt",
    "getpass",
    "gettext",
    "glob",
    "gzip",
    "hashlib",
    "heapq",
    "hmac",
    "html",
    "http",
    "imaplib",
    "imghdr",
    "imp",
    "importlib",
    "inspect",
    "io",
    "ipaddress",
    "itertools",
    "json",
    "keyword",
    "lib2to3",
    "linecache",
    "locale",
    "logging",
    "lzma",
    "mailbox",
    "mailcap",
    "marshal",
    "math",
    "mimetypes",
    "mmap",
    "modulefinder",
    "msilib",
    "msvcrt",
    "multiprocessing",
    "netrc",
    "nntplib",
    "numbers",
    "operator",
    "optparse",
    "os",
    "parser",
    "pathlib",
    "pdb",
    "pickle",
    "pickletools",
    "pipes",
    "pkgutil",
    "platform",
    "plistlib",
    "poplib",
    "posix",
    "posixpath",
    "pprint",
    "profile",
    "pstats",
    "pty",
    "py_compile",
    "pyclbr",
    "pydoc",
    "queue",
    "quopri",
    "random",
    "re",
    "reprlib",
    "rlcompleter",
    "runpy",
    "sched",
    "secrets",
    "select",
    "selectors",
    "shelve",
    "shlex",
    "shutil",
    "signal",
    "site",
    "smtpd",
    "smtplib",
    "sndhdr",
    "socket",
    "socketserver",
    "sqlite3",
    "ssl",
    "stat",
    "statistics",
    "string",
    "stringprep",
    "struct",
    "subprocess",
    "sunau",
    "symbol",
    "symtable",
    "sys",
    "sysconfig",
    "tabnanny",
    "tarfile",
    "telnetlib",
    "tempfile",
    "textwrap",
    "threading",
    "time",
    "timeit",
    "tkinter",
    "token",
    "tokenize",
    "trace",
    "traceback",
    "tracemalloc",
    "tty",
    "turtle",
    "types",
    "typing",
    "unicodedata",
    "unittest",
    "urllib",
    "uu",
    "uuid",
    "venv",
    "warnings",
    "wave",
    "weakref",
    "webbrowser",
    "winreg",
    "winsound",
    "wsgiref",
    "xdrlib",
    "xml",
    "xmlrpc",
    "zipapp",
    "zipfile",
    "zipimport",
    "zlib",
}

# ISRPA (2025.2.0.163) 自带 Python 3.8 预装第三方库与官方 SDK 顶层包名白名单
ISRPA_PREINSTALLED_PACKAGES: Set[str] = {
    # 官方 RPA SDK / 资源层
    "ubpa",
    "iresource",
    # Windows COM / UIA / 键鼠自动化
    "comtypes",
    "pyautogui",
    "pynput",
    "pyperclip",
    "pythoncom",
    "pywintypes",
    "pywinauto",
    "uiautomation",
    "win32",
    "win32api",
    "win32clipboard",
    "win32com",
    "win32con",
    "win32event",
    "win32file",
    "win32gui",
    "win32net",
    "win32process",
    "win32security",
    "win32service",
    "win32timezone",
    "win32ui",
    "winerror",
    "winxpgui",
    # Office / PDF / 数据表格
    "docx",
    "et_xmlfile",
    "exchangelib",
    "fitz",
    "lxml",
    "matplotlib",
    "numpy",
    "olefile",
    "openpyxl",
    "pandas",
    "pdfminer",
    "pdfplumber",
    "pptx",
    "reportlab",
    "scipy",
    "xls2xlsx",
    "xlrd",
    "xlsxwriter",
    "xlutils",
    "xlwings",
    "xlwt",
    # 图像 / 视觉 / OCR / 截屏
    "cv2",
    "ddddocr",
    "mss",
    "onnxruntime",
    "PIL",
    "pytesseract",
    "pyzbar",
    "screeninfo",
    # 网络 / Web / 数据库 / 系统运维
    "aiohttp",
    "bs4",
    "certifi",
    "chardet",
    "charset_normalizer",
    "click",
    "colorama",
    "cryptography",
    "cx_Oracle",
    "dateutil",
    "dotenv",
    "fastapi",
    "httpx",
    "idna",
    "jinja2",
    "packaging",
    "paramiko",
    "psutil",
    "pydantic",
    "pygments",
    "pymssql",
    "pyodbc",
    "pytest",
    "pytz",
    "requests",
    "selenium",
    "six",
    "sqlalchemy",
    "starlette",
    "ujson",
    "urllib3",
    "uvicorn",
    "websockets",
    "yaml",
    "zmq",
}

ISRPA_OFFICIAL_SDK_GUIDE: str = (
    "【目标运行环境与 ISRPA 官方 SDK 规范（客户机零安装约束）】\n"
    "1. 目标客户机仅运行艺赛旗自带的 Python 3.8（`ISRPA\\Python\\pythons.exe`），严禁编写 Python 3.9+ 语法（如 `list[str]`、`dict[str, Any]`、`X | Y`、`str.removeprefix`）。\n"
    "2. 严禁 `import` 客户机未预装的库（如 `playwright`、`PySide6`、`PyQt6`、`polars`、`pendulum`、`loguru`、`rich`）。\n"
    "3. 优先使用以下已预装的官方 SDK 与三方包：\n"
    "   - 官方原生封装：`ubpa.iobject`（`Excel`, `Mail`/`Email`, `Browser`, `Window`, `DialogBox`, `Keyboard`, `Mouse`, `Clipboard`, `Image`, `OCR`）、`ubpa.iautomation`、`ubpa.iexcel`、`ubpa.ioutlook`、`ubpa.ilock_screen`、`iresource`。\n"
    "   - Office/邮件/文档：`win32com.client`（Outlook/Excel/Access COM）、`openpyxl`、`pandas`、`xlrd`、`xlwings`、`docx`、`pdfplumber`、`fitz`（PyMuPDF）。\n"
    "   - 桌面 UI/截图/图像：`uiautomation`、`pywinauto`、`pyautogui`、`pynput`、`mss`、`PIL`、`cv2`、`ddddocr`、`win32gui`/`win32api`。\n"
    "   - 网络/数据库/工具：`requests`、`httpx`、`aiohttp`、`websockets`、`paramiko`、`cx_Oracle`、`pymssql`、`pyodbc`、`yaml`、`cryptography`。"
)


def extract_imported_top_modules(code: str) -> Set[str]:
    """使用 Python 3.8 AST 提取源码中所有绝对导入的顶层模块名。"""
    src = str(code or "")
    if not src.strip():
        return set()
    try:
        tree = ast.parse(src, feature_version=(3, 8))
    except SyntaxError:
        return set()

    imported: Set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                top = str(alias.name or "").split(".", 1)[0].strip()
                if top:
                    imported.add(top)
        elif isinstance(node, ast.ImportFrom):
            # 跳过相对导入（from . import xxx）
            if int(getattr(node, "level", 0) or 0) > 0:
                continue
            mod_name = str(node.module or "").strip()
            if mod_name:
                top = mod_name.split(".", 1)[0].strip()
                if top:
                    imported.add(top)
    return imported


def find_uninstalled_imports(
    code: str,
    local_module_stems: Optional[Set[str]] = None,
) -> List[str]:
    """返回源码中未在 ISRPA Python 3.8 预装白名单且非项目内模块的第三方导入名列表。"""
    imported = extract_imported_top_modules(code)
    if not imported:
        return []

    local_clean: Set[str] = {
        str(s).strip() for s in (local_module_stems or set()) if str(s).strip()
    }
    allowed = (
        PY38_STDLIB_MODULES
        | ISRPA_PREINSTALLED_PACKAGES
        | {"modules", "GlobalFun", "Main"}
        | local_clean
    )
    unknown = [pkg for pkg in sorted(imported) if pkg not in allowed]
    return unknown
