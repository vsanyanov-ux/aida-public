import logging
from typing import Optional, Dict, Any
from fastapi import APIRouter, Request, Depends, HTTPException, Query
from pydantic import BaseModel

from database import get_store
from core.tenant import enforce_user_business_type
from api.dependencies import verify_crm_auth, verify_admin_key, verify_telephony_webhook
from services.call_bridge_service import handle_incoming_call

logger = logging.getLogger("ai_admin.telephony")

router = APIRouter(
    prefix="/telephony",
    tags=["Telephony Bridge"],
    dependencies=[Depends(verify_crm_auth)],
)
webhook_router = APIRouter(
    prefix="/telephony",
    tags=["Telephony Webhook"],
    dependencies=[Depends(verify_telephony_webhook)],
)


class CallBridgeSettingsRequest(BaseModel):
    enabled: Optional[bool] = None
    preferred_channel: Optional[str] = None
    sms_provider: Optional[str] = None
    sms_api_key: Optional[str] = None
    message_template: Optional[str] = None
    telegram_bot_username: Optional[str] = None
    whatsapp_phone: Optional[str] = None
    rate_limit_minutes: Optional[int] = None
    business_type: Optional[str] = "gladkaya"


class TestCallRequest(BaseModel):
    phone: str
    business_type: Optional[str] = "gladkaya"
    provider: Optional[str] = "manual_test"
    call_type: Optional[str] = "missed"
    force: Optional[bool] = True


# ==============================================================================
# УНИВЕРСАЛЬНЫЙ WEBHOOK ДЛЯ ТЕЛЕФОНИИ (MANGO, ZADARMA, MTS, MEGAFON, ANDROID)
# ==============================================================================

@webhook_router.post("/webhook")
async def telephony_webhook(
    request: Request,
    business_type: Optional[str] = Query("gladkaya", description="Тип бизнеса")
):
    """
    Универсальный Webhook для приема событий входящих/пропущенных звонков
    от любых провайдеров IP-телефонии (МТС Exolve, Мегафон, Билайн, Mango Office,
    Zadarma, UIS/CoMagic, Novofon, Asterisk или Android Call Forwarder).
    """
    biz = (business_type or "gladkaya").lower().strip()
    content_type = request.headers.get("content-type", "")
    
    raw_phone = ""
    provider = "generic_webhook"
    call_type = "missed"
    caller_name = ""

    # 1. Попытка разобрать JSON
    if "application/json" in content_type:
        try:
            body = await request.json()
            logger.info(f"[Telephony Webhook JSON] tenant={biz}, keys={sorted(body.keys()) if isinstance(body, dict) else type(body).__name__}")
            
            # Извлекаем телефон по частым ключам
            raw_phone = (
                body.get("phone") or 
                body.get("caller") or 
                body.get("from") or 
                body.get("caller_id") or 
                body.get("caller_phone") or 
                body.get("from_number") or
                body.get("number") or
                body.get("client_phone") or
                ""
            )

            # Провайдер и тип
            provider = body.get("provider") or body.get("source") or "webhook_json"
            call_type = body.get("call_type") or body.get("event") or body.get("type") or "missed"
            caller_name = body.get("name") or body.get("caller_name") or ""
            
            # Специфика Mango Office (disconnect_reason / call_state)
            if "disconnect_reason" in body:
                provider = "mango_office"
                reason = str(body.get("disconnect_reason"))
                if reason in ("1100", "1101", "1102"): # пропущенный/занято
                    call_type = "missed"

            # Специфика Zadarma
            if "event" in body and body["event"] == "NOTIFY_END":
                provider = "zadarma"
                if body.get("disposition") in ("busy", "no answer", "cancel"):
                    call_type = "missed"

            # Специфика MTS Exolve
            if "event_type" in body:
                provider = "mts_exolve"
                if "missed" in str(body.get("event_type")).lower():
                    call_type = "missed"

        except Exception as e:
            logger.warning(f"[Telephony Webhook] Ошибка парсинга JSON: {e}")

    # 2. Попытка разобрать Form Data или Query параметры
    if not raw_phone:
        try:
            form_data = await request.form()
            logger.info(f"[Telephony Webhook Form] tenant={biz}, keys={sorted(form_data.keys())}")
            raw_phone = (
                form_data.get("phone") or 
                form_data.get("caller") or 
                form_data.get("from") or 
                form_data.get("caller_id") or 
                form_data.get("caller_phone") or 
                form_data.get("from_number") or
                form_data.get("number") or
                ""
            )
            if form_data.get("provider"):
                provider = str(form_data.get("provider"))
            if form_data.get("event"):
                call_type = str(form_data.get("event"))
        except Exception as e:
            logger.debug(f"Не удалось извлечь form_data звонка: {e}")

    # 3. Fallback на Query параметры URL
    if not raw_phone:
        query_params = request.query_params
        raw_phone = (
            query_params.get("phone") or 
            query_params.get("caller") or 
            query_params.get("from") or 
            query_params.get("caller_id") or
            ""
        )
        if query_params.get("provider"):
            provider = str(query_params.get("provider"))
        if query_params.get("event"):
            call_type = str(query_params.get("event"))

    if not raw_phone:
        return {
            "status": "ignored",
            "message": "В вебхуке не передан номер телефона (phone/caller/from)."
        }

    # Запуск моста
    result = handle_incoming_call(
        raw_phone=str(raw_phone),
        provider=provider,
        call_type=call_type,
        business_type=biz,
        caller_name=caller_name
    )
    return result


