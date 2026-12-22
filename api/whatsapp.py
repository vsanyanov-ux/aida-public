import os
import uuid
import logging
import time
import threading
import collections
import asyncio
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Request, Query, Depends
from fastapi.responses import HTMLResponse

from api.dependencies import verify_crm_auth, verify_bridge_token
from metrics import observe, propagate_attributes, annotate_current_span
from database import store
from core.db.store import get_store
from core.tenant import resolve_business_type, get_tenant_primary_channel, enforce_user_business_type
from core.security import verify_session_token
from agent_manager import agent_manager
from core.utils import (
    extract_last_operator_message,
    extract_unanswered_user_messages,
    is_automated_system_or_reminder_msg,
    is_human_handover_requested,
    is_stale_simple_greeting,
)
from services.order_service import format_display_phone, resolve_real_phone, is_valid_phone
from services.dialog_engine import process_dialog_turn
from services.campaign_manager import is_client_in_database
from services.telegram_service import notify_admins_telegram
from services.channel_pause_service import (
    notify_pause_admin,
    pause_session_and_notify,
    unpause_session_and_notify,
)
from core.errors import safe_internal_error
import services.whatsapp_service as ws
from services.whatsapp_service import (
    normalize_whatsapp_chat_id,
    is_whatsapp_status_or_story,
    process_whatsapp_media_message,
    send_whatsapp_message,
    async_send_whatsapp_message,
    is_recent_bot_message,
    async_get_whatsapp_bridge_status,
    async_restart_whatsapp_bridge,
    reset_whatsapp_bridge_session,
    async_request_whatsapp_pairing_code,
    is_whatsapp_disconnect_alerts_enabled,
    set_whatsapp_disconnect_alerts_enabled,
)

logger = logging.getLogger("ai_admin")
router = APIRouter(dependencies=[Depends(verify_crm_auth)])
webhook_router = APIRouter(dependencies=[Depends(verify_bridge_token)])

# ── СКОЛЬЗЯЩАЯ ДЕДУПЛИКАЦИЯ В ПАМЯТИ (SLIDING WINDOW) ─────────────────────────
_processing_messages = set()
_processed_messages_deque = collections.deque(maxlen=1000)
_processed_messages_set = set()
_messages_lock = threading.Lock()


def _mark_message_processed(msg_id: str):
    with _messages_lock:
        if msg_id in _processing_messages:
            _processing_messages.remove(msg_id)
        if len(_processed_messages_deque) == _processed_messages_deque.maxlen:
            oldest = _processed_messages_deque.popleft()
            _processed_messages_set.discard(oldest)
        _processed_messages_deque.append(msg_id)
        _processed_messages_set.add(msg_id)


