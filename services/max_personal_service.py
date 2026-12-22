# -*- coding: utf-8 -*-
"""
services/max_personal_service.py — Сервис взаимодействия с self-hosted мостом личного мессенджера MAX (PyMax).

Обеспечивает:
- Запросы к max_bridge (статус, QR-авторизация, SMS + 2FA, отправка сообщений, сброс, рестарт)
- Дедупликацию сообщений самого бота (чтобы автоответ не ставил ИИ на паузу)
- Строго изолированные Telegram-оповещения об отвале/восстановлении сессии и ошибках доставки
"""

import asyncio
import logging
import os
import re
import threading
import time
from typing import Any, Dict, Optional

import requests

from core.circuit_breaker import CircuitBreaker, CircuitState
from core.config import APP_PUBLIC_URL
from core.tenant import resolve_business_type

logger = logging.getLogger("ai_admin")

_recent_max_bot_messages: Dict[str, list] = {}
_recent_max_bot_lock = threading.Lock()

_tenant_max_bridge_status: Dict[str, Dict[str, Any]] = {}
_tenant_max_bridge_check_ts: Dict[str, float] = {}
_max_alerts_enabled_cache: Dict[str, bool] = {}

_tenant_max_session_states: Dict[str, Dict[str, Any]] = {}
_max_alert_lock = threading.Lock()
_COOLDOWN_ALERT_SECONDS = 3600.0

_max_bridge_breakers: Dict[str, CircuitBreaker] = {}
_max_bridge_breakers_lock = threading.Lock()

_max_send_next_ts: Dict[str, float] = {}
_max_send_rate_lock = threading.Lock()

_max_check_next_ts: Dict[str, float] = {}
_max_check_rate_lock = threading.Lock()


def _is_test_runtime() -> bool:
    return (os.getenv("TEST_MODE") == "1") or bool(os.getenv("PYTEST_CURRENT_TEST"))


def _get_max_bridge_breaker(business_type: str) -> CircuitBreaker:
    b_key = _canon_max_tenant(business_type)
    with _max_bridge_breakers_lock:
        breaker = _max_bridge_breakers.get(b_key)
        if breaker is None:
            breaker = CircuitBreaker(
                name=f"max_bridge_{b_key}",
                failure_threshold=3,
                recovery_timeout=30.0,
            )
            _max_bridge_breakers[b_key] = breaker
        return breaker


def _reserve_max_send_delay(business_type: str) -> float:
    """Резервирует следующий слот отправки для тенанта, предотвращая всплески запросов."""
    raw_interval = os.getenv("MAX_PERSONAL_MIN_SEND_INTERVAL_SEC")
    if raw_interval is not None and raw_interval.strip() != "":
        try:
            min_interval = max(0.0, float(raw_interval))
        except ValueError:
            min_interval = 0.0 if _is_test_runtime() else 5.0
    else:
        min_interval = 0.0 if _is_test_runtime() else 5.0

    if min_interval <= 0.0:
        return 0.0

    b_key = _canon_max_tenant(business_type)
    now = time.monotonic()
    with _max_send_rate_lock:
        next_allowed = _max_send_next_ts.get(b_key, 0.0)
        scheduled = max(now, next_allowed)
        _max_send_next_ts[b_key] = scheduled + min_interval
    return max(0.0, scheduled - now)


def _reserve_max_check_delay(business_type: str) -> float:
    """Резервирует слот проверки контакта в MAX (15-30 сек по умолчанию), чтобы не спамить резолв-запросами."""
    import random

    raw_interval = os.getenv("MAX_PERSONAL_MIN_CHECK_INTERVAL_SEC")
    if raw_interval is not None and raw_interval.strip() != "":
        try:
            min_interval = max(0.0, float(raw_interval))
        except ValueError:
            min_interval = 0.0 if _is_test_runtime() else random.uniform(15.0, 30.0)
    else:
        min_interval = 0.0 if _is_test_runtime() else random.uniform(15.0, 30.0)

    if min_interval <= 0.0:
        return 0.0

    b_key = _canon_max_tenant(business_type)
    now = time.monotonic()
    with _max_check_rate_lock:
        next_allowed = _max_check_next_ts.get(b_key, 0.0)
        scheduled = max(now, next_allowed)
        _max_check_next_ts[b_key] = scheduled + min_interval
    return max(0.0, scheduled - now)


