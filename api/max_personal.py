# -*- coding: utf-8 -*-
"""
api/max_personal.py — Вебхук и CRM API для канала личного мессенджера MAX (через PyMax bridge).

Обеспечивает:
- Прием входящих/исходящих событий и статусов сессии от max_bridge
- Изолированное хранение сессий в БД конкретного тенанта (test.db)
- Перевод на паузу при ручном ответе с телефона и уведомления СТРОГО в отдельного Telegram-бота тенанта
- Снятие паузы через inline-кнопку Telegram (`unpause_maxp_<id>`)
- CRM-эндпоинты авторизации (QR и SMS + 2FA) и управления мостом
"""

import asyncio
import collections
import logging
import os
import threading
import time
import uuid
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from agent_manager import agent_manager
from api.dependencies import verify_crm_auth, verify_bridge_token, verify_max_qr_access
from core.config import APP_PUBLIC_URL
from core.db.store import get_store
from core.phone_utils import format_display_phone, is_valid_phone, normalize_phone
from core.security import create_max_qr_token
from core.tenant import enforce_user_business_type, resolve_business_type, get_all_tenants, get_tenant_config
from core.utils import (
    extract_last_operator_message,
    extract_unanswered_user_messages,
    is_automated_system_or_reminder_msg,
    is_human_handover_requested,
    is_stale_simple_greeting,
)
from metrics import observe, propagate_attributes, annotate_current_span
from services.dialog_engine import process_dialog_turn
from services.max_personal_service import (
    async_get_max_bridge_status,
    async_request_max_sms_code,
    async_reset_max_bridge_session,
    async_restart_max_bridge,
    async_send_max_personal_message,
    async_start_max_qr_auth,
    async_submit_max_sms_code,
    handle_max_session_status_change,
    is_max_disconnect_alerts_enabled,
    is_recent_max_bot_message,
    set_max_disconnect_alerts_enabled,
)
from services.order_service import resolve_real_phone
from services.telegram_service import notify_admins_telegram

logger = logging.getLogger("ai_admin")
router = APIRouter(dependencies=[Depends(verify_crm_auth)])
webhook_router = APIRouter(dependencies=[Depends(verify_bridge_token)])
public_router = APIRouter()

_processing_messages = set()
_processed_messages_deque = collections.deque(maxlen=1000)
_processed_messages_set = set()
_messages_lock = threading.Lock()


def _mark_processed(msg_id: str) -> None:
    if not msg_id:
        return
    with _messages_lock:
        _processing_messages.discard(msg_id)
        if len(_processed_messages_deque) == _processed_messages_deque.maxlen:
            oldest = _processed_messages_deque.popleft()
            _processed_messages_set.discard(oldest)
        _processed_messages_deque.append(msg_id)
        _processed_messages_set.add(msg_id)


def is_max_service_or_security_message(raw_chat_id: str, text: str = "", sender_name: str = "") -> bool:
    """
    Определяет системные сервисные чаты, ботов поддержки и уведомления безопасности MAX
    (например, чат безопасности 609960315 / 14158716, Поддержка MAX для бизнеса 888611697, 'Новый вход', 'Sign-in detected'),
    на которые бот категорически не должен отвечать, чтобы избежать бесконечного пинг-понга и сбоев.
    """
    cid = str(raw_chat_id or "").strip()
    if cid in ("609960315", "14158716", "888611697"):
        return True
    s_name = (sender_name or "").strip().lower()
    if any(k in s_name for k in ("безопасность", "security", "поддержка max", "max support", "поддержка макс")):
        return True
    lower = (text or "").lower()
    security_patterns = (
        "новый вход",
        "new sign-in detected",
        "обнаружили вход в профиль",
        "sign-in detected using your phone number",
        "настройки → устройства",
        "settings → devices",
        "выйти на всех устройствах",
        "sign out on all devices",
        "вы написали в поддержку max",
        "поддержка max для бизнеса",
        "поддержка макс для бизнеса",
        "переключаю на агента поддержки",
    )
    return any(p in lower for p in security_patterns)