# ── ОБРАБОТКА ВХОДЯЩЕГО СООБЩЕНИЯ ─────────────────────────────────────────────
@observe(name="whatsapp-webhook")
async def whatsapp_webhook_inner(update: dict, background_tasks: BackgroundTasks = None, business_type: str = "gladkaya"):
    """
    Внутренний обработчик входящего сообщения WhatsApp с поддержкой изоляции тенантов.
    """
    business_type = resolve_business_type(business_type=business_type or os.getenv("WHATSAPP_BUSINESS_TYPE", "gladkaya"))
    tenant_store = get_store(business_type)
    logger.info(f"Получен вебхук от WhatsApp (внутренний, {business_type}): typeWebhook={update.get('typeWebhook')}, idMessage={update.get('idMessage')}")

    type_webhook = update.get("typeWebhook")
    if type_webhook != "incomingMessageReceived":
        return {"status": "ignored", "reason": f"unsupported webhook type: {type_webhook}"}

    if is_whatsapp_status_or_story(update):
        logger.info("WhatsApp webhook: Игнорируем сторис/статус WhatsApp.")
        return {"status": "ignored", "reason": "status_or_story_ignored"}

    sender_data = update.get("senderData", {}) or {}
    raw_chat = sender_data.get("chatId") or update.get("chatId")
    chat_id = normalize_whatsapp_chat_id(raw_chat)
    sender_phone_number = sender_data.get("senderPhoneNumber", "")
    sender_name = sender_data.get("senderName") or sender_data.get("senderContactName") or "Клиент"

    session_id = f"whatsapp_{chat_id}"
    trace_id = uuid.uuid4().hex

    # Обработка медиа (STT / Vision) или извлечение текста
    text, early_response = await process_whatsapp_media_message(update, chat_id, session_id, business_type=business_type)
    if early_response is not None:
        return early_response

    if not text:
        logger.info(f"Сообщение от WhatsApp {chat_id} ({business_type}) не содержит текста. Игнорируем.")
        return {"status": "ignored", "reason": "empty text"}

    try:
        with propagate_attributes(session_id=session_id, metadata={"business_type": business_type}):
            # Сброс сессии при команде /start
            if text.strip().lower() == "/start":
                tenant_store.clear_session(session_id)
                session_state = tenant_store.get_session_state(session_id)
                session_state["ai_paused"] = False
                session_state["session_active"] = True
                tenant_store.save_session_state(session_id, session_state)
                agent = agent_manager.get_agent(business_type)
                from core.utils import safe_format_welcome
                welcome_text = safe_format_welcome(agent.welcome_message, sender_name)
                await async_send_whatsapp_message(chat_id, welcome_text, business_type=business_type)
                return {"status": "ok"}

            session_state = tenant_store.get_session_state(session_id)
            real_phone = resolve_real_phone(
                order_phone=None if str(chat_id).endswith("@lid") else (session_state.get("phone") or session_state.get("client_phone") or session_state.get("real_phone")),
                sender_phone=sender_phone_number,
                chat_id=chat_id,
                client_name=sender_name,
                store=tenant_store,
                session_id=session_id,
            )
            if real_phone and is_valid_phone(real_phone):
                session_state["real_phone"] = real_phone
                session_state["phone"] = real_phone
                session_state["client_phone"] = real_phone
                if str(chat_id).endswith("@lid") or str(chat_id).startswith("75179"):
                    session_state["lid"] = str(chat_id).split("@")[0]
                    alt_sid = f"whatsapp_{real_phone}@c.us"
                    alt_state = tenant_store.get_session_state(alt_sid) or {}
                    alt_state.update(session_state)
                    tenant_store.save_session_state(alt_sid, alt_state)
            session_state["last_user_message_time"] = time.time()
            tenant_store.save_session_state(session_id, session_state)

            if sender_name and sender_name.strip().lower() not in ["оператор", "администратор", "клиент"]:
                session_state["client_name"] = sender_name
            tenant_store.save_session_state(session_id, session_state)

            is_unpause_trigger = update.get("is_unpause_trigger", False)

            dialog_res = await process_dialog_turn(
                session_id=session_id,
                user_message=text,
                business_type=business_type,
                channel="whatsapp",
                chat_id=str(chat_id),
                sender_phone=real_phone or sender_phone_number,
                client_name=sender_name,
                is_unpause_trigger=is_unpause_trigger,
                trace_id=trace_id
            )

            # Phoenix: показываем реальный диалог (вопрос клиента ➔ ответ ИИ)
            # прямо на корневом спане вебхука, а не пустую строку kind=unknown.
            annotate_current_span(
                input_value=text,
                output_value=dialog_res.reply_text,
                session_id=session_id,
            )

            latest_state = tenant_store.get_session_state(session_id)
            if latest_state.get("ai_paused") and not is_unpause_trigger and not dialog_res.is_handover and dialog_res.status not in ("opted_out", "paused_ack"):
                logger.info(f"Сессия WhatsApp {session_id} ({business_type}) на паузе. Отмена отправки автоответа.")
                return {"status": "ignored", "reason": "ai_paused"}

            latest_state["last_ai_response_time"] = time.time()
            tenant_store.save_session_state(session_id, latest_state)

            if dialog_res.reply_text and dialog_res.status not in ("ignored", "paused"):
                await async_send_whatsapp_message(chat_id, dialog_res.reply_text, business_type=business_type)

            return {"status": "ok"}
    except Exception as e:
        logger.error(f"[WhatsApp] Error processing webhook for {chat_id}: {e}")
        return {"status": "error", "error": str(e)}


# ── ПОДХВАТ ИЛИ ПЕРЕДАЧА ДИАЛОГА ИИ ──────────────────────────────────────────
async def trigger_whatsapp_reply(chat_id: str, sender_name: str = None, business_type: str = "gladkaya", background_tasks: BackgroundTasks = None):
    """
    Генерирует и отправляет ответ ИИ после снятия с паузы или передачи управления оператором.
    """
    business_type = resolve_business_type(business_type=business_type)
    tenant_store = get_store(business_type)
    chat_id = normalize_whatsapp_chat_id(chat_id)
    session_id = f"whatsapp_{chat_id}"
    session_messages = tenant_store.get_session_messages(session_id)
    session_state = tenant_store.get_session_state(session_id)

    clean_phone = chat_id.split("@")[0]
    if not sender_name or sender_name == "Клиент":
        client_info = tenant_store.get_client_by_phone(clean_phone)
        if client_info and client_info.get("name"):
            sender_name = client_info.get("name")
            session_state["client_name"] = sender_name
            tenant_store.save_session_state(session_id, session_state)
    sender_name = sender_name or session_state.get("client_name") or "Клиент"

    if not session_messages:
        reactivation_msg = session_state.get("reactivation_message")
        if reactivation_msg:
            await async_send_whatsapp_message(chat_id, reactivation_msg, business_type=business_type)
            session_messages.append({"role": "assistant", "text": reactivation_msg})
            tenant_store.save_session_messages(session_id, session_messages)
            session_state["reactivation_message"] = ""
            session_state["session_active"] = True
            tenant_store.save_session_state(session_id, session_state)
            last_msg_text = "<system_feedback>ИИ активирован для нового клиента. Пожалуйста, поприветствуйте клиента и вежливо предложите помочь с выбором или записью.</system_feedback>"
        else:
            last_msg_text = f"<system_feedback>Оператор передал управление ИИ-ассистенту для клиента {sender_name}. Пожалуйста, вежливо поприветствуйте клиента по имени и спросите, чем можете помочь.</system_feedback>"
    else:
        unanswered_user_text, cleaned_messages = extract_unanswered_user_messages(session_messages)
        if unanswered_user_text:
            if is_human_handover_requested(unanswered_user_text):
                logger.info(f"Сессия WhatsApp {session_id}. Неотвеченное сообщение было запросом человека, автоответ не требуется.")
                return {"status": "ok", "action": "unpaused_idle"}
            msg_time = float(session_state.get("last_user_message_time") or 0.0)
            if is_stale_simple_greeting(unanswered_user_text, msg_time):
                logger.info(f"Сессия WhatsApp {session_id}. Неотвеченное приветствие '{unanswered_user_text}' устарело, автоответ не требуется.")
                return {"status": "ok", "action": "unpaused_idle"}
            tenant_store.save_session_messages(session_id, cleaned_messages)
            last_msg_text = unanswered_user_text
        else:
            last_op_msg = extract_last_operator_message(session_messages)
            if last_op_msg:
                from core.tenant import get_tenant_specialist_name
                master_short = get_tenant_specialist_name(business_type) or "Специалист"
                master_name = f"{master_short} (эксперт/мастер)"
                last_msg_text = (
                    f"<system_feedback>{master_name} только что лично ответил(а) клиенту {sender_name}: \"{last_op_msg}\". "
                    f"Управление диалогом передано вам. "
                    f"СТРОГИЕ ПРАВИЛА: "
                    f"1. Категорически ЗАПРЕЩЕНО здороваться заново ('Здравствуйте', 'Добрый день')! "
                    f"2. Категорически ЗАПРЕЩЕНО писать, что '{master_short} скоро ответит' или 'передаю вопрос специалисту' — {master_short} УЖЕ ответил(а) клиенту! "
                    f"3. Опираясь на ответ ({master_short}: \"{last_op_msg}\"), сразу продолжите диалог с клиентом и предложите целевое действие: "
                    f"предложите свободные дни/время для записи на процедуру либо консультацию.</system_feedback>"
                )
            else:
                logger.info(f"Сессия WhatsApp {session_id}. Нет неотвеченных сообщений. Сессия возобновлена без лишней отправки сообщения.")
                return {"status": "ok", "action": "unpaused_idle"}

    mock_update = {
        "is_unpause_trigger": True,
        "typeWebhook": "incomingMessageReceived",
        "idMessage": f"MOCK_UNPAUSE_{uuid.uuid4().hex}",
        "senderData": {
            "chatId": chat_id,
            "senderName": sender_name
        },
        "messageData": {
            "typeMessage": "textMessage",
            "textMessageData": {
                "textMessage": last_msg_text
            }
        }
    }

    logger.info(f"Сессия {session_id} ({business_type}). Запуск фонового автоответа ИИ после снятия с паузы.")
    await whatsapp_webhook_inner(mock_update, background_tasks, business_type=business_type)


