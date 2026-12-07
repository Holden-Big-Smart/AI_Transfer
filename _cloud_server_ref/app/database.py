import sqlite3
from app.config import BASE_DIR
from app.rpa.db import init_rpa_tables

DB_PATH = BASE_DIR / "netdisk.db"


def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 30000;")
    conn.execute("PRAGMA synchronous = NORMAL;")
    return conn


def init_db():
    conn = get_db()
    conn.execute("PRAGMA journal_mode=WAL;")
    cursor = conn.cursor()

    # 1. 用户表
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS users (
        id TEXT PRIMARY KEY,
        username TEXT UNIQUE NOT NULL,
        name TEXT NOT NULL,
        password_hash TEXT NOT NULL,
        role TEXT NOT NULL,
        must_change_password BOOLEAN NOT NULL DEFAULT 0,
        allowed_projects TEXT NOT NULL,
        theme TEXT NOT NULL DEFAULT 'dark',
        note_auto_save BOOLEAN NOT NULL DEFAULT 0,
        note_toolbar_collapsed BOOLEAN NOT NULL DEFAULT 0,
        avatar_url TEXT,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP
    )
    ''')

    for alter_sql in (
        "ALTER TABLE users ADD COLUMN theme TEXT NOT NULL DEFAULT 'dark'",
        "ALTER TABLE users ADD COLUMN note_auto_save BOOLEAN NOT NULL DEFAULT 0",
        "ALTER TABLE users ADD COLUMN note_toolbar_collapsed BOOLEAN NOT NULL DEFAULT 0",
        "ALTER TABLE users ADD COLUMN avatar_url TEXT",
    ):
        try:
            cursor.execute(alter_sql)
        except sqlite3.OperationalError:
            pass

    # 2. 公共文件归属人记录表
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS file_owners (
        file_path TEXT PRIMARY KEY,
        owner_id TEXT NOT NULL
    )
    ''')

    # 3. 公共文件定向共享关系表
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS file_shares (
        file_path TEXT NOT NULL,
        shared_user_id TEXT NOT NULL,
        PRIMARY KEY (file_path, shared_user_id)
    )
    ''')

    # 4. 公共空间审计操作日志表
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS audit_logs (
        id TEXT PRIMARY KEY,
        timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
        operator_name TEXT NOT NULL,
        operator_username TEXT NOT NULL,
        action TEXT NOT NULL,
        target_name TEXT NOT NULL,
        details TEXT
    )
    ''')

    # 5. 笔记文件夹表
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS note_folders (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL,
        name TEXT NOT NULL,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP
    )
    ''')

    # 6. 笔记内容表（新增 revision 乐观锁版本号）
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS notes (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL,
        folder_id TEXT,
        title TEXT NOT NULL,
        content TEXT NOT NULL DEFAULT '',
        code_pages TEXT NOT NULL DEFAULT '[]',
        is_public BOOLEAN NOT NULL DEFAULT 0,
        author_name TEXT NOT NULL DEFAULT '',
        revision INTEGER NOT NULL DEFAULT 1,
        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
    )
    ''')

    for alter_sql in (
        "ALTER TABLE notes ADD COLUMN is_public BOOLEAN NOT NULL DEFAULT 0",
        "ALTER TABLE notes ADD COLUMN author_name TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE notes ADD COLUMN revision INTEGER NOT NULL DEFAULT 1",
    ):
        try:
            cursor.execute(alter_sql)
        except sqlite3.OperationalError:
            pass

    # 6b. 笔记版本快照表（支持 Git 式手动提交与冲突恢复）
    cursor.execute('''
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
    ''')
    cursor.execute(
        "CREATE INDEX IF NOT EXISTS idx_note_snapshots_note_id ON note_snapshots(note_id, created_at DESC)"
    )

    # 7. AI 助手会话表
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS ai_sessions (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL,
        project_name TEXT NOT NULL,
        title TEXT NOT NULL,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
    )
    ''')

    # 8. AI 助手消息表
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS ai_messages (
        id TEXT PRIMARY KEY,
        session_id TEXT NOT NULL,
        user_id TEXT NOT NULL,
        role TEXT NOT NULL,
        content TEXT NOT NULL DEFAULT '',
        meta_json TEXT NOT NULL DEFAULT '{}',
        seq_no INTEGER NOT NULL DEFAULT 0,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP
    )
    ''')

    # 9. AI 项目元信息表
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS ai_projects (
        project_name TEXT PRIMARY KEY,
        owner_user_id TEXT NOT NULL,
        owner_name TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'active',
        recycled_path TEXT,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
    )
    ''')

    # 10. RPA 自动化工作台核心表（含 Phase 3 知识库预留）
    init_rpa_tables(conn)

    conn.commit()
    conn.close()