def _is_bridge_transport_failure(status_code: int, body_text: str) -> bool:
    """Определяет сбой самого моста/соединения (503, 5xx без бизнес-ошибок пользователя)."""
    if _is_non_retryable_max_error(status_code, body_text):
        return False
    return status_code >= 500


def _canon_max_tenant(business_type: Optional[str]) -> str:
    return resolve_business_type(business_type=business_type or "test")


def get_max_bridge_url(business_type: str = "test") -> str:
    """Возвращает URL микросервиса max_bridge для указанного тенанта."""
    b_key = _canon_max_tenant(business_type)
    for key in (
        f"MAX_PERSONAL_BRIDGE_URL_{b_key.upper()}",
        "MAX_PERSONAL_BRIDGE_URL",
        "MAX_PERSONAL_BRIDGE_URL_TEST",
    ):
        val = (os.getenv(key) or "").strip()
        if val:
            return val.rstrip("/")
    if os.getenv("DOCKER_CONTAINER"):
        return "http://max-bridge-test:3005"
    return "http://localhost:3005"


def _normalize_text(text: str) -> str:
    if not text:
        return ""
    t = text.replace("\r\n", "\n").replace("\r", "\n")
    t = re.sub(r"[*_~`]", "", t)
    t = re.sub(r"\s+", " ", t).strip().lower()
    return t


def register_recent_max_bot_message(
    target_id: str,
    text: str,
    id_message: str = None,
    business_type: str = "test",
) -> None:
    """Регистрирует исходящее сообщение бота в личном MAX для защиты от ложной паузы ИИ (строго в рамках тенанта)."""
    now = time.time()
    clean = (text or "").strip()
    norm = _normalize_text(clean)
    b_key = _canon_max_tenant(business_type)
    key = f"{b_key}:{str(target_id or 'global')}"
    with _recent_max_bot_lock:
        lst = _recent_max_bot_messages.setdefault(key, [])
        lst.append({"text": clean, "norm": norm, "idMessage": id_message, "ts": now})
        _recent_max_bot_messages[key] = [m for m in lst if now - m["ts"] < 300.0]


def is_recent_max_bot_message(
    target_id: str,
    text: str = "",
    id_message: str = None,
    business_type: str = "test",
) -> bool:
    """Проверяет, было ли сообщение в MAX отправлено самим ботом данного тенанта в последние 5 минут."""
    now = time.time()
    clean = (text or "").strip()
    norm = _normalize_text(clean)
    b_key = _canon_max_tenant(business_type)
    prefix = f"{b_key}:"
    key = f"{prefix}{str(target_id or '')}"

    with _recent_max_bot_lock:
        candidates = []
        if key in _recent_max_bot_messages:
            candidates.extend(_recent_max_bot_messages[key])
        for k, msgs in _recent_max_bot_messages.items():
            if k.startswith(prefix) and k != key:
                candidates.extend(msgs)

        for m in candidates:
            if now - m["ts"] >= 300.0:
                continue
            if id_message and m.get("idMessage") and str(m["idMessage"]) == str(id_message):
                return True
            if norm and m.get("norm") and norm == m["norm"]:
                return True
            if clean and m.get("text") and m["text"] == clean:
                return True
    return False


def is_max_disconnect_alerts_enabled(business_type: str = "test") -> bool:
    """Проверяет, включены ли Telegram-оповещения об отключении личного MAX для тенанта."""
    b_key = _canon_max_tenant(business_type)
    if b_key in _max_alerts_enabled_cache:
        return _max_alerts_enabled_cache[b_key]

    try:
        from core.db.store import get_store
        val = get_store(b_key).get_setting(f"max_disconnect_alerts_{b_key}", default="1")
        enabled = str(val).strip().lower() not in ("0", "false", "no", "off")
    except Exception as e:
        logger.debug(f"[MAX Alerts] Не удалось прочитать настройку из БД ({b_key}): {e}")
        enabled = True

    _max_alerts_enabled_cache[b_key] = enabled
    return enabled