# ── ОБРАБОТЧИКИ ФОНОВЫХ ЗАДАЧ ────────────────────────────────────────────────
async def async_process_whatsapp_outgoing(update: dict, business_type: str = "gladkaya"):
    """
    Асинхронная обработка исходящего сообщения оператора (пауза ИИ, сохранение в истории, уведомление в Telegram).
    """
    business_type = resolve_business_type(business_type=business_type)
    tenant_store = get_store(business_type)
    sender_data = update.get("senderData", {}) or {}
    chat_id = normalize_whatsapp_chat_id(update.get("chatId") or sender_data.get("chatId"))
    if not chat_id:
        logger.warning(f"async_process_whatsapp_outgoing ({business_type}): chat_id не найден в webhook. Игнорируем.")
        return

    session_id = f"whatsapp_{chat_id}"
    session_state = tenant_store.get_session_state(session_id) or {}
    session_state["ai_paused"] = True
    session_state["session_active"] = True
    session_state["last_operator_message_time"] = time.time()
    tenant_store.save_session_state(session_id, session_state)

    # Сохранение текста сообщения в историю
    message_data = update.get("messageData", {}) or {}
    out_text = (
        message_data.get("textMessageData", {}).get("textMessage")
        or message_data.get("extendedTextMessageData", {}).get("text")
        or ""
    ).strip()

    if out_text:
        try:
            session_messages = tenant_store.get_session_messages(session_id)
            if not (session_messages and session_messages[-1].get("role") == "assistant" and session_messages[-1].get("text") == out_text):
                session_messages.append({"role": "assistant", "text": out_text})
                tenant_store.save_session_messages(session_id, session_messages)
        except Exception as e:
            logger.error(f"Ошибка сохранения истории в исходящем WhatsApp ({business_type}): {e}")

    # Уведомление в Telegram (не чаще 1 раза в 60 сек)
    now_ts = time.time()
    last_notify_time = session_state.get("last_paused_notify_time", 0.0)

    sender_phone_number = sender_data.get("senderPhoneNumber", "")
    client_name = session_state.get("client_name") or session_state.get("name") or sender_data.get("chatName")
    if not client_name or client_name.strip().lower() in ["оператор", "администратор"]:
        client_name = "Клиент"

    real_phone = resolve_real_phone(
        order_phone=session_state.get("phone") or session_state.get("client_phone") or session_state.get("real_phone"),
        sender_phone=sender_phone_number,
        chat_id=chat_id,
        client_name=client_name,
        store=tenant_store
    )
    if real_phone and is_valid_phone(real_phone):
        session_state["real_phone"] = real_phone
        session_state["phone"] = real_phone
        if str(chat_id).endswith("@lid") or str(chat_id).startswith("75179"):
            session_state["lid"] = str(chat_id).split("@")[0]
            alt_sid = f"whatsapp_{real_phone}@c.us"
            alt_state = tenant_store.get_session_state(alt_sid) or {}
            alt_state.update(session_state)
            tenant_store.save_session_state(alt_sid, alt_state)
        tenant_store.save_session_state(session_id, session_state)

    from core.tenant import get_tenant_config
    display_phone = format_display_phone(real_phone, chat_id)
    tenant_name = get_tenant_config(business_type).get("display_name") or business_type
    tenant_title = f" [{tenant_name}]"
    notify_text = (
        f"⚠️ <b>ИИ отключен для клиента!{tenant_title}</b>\n\n"
        f"👤 <b>Клиент:</b> {client_name}\n"
        f"📞 <b>Телефон:</b> {display_phone}\n\n"
        f"ℹ️ <i>ИИ-ассистент приостановил автоответы, так как оператор ответил вручную.</i>"
    )
    notify_pause_admin(
        business_type=business_type,
        tenant_store=tenant_store,
        session_id=session_id,
        session_state=session_state,
        notify_text=notify_text,
        callback_data=f"unpause_wa_{chat_id}",
        now_ts=now_ts,
        notify_fn=notify_admins_telegram,
    )


