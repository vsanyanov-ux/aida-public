# -*- coding: utf-8 -*-
"""Главный оркестратор хода диалога (Unified Dialog Engine)."""

import asyncio
import logging
import re
import threading
import time
import uuid

from agent_manager import agent_manager
from core.config import YANDEX_API_KEY, YANDEX_FOLDER_ID
from core.phone_utils import format_display_phone, is_dummy_phone, is_valid_phone, normalize_phone
from core.tenant import get_tenant_specialist_name
from core.utils import is_human_handover_requested, is_llm_error_response, sanitize_user_input
from llm import clean_response_text, extract_order_json, trim_history_by_tokens
from metrics import observe, propagate_attributes
from services.chat_service import check_and_process_slot_request
from services.dialog._compat import get_call_yandex_gpt, get_notify_admins_telegram, get_store_fn
from services.dialog.context_builder import _assemble_turn_context
from services.dialog.guardrails import (
    _apply_dialog_guardrails,
    _check_slot_with_reflection,
    _normalize_and_enrich_order,
    is_business_autoresponder,
)
from services.dialog.handover import _handle_human_handover, _handle_verbal_handover_notifications
from services.dialog.locks import DialogResult, _get_session_lock, get_unpause_callback_data
from services.dialog.order_actions import _apply_order_and_cancel_tools
from services.journey_service import track_journey_event
from services.order_service import normalize_order_keys, resolve_real_phone

logger = logging.getLogger("ai_admin")


def _init_turn_phone_and_logging(
    session_id: str,
    user_message: str,
    business_type: str,
    channel: str,
    chat_id: str,
    sender_phone: str,
    client_name: str,
    session_state: dict,
    active_store,
) -> str:
    """Определяет валидный телефон и логирует входящее сообщение пользователя."""
    disp_name = client_name or session_state.get("name") or session_state.get("client_name") or ""
    clean_chat_phone = chat_id.split("@")[0] if (chat_id and "@" in str(chat_id) and str(chat_id).endswith("@c.us")) else ""
    authoritative_chat_phone = (
        normalize_phone(clean_chat_phone)
        if clean_chat_phone and is_valid_phone(clean_chat_phone) and not is_dummy_phone(clean_chat_phone)
        else ""
    )

    if authoritative_chat_phone and (not sender_phone or normalize_phone(sender_phone) != authoritative_chat_phone):
        sender_phone = authoritative_chat_phone

    if not sender_phone or not is_valid_phone(sender_phone):
        resolved_phone = resolve_real_phone(
            order_phone=None
            if str(chat_id).endswith("@lid")
            else (session_state.get("phone") or session_state.get("client_phone") or session_state.get("real_phone")),
            sender_phone=sender_phone,
            chat_id=chat_id,
            client_name=disp_name or client_name,
            store=active_store,
            session_id=session_id,
        )
        if resolved_phone and is_valid_phone(resolved_phone):
            sender_phone = resolved_phone

    if sender_phone and is_valid_phone(sender_phone):
        norm_sp = normalize_phone(sender_phone)
        if (
            session_state.get("real_phone") != norm_sp
            or session_state.get("phone") != norm_sp
            or session_state.get("client_phone") != norm_sp
        ):
            session_state["phone"] = norm_sp
            session_state["client_phone"] = norm_sp
            session_state["real_phone"] = norm_sp
            active_store.save_session_state(session_id, session_state)

    if user_message and not user_message.startswith("<system_feedback>"):
        active_store.log_dialog_message(
            session_id=session_id,
            role="user",
            text=user_message,
            client_phone=sender_phone or "",
            channel=channel or "unknown",
            business_type=business_type or "general",
        )
    return sender_phone


def _finalize_turn_and_journey(
    session_id: str,
    user_message: str,
    cleaned_reply: str,
    business_type: str,
    channel: str,
    sender_phone: str,
    order_data: dict,
    order_created: bool,
    should_handover: bool,
    session_messages: list,
    active_store,
) -> DialogResult:
    """Сохраняет финальное сообщение ассистента в историю и логирует событие Customer Journey."""
    if cleaned_reply and (not session_messages or session_messages[-1].get("text") != cleaned_reply):
        session_messages.append({"role": "assistant", "text": cleaned_reply})
        active_store.save_session_messages(session_id, session_messages)

    if cleaned_reply and cleaned_reply.strip():
        active_store.log_dialog_message(
            session_id=session_id,
            role="assistant",
            text=cleaned_reply,
            client_phone=sender_phone or "",
            channel=channel or "unknown",
            business_type=business_type or "general",
        )

    track_journey_event(
        store=active_store,
        session_id=session_id,
        user_message=user_message,
        assistant_reply=cleaned_reply,
        business_type=business_type,
        client_phone=sender_phone or (order_data.get("phone") if order_data else ""),
        order_data=order_data,
        order_created=order_created,
        is_handover=should_handover,
        is_paused=should_handover,
    )

    return DialogResult(
        reply_text=cleaned_reply,
        order_created=order_created,
        order_data=order_data or {},
        is_paused=should_handover,
        is_handover=should_handover,
        status="handover" if should_handover else "ok",
    )