def set_max_disconnect_alerts_enabled(enabled: bool, business_type: str = "test") -> bool:
    """Включает/отключает Telegram-оповещения об отключении личного MAX для тенанта."""
    b_key = _canon_max_tenant(business_type)
    val_str = "1" if enabled else "0"
    try:
        from core.db.store import get_store
        get_store(b_key).set_setting(f"max_disconnect_alerts_{b_key}", val_str)
    except Exception as e:
        logger.error(f"[MAX Alerts] Ошибка сохранения настройки в БД ({b_key}): {e}")

    _max_alerts_enabled_cache[b_key] = bool(enabled)
    _tenant_max_bridge_check_ts[b_key] = 0.0
    return bool(enabled)


def send_max_session_disconnect_alert(status: str = "DISCONNECTED", details: str = "", business_type: str = "test") -> list:
    """Отправляет алерт об отключении личного MAX СТРОГО в отдельный Telegram-бот данного тенанта."""
    from services.telegram_service import broadcast_telegram_alert

    b_key = _canon_max_tenant(business_type)
    if not is_max_disconnect_alerts_enabled(b_key):
        return []

    status_label = {
        "QR_READY": "Ожидается сканирование QR-кода (web.max.ru)",
        "WAIT_CODE": "Ожидается ввод SMS-кода",
        "WAIT_2FA": "Ожидается облачный пароль 2FA",
        "AUTH_FAILURE": "Сбой авторизации личного MAX",
        "DISCONNECTED": "Сессия личного MAX отключена",
    }.get(status, status)

    notify_text = (
        f"🚨 <b>Внимание, личный MAX отключен! [{b_key}]</b>\n\n"
        f"Статус: <b>{status_label}</b>\n"
        f"{f'Детали: <i>{details}</i>' if details else ''}\n\n"
        f"📱 Перейдите в Личный Кабинет ({APP_PUBLIC_URL}/crm), чтобы привязать MAX по QR или SMS."
    )
    reply_markup = {
        "inline_keyboard": [
            [{"text": "🔄 Проверить статус MAX", "callback_data": f"maxp_check_status_{b_key}"}],
            [{"text": "🔕 Отключить оповещения MAX", "callback_data": f"maxp_mute_alerts_{b_key}"}],
        ]
    }
    return broadcast_telegram_alert(text=notify_text, reply_markup=reply_markup, business_type=b_key)


def send_max_session_recovered_alert(phone: str = None, business_type: str = "test") -> list:
    """Отправляет уведомление о восстановлении личного MAX СТРОГО в Telegram-бот данного тенанта."""
    from services.telegram_service import broadcast_telegram_alert

    b_key = _canon_max_tenant(business_type)
    phone_str = f"+{phone}" if phone and not str(phone).startswith("+") else (phone or "Аккаунт активен")
    notify_text = (
        f"✅ <b>Личный мессенджер MAX подключен! [{b_key}]</b>\n\n"
        f"📱 <b>Аккаунт:</b> {phone_str}\n"
        f"🟢 <i>Мост готов к приему и отправке сообщений.</i>\n\n"
        f"🔗 <a href=\"{APP_PUBLIC_URL}/crm\">Открыть кабинет</a>"
    )
    return broadcast_telegram_alert(text=notify_text, business_type=b_key)


