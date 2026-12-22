import logging
from typing import Any, Dict, List, Optional
from core.db.base import DatabaseConnection
from core.pii_guard import redact_pii

logger = logging.getLogger(__name__)


class AuditRepository:
    """Репозиторий журнала аудита доступа к ПДн и критических действий (152-ФЗ)."""

    def __init__(self, db: DatabaseConnection):
        self.db = db

    def log_event(
        self,
        tenant_slug: str,
        actor_user_id: Optional[int],
        actor_username: str,
        actor_role: str,
        action: str,
        target_type: str = "",
        target_id: str = "",
        ip_address: str = "",
        status_code: int = 200,
        details: str = "",
    ) -> int:
        """Записывает событие аудита с обязательной редакцией ПДн в полях target_id/details."""
        safe_target_id = redact_pii(str(target_id or ""))[:200]
        safe_details = redact_pii(str(details or ""))[:1000]
        with self.db.connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO audit_logs (
                    tenant_slug, actor_user_id, actor_username, actor_role,
                    action, target_type, target_id, ip_address, status_code, details
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(tenant_slug or "gladkaya")[:64],
                    actor_user_id,
                    str(actor_username or "")[:120],
                    str(actor_role or "")[:64],
                    str(action)[:120],
                    str(target_type or "")[:64],
                    safe_target_id,
                    str(ip_address or "")[:64],
                    int(status_code),
                    safe_details,
                ),
            )
            conn.commit()
            return int(cursor.lastrowid or 0)

    def list_events(
        self,
        tenant_slug: Optional[str] = None,
        action: Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> List[Dict[str, Any]]:
        """Возвращает записи журнала аудита от новых к старым."""
        clauses = []
        params: List[Any] = []
        if tenant_slug:
            clauses.append("tenant_slug = ?")
            params.append(tenant_slug)
        if action:
            clauses.append("action = ?")
            params.append(action)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = (
            f"SELECT id, tenant_slug, actor_user_id, actor_username, actor_role, "
            f"action, target_type, target_id, ip_address, status_code, details, created_at "
            f"FROM audit_logs {where_sql} ORDER BY id DESC LIMIT ? OFFSET ?"
        )
        params.extend([max(1, min(int(limit), 500)), max(0, int(offset))])

        with self.db.connect() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
            return [dict(r) for r in rows]

    def purge_older_than(self, days: int) -> int:
        """Удаляет записи аудита старше указанного количества дней."""
        safe_days = max(1, int(days))
        with self.db.connect() as conn:
            cursor = conn.execute(
                "DELETE FROM audit_logs WHERE created_at < datetime('now', ?)",
                (f"-{safe_days} days",),
            )
            conn.commit()
            return int(cursor.rowcount or 0)
