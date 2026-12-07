import uuid
from typing import Optional
from fastapi import APIRouter, Depends
from app.database import get_db
from app.utils.security import require_admin

router = APIRouter(prefix="/api/audit", tags=["Audit"])

def record_audit_log(operator_name: str, operator_username: str, action: str, target_name: str, details: Optional[str] = None):
    conn = get_db()
    cursor = conn.cursor()
    log_id = f"log_{uuid.uuid4().hex[:8]}"
    cursor.execute('''
    INSERT INTO audit_logs (id, operator_name, operator_username, action, target_name, details)
    VALUES (?, ?, ?, ?, ?, ?)
    ''', (log_id, operator_name, operator_username, action, target_name, details))
    conn.commit()
    conn.close()

@router.get("/logs")
def get_audit_logs(_: dict = Depends(require_admin)):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT id, timestamp, operator_name, operator_username, action, target_name, details FROM audit_logs ORDER BY timestamp DESC LIMIT 200")
    rows = cursor.fetchall()
    conn.close()
    return [dict(r) for r in rows]
