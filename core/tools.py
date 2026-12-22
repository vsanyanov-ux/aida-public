"""
ADK Tools & Function Calling Definitions for CRM AI Administrator
==================================================================
Defines typed tools with Pydantic schemas and ADK contracts for:
 - create_cosmetic_order (Gladkaya Mini-CRM + 45d LifeCycle)
 - book_cabinet_appointment (Gladkaya / Forma / New Generation)
 - check_schedule_slots (Free slots in calendar)
 - request_human_handover ([TRANSFER_TO_HUMAN])
 - cancel_appointment (Appointment cancellation)

Provides export to ADK/Gemini/OpenAI Tool definitions, lifecycle callbacks,
and unified safe execution.
"""

import re
import logging
from typing import List, Optional, Dict, Any, Union, Callable
from pydantic import BaseModel, Field

from database import store
from core.phone_utils import normalize_phone, is_valid_phone
from services.crm_service import get_crm_connector
from services.slots_service import get_multiple_free_slots
from core.adk_callbacks import before_tool_callback, after_tool_callback

logger = logging.getLogger("ai_admin.tools")


# --- Pydantic Schemas ---

class CosmeticOrderInput(BaseModel):
    client_name: str = Field(..., description="Имя и/или фамилия клиента")
    phone: str = Field(..., description="Контактный номер телефона клиента (в формате +7XXXXXXXXXX или 8XXXXXXXXXX)")
    items: Optional[Union[List[str], str]] = Field(default_factory=list, description="Список наименований косметических средств (например: ['AIVA Redness Serum', 'UTE Shampoo'])")
    service: Optional[str] = Field(default="", description="Наименование услуги или средств (алиас для items)")
    address: Optional[str] = Field(default="", description="Адрес доставки или самовывоза")
    delivery_type: str = Field(default="Самовывоз", description="Способ получения: самовывоз из кабинета или адрес доставки")
    booking_time: Optional[str] = Field(default="", description="Желаемая дата и время самовывоза или доставки")
    business_type: Optional[str] = Field(default=None, description="Тип бизнеса / тенант")
    amount: Optional[float] = Field(default=0.0, description="Сумма заказа в рублях (если известна)")
    notes: Optional[str] = Field(default="", description="Дополнительные пожелания к заказу")


class AppointmentBookingInput(BaseModel):
    client_name: str = Field(..., description="Имя клиента (или имя ребенка/родителя)")
    phone: str = Field(..., description="Контактный номер телефона клиента")
    service: str = Field(..., description="Выбранная процедура, услуга или курс (например: 'Пилинг BioRePeel', 'Стрижка', 'Scratch')")
    appointment_time: Optional[str] = Field(default="", description="Желаемая дата и время записи (например: '2026-08-25 14:00' или 'суббота, 15:00')")
    booking_time: Optional[str] = Field(default="", description="Желаемая дата и время записи (алиас для appointment_time)")
    address: Optional[str] = Field(default="", description="Адрес проведения или доставки")
    business_type: Optional[str] = Field(default=None, description="Тип бизнеса / тенант")
    amount: Optional[float] = Field(default=0.0, description="Стоимость услуги в рублях (если известна)")
    notes: Optional[str] = Field(default="", description="Дополнительные примечания к записи")
    is_reschedule: Optional[bool] = Field(default=False, description="Флаг явного переноса существующей записи клиента")


class SlotCheckInput(BaseModel):
    business_type: Optional[str] = Field(default=None, description="Тип бизнеса / тенант")
    date: Optional[str] = Field(default=None, description="Дата для проверки свободных слотов в формате YYYY-MM-DD")
    service: Optional[str] = Field(default=None, description="Наименование услуги для учета длительности")


class HumanHandoverInput(BaseModel):
    reason: Optional[str] = Field(default="Запрос связи с оператором", description="Причина перевода на живого оператора")


class CancelBookingInput(BaseModel):
    phone: Optional[str] = Field(default="", description="Контактный номер телефона клиента, на который оформлена запись")
    client_name: Optional[str] = Field(default="", description="Имя клиента")
    booking_time: Optional[str] = Field(default="", description="Дата и время отменяемой записи")
    business_type: Optional[str] = Field(default=None, description="Тип бизнеса / тенант")
    reason: Optional[str] = Field(default="", description="Причина отмены записи")
    confirmed: Optional[bool] = Field(default=True, description="Флаг подтверждения отмены клиентом")


# --- Tool Implementation Functions ---