@webhook_router.get("/webhook")
async def telephony_webhook_verification():
    """
    Эндпоинт верификации для телефоний, отправляющих GET-проверку при настройке вебхука.
    """
    return {"status": "ok", "service": "AI Admin Call Bridge"}


# ==============================================================================
# НАСТРОЙКИ И АНАЛИТИКА МОСТА ЗВОНКОВ В CRM
# ==============================================================================

def _mask_call_bridge_settings(settings: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Маскирует sms_api_key перед отдачей настроек на фронтенд."""
    if not isinstance(settings, dict):
        return {}
    safe = dict(settings)
    raw_key = str(safe.get("sms_api_key") or "").strip()
    if raw_key:
        if len(raw_key) > 8:
            safe["sms_api_key"] = f"{raw_key[:4]}...{raw_key[-4:]}"
        else:
            safe["sms_api_key"] = "***"
    return safe


@router.get("/settings")
async def get_call_bridge_settings_endpoint(
    business_type: Optional[str] = Query(None, description="Тип бизнеса"),
    current_user: dict = Depends(verify_crm_auth)
):
    """Возвращает настройки и статистику моста звонков строго для тенанта пользователя."""
    biz = enforce_user_business_type(current_user, business_type)
    store = get_store(biz)
    settings = _mask_call_bridge_settings(store.get_call_bridge_settings(biz))
    stats = store.get_call_bridge_stats(biz)
    
    return {
        "settings": settings,
        "stats": stats,
        "webhook_url": "/api/telephony/webhook?business_type=" + biz,
        "instructions": {
            "mts": "В личном кабинете МТС Автосекретарь укажите Webhook URL при событии 'Пропущенный вызов'.",
            "megafon": "В Виртуальной АТС Мегафон настройте HTTP-уведомление при статусе 'Не отвечен'.",
            "mango": "В Mango Office включите уведомление 'Завершение вызова (неотвеченный)'.",
            "android": "Установите приложение 'SMS/Call Forwarder' на рабочий телефон и укажите Webhook URL."
        }
    }


@router.post("/settings")
async def update_call_bridge_settings_endpoint(
    req: CallBridgeSettingsRequest,
    current_user: dict = Depends(verify_crm_auth)
):
    """Сохраняет измененные настройки моста звонков строго для тенанта пользователя."""
    biz = enforce_user_business_type(current_user, req.business_type)
    store = get_store(biz)
    
    update_data = {k: v for k, v in req.dict().items() if v is not None and k != "business_type"}
    # Не затираем реальный API-ключ, если фронтенд прислал обратно замаскированное значение
    raw_api_key = update_data.get("sms_api_key")
    if isinstance(raw_api_key, str) and (raw_api_key.strip() == "***" or "..." in raw_api_key):
        update_data.pop("sms_api_key", None)
    updated = _mask_call_bridge_settings(store.update_call_bridge_settings(biz, update_data))
    
    return {
        "status": "success",
        "settings": updated,
        "message": "Настройки моста звонков успешно сохранены!"
    }


@router.get("/events")
async def get_call_bridge_events_endpoint(
    business_type: Optional[str] = Query(None, description="Тип бизнеса"),
    limit: int = Query(50, ge=1, le=200),
    current_user: dict = Depends(verify_crm_auth)
):
    """Возвращает журнал всех пойманных звонков и отправленных сообщений строго для тенанта пользователя."""
    biz = enforce_user_business_type(current_user, business_type)
    store = get_store(biz)
    events = store.get_call_bridge_events(biz, limit=limit)
    return events


@router.get("/stats")
async def get_call_bridge_stats_endpoint(
    business_type: Optional[str] = Query(None, description="Тип бизнеса"),
    current_user: dict = Depends(verify_crm_auth)
):
    """Возвращает метрики конверсии звонков в чат и записи строго для тенанта пользователя."""
    biz = enforce_user_business_type(current_user, business_type)
    store = get_store(biz)
    return store.get_call_bridge_stats(biz)


@router.post("/test-call")
async def simulate_test_call_endpoint(
    req: TestCallRequest,
    current_user: dict = Depends(verify_crm_auth)
):
    """
    Симулирует пропущенный звонок с указанного номера для мгновенной проверки работы моста.
    """
    biz = enforce_user_business_type(current_user, req.business_type)
    result = handle_incoming_call(
        raw_phone=req.phone,
        provider=req.provider or "manual_test",
        call_type=req.call_type or "missed",
        business_type=biz,
        force=req.force if req.force is not None else True
    )
    return result