def process_whatsapp_outgoing_bg(update: dict, business_type: str = "gladkaya"):
    """Синхронная обертка для фоновой обработки исходящего сообщения (обратная совместимость)."""
    try:
        loop = asyncio.get_running_loop()
        loop.create_task(async_process_whatsapp_outgoing(update, business_type=business_type))
    except RuntimeError:
        asyncio.run(async_process_whatsapp_outgoing(update, business_type=business_type))


async def async_process_whatsapp_incoming(update: dict, business_type: str = "gladkaya"):
    """
    Асинхронный фоновый обработчик входящего сообщения клиента.
    """
    business_type = resolve_business_type(business_type=business_type)
    tenant_store = get_store(business_type)
    id_message = update.get("idMessage")
    sender_data = update.get("senderData", {}) or {}
    chat_id = normalize_whatsapp_chat_id(sender_data.get("chatId") or update.get("chatId"))

    if not id_message or not chat_id:
        return

    session_id = f"whatsapp_{chat_id}"
    session_state = tenant_store.get_session_state(session_id)
    if session_state.get("ai_paused"):
        logger.info(f"Сессия WhatsApp {session_id} ({business_type}) на паузе. Сообщение сохраняется без автоответа.")

    # Проверка инициации и активной сессии
    allow_unknown = os.getenv("WHATSAPP_ALLOW_UNKNOWN_SENDERS", "false").strip().lower() in ("true", "1", "yes")
    client_phone = chat_id.split("@")[0]

    msg_data = update.get("messageData", {}) or {}
    type_msg = msg_data.get("typeMessage", "")
    is_audio = (
        type_msg in ("audioMessage", "voiceMessage", "ptt", "audio") or
        bool(msg_data.get("audioMessageData")) or
        (type_msg == "fileMessage" and "audio" in str(msg_data.get("fileMessageData", {}).get("mimeType", "")).lower())
    )
    in_text = (
        msg_data.get("textMessageData", {}).get("textMessage") or
        msg_data.get("extendedTextMessageData", {}).get("text") or ""
    ).strip()
    is_start_cmd = (in_text.lower() == "/start")

    session_messages = tenant_store.get_session_messages(session_id)
    is_session_active = bool(session_messages) or session_state.get("session_active") or session_state.get("reactivation_message")

    if not allow_unknown and not is_start_cmd and not is_session_active and not is_audio and not is_client_in_database(client_phone, business_type=business_type):
        logger.info(f"WhatsApp {chat_id} ({client_phone}, {business_type}) не из клиентской базы и не инициирован. Игнорируем.")
        return

    # Проверка дедупликации в БД
    try:
        session_state_check = tenant_store.get_session_state(session_id)
        now_ts = time.time()
        processing_start = session_state_check.get("whatsapp_processing_start_time", 0.0)
        is_stale_processing = (now_ts - processing_start > 60.0)

        processed_list = session_state_check.get("whatsapp_processed_ids", [])
        is_processing = session_state_check.get("whatsapp_processing_id") == id_message
        is_processed = (id_message in processed_list) or (session_state_check.get("whatsapp_last_processed_id") == id_message)

        if is_processed or (is_processing and not is_stale_processing):
            logger.info(f"WhatsApp background task: idMessage {id_message} already processed or processing in DB. Skipping.")
            return

        session_state_check["whatsapp_processing_id"] = id_message
        session_state_check["whatsapp_processing_start_time"] = now_ts
        tenant_store.save_session_state(session_id, session_state_check)
    except Exception as state_err:
        logger.error(f"Error checking/saving update state in background ({business_type}): {state_err}")

    try:
        await whatsapp_webhook_inner(update, None, business_type=business_type)
    except Exception as e:
        logger.error(f"Error processing WhatsApp webhook in background ({business_type}): {e}")
    finally:
        _mark_message_processed(id_message)
        try:
            state = tenant_store.get_session_state(session_id)
            processed_list = state.get("whatsapp_processed_ids", [])
            if id_message not in processed_list:
                processed_list.append(id_message)
                processed_list = processed_list[-100:]
            state["whatsapp_processed_ids"] = processed_list
            state["whatsapp_last_processed_id"] = id_message
            if state.get("whatsapp_processing_id") == id_message:
                state["whatsapp_processing_id"] = None
            tenant_store.save_session_state(session_id, state)
        except Exception as e:
            logger.error(f"Error saving final update state in background ({business_type}): {e}")


def process_whatsapp_incoming_bg(update: dict, business_type: str = "gladkaya"):
    """Синхронная обертка для фоновой обработки входящего сообщения (обратная совместимость)."""
    try:
        loop = asyncio.get_running_loop()
        loop.create_task(async_process_whatsapp_incoming(update, business_type=business_type))
    except RuntimeError:
        asyncio.run(async_process_whatsapp_incoming(update, business_type=business_type))


