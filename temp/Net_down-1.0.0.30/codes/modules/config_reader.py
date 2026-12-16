"""
================================================================================
模块名称：config_reader.py
存放路径：codes/modules/config_reader.py（即 <项目根目录>/codes/modules/config_reader.py）
功能概述：读取 RPA 项目固定路径（<项目根目录>/conf/config.ini）下的配置文件，支持按
          单个参数名、参数名列表、"节名.参数名" 或整节批量提取配置值，供 RPA 初始化
          子流程加载并挂载到全局变量中供后续节点复用。
依赖包：None（仅使用 Python 内置标准库 configparser、pathlib、typing）

【调用方式】
    import importlib
    sdk = importlib.import_module("modules.config_reader")
    result = sdk.start_task(params)

【入参说明 (params: dict)】
    - target_keys (str | list[str] | None, 可选): 需要提取的目标参数名。
        * 传字符串：如 "adsr_path"（全局匹配）或 "flow_paths.adsr_path"（指定节匹配）
        * 传列表：如 ["adsr_path", "interface_dir", "max_retry_count"]（批量提取）
        * 传 None 或 "*"：默认提取配置文件中的所有参数
    - section (str | None, 可选): 限定查找的节名称（如 "flow_paths"），默认 None 表示跨节查找
    - config_path (str | None, 可选): config.ini 的绝对路径。默认 None，模块会自动
        跳过 codes/modules 层级，精准定位到 <项目根目录>/conf/config.ini
    - strict (bool, 可选): 严格校验模式，默认 True。为 True 时若目标参数不存在则返回
        status=False 并报错；为 False 时缺失参数的值返回 None

【出参说明 (return: dict)】
    标准返回结构：{"status": bool, "msg": str, "data": dict | None}
    - status (bool): True 表示读取成功，False 表示文件不存在、解析异常或缺少必填配置项
    - msg (str): 执行状态描述或具体报错信息
    - data (dict | None): 成功时返回配置数据，失败时为 None。包含字段：
        * values (dict): 目标参数键值对字典，如 {"adsr_path": "D:\\RPA\\Net Down Report\\gen_dayend.xlsm"}
        * config_path (str): 实际加载的配置文件绝对路径
        * sections (dict): 按节分类的完整配置快照（便于调试或排查）

【对接注意事项】
    1. 艺赛旗 RPA 默认工程结构为：<项目根目录>/codes/modules/config_reader.py 与
       <项目根目录>/conf/config.ini，模块会自动向上查找并锁定 conf/config.ini。
    2. 模块已禁用 configparser 的 "%" 插值解析（防止路径或日期格式含 "%" 报错），
       并保留参数名原始大小写。
    3. 自动兼容 UTF-8、UTF-8-BOM 及 GBK 编码的 ini 文件，并自动剥离值首尾多余的引号。
================================================================================
"""

import configparser
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