def is_max_group_or_channel_chat(raw_chat_id: str, update: dict = None) -> bool:
    """
    Отсекает групповые чаты, каналы и «Избранное» в личном MAX:
    в PyMax диалоги 1-на-1 имеют положительный chat_id, а группы/каналы — отрицательный (или тип != dialog).
    """
    cid = str(raw_chat_id or "").strip()
    if cid:
        try:
            if int(cid) <= 0:
                return True
        except ValueError:
            pass

    upd = update or {}
    sender_data = upd.get("senderData", {}) or {}
    if upd.get("isGroup") is True or sender_data.get("isGroup") is True:
        return True
    chat_type = str(upd.get("chatType") or sender_data.get("chatType") or "").strip().lower()
    if chat_type and chat_type not in ("dialog", "private", "direct"):
        return True
    return False


def _is_reactivation_only_blocked(tenant_store, session_state: dict) -> bool:
    """Возвращает True, если включён режим 'только реактивация' и клиент не из рассылки."""
    mode_raw = str(tenant_store.get_setting("reactivation_only_mode", "0") or "").strip().lower()
    if mode_raw not in ("1", "true", "yes", "on"):
        return False
    return not bool(
        session_state.get("is_reactivation_target")
        or session_state.get("last_campaign_send")
        or session_state.get("reactivation_message")
    )


def _resolve_max_session_id(tenant_store, raw_chat_id: str, real_phone: str) -> tuple[str, str]:
    """
    Возвращает канонический session_id ('max_personal_<phone>' если телефон известен, иначе 'max_personal_<chat_id>')
    и фактический chat_id для ответа в max_bridge.
    """
    if real_phone and is_valid_phone(real_phone):
        norm = normalize_phone(real_phone)
        if norm:
            return f"max_personal_{norm}", str(raw_chat_id or norm)

    if raw_chat_id:
        from services.reactivation_service import find_matching_sessions
        matches = find_matching_sessions(str(raw_chat_id), target_store=tenant_store)
        for sid in matches:
            if sid.startswith("max_personal_"):
                return sid, str(raw_chat_id)
    return f"max_personal_{raw_chat_id}", str(raw_chat_id)