def handle_max_session_status_change(status: str, raw_payload: dict = None, business_type: str = "test") -> bool:
    """Обрабатывает смену статуса max_bridge с дедупликацией алертов."""
    now = time.time()
    raw_payload = raw_payload or {}
    b_key = _canon_max_tenant(business_type)
    status_upper = (status or "").upper()

    with _max_alert_lock:
        t_state = _tenant_max_session_states.setdefault(
            b_key,
            {
                "current_status": "DISCONNECTED",
                "last_disconnect_alert_ts": 0.0,
                "last_alert_status": None,
                "was_authenticated": False,
            },
        )
        prev_status = t_state["current_status"]
        was_auth = t_state["was_authenticated"]
        last_alert = t_state["last_alert_status"]
        last_disc_ts = t_state["last_disconnect_alert_ts"]
        t_state["current_status"] = status_upper

        if status_upper in ("READY", "AUTHENTICATED"):
            if last_alert is not None or (prev_status in ("DISCONNECTED", "AUTH_FAILURE") and was_auth):
                send_max_session_recovered_alert(phone=raw_payload.get("phone"), business_type=b_key)
            t_state["was_authenticated"] = True
            t_state["last_alert_status"] = None
            t_state["last_disconnect_alert_ts"] = 0.0
            return True

        if status_upper in ("DISCONNECTED", "AUTH_FAILURE") and was_auth:
            if not is_max_disconnect_alerts_enabled(b_key):
                return False
            should_alert = (
                last_alert is None
                or prev_status != status_upper
                or (now - last_disc_ts) >= _COOLDOWN_ALERT_SECONDS
            )
            if should_alert:
                t_state["last_disconnect_alert_ts"] = now
                t_state["last_alert_status"] = status_upper
                details = raw_payload.get("message") or raw_payload.get("reason") or ""
                send_max_session_disconnect_alert(status=status_upper, details=details, business_type=b_key)
                return True
    return False


def _get_bridge_auth_headers() -> dict:
    secret = (
        os.getenv("BRIDGE_WEBHOOK_SECRET", "").strip()
        or os.getenv("X_BRIDGE_TOKEN", "").strip()
        or os.getenv("BRIDGE_TOKEN", "").strip()
    )
    return {"X-Bridge-Token": secret} if secret else {}


def get_max_bridge_status(business_type: str = "test") -> dict:
    """Синхронно запрашивает статус max_bridge (с кэшем 3 секунды)."""
    b_key = _canon_max_tenant(business_type)
    now = time.time()
    alerts_enabled = is_max_disconnect_alerts_enabled(b_key)

    last_status = _tenant_max_bridge_status.get(b_key)
    last_check = _tenant_max_bridge_check_ts.get(b_key, 0.0)
    if last_status and (now - last_check < 3.0):
        last_status["alerts_enabled"] = alerts_enabled
        return last_status

    bridge_url = get_max_bridge_url(b_key)
    try:
        res = requests.get(f"{bridge_url}/tenants/{b_key}/status", headers=_get_bridge_auth_headers(), timeout=1.0)
        if res.status_code == 200:
            data = res.json()
            data["provider"] = "max-personal"
            data["business_type"] = b_key
            data["alerts_enabled"] = alerts_enabled
            _tenant_max_bridge_status[b_key] = data
            _tenant_max_bridge_check_ts[b_key] = now
            return data
    except Exception as e:
        logger.debug(f"[MAX Bridge] Не удалось связаться с мостом ({b_key}) {bridge_url}: {e}")

    result = {
        "provider": "mock",
        "status": "DISCONNECTED",
        "authenticated": False,
        "business_type": b_key,
        "alerts_enabled": alerts_enabled,
        "qr": None,
        "phone": None,
        "message": f"Мост личного MAX ({b_key}) не запущен по адресу {bridge_url}.",
    }
    _tenant_max_bridge_status[b_key] = result
    _tenant_max_bridge_check_ts[b_key] = now
    return result