# ── РУЧНОЕ УПРАВЛЕНИЕ ПАУЗОЙ ИИ ──────────────────────────────────────────────
@router.post("/whatsapp/pause/{phone}")
def pause_ai_for_client(
    phone: str,
    business_type: Optional[str] = Query(None),
    current_user: dict = Depends(verify_crm_auth),
):
    """
    Ручной эндпоинт для перевода ИИ в режим паузы для клиента.
    """
    b_type = enforce_user_business_type(current_user, business_type)
    tenant_store = get_store(b_type)
    chat_id = normalize_whatsapp_chat_id(phone)
    normalized_phone = chat_id.split("@")[0]
    session_id = f"whatsapp_{chat_id}"

    try:
        session_state = tenant_store.get_session_state(session_id) or {}
        real_phone = resolve_real_phone(
            order_phone=session_state.get("phone") or session_state.get("client_phone"),
            chat_id=chat_id,
            store=tenant_store
        )
        display_phone = format_display_phone(real_phone, normalized_phone)
        notify_text = (
            f"⚠️ <b>ИИ отключен для клиента (ручное управление)!</b>\n\n"
            f"📞 <b>Телефон:</b> {display_phone}\n\n"
            f"ℹ️ <i>Оператор ответил вручную. ИИ на паузе.</i>"
        )
        pause_session_and_notify(
            business_type=b_type,
            session_id=session_id,
            notify_text=notify_text,
            callback_data=f"unpause_wa_{chat_id}",
            notify_fn=notify_admins_telegram,
        )
        logger.info(f"Сессия WhatsApp {session_id} ({b_type}) ручной перевод в паузу (pause endpoint).")
        return {"status": "ok", "message": f"ИИ отключен для {chat_id}", "business_type": b_type}
    except Exception as e:
        raise safe_internal_error(logger, "Ошибка при ручном переводе в паузу в WhatsApp", e)


@router.post("/whatsapp/unpause/{phone}")
def unpause_ai_for_client(
    phone: str,
    business_type: Optional[str] = Query(None),
    current_user: dict = Depends(verify_crm_auth),
):
    """
    Ручной эндпоинт для снятия ИИ с паузы для клиента.
    """
    b_type = enforce_user_business_type(current_user, business_type)
    tenant_store = get_store(b_type)
    chat_id = normalize_whatsapp_chat_id(phone)
    normalized_phone = chat_id.split("@")[0]
    session_id = f"whatsapp_{chat_id}"

    try:
        session_state = tenant_store.get_session_state(session_id) or {}
        real_phone = resolve_real_phone(
            order_phone=session_state.get("phone") or session_state.get("client_phone"),
            chat_id=chat_id,
            store=tenant_store
        )
        display_phone = format_display_phone(real_phone, normalized_phone)
        client_name = session_state.get("client_name") or session_state.get("name") or "Клиент"
        notify_text = (
            f"🟢 <b>ИИ включен обратно для клиента!</b>\n\n"
            f"👤 <b>Клиент:</b> {client_name}\n"
            f"📞 <b>Телефон:</b> {display_phone}\n\n"
            f"ℹ️ <i>ИИ-ассистент возобновил автоответы в WhatsApp.</i>"
        )
        unpause_session_and_notify(
            business_type=b_type,
            session_id=session_id,
            notify_text=notify_text,
            notify_fn=notify_admins_telegram,
        )
        logger.info(f"Сессия WhatsApp {session_id} ({b_type}) ручное снятие с паузы (unpause endpoint).")
        return {"status": "ok", "message": f"ИИ включен для {chat_id}", "business_type": b_type}
    except Exception as e:
        raise safe_internal_error(logger, "Ошибка при ручном снятии с паузы в WhatsApp", e)