@observe(name="max-personal-webhook")
async def max_personal_webhook_inner(
    update: dict,
    business_type: str = "test",
):
    b_type = resolve_business_type(business_type=business_type or "test")
    tenant_store = get_store(b_type)

    sender_data = update.get("senderData", {}) or {}
    raw_chat_id = str(sender_data.get("chatId") or update.get("chatId") or "").strip()
    sender_phone_raw = str(sender_data.get("senderPhoneNumber") or "").strip()
    sender_name = (
        sender_data.get("senderName")
        or sender_data.get("senderContactName")
        or "Клиент"
    )

    msg_data = update.get("messageData", {}) or {}
    text = (msg_data.get("textMessageData", {}) or {}).get("textMessage", "")
    text = (text or update.get("text") or "").strip()

    if not raw_chat_id or not text:
        return {"status": "ignored", "reason": "empty_chat_or_text"}

    if is_max_service_or_security_message(raw_chat_id, text, sender_name):
        logger.info(f"[MAX Personal] Игнорируем сервисное уведомление безопасности MAX от {raw_chat_id} ({b_type}).")
        return {"status": "ignored", "reason": "security_notification"}

    if is_max_group_or_channel_chat(raw_chat_id, update):
        logger.info(f"[MAX Personal] Игнорируем сообщение из группового чата/канала MAX {raw_chat_id} ({b_type}).")
        return {"status": "ignored", "reason": "group_or_channel_chat"}

    real_phone = resolve_real_phone(
        sender_phone=sender_phone_raw,
        chat_id=raw_chat_id,
        client_name=sender_name,
        store=tenant_store,
    )
    if not real_phone and sender_phone_raw:
        norm_p = normalize_phone(sender_phone_raw)
        if norm_p and is_valid_phone(norm_p):
            real_phone = norm_p

    session_id, send_target = _resolve_max_session_id(tenant_store, raw_chat_id, real_phone or "")
    trace_id = uuid.uuid4().hex

    try:
        with propagate_attributes(session_id=session_id, metadata={"business_type": b_type}):
            session_state = tenant_store.get_session_state(session_id) or {}
            if _is_reactivation_only_blocked(tenant_store, session_state):
                logger.info(
                    f"[MAX Personal] Сессия {session_id} ({b_type}) не из рассылки реактивации "
                    "(reactivation_only_mode=1). Игнорируем."
                )
                return {"status": "ignored", "reason": "reactivation_only_mode"}
            if raw_chat_id:
                session_state["max_chat_id"] = raw_chat_id
                session_state["chat_id"] = raw_chat_id
            if real_phone and is_valid_phone(real_phone):
                session_state["real_phone"] = real_phone
                session_state["phone"] = real_phone
                session_state["client_phone"] = real_phone
            if sender_name and sender_name.strip().lower() not in ("оператор", "администратор", "клиент"):
                session_state["client_name"] = sender_name
            session_state["last_user_message_time"] = time.time()
            tenant_store.save_session_state(session_id, session_state)

            if text.lower() == "/start":
                tenant_store.clear_session(session_id)
                st = tenant_store.get_session_state(session_id) or {}
                st["ai_paused"] = False
                st["session_active"] = True
                if raw_chat_id:
                    st["max_chat_id"] = raw_chat_id
                    st["chat_id"] = raw_chat_id
                if real_phone:
                    st["real_phone"] = real_phone
                    st["phone"] = real_phone
                    st["client_phone"] = real_phone
                tenant_store.save_session_state(session_id, st)
                agent = agent_manager.get_agent(b_type)
                from core.utils import safe_format_welcome
                welcome_text = safe_format_welcome(agent.welcome_message, sender_name)
                await async_send_max_personal_message(
                    send_target,
                    welcome_text,
                    phone=real_phone or "",
                    business_type=b_type,
                )
                return {"status": "ok"}

            is_unpause_trigger = bool(update.get("is_unpause_trigger", False))
            dialog_res = await process_dialog_turn(
                session_id=session_id,
                user_message=text,
                business_type=b_type,
                channel="max_personal",
                chat_id=raw_chat_id,
                sender_phone=real_phone or sender_phone_raw,
                client_name=sender_name,
                is_unpause_trigger=is_unpause_trigger,
                trace_id=trace_id,
            )

            # Phoenix: показываем реальный диалог (вопрос клиента ➔ ответ ИИ)
            # прямо на корневом спане вебхука, а не пустую строку kind=unknown.
            annotate_current_span(
                input_value=text,
                output_value=dialog_res.reply_text,
                session_id=session_id,
            )

            latest_state = tenant_store.get_session_state(session_id) or {}
            if latest_state.get("ai_paused") and not is_unpause_trigger and not dialog_res.is_handover and dialog_res.status not in ("opted_out", "paused_ack"):
                logger.info(f"[MAX Personal] Сессия {session_id} ({b_type}) на паузе. Автоответ отменен.")
                return {"status": "ignored", "reason": "ai_paused"}

            latest_state["last_ai_response_time"] = time.time()
            tenant_store.save_session_state(session_id, latest_state)

            if dialog_res.reply_text and dialog_res.status not in ("ignored", "paused"):
                target_chat = latest_state.get("max_chat_id") or send_target
                await async_send_max_personal_message(
                    target_chat,
                    dialog_res.reply_text,
                    phone=real_phone or "",
                    business_type=b_type,
                )

                try:
                    from opentelemetry import trace as otel_trace

                    root_span = otel_trace.get_current_span()
                    span_ctx = root_span.get_span_context() if root_span else None
                    if span_ctx and span_ctx.is_valid and root_span.is_recording():
                        span_id_hex = format(span_ctx.span_id, "016x")
                        dialog_history = tenant_store.get_session_messages(session_id) or []
                        from services.eval_service import run_online_evals_sync

                        asyncio.create_task(
                            asyncio.to_thread(
                                run_online_evals_sync,
                                span_id=span_id_hex,
                                query=text,
                                response=dialog_res.reply_text,
                                context=None,
                                dialog_history=dialog_history,
                            )
                        )
                except Exception as eval_err:
                    logger.debug(f"[MAX Personal] Online eval scheduling skipped: {eval_err}")

            return {"status": "ok"}
    except Exception as e:
        logger.error(f"[MAX Personal] Error processing incoming message for {raw_chat_id} ({b_type}): {e}")
        return {"status": "error", "error": str(e)}


