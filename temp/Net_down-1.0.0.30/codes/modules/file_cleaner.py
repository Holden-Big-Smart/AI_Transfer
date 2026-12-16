r"""
================================================================================
模块名称：file_cleaner.py
存放路径：modules/file_cleaner.py
功能概述：企业级 RPA 单层目录文件清理处理器。接收目标文件夹路径，按指定条件（文件扩展名、
          通配符或正则表达式）匹配并删除当前目录下的所有符合条件的文件（严格排除子文件夹），
          支持试运行预览（dry_run）、文件占用容错及完整时间戳运行日志记录。
依赖包：None（仅使用 Python 标准库 os、re、fnmatch、traceback、datetime、typing）

【调用方式】
    import importlib
    sdk = importlib.import_module("modules.file_cleaner")
    result = sdk.start_task(params)

【入参说明 (params: dict)】
- target_dir (str, 必填): 待清理的目标文件夹绝对路径，如 r"D:\Dayend_Workspace"
- extensions (str | list[str], 可选): 按文件扩展名精确匹配（自动兼容带点或不带点写法），
      如 ".xls" 或 [".xls", ".tmp"]。注：".xls" 仅匹配 .xls，不会误匹配 .xlsx
- glob_pattern (str | list[str], 可选): 按通配符匹配文件名，如 "*.xls" 或 ["MA_*.xls", "PP_*.xls"]
- regex_pattern (str, 可选): 按正则表达式匹配文件名，如 r"^RJO_\d{12}\.xls$"
- ignore_case (bool, 可选): 匹配文件名/扩展名时是否忽略大小写，默认 True
- allow_empty (bool, 可选): 未匹配到任何符合条件的文件时是否视为正常完成，默认 True
      （设为 False 时，若目录中无匹配文件则抛出 FileNotFoundError 中断）
- on_locked (str, 可选): 遇到文件被占用/无权限删除时的处理策略，默认 "error"：
  - "error": 立即抛出异常中断任务
  - "skip": 记录警告日志并跳过该文件，继续清理其余匹配文件
- dry_run (bool, 可选): 试运行模式，True 时仅检索并输出将要删除的文件清单，不执行物理删除，默认 False
- verbose (bool, 可选): 是否实时 print 输出运行日志到 RPA 控制台，默认 True

【出参说明 (return: dict)】
    标准返回结构：{"status": bool, "msg": str, "data": dict}
- status (bool): True 表示执行成功，False 表示执行异常
- msg (str): 执行状态描述（成功为 "success"，失败为具体报错原因）
- data (dict):
  - 成功时包含字段：
    - target_dir (str): 标准化后的目标目录绝对路径
    - deleted_count (int): 成功删除的文件数量
    - deleted_paths (list[str]): 已删除文件的完整绝对路径列表
    - skipped_files (list[dict]): 因占用被跳过的文件明细（仅 on_locked="skip" 时可能有值）
    - dry_run (bool): 本次是否为试运行模式
    - logs (list[str]): 完整带时间戳的运行日志列表
  - 失败时包含字段：
    - target_dir (str | None): 标准化后的目标目录绝对路径（路径解析前异常则为 None）
    - deleted_paths (list[str]): 异常中断前已完成删除的文件路径列表
    - logs (list[str]): 中断前的完整运行日志列表
    - traceback (str): 完整 Python 异常堆栈信息

【对接注意事项】
1. target_dir 必须传入绝对路径，且模块仅扫描该目录第一层，绝对不会递归进入任何子文件夹。
2. extensions、glob_pattern、regex_pattern 至少需提供其中一项（多项同时传入时取并集匹配），
   模块禁止无过滤条件删除目录下全部文件，以防误操作。
3. 若需要直接以函数形式调用，模块亦提供顶层函数 delete_matched_files(...) 供内部复用。
================================================================================
"""

import fnmatch
import os
import re
import traceback
from datetime import datetime
from typing import Any, Dict, List, Optional, Pattern, Set, Union


