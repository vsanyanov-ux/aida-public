import logging
from typing import Any, Dict, Optional
from fastapi import Request

from core.db.store import get_store
from core.tenant import resolve_business_type

logger = logging.getLogger("ai_admin.audit")


def record_audit_event(
    business_type: Optional[str],
    current_user: Optional[Dict[str, Any]],
    action: str,
    target_type: str = "",
    target_id: Any = "",
    request: Optional[Request] = None,
    status_code: int = 200,
    details: str = "",
) -> None:
    """
    Безопасно фиксирует событие доступа к ПДн или критического действия в журнале аудита тенанта.
    Никогда не прерывает основной HTTP-запрос при ошибке записи.
    """
    try:
        slug = resolve_business_type(current_user=current_user, business_type=business_type)
        actor = current_user or {}
        actor_user_id = actor.get("user_id") if actor.get("user_id") is not None else actor.get("id")
        actor_username = str(actor.get("username") or "anonymous")
        actor_role = str(actor.get("role") or "anonymous")
        ip_address = request.client.host if (request and request.client) else ""

        target_store = get_store(slug)
        target_store.audit.log_event(
            tenant_slug=slug,
            actor_user_id=actor_user_id,
            actor_username=actor_username,
            actor_role=actor_role,
            action=action,
            target_type=target_type,
            target_id=str(target_id or ""),
            ip_address=ip_address,
            status_code=status_code,
            details=details,
        )
    except Exception as exc:
        logger.warning(f"[Audit] Failed to record audit event '{action}': {exc}")