async def _process_max_outgoing(update: dict, business_type: str) -> None:
    b_type = resolve_business_type(business_type=business_type or "test")
    tenant_store = get_store(b_type)

    sender_data = update.get("senderData", {}) or {}
    raw_chat_id = str(sender_data.get("chatId") or update.get("chatId") or "").strip()
    sender_phone_raw = str(sender_data.get("senderPhoneNumber") or "").strip()
    if not raw_chat_id or is_max_group_or_channel_chat(raw_chat_id, update):
        return

    real_phone = resolve_real_phone(sender_phone=sender_phone_raw, chat_id=raw_chat_id, store=tenant_store)
    if not real_phone and sender_phone_raw:
        real_phone = normalize_phone(sender_phone_raw)

    session_id, _ = _resolve_max_session_id(tenant_store, raw_chat_id, real_phone or "")
    session_state = tenant_store.get_session_state(session_id) or {}
    if _is_reactivation_only_blocked(tenant_store, session_state):
        logger.debug(
            f"[MAX Personal] Исходящее в {session_id} ({b_type}) проигнорировано "
            "(reactivation_only_mode=1, клиент не из рассылки)."
        )
        return
    now_ts = time.time()
    last_notify_time = float(session_state.get("last_paused_notify_time", 0.0) or 0.0)

    session_state["ai_paused"] = True
    session_state["session_active"] = True
    session_state["last_operator_message_time"] = now_ts
    session_state["max_chat_id"] = raw_chat_id
    session_state["chat_id"] = raw_chat_id
    if real_phone and is_valid_phone(real_phone):
        session_state["real_phone"] = real_phone
        session_state["phone"] = real_phone
        session_state["client_phone"] = real_phone
    tenant_store.save_session_state(session_id, session_state)

    msg_data = update.get("messageData", {}) or {}
    out_text = ((msg_data.get("textMessageData") or {}).get("textMessage") or "").strip()
    if out_text:
        try:
            msgs = tenant_store.get_session_messages(session_id)
            if not (msgs and msgs[-1].get("role") == "assistant" and msgs[-1].get("text") == out_text):
                msgs.append({"role": "assistant", "text": out_text})
                tenant_store.save_session_messages(session_id, msgs)
        except Exception as e:
            logger.error(f"[MAX Personal] Error saving outgoing history ({b_type}): {e}")

    client_name = session_state.get("client_name") or session_state.get("name") or "Клиент"
    disp_phone = format_display_phone(real_phone, raw_chat_id)
    cb_target = real_phone or raw_chat_id
    notify_text = (
        f"⚠️ <b>ИИ отключен для клиента в личном MAX! [{b_type}]</b>\n\n"
        f"👤 <b>Клиент:</b> {client_name}\n"
        f"📞 <b>Контакты:</b> {disp_phone}\n\n"
        f"ℹ️ <i>Мастер ответил вручную с телефона. ИИ на паузе.</i>"
    )
    from services.channel_pause_service import notify_pause_admin
    notify_pause_admin(
        business_type=b_type,
        tenant_store=tenant_store,
        session_id=session_id,
        session_state=session_state,
        notify_text=notify_text,
        callback_data=f"unpause_maxp_{cb_target}",
        now_ts=now_ts,
        notify_fn=notify_admins_telegram,
    )


