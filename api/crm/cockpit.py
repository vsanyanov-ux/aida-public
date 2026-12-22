# -*- coding: utf-8 -*-
"""
api.crm.cockpit
===============
Модуль «Live Pilot Cockpit» (Пульт живого пилота) для сквозного контроля диалогов:
- Учет 3 цифровых ролей: 🛎️ Ресепшионист (MaxBot), 💼 Менеджер Заботы (MaxPersonal/WA), 📝 Секретарь
- Мульти-тенантность (Татьяна Гладкая vs Александра)
- Светофор внимания (🔴 Handover/Ошибки, 🟡 Автопауза/Мастер с телефона, 🟢 Записаны)
- 1-Click Flywheel Correction: мгновенное сохранение эталона в Few-Shot базу.
"""

from datetime import datetime
import json
import logging
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from api.dependencies import verify_crm_auth
from core.tenant import enforce_user_business_type, get_all_tenants, get_tenant_config
from database import get_store

logger = logging.getLogger("ai_admin.api.crm.cockpit")


def verify_cockpit_admin(current_user: dict = Depends(verify_crm_auth)) -> dict:
    """Ограничивает доступ к Live Pilot Cockpit только главному администратору."""
    role = (current_user.get("role") or "").lower()
    username = (current_user.get("username") or "").lower()
    if role != "admin" and username != "admin":
        raise HTTPException(
            status_code=403,
            detail="Доступ к Live Pilot Cockpit разрешен только администраторам.",
        )
    return current_user


router = APIRouter(
    prefix="/crm/cockpit",
    tags=["CRM Live Pilot Cockpit"],
    dependencies=[Depends(verify_cockpit_admin)],
)


class FlywheelQuickCorrectionRequest(BaseModel):
    session_id: str = Field(..., description="ID сессии диалога")
    business_type: Optional[str] = Field(None, description="Тенант (gladkaya или test)")
    user_query: str = Field(..., description="Вопрос клиента / реплика контекста")
    bot_response: str = Field(..., description="Исходный ответ цифрового сотрудника")
    correction: str = Field(..., description="Эталонный ответ оператора/косметолога")
    tag: Optional[str] = Field("live_cockpit", description="Тег для фильтрации в Few-Shot")


class ToggleSessionAIRequest(BaseModel):
    session_id: str = Field(..., description="ID сессии")
    business_type: Optional[str] = Field(None, description="Тенант")
    ai_paused: bool = Field(..., description="True - поставить на паузу, False - включить ИИ")


def _classify_employee(session_id: str, channel: str) -> Dict[str, str]:
    """Определяет цифрового сотрудника по типу сессии и каналу."""
    s_lower = session_id.lower()
    ch_lower = (channel or "").lower()

    if s_lower.startswith("maxbot_") or ch_lower == "maxbot":
        return {
            "role": "receptionist",
            "label": "🛎️ Ресепшионист MaxBot",
            "badge_class": "badge-receptionist",
            "color": "#10b981",
        }
    elif s_lower.startswith("max_personal_") or ch_lower == "max_personal":
        return {
            "role": "manager",
            "label": "💼 Менеджер Заботы (MAX)",
            "badge_class": "badge-manager-max",
            "color": "#3b82f6",
        }
    elif s_lower.startswith("whatsapp_") or ch_lower == "whatsapp":
        return {
            "role": "manager_wa",
            "label": "💼 Менеджер Заботы (WhatsApp)",
            "badge_class": "badge-manager-wa",
            "color": "#22c55e",
        }
    elif s_lower.startswith("tg_") or s_lower.startswith("telegram_") or ch_lower == "telegram":
        return {
            "role": "telegram_bot",
            "label": "🤖 Telegram Ассистент",
            "badge_class": "badge-assistant-tg",
            "color": "#0ea5e9",
        }
    return {
        "role": "assistant",
        "label": "🤖 Цифровой сотрудник",
        "badge_class": "badge-assistant-default",
        "color": "#8b5cf6",
    }


def _extract_phone_from_session(session_id: str) -> str:
    """Извлекает чистый телефон из session_id."""
    cleaned = session_id
    for prefix in ["maxbot_", "max_personal_", "whatsapp_", "tg_", "web_"]:
        if cleaned.startswith(prefix):
            cleaned = cleaned[len(prefix):]
            break
    cleaned = cleaned.replace("@c.us", "").strip()
    return cleaned


