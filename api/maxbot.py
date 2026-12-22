import collections
import json
import os
import uuid
import httpx
from metrics import get_tracer, observe, propagate_attributes, annotate_current_span
import logging
import tempfile
import time
import threading
from datetime import datetime, timedelta

from typing import Optional
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel
from core.config import (
    YANDEX_API_KEY, YANDEX_FOLDER_ID, APP_PUBLIC_URL, get_maxbot_token, get_maxbot_bot_name, get_admin_max_chat_ids
)
from core.security import create_max_notify_bind_token, verify_max_notify_bind_token
from core.tenant import (
    resolve_business_type,
    enforce_user_business_type,
    is_strictly_isolated_tenant,
    get_all_tenants,
    InvalidTenantError,
)
from core.utils import (
    extract_last_operator_message,
    extract_unanswered_user_messages,
    is_human_handover_requested,
    is_stale_simple_greeting,
    resolve_date_from_trial_time,
    sanitize_user_input,
)
from database import get_store
from api.dependencies import verify_crm_auth, verify_maxbot_webhook
from core.errors import safe_internal_error
from agent_manager import agent_manager
import llm
from llm import call_yandex_gpt, extract_order_json, extract_cancel_json, clean_response_text, trim_history_by_tokens
from rag_search import get_kb_context

from services.slots_service import get_multiple_free_slots, get_upcoming_saturday_str
from services.chat_service import check_and_process_slot_request, check_booking_slot_availability, update_session_state
from services.order_service import validate_order_data, normalize_order_keys, cancel_booking_by_ai, resolve_real_phone, is_valid_phone, format_display_phone
from services.telegram_service import send_telegram_message, is_test_environment
from services.maxbot_service import send_maxbot_message
from services.dialog_engine import process_dialog_turn

logger = logging.getLogger("ai_admin")
router = APIRouter(dependencies=[Depends(verify_crm_auth)])
webhook_router = APIRouter(dependencies=[Depends(verify_maxbot_webhook)])

_processing_updates = set()
_processed_updates = set()
_updates_lock = threading.Lock()

_notify_dedup_lock = threading.Lock()
_processed_notify_events = collections.deque(maxlen=500)
_processed_notify_events_set = set()
_booking_action_lock = threading.Lock()
_bind_nonce_lock = threading.Lock()


def _get_authorized_tenants_for_max_user(user_id) -> list[str]:
    """Возвращает список тенантов, где user_id точно присутствует в max_admin_chat_ids (без substring-совпадений)."""
    uid_str = str(user_id or "").strip()
    if not uid_str:
        return []
    authorized = []
    for t_candidate in get_all_tenants():
        try:
            admin_ids = [str(x).strip() for x in get_admin_max_chat_ids(t_candidate)]
        except Exception:
            admin_ids = []
        if uid_str in admin_ids:
            authorized.append(t_candidate)
    return authorized


def _consume_max_notify_bind_nonce(tenant_store, nonce: str, exp: int) -> bool:
    """Атомарно помечает одноразовый nonce токена привязки как использованный."""
    now_ts = int(time.time())
    with _bind_nonce_lock:
        raw_json = tenant_store.get_setting("max_notify_used_bind_nonces", "{}") or "{}"
        try:
            used = json.loads(raw_json)
            if not isinstance(used, dict):
                used = {}
        except Exception:
            used = {}
        used = {
            str(k): int(v)
            for k, v in used.items()
            if isinstance(v, (int, float)) and int(v) >= now_ts
        }
        if nonce in used:
            return False
        used[nonce] = int(exp)
        tenant_store.set_setting(
            "max_notify_used_bind_nonces",
            json.dumps(used, separators=(",", ":")),
        )
        return True


def _resolve_unpause_tenant_candidates(
    cb_data: str,
    authorized_tenants: list[str],
    message_text: str = "",
) -> list[str]:
    """Определяет порядок тенантов для снятия паузы: приоритет подсказке [tenant] и тенантам с активной паузой."""
    if len(authorized_tenants) <= 1:
        return list(authorized_tenants)

    from services.channel_pause_service import _collect_matching_sessions, parse_unpause_callback

    hinted: list[str] = []
    lower_msg = (message_text or "").lower()
    for t in authorized_tenants:
        if f"[{t.lower()}]" in lower_msg:
            hinted.append(t)

    ordered = hinted + [t for t in authorized_tenants if t not in hinted]
    exact_paused_tenants: list[str] = []
    linked_paused_tenants: list[str] = []
    for t_candidate in ordered:
        parsed = parse_unpause_callback(cb_data, business_type=t_candidate)
        if not parsed:
            continue
        _, _, target_id, session_id = parsed
        try:
            candidate_store = get_store(t_candidate)
            exact_state = candidate_store.get_session_state(session_id) or {}
            if exact_state.get("ai_paused"):
                exact_paused_tenants.append(t_candidate)
                continue
            matching_sids = _collect_matching_sessions(candidate_store, session_id, target_id=target_id)
            for sid in matching_sids:
                st = candidate_store.get_session_state(sid) or {}
                if st.get("ai_paused"):
                    linked_paused_tenants.append(t_candidate)
                    break
        except Exception as exc:
            logger.debug(f"[MaxNotifyWebhook] Ошибка проверки паузы в тенанте {t_candidate}: {exc}")

    if exact_paused_tenants:
        return exact_paused_tenants
    if linked_paused_tenants:
        return linked_paused_tenants
    return hinted if hinted else ordered


def _answer_max_callback(query_id, ack_text: str) -> None:
    if not query_id:
        return
    try:
        from core.config import get_max_notify_token
        import requests
        t_notif = get_max_notify_token()
        requests.post(
            f"https://platform-api.max.ru/answers?callback_id={query_id}",
            headers={"Authorization": t_notif, "Content-Type": "application/json; charset=utf-8"},
            json={"text": ack_text},
            timeout=3,
        )
    except Exception:
        pass

