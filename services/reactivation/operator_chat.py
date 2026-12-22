# -*- coding: utf-8 -*-
"""Операторский чат, пауза/возобновление ИИ, ручное управление статусами и запись заказов."""

import logging
import time
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from core.phone_utils import normalize_phone
from database import get_store
from services.reactivation.sessions import (
    DEFAULT_RETENTION_DAYS,
    determine_client_status,
    find_matching_sessions,
    find_target_session,
    get_normalized_session,
    get_primary_notify_info,
    get_reactivated_phones,
)
from services.reactivation.templates import load_salon_clients

logger = logging.getLogger("ai_admin")


def get_client_chat_details(phone: str, b_type: str) -> Dict[str, Any]:
    """Возвращает сообщения, статус и контекст диалога клиента."""
    from core.tenant import get_tenant_primary_channel

    primary_channel = get_tenant_primary_channel(b_type)
    target_store = get_store(b_type)
    norm_phone = normalize_phone(phone)
    all_sessions = target_store.get_all_sessions()
    states_cache = target_store.get_all_session_states()
    target_session = find_target_session(
        phone,
        norm_phone,
        all_sessions,
        target_store=target_store,
        states_cache=states_cache,
        prefer_channel=primary_channel,
    )

    if not target_session:
        clean_phone, chat_id, session_id = get_normalized_session(phone, channel=primary_channel)
    elif target_session.startswith("max_personal_"):
        chat_id = target_session.replace("max_personal_", "")
        st = states_cache.get(target_session, {})
        real = st.get("real_phone") or st.get("phone") or st.get("client_phone")
        clean_phone = normalize_phone(str(real)) if real else (norm_phone or chat_id)
    else:
        chat_id = target_session.replace("whatsapp_", "")
        clean_phone = norm_phone or phone
        if "@c.us" in chat_id:
            clean_phone = chat_id.replace("@c.us", "")
        else:
            st = states_cache.get(target_session, {})
            real = st.get("real_phone") or st.get("phone") or st.get("client_phone")
            if real:
                clean_phone = normalize_phone(str(real)) or clean_phone

    try:
        reactivated_phones = get_reactivated_phones(target_store, retention_days=DEFAULT_RETENTION_DAYS)
        status = determine_client_status(
            phone, norm_phone, reactivated_phones, all_sessions, target_store=target_store, business_type=b_type
        )
        is_sleeping = status == "sleeping"

        if not target_session:
            return {
                "phone": clean_phone,
                "session_id": session_id,
                "business_type": b_type,
                "messages": [],
                "ai_paused": False,
                "is_sleeping": True,
                "status": "sleeping",
                "reactivation_message": "",
            }

        messages = target_store.get_session_messages(target_session)
        state = target_store.get_session_state(target_session)
        ai_paused = (status == "paused") or state.get("ai_paused", False)

        return {
            "phone": clean_phone,
            "session_id": target_session,
            "business_type": b_type,
            "messages": messages,
            "ai_paused": ai_paused,
            "is_sleeping": is_sleeping,
            "status": status,
            "reactivation_message": state.get("reactivation_message", ""),
        }
    except Exception as e:
        logger.error(f"Error reading chat for {phone} ({b_type}): {e}")
        return {
            "phone": clean_phone,
            "session_id": target_session or f"whatsapp_{clean_phone}@c.us",
            "business_type": b_type,
            "messages": [],
            "ai_paused": False,
            "is_sleeping": True,
            "status": "sleeping",
            "reactivation_message": "",
        }


