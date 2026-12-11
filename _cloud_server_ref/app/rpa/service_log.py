# -*- coding: utf-8 -*-
"""云端 RPA 服务调用日志（JSONL 按日落盘 + 默认 1 天自动清理，Python 3.8 兼容）。"""

import datetime
import glob
import json
import os
import re
import threading
import time
from typing import Any, Dict, List, Optional

from app.config import STORAGE_DIR


_SENSITIVE_KEY_RE = re.compile(r"(?i)(token|password|passwd|secret|authorization|api_key)")
_SENSITIVE_VAL_RE = re.compile(r"(?i)(Bearer\s+)[A-Za-z0-9._\-]{8,}")


def _mask_sensitive(value: Any) -> Any:
    if isinstance(value, dict):
        masked: Dict[str, Any] = {}
        for k, v in value.items():
            ks = str(k)
            if _SENSITIVE_KEY_RE.search(ks):
                masked[ks] = "***"
            else:
                masked[ks] = _mask_sensitive(v)
        return masked
    if isinstance(value, list):
        return [_mask_sensitive(x) for x in value[:50]]
    if isinstance(value, str):
        return _SENSITIVE_VAL_RE.sub(r"\1***", value)[:1500]
    return value


class CloudServiceLogger:
    """按天滚动保存 RPA 后端与本地 agy 桥接的服务调用日志，默认保留 1 天。"""

    def __init__(self, log_dir: str, retention_days: int = 1) -> None:
        self.log_dir = os.path.abspath(log_dir)
        self.retention_days = max(1, int(retention_days or 1))
        self._lock = threading.Lock()
        self._last_prune_ts = 0.0
        os.makedirs(self.log_dir, exist_ok=True)
        self.prune_expired_logs()

    def _log_file_for_ts(self, ts_epoch: float) -> str:
        dt = datetime.datetime.fromtimestamp(ts_epoch)
        return os.path.join(self.log_dir, f"service_{dt.strftime('%Y-%m-%d')}.log")

    def prune_expired_logs(self, now_ts: Optional[float] = None) -> int:
        ref_ts = float(now_ts if now_ts is not None else time.time())
        cutoff_ts = ref_ts - float(self.retention_days) * 86400.0
        cutoff_date = datetime.datetime.fromtimestamp(cutoff_ts).date()
        pattern = os.path.join(self.log_dir, "service_*.log")
        removed = 0

        with self._lock:
            for path in glob.glob(pattern):
                bname = os.path.basename(path)
                is_expired = False
                m = re.match(r"^service_(\d{4}-\d{2}-\d{2})\.log$", bname)
                if m:
                    try:
                        file_date = datetime.datetime.strptime(m.group(1), "%Y-%m-%d").date()
                        if file_date < cutoff_date:
                            is_expired = True
                    except Exception:
                        pass
                try:
                    st = os.stat(path)
                    if st.st_mtime < cutoff_ts:
                        is_expired = True
                except OSError:
                    continue
                if is_expired:
                    try:
                        os.remove(path)
                        removed += 1
                    except OSError:
                        pass
            self._last_prune_ts = ref_ts
        return removed

    def log(
        self,
        service: str,
        action: str,
        status: str = "ok",
        level: str = "info",
        duration_ms: Optional[float] = None,
        detail: Optional[Any] = None,
        project_id: str = "",
        task_id: str = "",
        user_id: str = "",
        ts_epoch: Optional[float] = None,
    ) -> Dict[str, Any]:
        now_epoch = float(ts_epoch if ts_epoch is not None else time.time())
        if now_epoch - self._last_prune_ts >= 3600.0:
            self.prune_expired_logs(now_ts=now_epoch)

        dt_str = datetime.datetime.fromtimestamp(now_epoch).strftime("%Y-%m-%d %H:%M:%S")
        entry: Dict[str, Any] = {
            "ts": dt_str,
            "ts_epoch": round(now_epoch, 3),
            "service": str(service or "rpa_api"),
            "action": str(action or "unknown"),
            "status": str(status or "ok"),
            "level": str(level or "info"),
            "duration_ms": round(float(duration_ms), 1) if duration_ms is not None else None,
            "project_id": str(project_id or ""),
            "task_id": str(task_id or ""),
            "user_id": str(user_id or ""),
            "detail": _mask_sensitive(detail if detail is not None else {}),
        }
        line = json.dumps(entry, ensure_ascii=False)
        target_path = self._log_file_for_ts(now_epoch)
        with self._lock:
            os.makedirs(self.log_dir, exist_ok=True)
            with open(target_path, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        return entry

    def read_recent(
        self,
        limit: int = 200,
        service: str = "",
        status: str = "",
        q: str = "",
        project_id: str = "",
    ) -> Dict[str, Any]:
        self.prune_expired_logs()
        cap = max(1, min(1000, int(limit or 200)))
        svc_f = str(service or "").strip().lower()
        stat_f = str(status or "").strip().lower()
        q_f = str(q or "").strip().lower()
        proj_f = str(project_id or "").strip()

        pattern = os.path.join(self.log_dir, "service_*.log")
        files = sorted(glob.glob(pattern), reverse=True)
        items: List[Dict[str, Any]] = []

        with self._lock:
            for path in files:
                try:
                    with open(path, "r", encoding="utf-8", errors="replace") as fh:
                        lines = fh.readlines()
                except OSError:
                    continue
                for raw in reversed(lines):
                    raw_s = raw.strip()
                    if not raw_s:
                        continue
                    try:
                        obj = json.loads(raw_s)
                    except Exception:
                        continue
                    if not isinstance(obj, dict):
                        continue
                    if svc_f and str(obj.get("service") or "").lower() != svc_f:
                        continue
                    if stat_f and str(obj.get("status") or "").lower() != stat_f:
                        continue
                    if proj_f and str(obj.get("project_id") or "") != proj_f:
                        continue
                    if q_f:
                        if q_f not in json.dumps(obj, ensure_ascii=False).lower():
                            continue
                    items.append(obj)
                    if len(items) >= cap:
                        break
                if len(items) >= cap:
                    break

        return {
            "logs": items,
            "retention_days": self.retention_days,
            "log_files": [os.path.basename(f) for f in files],
        }

    def clear_all(self) -> int:
        pattern = os.path.join(self.log_dir, "service_*.log")
        removed = 0
        with self._lock:
            for path in glob.glob(pattern):
                try:
                    os.remove(path)
                    removed += 1
                except OSError:
                    pass
        return removed


def _resolve_retention_days() -> int:
    try:
        return max(1, int(os.environ.get("RPA_LOG_RETENTION_DAYS", "1") or "1"))
    except Exception:
        return 1


rpa_service_logger = CloudServiceLogger(
    log_dir=str(STORAGE_DIR / "rpa_logs"),
    retention_days=_resolve_retention_days(),
)


def log_service_event(
    service: str,
    action: str,
    status: str = "ok",
    level: str = "info",
    duration_ms: Optional[float] = None,
    detail: Optional[Any] = None,
    project_id: str = "",
    task_id: str = "",
    user_id: str = "",
) -> Dict[str, Any]:
    """记录单条云端/桥接服务调用日志（发生 IO 错误时静默容错不影响主流程）。"""
    try:
        return rpa_service_logger.log(
            service=service,
            action=action,
            status=status,
            level=level,
            duration_ms=duration_ms,
            detail=detail,
            project_id=project_id,
            task_id=task_id,
            user_id=user_id,
        )
    except Exception:
        return {}


def query_service_logs(
    limit: int = 200,
    service: str = "",
    status: str = "",
    q: str = "",
    project_id: str = "",
) -> Dict[str, Any]:
    return rpa_service_logger.read_recent(
        limit=limit,
        service=service,
        status=status,
        q=q,
        project_id=project_id,
    )


def clear_service_logs(expired_only: bool = False) -> Dict[str, Any]:
    if expired_only:
        removed = rpa_service_logger.prune_expired_logs()
    else:
        removed = rpa_service_logger.clear_all()
    return {
        "ok": True,
        "removed_files": removed,
        "retention_days": rpa_service_logger.retention_days,
    }