async def async_get_max_bridge_status(business_type: str = "test") -> dict:
    """Асинхронно запрашивает статус max_bridge (с кэшем 3 секунды)."""
    b_key = _canon_max_tenant(business_type)
    now = time.time()
    alerts_enabled = is_max_disconnect_alerts_enabled(b_key)

    last_status = _tenant_max_bridge_status.get(b_key)
    last_check = _tenant_max_bridge_check_ts.get(b_key, 0.0)
    if last_status and (now - last_check < 3.0):
        last_status["alerts_enabled"] = alerts_enabled
        return last_status

    import httpx
    bridge_url = get_max_bridge_url(b_key)
    try:
        async with httpx.AsyncClient(timeout=1.5) as client:
            res = await client.get(f"{bridge_url}/tenants/{b_key}/status", headers=_get_bridge_auth_headers())
            if res.status_code == 200:
                data = res.json()
                data["provider"] = "max-personal"
                data["business_type"] = b_key
                data["alerts_enabled"] = alerts_enabled
                _tenant_max_bridge_status[b_key] = data
                _tenant_max_bridge_check_ts[b_key] = now
                return data
    except Exception as e:
        logger.debug(f"[MAX Bridge] Не удалось связаться с мостом ({b_key}) {bridge_url}: {e}")

    result = {
        "provider": "mock",
        "status": "DISCONNECTED",
        "authenticated": False,
        "business_type": b_key,
        "alerts_enabled": alerts_enabled,
        "qr": None,
        "phone": None,
        "message": f"Мост личного MAX ({b_key}) не запущен по адресу {bridge_url}.",
    }
    _tenant_max_bridge_status[b_key] = result
    _tenant_max_bridge_check_ts[b_key] = now
    return result


async def _post_bridge(path: str, payload: Optional[dict] = None, business_type: str = "test", timeout: float = 12.0) -> dict:
    b_key = _canon_max_tenant(business_type)
    bridge_url = get_max_bridge_url(b_key)
    _tenant_max_bridge_check_ts[b_key] = 0.0
    import httpx
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            res = await client.post(f"{bridge_url}/tenants/{b_key}{path}", json=payload or {}, headers=_get_bridge_auth_headers())
            try:
                data = res.json()
            except Exception:
                data = {"status": "error", "message": res.text}
            if res.status_code >= 400:
                return {
                    "status": "error",
                    "message": data.get("detail") or data.get("message") or f"HTTP {res.status_code}",
                }
            data["business_type"] = b_key
            data["alerts_enabled"] = is_max_disconnect_alerts_enabled(b_key)
            return data
    except Exception as e:
        logger.warning(f"[MAX Bridge] POST {bridge_url}{path} error: {e}")
        return {"status": "error", "message": f"Мост личного MAX недоступен по адресу {bridge_url}"}


async def async_start_max_qr_auth(business_type: str = "test") -> dict:
    return await _post_bridge("/auth/qr", {}, business_type=business_type, timeout=15.0)


async def async_request_max_sms_code(phone: str, business_type: str = "test") -> dict:
    return await _post_bridge("/auth/request-code", {"phone": phone}, business_type=business_type, timeout=15.0)


async def async_submit_max_sms_code(code: str = "", password: str = "", business_type: str = "test") -> dict:
    return await _post_bridge(
        "/auth/submit-code",
        {"code": code, "password": password},
        business_type=business_type,
        timeout=15.0,
    )


async def async_reset_max_bridge_session(business_type: str = "test") -> dict:
    return await _post_bridge("/logout", {}, business_type=business_type, timeout=10.0)


async def async_restart_max_bridge(business_type: str = "test") -> dict:
    return await _post_bridge("/restart", {}, business_type=business_type, timeout=10.0)


def notify_undelivered_max_message(chat_id: str, text: str, reason: str = "", business_type: str = "test"):
    """Отправляет уведомление о сбое доставки в MAX СТРОГО в отдельный Telegram-бот тенанта."""
    from services.telegram_service import broadcast_telegram_alert

    b_key = _canon_max_tenant(business_type)
    if not is_max_disconnect_alerts_enabled(b_key):
        return
    clean_id = str(chat_id or "").strip()
    alert_text = (
        f"⚠️ <b>Не удалось отправить сообщение в личный MAX! [{b_key}]</b>\n\n"
        f"👤 <b>Получатель:</b> <code>{clean_id}</code>\n"
        f"💬 <b>Текст:</b> <i>\"{text}\"</i>\n\n"
        f"🚨 <b>Причина:</b> {reason or 'Мост MAX недоступен или не авторизован'}\n\n"
        f"🔗 <a href=\"{APP_PUBLIC_URL}/crm\">Открыть кабинет и подключить MAX</a>"
    )
    try:
        broadcast_telegram_alert(alert_text, business_type=b_key)
    except Exception as tg_err:
        logger.error(f"[MAX Personal] Ошибка отправки алерта в Telegram ({b_key}): {tg_err}")


