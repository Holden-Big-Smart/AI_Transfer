import json
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.database import init_db, get_db
from app.config import STORAGE_DIR, USERS_DIR, PUBLIC_DIR, RECYCLE_DIR, CHUNKS_DIR
from app.routers import admin_governance, themes, screen, auth, files, audit, notes, ai, rpa
from app.utils.security import hash_password

app = FastAPI(title="AI Copilot & Netdisk Service", version="1.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

def ensure_default_admin():
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT id FROM users WHERE username = 'admin'")
    if not cursor.fetchone():
        admin_id = "u_admin"
        default_pwd_hash = hash_password("admin123")
        allowed_projects = json.dumps(["南方电网", "Cyber_EcoTank", "通用公用库"], ensure_ascii=False)
        cursor.execute('''
        INSERT INTO users (id, username, name, password_hash, role, must_change_password, allowed_projects)
        VALUES (?, 'admin', '超级管理员', ?, 'admin', 0, ?)
        ''', (admin_id, default_pwd_hash, allowed_projects))
        conn.commit()
        (USERS_DIR / admin_id).mkdir(parents=True, exist_ok=True)
        print("⚡ 已初始化默认管理员账号: admin / admin123")
    conn.close()

@app.on_event("startup")
def startup_event():
    init_db()
    for d in [STORAGE_DIR, USERS_DIR, PUBLIC_DIR, RECYCLE_DIR, CHUNKS_DIR]:
        d.mkdir(parents=True, exist_ok=True)
    ensure_default_admin()
    print("✅ 系统存储目录与默认账号状态就绪")

app.include_router(auth.router)
app.include_router(files.router)
app.include_router(audit.router)
app.include_router(notes.router)
app.include_router(screen.router)
app.include_router(ai.router)
app.include_router(themes.router)
app.include_router(admin_governance.router)
app.include_router(rpa.router)
app.include_router(rpa.ws_alias_router)

@app.get("/api/health")
def health_check():
    return {"status": "ok", "service": "FastAPI Netdisk Server", "code": 200}