async def _process_max_incoming_bg(update: dict, business_type: str) -> None:
    b_type = resolve_business_type(business_type=business_type or "test")
    id_message = str(update.get("idMessage") or "").strip()
    dedup_key = f"{b_type}:{id_message}" if id_message else ""
    try:
        await max_personal_webhook_inner(update, business_type=b_type)
    finally:
        _mark_processed(dedup_key)


async def trigger_max_personal_reply(
    chat_id: str,
    sender_name: str = None,
    business_type: str = "test",
    background_tasks: BackgroundTasks = None,
):
    """Генерирует и отправляет автоответ ИИ в личный MAX после снятия паузы из Telegram/ЛК."""
    b_type = resolve_business_type(business_type=business_type or "test")
    tenant_store = get_store(b_type)

    from services.reactivation_service import find_matching_sessions, find_target_session
    all_sessions = tenant_store.get_all_sessions()
    states_cache = tenant_store.get_all_session_states()
    target_sid = find_target_session(
        str(chat_id),
        all_sessions=all_sessions,
        target_store=tenant_store,
        states_cache=states_cache,
        prefer_channel="max_personal",
    )
    if not target_sid:
        target_sid = f"max_personal_{chat_id}"

    session_messages = tenant_store.get_session_messages(target_sid)
    session_state = tenant_store.get_session_state(target_sid) or {}
    real_chat_id = str(session_state.get("max_chat_id") or session_state.get("chat_id") or chat_id)
    real_phone = str(session_state.get("real_phone") or session_state.get("phone") or "")
    client_name = sender_name or session_state.get("client_name") or "Клиент"

    if not session_messages:
        react_msg = session_state.get("reactivation_message")
        if react_msg:
            await async_send_max_personal_message(real_chat_id, react_msg, phone=real_phone, business_type=b_type)
            session_messages.append({"role": "assistant", "text": react_msg})
            tenant_store.save_session_messages(target_sid, session_messages)
            session_state["reactivation_message"] = ""
            session_state["session_active"] = True
            tenant_store.save_session_state(target_sid, session_state)
            last_msg_text = "<system_feedback>ИИ активирован для клиента в MAX. Вежливо поприветствуйте и предложите помощь.</system_feedback>"
        else:
            last_msg_text = f"<system_feedback>Оператор передал управление ИИ-ассистенту в MAX для клиента {client_name}. Вежливо поприветствуйте клиента и спросите, чем помочь.</system_feedback>"
    else:
        unanswered, cleaned = extract_unanswered_user_messages(session_messages)
        if unanswered:
            if is_human_handover_requested(unanswered):
                logger.info(f"Сессия MAX Personal {target_sid}. Неотвеченное сообщение было запросом человека, автоответ не требуется.")
                return {"status": "ok", "action": "unpaused_idle"}
            msg_time = float(session_state.get("last_user_message_time") or 0.0)
            if is_stale_simple_greeting(unanswered, msg_time):
                logger.info(f"Сессия MAX Personal {target_sid}. Неотвеченное приветствие '{unanswered}' устарело, автоответ не требуется.")
                return {"status": "ok", "action": "unpaused_idle"}
            tenant_store.save_session_messages(target_sid, cleaned)
            last_msg_text = unanswered
        else:
            last_op = extract_last_operator_message(session_messages)
            if last_op:
                last_msg_text = (
                    f"<system_feedback>Мастер только что ответил клиенту {client_name}: \"{last_op}\". "
                    f"Управление передано вам. НЕ здоровайтесь заново и сразу предложите целевое действие (запись/уход).</system_feedback>"
                )
            else:
                logger.info(f"Сессия MAX Personal {target_sid}. Нет неотвеченных сообщений. Сессия возобновлена без лишней отправки сообщения.")
                return {"status": "ok", "action": "unpaused_idle"}

    mock_update = {
        "is_unpause_trigger": True,
        "typeWebhook": "incomingMessageReceived",
        "idMessage": f"MOCK_MAXP_UNPAUSE_{uuid.uuid4().hex}",
        "senderData": {
            "chatId": real_chat_id,
            "senderPhoneNumber": real_phone,
            "senderName": client_name,
        },
        "messageData": {
            "typeMessage": "textMessage",
            "textMessageData": {"textMessage": last_msg_text},
        },
    }
    await max_personal_webhook_inner(mock_update, business_type=b_type)


