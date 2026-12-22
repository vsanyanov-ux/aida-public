# -*- coding: utf-8 -*-
"""
api/reactivation.py — Контроллер API для кампаний реактивации и чата оператора.

Предоставляет HTTP-эндпоинты для:
- Управления кампаниями реактивации и рассылками
- Онлайн-чата оператора и ручной переписки
- Управления статусом паузы ИИ
- Учета покупок косметики и напоминаний
- Расчета статистики и аналитики retention
"""

import os
import time
import logging
from typing import Optional, List
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel

from database import store, get_store
from api.dependencies import verify_crm_auth
from core.audit import record_audit_event
from core.errors import safe_internal_error
from core.phone_utils import normalize_phone
from core.tenant import resolve_business_type, resolve_target_store, enforce_user_business_type, is_admin_user

# Импорт сервисного слоя реактивации
from services.reactivation_service import (
    DEFAULT_RETENTION_DAYS,
    DEFAULT_ACTIVE_WINDOW_DAYS,
    load_salon_clients,
    has_deposit,
    get_client_cosmetic_data,
    generate_personalized_message_salon,
    find_matching_sessions,
    find_target_session,
    get_reactivated_phones,
    determine_client_status,
    get_normalized_session,
    get_primary_notify_info,
    get_reactivation_clients_list,
    calculate_reactivation_stats,
    start_reactivation_drafts,
    compose_ai_message,
    get_client_chat_details,
    toggle_client_ai,
    send_operator_message,
    export_client_messages,
    record_client_order,
    reset_client_status_and_chat_history,
    reset_client_status_only_service,
    set_client_status_service,
    clear_client_draft_service,
    clear_all_drafts_service
)

logger = logging.getLogger("ai_admin")
router = APIRouter(dependencies=[Depends(verify_crm_auth)])


# --------------------------------------------------------------------------
# PYDANTIC МОДЕЛИ ЗАПРОСОВ
# --------------------------------------------------------------------------

class StartReactivationRequest(BaseModel):
    business_type: Optional[str] = None
    segment: str = "all"
    prompt: str = ""
    target_phones: Optional[list] = None
    raw_mode: bool = False
    include_footer: bool = True
    include_name: bool = True


class SendMessageRequest(BaseModel):
    text: str


class ExportRequest(BaseModel):
    format: str = "whatsapp"
    business_type: Optional[str] = None


class RecordReactivationOrderRequest(BaseModel):
    business_type: Optional[str] = None
    name: str
    phone: str
    address: str = ""
    descr: str = ""
    products: list = []


class LaunchCampaignRequest(BaseModel):
    prompt: str = ""
    delay_sec: float = 6.0
    limit: int = 0
    target_phones: list = None
    business_type: Optional[str] = None
    channel: Optional[str] = None
    raw_mode: bool = False
    include_footer: bool = True
    include_name: bool = True
    skill_id: Optional[str] = None
    stage: int = 1
    only_unanswered: bool = False
    min_hours_since_stage1: float = 0.0
    allow_outside_window: bool = False
    cooldown_days: Optional[int] = None


class AIComposeRequest(BaseModel):
    prompt: str
    business_type: Optional[str] = None


class AddCosmeticPurchaseRequest(BaseModel):
    client_name: str
    client_phone: str
    product_name: str
    product_type: str = "cream"
    purchase_date: str = None
    lifecycle_days: int = 45
    notes: str = ""
    tenant_id: int = 1


class SetClientStatusRequest(BaseModel):
    status: str
    business_type: Optional[str] = None


class SkillCreateRequest(BaseModel):
    business_type: Optional[str] = None
    skill_id: Optional[str] = None
    title: str
    badge: str = ""
    description: str = ""
    stage1_template: str
    stage2_template: str = ""
    content: str = ""


class SkillUpdateRequest(BaseModel):
    business_type: Optional[str] = None
    title: Optional[str] = None
    badge: Optional[str] = None
    description: Optional[str] = None
    stage1_template: Optional[str] = None
    stage2_template: Optional[str] = None
    content: Optional[str] = None


# --------------------------------------------------------------------------
# ЭНДПОИНТЫ РЕАКТИВАЦИИ И ЧАТА ОПЕРАТОРА
# --------------------------------------------------------------------------