def toggle_client_ai(phone: str, ai_paused: bool, b_type: str) -> None:
    """Переключает статус паузы ИИ для клиента и отправляет уведомление в Telegram."""
    from core.tenant import get_tenant_primary_channel

    primary_channel = get_tenant_primary_channel(b_type)
    target_store = get_store(b_type)
    norm_phone = normalize_phone(phone)
    all_sessions = target_store.get_all_sessions()
    matching_sessions = find_matching_sessions(phone, norm_phone, all_sessions, target_store=target_store)

    if not matching_sessions:
        _, _, session_id = get_normalized_session(phone, channel=primary_channel)
        matching_sessions = [session_id]

    for target_session in matching_sessions:
        state = target_store.get_session_state(target_session)
        state["ai_paused"] = ai_paused
        state["last_paused_notify_time"] = time.time() if ai_paused else 0.0
        target_store.save_session_state(target_session, state)

        chat_id = target_session.replace("whatsapp_", "").replace("max_personal_", "")
        clean_phone = chat_id.replace("@c.us", "")
        logger.info(f"AI state for {clean_phone} ({target_session}, {b_type}) set to paused={ai_paused}")

    from services.telegram_service import notify_admins_telegram

    _, cb_data, disp_id, client_name = get_primary_notify_info(
        matching_sessions, matching_sessions[0], phone, target_store=target_store, default_business_type=b_type
    )

    try:
        if ai_paused:
            notify_text = (
                f"⚠️ <b>ИИ переведен на паузу из Кабинета мастера ({b_type})!</b>\n\n"
                f"👤 <b>Клиент:</b> {client_name}\n"
                f"📞 <b>Контакты:</b> {disp_id}\n\n"
                f"ℹ️ <i>ИИ-ассистент приостановил автоответы по команде из Кабинета мастера.</i>"
            )
            reply_markup = {"inline_keyboard": [[{"text": "▶️ Включить ИИ обратно", "callback_data": cb_data}]]}
            notify_admins_telegram(text=notify_text, business_type=b_type, reply_markup=reply_markup)
        else:
            notify_text = (
                f"🟢 <b>ИИ успешно включен обратно из Кабинета мастера ({b_type})!</b>\n\n"
                f"👤 <b>Клиент:</b> {client_name}\n"
                f"📞 <b>Контакты:</b> {disp_id}\n\n"
                f"ℹ️ <i>ИИ-ассистент возобновил работу с клиентом.</i>"
            )
            notify_admins_telegram(text=notify_text, business_type=b_type)
    except Exception as tg_err:
        logger.error(f"Не удалось отправить уведомление о статусе ИИ в Telegram: {tg_err}")