def _invoke_llm_and_slots(
    session_id: str,
    user_message: str,
    business_type: str,
    channel: str,
    trace_id: str,
    additional_context: str,
    active_store,
) -> tuple[str, list, bool]:
    """Подготавливает историю, вызывает LLM и обрабатывает запрос слотов."""
    session_messages = active_store.get_session_messages(session_id)
    if user_message and not user_message.strip().startswith("<system_feedback>"):
        session_messages.append({"role": "user", "text": sanitize_user_input(user_message)})
        active_store.save_session_messages(session_id, session_messages)

    session_state = active_store.get_session_state(session_id) or {}
    reset_idx = int(session_state.get("broadcast_reset_index") or 0)
    visible_messages = session_messages[reset_idx:] if 0 < reset_idx < len(session_messages) else session_messages

    clean_history_messages = []
    for m in visible_messages:
        if not isinstance(m, dict):
            continue
        raw_t = str(m.get("text", ""))
        if raw_t.strip().startswith("<system_feedback>"):
            continue
        if m.get("role") == "assistant" and ("ORDER_JSON" in raw_t.upper() or "CANCEL_JSON" in raw_t.upper()):
            raw_t = re.sub(
                r"\[/?(?:ORDER|CANCEL)[-_]JSON\].*?\[/(?:ORDER|CANCEL)[-_]JSON\]",
                "",
                raw_t,
                flags=re.DOTALL | re.IGNORECASE,
            ).strip()
        clean_history_messages.append({**m, "text": raw_t})

    if user_message and user_message.strip().startswith("<system_feedback>"):
        clean_fb = re.sub(r"<\/?system_feedback>", "", user_message.strip()).strip()
        clean_history_messages.append({"role": "user", "text": f"[Инструкция управления]: {clean_fb}"})

    history = trim_history_by_tokens(clean_history_messages)
    logger.info(f"[DialogEngine] ({business_type}/{channel}) Сессия {session_id}. Запрос к LLM: {user_message}")

    call_llm_fn = get_call_yandex_gpt()
    ai_raw_reply = call_llm_fn(
        YANDEX_API_KEY,
        YANDEX_FOLDER_ID,
        history,
        business_type,
        session_id=session_id,
        trace_id=trace_id,
        additional_context=additional_context,
    )
    logger.info(f"[DialogEngine] ({business_type}/{channel}) Сессия {session_id}. Ответ LLM: {ai_raw_reply}")

    if is_llm_error_response(ai_raw_reply):
        if session_messages:
            session_messages.pop()
            active_store.save_session_messages(session_id, session_messages)
        return "", session_messages, True

    ai_raw_reply = check_and_process_slot_request(
        session_id,
        ai_raw_reply,
        business_type,
        trace_id=trace_id,
        additional_context=additional_context,
    )
    session_messages = active_store.get_session_messages(session_id)
    return ai_raw_reply, session_messages, False


@observe(name="process-dialog-turn")
async def process_dialog_turn(
    session_id: str,
    user_message: str,
    business_type: str,
    channel: str = "web",
    chat_id: str = "",
    sender_phone: str = "",
    client_name: str = "",
    is_unpause_trigger: bool = False,
    trace_id: str = None,
) -> DialogResult:
    """Единый диалоговый движок с по-сессионной FIFO-сериализацией."""
    sess_lock = _get_session_lock(session_id)
    cancel_ev = threading.Event()
    ticket = None
    acquired = sess_lock.try_lock_nowait()
    try:
        if not acquired:
            ticket = sess_lock.reserve()
            acquired = await asyncio.to_thread(sess_lock.acquire_ticket, ticket, cancel_ev)
        if not acquired:
            return DialogResult(status="ignored")
        return await _process_dialog_turn_locked(
            session_id=session_id,
            user_message=user_message,
            business_type=business_type,
            channel=channel,
            chat_id=chat_id,
            sender_phone=sender_phone,
            client_name=client_name,
            is_unpause_trigger=is_unpause_trigger,
            trace_id=trace_id,
        )
    except BaseException:
        cancel_ev.set()
        if not acquired and ticket is not None:
            sess_lock.cancel_ticket(ticket)
        raise
    finally:
        cancel_ev.set()
        if acquired:
            sess_lock.release()