class ConfigReader:
    """INI 配置文件解析与参数提取器"""

    def __init__(self) -> None:
        # 禁用 % 符号插值解析，避免 Windows 路径或格式化字符串引发 InterpolationSyntaxError
        self.parser = configparser.ConfigParser(interpolation=None)
        # 保留 Key 的原始大小写（默认 ConfigParser 会全部转为小写）
        self.parser.optionxform = str  # type: ignore

    @staticmethod
    def _resolve_config_path(config_path: Optional[str]) -> Path:
        """
        解析配置文件路径：
        1. 若显式传入 config_path，直接使用；
        2. 否则从当前模块所在路径（<项目根目录>/codes/modules/config_reader.py）逐级向上查找
           包含 conf/config.ini 的目录（直接跳过 codes 层级），精准锁定 <项目根目录>/conf/config.ini。
        """
        if config_path and str(config_path).strip():
            return Path(str(config_path).strip()).resolve()

        current_file = Path(__file__).resolve()

        # 逐级向上探测（最多向上 5 层），命中存在 <父目录>/conf/config.ini 的项目根目录即返回
        for parent in list(current_file.parents)[:5]:
            candidate = parent / "conf" / "Net_Down_config.ini"
            if candidate.exists() and candidate.is_file():
                return candidate.resolve()

        # 若文件尚未创建，按艺赛旗标准结构向上退 3 级（codes/modules -> codes -> 项目根目录）返回预期路径
        if len(current_file.parents) >= 3:
            return (current_file.parents[2] / "conf" / "config.ini").resolve()
        return (current_file.parent.parent / "conf" / "config.ini").resolve()

    def _load_ini_file(self, file_path: Path) -> None:
        """多编码兼容读取 INI 文件"""
        if not file_path.exists() or not file_path.is_file():
            raise FileNotFoundError(f"配置文件不存在: {file_path}")

        encodings = ("utf-8-sig", "utf-8", "gbk")
        last_error: Optional[Exception] = None
        for enc in encodings:
            try:
                self.parser.read(str(file_path), encoding=enc)
                return
            except UnicodeDecodeError as e:
                last_error = e
                continue

        raise UnicodeDecodeError(
            "unknown", b"", 0, 1, f"无法使用 {encodings} 编码读取配置文件: {last_error}"
        )

    @staticmethod
    def _clean_value(raw_val: str) -> str:
        """清理配置值首尾空白及意外包裹的单/双引号"""
        val = raw_val.strip()
        if len(val) >= 2 and ((val[0] == '"' and val[-1] == '"') or (val[0] == "'" and val[-1] == "'")):
            val = val[1:-1].strip()
        return val

    def _build_lookup_maps(self) -> Tuple[Dict[str, Dict[str, str]], Dict[str, str]]:
        """构建按节分组的字典及全局扁平查找字典"""
        sections_map: Dict[str, Dict[str, str]] = {}
        flat_map: Dict[str, str] = {}

        for sec in self.parser.sections():
            sections_map[sec] = {}
            for key, raw_val in self.parser.items(sec):
                cleaned_val = self._clean_value(raw_val)
                sections_map[sec][key] = cleaned_val
                # 支持 "section.key" 精准索引
                flat_map[f"{sec}.{key}"] = cleaned_val
                # 支持直接按 key 索引（若存在同名 key，后者覆盖前者，可通过 section 参数避免歧义）
                flat_map[key] = cleaned_val

        return sections_map, flat_map

    def execute(self, params: dict) -> dict:
        try:
            if not isinstance(params, dict):
                return {"status": False, "msg": "入参 params 必须为字典类型 (dict)", "data": None}

            target_keys = params.get("target_keys", None)
            target_section: Optional[str] = params.get("section", None)
            config_path_input: Optional[str] = params.get("config_path", None)
            strict: bool = bool(params.get("strict", True))

            # 1. 定位并加载配置文件（<项目根目录>/conf/config.ini）
            resolved_path = self._resolve_config_path(config_path_input)
            self._load_ini_file(resolved_path)

            # 2. 构建查找索引
            sections_map, flat_map = self._build_lookup_maps()

            if target_section and target_section not in sections_map:
                return {
                    "status": False,
                    "msg": f"配置文件中未找到指定的节 [{target_section}]",
                    "data": None,
                }

            # 3. 确定待提取的目标参数列表
            extracted_values: Dict[str, Any] = {}
            missing_keys: List[str] = []

            # 场景 A：读取全部（或指定 section 下的全部）参数
            if target_keys is None or target_keys == "*":
                if target_section:
                    extracted_values = dict(sections_map[target_section])
                else:
                    for sec_items in sections_map.values():
                        extracted_values.update(sec_items)
            else:
                # 统一标准化为列表处理
                if isinstance(target_keys, str):
                    key_list = [target_keys.strip()] if target_keys.strip() else []
                elif isinstance(target_keys, (list, tuple, set)):
                    key_list = [str(k).strip() for k in target_keys if str(k).strip()]
                else:
                    return {
                        "status": False,
                        "msg": f"target_keys 类型不支持: {type(target_keys).__name__}，请传入 str 或 list",
                        "data": None,
                    }

                if not key_list:
                    return {"status": False, "msg": "target_keys 不能为空", "data": None}

                # 场景 B：逐一匹配目标参数
                for key in key_list:
                    if target_section:
                        sec_dict = sections_map[target_section]
                        if key in sec_dict:
                            extracted_values[key] = sec_dict[key]
                        else:
                            missing_keys.append(f"{target_section}.{key}")
                            extracted_values[key] = None
                    else:
                        if key in flat_map:
                            extracted_values[key] = flat_map[key]
                        else:
                            missing_keys.append(key)
                            extracted_values[key] = None

            # 4. 严格模式下校验是否存在缺失项
            if strict and missing_keys:
                return {
                    "status": False,
                    "msg": f"配置文件中缺少以下目标参数: {', '.join(missing_keys)}",
                    "data": None,
                }

            return {
                "status": True,
                "msg": f"成功读取 {len(extracted_values)} 项配置参数",
                "data": {
                    "values": extracted_values,
                    "config_path": str(resolved_path),
                    "sections": sections_map,
                },
            }

        except Exception as e:
            return {"status": False, "msg": f"读取配置文件异常: {str(e)}", "data": None}


def start_task(params: dict) -> dict:
    """RPA 平台标准入口函数"""
    reader = ConfigReader()
    return reader.execute(params)


if __name__ == "__main__":
    # 本地自测示例
    test_res = start_task({"target_keys": ["adsr_path", "interface_dir"], "strict": False})
    print(test_res)