# -*- coding: utf-8 -*-
"""校验所有云端后端与桥接脚本严格兼容 Python 3.8 语法与标准库限制。"""

import ast
from pathlib import Path
import sys
import unittest

REPO_ROOT = Path(__file__).resolve().parents[2]
CLOUD_ROOT = REPO_ROOT / "_cloud_server_ref"

TARGET_PY_FILES = [
    CLOUD_ROOT / "app" / "config.py",
    CLOUD_ROOT / "app" / "database.py",
    CLOUD_ROOT / "app" / "main.py",
    CLOUD_ROOT / "app" / "utils" / "security.py",
    CLOUD_ROOT / "app" / "routers" / "rpa.py",
    CLOUD_ROOT / "app" / "rpa" / "__init__.py",
    CLOUD_ROOT / "app" / "rpa" / "component_registry.py",
    CLOUD_ROOT / "app" / "rpa" / "flow_decompiler.py",
    CLOUD_ROOT / "app" / "rpa" / "flow_builder.py",
    CLOUD_ROOT / "app" / "rpa" / "debug_slicer.py",
    CLOUD_ROOT / "app" / "rpa" / "agy_parser.py",
    CLOUD_ROOT / "app" / "rpa" / "attachment_parser.py",
    CLOUD_ROOT / "app" / "rpa" / "schemas.py",
    CLOUD_ROOT / "app" / "rpa" / "redis_bridge.py",
    CLOUD_ROOT / "app" / "rpa" / "db.py",
    CLOUD_ROOT / "app" / "rpa" / "skeleton.py",
    CLOUD_ROOT / "app" / "rpa" / "sensitive_scanner.py",
    CLOUD_ROOT / "app" / "rpa" / "prompts.py",
    CLOUD_ROOT / "app" / "rpa" / "kb_engine.py",
    CLOUD_ROOT / "app" / "rpa" / "doc_generator.py",
    REPO_ROOT / "tools" / "agy_bridge.py",
]

FORBIDDEN_39_PLUS_MARKERS = (
    "asyncio.to_thread",
    ".removeprefix(",
    ".removesuffix(",
)


class TestPython38Compatibility(unittest.TestCase):
    def test_ast_parse_py38_and_no_39_plus_syntax(self) -> None:
        for path in TARGET_PY_FILES:
            with self.subTest(file=str(path)):
                self.assertTrue(path.exists(), f"文件不存在: {path}")
                src = path.read_text(encoding="utf-8")

                # 1. 使用 Python 3.8 语法树校验（禁止 match/case 等 3.10+ 语法）
                tree = ast.parse(src, filename=str(path), feature_version=(3, 8))

                # 2. 禁止 PEP 604 (X | Y) 与 PEP 585 内置泛型下标 (list[str], dict[str, Any] 等)
                for node in ast.walk(tree):
                    if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name):
                        self.assertNotIn(
                            node.value.id,
                            {"list", "dict", "set", "tuple"},
                            f"{path.name}:{node.lineno} 使用了 Python 3.9+ 内置泛型下标 {node.value.id}[...]",
                        )
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.arg)):
                        ann = getattr(node, "returns", None) if hasattr(node, "returns") else getattr(node, "annotation", None)
                        if ann is not None:
                            for sub in ast.walk(ann):
                                if isinstance(sub, ast.BinOp) and isinstance(sub.op, ast.BitOr):
                                    self.fail(f"{path.name}:{node.lineno} 类型注解使用了 Python 3.10+ 联合运算符 |")

                # 3. 检查 3.9+ 新增标准库/方法名
                for marker in FORBIDDEN_39_PLUS_MARKERS:
                    self.assertNotIn(marker, src, f"{path.name} 包含 Python 3.9+ API: {marker}")

    def test_no_exec_or_eval_in_rpa_compiler(self) -> None:
        for name in (
            "component_registry.py",
            "flow_builder.py",
            "flow_decompiler.py",
            "debug_slicer.py",
            "kb_engine.py",
            "doc_generator.py",
        ):
            src = (CLOUD_ROOT / "app" / "rpa" / name).read_text(encoding="utf-8")
            tree = ast.parse(src, feature_version=(3, 8))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    self.assertNotIn(
                        node.func.id,
                        {"exec", "eval"},
                        f"{name} 严禁调用 {node.func.id}()",
                    )


if __name__ == "__main__":
    unittest.main()