class DirectoryFileCleaner:
    """企业级 RPA 单层目录文件匹配与清理处理器"""

    def __init__(self) -> None:
        self.valid_locked_policies = {"error", "skip"}
        self.logs: List[str] = []
        self.verbose: bool = True

    def _log(self, level: str, message: str) -> None:
        """记录带时间戳的运行日志，并按需同步输出到 RPA 控制台"""
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
        entry = f"[{timestamp}] [{level}] {message}"
        self.logs.append(entry)
        if self.verbose:
            print(entry)

    def _normalize_extensions(
        self, raw_exts: Optional[Union[str, List[str]]], ignore_case: bool
    ) -> Set[str]:
        """将扩展名配置标准化为带前导点的集合（如 {'.xls'}）"""
        if raw_exts is None:
            return set()

        if isinstance(raw_exts, str):
            ext_list = [raw_exts]
        elif isinstance(raw_exts, list):
            ext_list = raw_exts
        else:
            raise TypeError("extensions 仅支持 str 或 list[str] 类型")

        normalized: Set[str] = set()
        for item in ext_list:
            if not isinstance(item, str) or not item.strip():
                raise ValueError(f"extensions 包含非法或空字符串项: {repr(item)}")
            cleaned = item.strip()
            if not cleaned.startswith("."):
                cleaned = f".{cleaned}"
            normalized.add(cleaned.lower() if ignore_case else cleaned)

        return normalized

    def _normalize_globs(
        self, raw_globs: Optional[Union[str, List[str]]], ignore_case: bool
    ) -> List[str]:
        """将通配符配置标准化为列表"""
        if raw_globs is None:
            return []

        if isinstance(raw_globs, str):
            glob_list = [raw_globs]
        elif isinstance(raw_globs, list):
            glob_list = raw_globs
        else:
            raise TypeError("glob_pattern 仅支持 str 或 list[str] 类型")

        normalized: List[str] = []
        for item in glob_list:
            if not isinstance(item, str) or not item.strip():
                raise ValueError(f"glob_pattern 包含非法或空字符串项: {repr(item)}")
            cleaned = item.strip()
            normalized.append(cleaned.lower() if ignore_case else cleaned)

        return normalized

    def _compile_regex(
        self, raw_regex: Optional[str], ignore_case: bool
    ) -> Optional[Pattern[str]]:
        """校验并编译正则表达式"""
        if raw_regex is None:
            return None

        if not isinstance(raw_regex, str) or not raw_regex.strip():
            raise ValueError("regex_pattern 必须为非空字符串")

        flags = re.IGNORECASE if ignore_case else 0
        try:
            return re.compile(raw_regex, flags=flags)
        except re.error as err:
            raise ValueError(f"regex_pattern 正则语法错误 '{raw_regex}': {str(err)}")

    def _is_file_matched(
        self,
        filename: str,
        ext_set: Set[str],
        glob_list: List[str],
        compiled_regex: Optional[Pattern[str]],
        ignore_case: bool,
    ) -> bool:
        """判断单个文件名是否命中任一已配置的匹配规则"""
        # 1. 扩展名精确匹配（使用 splitext 防止 .xls 误匹配 .xlsx）
        if ext_set:
            _, file_ext = os.path.splitext(filename)
            check_ext = file_ext.lower() if ignore_case else file_ext
            if check_ext in ext_set:
                return True

        # 2. 通配符匹配
        if glob_list:
            check_name = filename.lower() if ignore_case else filename
            for pattern in glob_list:
                if fnmatch.fnmatchcase(check_name, pattern):
                    return True

        # 3. 正则表达式匹配
        if compiled_regex is not None:
            if compiled_regex.search(filename):
                return True

        return False

    def execute(self, params: Dict[str, Any]) -> Dict[str, Any]:
        """
        执行单层目录文件匹配与删除任务

        :param params: 任务参数字典
        :return: 标准化字典 {"status": bool, "msg": str, "data": dict}
        """
        self.logs = []
        deleted_paths: List[str] = []
        skipped_files: List[Dict[str, str]] = []
        target_dir: Optional[str] = None

        try:
            if not isinstance(params, dict):
                raise TypeError("输入参数 params 必须为字典类型")

            # 1. 提取与校验基础参数
            self.verbose = bool(params.get("verbose", True))
            raw_dir = params.get("target_dir")
            raw_exts = params.get("extensions")
            raw_globs = params.get("glob_pattern")
            raw_regex = params.get("regex_pattern")
            ignore_case = bool(params.get("ignore_case", True))
            allow_empty = bool(params.get("allow_empty", True))
            on_locked = str(params.get("on_locked", "error")).strip().lower()
            dry_run = bool(params.get("dry_run", False))

            if on_locked not in self.valid_locked_policies:
                raise ValueError(
                    f"不支持的占用处理策略 on_locked='{on_locked}'，可选值: {sorted(self.valid_locked_policies)}"
                )

            if not isinstance(raw_dir, str) or not raw_dir.strip():
                raise ValueError("target_dir 必须为非空字符串路径")

            target_dir = os.path.normpath(raw_dir.strip())
            if not os.path.isabs(target_dir):
                raise ValueError(f"target_dir 必须为绝对路径，当前传入: '{raw_dir}'")
            if not os.path.exists(target_dir):
                raise FileNotFoundError(f"目标文件夹不存在: '{target_dir}'")
            if not os.path.isdir(target_dir):
                raise NotADirectoryError(f"指定路径不是有效文件夹: '{target_dir}'")

            # 2. 解析过滤条件并防止空条件误删全目录
            ext_set = self._normalize_extensions(raw_exts, ignore_case)
            glob_list = self._normalize_globs(raw_globs, ignore_case)
            compiled_regex = self._compile_regex(raw_regex, ignore_case)

            if not ext_set and not glob_list and compiled_regex is None:
                raise ValueError(
                    "安全拦截：必须至少指定 extensions、glob_pattern 或 regex_pattern 中的一种匹配规则"
                )

            self._log(
                "INFO",
                f"开始扫描目标目录（仅当前层，不含子文件夹）: '{target_dir}' | "
                f"extensions={sorted(ext_set) if ext_set else None} | "
                f"glob={glob_list if glob_list else None} | "
                f"regex={repr(raw_regex) if raw_regex else None} | dry_run={dry_run}",
            )

            # 3. 仅遍历当前目录第一层，跳过所有子文件夹
            matched_files: List[str] = []
            skipped_dirs_count = 0

            for entry_name in sorted(os.listdir(target_dir)):
                full_path = os.path.join(target_dir, entry_name)
                # 严格排除子文件夹（即使子文件夹名称以 .xls 结尾也会被跳过）
                if not os.path.isfile(full_path):
                    if os.path.isdir(full_path):
                        skipped_dirs_count += 1
                    continue

                if self._is_file_matched(entry_name, ext_set, glob_list, compiled_regex, ignore_case):
                    matched_files.append(os.path.abspath(full_path))

            total_matched = len(matched_files)
            self._log(
                "INFO",
                f"目录扫描完成（已跳过 {skipped_dirs_count} 个子文件夹），共命中 {total_matched} 个待删除文件",
            )

            if total_matched == 0 and not allow_empty:
                raise FileNotFoundError(f"目录 '{target_dir}' 下未匹配到任何符合条件的文件")

            # 4. 执行删除（或试运行预览）
            for idx, file_path in enumerate(matched_files, start=1):
                if dry_run:
                    self._log("INFO", f"[试运行 {idx}/{total_matched}] 命中待删除文件: '{file_path}'")
                    deleted_paths.append(file_path)
                    continue

                try:
                    os.remove(file_path)
                    deleted_paths.append(file_path)
                    self._log("INFO", f"[删除 {idx}/{total_matched}] 已成功删除: '{file_path}'")
                except PermissionError as perm_err:
                    if on_locked == "skip":
                        self._log(
                            "WARN",
                            f"[删除 {idx}/{total_matched}] 文件被占用或无权限，已跳过: '{file_path}' ({perm_err})",
                        )
                        skipped_files.append({"path": file_path, "reason": str(perm_err)})
                    else:
                        raise PermissionError(
                            f"无法删除文件（可能正被其他程序打开占用或只读）: '{file_path}'"
                        ) from perm_err

            self._log(
                "INFO",
                f"清理任务执行完成 | {'预计删除' if dry_run else '实际删除'}: {len(deleted_paths)} 个文件"
                + (f" | 跳过占用文件: {len(skipped_files)} 个" if skipped_files else ""),
            )

            return {
                "status": True,
                "msg": "success",
                "data": {
                    "target_dir": target_dir,
                    "deleted_count": len(deleted_paths),
                    "deleted_paths": deleted_paths,
                    "skipped_files": skipped_files,
                    "dry_run": dry_run,
                    "logs": self.logs,
                },
            }

        except Exception as e:
            self._log("ERROR", f"清理任务中断: {str(e)}")
            return {
                "status": False,
                "msg": f"执行异常: {str(e)}",
                "data": {
                    "target_dir": target_dir,
                    "deleted_paths": deleted_paths,
                    "logs": self.logs,
                    "traceback": traceback.format_exc(),
                },
            }


def delete_matched_files(
    target_dir: str,
    extensions: Optional[Union[str, List[str]]] = None,
    glob_pattern: Optional[Union[str, List[str]]] = None,
    regex_pattern: Optional[str] = None,
    ignore_case: bool = True,
    allow_empty: bool = True,
    on_locked: str = "error",
    dry_run: bool = False,
    verbose: bool = True,
) -> Dict[str, Any]:
    """
    独立函数封装：删除指定文件夹当前层级下所有符合匹配条件的文件（不包含子文件夹）
    """
    cleaner = DirectoryFileCleaner()
    return cleaner.execute(
        {
            "target_dir": target_dir,
            "extensions": extensions,
            "glob_pattern": glob_pattern,
            "regex_pattern": regex_pattern,
            "ignore_case": ignore_case,
            "allow_empty": allow_empty,
            "on_locked": on_locked,
            "dry_run": dry_run,
            "verbose": verbose,
        }
    )


def start_task(params: dict) -> dict:
    """RPA 平台标准入口函数"""
    cleaner = DirectoryFileCleaner()
    return cleaner.execute(params)
