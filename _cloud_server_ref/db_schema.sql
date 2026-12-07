CREATE TABLE users (
        id TEXT PRIMARY KEY,
        username TEXT UNIQUE NOT NULL,
        name TEXT NOT NULL,
        password_hash TEXT NOT NULL,
        role TEXT NOT NULL,
        must_change_password BOOLEAN NOT NULL DEFAULT 0,
        allowed_projects TEXT NOT NULL,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP
    , theme TEXT NOT NULL DEFAULT 'dark', note_auto_save BOOLEAN NOT NULL DEFAULT 0, avatar_url TEXT, note_toolbar_collapsed BOOLEAN NOT NULL DEFAULT 0);

CREATE TABLE file_shares (
        file_path TEXT NOT NULL,
        shared_user_id TEXT NOT NULL,
        PRIMARY KEY (file_path, shared_user_id)
    );

CREATE TABLE audit_logs (
        id TEXT PRIMARY KEY,
        timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
        operator_name TEXT NOT NULL,
        operator_username TEXT NOT NULL,
        action TEXT NOT NULL,
        target_name TEXT NOT NULL,
        details TEXT
    );

CREATE TABLE file_owners (
        file_path TEXT PRIMARY KEY,
        owner_id TEXT NOT NULL
    );

CREATE TABLE note_folders (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL,
        name TEXT NOT NULL,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP
    );

CREATE TABLE notes (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL,
        folder_id TEXT,
        title TEXT NOT NULL,
        content TEXT NOT NULL DEFAULT '',
        code_pages TEXT NOT NULL DEFAULT '[]',
        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
    , is_public BOOLEAN NOT NULL DEFAULT 0, author_name TEXT NOT NULL DEFAULT '', revision INTEGER NOT NULL DEFAULT 1);

CREATE TABLE ai_sessions (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL,
        project_name TEXT NOT NULL,
        title TEXT NOT NULL,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
    );

CREATE TABLE ai_messages (
        id TEXT PRIMARY KEY,
        session_id TEXT NOT NULL,
        user_id TEXT NOT NULL,
        role TEXT NOT NULL,
        content TEXT NOT NULL DEFAULT '',
        meta_json TEXT NOT NULL DEFAULT '{}',
        seq_no INTEGER NOT NULL DEFAULT 0,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP
    );

CREATE TABLE ai_projects (
        project_name TEXT PRIMARY KEY,
        owner_user_id TEXT NOT NULL,
        owner_name TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'active',
        recycled_path TEXT,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
    );

CREATE TABLE custom_themes (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                base_mode TEXT NOT NULL DEFAULT 'dark',
                colors_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            , logo_json TEXT NOT NULL DEFAULT '{}', active_in_menu INTEGER NOT NULL DEFAULT 1);

CREATE TABLE note_shares (
                note_id TEXT NOT NULL,
                user_id TEXT NOT NULL,
                permission TEXT NOT NULL DEFAULT 'read',
                updated_at TEXT NOT NULL,
                PRIMARY KEY (note_id, user_id)
            );

CREATE TABLE note_snapshots (
                id TEXT PRIMARY KEY,
                note_id TEXT NOT NULL,
                user_id TEXT NOT NULL,
                author_name TEXT NOT NULL DEFAULT '',
                message TEXT NOT NULL DEFAULT '',
                title TEXT NOT NULL DEFAULT '',
                code_pages TEXT NOT NULL DEFAULT '[]',
                revision INTEGER NOT NULL DEFAULT 1,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );

CREATE INDEX idx_note_snapshots_note_id ON note_snapshots(note_id, created_at DESC);