def send_operator_message(phone: str, text: str, b_type: str) -> List[Dict[str, Any]]:
    """Отправляет ручное сообщение оператора клиенту через соответствующий шлюз и ставит ИИ на паузу."""
    from core.tenant import get_tenant_primary_channel

    primary_channel = get_tenant_primary_channel(b_type)
    target_store = get_store(b_type)
    norm_phone = normalize_phone(phone)
    all_sessions = target_store.get_all_sessions()
    states_cache = target_store.get_all_session_states()
    matching_sessions = find_matching_sessions(
        phone, norm_phone, all_sessions, target_store=target_store, states_cache=states_cache
    )
    target_session = find_target_session(
        phone,
        norm_phone,
        all_sessions,
        target_store=target_store,
        states_cache=states_cache,
        prefer_channel=primary_channel,
    )

    if not target_session:
        clean_phone, chat_id, session_id = get_normalized_session(phone, channel=primary_channel)
        target_session = session_id
        matching_sessions = [session_id]
    else:
        chat_id = target_session.replace("whatsapp_", "").replace("max_personal_", "")
        clean_phone = chat_id.replace("@c.us", "")

    if target_session.startswith("tg_"):
        from api.telegram import send_telegram_message

        parts = target_session.split("_", 2)
        tg_biz = parts[1] if len(parts) > 2 else b_type
        tg_chat = parts[2] if len(parts) > 2 else target_session.replace("tg_", "")
        send_telegram_message(tg_chat, text, business_type=tg_biz)
    elif target_session.startswith("max_personal_") or primary_channel == "max_personal":
        from services.max_personal_service import send_max_personal_message

        st = states_cache.get(target_session, {}) if states_cache else target_store.get_session_state(target_session)
        max_target = str(st.get("max_chat_id") or target_session.replace("max_personal_", ""))
        send_max_personal_message(max_target, text, phone=norm_phone or clean_phone, business_type=b_type)
    elif target_session.startswith("maxbot_") or primary_channel == "maxbot":
        from services.maxbot_service import send_maxbot_message

        st = states_cache.get(target_session, {}) if states_cache else target_store.get_session_state(target_session)
        parts = target_session.split("_", 2)
        max_biz = parts[1] if len(parts) > 2 else b_type
        raw_max_chat = parts[2] if len(parts) > 2 else target_session.replace("maxbot_", "")
        max_chat = str(st.get("maxbot_chat_id") or st.get("chat_id") or raw_max_chat)
        send_maxbot_message(max_chat, text, business_type=max_biz)
    else:
        from services.whatsapp_service import send_whatsapp_message

        send_whatsapp_message(chat_id, text, business_type=b_type)

    messages = target_store.get_session_messages(target_session)
    messages.append({"role": "assistant", "text": text})
    target_store.save_session_messages(target_session, messages)

    now_ts = time.time()
    for s_id in matching_sessions:
        state = target_store.get_session_state(s_id)
        state["ai_paused"] = True
        state["session_active"] = True
        state["last_operator_message_time"] = now_ts
        if "reactivation_message" in state:
            state["reactivation_message"] = ""
        target_store.save_session_state(s_id, state)

    from services.telegram_service import notify_admins_telegram

    _, cb_data, disp_id, client_name = get_primary_notify_info(
        matching_sessions, target_session, phone, target_store=target_store, default_business_type=b_type
    )

    notify_text = (
        f"⚠️ <b>ИИ переведен на паузу (оператор {b_type} ответил из Кабинета мастера)</b>\n\n"
        f"👤 <b>Клиент:</b> {client_name}\n"
        f"📞 <b>Контакты:</b> {disp_id}\n"
        f"💬 <b>Отправлено сообщение:</b> \"{text}\"\n\n"
        f"ℹ️ <i>ИИ-ассистент приостановил автоответы.</i>"
    )
    reply_markup = {"inline_keyboard": [[{"text": "▶️ Включить ИИ обратно", "callback_data": cb_data}]]}
    try:
        notify_admins_telegram(text=notify_text, business_type=b_type, reply_markup=reply_markup)
    except Exception as tg_err:
        logger.error(f"Не удалось отправить уведомление о ручном сообщении в Telegram: {tg_err}")

    return messages


def record_client_order(
    b_type: str,
    name: str,
    phone: str,
    address: str = "",
    descr: str = "",
    products: Optional[List[Any]] = None,
) -> int:
    """Регистрирует успешный заказ/запись в CRM тенанта."""
    target_store = get_store(b_type)
    normalized_phone = normalize_phone(phone)
    mock_order = {
        "business_type": b_type,
        "name": name,
        "phone": normalized_phone,
        "address": address,
        "products": products or [],
        "descr": descr,
        "status": "Реактивирован (Запись)",
    }
    return target_store.add_order(mock_order)


def reset_client_status_and_chat_history(phone: str, b_type: str) -> None:
    """Сбрасывает статус 'записан' (заказы и брони) и историю переписки клиента."""
    from core.tenant import get_tenant_primary_channel

    primary_channel = get_tenant_primary_channel(b_type)
    target_store = get_store(b_type)
    clean_phone, _, session_id = get_normalized_session(phone, channel=primary_channel)
    norm_phone = normalize_phone(phone)

    for p in set([clean_phone, phone, norm_phone, f"+{norm_phone}" if norm_phone else ""]):
        if p:
            target_store.delete_orders_by_phone(p)
            if hasattr(target_store, "delete_bookings_by_phone"):
                target_store.delete_bookings_by_phone(p)

    if hasattr(target_store, "clear_session_by_phone"):
        target_store.clear_session_by_phone(clean_phone)
        if norm_phone and norm_phone != clean_phone:
            target_store.clear_session_by_phone(norm_phone)
        if phone and phone not in (clean_phone, norm_phone):
            target_store.clear_session_by_phone(phone)

    session_ids_to_clear = {
        session_id,
        f"whatsapp_{phone}@c.us",
        f"whatsapp_{norm_phone}@c.us",
        f"whatsapp_+{norm_phone}@c.us",
        f"max_personal_{clean_phone}",
        f"max_personal_{norm_phone}",
        f"max_personal_{phone}",
    }
    for s_id in session_ids_to_clear:
        if s_id:
            target_store.clear_session(s_id)

    logger.info(f"Сброшен статус и история для клиента с телефоном {clean_phone} ({session_id}, {b_type})")