@router.get("/reactivation/clients")
def get_reactivation_clients(
    business_type: Optional[str] = None,
    retention_days: int = Query(DEFAULT_RETENTION_DAYS, ge=1, le=365, description="Период актуальности записи в днях"),
    current_user: dict = Depends(verify_crm_auth)
):
    """Возвращает список клиентов для текущего мастера (тенанта) с наложением статусов из изолированной БД с учетом срока давности."""
    if is_admin_user(current_user) and (business_type == "all" or not business_type):
        return get_reactivation_clients_list("all", retention_days=retention_days)
    b_type = enforce_user_business_type(current_user, business_type)
    return get_reactivation_clients_list(b_type, retention_days=retention_days)


@router.get("/reactivation/stats")
def get_reactivation_stats(
    business_type: Optional[str] = None,
    retention_days: int = Query(DEFAULT_RETENTION_DAYS, ge=1, le=365, description="Период актуальности записи в днях"),
    current_user: dict = Depends(verify_crm_auth)
):
    """Вычисляет динамическую статистику для активного мастера (тенанта) с учетом срока давности записей."""
    if is_admin_user(current_user) and (business_type == "all" or not business_type):
        return calculate_reactivation_stats("all", retention_days=retention_days)
    b_type = enforce_user_business_type(current_user, business_type)
    return calculate_reactivation_stats(b_type, retention_days=retention_days)


@router.post("/reactivation/start")
async def start_reactivation(
    req: StartReactivationRequest,
    current_user: dict = Depends(verify_crm_auth)
):
    """Генерирует сообщения для всех клиентов тенанта и сохраняет их как черновики в изолированной БД."""
    b_type = enforce_user_business_type(current_user, req.business_type)
    return start_reactivation_drafts(
        b_type=b_type,
        prompt=req.prompt,
        segment=req.segment,
        target_phones=req.target_phones,
        raw_mode=req.raw_mode,
        include_footer=req.include_footer,
        include_name=req.include_name
    )


@router.post("/reactivation/ai_compose")
async def ai_compose_message_endpoint(
    req: AIComposeRequest,
    current_user: dict = Depends(verify_crm_auth)
):
    """Генерирует продающий текст для рассылки в WhatsApp с помощью нейросети на основе идеи или задачи пользователя."""
    b_type = enforce_user_business_type(current_user, req.business_type)
    task = (req.prompt or "").strip()
    if not task:
        raise HTTPException(status_code=400, detail="Задача для генерации не указана")
    
    composed_text = compose_ai_message(task=task, b_type=b_type)
    return {"status": "success", "text": composed_text}


@router.get("/reactivation/chat/{phone}")
async def get_reactivation_chat(
    phone: str,
    request: Request,
    business_type: Optional[str] = None,
    current_user: dict = Depends(verify_crm_auth)
):
    """Возвращает историю переписки и состояние ИИ для конкретного клиента в изолированной БД."""
    b_type = enforce_user_business_type(current_user, business_type)
    record_audit_event(b_type, current_user, "chat.view", target_type="client_chat", target_id=phone, request=request)
    return get_client_chat_details(phone, b_type)


@router.post("/reactivation/chat/{phone}/toggle_ai")
async def toggle_ai(
    phone: str,
    ai_paused: bool,
    business_type: Optional[str] = None,
    current_user: dict = Depends(verify_crm_auth)
):
    """Включает или выключает ИИ для конкретного клиента во всех его сессиях."""
    b_type = enforce_user_business_type(current_user, business_type)
    try:
        toggle_client_ai(phone=phone, ai_paused=ai_paused, b_type=b_type)
        return {"status": "success", "ai_paused": ai_paused}
    except Exception as e:
        raise safe_internal_error(logger, "Ошибка переключения ИИ", e)


@router.post("/reactivation/chat/{phone}/send")
async def send_manual_message(
    phone: str,
    req: SendMessageRequest,
    request: Request,
    business_type: Optional[str] = None,
    current_user: dict = Depends(verify_crm_auth)
):
    """Отправляет ручное сообщение клиенту в WhatsApp/Telegram/MaxBot и ставит ИИ на паузу."""
    b_type = enforce_user_business_type(current_user, business_type)
    try:
        messages = send_operator_message(phone=phone, text=req.text, b_type=b_type)
        record_audit_event(b_type, current_user, "chat.send", target_type="client_chat", target_id=phone, request=request)
        return {"status": "success", "messages": messages}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to send manual message for {phone} ({b_type}): {e}")
        raise HTTPException(status_code=500, detail="Ошибка при отправке сообщения")