@router.get("/summary")
async def get_cockpit_summary(
    business_type: Optional[str] = Query(None),
    current_user: dict = Depends(verify_crm_auth)
) -> Dict[str, Any]:
    """Сводка живого мониторинга для пилота: счетчики статусов и ролей."""
    from core.tenant import is_admin_user

    if business_type in (None, "all") and is_admin_user(current_user):
        target_tenants = ["gladkaya", "test"]
    else:
        b_type = enforce_user_business_type(current_user, business_type)
        target_tenants = [b_type] if b_type and b_type != "all" else ["gladkaya", "test"]

    total_sessions = 0
    attention_count = 0
    paused_count = 0
    booked_count = 0
    receptionist_count = 0
    manager_count = 0

    tenant_stats: Dict[str, Any] = {}

    for t_slug in target_tenants:
        store = get_store(t_slug)
        t_cfg = get_tenant_config(t_slug)
        all_sessions = store.get_all_sessions()
        states_cache = store.get_all_session_states()
        
        t_att = 0
        t_pau = 0
        t_book = 0

        for sid in all_sessions:
            total_sessions += 1
            st = states_cache.get(sid, {})
            is_paused = bool(st.get("ai_paused", False))
            has_handover = bool(st.get("handover_active", False) or st.get("requires_operator", False))
            has_booking = bool(st.get("last_booking_id") or st.get("order_registered"))

            if has_handover:
                attention_count += 1
                t_att += 1
            if is_paused:
                paused_count += 1
                t_pau += 1
            if has_booking:
                booked_count += 1
                t_book += 1

            emp = _classify_employee(sid, st.get("channel", ""))
            if emp["role"] == "receptionist":
                receptionist_count += 1
            elif emp["role"].startswith("manager"):
                manager_count += 1

        tenant_stats[t_slug] = {
            "name": t_cfg.get("specialist_name", t_slug.capitalize()),
            "display_name": t_cfg.get("display_name", t_slug),
            "sessions_count": len(all_sessions),
            "attention": t_att,
            "paused": t_pau,
            "booked": t_book,
        }

    return {
        "status": "success",
        "timestamp": datetime.now().isoformat(),
        "total_sessions": total_sessions,
        "attention_count": attention_count,
        "paused_count": paused_count,
        "booked_count": booked_count,
        "receptionist_count": receptionist_count,
        "manager_count": manager_count,
        "tenants": tenant_stats,
    }


@router.get("/feed")
async def get_cockpit_feed(
    business_type: Optional[str] = Query(None),
    filter_status: Optional[str] = Query("all", description="all, attention, paused, booked, active"),
    role: Optional[str] = Query("all", description="all, receptionist, manager"),
    limit: int = Query(50, le=100),
    current_user: dict = Depends(verify_crm_auth)
) -> Dict[str, Any]:
    """Лента живых сессий диалогов с классификацией участников и статусов."""
    b_type = enforce_user_business_type(current_user, business_type)
    target_tenants = [b_type] if b_type and b_type != "all" else ["gladkaya", "test"]

    feed_items: List[Dict[str, Any]] = []

    for t_slug in target_tenants:
        store = get_store(t_slug)
        t_cfg = get_tenant_config(t_slug)
        specialist = t_cfg.get("specialist_name", "Косметолог")
        
        all_sessions = store.get_all_sessions()
        states_cache = store.get_all_session_states()

        for sid in all_sessions:
            st = states_cache.get(sid, {})
            ch = st.get("channel", "")
            emp = _classify_employee(sid, ch)

            if role != "all":
                if role == "receptionist" and emp["role"] != "receptionist":
                    continue
                if role == "manager" and not emp["role"].startswith("manager"):
                    continue

            is_paused = bool(st.get("ai_paused", False))
            has_handover = bool(st.get("handover_active", False) or st.get("requires_operator", False))
            has_booking = bool(st.get("last_booking_id") or st.get("order_registered"))

            # Определение статуса
            if has_handover:
                item_status = "attention"
                status_label = "🔴 Нужна помощь"
                status_color = "#ef4444"
            elif is_paused:
                item_status = "paused"
                status_label = "🟡 Мастер у руля"
                status_color = "#f59e0b"
            elif has_booking:
                item_status = "booked"
                status_label = "🟢 Записан"
                status_color = "#10b981"
            else:
                item_status = "active"
                status_label = "⚪ В диалоге"
                status_color = "#94a3b8"

            if filter_status != "all" and item_status != filter_status:
                continue

            # Получаем последнюю реплику
            msgs = store.get_session_messages(sid)
            last_text = ""
            last_sender = "unknown"
            last_time = st.get("updated_at") or ""

            if msgs:
                last_m = msgs[-1]
                last_text = last_m.get("text", "")
                r = last_m.get("role", "")
                if r == "user":
                    last_sender = "master" if last_m.get("is_operator") else "client"
                else:
                    last_sender = emp["role"]

            phone = st.get("phone") or st.get("client_phone") or _extract_phone_from_session(sid)
            name = st.get("client_name") or st.get("name") or "Клиент"

            feed_items.append({
                "session_id": sid,
                "phone": phone,
                "name": name,
                "business_type": t_slug,
                "specialist_name": specialist,
                "employee_role": emp["role"],
                "employee_label": emp["label"],
                "employee_color": emp["color"],
                "status": item_status,
                "status_label": status_label,
                "status_color": status_color,
                "ai_paused": is_paused,
                "has_handover": has_handover,
                "messages_count": len(msgs),
                "last_message_text": last_text[:120] + ("..." if len(last_text) > 120 else ""),
                "last_message_sender": last_sender,
                "updated_at": last_time,
            })

    # Сортируем: сначала те, что требуют внимания, затем на паузе, затем по дате
    status_order = {"attention": 0, "paused": 1, "active": 2, "booked": 3}
    feed_items.sort(key=lambda x: (status_order.get(x["status"], 99), -(x.get("messages_count") or 0)))

    return {
        "status": "success",
        "count": len(feed_items[:limit]),
        "items": feed_items[:limit]
    }