# ── HTTP ЭНДПОИНТЫ ВЕБХУКА И УПРАВЛЕНИЯ МОСТОМ ──────────────────────────────

@webhook_router.post("/max-personal/{business_type}/webhook")
async def max_personal_tenant_webhook(
    business_type: str,
    update: dict,
    background_tasks: BackgroundTasks = None,
):
    b_type = resolve_business_type(business_type=business_type or "test")
    type_webhook = update.get("typeWebhook")
    id_message = str(update.get("idMessage") or "").strip()

    if type_webhook in ("sessionStatusChanged", "bridgeStatus"):
        status = update.get("status", "")
        handle_max_session_status_change(status, update, business_type=b_type)
        return {"status": "ok", "session_status": status, "business_type": b_type}

    if type_webhook in ("outgoingMessageReceived", "outgoingAPIMessageReceived"):
        sender_data = update.get("senderData", {}) or {}
        raw_chat_id = str(sender_data.get("chatId") or update.get("chatId") or "").strip()
        msg_data = update.get("messageData", {}) or {}
        out_text = ((msg_data.get("textMessageData") or {}).get("textMessage") or "").strip()

        if is_recent_max_bot_message(raw_chat_id, out_text, id_message, business_type=b_type):
            return {"status": "ok", "reason": "bot_own_message"}

        if is_automated_system_or_reminder_msg({"role": "assistant", "text": out_text}):
            logger.info(f"[MAX Personal] Исходящее сообщение является автонапоминанием, не ставим на паузу: {out_text[:60]}")
            return {"status": "ok", "reason": "automated_reminder_own_message"}

        if background_tasks:
            background_tasks.add_task(_process_max_outgoing, update, b_type)
        else:
            asyncio.create_task(_process_max_outgoing(update, b_type))
        return {"status": "ok"}

    if type_webhook != "incomingMessageReceived":
        return {"status": "ignored", "reason": f"unsupported webhook type: {type_webhook}"}

    if id_message:
        dedup_key = f"{b_type}:{id_message}"
        with _messages_lock:
            if dedup_key in _processed_messages_set or dedup_key in _processing_messages:
                return {"status": "ok", "reason": "duplicate"}
            _processing_messages.add(dedup_key)

    if background_tasks:
        background_tasks.add_task(_process_max_incoming_bg, update, b_type)
    else:
        asyncio.create_task(_process_max_incoming_bg(update, b_type))
    return {"status": "ok", "business_type": b_type}


class MaxSmsRequestBody(BaseModel):
    phone: str
    business_type: Optional[str] = None


class MaxSmsSubmitBody(BaseModel):
    code: str = ""
    password: str = ""
    business_type: Optional[str] = None


class MaxTenantActionBody(BaseModel):
    business_type: Optional[str] = None


class MaxAlertsSettingsBody(BaseModel):
    business_type: Optional[str] = None
    alerts_enabled: Optional[bool] = None


@router.get("/max-personal/status")
async def get_max_personal_status_route(
    business_type: Optional[str] = None,
    current_user: dict = Depends(verify_crm_auth),
):
    b_type = enforce_user_business_type(current_user, business_type)
    return await async_get_max_bridge_status(business_type=b_type)