@router.post("/reactivation/export")
async def export_reactivation_messages(
    req: ExportRequest,
    request: Request,
    current_user: dict = Depends(verify_crm_auth)
):
    """Экспортирует сгенерированные сообщения для текущего мастера (тенанта)."""
    b_type = enforce_user_business_type(current_user, req.business_type)
    record_audit_event(b_type, current_user, "reactivation.export", target_type="export", details=f"format={req.format}", request=request)
    return export_client_messages(b_type=b_type, format_type=req.format)


@router.post("/reactivation/record_order")
async def record_reactivation_order(
    req: RecordReactivationOrderRequest,
    current_user: dict = Depends(verify_crm_auth)
):
    """Регистрирует успешный заказ/запись в CRM тенанта."""
    b_type = enforce_user_business_type(current_user, req.business_type)
    order_id = record_client_order(
        b_type=b_type,
        name=req.name,
        phone=req.phone,
        address=req.address,
        descr=req.descr,
        products=req.products
    )
    return {"status": "success", "order_id": order_id}


@router.post("/reactivation/chat/{phone}/reset")
async def reset_client_status_and_chat(
    phone: str,
    business_type: Optional[str] = None,
    current_user: dict = Depends(verify_crm_auth)
):
    """Сбрасывает статус 'записан' (заказы и брони) и историю переписки клиента для отладки в изолированной БД."""
    b_type = enforce_user_business_type(current_user, business_type)
    try:
        reset_client_status_and_chat_history(phone=phone, b_type=b_type)
        return {"status": "success", "message": "Статус и история переписки успешно сброшены"}
    except Exception as e:
        raise safe_internal_error(logger, "Ошибка при сбросе клиента", e)


@router.post("/reactivation/chat/{phone}/reset_status")
async def reset_client_status_only(
    phone: str,
    business_type: Optional[str] = None,
    current_user: dict = Depends(verify_crm_auth)
):
    """Сбрасывает статус 'записан' (удаляет заказы и брони) и снимает паузу ИИ, сохраняя историю сообщений клиента."""
    b_type = enforce_user_business_type(current_user, business_type)
    try:
        reset_client_status_only_service(phone=phone, b_type=b_type)
        return {"status": "success", "message": "Статус клиента успешно сброшен (история сохранена)"}
    except Exception as e:
        raise safe_internal_error(logger, "Ошибка при сбросе статуса клиента", e)


@router.post("/reactivation/chat/{phone}/set_status")
async def set_client_status(
    phone: str,
    req: SetClientStatusRequest,
    current_user: dict = Depends(verify_crm_auth)
):
    """Устанавливает статус клиента вручную: 'active', 'paused', 'reactivated', 'sleeping'."""
    b_type = enforce_user_business_type(current_user, req.business_type)
    try:
        target_status = set_client_status_service(phone=phone, status=req.status, b_type=b_type)
        return {"status": "success", "new_status": target_status, "message": f"Статус клиента изменен на '{target_status}'"}
    except Exception as e:
        raise safe_internal_error(logger, "Ошибка при установке статуса клиента", e)



@router.get("/reactivation/skills")
def get_reactivation_skills_endpoint(
    business_type: Optional[str] = None,
    current_user: dict = Depends(verify_crm_auth),
):
    """Возвращает список доступных навыков реактивации строго для текущего кабинета."""
    b_type = enforce_user_business_type(current_user, business_type)
    from services.reactivation.skills import list_reactivation_skills

    return {"skills": list_reactivation_skills(b_type), "business_type": b_type}


@router.post("/reactivation/skills")
def create_reactivation_skill_endpoint(
    req: SkillCreateRequest,
    current_user: dict = Depends(verify_crm_auth),
):
    """Создаёт новый навык реактивации строго в кабинете пользователя."""
    b_type = enforce_user_business_type(current_user, req.business_type)
    if not req.title.strip() or not req.stage1_template.strip():
        raise HTTPException(status_code=400, detail="Название и шаблон Этапа 1 обязательны")
    from services.reactivation.skills import create_reactivation_skill

    skill = create_reactivation_skill(
        business_type=b_type,
        skill_id=req.skill_id,
        title=req.title,
        badge=req.badge,
        description=req.description,
        stage1_template=req.stage1_template,
        stage2_template=req.stage2_template,
        content=req.content,
    )
    return {"status": "success", "skill": skill, "business_type": b_type}


