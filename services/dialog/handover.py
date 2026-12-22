# -*- coding: utf-8 -*-
"""Обработка эскалации на человека (handover) и уведомлений в Telegram для любого тенанта."""

import logging
import re
import time

from core.phone_utils import format_display_phone, is_valid_phone
from core.tenant import get_tenant_specialist_name
from core.utils import sanitize_user_input
from services.dialog._compat import get_notify_admins_telegram
from services.dialog.locks import DialogResult, get_unpause_callback_data
from services.journey_service import track_journey_event
from services.order_service import resolve_real_phone

logger = logging.getLogger("ai_admin")

_VERBAL_HANDOVER_PATTERNS = (
    r"уточню\s+(?:цену|стоимость|наличие)",
    r"уточнить\s+(?:цену|стоимость|наличие)",
    r"уточню\s+у\s+татьян",
    r"уточнить\s+у\s+татьян",
    r"переда[мю]\s+(?:\w+\s+){0,2}?татьян",
    r"татьян\w*\s+(?:ответит|свяжется|проверит\s+(?:состав|фото|крем)|подбер[её]т\s+(?:подходящ\w*\s+)?крем)",
    r"администратор\s+(?:ответит|свяжется)",
    r"свяжемся\s+для\s+уточнения",
    r"уточню\s+у\s+администратор",
    r"уточню\s+у\s+(?:мастер\w*|косметолог\w*|специалист\w*)",
    r"уточнить\s+у\s+(?:мастер\w*|косметолог\w*|специалист\w*)",
    r"переда[мю]\s+(?:\w+\s+){0,2}?(?:мастер\w*|косметолог\w*|специалист\w*|администратор\w*)",
    r"(?:мастер|косметолог|специалист)\w*\s+(?:ответит|свяжется|проверит|подбер[её]т)",
)


def get_verbal_handover_patterns(business_type: str = "gladkaya") -> tuple[str, ...]:
    """Возвращает паттерны словесного хэндовера, включая имя специалиста текущего тенанта."""
    patterns = list(_VERBAL_HANDOVER_PATTERNS)
    try:
        spec = get_tenant_specialist_name(business_type).strip().lower()
        if spec and len(spec) >= 3:
            stem = spec[:-1] if len(spec) > 3 and spec[-1] in "аяеёиоуыэю" else spec
            esc = re.escape(stem)
            patterns.extend(
                [
                    rf"уточню\s+(?:[\w]+\s+){{0,2}}?у\s+{esc}\w*",
                    rf"уточнить\s+(?:[\w]+\s+){{0,2}}?у\s+{esc}\w*",
                    rf"переда[мю]\s+(?:\w+\s+){{0,2}}?{esc}\w*",
                    rf"{esc}\w*\s+(?:ответит|свяжется|проверит|подбер[её]т)",
                ]
            )
    except Exception:
        pass
    return tuple(patterns)


def _handle_human_handover(
    session_id: str,
    user_message: str,
    business_type: str,
    channel: str,
    chat_id: str,
    sender_phone: str,
    client_name: str,
    active_store,
    session_state: dict,
) -> DialogResult:
    """Обрабатывает явный запрос человека: ставит сессию на паузу, шлёт уведомление в Telegram и фиксирует эскалацию."""
    logger.info(f"[DialogEngine] Сессия {session_id}. Запрос человека в тексте: '{user_message}'. Переводим на паузу.")

    disp_name = client_name or session_state.get("name") or session_state.get("client_name") or "Клиент"
    if not sender_phone or not is_valid_phone(sender_phone):
        resolved_p = resolve_real_phone(client_name=disp_name, store=active_store, session_id=session_id)
        if resolved_p and is_valid_phone(resolved_p):
            sender_phone = resolved_p
            session_state["phone"] = resolved_p
            session_state["client_phone"] = resolved_p

    session_messages = active_store.get_session_messages(session_id)
    sanitized_text = sanitize_user_input(user_message)
    user_msgs = [m.get("text") for m in session_messages if m.get("role") == "user"]
    if not (user_msgs and user_msgs[-1] == sanitized_text):
        session_messages.append({"role": "user", "text": sanitized_text})

    handover_reply = (
        "Минутку, передаю ваш запрос администратору. "
        "Пожалуйста, подождите, наш сотрудник свяжется с вами в ближайшее время! 🌸"
    )
    session_messages.append({"role": "assistant", "text": handover_reply})
    active_store.save_session_messages(session_id, session_messages)
    active_store.log_dialog_message(
        session_id=session_id,
        role="assistant",
        text=handover_reply,
        client_phone=sender_phone or "",
        channel=channel or "unknown",
        business_type=business_type or "general",
    )

    session_state["ai_paused"] = True
    session_state["session_active"] = True
    session_state["last_paused_notify_time"] = time.time()
    active_store.save_session_state(session_id, session_state)

    disp_phone = format_display_phone(sender_phone, chat_id)
    cb_data = get_unpause_callback_data(channel, chat_id)

    notify_text = (
        f"🔔 <b>ВНИМАНИЕ! Клиент запросил человека ({channel.upper()})!</b>\n\n"
        f"👤 <b>Клиент:</b> {disp_name}\n"
        f"📞 <b>Контакты:</b> {disp_phone}\n"
        f"💬 <b>Сообщение:</b> \"{user_message}\"\n\n"
        f"ℹ️ <i>ИИ приостановил автоответы. Ответьте клиенту вручную.</i>"
    )
    reply_markup = {"inline_keyboard": [[{"text": "▶️ Включить ИИ обратно", "callback_data": cb_data}]]}
    try:
        get_notify_admins_telegram()(text=notify_text, business_type=business_type, reply_markup=reply_markup)
    except Exception as tg_err:
        logger.error(f"[DialogEngine] Ошибка отправки уведомления о handover в Telegram: {tg_err}")

    track_journey_event(
        store=active_store,
        session_id=session_id,
        user_message=user_message,
        assistant_reply=handover_reply,
        business_type=business_type,
        client_phone=sender_phone or "",
        is_handover=True,
        is_paused=True,
    )

    return DialogResult(
        reply_text=handover_reply,
        is_paused=True,
        is_handover=True,
        status="handover",
    )


