# -*- coding: utf-8 -*-
"""
services/channel_pause_service.py — Единый сервис управления паузой ИИ
и уведомлениями администраторов для всех каналов (WhatsApp, Telegram, MaxBot, MAX Personal).
"""

import asyncio
import logging
import time
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from core.db.store import get_store
from core.tenant import resolve_business_type
from services.telegram_service import notify_admins_telegram

logger = logging.getLogger("ai_admin.channel_pause")

DEFAULT_PAUSE_NOTIFY_COOLDOWN_SEC = 60.0


def _collect_matching_sessions(
    tenant_store: Any,
    session_id: str,
    target_id: Optional[str] = None,
) -> List[str]:
    matching: List[str] = []
    if target_id:
        try:
            from services.reactivation_service import find_matching_sessions
            matching = list(find_matching_sessions(str(target_id), target_store=tenant_store) or [])
        except Exception as exc:
            logger.debug(f"[ChannelPause] find_matching_sessions fallback for {target_id}: {exc}")
    if session_id not in matching:
        matching.append(session_id)
    return matching


def notify_pause_admin(
    business_type: str,
    tenant_store: Any,
    session_id: str,
    session_state: Dict[str, Any],
    notify_text: str,
    callback_data: str,
    now_ts: Optional[float] = None,
    cooldown_seconds: float = DEFAULT_PAUSE_NOTIFY_COOLDOWN_SEC,
    notify_fn: Optional[Callable[..., Any]] = None,
) -> bool:
    """Отправляет уведомление о паузе ИИ в Telegram/MAX с антиспам-кулдауном."""
    ts = now_ts if now_ts is not None else time.time()
    last_notify_time = float(session_state.get("last_paused_notify_time", 0.0) or 0.0)
    if ts - last_notify_time <= cooldown_seconds:
        return False

    reply_markup = {
        "inline_keyboard": [[{"text": "▶️ Включить ИИ обратно", "callback_data": callback_data}]]
    }
    sender = notify_fn or notify_admins_telegram
    try:
        sent = sender(
            text=notify_text,
            business_type=business_type,
            reply_markup=reply_markup,
        )
        if sent:
            session_state["last_paused_notify_time"] = ts
            tenant_store.save_session_state(session_id, session_state)
        return bool(sent)
    except Exception as tg_err:
        logger.error(f"[ChannelPause] Ошибка уведомления о паузе ({business_type}): {tg_err}")
        return False


def pause_session_and_notify(
    business_type: str,
    session_id: str,
    notify_text: Optional[str] = None,
    callback_data: Optional[str] = None,
    target_id: Optional[str] = None,
    extra_state: Optional[Dict[str, Any]] = None,
    cooldown_seconds: float = DEFAULT_PAUSE_NOTIFY_COOLDOWN_SEC,
    notify: bool = True,
    notify_fn: Optional[Callable[..., Any]] = None,
) -> Tuple[Dict[str, Any], bool]:
    """Переводит сессию (и связанные с ней) на паузу ИИ и при необходимости шлёт уведомление."""
    b_type = resolve_business_type(business_type=business_type)
    tenant_store = get_store(b_type)
    now_ts = time.time()

    matching = _collect_matching_sessions(tenant_store, session_id, target_id=target_id)
    for sid in matching:
        state = tenant_store.get_session_state(sid) or {}
        state["ai_paused"] = True
        state["session_active"] = True
        state["last_operator_message_time"] = now_ts
        if extra_state:
            state.update(extra_state)
        tenant_store.save_session_state(sid, state)

    primary_state = tenant_store.get_session_state(session_id) or {}
    notified = False
    if notify and notify_text and callback_data:
        notified = notify_pause_admin(
            business_type=b_type,
            tenant_store=tenant_store,
            session_id=session_id,
            session_state=primary_state,
            notify_text=notify_text,
            callback_data=callback_data,
            now_ts=now_ts,
            cooldown_seconds=cooldown_seconds,
            notify_fn=notify_fn,
        )
    return primary_state, notified


def unpause_session_and_notify(
    business_type: str,
    session_id: str,
    target_id: Optional[str] = None,
    notify_text: Optional[str] = None,
    notify_fn: Optional[Callable[..., Any]] = None,
) -> Dict[str, Any]:
    """Снимает паузу ИИ с сессии (и связанных с ней) и при необходимости уведомляет админа."""
    b_type = resolve_business_type(business_type=business_type)
    tenant_store = get_store(b_type)

    matching = _collect_matching_sessions(tenant_store, session_id, target_id=target_id)
    for sid in matching:
        state = tenant_store.get_session_state(sid) or {}
        state["ai_paused"] = False
        state["last_paused_notify_time"] = 0.0
        tenant_store.save_session_state(sid, state)

    primary_state = tenant_store.get_session_state(session_id) or {}
    if notify_text:
        sender = notify_fn or notify_admins_telegram
        try:
            sender(text=notify_text, business_type=b_type)
        except Exception as tg_err:
            logger.error(f"[ChannelPause] Ошибка уведомления о возобновлении ({b_type}): {tg_err}")

    return primary_state