@router.put("/reactivation/skills/{skill_id}")
def update_reactivation_skill_endpoint(
    skill_id: str,
    req: SkillUpdateRequest,
    business_type: Optional[str] = None,
    current_user: dict = Depends(verify_crm_auth),
):
    """Обновляет навык реактивации строго в кабинете пользователя."""
    b_type = enforce_user_business_type(current_user, req.business_type or business_type)
    from services.reactivation.skills import update_reactivation_skill

    updated = update_reactivation_skill(
        business_type=b_type,
        skill_id=skill_id,
        title=req.title,
        badge=req.badge,
        description=req.description,
        stage1_template=req.stage1_template,
        stage2_template=req.stage2_template,
        content=req.content,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Навык не найден в текущем кабинете")
    return {"status": "success", "skill": updated, "business_type": b_type}


@router.delete("/reactivation/skills/{skill_id}")
def delete_reactivation_skill_endpoint(
    skill_id: str,
    business_type: Optional[str] = None,
    current_user: dict = Depends(verify_crm_auth),
):
    """Удаляет навык реактивации строго из текущего кабинета."""
    b_type = enforce_user_business_type(current_user, business_type)
    from services.reactivation.skills import delete_reactivation_skill

    deleted = delete_reactivation_skill(business_type=b_type, skill_id=skill_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Навык не найден в текущем кабинете")
    return {"status": "success", "deleted": True, "skill_id": skill_id, "business_type": b_type}


@router.post("/reactivation/launch")
async def launch_reactivation_campaign_endpoint(
    req: LaunchCampaignRequest,
    current_user: dict = Depends(verify_crm_auth)
):
    """Запускает автоматическую рассылку персональных сообщений клиентам в подключенный мессенджер тенанта."""
    b_type = enforce_user_business_type(current_user, req.business_type)
    from services.campaign_manager import launch_campaign_async
    return launch_campaign_async(
        prompt=req.prompt,
        delay_sec=req.delay_sec,
        limit=req.limit,
        target_phones=req.target_phones,
        business_type=b_type,
        channel=req.channel,
        raw_mode=req.raw_mode,
        include_footer=req.include_footer,
        include_name=req.include_name,
        skill_id=req.skill_id,
        stage=req.stage,
        only_unanswered=req.only_unanswered,
        min_hours_since_stage1=req.min_hours_since_stage1,
        cooldown_days=req.cooldown_days,
        enforce_send_window=False if req.allow_outside_window else None,
    )


@router.get("/reactivation/campaign_status")
def get_campaign_status_endpoint(
    business_type: Optional[str] = None,
    current_user: dict = Depends(verify_crm_auth)
):
    """Возвращает прогресс выполнения активной рассылки и последние логи с учетом тенанта."""
    b_type = enforce_user_business_type(current_user, business_type)
    from services.campaign_manager import get_campaign_status
    return get_campaign_status(business_type=b_type)


@router.get("/cosmetics/purchases")
async def get_cosmetic_purchases_endpoint(
    phone: str = None,
    tenant_id: int = None,
    business_type: Optional[str] = None,
    current_user: dict = Depends(verify_crm_auth)
):
    """Возвращает список покупок косметических средств и статусы напоминаний."""
    b_type = enforce_user_business_type(current_user, business_type)
    target_store = get_store(b_type)
    try:
        purchases = target_store.get_all_cosmetic_purchases(client_phone=phone, tenant_id=tenant_id)
        return {"status": "success", "purchases": purchases, "total": len(purchases)}
    except Exception as e:
        raise safe_internal_error(logger, "Ошибка при получении покупок косметики", e)


@router.post("/cosmetics/purchases")
async def add_cosmetic_purchase_endpoint(
    req: AddCosmeticPurchaseRequest,
    current_user: dict = Depends(verify_crm_auth)
):
    """Добавляет запись о покупке косметики клиентом с расчетом даты напоминания."""
    b_type = enforce_user_business_type(current_user)
    target_store = get_store(b_type)
    try:
        purchase_id = target_store.add_cosmetic_purchase(
            client_name=req.client_name,
            client_phone=req.client_phone,
            product_name=req.product_name,
            product_type=req.product_type,
            purchase_date=req.purchase_date,
            lifecycle_days=req.lifecycle_days,
            notes=req.notes,
            tenant_id=req.tenant_id
        )
        return {"status": "success", "purchase_id": purchase_id, "message": "Покупка успешно зарегистрирована"}
    except Exception as e:
        raise safe_internal_error(logger, "Ошибка при добавлении покупки косметики", e)


@router.post("/cosmetics/check-reminders", dependencies=[Depends(verify_crm_auth)])
async def check_cosmetic_reminders_endpoint(
    target_date: str = None,
    business_type: Optional[str] = None,
    current_user: dict = Depends(verify_crm_auth),
):
    """Принудительно запускает проверку и отправку напоминаний о косметике строго в рамках прав тенанта."""
    from services.cosmetic_reminder_service import check_and_send_cosmetic_reminders

    if is_admin_user(current_user):
        target_biz = enforce_user_business_type(current_user, business_type) if business_type else None
    else:
        target_biz = enforce_user_business_type(current_user, None)

    try:
        sent_count = check_and_send_cosmetic_reminders(target_date=target_date, business_type=target_biz)
        return {
            "status": "success",
            "sent_count": sent_count,
            "business_type": target_biz,
            "message": f"Отправлено напоминаний: {sent_count}",
        }
    except Exception as e:
        raise safe_internal_error(logger, "Ошибка при проверке напоминаний о косметике", e)


@router.post("/reactivation/chat/{phone}/clear_draft")
async def clear_client_draft(
    phone: str,
    business_type: Optional[str] = None,
    current_user: dict = Depends(verify_crm_auth)
):
    """Очищает сохраненный черновик рассылки для конкретного клиента."""
    b_type = enforce_user_business_type(current_user, business_type)
    try:
        clear_client_draft_service(phone=phone, b_type=b_type)
        return {"status": "success", "message": "Черновик очищен"}
    except Exception as e:
        raise safe_internal_error(logger, "Ошибка при очистке черновика", e)


@router.post("/reactivation/clear_all_drafts")
async def clear_all_drafts_endpoint(
    business_type: Optional[str] = None,
    current_user: dict = Depends(verify_crm_auth)
):
    """Очищает все сохраненные черновики рассылки для текущего тенанта."""
    b_type = enforce_user_business_type(current_user, business_type)
    try:
        cleared_count = clear_all_drafts_service(b_type=b_type)
        return {"status": "success", "cleared_count": cleared_count, "message": f"Очищено {cleared_count} черновиков"}
    except Exception as e:
        raise safe_internal_error(logger, "Ошибка при очистке черновиков", e)


@router.delete("/cosmetics/purchases/{purchase_id}")
async def delete_cosmetic_purchase_endpoint(
    purchase_id: int,
    business_type: Optional[str] = None,
    current_user: dict = Depends(verify_crm_auth)
):
    """Удаляет запись о покупке косметики."""
    b_type = enforce_user_business_type(current_user, business_type)
    target_store = get_store(b_type)
    try:
        success = target_store.delete_cosmetic_purchase(purchase_id)
        if success:
            return {"status": "success", "message": f"Покупка ID {purchase_id} успешно удалена"}
        else:
            raise HTTPException(status_code=404, detail="Покупка не найдена")
    except HTTPException:
        raise
    except Exception as e:
        raise safe_internal_error(logger, "Ошибка при удалении покупки косметики", e)


__all__ = [
    "router",
    "StartReactivationRequest",
    "SendMessageRequest",
    "ExportRequest",
    "RecordReactivationOrderRequest",
    "LaunchCampaignRequest",
    "AIComposeRequest",
    "AddCosmeticPurchaseRequest",
    "SetClientStatusRequest",
    "load_salon_clients",
    "has_deposit",
    "get_client_cosmetic_data",
    "generate_personalized_message_salon",
    "find_matching_sessions",
    "find_target_session",
    "determine_client_status",
    "get_reactivated_phones",
    "DEFAULT_RETENTION_DAYS",
    "DEFAULT_ACTIVE_WINDOW_DAYS",
    "get_normalized_session",
    "get_primary_notify_info",
    "resolve_business_type",
    "resolve_target_store"
]
