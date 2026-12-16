r"""
================================================================================
模块名称：file_transfer.py
存放路径：modules/file_transfer.py
功能概述：企业级 RPA 文件检索与剪切/复制处理器。支持“精确绝对路径”与“文件名正则匹配”混合输入，
          支持单/多文件数量校验、转移总量上下限校验（min_files / max_files）、必须文件名前缀校验
          （required_prefixes）、目标重名策略（覆盖/自动重命名/报错），以及全链路控制台与内存
          运行日志记录（不再生成独立 Excel 日志文件）。
依赖包：无第三方依赖（纯 Python 标准库实现）

【调用方式】
    import importlib
    sdk = importlib.import_module("modules.file_transfer")
    result = sdk.start_task(params)

【入参说明 (params: dict)】
- source_paths (str | dict | list, 必填): 源文件精确路径或正则匹配规则（支持混合列表）：
  - str 格式：文件精确绝对路径，如 r"D:\input\report.xlsx"
  - dict 格式：正则匹配规则字典，包含以下键：
    - search_dir (str, 必填): 搜索文件夹绝对路径（兼容 dir / folder 键名）
    - pattern (str, 必填): 文件名正则表达式（兼容 regex 键名），如 r"^MA_\d{12}\.xls$"
    - allow_multiple (bool, 可选): 当前规则是否允许多于1个文件匹配（覆盖全局设置）
    - allow_empty (bool, 可选): 当前规则是否允许0个文件匹配（覆盖全局设置）
    - recursive (bool, 可选): 是否递归扫描子目录，默认 False
- target_dir (str, 必填): 目标文件夹绝对路径，如 r"D:\Dayend_Workspace"
- mode (str, 可选): 操作模式，"copy" 为复制，"move" 或 "cut" 为剪切，默认 "copy"
- allow_multiple (bool, 可选): 全局默认是否允许正则匹配出多于1个文件，默认 False
- allow_empty (bool, 可选): 全局默认是否允许正则匹配出0个文件，默认 False
- min_files (int | None, 可选): 允许转移的最小文件总数（含），默认 None（不限制下限）
- max_files (int | None, 可选): 允许转移的最大文件总数（含），默认 None（不限制上限）
- required_prefixes (str | list[str] | None, 可选): 必须包含的文件名前缀（如 ["MA"] 或 "MA"），
      所有指定前缀均须至少命中 1 个文件才允许继续转移；默认 None（不校验必须前缀）
- prefix_case_sensitive (bool, 可选): 校验 required_prefixes 时是否区分大小写，默认 True
- conflict_policy (str, 可选): 目标重名处理策略，默认 "overwrite"：
  - "overwrite": 覆盖目标同名文件
  - "rename": 自动追加递增序号重命名（如 report_1.xlsx）
  - "error": 发现同名文件直接报错中断
- auto_create_dir (bool, 可选): 目标文件夹不存在时是否自动创建，默认 True
- verbose (bool, 可选): 是否实时 print 输出运行日志到 RPA 控制台，默认 True

【出参说明 (return: dict)】
    标准返回结构：{"status": bool, "msg": str, "data": dict}
- status (bool): True 表示执行成功，False 表示执行异常或被业务规则拒绝移动
- msg (str): 执行状态描述（成功为 "success"，失败/拒绝为具体报错原因）
- data (dict):
  - 成功时包含字段：
    - action (str): 实际执行的动作，"copy" 或 "move"
    - count (int): 成功处理的文件总数
    - target_dir (str): 目标文件夹绝对路径
    - target_paths (list[str]): 转移后的目标文件绝对路径列表（严格保持输入规则顺序）
    - records (list[dict]): 逐条文件处理明细（含操作时间、规则序号、匹配方式、源路径、目标路径、状态、原因）
    - search_results (list[dict]): 每条检索规则的命中统计详情
    - logs (list[str]): 完整带时间戳的运行日志列表
  - 失败/拒绝移动时包含字段：
    - target_dir (str | None): 目标文件夹绝对路径
    - processed_target_paths (list[str]): 异常中断前已完成转移的目标文件路径列表
    - records (list[dict]): 包含拒绝移动/失败原因及操作时间的完整审计明细列表
    - search_results (list[dict]): 异常前已完成的检索结果
    - logs (list[str]): 中断前的完整运行日志列表（包含 [ERROR] 报错记录）
    - traceback (str): 完整 Python 异常堆栈信息
================================================================================
"""

