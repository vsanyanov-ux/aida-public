"""
Модуль api/admin.py — фасадный роутер администрирования.
Объединяет специализированные суб-роутеры:
- api/system.py (системный мониторинг VPS, Uptime Kuma, дебаг)
- api/kb.py (управление базой знаний и системными промптами)
- api/crm.py (CRUD клиентов и записей на приём)
- api/reactivation.py (кампании реактивации, чат оператора, пауза ИИ)
"""

from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from api.dependencies import verify_crm_auth
from core.audit import record_audit_event
from core.tenant import enforce_target_store, enforce_user_business_type, is_admin_user
from services.retention_service import run_retention_cleanup

# Импорт специализированных суб-роутеров
from api.system import router as system_router
from api.kb import router as kb_router, SaveFileRequest
from api.crm import (
    router as crm_router,
    BookingCreateRequest,
    BookingStatusRequest,
    BookingAmountUpdateRequest,
    ClientCreateRequest,
    ClientUpdateRequest
)
from api.reactivation import (
    router as reactivation_router,
    StartReactivationRequest,
    SendMessageRequest,
    ExportRequest,
    RecordReactivationOrderRequest,
    LaunchCampaignRequest,
    load_salon_clients,
    has_deposit,
    get_client_cosmetic_data,
    generate_personalized_message_salon,
    find_matching_sessions,
    find_target_session,
    determine_client_status,
    get_reactivated_phones,
    DEFAULT_RETENTION_DAYS
)
from api.models import router as models_router

# Главный роутер админки, объединяющий все разделы
router = APIRouter(dependencies=[Depends(verify_crm_auth)])

router.include_router(system_router)
router.include_router(kb_router)
router.include_router(crm_router)
router.include_router(reactivation_router)
router.include_router(models_router)


@router.get("/admin/audit-logs")
async def get_audit_logs_endpoint(
    business_type: Optional[str] = Query(None),
    action: Optional[str] = Query(None),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    current_user: dict = Depends(verify_crm_auth),
):
    """Возвращает журнал доступа к ПДн и критических действий (только для admin)."""
    if not is_admin_user(current_user):
        raise HTTPException(status_code=403, detail="Журнал аудита доступен только администратору.")
    b_type = enforce_user_business_type(current_user, business_type)
    target_store = enforce_target_store(current_user, b_type)
    events = target_store.audit.list_events(
        tenant_slug=b_type,
        action=action,
        limit=limit,
        offset=offset,
    )
    return {"status": "ok", "business_type": b_type, "events": events}


@router.post("/admin/retention/run")
async def trigger_retention_cleanup_endpoint(
    request: Request,
    retention_days: Optional[int] = Query(None, ge=7, le=3650),
    current_user: dict = Depends(verify_crm_auth),
):
    """Запускает политику ретеншна (152-ФЗ) вручную (только для admin)."""
    if not is_admin_user(current_user):
        raise HTTPException(status_code=403, detail="Управление политикой ретеншна доступно только администратору.")
    summary = run_retention_cleanup(retention_days=retention_days)
    record_audit_event(
        None,
        current_user,
        "retention.run",
        target_type="retention",
        details=f"days={summary.get('retention_days')}",
        request=request,
    )
    return {"status": "ok", "summary": summary}

__all__ = [
    "router",
    "system_router",
    "kb_router",
    "crm_router",
    "reactivation_router",
    "SaveFileRequest",
    "StartReactivationRequest",
    "SendMessageRequest",
    "ExportRequest",
    "RecordReactivationOrderRequest",
    "LaunchCampaignRequest",
    "BookingCreateRequest",
    "BookingStatusRequest",
    "ClientCreateRequest",
    "ClientUpdateRequest",
    "load_salon_clients",
    "has_deposit",
    "get_client_cosmetic_data",
    "generate_personalized_message_salon",
    "find_matching_sessions",
    "find_target_session",
    "determine_client_status",
    "get_reactivated_phones",
    "DEFAULT_RETENTION_DAYS"
]