def parse_unpause_callback(callback_data: str, business_type: str = "gladkaya") -> Optional[Tuple[str, str, str, str]]:
    """
    Разбирает callback_data кнопки снятия паузы.
    Возвращает (channel_key, channel_label, target_id, session_id) или None.
    """
    b_type = resolve_business_type(business_type=business_type)
    data = (callback_data or "").strip()

    if data.startswith("unpause_wa_") or data.startswith("unpause_wh_"):
        wa_chat_id = data.replace("unpause_wa_", "").replace("unpause_wh_", "")
        return ("whatsapp", "WhatsApp", wa_chat_id, f"whatsapp_{wa_chat_id}")
    if data.startswith("unpause_maxp_"):
        max_chat_id = data.replace("unpause_maxp_", "")
        return ("max_personal", "MAX (личный)", max_chat_id, f"max_personal_{max_chat_id}")
    if data.startswith("unpause_max_") or data.startswith("unpause_ma_"):
        max_chat_id = data.replace("unpause_max_", "").replace("unpause_ma_", "")
        return ("maxbot", "MAX Bot", max_chat_id, f"maxbot_{max_chat_id}")
    if data.startswith("unpause_tg_") or data.startswith("unpause_te_"):
        tg_chat_id = data.replace("unpause_tg_", "").replace("unpause_te_", "")
        return ("telegram", "Telegram", tg_chat_id, f"tg_{b_type}_{tg_chat_id}")
    return None


_unpause_in_flight: Set[str] = set()
_unpause_last_ts: Dict[str, float] = {}
_unpause_lock: Optional[asyncio.Lock] = None


def _get_unpause_lock() -> asyncio.Lock:
    global _unpause_lock
    if _unpause_lock is None:
        _unpause_lock = asyncio.Lock()
    return _unpause_lock


async def dispatch_channel_unpause(
    callback_data: str,
    business_type: str = "gladkaya",
) -> Tuple[bool, str]:
    """
    Единая точка снятия паузы и запуска автоответа по callback_data (для Telegram и MAX ботов).
    Защищена идемпотентным локом от параллельного дублирования (race condition).
    """
    b_type = resolve_business_type(business_type=business_type)
    parsed = parse_unpause_callback(callback_data, business_type=b_type)
    if not parsed:
        return False, "Неизвестный канал"

    channel_key, channel_label, target_id, session_id = parsed
    dedup_sid = f"{b_type}:{session_id}"
    now_ts = time.time()
    lock = _get_unpause_lock()

    async with lock:
        if dedup_sid in _unpause_in_flight:
            logger.info(f"[ChannelPause] Снятие паузы для {dedup_sid} уже выполняется, пропускаем дубликат.")
            return True, channel_label
        last_ts = _unpause_last_ts.get(dedup_sid, 0.0)
        if now_ts - last_ts < 5.0:
            logger.info(f"[ChannelPause] Снятие паузы для {dedup_sid} уже выполнено {now_ts - last_ts:.2f}с назад, пропускаем дубликат.")
            return True, channel_label
        _unpause_in_flight.add(dedup_sid)
        _unpause_last_ts[dedup_sid] = now_ts

    try:
        session_state = unpause_session_and_notify(
            business_type=b_type,
            session_id=session_id,
            target_id=target_id,
        )
        client_name = session_state.get("client_name") or session_state.get("name")

        if channel_key == "whatsapp":
            if not client_name or client_name == "Клиент":
                tenant_store = get_store(b_type)
                clean_phone = target_id.split("@")[0]
                client_info = tenant_store.get_client_by_phone(clean_phone)
                if client_info and client_info.get("name"):
                    client_name = client_info.get("name")
            from api.whatsapp import trigger_whatsapp_reply
            await trigger_whatsapp_reply(target_id, client_name or "Клиент", business_type=b_type)
        elif channel_key == "max_personal":
            from api.max_personal import trigger_max_personal_reply
            await trigger_max_personal_reply(target_id, sender_name=client_name or "Клиент", business_type=b_type)
        elif channel_key == "maxbot":
            from api.maxbot import trigger_maxbot_reply
            await trigger_maxbot_reply(target_id, b_type)
        elif channel_key == "telegram":
            from api.telegram import trigger_telegram_reply
            await trigger_telegram_reply(target_id, b_type)

        return True, channel_label
    finally:
        async with lock:
            _unpause_in_flight.discard(dedup_sid)
