import asyncio
import logging
import os
from typing import Any, Dict, Optional

from core.db.store import SQLiteStore, get_store
from core.tenant import get_all_tenants

logger = logging.getLogger("ai_admin.retention")


def get_data_retention_days() -> int:
    """Возвращает срок хранения диалогов/логов по 152-ФЗ из DATA_RETENTION_DAYS (минимум 7 дней)."""
    raw = os.getenv("DATA_RETENTION_DAYS", "180").strip()
    try:
        return max(7, int(raw))
    except ValueError:
        return 180


def cleanup_store_retention(
    target_store: SQLiteStore,
    retention_days: int,
    audit_retention_days: Optional[int] = None,
) -> Dict[str, int]:
    """Удаляет устаревшие диалоги, сессии, непромоученный фидбек и старый аудит в одной БД."""
    safe_days = max(7, int(retention_days))
    safe_audit_days = max(safe_days, int(audit_retention_days or 365))
    cutoff_expr = f"-{safe_days} days"

    deleted_sessions = 0
    deleted_dialog_logs = 0
    deleted_feedback = 0

    with target_store.db.connect() as conn:
        cur = conn.execute(
            "DELETE FROM sessions WHERE updated_at IS NOT NULL AND updated_at < datetime('now', ?)",
            (cutoff_expr,),
        )
        deleted_sessions = int(cur.rowcount or 0)

        cur = conn.execute(
            "DELETE FROM dialog_logs WHERE created_at IS NOT NULL AND created_at < datetime('now', ?)",
            (cutoff_expr,),
        )
        deleted_dialog_logs = int(cur.rowcount or 0)

        cur = conn.execute(
            """
            DELETE FROM dialog_feedback
            WHERE is_promoted_to_few_shot = 0
              AND created_at IS NOT NULL
              AND created_at < datetime('now', ?)
            """,
            (cutoff_expr,),
        )
        deleted_feedback = int(cur.rowcount or 0)
        conn.commit()

    deleted_audit = target_store.audit.purge_older_than(safe_audit_days)
    return {
        "sessions_deleted": deleted_sessions,
        "dialog_logs_deleted": deleted_dialog_logs,
        "feedback_deleted": deleted_feedback,
        "audit_logs_deleted": deleted_audit,
    }


def run_retention_cleanup(retention_days: Optional[int] = None) -> Dict[str, Any]:
    """Запускает ретеншн-очистку по всем зарегистрированным хранилищам тенантов."""
    days = max(7, int(retention_days)) if retention_days is not None else get_data_retention_days()
    audit_days = max(days, 365)

    seen_dbs = set()
    per_tenant: Dict[str, Dict[str, int]] = {}

    for slug in get_all_tenants().keys():
        try:
            tenant_store = get_store(slug)
            db_key = os.path.abspath(str(tenant_store.db_path))
            if db_key in seen_dbs:
                continue
            seen_dbs.add(db_key)
            per_tenant[slug] = cleanup_store_retention(tenant_store, days, audit_days)
        except Exception as exc:
            logger.warning(f"[Retention] Ошибка очистки для тенанта '{slug}': {exc}")

    return {
        "retention_days": days,
        "audit_retention_days": audit_days,
        "tenants": per_tenant,
    }


async def retention_loop(interval_seconds: int = 86400) -> None:
    """Фоновый цикл периодической очистки устаревших данных (152-ФЗ)."""
    while True:
        try:
            summary = await asyncio.to_thread(run_retention_cleanup)
            logger.info(f"[Retention] Плановая очистка завершена: {summary}")
        except Exception as exc:
            logger.error(f"[Retention] Ошибка в цикле ретеншна: {exc}")
        await asyncio.sleep(max(60, int(interval_seconds)))
