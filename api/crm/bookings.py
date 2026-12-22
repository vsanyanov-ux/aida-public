# -*- coding: utf-8 -*-
"""Эндпоинты управления записями на приём (bookings) и ручными напоминаниями."""

import logging
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query

from api.crm.schemas import (
    BookingAmountUpdateRequest,
    BookingCreateRequest,
    BookingStatusRequest,
    BookingUpdateRequest,
)
from api.dependencies import verify_crm_auth
from core.errors import safe_internal_error
from core.tenant import enforce_target_store as resolve_target_store

logger = logging.getLogger("ai_admin")
router = APIRouter()


@router.get("/bookings")
async def get_bookings_endpoint(
    business_type: Optional[str] = Query(None),
    current_user: dict = Depends(verify_crm_auth),
):
    """Возвращает все записи клиентов из изолированной базы данных."""
    target_store = resolve_target_store(current_user, business_type)
    return target_store.get_all_bookings()


@router.post("/bookings")
async def create_booking_endpoint(
    req: BookingCreateRequest,
    current_user: dict = Depends(verify_crm_auth),
):
    """Создает новую запись на приём в целевой базе данных."""
    target_store = resolve_target_store(current_user, req.business_type)
    booking_id = target_store.add_booking(
        client_name=req.client_name,
        client_phone=req.client_phone,
        service_name=req.service_name,
        booking_date=req.booking_date,
        booking_time=req.booking_time,
        notes=req.notes,
        status=req.status,
        amount=req.amount,
        source=req.source,
    )
    return {"status": "success", "booking_id": booking_id}


@router.patch("/bookings/{booking_id}/status")
async def update_booking_status_endpoint(
    booking_id: int,
    req: BookingStatusRequest,
    business_type: Optional[str] = Query(None),
    current_user: dict = Depends(verify_crm_auth),
):
    """Обновляет статус и опционально сумму записи в изолированной базе данных."""
    target_store = resolve_target_store(current_user, req.business_type or business_type)
    res = target_store.update_booking_status(booking_id, req.status, req.amount)
    if res:
        return {"status": "success", "message": "Статус записи обновлен"}
    raise HTTPException(status_code=400, detail="Ошибка при обновлении статуса")


@router.patch("/bookings/{booking_id}/amount")
async def update_booking_amount_endpoint(
    booking_id: int,
    req: BookingAmountUpdateRequest,
    business_type: Optional[str] = Query(None),
    current_user: dict = Depends(verify_crm_auth),
):
    """Обновляет сумму чека записи в изолированной базе данных."""
    target_store = resolve_target_store(current_user, req.business_type or business_type)
    res = target_store.update_booking_amount(booking_id, req.amount)
    if res:
        return {"status": "success", "message": "Сумма записи обновлена", "amount": req.amount}
    raise HTTPException(status_code=400, detail="Ошибка при обновлении суммы")


@router.put("/bookings/{booking_id}")
@router.patch("/bookings/{booking_id}")
async def update_booking_endpoint(
    booking_id: int,
    req: BookingUpdateRequest,
    business_type: Optional[str] = Query(None),
    current_user: dict = Depends(verify_crm_auth),
):
    """Обновляет любые поля записи (дата, время, услуга, сумма, статус, примечания и т.д.)."""
    target_store = resolve_target_store(current_user, req.business_type or business_type)
    res = target_store.update_booking(
        booking_id=booking_id,
        client_name=req.client_name,
        client_phone=req.client_phone,
        service_name=req.service_name,
        booking_date=req.booking_date,
        booking_time=req.booking_time,
        status=req.status,
        notes=req.notes,
        amount=req.amount,
        source=req.source,
    )
    if res:
        return {"status": "success", "message": "Запись успешно обновлена"}
    raise HTTPException(status_code=400, detail="Ошибка при обновлении записи")


@router.delete("/bookings/{booking_id}")
async def delete_booking_endpoint(
    booking_id: int,
    business_type: Optional[str] = Query(None),
    current_user: dict = Depends(verify_crm_auth),
):
    """Удаляет запись на приём."""
    target_store = resolve_target_store(current_user, business_type)
    res = target_store.delete_booking(booking_id)
    if res:
        return {"status": "success", "message": "Запись удалена"}
    raise HTTPException(status_code=400, detail="Ошибка при удалении записи")


@router.post("/bookings/check-reminders", dependencies=[Depends(verify_crm_auth)])
async def check_booking_reminders_endpoint(
    reminder_type: Optional[str] = Query(None, description="Тип напоминания: '24h', '2h' или 'all'"),
    business_type: Optional[str] = Query(None, description="Тенант (для админа; мастеру доступен только свой кабинет)"),
    current_user: dict = Depends(verify_crm_auth),
):
    """Принудительно запускает сканирование записей и отправку напоминаний (24ч и/или 2ч) с изоляцией тенантов."""
    from core.tenant import enforce_user_business_type, is_admin_user
    from services.reminder_service import (
        check_and_send_24h_reminders,
        check_and_send_2h_reminders,
        check_and_send_all_booking_reminders,
    )

    if is_admin_user(current_user):
        target_biz = enforce_user_business_type(current_user, business_type) if business_type else None
    else:
        target_biz = enforce_user_business_type(current_user, None)

    try:
        if reminder_type == "24h":
            count = check_and_send_24h_reminders(business_type=target_biz)
            return {"status": "success", "sent_count": count, "reminder_type": "24h", "business_type": target_biz}
        if reminder_type == "2h":
            count = check_and_send_2h_reminders(business_type=target_biz)
            return {"status": "success", "sent_count": count, "reminder_type": "2h", "business_type": target_biz}
        stats = check_and_send_all_booking_reminders(business_type=target_biz)
        return {"status": "success", "business_type": target_biz, **stats}
    except Exception as e:
        raise safe_internal_error(logger, "Ошибка при проверке напоминаний о записях", e)