@observe(name="maxbot-webhook")
async def maxbot_webhook_inner(business_type: str, update: dict, background_tasks: BackgroundTasks = None):
    """
    Внутренний обработчик вебхука для MaxBot (Messenger MAX).
    """
    business_type = resolve_business_type(business_type=business_type)
    tenant_store = get_store(business_type)
    logger.info(f"Получен вебхук от MaxBot (внутренний, {business_type}): update_type={update.get('update_type')}")
    
    chat = update.get("chat")
    if not chat:
        return {"status": "ignored"}
        
    chat_id = str(chat.get("id") or "").strip()
    is_user = chat.get("is_user")
    if is_user is None:
        is_user = (chat.get("chat_type") == "dialog")
    from_user = update.get("from", {})
    first_name = from_user.get("display_name") or from_user.get("name") or from_user.get("login", "Клиент")
    text = update.get("text", "")
    if text is None:
        text = ""
    text = text.strip()
    
    if not text:
        return {"status": "ignored"}
        
    session_id = f"maxbot_{chat_id}"
    trace_id = uuid.uuid4().hex

    try:
        with propagate_attributes(session_id=session_id, metadata={"business_type": business_type}):
            agent = agent_manager.get_agent(business_type)
            
            if text.lower() == "/start":
                tenant_store.clear_session(session_id)
                session_state = tenant_store.get_session_state(session_id)
                session_state["ai_paused"] = False
                session_state["session_active"] = True
                session_state["maxbot_is_user"] = is_user
                session_state["client_name"] = first_name
                tenant_store.save_session_state(session_id, session_state)
                from core.utils import safe_format_welcome
                welcome_text = safe_format_welcome(agent.welcome_message, first_name)
                send_maxbot_message(chat_id, welcome_text, business_type=business_type, is_user=is_user)
                return {"status": "ok"}
            
            is_unpause_trigger = update.get("is_unpause_trigger", False)

            dialog_res = await process_dialog_turn(
                session_id=session_id,
                user_message=text,
                business_type=business_type,
                channel="maxbot",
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

            # Проверяем состояние паузы перед отправкой (пропуская подтверждение отписки «стоп» и ответ ожидания)
            latest_state = tenant_store.get_session_state(session_id)
            if latest_state.get("ai_paused") and not is_unpause_trigger and not dialog_res.is_handover and dialog_res.status not in ("opted_out", "paused_ack"):
                logger.info(f"Сессия MaxBot {session_id} на паузе. Отмена отправки автоответа.")
                return {"status": "ignored", "reason": "ai_paused"}

            latest_state["last_ai_response_time"] = time.time()
            latest_state["maxbot_is_user"] = is_user
            tenant_store.save_session_state(session_id, latest_state)

            if dialog_res.reply_text and dialog_res.status not in ("ignored", "paused"):
                send_maxbot_message(chat_id, dialog_res.reply_text, business_type=business_type, is_user=is_user)

            return {"status": "ok"}
    except Exception as e:
        logger.error(f"[MaxBot] Error processing webhook for {chat_id}: {e}")
        return {"status": "error", "error": str(e)}


async def trigger_maxbot_reply(chat_id: str, business_type: str = "gladkaya", background_tasks: BackgroundTasks = None):
    """
    Генерирует и отправляет ответ ИИ на последнее сообщение пользователя в MAX Bot после снятия с паузы.
    """
    business_type = resolve_business_type(business_type=business_type)
    tenant_store = get_store(business_type)
    session_id = f"maxbot_{chat_id}"
    session_messages = tenant_store.get_session_messages(session_id)
    session_state = tenant_store.get_session_state(session_id)
    
    first_name = session_state.get("client_name") or "Клиент"

    if not session_messages:
        last_msg_text = f"<system_feedback>Оператор передал управление ИИ-ассистенту в MAX Bot для клиента {first_name}. Пожалуйста, вежливо поприветствуйте клиента по имени и спросите, чем можете помочь.</system_feedback>"
    else:
        unanswered_user_text, cleaned_messages = extract_unanswered_user_messages(session_messages)
        if unanswered_user_text:
            if is_human_handover_requested(unanswered_user_text):
                logger.info(f"Сессия MAX Bot {session_id}. Неотвеченное сообщение было запросом человека, автоответ не требуется.")
                return {"status": "ok", "action": "unpaused_idle"}
            msg_time = float(session_state.get("last_user_message_time") or 0.0)
            if is_stale_simple_greeting(unanswered_user_text, msg_time):
                logger.info(f"Сессия MAX Bot {session_id}. Неотвеченное приветствие '{unanswered_user_text}' устарело, автоответ не требуется.")
                return {"status": "ok", "action": "unpaused_idle"}

            tenant_store.save_session_messages(session_id, cleaned_messages)
            logger.info(f"Сессия MAX Bot {session_id}. Найдено неотвеченное сообщение клиента при снятии с паузы: '{unanswered_user_text}'. Передаем в ИИ.")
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
                logger.info(f"Сессия MAX Bot {session_id}. Последнее сообщение от оператора: '{last_op_msg}'. Инжектируем специализированный prompt.")
            else:
                logger.info(f"Сессия MAX Bot {session_id}. Нет неотвеченных сообщений. Сессия возобновлена без лишней отправки сообщения.")
                return {"status": "ok", "action": "unpaused_idle"}

    mock_update = {
        "is_unpause_trigger": True,
        "chat": {"id": chat_id},
        "from": {"display_name": first_name, "name": first_name},
        "text": last_msg_text
    }
    
    logger.info(f"Сессия MAX Bot {session_id}. Запуск фонового автоответа ИИ после снятия с паузы.")
    await maxbot_webhook_inner(business_type, mock_update, background_tasks)


async def execute_unpause_for_channel(callback_data: str, business_type: str = "gladkaya") -> tuple[bool, str]:
    """
    Снимает паузу и запускает автоответ в соответствующем канале (WhatsApp, MAX Bot, MAX Personal, Telegram).
    """
    from services.channel_pause_service import dispatch_channel_unpause
    return await dispatch_channel_unpause(callback_data, business_type=business_type)


@webhook_router.post("/maxbot/notify/webhook")
async def max_notify_webhook(request: Request, background_tasks: BackgroundTasks = None):
    """
    Вебхук для общего бота уведомлений мастеров se15084870_1_bot.
    Обрабатывает:
    - /start [tenant_id] -> привязка мастера (user_id в MAX) к тенанту.
    - /unpause [callback_data] -> снятие клиента с паузы и запуск автоответа ИИ.
    """
    try:
        update = await request.json()
    except Exception:
        return {"status": "ignored", "reason": "invalid_json"}

    logger.info(f"[MaxNotifyWebhook] Получен вебхук: update_type={update.get('update_type')}")

    message_obj = update.get("message") or {}
    body_obj = message_obj.get("body") or {}
    sender_obj = message_obj.get("sender") or update.get("from") or {}
    recipient_obj = message_obj.get("recipient") or update.get("chat") or {}
    top_user_obj = update.get("user") or {}

    callback_obj = update.get("callback_query") or update.get("callback") or {}
    user_id = (
        callback_obj.get("user_id")
        or (callback_obj.get("user") or {}).get("user_id")
        or (callback_obj.get("user") or {}).get("id")
        or (callback_obj.get("from") or {}).get("id")
        or (callback_obj.get("from") or {}).get("user_id")
        or sender_obj.get("user_id")
        or sender_obj.get("id")
        or top_user_obj.get("user_id")
        or top_user_obj.get("id")
        or update.get("user_id")
        or recipient_obj.get("chat_id")
        or recipient_obj.get("id")
        or update.get("chat_id")
    )
    if not user_id:
        return {"status": "ignored", "reason": "no_user_id"}

    user_name = (
        (callback_obj.get("user") or {}).get("name")
        or sender_obj.get("first_name")
        or sender_obj.get("display_name")
        or sender_obj.get("name")
        or top_user_obj.get("first_name")
        or top_user_obj.get("display_name")
        or top_user_obj.get("name")
        or "Мастер"
    )
    cb_payload = (
        callback_obj.get("payload")
        or callback_obj.get("callback_data")
        or callback_obj.get("data")
        or update.get("payload")
        or update.get("callback_data")
        or ""
    )
    if update.get("update_type") == "message_callback" or cb_payload:
        raw_text = (cb_payload or "").strip()
    else:
        raw_text = (body_obj.get("text") or update.get("text") or "").strip()
    cmd = raw_text.lower()
    clean_cmd = cmd.lstrip("/").replace("-", " ").replace("_", " ")

    query_id = (
        callback_obj.get("callback_id")
        or callback_obj.get("query_id")
        or callback_obj.get("id")
        or update.get("callback_id")
        or update.get("query_id")
    )
    event_key = (
        str(update.get("update_id") or "")
        or str(query_id or "")
        or str(body_obj.get("id") or "")
        or str(update.get("id") or "")
    )
    if event_key:
        with _notify_dedup_lock:
            if event_key in _processed_notify_events_set:
                logger.info(f"[MaxNotifyWebhook] Дубликат события {event_key}, игнорируем.")
                return {"status": "ok", "reason": "duplicate_ignored"}
            if len(_processed_notify_events) == _processed_notify_events.maxlen:
                oldest = _processed_notify_events.popleft()
                _processed_notify_events_set.discard(oldest)
            _processed_notify_events.append(event_key)
            _processed_notify_events_set.add(event_key)
    default_ack_text = "🟢 Действие принято!"
    if "booking_done" in cmd or cb_payload.startswith("booking_done"):
        default_ack_text = "✅ Визит подтвержден!"
    elif "booking_noshow" in cmd or cb_payload.startswith("booking_noshow"):
        default_ack_text = "❌ Неявка зафиксирована"
    elif "unpause" in clean_cmd or cb_payload.startswith("unpause"):
        default_ack_text = "🟢 ИИ включен обратно!"
    elif cb_payload.startswith("proactive_send"):
        default_ack_text = "✅ Отправляем в MAX!"
    elif cb_payload.startswith("proactive_skip"):
        default_ack_text = "⏭️ Пропущено"

    from services.maxbot_service import send_max_notify_message

    # 1. Привязка мастера к тенанту строго по одноразовому подписанному bind-токену (/start bind_...)
    if clean_cmd.startswith("start") or clean_cmd.startswith("старт") or update.get("update_type") == "bot_started":
        raw_parts = raw_text.split(maxsplit=1)
        raw_token = raw_parts[1].strip() if len(raw_parts) > 1 else str(update.get("payload") or "").strip()
        if raw_token.lower().startswith("/start "):
            raw_token = raw_token.split(maxsplit=1)[1].strip()
        bind_data = verify_max_notify_bind_token(raw_token)
        if not bind_data:
            send_max_notify_message(
                user_id,
                "⛔ <b>Недействительная или устаревшая команда привязки.</b>\n\n"
                "Получите актуальную одноразовую команду вида <code>/start bind_...</code> "
                "в личном кабинете CRM (раздел «Каналы и оповещения»).",
                is_user=True,
            )
            return {"status": "forbidden", "reason": "invalid_or_missing_bind_token"}

        try:
            target_tenant = resolve_business_type(business_type=bind_data["tenant"])
        except InvalidTenantError:
            return {"status": "forbidden", "reason": "invalid_tenant"}

        tenant_store = get_store(target_tenant)
        if not _consume_max_notify_bind_nonce(tenant_store, bind_data["nonce"], bind_data["exp"]):
            send_max_notify_message(
                user_id,
                "⛔ <b>Эта ссылка привязки уже была использована.</b>\n\n"
                "Сгенерируйте новую одноразовую команду в личном кабинете CRM.",
                is_user=True,
            )
            return {"status": "forbidden", "reason": "bind_token_already_used"}

        existing = tenant_store.get_setting("max_admin_chat_ids", "") or ""
        u_list = [p.strip() for p in existing.replace(";", ",").split(",") if p.strip()]
        u_str = str(user_id).strip()
        if u_str not in u_list:
            u_list.append(u_str)
            tenant_store.set_setting("max_admin_chat_ids", ",".join(u_list))

        welcome_text = (
            f"Здравствуйте, {user_name}! 🌸\n\n"
            f"Ваш аккаунт в МАКС успешно подключен к системе уведомлений кабинета (<b>{target_tenant}</b>)!\n\n"
            f"Сюда будут поступать новые записи, заказы и клиенты, требующие вашего внимания.\n\n"
            f"• Чтобы включить ИИ для клиента, нажмите на команду в уведомлении или отправьте <code>/unpause</code>."
        )
        send_max_notify_message(user_id, welcome_text, is_user=True)
        return {"status": "ok", "action": "bound_tenant", "tenant": target_tenant, "user_id": user_id}

    # 1.5 Одобрение проактивных напоминаний мастером (proactive_send_* / proactive_skip_*)
    from services.proactive_care_service import handle_proactive_draft_callback, parse_proactive_callback_data
    parsed_proactive = parse_proactive_callback_data(cb_payload or raw_text)
    if parsed_proactive:
        action, target_tenant, draft_id = parsed_proactive
        authorized_tenants = _get_authorized_tenants_for_max_user(user_id)
        if target_tenant not in authorized_tenants:
            _answer_max_callback(query_id, "⛔ Нет доступа")
            return {"status": "forbidden", "reason": "unauthorized_admin_user"}
        _answer_max_callback(query_id, default_ack_text)
        with _booking_action_lock:
            tenant_store = get_store(target_tenant)
            ok, status_msg = handle_proactive_draft_callback(
                tenant_store, draft_id=draft_id, action=action, business_type=target_tenant
            )
            if status_msg:
                send_max_notify_message(user_id, status_msg, is_user=True)
        return {"status": "ok" if ok else "ignored", "action": f"proactive_{action}", "draft_id": draft_id}

    # 2. Подтверждение статуса визита мастером (Мастер-гейт): booking_done_{id} или booking_noshow_{id}
    if (
        "booking_done" in cmd
        or "booking_noshow" in cmd
        or cb_payload.startswith("booking_done")
        or cb_payload.startswith("booking_noshow")
        or clean_cmd.startswith("booking done")
        or clean_cmd.startswith("booking noshow")
    ):
        authorized_tenants = _get_authorized_tenants_for_max_user(user_id)
        if not authorized_tenants:
            _answer_max_callback(query_id, "⛔ Нет доступа")
            return {"status": "forbidden", "reason": "unauthorized_admin_user"}
        _answer_max_callback(query_id, default_ack_text)

        import re
        m_id = re.search(r"(\d+)", raw_text)
        b_id = int(m_id.group(1)) if m_id else None
        is_done = "done" in cmd or cb_payload.startswith("booking_done") or "booking done" in clean_cmd

        with _booking_action_lock:
            target_tenant = authorized_tenants[0]
            tenant_store = get_store(target_tenant)
            booking = None
            if b_id:
                for t_candidate in authorized_tenants:
                    candidate_store = get_store(t_candidate)
                    b_cand = candidate_store.get_booking_by_id(b_id)
                    if b_cand:
                        booking = b_cand
                        tenant_store = candidate_store
                        target_tenant = t_candidate
                        break

            if not booking:
                send_max_notify_message(
                    user_id,
                    f"⚠️ Запись №{b_id or ''} не найдена в вашем кабинете.",
                    is_user=True,
                )
                return {"status": "error", "reason": "booking_not_found"}

            c_name = booking.get("client_name") or "Клиент"
            srv_name = booking.get("service_name") or "процедура"
            c_status = str(booking.get("status") or "").strip().lower()
            already_noshow_sent = bool(booking.get("reminder_sent_noshow"))

            if is_done:
                if c_status in ("completed", "выполнен", "выполнено", "проведено", "завершен", "оплачено"):
                    logger.info(f"[MaxNotifyWebhook] Запись №{b_id} уже выполнена. Игнорируем повторное подтверждение.")
                    return {"status": "ok", "action": "already_completed", "booking_id": b_id}

                tenant_store.update_booking_status(b_id, "completed")
                confirm_msg = (
                    f"✅ <b>Визит подтвержден!</b>\n\n"
                    f"Запись №{b_id} (<b>{c_name}</b>, {srv_name}) отмечена как <b>«Выполнен»</b>.\n\n"
                    f"Напоминания о неявке клиенту отправлены не будут. Спасибо! 🌸"
                )
                send_max_notify_message(user_id, confirm_msg, is_user=True)
                return {"status": "ok", "action": "booking_completed", "booking_id": b_id}
            else:
                if c_status in ("no_show", "неявка") or already_noshow_sent:
                    logger.info(f"[MaxNotifyWebhook] Запись №{b_id} уже отмечена как 'no_show' (already_sent={already_noshow_sent}). Игнорируем дублирующее нажатие.")
                    return {"status": "ok", "action": "already_noshow", "booking_id": b_id}

                if c_status in ("completed", "выполнен", "выполнено", "проведено", "завершен", "оплачено"):
                    logger.warning(f"[MaxNotifyWebhook] Запись №{b_id} уже отмечена как '{c_status}'. Нельзя перевести в неявку.")
                    return {"status": "ok", "action": "conflict_already_completed", "booking_id": b_id}

                tenant_store.update_booking_status(b_id, "no_show")
                from services.reminder_service import send_noshow_client_message
                sent_client = send_noshow_client_message(booking, business_type=target_tenant, target_store=tenant_store)
                if sent_client:
                    tenant_store.mark_booking_reminder_sent(b_id, reminder_type="noshow")
                status_text = (
                    "Клиенту отправлено мягкое заботливое сообщение с предложением перенести визит."
                    if sent_client
                    else "⚠️ Клиент отмечен в базе как не явившийся, но <b>сообщение клиенту не доставлено</b> (канал связи недоступен). Пожалуйста, свяжитесь с клиентом вручную."
                )
                confirm_msg = (
                    f"❌ <b>Неявка зафиксирована</b>\n\n"
                    f"Запись №{b_id} (<b>{c_name}</b>, {srv_name}) отмечена как <b>«Неявка»</b>.\n\n"
                    f"{status_text}"
                )
                send_max_notify_message(user_id, confirm_msg, is_user=True)
                return {"status": "ok", "action": "booking_noshow", "booking_id": b_id}

    # 3. Снятие ИИ с паузы по /unpause [callback_data] или по нажатию callback-кнопки
    if (
        clean_cmd.startswith("unpause")
        or clean_cmd.startswith("включить")
        or update.get("update_type") == "message_callback"
        or cb_payload.startswith("unpause")
    ):
        authorized_tenants = _get_authorized_tenants_for_max_user(user_id)
        if not authorized_tenants:
            _answer_max_callback(query_id, "⛔ Нет доступа")
            return {"status": "forbidden", "reason": "unauthorized_admin_user"}
        _answer_max_callback(query_id, default_ack_text)

        parts = raw_text.split(maxsplit=1)
        cb_data = ""
        if len(parts) > 1 and parts[1].strip():
            cb_data = parts[1].strip()
        elif "_" in raw_text:
            cb_data = raw_text.lstrip("/")
        elif cb_payload:
            cb_data = cb_payload

        target_tenant = authorized_tenants[0]
        logger.info(f"[MaxNotifyWebhook] Снятие с паузы: cb_data='{cb_data}', user_id={user_id}, authorized_tenants={authorized_tenants}")

        # Если конкретный ID сессии не передан, ищем последнюю сессию на паузе строго среди кабинетов мастера
        if not cb_data or cb_data == "unpause":
            paused_sid = None
            for t_candidate in authorized_tenants:
                candidate_store = get_store(t_candidate)
                try:
                    with candidate_store.db.connect() as conn:
                        rows = conn.execute(
                            "SELECT session_id, session_state_json FROM sessions ORDER BY updated_at DESC LIMIT 20"
                        ).fetchall()
                        for sid, st_json in rows:
                            st = json.loads(st_json) if isinstance(st_json, str) else (st_json or {})
                            if st.get("ai_paused"):
                                paused_sid = sid
                                target_tenant = t_candidate
                                break
                except Exception as e_find:
                    logger.warning(f"[MaxNotifyWebhook] Ошибка поиска сессии на паузе ({t_candidate}): {e_find}")
                if paused_sid:
                    break

            if paused_sid:
                if paused_sid.startswith("tg_"):
                    parts_tg = paused_sid.split("_")
                    chat_id_tg = parts_tg[-1]
                    cb_data = f"unpause_tg_{chat_id_tg}"
                elif paused_sid.startswith("maxbot_"):
                    cb_data = f"unpause_max_{paused_sid.replace('maxbot_', '')}"
                elif paused_sid.startswith("whatsapp_"):
                    cb_data = f"unpause_wa_{paused_sid.replace('whatsapp_', '')}"
                elif paused_sid.startswith("max_personal_"):
                    cb_data = f"unpause_maxp_{paused_sid.replace('max_personal_', '')}"

        if cb_data:
            orig_msg_text = str(body_obj.get("text") or "")
            candidate_tenants = _resolve_unpause_tenant_candidates(
                cb_data,
                authorized_tenants,
                message_text=orig_msg_text,
            )
            for t_candidate in candidate_tenants:
                success, channel_name = await execute_unpause_for_channel(cb_data, business_type=t_candidate)
                if success:
                    send_max_notify_message(
                        user_id,
                        f"🟢 <b>ИИ включен обратно ({channel_name})!</b>\n\nАссистент возобновил автоответы и ответит на последнее сообщение клиента.",
                        is_user=True,
                    )
                    return {"status": "ok", "action": "unpaused", "channel": channel_name}

        send_max_notify_message(
            user_id,
            "ℹ️ <b>Активных диалогов на паузе не найдено</b> либо сессия уже возобновлена.",
            is_user=True,
        )
        return {"status": "ok", "action": "no_paused_session"}

    # Другой текст - подсказка
    help_text = (
        "🤖 <b>AIDA Alert</b> — бот уведомлений для мастеров.\n\n"
        "Доступные команды:\n"
        "• <code>/unpause</code> — включить ИИ для последнего клиента на паузе\n"
        "• Для привязки кабинета отправьте одноразовую команду <code>/start bind_...</code> из панели CRM («Каналы и оповещения»)"
    )
    send_max_notify_message(user_id, help_text, is_user=True)
    return {"status": "ok", "action": "help"}


@webhook_router.post("/maxbot/{business_type}/webhook")
async def maxbot_webhook(business_type: str, update: dict, background_tasks: BackgroundTasks):
    """
    Основной вебхук с дедупликацией для MaxBot (Messenger MAX).
    Обрабатывает события message_created и bot_started.
    """
    business_type = resolve_business_type(business_type=business_type)
    tenant_store = get_store(business_type)
    token = get_maxbot_token(business_type)
    if not token or "your_maxbot" in token:
        logger.info(f"MaxBot webhook: Ignoring request for {business_type} because no valid token is configured.")
        return {"status": "ok"}
        
    logger.info(f"Получен внешний вебхук от MaxBot ({business_type}): update_type={update.get('update_type')}")
    
    update_type = update.get("update_type")
    
    # 1. Обработка события bot_started (нажатие кнопки «Начать» / диплинк)
    if update_type == "bot_started":
        chat_id = str(
            update.get("chat_id")
            or update.get("user_id")
            or (update.get("user") or {}).get("user_id")
            or ""
        ).strip()
        if not chat_id:
            return {"status": "ignored"}
        user_info = update.get("user") or {}
        first_name = user_info.get("first_name") or user_info.get("name") or "Клиент"
        update_id = f"bot_started_{chat_id}_{update.get('timestamp') or int(time.time() * 1000)}"
        
        internal_update = {
            "chat": {"id": chat_id, "is_user": True, "chat_type": "dialog"},
            "from": {
                "display_name": first_name,
                "name": first_name,
                "login": str(user_info.get("user_id", "") or user_info.get("username", ""))
            },
            "text": "/start"
        }
    else:
        # 2. Обработка обычного сообщения (message_created или прямой объект message)
        message = update.get("message")
        if not message:
            return {"status": "ignored"}
            
        body = message.get("body", {})
        update_id = body.get("mid")
        
        recipient = message.get("recipient", {})
        sender = message.get("sender", {})
        
        chat_type = recipient.get("chat_type")
        is_dialog = (chat_type == "dialog") or not recipient.get("chat_id")
        
        chat_id = str(sender.get("user_id") if is_dialog else recipient.get("chat_id") or sender.get("user_id") or "").strip()
        if not chat_id:
            return {"status": "ignored"}
            
        internal_update = {
            "chat": {
                "id": chat_id,
                "is_user": is_dialog,
                "chat_type": chat_type or ("dialog" if is_dialog else "chat")
            },
            "from": {
                "display_name": sender.get("first_name", "") or sender.get("name", ""),
                "name": sender.get("name", "Клиент"),
                "login": str(sender.get("user_id", "") or sender.get("userId", ""))
            },
            "text": body.get("text", "")
        }
        
    session_id = f"maxbot_{chat_id}"
    
    if update_id:
        with _updates_lock:
            if update_id in _processed_updates or update_id in _processing_updates:
                logger.info(f"MaxBot webhook: update_id {update_id} already processing or processed (in-memory). Ignoring.")
                return {"status": "ok"}
            _processing_updates.add(update_id)
            
        try:
            session_state = tenant_store.get_session_state(session_id)
            now_ts = time.time()
            processing_start = session_state.get("processing_start_time", 0.0)
            is_stale_processing = (now_ts - processing_start > 60.0)
            
            is_processing = session_state.get("processing_update_id") == update_id
            is_processed = session_state.get("last_processed_update_id") == update_id
            
            if is_processed or (is_processing and not is_stale_processing):
                logger.info(f"MaxBot webhook: update_id {update_id} already processing or processed (YDB/SQLite). Ignoring.")
                with _updates_lock:
                    if update_id in _processing_updates:
                        _processing_updates.remove(update_id)
                    _processed_updates.add(update_id)
                return {"status": "ok"}
                
            session_state["processing_update_id"] = update_id
            session_state["processing_start_time"] = now_ts
            tenant_store.save_session_state(session_id, session_state)
        except Exception as state_err:
            logger.error(f"Error checking/saving update_id state in store: {state_err}")
            
    try:
        return await maxbot_webhook_inner(business_type, internal_update, background_tasks)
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
                        logger.warning(f"Ошибка очистки _processed_updates: {e}")
            try:
                state = tenant_store.get_session_state(session_id)
                state["last_processed_update_id"] = update_id
                if state.get("processing_update_id") == update_id:
                    state["processing_update_id"] = None
                tenant_store.save_session_state(session_id, state)
            except Exception as e:
                logger.error(f"Error saving final update state: {e}")


# ── CRM НАСТРОЙКА И РЕГИСТРАЦИЯ ОФИЦИАЛЬНОГО MAX-БОТА ТЕНАНТА ────────────────

class TenantMaxBotConfigRequest(BaseModel):
    bot_token: Optional[str] = None
    bot_name: Optional[str] = None
    business_type: Optional[str] = None
    admin_chat_ids: Optional[str] = None
    alerts_enabled: Optional[bool] = None


def _mask_maxbot_token(token: str) -> str:
    if not token:
        return ""
    if len(token) > 10:
        return f"{token[:4]}...{token[-4:]}"
    return "***"


def _build_tenant_maxbot_status(b_type: str) -> dict:
    from core.config import get_max_notify_bot_name
    from services.max_personal_service import is_max_disconnect_alerts_enabled
    tenant_store = get_store(b_type)
    db_token = (tenant_store.get_setting("maxbot_token", "") or "").strip()
    env_token = (os.getenv(f"MAXBOT_TOKEN_{b_type.upper()}") or "").strip()
    effective_token = get_maxbot_token(b_type)

    if db_token:
        source = "db"
    elif env_token:
        source = "env"
    elif effective_token and not is_strictly_isolated_tenant(b_type):
        source = "global_env"
    else:
        source = "none"

    admin_chat_ids_str = (tenant_store.get_setting("max_admin_chat_ids", "") or "").strip()
    if not admin_chat_ids_str:
        admin_chat_ids_str = (
            os.getenv(f"MAX_ADMIN_USER_IDS_{b_type.upper()}")
            or os.getenv(f"MAX_ADMIN_CHAT_IDS_{b_type.upper()}")
            or os.getenv("MAX_ADMIN_USER_IDS", "")
            or ""
        ).strip()
    admin_chat_ids = (
        [p.strip() for p in admin_chat_ids_str.replace(";", ",").split(",") if p.strip()]
        if admin_chat_ids_str
        else []
    )

    alerts_val = tenant_store.get_setting("maxbot_alerts_enabled", "")
    if alerts_val:
        alerts_enabled = alerts_val != "0"
    else:
        alerts_enabled = is_max_disconnect_alerts_enabled(b_type)

    bind_token = create_max_notify_bind_token(b_type, ttl_seconds=900)
    return {
        "business_type": b_type,
        "configured": bool(effective_token and "your_maxbot" not in effective_token),
        "token_masked": _mask_maxbot_token(effective_token),
        "source": source,
        "bot_name": get_maxbot_bot_name(b_type),
        "webhook_url": f"{APP_PUBLIC_URL}/api/maxbot/{b_type}/webhook",
        "admin_chat_ids": admin_chat_ids,
        "admin_chat_ids_str": admin_chat_ids_str,
        "alerts_enabled": alerts_enabled,
        "notify_bot_name": get_max_notify_bot_name(),
        "bind_token": bind_token,
        "bind_command": f"/start {bind_token}",
    }


async def register_maxbot_webhook_for_tenant(business_type: str, custom_token: Optional[str] = None) -> dict:
    """Регистрирует /api/maxbot/{business_type}/webhook в MAX Platform API с очисткой устаревших подписок."""
    import urllib.parse
    import httpx

    b_type = resolve_business_type(business_type=business_type)
    token = (custom_token or get_maxbot_token(b_type) or "").strip()
    if not token or "your_maxbot" in token:
        raise HTTPException(status_code=400, detail=f"Токен MAX-бота для '{b_type}' не настроен.")

    webhook_url = f"{APP_PUBLIC_URL}/api/maxbot/{b_type}/webhook"
    if is_test_environment():
        return {
            "status": "success",
            "business_type": b_type,
            "webhook_url": webhook_url,
            "configured": True,
            "mock": True,
        }

    api_url = "https://platform-api.max.ru/subscriptions"
    headers = {
        "Authorization": token,
        "Content-Type": "application/json; charset=utf-8",
    }

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            # 1. Получаем текущие подписки и удаляем устаревшие
            try:
                get_res = await client.get(api_url, headers=headers)
                if get_res.status_code == 200:
                    subs = get_res.json().get("subscriptions", [])
                    for s in subs:
                        s_url = s.get("url")
                        if s_url != webhook_url:
                            del_url = f"{api_url}?url={urllib.parse.quote(s_url, safe='')}"
                            try:
                                await client.delete(del_url, headers=headers)
                                logger.info(f"[MaxBot] Удалена устаревшая подписка {s_url}")
                            except Exception as del_err:
                                logger.warning(f"[MaxBot] Не удалось удалить устаревшую подписку {s_url}: {del_err}")
            except Exception as e_clean:
                logger.warning(f"[MaxBot] Не удалось проверить старые подписки: {e_clean}")

            # 2. Создаем подписку на актуальный webhook_url
            payload = {
                "url": webhook_url,
                "update_types": ["message_created", "bot_started", "message_callback"],
            }
            maxbot_secret = os.getenv("MAXBOT_WEBHOOK_SECRET", "").strip()
            if maxbot_secret:
                payload["secret"] = maxbot_secret
            post_res = await client.post(api_url, json=payload, headers=headers)
            if post_res.status_code not in (200, 201):
                raise HTTPException(
                    status_code=400,
                    detail=f"Ошибка регистрации вебхука в MAX API ({post_res.status_code}): {post_res.text}",
                )
            resp_data = post_res.json()
            return {
                "status": "success",
                "business_type": b_type,
                "webhook_url": webhook_url,
                "maxbot_response": resp_data,
            }
    except HTTPException:
        raise
    except Exception as e:
        raise safe_internal_error(logger, "Ошибка вызова MAX API subscriptions", e)


async def register_max_notify_webhook():
    """Регистрирует /api/maxbot/notify/webhook для общего бота оповещений с поддержкой message_callback."""
    from core.config import get_max_notify_token, APP_PUBLIC_URL
    token = get_max_notify_token()
    if not token or "your_max" in token:
        return
    webhook_url = f"{APP_PUBLIC_URL.rstrip('/')}/api/maxbot/notify/webhook"
    api_url = "https://platform-api.max.ru/subscriptions"
    headers = {
        "Authorization": token,
        "Content-Type": "application/json; charset=utf-8",
    }
    payload = {
        "url": webhook_url,
        "update_types": ["message_created", "bot_started", "message_callback"],
    }
    maxbot_secret = os.getenv("MAXBOT_WEBHOOK_SECRET", "").strip()
    if maxbot_secret:
        payload["secret"] = maxbot_secret
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            # Удаляем все старые/неактуальные подписки (включая старые без secret),
            # чтобы MAX API гарантированно пересоздал подписку с актуальным secret и update_types.
            try:
                subs_res = await client.get(api_url, headers=headers)
                if subs_res.status_code == 200:
                    subs_list = subs_res.json().get("subscriptions", [])
                    for sub in subs_list:
                        s_url = sub.get("url")
                        if s_url:
                            try:
                                await client.delete(api_url, params={"url": s_url}, headers=headers)
                                logger.info(f"[MaxNotify] Удалена устаревшая подписка вебхука: {s_url}")
                            except Exception as del_err:
                                logger.warning(f"[MaxNotify] Не удалось удалить подписку {s_url}: {del_err}")
            except Exception as e_clean:
                logger.warning(f"[MaxNotify] Не удалось проверить старые подписки: {e_clean}")

            post_res = await client.post(api_url, json=payload, headers=headers)
            if post_res.status_code in (200, 201):
                logger.info(f"[MaxNotify] Зарегистрирован вебхук оповещений {webhook_url} с message_callback")
            else:
                logger.warning(
                    f"[MaxNotify] Ошибка регистрации вебхука {webhook_url}: {post_res.status_code} {post_res.text}"
                )
    except Exception as e:
        logger.warning(f"[MaxNotify] Ошибка регистрации вебхука оповещений: {e}")


@router.get("/maxbot/tenant-config")
async def get_tenant_maxbot_config(
    business_type: Optional[str] = None,
    current_user: dict = Depends(verify_crm_auth),
):
    """Возвращает статус и настройки официального MAX-бота строго текущего тенанта."""
    b_type = enforce_user_business_type(current_user, business_type)
    return _build_tenant_maxbot_status(b_type)


@router.post("/maxbot/tenant-config")
async def save_tenant_maxbot_config(
    req: TenantMaxBotConfigRequest,
    current_user: dict = Depends(verify_crm_auth),
):
    """Сохраняет токен, имя, chat_id и статус алертов MAX-бота в изолированную БД тенанта и регистрирует вебхук."""
    b_type = enforce_user_business_type(current_user, req.business_type)
    tenant_store = get_store(b_type)
    if req.bot_token is not None:
        tenant_store.set_setting("maxbot_token", req.bot_token.strip())
    if req.bot_name is not None:
        tenant_store.set_setting("maxbot_bot_name", req.bot_name.strip())
    if req.admin_chat_ids is not None:
        tenant_store.set_setting("max_admin_chat_ids", req.admin_chat_ids.strip())
    if req.alerts_enabled is not None:
        tenant_store.set_setting("maxbot_alerts_enabled", "1" if req.alerts_enabled else "0")
        try:
            from services.max_personal_service import set_max_disconnect_alerts_enabled
            set_max_disconnect_alerts_enabled(bool(req.alerts_enabled), business_type=b_type)
        except Exception as e:
            logger.warning(f"[MaxBot] Ошибка обновления max_disconnect_alerts_enabled: {e}")

    webhook_reg_result = None
    effective_token = get_maxbot_token(b_type)
    if effective_token and "your_maxbot" not in effective_token:
        try:
            webhook_reg_result = await register_maxbot_webhook_for_tenant(b_type, custom_token=effective_token)
        except Exception as e:
            logger.warning(f"[MaxBot] Не удалось автоматически зарегистрировать вебхук при сохранении настроек: {e}")
            webhook_reg_result = {"status": "warning", "error": str(e)}

    status_data = _build_tenant_maxbot_status(b_type)
    status_data["status"] = "success"
    if webhook_reg_result:
        status_data["webhook_registration"] = webhook_reg_result
    return status_data


@router.post("/maxbot/tenant-toggle-alerts")
async def toggle_tenant_maxbot_alerts(
    business_type: Optional[str] = None,
    current_user: dict = Depends(verify_crm_auth),
):
    """Переключает статус оповещений о том, что MAX-бот не настроен или отключен."""
    b_type = enforce_user_business_type(current_user, business_type)
    tenant_store = get_store(b_type)
    from services.max_personal_service import is_max_disconnect_alerts_enabled, set_max_disconnect_alerts_enabled
    alerts_val = tenant_store.get_setting("maxbot_alerts_enabled", "")
    current_val = (alerts_val != "0") if alerts_val else is_max_disconnect_alerts_enabled(b_type)
    next_val = not current_val
    tenant_store.set_setting("maxbot_alerts_enabled", "1" if next_val else "0")
    set_max_disconnect_alerts_enabled(next_val, business_type=b_type)
    status_data = _build_tenant_maxbot_status(b_type)
    status_data["status"] = "success"
    status_data["alerts_enabled"] = next_val
    return status_data


@router.post("/maxbot/tenant-test")
async def send_tenant_maxbot_test(
    business_type: Optional[str] = None,
    current_user: dict = Depends(verify_crm_auth),
):
    """Отправляет тестовое уведомление в MAX мастеру/администратору текущего кабинета."""
    b_type = enforce_user_business_type(current_user, business_type)
    from services.maxbot_service import notify_admins_max
    from core.config import get_max_notify_bot_name
    test_msg = (
        f"✅ <b>Тест оповещений MAX ({b_type})</b>\n\n"
        f"Этот сигнал отправлен из личного кабинета <code>{b_type}</code>.\n"
        f"🔔 Оповещения о заказах, бронированиях и паузах ИИ будут приходить сюда."
    )
    sent = notify_admins_max(text=test_msg, business_type=b_type)
    if not sent:
        notify_bot = get_max_notify_bot_name()
        raise HTTPException(
            status_code=400,
            detail=(
                f"Получатели в MAX не найдены. Отправьте одноразовую команду '/start bind_...' "
                f"из панели CRM боту @{notify_bot} в MAX или укажите ваш ID в настройках."
            ),
        )
    return {
        "status": "success",
        "business_type": b_type,
        "sent_to": [str(c) for c in sent],
        "message": f"Тестовое сообщение успешно отправлено в MAX (получатели: {', '.join(str(c) for c in sent)})",
    }


@router.post("/maxbot/tenant-bind-token")
async def create_tenant_maxbot_bind_token(
    business_type: Optional[str] = None,
    current_user: dict = Depends(verify_crm_auth),
):
    """Генерирует одноразовый подписанный токен привязки для бота оповещений MAX."""
    b_type = enforce_user_business_type(current_user, business_type)
    bind_token = create_max_notify_bind_token(b_type, ttl_seconds=900)
    return {
        "status": "success",
        "business_type": b_type,
        "bind_token": bind_token,
        "bind_command": f"/start {bind_token}",
        "expires_in_seconds": 900,
    }


@router.post("/maxbot/tenant-set-webhook")
async def set_tenant_maxbot_webhook(
    business_type: Optional[str] = None,
    current_user: dict = Depends(verify_crm_auth),
):
    """Регистрирует webhook /api/maxbot/{business_type}/webhook строго на боте текущего тенанта."""
    b_type = enforce_user_business_type(current_user, business_type)
    return await register_maxbot_webhook_for_tenant(b_type)

