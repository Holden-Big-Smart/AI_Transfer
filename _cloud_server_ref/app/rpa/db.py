# -*- coding: utf-8 -*-
"""RPA 自动化工作台 SQLite 建表与幂等迁移模块（Python 3.8 兼容，纯标准库）。"""

import sqlite3


def init_rpa_tables(conn: sqlite3.Connection) -> None:
    """幂等初始化 rpa_* 相关表结构及索引（含 Phase 3 知识库预留表）。"""
    cursor = conn.cursor()

    # 1. RPA 项目主表
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS rpa_projects (
            id TEXT PRIMARY KEY,
            owner_user_id TEXT NOT NULL,
            owner_name TEXT NOT NULL DEFAULT '',
            name TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            pro_dir TEXT NOT NULL DEFAULT 'D:/RPA/Project/default',
            stage TEXT NOT NULL DEFAULT 'requirements',
            agy_conversation_id TEXT NOT NULL DEFAULT '',
            requirements_ledger_json TEXT NOT NULL DEFAULT '{}',
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    # 2. 双层参数账本（config_ini / cloud_var / node_ptag / self_var）
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS rpa_configs (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            kind TEXT NOT NULL,
            section TEXT NOT NULL DEFAULT '',
            key_name TEXT NOT NULL,
            default_value TEXT NOT NULL DEFAULT '',
            var_type TEXT NOT NULL DEFAULT 'string',
            description TEXT NOT NULL DEFAULT '',
            updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(project_id, kind, section, key_name)
        )
        """
    )

    # 3. 标准 5 层子流程与 Flow IR 表
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS rpa_subflows (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            layer_code TEXT NOT NULL,
            name TEXT NOT NULL,
            sort_order INTEGER NOT NULL DEFAULT 0,
            flow_ir_json TEXT NOT NULL DEFAULT '{}',
            acceptance_status TEXT NOT NULL DEFAULT 'draft',
            updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    # 4. 项目级 Python 模块表（modules/*.py）
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS rpa_modules (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            filename TEXT NOT NULL,
            summary TEXT NOT NULL DEFAULT '',
            code TEXT NOT NULL DEFAULT '',
            updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(project_id, filename)
        )
        """
    )

    # 5. 项目 UIA 元素库（Phase 4 对接 DCM_RemoteAgent Capture Mode）
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS rpa_ui_elements (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            name TEXT NOT NULL,
            process_name TEXT NOT NULL DEFAULT '',
            window_class TEXT NOT NULL DEFAULT '',
            window_title TEXT NOT NULL DEFAULT '',
            control_path_json TEXT NOT NULL DEFAULT '[]',
            notes TEXT NOT NULL DEFAULT '',
            updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    # 6. RPA 工作台项目对话记录表
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS rpa_messages (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            stage TEXT NOT NULL DEFAULT 'development',
            role TEXT NOT NULL,
            content TEXT NOT NULL DEFAULT '',
            meta_json TEXT NOT NULL DEFAULT '{}',
            seq_no INTEGER NOT NULL DEFAULT 0,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    # 7. Phase 3 预留：RPA 知识库资产与版本表（L1~L4）
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS rpa_kb_assets (
            id TEXT PRIMARY KEY,
            layer TEXT NOT NULL,
            name TEXT NOT NULL,
            summary TEXT NOT NULL DEFAULT '',
            tags_json TEXT NOT NULL DEFAULT '[]',
            content_json TEXT NOT NULL DEFAULT '{}',
            status TEXT NOT NULL DEFAULT 'draft',
            use_count INTEGER NOT NULL DEFAULT 0,
            current_version TEXT NOT NULL DEFAULT '1.0',
            owner_user_id TEXT NOT NULL DEFAULT '',
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS rpa_kb_versions (
            id TEXT PRIMARY KEY,
            asset_id TEXT NOT NULL,
            version TEXT NOT NULL,
            changelog TEXT NOT NULL DEFAULT '',
            content_json TEXT NOT NULL DEFAULT '{}',
            author_user_id TEXT NOT NULL DEFAULT '',
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    # 8. 自定义外部模型 API 提供商表（首次写入后持久化保存，用于直连或编排器指挥/执行）
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS rpa_model_providers (
            id TEXT PRIMARY KEY,
            owner_user_id TEXT NOT NULL,
            name TEXT NOT NULL,
            protocol TEXT NOT NULL DEFAULT 'openai',
            base_url TEXT NOT NULL,
            api_key TEXT NOT NULL,
            model_id TEXT NOT NULL,
            role_hint TEXT NOT NULL DEFAULT 'any',
            extra_headers_json TEXT NOT NULL DEFAULT '{}',
            enabled INTEGER NOT NULL DEFAULT 1,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    # 9. 对话级项目快照表（支持一键撤销/还原主画布、全部子流程、模块与参数账本）
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS rpa_project_snapshots (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            message_id TEXT NOT NULL DEFAULT '',
            kind TEXT NOT NULL DEFAULT 'before_ai_apply',
            label TEXT NOT NULL DEFAULT '',
            snapshot_json TEXT NOT NULL,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    # 10. M3 实机试跑与 ReAct 闭环运行记录表
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS rpa_run_records (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            agent_id TEXT NOT NULL DEFAULT '',
            entry_flow TEXT NOT NULL DEFAULT 'Main',
            autonomy_mode TEXT NOT NULL DEFAULT 'segmented',
            round_no INTEGER NOT NULL DEFAULT 1,
            status TEXT NOT NULL DEFAULT 'error',
            returncode INTEGER NOT NULL DEFAULT -1,
            last_step_json TEXT NOT NULL DEFAULT '{}',
            stdout_text TEXT NOT NULL DEFAULT '',
            stderr_text TEXT NOT NULL DEFAULT '',
            traceback_text TEXT NOT NULL DEFAULT '',
            screenshot_b64 TEXT NOT NULL DEFAULT '',
            evidence_files_json TEXT NOT NULL DEFAULT '[]',
            main_py_excerpt TEXT NOT NULL DEFAULT '',
            duration_ms REAL NOT NULL DEFAULT 0,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    # 11. M4 SIT 自动化测试与实机取证归档表
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS rpa_sit_executions (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            agent_id TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'passed',
            total_cases INTEGER NOT NULL DEFAULT 0,
            passed_cases INTEGER NOT NULL DEFAULT 0,
            failed_cases INTEGER NOT NULL DEFAULT 0,
            blocked_cases INTEGER NOT NULL DEFAULT 0,
            results_json TEXT NOT NULL DEFAULT '[]',
            evidence_json TEXT NOT NULL DEFAULT '{}',
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    # 12. M5 可扩展官方参考知识库与索引切片表（APAStudio 手册 + ubpa SDK 等）
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS rpa_ref_docs (
            id TEXT PRIMARY KEY,
            source_key TEXT NOT NULL UNIQUE,
            title TEXT NOT NULL,
            doc_type TEXT NOT NULL DEFAULT 'docx_manual',
            version TEXT NOT NULL DEFAULT '1.0',
            chunk_count INTEGER NOT NULL DEFAULT 0,
            total_chars INTEGER NOT NULL DEFAULT 0,
            updated_by TEXT NOT NULL DEFAULT '',
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS rpa_ref_chunks (
            id TEXT PRIMARY KEY,
            doc_id TEXT NOT NULL,
            source_key TEXT NOT NULL,
            doc_type TEXT NOT NULL DEFAULT 'docx_manual',
            section_path TEXT NOT NULL DEFAULT '',
            title TEXT NOT NULL DEFAULT '',
            content TEXT NOT NULL DEFAULT '',
            keywords TEXT NOT NULL DEFAULT '',
            token_est INTEGER NOT NULL DEFAULT 0,
            sort_order INTEGER NOT NULL DEFAULT 0
        )
        """
    )

    # 常用查询索引
    for idx_sql in (
        "CREATE INDEX IF NOT EXISTS idx_rpa_projects_owner ON rpa_projects(owner_user_id, updated_at DESC)",
        "CREATE INDEX IF NOT EXISTS idx_rpa_configs_proj ON rpa_configs(project_id, kind)",
        "CREATE INDEX IF NOT EXISTS idx_rpa_subflows_proj ON rpa_subflows(project_id, sort_order ASC)",
        "CREATE INDEX IF NOT EXISTS idx_rpa_modules_proj ON rpa_modules(project_id, filename)",
        "CREATE INDEX IF NOT EXISTS idx_rpa_ui_elements_proj ON rpa_ui_elements(project_id)",
        "CREATE INDEX IF NOT EXISTS idx_rpa_messages_proj ON rpa_messages(project_id, seq_no ASC)",
        "CREATE INDEX IF NOT EXISTS idx_rpa_kb_versions_asset ON rpa_kb_versions(asset_id, created_at DESC)",
        "CREATE INDEX IF NOT EXISTS idx_rpa_kb_assets_layer_status ON rpa_kb_assets(layer, status, updated_at DESC)",
        "CREATE INDEX IF NOT EXISTS idx_rpa_model_providers_owner ON rpa_model_providers(owner_user_id, enabled, updated_at DESC)",
        "CREATE INDEX IF NOT EXISTS idx_rpa_snapshots_proj ON rpa_project_snapshots(project_id, created_at DESC)",
        "CREATE INDEX IF NOT EXISTS idx_rpa_run_records_proj ON rpa_run_records(project_id, created_at DESC)",
        "CREATE INDEX IF NOT EXISTS idx_rpa_sit_exec_proj ON rpa_sit_executions(project_id, created_at DESC)",
        "CREATE INDEX IF NOT EXISTS idx_rpa_ref_chunks_doc ON rpa_ref_chunks(doc_id, sort_order ASC)",
        "CREATE INDEX IF NOT EXISTS idx_rpa_ref_chunks_src ON rpa_ref_chunks(source_key)",
    ):
        cursor.execute(idx_sql)

    # 幂等增量列迁移：支持 Main 主编排画布、子流程入出参契约、M2 环境探测与 M3 自主模式开关
    for alter_sql in (
        "ALTER TABLE rpa_projects ADD COLUMN main_flow_json TEXT NOT NULL DEFAULT '{}'",
        "ALTER TABLE rpa_projects ADD COLUMN env_probe_report_json TEXT NOT NULL DEFAULT '{}'",
        "ALTER TABLE rpa_projects ADD COLUMN target_agent_id TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE rpa_projects ADD COLUMN autonomy_mode TEXT NOT NULL DEFAULT 'segmented'",
        "ALTER TABLE rpa_projects ADD COLUMN config_filename TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE rpa_projects ADD COLUMN run_engine TEXT NOT NULL DEFAULT 'studio'",
        "ALTER TABLE rpa_projects ADD COLUMN studio_reload_mode TEXT NOT NULL DEFAULT 'manual_prompt'",
        "ALTER TABLE rpa_subflows ADD COLUMN description TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE rpa_subflows ADD COLUMN inputs_json TEXT NOT NULL DEFAULT '[]'",
        "ALTER TABLE rpa_subflows ADD COLUMN outputs_json TEXT NOT NULL DEFAULT '[]'",
        "ALTER TABLE rpa_run_records ADD COLUMN main_py_excerpt TEXT NOT NULL DEFAULT ''",
    ):
        try:
            cursor.execute(alter_sql)
        except sqlite3.OperationalError:
            pass

    # 幂等规范历史子流程命名：禁止数字开头，自动补齐 sf_ 前缀
    try:
        cursor.execute(
            "UPDATE rpa_subflows SET name = 'sf_' || name WHERE name GLOB '[0-9]*'"
        )
    except sqlite3.OperationalError:
        pass

    # 幂等写入内置 L5 艺赛旗高频组件契约种子卡
    try:
        from app.rpa.kb_engine import seed_builtin_l5_kb_assets

        seed_builtin_l5_kb_assets(conn)
    except Exception:
        pass

    # 幂等写入内置官方手册（APAStudio_2026.1.0）与 ubpa SDK（210 模块）参考知识库种子
    try:
        from app.rpa.ref_knowledge import seed_builtin_ref_docs

        seed_builtin_ref_docs(conn)
    except Exception:
        pass