@router.get("/max-personal/qr-link")
async def get_max_personal_qr_link_route(
    business_type: Optional[str] = None,
    ttl_hours: int = Query(24, ge=1, le=168),
    current_user: dict = Depends(verify_crm_auth),
):
    """Генерирует подписанную временную ссылку и токен для безопасной привязки MAX по QR."""
    b_type = enforce_user_business_type(current_user, business_type)
    ttl_seconds = ttl_hours * 3600
    token = create_max_qr_token(b_type, ttl_seconds=ttl_seconds)
    rel_url = f"/max/qr?tenant={b_type}&token={token}"
    return {
        "status": "ok",
        "tenant": b_type,
        "token": token,
        "expires_in_seconds": ttl_seconds,
        "relative_url": rel_url,
        "url": f"{APP_PUBLIC_URL}{rel_url}",
    }


@router.post("/max-personal/auth/qr")
async def start_max_qr_auth_route(
    body: Optional[MaxTenantActionBody] = None,
    current_user: dict = Depends(verify_crm_auth),
):
    b_type = enforce_user_business_type(current_user, body.business_type if body else None)
    return await async_start_max_qr_auth(business_type=b_type)


@router.post("/max-personal/auth/request-code")
async def request_max_sms_code_route(
    body: MaxSmsRequestBody,
    current_user: dict = Depends(verify_crm_auth),
):
    b_type = enforce_user_business_type(current_user, body.business_type)
    return await async_request_max_sms_code(body.phone, business_type=b_type)


@router.post("/max-personal/auth/submit-code")
async def submit_max_sms_code_route(
    body: MaxSmsSubmitBody,
    current_user: dict = Depends(verify_crm_auth),
):
    b_type = enforce_user_business_type(current_user, body.business_type)
    return await async_submit_max_sms_code(body.code, body.password, business_type=b_type)


@router.post("/max-personal/reset-session")
async def reset_max_session_route(
    body: Optional[MaxTenantActionBody] = None,
    current_user: dict = Depends(verify_crm_auth),
):
    b_type = enforce_user_business_type(current_user, body.business_type if body else None)
    return await async_reset_max_bridge_session(business_type=b_type)


@router.post("/max-personal/restart-bridge")
async def restart_max_bridge_route(
    body: Optional[MaxTenantActionBody] = None,
    current_user: dict = Depends(verify_crm_auth),
):
    b_type = enforce_user_business_type(current_user, body.business_type if body else None)
    return await async_restart_max_bridge(business_type=b_type)


@router.get("/max-personal/alerts-settings")
async def get_max_alerts_settings_route(
    business_type: Optional[str] = None,
    current_user: dict = Depends(verify_crm_auth),
):
    b_type = enforce_user_business_type(current_user, business_type)
    return {
        "business_type": b_type,
        "alerts_enabled": is_max_disconnect_alerts_enabled(b_type),
    }


@router.post("/max-personal/alerts-settings")
async def update_max_alerts_settings_route(
    body: MaxAlertsSettingsBody,
    current_user: dict = Depends(verify_crm_auth),
):
    b_type = enforce_user_business_type(current_user, body.business_type)
    if body.alerts_enabled is None:
        next_val = not is_max_disconnect_alerts_enabled(b_type)
    else:
        next_val = bool(body.alerts_enabled)
    saved = set_max_disconnect_alerts_enabled(next_val, business_type=b_type)
    return {
        "status": "ok",
        "business_type": b_type,
        "alerts_enabled": saved,
    }


# ── ПУБЛИЧНЫЕ ЭНДПОИНТЫ И СТРАНИЦА QR-АВТОРИЗАЦИИ ───────────────────────────

@public_router.get("/max-personal/public-status")
async def get_max_personal_public_status(
    tenant: str = "test",
    qr_access: dict = Depends(verify_max_qr_access),
):
    t_clean = qr_access["tenant"]
    return await async_get_max_bridge_status(business_type=t_clean)