# ── ОСНОВНОЙ ВЕБХУК WHATSAPP ──────────────────────────────────────────────────
async def _handle_whatsapp_webhook_payload(update: dict, request: Request, background_tasks: BackgroundTasks = None, business_type: str = "gladkaya"):
    """
    Основной обработчик вебхука WhatsApp Web Bridge с поддержкой тенантов,
    мгновенным ответом и фоновой обработкой сообщений.
    """
    business_type = resolve_business_type(business_type=business_type)
    tenant_store = get_store(business_type)
    logger.info(f"Получен внешний вебхук от WhatsApp ({business_type}): typeWebhook={update.get('typeWebhook')}, idMessage={update.get('idMessage')}")

    type_webhook = update.get("typeWebhook")
    id_message = update.get("idMessage")

    # Обработка изменения статуса сессии
    if type_webhook in ("sessionStatusChanged", "bridgeStatus"):
        status = update.get("status")
        if business_type == "gladkaya":
            ws.handle_whatsapp_session_status_change(status, update)
        else:
            ws.handle_whatsapp_session_status_change(status, update, business_type=business_type)
        logger.info(f"WhatsApp webhook ({business_type}): Обработано событие статуса сессии: {status}")
        return {"status": "ok", "session_status": status, "business_type": business_type}

    # Блокировка сторисов / статусов
    if is_whatsapp_status_or_story(update):
        logger.info(f"Внешний вебхук WhatsApp ({business_type}): Игнорируем сторис/статус.")
        return {"status": "ignored", "reason": "status_or_story_ignored"}

    # Исходящее сообщение оператора
    is_outgoing_type = type_webhook in ("outgoingMessageReceived", "outgoingAPIMessageReceived")
    is_operator_status = (type_webhook == "outgoingMessageStatus" and update.get("sendByApi") is False)

    if is_outgoing_type or is_operator_status:
        sender_data = update.get("senderData", {}) or {}
        chat_id = normalize_whatsapp_chat_id(sender_data.get("chatId") or update.get("chatId"))
        if not chat_id:
            return {"status": "ignored", "reason": "no chatId in webhook"}

        message_data = update.get("messageData", {}) or {}
        out_text = (
            message_data.get("textMessageData", {}).get("textMessage")
            or message_data.get("extendedTextMessageData", {}).get("text")
            or ""
        ).strip()

        if is_recent_bot_message(chat_id, out_text, id_message):
            logger.info(f"Исходящий вебхук {type_webhook} ({business_type}) для {chat_id} является автоответом бота. Игнорируем.")
            return {"status": "ok", "reason": "bot_own_message"}

        if is_automated_system_or_reminder_msg({"role": "assistant", "text": out_text}):
            logger.info(f"Исходящий вебхук WhatsApp ({business_type}) для {chat_id} является автонапоминанием. Не ставим на паузу: {out_text[:60]}")
            return {"status": "ok", "reason": "automated_reminder_own_message"}

        # Мгновенный синхронный сброс ИИ в паузу
        session_id = f"whatsapp_{chat_id}"
        try:
            session_state = tenant_store.get_session_state(session_id) or {}
            session_state["ai_paused"] = True
            session_state["session_active"] = True
            session_state["last_operator_message_time"] = time.time()
            tenant_store.save_session_state(session_id, session_state)
            logger.info(f"Сессия WhatsApp {session_id} ({business_type}) МГНОВЕННО переведена на паузу (ответ оператора).")
        except Exception as state_err:
            logger.error(f"Ошибка мгновенного сброса ai_paused в вебхуке ({business_type}): {state_err}")

        # Фоновое уведомление и запись истории
        if background_tasks:
            background_tasks.add_task(async_process_whatsapp_outgoing, update, business_type=business_type)
        else:
            asyncio.create_task(async_process_whatsapp_outgoing(update, business_type=business_type))
        return {"status": "ok"}

    if type_webhook != "incomingMessageReceived":
        return {"status": "ignored", "reason": f"unsupported webhook type: {type_webhook}"}

    if not id_message:
        if background_tasks:
            background_tasks.add_task(async_process_whatsapp_incoming, update, business_type=business_type)
        else:
            asyncio.create_task(async_process_whatsapp_incoming(update, business_type=business_type))
        return {"status": "ok"}

    with _messages_lock:
        if id_message in _processed_messages_set or id_message in _processing_messages:
            logger.info(f"WhatsApp webhook ({business_type}): idMessage {id_message} already processing or processed (in-memory). Ignoring.")
            return {"status": "ok"}
        _processing_messages.add(id_message)

    if background_tasks:
        background_tasks.add_task(async_process_whatsapp_incoming, update, business_type=business_type)
    else:
        asyncio.create_task(async_process_whatsapp_incoming(update, business_type=business_type))

    return {"status": "ok"}


@webhook_router.post("/whatsapp/{business_type}/webhook")
@webhook_router.post("/api/whatsapp/{business_type}/webhook")
async def whatsapp_tenant_webhook(
    business_type: str,
    update: dict,
    request: Request,
    background_tasks: BackgroundTasks = None
):
    """Эндпоинт вебхука для конкретного кабинета."""
    return await _handle_whatsapp_webhook_payload(update, request, background_tasks, business_type=business_type)


@webhook_router.post("/whatsapp/webhook")
@webhook_router.post("/api/whatsapp/webhook")
async def whatsapp_webhook(
    update: dict,
    request: Request,
    business_type: str = Query(None),
    background_tasks: BackgroundTasks = None
):
    """Основной вебхук с поддержкой параметра business_type в query или теле."""
    b_type = business_type or request.query_params.get("business_type") or os.getenv("WHATSAPP_BUSINESS_TYPE", "gladkaya")
    return await _handle_whatsapp_webhook_payload(update, request, background_tasks, business_type=b_type)