def reset_client_status_only_service(phone: str, b_type: str) -> None:
    """Сбрасывает статус 'записан' и снимает паузу ИИ, сохраняя историю сообщений."""
    from core.tenant import get_tenant_primary_channel

    primary_channel = get_tenant_primary_channel(b_type)
    target_store = get_store(b_type)
    clean_phone, _, session_id = get_normalized_session(phone, channel=primary_channel)
    norm_phone = normalize_phone(phone)
    all_sessions = target_store.get_all_sessions()
    matching_sessions = find_matching_sessions(phone, norm_phone, all_sessions, target_store=target_store)
    if not matching_sessions:
        matching_sessions = [session_id]

    for p in set([clean_phone, phone, norm_phone, f"+{norm_phone}" if norm_phone else ""]):
        if p:
            target_store.delete_orders_by_phone(p)
            if hasattr(target_store, "delete_bookings_by_phone"):
                target_store.delete_bookings_by_phone(p)

    for s_id in matching_sessions:
        state = target_store.get_session_state(s_id)
        if state and state.get("ai_paused"):
            state["ai_paused"] = False
            state["last_paused_notify_time"] = 0.0
            target_store.save_session_state(s_id, state)

    logger.info(f"Сброшен статус клиента {clean_phone} ({b_type}) без удаления сообщений")


def set_client_status_service(phone: str, status: str, b_type: str) -> str:
    """Устанавливает статус клиента вручную: 'active', 'paused', 'reactivated', 'sleeping'."""
    from core.tenant import get_tenant_primary_channel

    primary_channel = get_tenant_primary_channel(b_type)
    target_store = get_store(b_type)
    clean_phone, _, session_id = get_normalized_session(phone, channel=primary_channel)
    norm_phone = normalize_phone(phone)
    all_sessions = target_store.get_all_sessions()
    matching_sessions = find_matching_sessions(phone, norm_phone, all_sessions, target_store=target_store)
    if not matching_sessions:
        matching_sessions = [session_id]

    target_status = (status or "").lower().strip()

    if target_status == "reactivated":
        for s_id in matching_sessions:
            state = target_store.get_session_state(s_id)
            state["ai_paused"] = False
            target_store.save_session_state(s_id, state)

        client_name = "Клиент"
        for c in load_salon_clients(business_type=b_type):
            if normalize_phone(c.get("phone", "")) == norm_phone:
                client_name = c.get("name", "Клиент")
                break

        target_store.add_order(
            {
                "business_type": b_type,
                "name": client_name,
                "phone": norm_phone,
                "address": "",
                "products": [],
                "descr": "Ручная отметка статуса 'Записан'",
                "status": "Реактивирован (Запись)",
            }
        )

    elif target_status in ("paused", "active", "sleeping"):
        for p in set([clean_phone, phone, norm_phone, f"+{norm_phone}" if norm_phone else ""]):
            if p:
                target_store.delete_orders_by_phone(p)
                if hasattr(target_store, "delete_bookings_by_phone"):
                    target_store.delete_bookings_by_phone(p)
        for s_id in matching_sessions:
            state = target_store.get_session_state(s_id)
            if target_status == "paused":
                state["ai_paused"] = True
                state["last_paused_notify_time"] = time.time()
            elif target_status == "active":
                state["ai_paused"] = False
                state["last_paused_notify_time"] = 0.0
                state["updated_at"] = datetime.now().isoformat()
            else:
                state["ai_paused"] = False
                state["last_campaign_send"] = 0
                state["updated_at"] = (datetime.now() - timedelta(days=60)).isoformat()
            target_store.save_session_state(s_id, state)

    logger.info(f"Статус клиента {clean_phone} ({b_type}) вручную изменен на '{target_status}'")
    return target_status