def tool_create_cosmetic_order(order: Union[CosmeticOrderInput, Dict[str, Any]], session_id: str = "tool_call", business_type: Optional[str] = None) -> Dict[str, Any]:
    """
    Оформляет заказ на косметику для мини-CRM Татьяны Гладкой (или активного тенанта).
    Сохраняет заказ в таблицу `orders`, регистрирует клиента в `clients`
    и автоматически ставит позиции на 45-дневный контроль расхода в `cosmetic_purchases`.
    """
    if isinstance(order, dict):
        if business_type and not order.get("business_type"):
            order["business_type"] = business_type
        order = CosmeticOrderInput(**order)

    norm_phone = normalize_phone(order.phone)
    if not is_valid_phone(norm_phone):
        return {
            "status": "error",
            "message": f"Некорректный номер телефона: {order.phone}. Требуется валидный номер."
        }

    raw_items = order.items
    if isinstance(raw_items, str):
        items_list = [i.strip() for i in raw_items.split(",") if i.strip()]
    elif isinstance(raw_items, list):
        items_list = [str(i).strip() for i in raw_items if str(i).strip()]
    else:
        items_list = []

    if not items_list and order.service:
        items_list = [s.strip() for s in order.service.split(",") if s.strip()]

    cleaned_items = []
    for item in items_list:
        c_item = re.sub(r"^(?:заказ(?:\s+(?:крема|товара|косметики|продукции))?|покупка(?:\s+(?:крема|товара|косметики))?|оформление(?:\s+заказа)?)\s*[:\-]?\s*", "", item, flags=re.IGNORECASE).strip()
        c_item = re.sub(r"\s*\([^)]*(?:доставк|самовывоз|яндекс)[^)]*\)", "", c_item, flags=re.IGNORECASE).strip()
        cleaned_items.append(c_item if c_item else item)
    items_list = cleaned_items or items_list

    items_str = ", ".join(items_list) if items_list else "Косметика"
    booking_time_str = order.booking_time or ""
    delivery_target = order.address or order.delivery_type or "Самовывоз"

    from core.tenant import resolve_business_type
    target_biz = resolve_business_type(business_type=business_type or getattr(order, "business_type", None))
    connector = get_crm_connector(target_biz)

    amount_val = float(order.amount or 0.0)
    if amount_val <= 0.0:
        from core.utils import estimate_service_price
        amount_val = estimate_service_price(items_str, business_type=target_biz)

    payload = {
        "client_name": order.client_name,
        "phone": norm_phone,
        "service": items_str,
        "booking_time": booking_time_str,
        "address": delivery_target,
        "delivery_type": delivery_target,
        "descr": order.notes.strip() if order.notes else "",
        "amount": amount_val
    }
    
    result = connector.send_lead(payload, target_biz, session_id)
    return result


def tool_book_appointment(booking: Union[AppointmentBookingInput, Dict[str, Any]], session_id: str = "tool_call", business_type: Optional[str] = None) -> Dict[str, Any]:
    """
    Записывает клиента на процедуру, бьюти-услугу или пробный урок в CRM.
    """
    if isinstance(booking, dict):
        if business_type and not booking.get("business_type"):
            booking["business_type"] = business_type
        booking = AppointmentBookingInput(**booking)

    norm_phone = normalize_phone(booking.phone)
    if not is_valid_phone(norm_phone):
        return {
            "status": "error",
            "message": f"Некорректный номер телефона: {booking.phone}. Требуется валидный номер."
        }

    resolved_time = booking.booking_time or booking.appointment_time or ""
    from core.tenant import resolve_business_type
    target_biz = resolve_business_type(business_type=business_type or getattr(booking, "business_type", None))

    amount_val = float(booking.amount or 0.0)
    if amount_val <= 0.0:
        from core.utils import estimate_service_price
        amount_val = estimate_service_price(booking.service, business_type=target_biz)

    connector = get_crm_connector(target_biz)
    payload = {
        "client_name": booking.client_name,
        "phone": norm_phone,
        "service": booking.service,
        "booking_time": resolved_time,
        "address": booking.address or "",
        "descr": booking.notes.strip() if booking.notes else "",
        "amount": amount_val,
        "is_reschedule": bool(booking.is_reschedule),
    }

    result = connector.send_lead(payload, target_biz, session_id)
    return result