def _is_non_retryable_max_error(status_code: int, body_text: str) -> bool:
    """Возвращает True для постоянных ошибок MAX, при которых повторная попытка бессмысленна или вредна."""
    if status_code in (400, 403, 404, 429):
        return True
    low = (body_text or "").lower()
    return any(
        marker in low
        for marker in (
            "error.user.blocked.send",
            "user is restricted",
            "возможности профиля ограничены",
            "начать диалог не получится",
            "not.found",
            "cannot found contact",
        )
    )


def _prepare_max_send(
    chat_id: str,
    text: str,
    phone: str,
    business_type: str,
) -> tuple[str, str, str, dict, CircuitBreaker, Optional[dict]]:
    """Регистрирует сообщение бота и проверяет Circuit Breaker перед отправкой."""
    b_key = _canon_max_tenant(business_type)
    target = str(chat_id or phone or "").strip()
    register_recent_max_bot_message(target, text, business_type=b_key)
    if phone:
        register_recent_max_bot_message(phone, text, business_type=b_key)

    breaker = _get_max_bridge_breaker(b_key)
    if breaker.state == CircuitState.OPEN:
        err_msg = f"Мост личного MAX ({b_key}) временно изолирован (Circuit OPEN)"
        logger.warning(f"[MAX Personal {b_key}] {err_msg} для {target}")
        if _is_test_runtime():
            return b_key, target, get_max_bridge_url(b_key), {}, breaker, {
                "status": "mock",
                "chatId": target,
                "business_type": b_key,
            }
        return b_key, target, get_max_bridge_url(b_key), {}, breaker, {
            "status": "error",
            "error": err_msg,
            "chatId": target,
            "business_type": b_key,
        }

    bridge_url = get_max_bridge_url(b_key)
    payload = {"chatId": str(chat_id or ""), "phone": str(phone or ""), "message": text}
    return b_key, target, bridge_url, payload, breaker, None


def _finalize_max_send_failure(b_key: str, target: str, text: str, err_msg: str) -> dict:
    if _is_test_runtime():
        logger.info(f"[MOCK MAX Personal {b_key}] Имитация отправки в {target}: {text[:80]}")
        return {"status": "mock", "chatId": target, "business_type": b_key}
    logger.error(f"[MAX Personal {b_key}] Ошибка доставки в {target}: {err_msg}")
    return {"status": "error", "error": err_msg or "Ошибка отправки в личный MAX", "chatId": target, "business_type": b_key}


def _prepare_max_check(
    phone: str,
    chat_id: str,
    business_type: str,
) -> tuple[str, str, str, dict, CircuitBreaker, Optional[dict]]:
    """Готовит запрос проверки регистрации номера в MAX и проверяет Circuit Breaker."""
    b_key = _canon_max_tenant(business_type)
    target = str(phone or chat_id or "").strip()
    breaker = _get_max_bridge_breaker(b_key)
    if breaker.state == CircuitState.OPEN:
        err_msg = f"Мост личного MAX ({b_key}) временно изолирован (Circuit OPEN)"
        logger.warning(f"[MAX Personal {b_key}] {err_msg} при проверке {target}")
        if _is_test_runtime():
            return b_key, target, get_max_bridge_url(b_key), {}, breaker, {
                "status": "mock",
                "exists": True,
                "chatId": str(chat_id or phone),
                "phone": str(phone or ""),
                "business_type": b_key,
            }
        return b_key, target, get_max_bridge_url(b_key), {}, breaker, {
            "status": "error",
            "exists": None,
            "error": err_msg,
            "phone": str(phone or ""),
            "business_type": b_key,
        }

    bridge_url = get_max_bridge_url(b_key)
    payload = {"phone": str(phone or ""), "chatId": str(chat_id or "")}
    return b_key, target, bridge_url, payload, breaker, None