# ── СТРАНИЦА СКАНИРОВАНИЯ QR-КОДА WHATSAPP ──────────────────────────────────
@router.get("/whatsapp/qr", response_class=HTMLResponse)
@router.get("/api/whatsapp/qr-view", response_class=HTMLResponse)
async def whatsapp_qr_page(
    tenant: str = "gladkaya",
    business_type: str = None,
    current_user: dict = Depends(verify_crm_auth),
):
    """
    Веб-страница сканирования QR-кода WhatsApp с автообновлением в реальном времени.
    Загружает шаблон из static/whatsapp_qr.html с поддержкой тенантов.
    """
    raw_btype = business_type or tenant or "gladkaya"
    if not isinstance(raw_btype, str):
        raw_btype = "gladkaya"
    b_type = enforce_user_business_type(current_user, raw_btype)
    try:
        status_data = await async_get_whatsapp_bridge_status(business_type=b_type)
    except Exception:
        status_data = {}

    current_status = status_data.get("status", "DISCONNECTED")
    current_qr = status_data.get("qr") or ""
    is_authenticated = status_data.get("authenticated", False) or current_status in ("READY", "AUTHENTICATED")
    is_qr_ready = current_status == "QR_READY" and bool(current_qr)

    if is_authenticated:
        status_text = f"Подключен ({status_data.get('phone', 'Сессия активна')})"
        qr_loading_style = "display: none;"
        qr_image_style = "display: none;"
        qr_image_src = ""
    elif is_qr_ready:
        status_text = "Ожидание привязки"
        qr_loading_style = "display: none;"
        qr_image_style = "display: block;"
        qr_image_src = current_qr
    else:
        status_text = "Получение QR-кода..."
        qr_loading_style = "display: block;"
        qr_image_style = "display: none;"
        qr_image_src = ""

    static_file_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "static", "whatsapp_qr.html")
    try:
        with open(static_file_path, "r", encoding="utf-8") as f:
            html = f.read()
    except Exception as e:
        logger.error(f"Не удалось прочитать {static_file_path}: {e}")
        return HTMLResponse(content=f"<h1>WhatsApp Bridge</h1><p>Ошибка загрузки шаблона: {e}</p>", status_code=500)

    from core.tenant import get_tenant_config
    display_name = get_tenant_config(b_type).get("display_name") or b_type
    glad_bg = "var(--card-bg); color: #f0f6fc;"
    forma_bg = "transparent; color: #8b949e;"
    glad_active = "active"
    forma_active = ""
    subtitle = f"Канал WhatsApp для <strong>{display_name}</strong>"

    html = (
        html.replace("{{STATUS_TEXT}}", status_text)
            .replace("{{QR_LOADING_STYLE}}", qr_loading_style)
            .replace("{{QR_IMAGE_STYLE}}", qr_image_style)
            .replace("{{QR_IMAGE_SRC}}", qr_image_src)
            .replace("{{TENANT_GLADKAYA_BG}}", glad_bg)
            .replace("{{TENANT_FORMA_BG}}", forma_bg)
            .replace("{{TENANT_GLADKAYA_ACTIVE}}", glad_active)
            .replace("{{TENANT_FORMA_ACTIVE}}", forma_active)
            .replace("{{TENANT_SUBTITLE}}", subtitle)
            .replace("{{CURRENT_TENANT}}", b_type)
    )

    return HTMLResponse(
        content=html,
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate, max-age=0",
            "Pragma": "no-cache",
            "Expires": "0"
        }
    )


# ── СЛУЖЕБНЫЕ МАРШРУТЫ УПРАВЛЕНИЯ МОСТОМ ─────────────────────────────────────
def _resolve_whatsapp_route_tenant(
    current_user: dict,
    raw_btype: str,
) -> tuple[str, Optional[dict]]:
    """
    Изолирует маршруты управления WhatsApp по авторизованному пользователю:
    не-админы всегда привязываются к своему тенанту и при отключенном WhatsApp
    получают DISABLED без обращения к чужим шлюзам.
    """
    if not isinstance(raw_btype, str):
        raw_btype = "gladkaya"
    user_biz = enforce_user_business_type(current_user, raw_btype)
    from core.tenant import is_tenant_whatsapp_enabled
    if not is_tenant_whatsapp_enabled(user_biz):
        channel = get_tenant_primary_channel(user_biz)
        return user_biz, {
            "status": "DISABLED",
            "authenticated": False,
            "phone": None,
            "qr": None,
            "business_type": user_biz,
            "channel": channel,
            "alerts_enabled": False,
            "whatsapp_enabled": False,
            "message": f"Для кабинета {user_biz} канал WhatsApp отключен в настройках.",
        }
    return user_biz, None


@router.get("/whatsapp/status")
@router.get("/api/whatsapp/status")
async def get_whatsapp_status_route(
    business_type: str = "gladkaya",
    tenant: str = None,
    current_user: dict = Depends(verify_crm_auth),
):
    """Возвращает статус подключения WhatsApp и активный QR-код для указанного бизнеса."""
    raw_btype = business_type or tenant or "gladkaya"
    b_type, disabled_payload = _resolve_whatsapp_route_tenant(current_user, raw_btype)
    if disabled_payload is not None:
        return disabled_payload
    return await async_get_whatsapp_bridge_status(business_type=b_type)


@router.api_route("/whatsapp/request-code", methods=["GET", "POST"])
@router.api_route("/api/whatsapp/request-code", methods=["GET", "POST"])
async def request_whatsapp_code_route(
    request: Request,
    current_user: dict = Depends(verify_crm_auth),
):
    """Запрашивает 8-значный код привязки WhatsApp по номеру телефона."""
    payload = {}
    try:
        payload = await request.json()
    except Exception as e:
        logger.debug(f"JSON payload отсутствует или не распарсен в request-code: {e}")
    phone_number = (
        payload.get("phone")
        or payload.get("phoneNumber")
        or request.query_params.get("phone")
        or request.query_params.get("phoneNumber")
        or ""
    )
    raw_btype = (
        payload.get("business_type")
        or payload.get("tenant")
        or request.query_params.get("business_type")
        or request.query_params.get("tenant")
        or "gladkaya"
    )
    b_type, disabled_payload = _resolve_whatsapp_route_tenant(current_user, raw_btype)
    if disabled_payload is not None:
        return disabled_payload
    return await async_request_whatsapp_pairing_code(phone_number, business_type=b_type)


