import os
import uuid
from metrics import get_tracer, observe, propagate_attributes, annotate_current_span
import logging
import tempfile
import time
import threading
from datetime import datetime, timedelta

from fastapi import APIRouter, BackgroundTasks, Request, Depends, HTTPException
from pydantic import BaseModel
from typing import Optional
from core.config import (
    YANDEX_API_KEY, YANDEX_FOLDER_ID, APP_PUBLIC_URL,
    get_telegram_token, get_admin_telegram_chat_ids, get_alert_telegram_chat_ids
)
from core.utils import (
    extract_last_operator_message,
    extract_unanswered_user_messages,
    is_human_handover_requested,
    is_stale_simple_greeting,
    resolve_date_from_trial_time,
    sanitize_user_input,
)
from core.tenant import resolve_business_type, enforce_user_business_type, is_strictly_isolated_tenant
from database import get_store
from api.dependencies import verify_crm_auth, verify_telegram_webhook
from core.errors import safe_internal_error
from agent_manager import agent_manager
import llm
from llm import call_yandex_gpt, extract_order_json, extract_cancel_json, clean_response_text, trim_history_by_tokens
from rag_search import get_kb_context
from services.slots_service import get_multiple_free_slots, get_upcoming_saturday_str
from services.chat_service import check_and_process_slot_request, check_booking_slot_availability, update_session_state
from services.order_service import validate_order_data, normalize_order_keys, resolve_real_phone, is_valid_phone, cancel_booking_by_ai
from services.telegram_service import (
    send_telegram_message,
    async_download_telegram_file,
    answer_callback_query,
    edit_telegram_message_text,
    notify_admins_telegram,
    is_test_environment,
    get_telegram_proxy_url,
)
from services.dialog_engine import process_dialog_turn

logger = logging.getLogger("ai_admin")
router = APIRouter(dependencies=[Depends(verify_crm_auth)])
webhook_router = APIRouter(dependencies=[Depends(verify_telegram_webhook)])

_processing_updates = set()
_processed_updates = set()
_updates_lock = threading.Lock()

async def _handle_telegram_voice_msg(voice: dict, chat_id: int, business_type: str) -> tuple[str | None, dict | None]:
    token = get_telegram_token(business_type)
    file_id = voice.get("file_id")
    audio_bytes = None
    if token and file_id:
        audio_bytes = await async_download_telegram_file(token, file_id)

    if not audio_bytes:
        send_telegram_message(
            chat_id,
            "🎤 К сожалению, не удалось загрузить голосовое сообщение. Пожалуйста, напишите ваш вопрос текстом!",
            business_type=business_type
        )
        return None, {"status": "ok", "reason": "download_failed"}

    from services.stt_service import async_transcribe_audio
    logger.info(f"[Telegram STT] Распознавание голосового сообщения для chat_id={chat_id} (размер: {len(audio_bytes)} байт, tenant={business_type})...")
    transcribed = await async_transcribe_audio(audio_bytes, mime_type=voice.get("mime_type", "audio/ogg"), business_type=business_type)
    if transcribed and transcribed.strip():
        text = transcribed.strip()
        logger.info(f"🎤 [Telegram STT] Успешно распознано голосовое от chat_id={chat_id} (длина: {len(text)} симв.)")
        return text, None
    else:
        send_telegram_message(
            chat_id,
            "🎤 К сожалению, не удалось разобрать голосовое сообщение. Пожалуйста, напишите ваш вопрос текстом, и я с радостью отвечу!",
            business_type=business_type
        )
        return None, {"status": "ok", "reason": "unrecognized_voice_notified"}