async def _process_dialog_turn_locked(
    session_id: str,
    user_message: str,
    business_type: str,
    channel: str = "web",
    chat_id: str = "",
    sender_phone: str = "",
    client_name: str = "",
    is_unpause_trigger: bool = False,
    trace_id: str = None,
) -> DialogResult:
    """Внутренняя реализация хода диалога под блокировкой сессии."""
    if not trace_id:
        trace_id = uuid.uuid4().hex

    with propagate_attributes(session_id=session_id, metadata={"business_type": business_type, "channel": channel}):
        agent = agent_manager.get_agent(business_type)
        active_store = get_store_fn()(business_type)
        session_state = active_store.get_session_state(session_id)

        sender_phone = _init_turn_phone_and_logging(
            session_id, user_message, business_type, channel, chat_id, sender_phone, client_name, session_state, active_store
        )

        if not is_unpause_trigger and not user_message.startswith("<system_feedback>"):
            from services.campaign_manager import is_opt_out_message, mark_client_opted_out

            if is_opt_out_message(user_message):
                was_paused = bool(session_state.get("ai_paused"))
                mark_client_opted_out(active_store, phone=sender_phone, session_id=session_id, reason="стоп")
                logger.info(f"[DialogEngine] Клиент {sender_phone or session_id} отписан по ключевому слову «стоп».")
                session_messages = active_store.get_session_messages(session_id)
                sanitized_text = sanitize_user_input(user_message)
                user_msgs = [m.get("text") for m in session_messages if m.get("role") == "user"]
                if not (user_msgs and user_msgs[-1] == sanitized_text):
                    session_messages.append({"role": "user", "text": sanitized_text})
                if was_paused:
                    active_store.save_session_messages(session_id, session_messages)
                    return DialogResult(is_paused=True, status="paused")
                opt_out_reply = "Понял вас, отписал от рассылок и больше не буду беспокоить. Хорошего дня!"
                session_messages.append({"role": "assistant", "text": opt_out_reply})
                active_store.save_session_messages(session_id, session_messages)
                return DialogResult(reply_text=opt_out_reply, status="opted_out")

        if session_state.get("ai_paused") and not is_unpause_trigger:
            logger.info(f"[DialogEngine] Сессия {session_id} на паузе (ИИ отключен).")
            session_messages = active_store.get_session_messages(session_id)
            sanitized_text = sanitize_user_input(user_message)
            user_msgs = [m.get("text") for m in session_messages if m.get("role") == "user"]
            is_new_paused_msg = bool(sanitized_text) and not (user_msgs and user_msgs[-1] == sanitized_text)
            if is_new_paused_msg:
                session_messages.append({"role": "user", "text": sanitized_text})
                active_store.save_session_messages(session_id, session_messages)
                if not sanitized_text.startswith("<system_feedback>"):
                    disp_name = client_name or session_state.get("name") or session_state.get("client_name") or "Клиент"
                    disp_phone = format_display_phone(sender_phone, chat_id)
                    cb_data = get_unpause_callback_data(channel, chat_id)
                    try:
                        get_notify_admins_telegram()(
                            text=(
                                f"💬 <b>Новое сообщение от клиента (ИИ на паузе, {channel.upper()}):</b>\n\n"
                                f"👤 <b>Клиент:</b> {disp_name}\n"
                                f"📞 <b>Контакты:</b> {disp_phone}\n"
                                f"✉️ <b>Сообщение:</b> \"{sanitized_text}\""
                            ),
                            business_type=business_type,
                            reply_markup={"inline_keyboard": [[{"text": "▶️ Включить ИИ обратно", "callback_data": cb_data}]]},
                        )
                    except Exception as tg_err:
                        logger.error(f"[DialogEngine] Ошибка пересылки сообщения в паузе в Telegram: {tg_err}")

                    eta_re = re.search(
                        r"(?:в\s+течени\w+\s+(?:какого|скольк\w+)\s+времени|когда\s+(?:ждать|ответит|будет)|долго\s+ли\s+ждать|сколько\s+ждать)",
                        sanitized_text,
                        re.IGNORECASE,
                    )
                    if eta_re and not session_state.get("pause_eta_replied") and not session_state.get("unsubscribed"):
                        session_state["pause_eta_replied"] = True
                        active_store.save_session_state(session_id, session_state)
                        spec = get_tenant_specialist_name(business_type)
                        if spec:
                            master_dat = f"специалисту ({spec})"
                        else:
                            master_dat = "мастеру"
                        eta_reply = f"Ваш запрос уже передан {master_dat} — специалист ответит вам лично, как только освободится в рабочие часы. ✨"
                        session_messages.append({"role": "assistant", "text": eta_reply})
                        active_store.save_session_messages(session_id, session_messages)
                        return DialogResult(reply_text=eta_reply, is_paused=True, status="paused_ack")
            return DialogResult(is_paused=True, status="paused")

        if not is_unpause_trigger and not user_message.startswith("<system_feedback>") and is_business_autoresponder(user_message):
            logger.info(f"[DialogEngine] Сессия {session_id}. Обнаружен бизнес-автоответчик — игнорируем без ответа.")
            session_state["last_autoresponder_ignored_at"] = time.time()
            active_store.save_session_state(session_id, session_state)
            return DialogResult(reply_text="", status="ignored")

        if not is_unpause_trigger and not user_message.startswith("<system_feedback>") and is_human_handover_requested(user_message):
            return _handle_human_handover(
                session_id=session_id,
                user_message=user_message,
                business_type=business_type,
                channel=channel,
                chat_id=chat_id,
                sender_phone=sender_phone,
                client_name=client_name,
                active_store=active_store,
                session_state=session_state,
            )

        additional_context, sender_phone, client_name = _assemble_turn_context(
            session_id=session_id,
            user_message=user_message,
            business_type=business_type,
            agent=agent,
            active_store=active_store,
            session_state=session_state,
            sender_phone=sender_phone,
            client_name=client_name,
        )

        ai_raw_reply, session_messages, is_err = await asyncio.to_thread(
            _invoke_llm_and_slots,
            session_id=session_id,
            user_message=user_message,
            business_type=business_type,
            channel=channel,
            trace_id=trace_id,
            additional_context=additional_context,
            active_store=active_store,
        )
        if is_err:
            return DialogResult(
                reply_text="Извините, сервис ассистента временно недоступен. Пожалуйста, попробуйте написать позже.",
                status="error",
            )

        order_data = extract_order_json(ai_raw_reply)
        order_data = normalize_order_keys(order_data, business_type)
        if order_data:
            order_data = _normalize_and_enrich_order(order_data, session_messages, business_type, session_id)

        ai_raw_reply, order_data = await asyncio.to_thread(
            _check_slot_with_reflection,
            session_id,
            ai_raw_reply,
            order_data,
            business_type,
            agent,
            session_messages,
            active_store,
            trace_id,
            additional_context,
        )

        cleaned_reply = clean_response_text(ai_raw_reply)
        if is_unpause_trigger:
            cleaned_reply = re.sub(
                r"^\s*(?:Здравствуйте|Добрый\s+(?:день|вечер|утр[оа])|Приветствую|Доброго\s+времени\s+суток)[\s!.,🌸✨]*",
                "",
                cleaned_reply,
                flags=re.IGNORECASE,
            ).strip()
            if cleaned_reply and cleaned_reply[0].islower():
                cleaned_reply = cleaned_reply[0].upper() + cleaned_reply[1:]

        ai_raw_reply, order_data, cleaned_reply = await asyncio.to_thread(
            _apply_dialog_guardrails,
            session_id=session_id,
            user_message=user_message,
            ai_raw_reply=ai_raw_reply,
            order_data=order_data,
            cleaned_reply=cleaned_reply,
            business_type=business_type,
            sender_phone=sender_phone,
            chat_id=chat_id,
            client_name=client_name,
            session_messages=session_messages,
            active_store=active_store,
            trace_id=trace_id,
            additional_context=additional_context,
            is_unpause_trigger=is_unpause_trigger,
        )

        should_handover = False
        if not is_unpause_trigger:
            should_handover = _handle_verbal_handover_notifications(
                session_id=session_id,
                user_message=user_message,
                ai_raw_reply=ai_raw_reply,
                cleaned_reply=cleaned_reply,
                business_type=business_type,
                channel=channel,
                chat_id=chat_id,
                sender_phone=sender_phone,
                client_name=client_name,
                session_state=session_state,
                active_store=active_store,
            )

        order_created, cleaned_reply = _apply_order_and_cancel_tools(
            session_id=session_id,
            ai_raw_reply=ai_raw_reply,
            order_data=order_data,
            cleaned_reply=cleaned_reply,
            business_type=business_type,
            sender_phone=sender_phone,
            chat_id=chat_id,
            client_name=client_name,
            session_state=session_state,
            active_store=active_store,
            channel=channel,
        )

        return _finalize_turn_and_journey(
            session_id=session_id,
            user_message=user_message,
            cleaned_reply=cleaned_reply,
            business_type=business_type,
            channel=channel,
            sender_phone=sender_phone,
            order_data=order_data,
            order_created=order_created,
            should_handover=should_handover,
            session_messages=session_messages,
            active_store=active_store,
        )