import os
import re
import shutil
import traceback
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple, Union


class PreTransferRejectedError(ValueError):
    """业务规则不满足导致的拒绝移动异常（继承自 ValueError 保持外部兼容）"""

    def __init__(self, message: str, rule_index: Union[int, str] = "-") -> None:
        super().__init__(message)
        self.rule_index = rule_index


class FileTransferProcessor:
    """企业级 RPA 文件检索与剪切/复制处理器"""

    def __init__(self) -> None:
        self.valid_modes = {"copy", "move", "cut"}
        self.valid_conflicts = {"overwrite", "rename", "error"}
        self.logs: List[str] = []
        self.verbose: bool = True

    def _log(self, level: str, message: str) -> None:
        """记录带毫秒时间戳的运行日志，并按需同步输出到 RPA 控制台"""
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
        entry = f"[{timestamp}] [{level}] {message}"
        self.logs.append(entry)
        if self.verbose:
            print(entry)

    def _normalize_rules(
        self, source_items: Union[str, Dict[str, Any], List[Union[str, Dict[str, Any]]]]
    ) -> List[Union[str, Dict[str, Any]]]:
        """校验并将输入的文件/规则入参统一标准化为列表"""
        if isinstance(source_items, (str, dict)):
            return [source_items]

        if isinstance(source_items, list):
            if not source_items:
                raise ValueError("source_paths 列表不能为空")
            return source_items

        raise TypeError("source_paths 仅支持 str、dict 或由二者组成的 list")

    def _normalize_required_prefixes(
        self, raw_prefixes: Optional[Union[str, List[str], Tuple[str, ...]]]
    ) -> List[str]:
        """校验并标准化必须包含的文件名前缀列表"""
        if raw_prefixes is None:
            return []

        if isinstance(raw_prefixes, str):
            cleaned = raw_prefixes.strip()
            if not cleaned:
                raise ValueError("required_prefixes 为字符串时不能为空白字符")
            return [cleaned]

        if isinstance(raw_prefixes, (list, tuple)):
            normalized: List[str] = []
            for idx, item in enumerate(raw_prefixes, start=1):
                if not isinstance(item, str) or not item.strip():
                    raise ValueError(f"required_prefixes 第 {idx} 项必须为非空字符串")
                cleaned = item.strip()
                if cleaned not in normalized:
                    normalized.append(cleaned)
            return normalized

        raise TypeError("required_prefixes 仅支持 str、list[str] 或 None")

    def _validate_count_bounds(
        self, min_files: Optional[int], max_files: Optional[int]
    ) -> None:
        """校验文件总数上下限参数合法性"""
        if min_files is not None:
            if isinstance(min_files, bool) or not isinstance(min_files, int) or min_files < 0:
                raise ValueError(f"min_files 必须为大于等于 0 的整数，当前传入: {min_files!r}")

        if max_files is not None:
            if isinstance(max_files, bool) or not isinstance(max_files, int) or max_files < 0:
                raise ValueError(f"max_files 必须为大于等于 0 的整数，当前传入: {max_files!r}")

        if min_files is not None and max_files is not None and min_files > max_files:
            raise ValueError(
                f"文件数量范围配置非法: min_files ({min_files}) 不能大于 max_files ({max_files})"
            )

    def _validate_pre_transfer_rules(
        self,
        resolved_queue: List[Dict[str, Any]],
        min_files: Optional[int],
        max_files: Optional[int],
        required_prefixes: List[str],
        prefix_case_sensitive: bool,
    ) -> None:
        """
        转移前置业务规则校验：
        1. 校验待转移文件总数是否处于 [min_files, max_files] 区间；
        2. 校验是否包含所有指定必须前缀（如 MA 开头）的文件。
        """
        total_matched = len(resolved_queue)
        matched_filenames = [os.path.basename(item["source"]) for item in resolved_queue]

        if min_files is not None and total_matched < min_files:
            raise PreTransferRejectedError(
                f"待转移文件数量不符合条件: 当前命中 {total_matched} 个文件，少于最小数量要求 ({min_files} 个)，"
                f"当前命中文件: {matched_filenames}"
            )

        if max_files is not None and total_matched > max_files:
            raise PreTransferRejectedError(
                f"待转移文件数量不符合条件: 当前命中 {total_matched} 个文件，超过最大数量限制 ({max_files} 个)，"
                f"当前命中文件: {matched_filenames}"
            )

        for prefix in required_prefixes:
            if prefix_case_sensitive:
                matched_prefix = any(fname.startswith(prefix) for fname in matched_filenames)
            else:
                prefix_lower = prefix.lower()
                matched_prefix = any(
                    fname.lower().startswith(prefix_lower) for fname in matched_filenames
                )

            if not matched_prefix:
                case_desc = "区分大小写" if prefix_case_sensitive else "不区分大小写"
                raise PreTransferRejectedError(
                    f"必须文件前缀不符合条件: 未匹配到以 '{prefix}' 开头的文件（{case_desc}），"
                    f"当前命中文件: {matched_filenames}"
                )

        if min_files is not None or max_files is not None or required_prefixes:
            min_desc = str(min_files) if min_files is not None else "不限"
            max_desc = str(max_files) if max_files is not None else "不限"
            prefix_desc = str(required_prefixes) if required_prefixes else "无"
            self._log(
                "INFO",
                f"前置业务规则校验通过 | 待转移文件数={total_matched} (允许区间: {min_desc}~{max_desc}) | "
                f"必须前缀={prefix_desc}",
            )

    def _resolve_exact_item(self, idx: int, raw_path: str) -> Dict[str, Any]:
        """解析并校验单条【精确绝对路径】规则"""
        if not raw_path.strip():
            raise ValueError(f"第 {idx} 项精确路径不能为空字符串")

        norm_src = os.path.normpath(raw_path.strip())
        self._log("INFO", f"[检索 #{idx}] 模式=精确路径 | 目标路径='{norm_src}'")

        if not os.path.isabs(norm_src):
            raise ValueError(f"第 {idx} 项源文件必须为绝对路径，当前传入: '{raw_path}'")
        if not os.path.exists(norm_src):
            raise FileNotFoundError(f"第 {idx} 项源文件不存在: '{norm_src}'")
        if not os.path.isfile(norm_src):
            raise IsADirectoryError(f"第 {idx} 项源路径不是有效文件（可能是文件夹）: '{norm_src}'")

        self._log("INFO", f"[检索 #{idx}] 命中 1 个文件: ['{norm_src}']")
        return {
            "rule_index": idx,
            "match_type": "exact",
            "query": norm_src,
            "matched_count": 1,
            "matched_files": [norm_src],
        }

    def _resolve_regex_item(
        self,
        idx: int,
        rule: Dict[str, Any],
        default_allow_multiple: bool,
        default_allow_empty: bool,
    ) -> Dict[str, Any]:
        """解析并执行单条【文件名正则匹配】规则"""
        raw_dir = rule.get("search_dir") or rule.get("dir") or rule.get("folder")
        pattern_str = rule.get("pattern") or rule.get("regex")

        allow_multiple = bool(rule["allow_multiple"]) if "allow_multiple" in rule else default_allow_multiple
        allow_empty = bool(rule["allow_empty"]) if "allow_empty" in rule else default_allow_empty
        recursive = bool(rule.get("recursive", False))

        if not isinstance(raw_dir, str) or not raw_dir.strip():
            raise ValueError(f"第 {idx} 项正则规则缺少有效的搜索目录 'search_dir'")
        if not isinstance(pattern_str, str) or not pattern_str.strip():
            raise ValueError(f"第 {idx} 项正则规则缺少有效的正则表达式 'pattern'")

        search_dir = os.path.normpath(raw_dir.strip())
        if not os.path.isabs(search_dir):
            raise ValueError(f"第 {idx} 项搜索目录必须为绝对路径，当前传入: '{raw_dir}'")
        if not os.path.exists(search_dir):
            raise FileNotFoundError(f"第 {idx} 项搜索目录不存在: '{search_dir}'")
        if not os.path.isdir(search_dir):
            raise NotADirectoryError(f"第 {idx} 项搜索路径不是有效文件夹: '{search_dir}'")

        try:
            compiled_regex = re.compile(pattern_str)
        except re.error as re_err:
            raise ValueError(f"第 {idx} 项正则表达式语法错误 '{pattern_str}': {str(re_err)}")

        self._log(
            "INFO",
            f"[检索 #{idx}] 模式=正则匹配 | 目录='{search_dir}' | 正则=r'{pattern_str}' | "
            f"允许多文件={allow_multiple} | 允许空匹配={allow_empty} | 递归子目录={recursive}",
        )

        matched_files: List[str] = []
        if recursive:
            for root, dirs, files in os.walk(search_dir):
                dirs.sort()
                for fname in sorted(files):
                    if compiled_regex.search(fname):
                        matched_files.append(os.path.normpath(os.path.join(root, fname)))
        else:
            for entry_name in sorted(os.listdir(search_dir)):
                full_path = os.path.join(search_dir, entry_name)
                if os.path.isfile(full_path) and compiled_regex.search(entry_name):
                    matched_files.append(os.path.normpath(full_path))

        matched_count = len(matched_files)
        self._log("INFO", f"[检索 #{idx}] 匹配结果: 共命中 {matched_count} 个文件 -> {matched_files}")

        if matched_count == 0 and not allow_empty:
            raise PreTransferRejectedError(
                f"第 {idx} 项正则规则未匹配到任何文件（目录: '{search_dir}', 正则: r'{pattern_str}'）",
                rule_index=idx,
            )

        if matched_count > 1 and not allow_multiple:
            raise PreTransferRejectedError(
                f"第 {idx} 项正则规则匹配到 {matched_count} 个文件，超出单文件限制 (allow_multiple=False): {matched_files}",
                rule_index=idx,
            )

        return {
            "rule_index": idx,
            "match_type": "regex",
            "search_dir": search_dir,
            "pattern": pattern_str,
            "allow_multiple": allow_multiple,
            "matched_count": matched_count,
            "matched_files": matched_files,
        }

    def _resolve_target_path(self, target_dir: str, filename: str, conflict_policy: str) -> str:
        """根据重名策略计算最终目标文件绝对路径"""
        candidate_path = os.path.join(target_dir, filename)
        if not os.path.exists(candidate_path):
            return candidate_path

        if conflict_policy == "error":
            raise FileExistsError(f"目标文件夹中已存在同名文件: '{candidate_path}'")

        if conflict_policy == "overwrite":
            return candidate_path

        stem, ext = os.path.splitext(filename)
        counter = 1
        while True:
            new_filename = f"{stem}_{counter}{ext}"
            new_candidate = os.path.join(target_dir, new_filename)
            if not os.path.exists(new_candidate):
                return new_candidate
            counter += 1

    def execute(self, params: Dict[str, Any]) -> Dict[str, Any]:
        """执行文件检索、前置业务规则校验与复制/剪切操作，并记录全流程日志"""
        self.logs = []
        processed_paths: List[str] = []
        transfer_records: List[Dict[str, Any]] = []
        search_results: List[Dict[str, Any]] = []
        resolved_queue: List[Dict[str, Any]] = []

        auto_create_dir: bool = True
        norm_target_dir: Optional[str] = None
        actual_action: str = "copy"
        in_transfer_loop: bool = False
        current_transfer_idx: int = -1

        try:
            # 1. 基础参数提取与合法性校验
            if not isinstance(params, dict):
                raise TypeError("输入参数 params 必须为字典类型")

            self.verbose = bool(params.get("verbose", True))
            auto_create_dir = bool(params.get("auto_create_dir", True))

            raw_sources = params.get("source_paths")
            raw_target_dir = params.get("target_dir")
            mode = str(params.get("mode", "copy")).strip().lower()
            actual_action = "copy" if mode == "copy" else ("move" if mode in ("move", "cut") else mode)

            default_allow_multiple = bool(params.get("allow_multiple", False))
            default_allow_empty = bool(params.get("allow_empty", False))
            min_files = params.get("min_files")
            max_files = params.get("max_files")
            required_prefixes = self._normalize_required_prefixes(params.get("required_prefixes"))
            prefix_case_sensitive = bool(params.get("prefix_case_sensitive", True))
            conflict_policy = str(params.get("conflict_policy", "overwrite")).strip().lower()

            if isinstance(raw_target_dir, str) and raw_target_dir.strip():
                candidate_target = os.path.normpath(raw_target_dir.strip())
                if os.path.isabs(candidate_target):
                    norm_target_dir = candidate_target

            self._validate_count_bounds(min_files, max_files)

            self._log(
                "INFO",
                f"开始执行文件转移任务 | target_dir='{norm_target_dir or raw_target_dir}' | "
                f"mode='{mode}' | conflict_policy='{conflict_policy}' | "
                f"min_files={min_files} | max_files={max_files} | required_prefixes={required_prefixes}",
            )

            if mode not in self.valid_modes:
                raise ValueError(f"不支持的操作模式 mode='{mode}'，可选值: {sorted(self.valid_modes)}")

            if conflict_policy not in self.valid_conflicts:
                raise ValueError(
                    f"不支持的重名策略 conflict_policy='{conflict_policy}'，可选值: {sorted(self.valid_conflicts)}"
                )

            if not isinstance(raw_target_dir, str) or not raw_target_dir.strip():
                raise ValueError("target_dir 必须为非空字符串路径")

            if norm_target_dir is None:
                raise ValueError(f"target_dir 必须为绝对路径，当前传入: '{raw_target_dir}'")

            # 2. 逐条执行检索与单规则校验
            rule_list = self._normalize_rules(raw_sources)

            for idx, item in enumerate(rule_list, start=1):
                if isinstance(item, str):
                    res_info = self._resolve_exact_item(idx, item)
                elif isinstance(item, dict):
                    res_info = self._resolve_regex_item(
                        idx, item, default_allow_multiple, default_allow_empty
                    )
                else:
                    raise TypeError(f"第 {idx} 项格式非法（仅支持 str 或 dict），当前类型: {type(item).__name__}")

                search_results.append(res_info)
                for matched_src in res_info["matched_files"]:
                    resolved_queue.append(
                        {
                            "rule_index": idx,
                            "match_type": res_info["match_type"],
                            "source": matched_src,
                        }
                    )

            total_matched = len(resolved_queue)
            self._log("INFO", f"文件检索阶段完成，共解析 {len(rule_list)} 条规则，累计命中 {total_matched} 个待处理文件")

            # 剪切模式下校验是否存在重复命中的同一源文件
            if actual_action == "move":
                seen_sources = set()
                for task_item in resolved_queue:
                    abs_src = os.path.abspath(task_item["source"])
                    if abs_src in seen_sources:
                        raise PreTransferRejectedError(
                            f"剪切模式下检测到重复命中的源文件（同一文件被多条规则匹配）: '{abs_src}'",
                            rule_index=task_item["rule_index"],
                        )
                    seen_sources.add(abs_src)

            # 2.5 转移前置业务规则校验
            self._validate_pre_transfer_rules(
                resolved_queue=resolved_queue,
                min_files=min_files,
                max_files=max_files,
                required_prefixes=required_prefixes,
                prefix_case_sensitive=prefix_case_sensitive,
            )

            # 3. 校验或自动创建目标文件夹
            if not os.path.exists(norm_target_dir):
                if auto_create_dir:
                    os.makedirs(norm_target_dir, exist_ok=True)
                    self._log("INFO", f"目标文件夹不存在，已自动创建: '{norm_target_dir}'")
                else:
                    raise FileNotFoundError(f"目标文件夹不存在且未开启自动创建: '{norm_target_dir}'")
            elif not os.path.isdir(norm_target_dir):
                raise NotADirectoryError(f"目标路径已存在但不是文件夹: '{norm_target_dir}'")

            # 4. 逐个执行复制或剪切
            in_transfer_loop = True
            for idx_zero, task_item in enumerate(resolved_queue):
                current_transfer_idx = idx_zero
                seq = idx_zero + 1
                norm_src = task_item["source"]
                filename = os.path.basename(norm_src)
                default_dst = os.path.join(norm_target_dir, filename)

                if os.path.abspath(norm_src) == os.path.abspath(default_dst):
                    if actual_action == "move" or conflict_policy == "overwrite":
                        final_dst = os.path.abspath(default_dst)
                        op_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                        self._log(
                            "WARN",
                            f"[转移 {seq}/{total_matched}] 源文件与目标路径相同，跳过物理移动: '{final_dst}'",
                        )
                        processed_paths.append(final_dst)
                        transfer_records.append(
                            {
                                "rule_index": task_item["rule_index"],
                                "match_type": task_item["match_type"],
                                "source": norm_src,
                                "target": final_dst,
                                "timestamp": op_time,
                                "status": "跳过",
                                "reason": "源路径与目标路径完全一致，跳过物理移动",
                            }
                        )
                        continue

                final_dst = os.path.abspath(
                    self._resolve_target_path(norm_target_dir, filename, conflict_policy)
                )

                if actual_action == "copy":
                    shutil.copy2(norm_src, final_dst)
                    op_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    self._log("INFO", f"[转移 {seq}/{total_matched}] 已复制: '{norm_src}' -> '{final_dst}'")
                else:
                    if conflict_policy == "overwrite" and os.path.exists(final_dst):
                        if os.path.isdir(final_dst):
                            raise IsADirectoryError(f"目标路径是文件夹，无法覆盖: '{final_dst}'")
                        os.remove(final_dst)
                    shutil.move(norm_src, final_dst)
                    op_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    self._log("INFO", f"[转移 {seq}/{total_matched}] 已剪切: '{norm_src}' -> '{final_dst}'")

                processed_paths.append(final_dst)
                transfer_records.append(
                    {
                        "rule_index": task_item["rule_index"],
                        "match_type": task_item["match_type"],
                        "source": norm_src,
                        "target": final_dst,
                        "timestamp": op_time,
                        "status": "成功",
                        "reason": "",
                    }
                )

            in_transfer_loop = False
            self._log("INFO", f"任务执行成功，共完成 {len(processed_paths)} 个文件的{actual_action}操作")

            return {
                "status": True,
                "msg": "success",
                "data": {
                    "action": actual_action,
                    "count": len(processed_paths),
                    "target_dir": norm_target_dir,
                    "target_paths": processed_paths,
                    "records": transfer_records,
                    "search_results": search_results,
                    "excel_log_path": None,
                    "logs": self.logs,
                },
            }

        except Exception as e:
            err_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            reason_msg = str(e)
            is_rejected = isinstance(e, PreTransferRejectedError)
            fail_status = "拒绝移动" if is_rejected else "失败"

            self._log("ERROR", f"任务中断 ({fail_status}): {reason_msg}")

            if in_transfer_loop and 0 <= current_transfer_idx < len(resolved_queue):
                failed_item = resolved_queue[current_transfer_idx]
                transfer_records.append(
                    {
                        "rule_index": failed_item["rule_index"],
                        "match_type": failed_item["match_type"],
                        "source": failed_item["source"],
                        "target": "-",
                        "timestamp": err_time,
                        "status": "失败",
                        "reason": f"文件转移异常: {reason_msg}",
                    }
                )
                for pending_item in resolved_queue[current_transfer_idx + 1 :]:
                    transfer_records.append(
                        {
                            "rule_index": pending_item["rule_index"],
                            "match_type": pending_item["match_type"],
                            "source": pending_item["source"],
                            "target": "-",
                            "timestamp": err_time,
                            "status": "未执行(前序中断)",
                            "reason": f"因前序文件转移异常任务中断，未执行操作: {reason_msg}",
                        }
                    )
            elif resolved_queue and not transfer_records:
                for candidate_item in resolved_queue:
                    transfer_records.append(
                        {
                            "rule_index": candidate_item["rule_index"],
                            "match_type": candidate_item["match_type"],
                            "source": candidate_item["source"],
                            "target": "-",
                            "timestamp": err_time,
                            "status": fail_status,
                            "reason": reason_msg,
                        }
                    )
            elif not transfer_records:
                rule_idx = e.rule_index if isinstance(e, PreTransferRejectedError) else "-"
                transfer_records.append(
                    {
                        "rule_index": rule_idx,
                        "match_type": "-",
                        "source": "-",
                        "target": "-",
                        "timestamp": err_time,
                        "status": fail_status,
                        "reason": reason_msg,
                    }
                )

            return {
                "status": False,
                "msg": f"执行异常: {reason_msg}",
                "data": {
                    "target_dir": norm_target_dir,
                    "processed_target_paths": processed_paths,
                    "records": transfer_records,
                    "search_results": search_results,
                    "excel_log_path": None,
                    "logs": self.logs,
                    "traceback": traceback.format_exc(),
                },
            }


def start_task(params: dict) -> dict:
    """RPA 平台标准入口函数"""
    processor = FileTransferProcessor()
    return processor.execute(params)