async def _handle_telegram_photo_msg(photo: list, caption: str, chat_id: int, business_type: str) -> tuple[str | None, dict | None]:
    token = get_telegram_token(business_type)
    file_id = photo[-1].get("file_id") if isinstance(photo, list) and photo else None
    image_bytes = None
    if token and file_id:
        image_bytes = await async_download_telegram_file(token, file_id)

    if not image_bytes:
        if caption:
            return caption, None
        send_telegram_message(
            chat_id,
            "📸 К сожалению, не удалось загрузить фотографию. Пожалуйста, напишите ваш вопрос или название средства текстом!",
            business_type=business_type
        )
        return None, {"status": "ok", "reason": "download_failed"}

    from services.vision_service import async_describe_cosmetics_image
    logger.info(f"[Telegram Vision] Распознавание фото для chat_id={chat_id} (размер: {len(image_bytes)} байт)...")
    cosmetics_info = await async_describe_cosmetics_image(image_bytes)
    if cosmetics_info and cosmetics_info.strip():
        if caption:
            text = f"[Клиент прислал фото средства:\n{cosmetics_info.strip()}]\nВопрос клиента: {caption}"
        else:
            text = f"[Клиент прислал фото средства:\n{cosmetics_info.strip()}]\nКлиент интересуется: «Подскажите, пожалуйста, подойдет ли мне это средство и как его правильно применять в моем уходе?»"
        logger.info(f"📸 [Telegram Vision] Успешно распознано средство для {chat_id}")
        return text, None
    else:
        logger.warning(f"[Telegram Vision] Не удалось распознать фото для {chat_id}")
        if caption:
            return f"[Клиент прикрепил фото косметического средства, но этикетку разобрать не удалось]\nВопрос клиента: {caption}", None
        send_telegram_message(
            chat_id,
            "📸 К сожалению, не удалось четко рассмотреть этикетку на фото. Пожалуйста, пришлите более четкий снимок флакона с названием или напишите название средства текстом, и я с радостью подскажу!",
            business_type=business_type
        )
        return None, {"status": "ok", "reason": "unrecognized_photo_notified"}