def _parse_max_check_response(
    status_code: int,
    body_text: str,
    json_data: Optional[dict],
    b_key: str,
    phone: str,
    breaker: CircuitBreaker,
) -> dict:
    """Обрабатывает HTTP-ответ эндпоинта /check-phone от max_bridge."""
    if status_code == 200 and isinstance(json_data, dict):
        breaker.record_success()
        return json_data
    if status_code == 404:
        breaker.record_success()
        return {
            "status": "ok",
            "exists": False,
            "chatId": None,
            "phone": str(phone or ""),
            "business_type": b_key,
        }
    err_msg = f"Код {status_code}: {(body_text or '')[:150]}"
    if _is_bridge_transport_failure(status_code, body_text):
        breaker.record_failure(RuntimeError(err_msg))
    if _is_test_runtime():
        return {
            "status": "mock",
            "exists": True,
            "chatId": str(phone or ""),
            "phone": str(phone or ""),
            "business_type": b_key,
        }
    return {
        "status": "error",
        "exists": None,
        "error": err_msg,
        "phone": str(phone or ""),
        "business_type": b_key,
    }


async def async_check_max_personal_phone(
    phone: str,
    chat_id: str = "",
    business_type: str = "test",
) -> dict:
    """Асинхронно проверяет наличие номера в личном MAX без отправки сообщения."""
    b_key, target, bridge_url, payload, breaker, short_circuit = _prepare_max_check(
        phone, chat_id, business_type
    )
    if short_circuit is not None:
        return short_circuit

    wait_sec = _reserve_max_check_delay(b_key)
    if wait_sec > 0.0:
        await asyncio.sleep(wait_sec)

    import httpx
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            res = await client.post(
                f"{bridge_url}/tenants/{b_key}/check-phone",
                json=payload,
                headers=_get_bridge_auth_headers(),
            )
            data = res.json() if res.status_code == 200 else None
            return _parse_max_check_response(res.status_code, res.text, data, b_key, phone, breaker)
    except Exception as e:
        breaker.record_failure(e)
        if _is_test_runtime():
            return {
                "status": "mock",
                "exists": True,
                "chatId": str(chat_id or phone),
                "phone": str(phone or ""),
                "business_type": b_key,
            }
        logger.warning(f"[MAX Personal {b_key}] Исключение при проверке номера {target}: {e}")
        return {
            "status": "error",
            "exists": None,
            "error": str(e),
            "phone": str(phone or ""),
            "business_type": b_key,
        }


def check_max_personal_phone(
    phone: str,
    chat_id: str = "",
    business_type: str = "test",
) -> dict:
    """Синхронно проверяет наличие номера в личном MAX без отправки сообщения."""
    b_key, target, bridge_url, payload, breaker, short_circuit = _prepare_max_check(
        phone, chat_id, business_type
    )
    if short_circuit is not None:
        return short_circuit

    wait_sec = _reserve_max_check_delay(b_key)
    if wait_sec > 0.0:
        time.sleep(wait_sec)

    try:
        res = requests.post(
            f"{bridge_url}/tenants/{b_key}/check-phone",
            json=payload,
            headers=_get_bridge_auth_headers(),
            timeout=15.0,
        )
        data = res.json() if res.status_code == 200 else None
        return _parse_max_check_response(res.status_code, res.text, data, b_key, phone, breaker)
    except Exception as e:
        breaker.record_failure(e)
        if _is_test_runtime():
            return {
                "status": "mock",
                "exists": True,
                "chatId": str(chat_id or phone),
                "phone": str(phone or ""),
                "business_type": b_key,
            }
        logger.warning(f"[MAX Personal {b_key}] Исключение при проверке номера {target}: {e}")
        return {
            "status": "error",
            "exists": None,
            "error": str(e),
            "phone": str(phone or ""),
            "business_type": b_key,
        }