@public_router.post("/max-personal/public-qr")
async def start_max_personal_public_qr(
    tenant: str = "test",
    qr_access: dict = Depends(verify_max_qr_access),
):
    t_clean = qr_access["tenant"]
    return await async_start_max_qr_auth(business_type=t_clean)


class MaxPublicSubmit2FaBody(BaseModel):
    tenant: str = "test"
    password: str = ""
    token: Optional[str] = None


@public_router.post("/max-personal/public-submit-2fa")
async def submit_max_personal_public_2fa(
    body: MaxPublicSubmit2FaBody,
    qr_access: dict = Depends(verify_max_qr_access),
):
    t_clean = qr_access["tenant"]
    return await async_submit_max_sms_code(code="", password=body.password, business_type=t_clean)


@public_router.get("/max/qr", response_class=HTMLResponse)
@public_router.get("/max-personal/qr", response_class=HTMLResponse)
async def max_qr_page(
    tenant: str = "test",
    business_type: str = None,
    request: Request = None,
    qr_access: dict = Depends(verify_max_qr_access),
) -> HTMLResponse:
    """
    Веб-страница сканирования QR-кода личного мессенджера MAX
    с мгновенной генерацией и автоматическим обновлением в реальном времени.
    """
    t_clean = qr_access["tenant"]
    qr_token = qr_access.get("qr_token") or ""

    cfg = get_tenant_config(t_clean)
    display_name = cfg.get("display_name") or "Косметолог Александра"
    subtitle = cfg.get("subtitle") or "Личный кабинет косметолога"

    try:
        status_data = await async_get_max_bridge_status(business_type=t_clean)
    except Exception:
        status_data = {}

    current_status = (status_data.get("status") or "DISCONNECTED").upper()
    current_qr = status_data.get("qr") or ""
    is_authenticated = status_data.get("authenticated", False) or current_status in ("READY", "AUTHENTICATED")
    is_qr_ready = current_status == "QR_READY" and bool(current_qr)

    if is_authenticated:
        phone_val = status_data.get('phone')
        phone_str = f"+{phone_val}" if phone_val else "Сессия активна"
        status_text = f"Подключен ({phone_str})"
        qr_loading_style = "display: none;"
        qr_image_style = "display: none;"
        qr_image_src = ""
    elif is_qr_ready:
        status_text = "Ожидание сканирования QR-кода"
        qr_loading_style = "display: none;"
        qr_image_style = "display: block;"
        qr_image_src = current_qr
    else:
        status_text = "Генерация QR-кода web.max.ru..."
        qr_loading_style = "display: block;"
        qr_image_style = "display: none;"
        qr_image_src = ""
        try:
            asyncio.create_task(async_start_max_qr_auth(business_type=t_clean))
        except Exception:
            pass

    static_file_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "static", "max_qr.html")
    try:
        with open(static_file_path, "r", encoding="utf-8") as f:
            html = f.read()
    except Exception as e:
        logger.error(f"Не удалось прочитать {static_file_path}: {e}")
        return HTMLResponse(
            content=f"<h1>MAX Personal Bridge</h1><p>Ошибка загрузки шаблона: {e}</p>",
            status_code=500,
        )

    html = (
        html.replace("{{TENANT}}", t_clean)
        .replace("{{QR_TOKEN}}", qr_token)
        .replace("{{DISPLAY_NAME}}", display_name)
        .replace("{{SUBTITLE}}", subtitle)
        .replace("{{STATUS_TEXT}}", status_text)
        .replace("{{QR_LOADING_STYLE}}", qr_loading_style)
        .replace("{{QR_IMAGE_STYLE}}", qr_image_style)
        .replace("{{QR_IMAGE_SRC}}", qr_image_src)
    )

    return HTMLResponse(
        content=html,
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate, max-age=0",
            "Pragma": "no-cache",
            "Expires": "0",
        },
    )