@router.post("/flywheel-correct")
async def save_flywheel_quick_correction(
    payload: FlywheelQuickCorrectionRequest,
    request: Request,
    current_user: dict = Depends(verify_crm_auth)
) -> Dict[str, Any]:
    """1-Click Flywheel Correction: мгновенное сохранение исправленного эталона."""
    b_type = enforce_user_business_type(current_user, payload.business_type)
    target_store = get_store(b_type)

    logger.info(
        f"[Cockpit Flywheel] Исправление диалога {payload.session_id} ({b_type}) оператором {current_user.get('username')}: "
        f"query='{payload.user_query[:50]}...', correction='{payload.correction[:50]}...'"
    )

    # 1. Сохраняем в таблицу обратной связи dialog_feedback
    fb_id = target_store.feedback.save_feedback(
        session_id=payload.session_id,
        user_query=payload.user_query,
        bot_response=payload.bot_response,
        feedback_type="correction",
        score=0.0,
        correction_text=payload.correction,
        business_type=b_type,
    )

    # 2. Мгновенно продвигаем в Few-Shot базу примеров
    example_id = target_store.few_shot.add_example(
        business_type=b_type,
        user_query=payload.user_query,
        ideal_response=payload.correction,
        category=f"cockpit_{payload.tag}",
        source=f"cockpit_fb_{fb_id}"
    )
    target_store.feedback.mark_promoted(fb_id)

    return {
        "status": "success",
        "feedback_id": fb_id,
        "example_id": example_id,
        "message": "✨ Эталон сохранен в Few-Shot базу! Цифровой сотрудник сразу усвоил исправление.",
    }


@router.post("/toggle-ai")
async def toggle_cockpit_session_ai(
    payload: ToggleSessionAIRequest,
    current_user: dict = Depends(verify_crm_auth)
) -> Dict[str, Any]:
    """Переключение состояния паузы ИИ для сессии прямо из Live Cockpit."""
    b_type = enforce_user_business_type(current_user, payload.business_type)
    target_store = get_store(b_type)

    st = target_store.get_session_state(payload.session_id)
    st["ai_paused"] = payload.ai_paused
    if not payload.ai_paused:
        st["handover_active"] = False
        st["requires_operator"] = False

    target_store.save_session_state(payload.session_id, st)
    
    # Также обновляем состояние в клиентах если привязан телефон
    phone = st.get("phone") or st.get("client_phone")
    if phone:
        from services.reactivation.operator_chat import toggle_client_ai
        toggle_client_ai(phone=phone, ai_paused=payload.ai_paused, b_type=b_type)

    return {
        "status": "success",
        "session_id": payload.session_id,
        "ai_paused": payload.ai_paused,
        "message": f"ИИ {'поставлен на паузу' if payload.ai_paused else 'успешно активирован'}"
    }