async def async_send_max_personal_message(
    chat_id: str,
    text: str,
    phone: str = "",
    max_retries: int = 2,
    business_type: str = "test",
) -> dict:
    """Асинхронно отправляет сообщение через мост личного MAX с rate-limit и Circuit Breaker."""
    b_key, target, bridge_url, payload, breaker, short_circuit = _prepare_max_send(
        chat_id, text, phone, business_type
    )
    if short_circuit is not None:
        return short_circuit

    wait_sec = _reserve_max_send_delay(b_key)
    if wait_sec > 0.0:
        await asyncio.sleep(wait_sec)

    err_msg = ""
    import httpx
    async with httpx.AsyncClient(timeout=20.0) as client:
        for attempt in range(1, max_retries + 1):
            try:
                res = await client.post(f"{bridge_url}/tenants/{b_key}/send-message", json=payload, headers=_get_bridge_auth_headers())
                if res.status_code == 200:
                    breaker.record_success()
                    data = res.json()
                    sent_id = data.get("idMessage")
                    if sent_id:
                        register_recent_max_bot_message(target, text, id_message=sent_id, business_type=b_key)
                    logger.info(f"[MAX Personal {b_key}] Сообщение отправлено в {target}")
                    return data
                err_msg = f"Код {res.status_code}: {res.text[:150]}"
                logger.error(f"[MAX Personal {b_key}] Ошибка отправки ({attempt}/{max_retries}): {err_msg}")
                if _is_bridge_transport_failure(res.status_code, res.text):
                    breaker.record_failure(RuntimeError(err_msg))
                if _is_non_retryable_max_error(res.status_code, res.text) or attempt == max_retries:
                    notify_undelivered_max_message(target, text, reason=err_msg, business_type=b_key)
                    break
                await asyncio.sleep(0.4)
            except Exception as e:
                err_msg = str(e)
                breaker.record_failure(e)
                logger.warning(f"[MAX Personal {b_key}] Исключение при отправке ({attempt}/{max_retries}): {e}")
                if attempt == max_retries:
                    notify_undelivered_max_message(target, text, reason=err_msg, business_type=b_key)
                    break
                await asyncio.sleep(0.4)

    return _finalize_max_send_failure(b_key, target, text, err_msg)


def send_max_personal_message(
    chat_id: str,
    text: str,
    phone: str = "",
    max_retries: int = 2,
    business_type: str = "test",
) -> dict:
    """Синхронно отправляет сообщение через мост личного MAX с rate-limit и Circuit Breaker."""
    b_key, target, bridge_url, payload, breaker, short_circuit = _prepare_max_send(
        chat_id, text, phone, business_type
    )
    if short_circuit is not None:
        return short_circuit

    wait_sec = _reserve_max_send_delay(b_key)
    if wait_sec > 0.0:
        time.sleep(wait_sec)

    err_msg = ""
    for attempt in range(1, max_retries + 1):
        try:
            res = requests.post(f"{bridge_url}/tenants/{b_key}/send-message", json=payload, headers=_get_bridge_auth_headers(), timeout=20.0)
            if res.status_code == 200:
                breaker.record_success()
                data = res.json()
                sent_id = data.get("idMessage")
                if sent_id:
                    register_recent_max_bot_message(target, text, id_message=sent_id, business_type=b_key)
                logger.info(f"[MAX Personal {b_key}] Сообщение отправлено в {target}")
                return data
            err_msg = f"Код {res.status_code}: {res.text[:150]}"
            logger.error(f"[MAX Personal {b_key}] Ошибка отправки ({attempt}/{max_retries}): {err_msg}")
            if _is_bridge_transport_failure(res.status_code, res.text):
                breaker.record_failure(RuntimeError(err_msg))
            if _is_non_retryable_max_error(res.status_code, res.text) or attempt == max_retries:
                notify_undelivered_max_message(target, text, reason=err_msg, business_type=b_key)
                break
            time.sleep(0.4)
        except Exception as e:
            err_msg = str(e)
            breaker.record_failure(e)
            logger.warning(f"[MAX Personal {b_key}] Исключение при отправке ({attempt}/{max_retries}): {e}")
            if attempt == max_retries:
                notify_undelivered_max_message(target, text, reason=err_msg, business_type=b_key)
                break
            time.sleep(0.4)

    return _finalize_max_send_failure(b_key, target, text, err_msg)