def tool_check_schedule_slots(req: Union[SlotCheckInput, Dict[str, Any]], session_id: str = "tool_call", business_type: Optional[str] = None) -> Dict[str, Any]:
    """
    Проверяет свободные слоты в расписании для выбранного направления.
    """
    if isinstance(req, dict):
        if business_type and not req.get("business_type"):
            req["business_type"] = business_type
        req = SlotCheckInput(**req)

    from datetime import timedelta
    from core.utils import get_msk_now
    from core.tenant import resolve_business_type
    target_biz = resolve_business_type(business_type=business_type or getattr(req, "business_type", None))
    now_msk = get_msk_now()
    dates = [(now_msk + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(1, 8)]
    slots = get_multiple_free_slots(dates=dates, business_type=target_biz)
    return {
        "status": "success",
        "business_type": target_biz,
        "available_slots": slots
    }


def tool_request_human_handover(req: Union[HumanHandoverInput, Dict[str, Any]], session_id: str = "tool_call", business_type: Optional[str] = None) -> Dict[str, Any]:
    """
    Выполняет эскалацию диалога на старшего администратора / Татьяну.
    """
    if isinstance(req, dict):
        req = HumanHandoverInput(**req)

    return {
        "status": "handover",
        "tag": "[TRANSFER_TO_HUMAN]",
        "message": "Диалог переведен на живого администратора."
    }


def tool_cancel_appointment(req: Union[CancelBookingInput, Dict[str, Any]], session_id: str = "tool_call", business_type: Optional[str] = None) -> Dict[str, Any]:
    """
    Отменяет ранее созданную запись клиента в CRM и локальной базе данных.
    """
    if isinstance(req, dict):
        if business_type and not req.get("business_type"):
            req["business_type"] = business_type
        req = CancelBookingInput(**req)

    from services.order_service import cancel_booking_by_ai
    
    clean_chat = session_id.replace("whatsapp_", "").replace("telegram_", "").replace("maxbot_", "") if session_id else ""
    from core.tenant import resolve_business_type
    target_biz = resolve_business_type(business_type=business_type or getattr(req, "business_type", None))
    cancel_payload = {
        "phone": req.phone or "",
        "client_name": req.client_name or "",
        "booking_time": req.booking_time or "",
        "reason": req.reason or "Отмена по запросу клиента",
        "business_type": target_biz
    }
    
    result = cancel_booking_by_ai(
        cancel_data=cancel_payload,
        sender_phone=req.phone or "",
        chat_id=clean_chat,
        business_type=target_biz,
        session_id=session_id
    )
    return result


# --- Tool Registry & ADK Contract Declarations ---

TOOLS_REGISTRY: Dict[str, Callable] = {
    "create_cosmetic_order": tool_create_cosmetic_order,
    "book_cabinet_appointment": tool_book_appointment,
    "check_schedule_slots": tool_check_schedule_slots,
    "request_human_handover": tool_request_human_handover,
    "cancel_appointment": tool_cancel_appointment,
}


def get_agent_tool_declarations(business_type: str = "gladkaya") -> List[Dict[str, Any]]:
    """
    Возвращает список объявлений функций (Function Declarations) для LLM (Gemini / ADK / OpenAI format).
    """
    declarations = [
        {
            "name": "create_cosmetic_order",
            "description": "Оформить заказ на подбор и покупку уходовой косметики и поставить на 45-дневный контроль расхода.",
            "parameters": CosmeticOrderInput.model_json_schema()
        },
        {
            "name": "book_cabinet_appointment",
            "description": "Записать клиента на процедуру, бьюти-услугу или консультацию в расписание.",
            "parameters": AppointmentBookingInput.model_json_schema()
        },
        {
            "name": "request_human_handover",
            "description": "Передать диалог человеку (оператору или специалисту) при сложных вопросах или прямой просьбе.",
            "parameters": HumanHandoverInput.model_json_schema()
        },
        {
            "name": "cancel_appointment",
            "description": "Отменить существующую запись клиента по его номеру телефона.",
            "parameters": CancelBookingInput.model_json_schema()
        },
        {
            "name": "check_schedule_slots",
            "description": "Проверить актуальные свободные слоты в календаре специалиста.",
            "parameters": SlotCheckInput.model_json_schema()
        },
    ]

    return declarations


def execute_tool_call(tool_name: str, tool_args: Dict[str, Any], session_id: str = "tool_call", business_type: str = "gladkaya") -> Dict[str, Any]:
    """
    Унифицированный диспетчер вызова инструментов со встроенными ADK Callbacks & Guardrails.
    """
    if tool_name not in TOOLS_REGISTRY:
        logger.warning(f"Неизвестный инструмент: {tool_name}")
        return {"status": "error", "message": f"Unknown tool: {tool_name}"}

    # Ensure business_type is populated in tool_args
    if isinstance(tool_args, dict) and not tool_args.get("business_type"):
        tool_args["business_type"] = business_type

    # 1. ADK Before-Tool Guardrail Hook
    guard_res = before_tool_callback(tool_name, tool_args, session_id=session_id, business_type=business_type)
    if not guard_res.proceed:
        return {
            "status": "error",
            "message": guard_res.error_message or "Операция заблокирована правилами безопасности."
        }

    effective_args = guard_res.modified_args or tool_args
    if isinstance(effective_args, dict) and not effective_args.get("business_type"):
        effective_args["business_type"] = business_type

    func = TOOLS_REGISTRY[tool_name]
    
    try:
        if tool_name in ("create_cosmetic_order", "book_cabinet_appointment", "cancel_appointment", "check_schedule_slots", "request_human_handover"):
            raw_result = func(effective_args, session_id=session_id, business_type=business_type)
        else:
            raw_result = func(effective_args)
            
        # 2. ADK After-Tool Audit Hook
        final_result = after_tool_callback(tool_name, effective_args, raw_result, session_id=session_id, business_type=business_type)
        return final_result
    except Exception as e:
        logger.exception(f"Ошибка при вызове инструмента {tool_name}: {e}")
        return {"status": "error", "message": str(e)}