@router.post("/whatsapp/restart-bridge")
@router.post("/api/whatsapp/restart-bridge")
async def restart_whatsapp_bridge_route(
    request: Request,
    current_user: dict = Depends(verify_crm_auth),
):
    """Запрашивает перезапуск сессии WhatsApp Bridge."""
    payload = {}
    try:
        payload = await request.json()
    except Exception:
        pass
    raw_btype = (
        payload.get("business_type")
        or payload.get("tenant")
        or request.query_params.get("business_type")
        or request.query_params.get("tenant")
        or "gladkaya"
    )
    b_type, disabled_payload = _resolve_whatsapp_route_tenant(current_user, raw_btype)
    if disabled_payload is not None:
        return disabled_payload
    return await async_restart_whatsapp_bridge(business_type=b_type)


@router.post("/whatsapp/reset-session")
@router.post("/api/whatsapp/reset-session")
@router.post("/whatsapp/logout")
@router.post("/api/whatsapp/logout")
async def reset_whatsapp_session_route(
    request: Request,
    current_user: dict = Depends(verify_crm_auth),
):
    """Сбрасывает сессию WhatsApp Web, удаляет привязку и форсирует генерацию нового QR-кода."""
    payload = {}
    try:
        payload = await request.json()
    except Exception:
        pass
    raw_btype = (
        payload.get("business_type")
        or payload.get("tenant")
        or request.query_params.get("business_type")
        or request.query_params.get("tenant")
        or "gladkaya"
    )
    b_type, disabled_payload = _resolve_whatsapp_route_tenant(current_user, raw_btype)
    if disabled_payload is not None:
        return disabled_payload
    return reset_whatsapp_bridge_session(business_type=b_type)


@router.get("/whatsapp/alerts-settings")
@router.get("/api/whatsapp/alerts-settings")
async def get_whatsapp_alerts_settings_route(
    business_type: str = None,
    tenant: str = None,
    current_user: dict = Depends(verify_crm_auth),
):
    """Возвращает статус Telegram-оповещений о неподключенном WhatsApp для указанного бизнеса."""
    raw_btype = business_type or tenant or "gladkaya"
    b_type, disabled_payload = _resolve_whatsapp_route_tenant(current_user, raw_btype)
    from core.tenant import is_tenant_whatsapp_enabled
    if disabled_payload is not None:
        return {
            "status": "disabled",
            "business_type": b_type,
            "alerts_enabled": False,
            "whatsapp_enabled": is_tenant_whatsapp_enabled(b_type),
        }
    return {
        "status": "ok",
        "business_type": b_type,
        "alerts_enabled": is_whatsapp_disconnect_alerts_enabled(b_type),
        "whatsapp_enabled": is_tenant_whatsapp_enabled(b_type),
    }


@router.post("/whatsapp/alerts-settings")
@router.post("/api/whatsapp/alerts-settings")
async def set_whatsapp_alerts_settings_route(
    request: Request,
    current_user: dict = Depends(verify_crm_auth),
):
    """Включает или отключает Telegram-оповещения о неподключенном WhatsApp."""
    from core.tenant import is_tenant_whatsapp_enabled
    payload = {}
    try:
        payload = await request.json()
    except Exception:
        pass
    raw_btype = (
        payload.get("business_type")
        or payload.get("tenant")
        or request.query_params.get("business_type")
        or request.query_params.get("tenant")
        or "gladkaya"
    )
    b_type, disabled_payload = _resolve_whatsapp_route_tenant(current_user, raw_btype)
    if disabled_payload is not None:
        return {
            "status": "disabled",
            "business_type": b_type,
            "alerts_enabled": False,
            "whatsapp_enabled": is_tenant_whatsapp_enabled(b_type),
        }

    raw_enabled = payload.get("alerts_enabled")
    if raw_enabled is None:
        raw_enabled = payload.get("enabled")
    if raw_enabled is None:
        raw_enabled = request.query_params.get("alerts_enabled") or request.query_params.get("enabled")

    if raw_enabled is None:
        new_enabled = not is_whatsapp_disconnect_alerts_enabled(b_type)
    elif isinstance(raw_enabled, bool):
        new_enabled = raw_enabled
    else:
        new_enabled = str(raw_enabled).strip().lower() not in ("0", "false", "no", "off")

    saved_enabled = set_whatsapp_disconnect_alerts_enabled(new_enabled, business_type=b_type)
    return {
        "status": "ok",
        "business_type": b_type,
        "alerts_enabled": saved_enabled,
        "whatsapp_enabled": is_tenant_whatsapp_enabled(b_type),
    }


@router.post("/whatsapp/toggle-enabled")
@router.post("/api/whatsapp/toggle-enabled")
async def toggle_whatsapp_enabled_route(
    request: Request,
    current_user: dict = Depends(verify_crm_auth),
):
    """Динамически включает или отключает использование WhatsApp в данном кабинете."""
    from core.tenant import is_tenant_whatsapp_enabled
    payload = {}
    try:
        payload = await request.json()
    except Exception:
        pass
    raw_btype = payload.get("business_type") or request.query_params.get("business_type") or "gladkaya"
    b_type = enforce_user_business_type(current_user, raw_btype)
    tenant_store = get_store(b_type)
    current_val = is_tenant_whatsapp_enabled(b_type)
    if "enabled" in payload and payload["enabled"] is not None:
        next_val = bool(payload["enabled"])
    else:
        next_val = not current_val
    tenant_store.set_setting("whatsapp_enabled", "1" if next_val else "0")
    return {
        "status": "ok",
        "business_type": b_type,
        "whatsapp_enabled": next_val,
    }