@observe(name="telegram-webhook")
async def telegram_webhook_inner(business_type: str, update: dict, background_tasks: BackgroundTasks):
    """
    Внутренний обработчик вебхука для Telegram-бота.
    """
    logger.info(f"Получен вебхук от Telegram (внутренний, {business_type}): update_id={update.get('update_id')}")
    
    message = update.get("message")
    if not message:
        return {"status": "ignored"}
        
    chat = message.get("chat")
    if not chat or chat.get("type") in ("group", "supergroup", "channel"):
        return {"status": "ignored"}
        
    chat_id = chat.get("id")
    from_user = message.get("from", {})
    first_name = from_user.get("first_name", "Клиент")
    text = message.get("text", "").strip()
    voice = message.get("voice")
    photo = message.get("photo")
    caption = message.get("caption", "").strip()
    
    if not text and not voice and not photo:
        return {"status": "ignored"}
        
    business_type = resolve_business_type(business_type=business_type)
    tenant_store = get_store(business_type)
    session_id = f"tg_{business_type}_{chat_id}"
    trace_id = uuid.uuid4().hex

    try:
        with propagate_attributes(session_id=session_id, metadata={"business_type": business_type}):
            if voice:
                v_text, err_resp = await _handle_telegram_voice_msg(voice, chat_id, business_type)
                if err_resp:
                    return err_resp
                text = v_text or ""
            elif photo:
                p_text, err_resp = await _handle_telegram_photo_msg(photo, caption, chat_id, business_type)
                if err_resp:
                    return err_resp
                text = p_text or ""

            agent = agent_manager.get_agent(business_type)

            if text.lower() == "/start":
                tenant_store.clear_session(session_id)
                session_state = tenant_store.get_session_state(session_id)
                session_state["ai_paused"] = False
                session_state["session_active"] = True
                tenant_store.save_session_state(session_id, session_state)
                from core.utils import safe_format_welcome
                welcome_text = safe_format_welcome(agent.welcome_message, first_name)
                send_telegram_message(chat_id, welcome_text, business_type=business_type)
                return {"status": "ok"}

            is_unpause_trigger = update.get("is_unpause_trigger", False)

            dialog_res = await process_dialog_turn(
                session_id=session_id,
                user_message=text,
                business_type=business_type,
                channel="telegram",
                chat_id=str(chat_id),
                client_name=first_name,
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

            if dialog_res.reply_text and dialog_res.status not in ("ignored", "paused"):
                send_telegram_message(chat_id, dialog_res.reply_text, business_type=business_type)

            return {"status": "ok"}
    except Exception as e:
        logger.error(f"[Telegram] Error processing message for {chat_id}: {e}")
        return {"status": "error", "error": str(e)}


async def trigger_telegram_reply(chat_id: str | int, business_type: str = "gladkaya", background_tasks: BackgroundTasks = None):
    """
    Генерирует и отправляет ответ ИИ на последнее сообщение пользователя в Telegram после снятия с паузы.
    """
    business_type = resolve_business_type(business_type=business_type)
    tenant_store = get_store(business_type)
    session_id = f"tg_{business_type}_{chat_id}"
    session_messages = tenant_store.get_session_messages(session_id)
    session_state = tenant_store.get_session_state(session_id)
    
    first_name = session_state.get("client_name") or "Клиент"

    if not session_messages:
        last_msg_text = f"<system_feedback>Оператор передал управление ИИ-ассистенту в Telegram для клиента {first_name}. Пожалуйста, вежливо поприветствуйте клиента по имени и спросите, чем можете помочь.</system_feedback>"
    else:
        unanswered_user_text, cleaned_messages = extract_unanswered_user_messages(session_messages)
        if unanswered_user_text:
            if is_human_handover_requested(unanswered_user_text):
                logger.info(f"Сессия Telegram {session_id}. Неотвеченное сообщение было запросом человека, автоответ не требуется.")
                return {"status": "ok", "action": "unpaused_idle"}
            msg_time = float(session_state.get("last_user_message_time") or 0.0)
            if is_stale_simple_greeting(unanswered_user_text, msg_time):
                logger.info(f"Сессия Telegram {session_id}. Неотвеченное приветствие '{unanswered_user_text}' устарело, автоответ не требуется.")
                return {"status": "ok", "action": "unpaused_idle"}
            tenant_store.save_session_messages(session_id, cleaned_messages)
            logger.info(f"Сессия Telegram {session_id}. Найдено неотвеченное сообщение клиента при снятии с паузы: '{unanswered_user_text}'. Передаем в ИИ.")
            last_msg_text = unanswered_user_text
        else:
            # Если последнее сообщение от оператора/мастера (assistant), инжектируем системную подсказку
            last_op_msg = extract_last_operator_message(session_messages)
            expert_label = "Татьяна (эксперт/мастер)" if business_type == "gladkaya" else "Оператор/Администратор"
            if last_op_msg:
                last_msg_text = (
                    f"<system_feedback>{expert_label} только что лично ответил(а) клиенту {first_name}: \"{last_op_msg}\". "
                    f"Управление диалогом передано вам. "
                    f"СТРОГИЕ ПРАВИЛА: "
                    f"1. Категорически ЗАПРЕЩЕНО здороваться заново ('Здравствуйте', 'Добрый день')! "
                    f"2. Категорически ЗАПРЕЩЕНО писать 'скоро ответит' или 'передаю вопрос' — оператор УЖЕ ответил(а) клиенту! "
                    f"3. Опираясь на ответ (\"{last_op_msg}\"), сразу продолжите диалог с клиентом и предложите целевое действие (запись на слот или оформление).</system_feedback>"
                )
                logger.info(f"Сессия Telegram {session_id}. Последнее сообщение от оператора: '{last_op_msg}'. Инжектируем специализированный prompt.")
            else:
                logger.info(f"Сессия Telegram {session_id}. Нет неотвеченных сообщений. Сессия возобновлена без лишней отправки сообщения.")
                return {"status": "ok", "action": "unpaused_idle"}

    mock_update = {
        "update_id": int(time.time() * 1000),
        "is_unpause_trigger": True,
        "message": {
            "chat": {"id": int(chat_id) if str(chat_id).lstrip("-").isdigit() else chat_id},
            "from": {"first_name": first_name},
            "text": last_msg_text
        }
    }
    
    logger.info(f"Сессия Telegram {session_id}. Запуск фонового автоответа ИИ после снятия с паузы.")
    await telegram_webhook_inner(business_type, mock_update, background_tasks)


def _unpause_session_for_channel(target_id: str, session_id: str, business_type: str = "gladkaya") -> dict:
    from services.channel_pause_service import unpause_session_and_notify
    return unpause_session_and_notify(
        business_type=business_type,
        session_id=session_id,
        target_id=target_id,
    )


def _finish_unpause_ui(token: str, query_id: str, chat_id: int, message_id: int, orig_text: str, alert_title: str):
    answer_callback_query(token, query_id, text=f"🤖 ИИ-ассистент снова включен ({alert_title})!")
    new_text = orig_text
    if "🟢 ИИ-ассистент успешно включен обратно" not in new_text:
        new_text += "\n\n🟢 <b>ИИ-ассистент успешно включен обратно.</b>"
    edit_telegram_message_text(token, chat_id, message_id, new_text, reply_markup={"inline_keyboard": []})


def process_telegram_callback_bg(business_type: str, callback_query: dict):
    """
    Выполняет операции по обработке callback_query в фоновом режиме:
    - Снятие паузы в БД (YDB/SQLite)
    - Telegram API запросы (answerCallbackQuery, editMessageText)
    - Запуск автоответа в WhatsApp / Telegram / MAX Bot / Personal MAX
    """
    logger.info(f"Запущена фоновая обработка callback_query: id={callback_query.get('id')}, tenant={business_type}")
    business_type = resolve_business_type(business_type=business_type)
    tenant_store = get_store(business_type)
    query_id = callback_query.get("id")
    data = callback_query.get("data", "")
    message = callback_query.get("message", {})
    chat_id = message.get("chat", {}).get("id")
    message_id = message.get("message_id")
    orig_text = message.get("text", "")
    token = get_telegram_token(business_type)

    from services.channel_pause_service import dispatch_channel_unpause, parse_unpause_callback

    parsed_unpause = parse_unpause_callback(data, business_type=business_type)
    if parsed_unpause:
        _, alert_title, _, _ = parsed_unpause
        _finish_unpause_ui(token, query_id, chat_id, message_id, orig_text, alert_title)
        try:
            import asyncio
            asyncio.run(dispatch_channel_unpause(data, business_type=business_type))
        except Exception as e:
            logger.error(f"Ошибка при запуске фонового автоответа ({alert_title}): {e}")
        return

    if data.startswith("proactive_send_") or data.startswith("proactive_skip_"):
        from services.proactive_care_service import handle_proactive_draft_callback, parse_proactive_callback_data
        parsed_proactive = parse_proactive_callback_data(data, default_business_type=business_type)
        if not parsed_proactive:
            answer_callback_query(token, query_id, text="Некорректный ID черновика", show_alert=True)
            return
        action, target_tenant, draft_id = parsed_proactive
        target_store = get_store(target_tenant)
        is_send = action == "send"

        ok, status_msg = handle_proactive_draft_callback(
            target_store, draft_id=draft_id, action=action, business_type=target_tenant
        )
        answer_callback_query(token, query_id, text=status_msg, show_alert=not ok)
        if ok:
            badge = "\n\n✅ <b>Отправлено в MAX</b>" if is_send else "\n\n⏭️ <b>Пропущено</b>"
            new_text = orig_text + badge if badge.strip() not in orig_text else orig_text
            edit_telegram_message_text(token, chat_id, message_id, new_text, reply_markup={"inline_keyboard": []})
        return

    if data == "maxp_check_status" or data.startswith("maxp_check_status_"):
        from services.max_personal_service import get_max_bridge_status
        b_key = data.replace("maxp_check_status_", "") if data.startswith("maxp_check_status_") else business_type
        status_info = get_max_bridge_status(business_type=b_key)
        status_name = status_info.get("status", "DISCONNECTED")
        is_ready = status_name == "READY" or status_info.get("authenticated")
        phone_text = f" (+{status_info.get('phone')})" if status_info.get("phone") else ""
        alert_msg = f"🟢 Личный MAX активен и готов к работе!{phone_text}" if is_ready else (
            "🟡 Требуется авторизация (QR или SMS) в личном кабинете." if status_name in ("QR_READY", "WAIT_CODE", "WAIT_2FA")
            else f"🔴 Статус MAX: {status_name}"
        )
        answer_callback_query(token, query_id, text=alert_msg, show_alert=True)

    elif data.startswith("maxp_mute_alerts_") or data.startswith("maxp_unmute_alerts_"):
        from services.max_personal_service import set_max_disconnect_alerts_enabled
        is_mute = data.startswith("maxp_mute_alerts_")
        b_key = data.replace("maxp_mute_alerts_", "").replace("maxp_unmute_alerts_", "")
        set_max_disconnect_alerts_enabled(not is_mute, business_type=b_key)
        if is_mute:
            answer_callback_query(
                token,
                query_id,
                text="🔕 Оповещения об отключении личного MAX отключены. Включить можно в ЛК.",
                show_alert=True
            )
            new_text = orig_text
            if "🔕 Оповещения об отключении MAX" not in new_text:
                new_text += "\n\n🔕 <i>Оповещения об отключении MAX отключены.</i>"
            new_markup = {
                "inline_keyboard": [
                    [{"text": "🔔 Включить оповещения MAX", "callback_data": f"maxp_unmute_alerts_{b_key}"}]
                ]
            }
            edit_telegram_message_text(token, chat_id, message_id, new_text, reply_markup=new_markup)
        else:
            answer_callback_query(
                token,
                query_id,
                text="🔔 Оповещения об отключении личного MAX снова включены!",
                show_alert=True
            )
            new_text = orig_text.replace("\n\n🔕 Оповещения об отключении MAX отключены.", "")
            if "🔔 Оповещения об отключении MAX" not in new_text:
                new_text += "\n\n🔔 <i>Оповещения об отключении MAX включены.</i>"
            new_markup = {
                "inline_keyboard": [
                    [{"text": "🔕 Отключить оповещения MAX", "callback_data": f"maxp_mute_alerts_{b_key}"}]
                ]
            }
            edit_telegram_message_text(token, chat_id, message_id, new_text, reply_markup=new_markup)

    elif data == "wa_check_status" or data.startswith("wa_check_status_"):
        from services.whatsapp_service import get_whatsapp_bridge_status
        b_key = data.replace("wa_check_status_", "") if data.startswith("wa_check_status_") else business_type
        status_info = get_whatsapp_bridge_status(business_type=b_key)
        status_name = status_info.get("status", "UNKNOWN")
        is_ready = status_name in ("READY", "AUTHENTICATED")
        phone_text = f" (+{status_info.get('phone')})" if status_info.get("phone") else ""
        alert_msg = f"🟢 WhatsApp активен и готов к работе!{phone_text}" if is_ready else (
            "🟡 Требуется сканирование QR-кода! Перейдите по ссылке в сообщении." if status_name == "QR_READY"
            else f"🔴 Статус WhatsApp: {status_name}"
        )
        answer_callback_query(token, query_id, text=alert_msg, show_alert=True)

    elif data.startswith("wa_mute_alerts_") or data.startswith("wa_unmute_alerts_"):
        from services.whatsapp_service import set_whatsapp_disconnect_alerts_enabled
        is_mute = data.startswith("wa_mute_alerts_")
        b_key = data.replace("wa_mute_alerts_", "").replace("wa_unmute_alerts_", "")
        set_whatsapp_disconnect_alerts_enabled(not is_mute, business_type=b_key)
        from core.tenant import get_tenant_config
        tenant_label = get_tenant_config(b_key).get("display_name") or b_key
        if is_mute:
            answer_callback_query(
                token,
                query_id,
                text=f"🔕 Оповещения об отключении WhatsApp ({tenant_label}) отключены. Включить их можно в личном кабинете CRM.",
                show_alert=True
            )
            new_text = orig_text
            if "🔕 Оповещения об отключении WhatsApp" not in new_text:
                new_text += f"\n\n🔕 <i>Оповещения об отключении WhatsApp ({tenant_label}) отключены.</i>"
            new_markup = {
                "inline_keyboard": [
                    [{"text": "🔔 Включить оповещения WA", "callback_data": f"wa_unmute_alerts_{b_key}"}]
                ]
            }
            edit_telegram_message_text(token, chat_id, message_id, new_text, reply_markup=new_markup)
        else:
            answer_callback_query(
                token,
                query_id,
                text=f"🔔 Оповещения об отключении WhatsApp ({tenant_label}) снова включены!",
                show_alert=True
            )
            new_text = orig_text.replace(f"\n\n🔕 Оповещения об отключении WhatsApp ({tenant_label}) отключены.", "")
            if "🔔 Оповещения об отключении WhatsApp" not in new_text:
                new_text += f"\n\n🔔 <i>Оповещения об отключении WhatsApp ({tenant_label}) включены.</i>"
            new_markup = {
                "inline_keyboard": [
                    [{"text": "🔕 Отключить оповещения WA", "callback_data": f"wa_mute_alerts_{b_key}"}]
                ]
            }
            edit_telegram_message_text(token, chat_id, message_id, new_text, reply_markup=new_markup)



async def handle_telegram_callback(business_type: str, callback_query: dict, request: Request):
    """
    Принимает клик в Telegram, запускает фоновую обработку через прямой поток и мгновенно возвращает ответ.
    """
    logger.info(f"Получен Telegram callback_query (id={callback_query.get('id')}, tenant={business_type}). Запуск фоновой обработки.")
    query_id = callback_query.get("id")
    if not query_id:
        return {"status": "ignored"}
        
    threading.Thread(target=process_telegram_callback_bg, args=(business_type, callback_query)).start()
    return {"status": "ok"}


def process_telegram_message_bg(business_type: str, update: dict):
    """
    Фоновый обработчик входящего сообщения в Telegram-бот.
    Проверяет статус обработки в YDB/SQLite и запускает обработку сообщения.
    """
    business_type = resolve_business_type(business_type=business_type)
    tenant_store = get_store(business_type)
    update_id = update.get("update_id")
    message = update.get("message", {})
    chat_id = message.get("chat", {}).get("id")
    session_id = f"tg_{business_type}_{chat_id}"
    
    if update_id:
        try:
            session_state = tenant_store.get_session_state(session_id)
            now_ts = time.time()
            processing_start = session_state.get("processing_start_time", 0.0)
            is_stale_processing = (now_ts - processing_start > 60.0)
            
            processed_list = session_state.get("processed_update_ids", [])
            is_processing = session_state.get("processing_update_id") == update_id
            is_processed = (update_id in processed_list) or (session_state.get("last_processed_update_id") == update_id)
            
            if is_processed or (is_processing and not is_stale_processing):
                logger.info(f"Telegram background task: update_id {update_id} already processed or processing in YDB. Skipping.")
                return
                
            session_state["processing_update_id"] = update_id
            session_state["processing_start_time"] = now_ts
            tenant_store.save_session_state(session_id, session_state)
        except Exception as state_err:
            logger.error(f"Error checking/saving update_id state in YDB in background: {state_err}")
            
    try:
        import asyncio
        asyncio.run(telegram_webhook_inner(business_type, update, None))
    except Exception as e:
        logger.error(f"Error processing Telegram webhook in background: {e}")
    finally:
        if update_id:
            with _updates_lock:
                if update_id in _processing_updates:
                    _processing_updates.remove(update_id)
                _processed_updates.add(update_id)
                if len(_processed_updates) > 1000:
                    try:
                        _processed_updates.clear()
                    except Exception as e:
                        logger.warning(f"Ошибка очистки _processed_updates в telegram: {e}")
            try:
                state = tenant_store.get_session_state(session_id)
                processed_list = state.get("processed_update_ids", [])
                if update_id not in processed_list:
                    processed_list.append(update_id)
                    processed_list = processed_list[-100:]
                state["processed_update_ids"] = processed_list
                state["last_processed_update_id"] = update_id
                if state.get("processing_update_id") == update_id:
                    state["processing_update_id"] = None
                tenant_store.save_session_state(session_id, state)
            except Exception as e:
                logger.error(f"Error saving final update state to YDB in background: {e}")


@webhook_router.post("/telegram/{business_type}/webhook")
async def telegram_webhook(business_type: str, update: dict, request: Request):
    """
    Основной вебхук для Telegram-бота с моментальным ответом и фоновым вызовом через self-invocation.
    """
    logger.info(f"Получен внешний вебхук от Telegram ({business_type}): update_id={update.get('update_id')}")
    
    callback_query = update.get("callback_query")
    if callback_query:
        return await handle_telegram_callback(business_type, callback_query, request)
        
    update_id = update.get("update_id")
    message = update.get("message")
    if not message:
        return {"status": "ignored"}
        
    chat = message.get("chat")
    if not chat or chat.get("type") in ("group", "supergroup", "channel"):
        return {"status": "ignored"}
        
    if update_id:
        with _updates_lock:
            if update_id in _processed_updates or update_id in _processing_updates:
                logger.info(f"Telegram webhook: update_id {update_id} already processing or processed (in-memory). Ignoring.")
                return {"status": "ok"}
            _processing_updates.add(update_id)
            
    threading.Thread(target=process_telegram_message_bg, args=(business_type, update)).start()
    return {"status": "ok"}


@router.post("/telegram/{business_type}/unpause/{chat_id}")
async def unpause_ai_for_telegram_client(
    business_type: str,
    chat_id: str,
    current_user: dict = Depends(verify_crm_auth),
):
    """
    Ручной эндпоинт для снятия ИИ с паузы для клиента в Telegram.
    """
    from services.channel_pause_service import unpause_session_and_notify

    business_type = enforce_user_business_type(current_user, business_type)
    tenant_store = get_store(business_type)
    session_id = f"tg_{business_type}_{chat_id}"
    try:
        client_state = tenant_store.get_session_state(session_id) or {}
        client_name = client_state.get("client_name") or client_state.get("name") or "Клиент"
        notify_text = (
            f"🟢 <b>ИИ включен обратно для клиента в Telegram!</b>\n\n"
            f"👤 <b>Клиент:</b> {client_name}\n"
            f"🆔 <b>Telegram ID:</b> {chat_id}\n\n"
            f"ℹ️ <i>ИИ-ассистент возобновил автоответы.</i>"
        )
        unpause_session_and_notify(
            business_type=business_type,
            session_id=session_id,
            target_id=chat_id,
            notify_text=notify_text,
            notify_fn=notify_admins_telegram,
        )
        logger.info(f"Сессия Telegram {session_id} ручное снятие с паузы (unpause endpoint).")
        await trigger_telegram_reply(chat_id, business_type)
        return {"status": "ok", "message": f"ИИ включен для Telegram {chat_id}"}
    except Exception as e:
        raise safe_internal_error(logger, "Ошибка при ручном снятии с паузы в Telegram", e)


@router.post("/telegram/{business_type}/pause/{chat_id}")
def pause_ai_for_telegram_client(
    business_type: str,
    chat_id: str,
    current_user: dict = Depends(verify_crm_auth),
):
    """
    Ручной эндпоинт для перевода ИИ в режим паузы для клиента в Telegram.
    """
    from services.channel_pause_service import pause_session_and_notify

    business_type = enforce_user_business_type(current_user, business_type)
    tenant_store = get_store(business_type)
    session_id = f"tg_{business_type}_{chat_id}"
    try:
        client_state = tenant_store.get_session_state(session_id) or {}
        client_name = client_state.get("client_name") or client_state.get("name") or "Клиент"
        notify_text = (
            f"⚠️ <b>ИИ отключен для клиента в Telegram!</b>\n\n"
            f"👤 <b>Клиент:</b> {client_name}\n"
            f"🆔 <b>Telegram ID:</b> {chat_id}\n\n"
            f"ℹ️ <i>ИИ-ассистент переведен на паузу вручную.</i>"
        )
        pause_session_and_notify(
            business_type=business_type,
            session_id=session_id,
            target_id=chat_id,
            notify_text=notify_text,
            callback_data=f"unpause_tg_{chat_id}",
            cooldown_seconds=0.0,
            notify_fn=notify_admins_telegram,
        )
        logger.info(f"Сессия Telegram {session_id} ручной перевод в паузу (pause endpoint).")
        return {"status": "ok", "message": f"ИИ отключен для Telegram {chat_id}"}
    except Exception as e:
        raise safe_internal_error(logger, "Ошибка при ручном переводе в паузу в Telegram", e)


# ── НАСТРОЙКА ОТДЕЛЬНОГО TELEGRAM-БОТА ТЕНАНТА ──────────────────────────────

class TenantTelegramConfigRequest(BaseModel):
    bot_token: Optional[str] = None
    admin_chat_ids: Optional[str] = None
    business_type: Optional[str] = None


def _mask_bot_token(token: str) -> str:
    if not token:
        return ""
    if ":" in token:
        bot_id, secret = token.split(":", 1)
        if len(secret) > 8:
            return f"{bot_id}:{secret[:4]}...{secret[-4:]}"
        return f"{bot_id}:***"
    if len(token) > 10:
        return f"{token[:4]}...{token[-4:]}"
    return "***"


async def _build_tenant_telegram_status(b_type: str) -> dict:
    tenant_store = get_store(b_type)
    db_token = (tenant_store.get_setting("telegram_bot_token", "") or "").strip()
    env_token = (os.getenv(f"TELEGRAM_BOT_TOKEN_{b_type.upper()}") or "").strip()
    effective_token = get_telegram_token(b_type)

    if db_token:
        source = "db"
    elif env_token:
        source = "env"
    elif effective_token and not is_strictly_isolated_tenant(b_type):
        source = "global_env"
    else:
        source = "none"

    if is_strictly_isolated_tenant(b_type):
        chat_ids = get_admin_telegram_chat_ids(business_type=b_type) or get_alert_telegram_chat_ids(business_type=b_type)
    else:
        chat_ids = get_admin_telegram_chat_ids() or get_alert_telegram_chat_ids()

    webhook_url = f"{APP_PUBLIC_URL}/api/telegram/{b_type}/webhook"
    bot_username = ""
    bot_name = ""
    current_webhook_url = ""

    if effective_token and "your_telegram" not in effective_token and not is_test_environment():
        import httpx
        try:
            async with httpx.AsyncClient(timeout=3.0) as client:
                me_res = await client.get(f"https://api.telegram.org/bot{effective_token}/getMe")
                if me_res.status_code == 200 and me_res.json().get("ok"):
                    me_data = me_res.json().get("result", {})
                    bot_username = me_data.get("username", "")
                    bot_name = me_data.get("first_name", "")
                wh_res = await client.get(f"https://api.telegram.org/bot{effective_token}/getWebhookInfo")
                if wh_res.status_code == 200 and wh_res.json().get("ok"):
                    current_webhook_url = wh_res.json().get("result", {}).get("url", "")
        except Exception as e:
            logger.debug(f"[Telegram TenantConfig] Ошибка опроса Bot API ({b_type}): {e}")

    return {
        "business_type": b_type,
        "strict_isolation": is_strictly_isolated_tenant(b_type),
        "configured": bool(effective_token and "your_telegram" not in effective_token),
        "token_masked": _mask_bot_token(effective_token),
        "source": source,
        "bot_username": bot_username,
        "bot_name": bot_name,
        "admin_chat_ids": [str(c) for c in chat_ids],
        "admin_chat_ids_str": ", ".join(str(c) for c in chat_ids),
        "webhook_url": webhook_url,
        "current_webhook_url": current_webhook_url,
    }


@router.get("/telegram/tenant-config")
async def get_tenant_telegram_config(
    business_type: Optional[str] = None,
    current_user: dict = Depends(verify_crm_auth),
):
    """Возвращает статус и настройки отдельного Telegram-бота для текущего тенанта."""
    b_type = enforce_user_business_type(current_user, business_type)
    return await _build_tenant_telegram_status(b_type)


@router.post("/telegram/tenant-config")
async def save_tenant_telegram_config(
    req: TenantTelegramConfigRequest,
    current_user: dict = Depends(verify_crm_auth),
):
    """Сохраняет токен отдельного Telegram-бота и/или список chat_id в изолированную БД тенанта."""
    b_type = enforce_user_business_type(current_user, req.business_type)
    tenant_store = get_store(b_type)

    if req.bot_token is not None:
        clean_token = req.bot_token.strip()
        if clean_token:
            if not is_test_environment():
                import httpx
                try:
                    async with httpx.AsyncClient(timeout=4.0) as client:
                        res = await client.get(f"https://api.telegram.org/bot{clean_token}/getMe")
                        data = res.json()
                        if res.status_code != 200 or not data.get("ok"):
                            raise HTTPException(status_code=400, detail="Недействительный токен Telegram-бота (Bot API отклонил getMe).")
                except HTTPException:
                    raise
                except Exception as e:
                    raise HTTPException(status_code=400, detail=f"Не удалось проверить токен через Telegram API: {e}")
            tenant_store.set_setting("telegram_bot_token", clean_token)
        else:
            tenant_store.set_setting("telegram_bot_token", "")

    if req.admin_chat_ids is not None:
        tenant_store.set_setting("telegram_admin_chat_ids", req.admin_chat_ids.strip())

    status_data = await _build_tenant_telegram_status(b_type)
    status_data["status"] = "success"
    return status_data


@router.post("/telegram/tenant-test")
async def send_tenant_telegram_test(
    business_type: Optional[str] = None,
    current_user: dict = Depends(verify_crm_auth),
):
    """Отправляет тестовое сообщение СТРОГО в отдельного Telegram-бота текущего тенанта."""
    b_type = enforce_user_business_type(current_user, business_type)
    token = get_telegram_token(b_type)
    if not token or "your_telegram" in token:
        raise HTTPException(
            status_code=400,
            detail=f"Отдельный Telegram-бот для '{b_type}' еще не настроен. Укажите токен бота."
        )

    test_msg = (
        f"✅ <b>Тест отдельного Telegram-бота ({b_type})</b>\n\n"
        f"Этот сигнал отправлен из изолированного кабинета <code>{b_type}</code>.\n"
        f"🔒 Уведомления этого ЛК остаются строго в данном боте и не попадают в боты других салонов."
    )
    sent = notify_admins_telegram(text=test_msg, business_type=b_type)
    if not sent:
        raise HTTPException(
            status_code=400,
            detail="Не заданы получатели уведомлений (Telegram Chat ID) для данного тенанта."
        )
    return {
        "status": "success",
        "business_type": b_type,
        "sent_to": [str(c) for c in sent],
        "message": f"Тестовое сообщение отправлено в {', '.join(str(c) for c in sent)}"
    }


@router.post("/telegram/tenant-set-webhook")
async def set_tenant_telegram_webhook(
    business_type: Optional[str] = None,
    current_user: dict = Depends(verify_crm_auth),
):
    """Регистрирует webhook /api/telegram/{business_type}/webhook строго на боте текущего тенанта."""
    b_type = enforce_user_business_type(current_user, business_type)
    token = get_telegram_token(b_type)
    if not token or "your_telegram" in token:
        raise HTTPException(status_code=400, detail=f"Токен Telegram-бота для '{b_type}' не настроен.")

    webhook_url = f"{APP_PUBLIC_URL}/api/telegram/{b_type}/webhook"
    if is_test_environment():
        return {"status": "success", "business_type": b_type, "webhook_url": webhook_url, "ok": True}

    import httpx
    secret_token = (
        os.getenv(f"TELEGRAM_WEBHOOK_SECRET_{b_type.upper()}", "").strip()
        or os.getenv("TELEGRAM_WEBHOOK_SECRET", "").strip()
    )
    wh_payload = {"url": webhook_url}
    if secret_token:
        wh_payload["secret_token"] = secret_token
    try:
        async with httpx.AsyncClient(timeout=8.0, proxy=get_telegram_proxy_url()) as client:
            res = await client.post(
                f"https://api.telegram.org/bot{token}/setWebhook",
                json=wh_payload,
            )
            data = res.json()
            if res.status_code != 200 or not data.get("ok"):
                raise HTTPException(status_code=400, detail=f"Telegram API вернул ошибку: {data}")
            return {
                "status": "success",
                "business_type": b_type,
                "webhook_url": webhook_url,
                "telegram_response": data,
            }
    except HTTPException:
        raise
    except Exception as e:
        raise safe_internal_error(logger, "Ошибка регистрации webhook Telegram", e)