def _handle_verbal_handover_notifications(
    session_id: str,
    user_message: str,
    ai_raw_reply: str,
    cleaned_reply: str,
    business_type: str,
    channel: str,
    chat_id: str,
    sender_phone: str,
    client_name: str,
    session_state: dict,
    active_store,
) -> bool:
    """Определяет эскалацию на человека из ответа LLM и шлёт алерт в Telegram."""
    is_llm_handover = bool(
        re.search(r"\\*\[\\*TRANSFER\\*[-_]\\*TO\\*[-_]\\*(?:HUMAN|OPERATOR|ADMIN)\\*\]", ai_raw_reply, re.IGNORECASE)
    )
    reply_lower = cleaned_reply.lower()
    has_order_tag = "[ORDER_JSON]" in ai_raw_reply.upper()
    patterns = get_verbal_handover_patterns(business_type)
    is_verbal_handover = (not has_order_tag) and any(re.search(p, reply_lower) for p in patterns)
    is_price_clarification = is_verbal_handover and any(
        kw in reply_lower for kw in ("цен", "стоимост", "налич", "крем", "товар", "средств", "состав")
    )
    should_handover = is_llm_handover or is_verbal_handover

    if should_handover:
        logger.info(f"[DialogEngine] Сессия {session_id}. Обнаружена передача человеку. Переводим сессию на паузу.")
        session_state["ai_paused"] = True
        session_state["session_active"] = True
        session_state["last_paused_notify_time"] = time.time()
        active_store.save_session_state(session_id, session_state)

        disp_phone = format_display_phone(sender_phone, chat_id)
        disp_name = client_name or session_state.get("name") or session_state.get("client_name") or "Клиент"
        cb_data = get_unpause_callback_data(channel, chat_id)

        summary_text = ""
        recent_context = ""
        try:
            from services.dialog_summary_service import generate_handover_summary_deepseek

            hist_msgs = active_store.get_session_messages(session_id) or []
            summary_text, recent_context = generate_handover_summary_deepseek(
                history=hist_msgs,
                user_message=user_message,
                ai_reply=cleaned_reply,
                client_name=disp_name,
                business_type=business_type,
            )
        except Exception as e_sum:
            logger.warning(f"[DialogEngine] Не удалось сгенерировать выжимку DeepSeek: {e_sum}")

        summary_block = f"📋 <b>Суть обращения (DeepSeek):</b>\n{summary_text}\n\n" if summary_text else ""
        context_block = f"📜 <b>Контекст диалога:</b>\n{recent_context}\n\n" if recent_context else ""

        from llm import clean_response_text

        clean_user_req = clean_response_text(user_message).strip()

        if is_price_clarification:
            notify_text = (
                f"🔔 <b>ВНИМАНИЕ! Требуется связаться с клиентом для уточнения цены / наличия товара ({channel.upper()})!</b>\n\n"
                f"👤 <b>Клиент:</b> {disp_name}\n"
                f"📞 <b>Контакты:</b> {disp_phone}\n\n"
                f"{summary_block}"
                f"{context_block}"
                f"💬 <b>Запрос клиента:</b> \"{clean_user_req}\"\n"
                f"📝 <b>Задача мастеру:</b> Связаться с клиентом для уточнения точной цены/наличия товара к визиту.\n\n"
                f"ℹ️ <i>ИИ приостановил автоответы. Подключитесь к диалогу вручную.</i>"
            )
        else:
            notify_text = (
                f"🔔 <b>ВНИМАНИЕ! ИИ передал диалог администратору ({channel.upper()})!</b>\n\n"
                f"👤 <b>Клиент:</b> {disp_name}\n"
                f"📞 <b>Контакты:</b> {disp_phone}\n\n"
                f"{summary_block}"
                f"{context_block}"
                f"💬 <b>Запрос клиента:</b> \"{clean_user_req}\"\n\n"
                f"ℹ️ <i>ИИ приостановил автоответы. Подключитесь к диалогу вручную.</i>"
            )

        reply_markup = {"inline_keyboard": [[{"text": "▶️ Включить ИИ обратно", "callback_data": cb_data}]]}
        try:
            get_notify_admins_telegram()(text=notify_text, business_type=business_type, reply_markup=reply_markup)
        except Exception as tg_err:
            logger.error(f"[DialogEngine] Ошибка отправки уведомления о handover в Telegram: {tg_err}")
    return should_handover
