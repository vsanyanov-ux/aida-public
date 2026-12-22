import os
import logging
import requests
import time
import re
import threading
import asyncio

logger = logging.getLogger("ai_admin")

_recent_bot_messages = {}
_recent_bot_lock = threading.Lock()

BRIDGE_URL = os.getenv("WHATSAPP_BRIDGE_URL", "http://localhost:3001").rstrip("/")


def _get_bridge_auth_headers() -> dict:
    secret = (
        os.getenv("BRIDGE_WEBHOOK_SECRET", "").strip()
        or os.getenv("X_BRIDGE_TOKEN", "").strip()
        or os.getenv("BRIDGE_TOKEN", "").strip()
    )
    return {"X-Bridge-Token": secret} if secret else {}


def _resolve_wa_tenant_key(business_type: str = "gladkaya") -> str:
    """Нормализует идентификатор кабинета для WhatsApp Bridge через реестр тенантов."""
    try:
        from core.tenant import resolve_business_type
        return resolve_business_type(business_type=business_type)
    except Exception:
        return (business_type or "gladkaya").lower().strip() or "gladkaya"


def _get_wa_tenant_display_name(b_key: str) -> str:
    """Возвращает человекочитаемое название кабинета из реестра тенантов."""
    try:
        from core.tenant import get_tenant_config
        return str(get_tenant_config(b_key).get("display_name") or b_key).strip()
    except Exception:
        return b_key


def get_bridge_url(business_type: str = "gladkaya") -> str:
    """
    Возвращает URL WhatsApp Bridge для указанного кабинета:
    1. Переменная окружения `WHATSAPP_BRIDGE_URL_<SLUG>` (например, `WHATSAPP_BRIDGE_URL_ELENA`)
    2. Поле `whatsapp_bridge_url` из конфига тенанта (`config/tenants.yaml` / `tenants/registry.yaml`)
    3. В Docker для новых динамических тенантов — изолированный `http://whatsapp-bridge-<slug>:3001`
       (исключает случайную отправку сообщений нового клиента через чужой мост).
    """
    raw = (business_type or "gladkaya").lower().strip()
    slug = _resolve_wa_tenant_key(raw)
    tenant_cfg = {}
    try:
        from core.tenant import get_tenant_config
        tenant_cfg = get_tenant_config(slug) or {}
    except Exception as e:
        logger.debug(f"[WhatsApp] Failed to load tenant config for {slug}: {e}")

    env_slug = re.sub(r"[^a-z0-9]+", "_", slug).strip("_").upper()
    if env_slug:
        explicit_env = (os.getenv(f"WHATSAPP_BRIDGE_URL_{env_slug}") or "").strip()
        if explicit_env:
            return explicit_env.rstrip("/")

    cfg_url = str(tenant_cfg.get("whatsapp_bridge_url") or "").strip()
    if cfg_url:
        return cfg_url.rstrip("/")

    if slug in ("gladkaya", "cosmetology", "salon", "default", ""):
        return os.getenv(
            "WHATSAPP_BRIDGE_URL_GLADKAYA",
            os.getenv(
                "WHATSAPP_BRIDGE_URL",
                "http://whatsapp-bridge-gladkaya:3001" if os.getenv("DOCKER_CONTAINER") else BRIDGE_URL,
            ),
        ).rstrip("/")

    if os.getenv("DOCKER_CONTAINER"):
        return f"http://whatsapp-bridge-{slug}:3001"
    return os.getenv("WHATSAPP_BRIDGE_URL", BRIDGE_URL).rstrip("/")

def _normalize_text_for_comparison(text: str) -> str:
    if not text:
        return ""
    t = text.replace("\r\n", "\n").replace("\r", "\n")
    t = re.sub(r'[*_~`]', '', t)
    t = re.sub(r'\s+', ' ', t).strip().lower()
    return t

def register_recent_bot_message(chat_id: str, text: str, id_message: str = None):
    """
    Регистрирует сообщение, отправленное ботом, чтобы вебхук исходящих сообщений
    не путал его с ответом живого оператора.
    """
    now = time.time()
    clean = text.strip()
    norm = _normalize_text_for_comparison(clean)
    with _recent_bot_lock:
        if chat_id not in _recent_bot_messages:
            _recent_bot_messages[chat_id] = []
        _recent_bot_messages[chat_id].append({
            "text": clean, 
            "norm": norm, 
            "idMessage": id_message, 
            "ts": now
        })
        _recent_bot_messages[chat_id] = [m for m in _recent_bot_messages[chat_id] if now - m["ts"] < 300.0]

def is_recent_bot_message(chat_id: str, text: str = "", id_message: str = None) -> bool:
    """
    Проверяет, являлось ли исходящее сообщение ответом самого бота за последние 5 минут.
    Сравнивает со всеми недавно зарегистрированными сообщениями бота (учитывая возможные различия в LID/phone mapping).
    """
    now = time.time()
    clean = text.strip() if text else ""
    norm = _normalize_text_for_comparison(clean) if clean else ""
    
    with _recent_bot_lock:
        all_candidate_msgs = []
        if chat_id in _recent_bot_messages:
            all_candidate_msgs.extend(_recent_bot_messages[chat_id])
        for cid, msgs in _recent_bot_messages.items():
            if cid != chat_id:
                all_candidate_msgs.extend(msgs)
                
        for m in all_candidate_msgs:
            if now - m["ts"] >= 300.0:
                continue
            if id_message and m.get("idMessage") and m["idMessage"] == id_message:
                return True
            if norm and m.get("norm") and norm == m["norm"]:
                return True
            if clean and m.get("text") and m["text"] == clean:
                return True
    return False

def convert_markdown_to_whatsapp(text: str) -> str:
    """
    Конвертирует markdown-разметку в формат WhatsApp API через единый адаптер.
    """
    from core.formatting import markdown_to_whatsapp
    return markdown_to_whatsapp(text)

_last_bridge_status = None
_last_bridge_check_ts = 0.0

_tenant_bridge_status = {}
_tenant_bridge_check_ts = {}
_whatsapp_alerts_enabled_cache = {}


def is_whatsapp_disconnect_alerts_enabled(business_type: str = "gladkaya") -> bool:
    """
    Проверяет, включены ли Telegram-оповещения об отключении WhatsApp для указанного тенанта.
    По умолчанию оповещения включены (True).
    """
    b_key = _resolve_wa_tenant_key(business_type)
    if b_key in _whatsapp_alerts_enabled_cache:
        return _whatsapp_alerts_enabled_cache[b_key]

    try:
        from core.db.store import get_store
        val = get_store(b_key).get_setting(f"whatsapp_disconnect_alerts_{b_key}", default="1")
        enabled = str(val).strip().lower() not in ("0", "false", "no", "off")
    except Exception as e:
        logger.debug(f"[WhatsApp Alerts] Не удалось прочитать настройку из БД ({b_key}): {e}")
        enabled = True

    _whatsapp_alerts_enabled_cache[b_key] = enabled
    return enabled


def set_whatsapp_disconnect_alerts_enabled(enabled: bool, business_type: str = "gladkaya") -> bool:
    """
    Включает или отключает Telegram-оповещения об отключении WhatsApp для указанного тенанта.
    Сохраняет настройку в БД и сбрасывает кэш статуса моста.
    """
    global _last_bridge_check_ts
    b_key = _resolve_wa_tenant_key(business_type)
    val_str = "1" if enabled else "0"
    try:
        from core.db.store import get_store
        get_store(b_key).set_setting(f"whatsapp_disconnect_alerts_{b_key}", val_str)
    except Exception as e:
        logger.error(f"[WhatsApp Alerts] Ошибка сохранения настройки в БД ({b_key}): {e}")

    _whatsapp_alerts_enabled_cache[b_key] = bool(enabled)
    _tenant_bridge_check_ts[b_key] = 0.0
    if b_key == "gladkaya":
        _last_bridge_check_ts = 0.0
    logger.info(f"[WhatsApp Alerts] Оповещения об отключении WhatsApp ({b_key}) {'ВКЛЮЧЕНЫ' if enabled else 'ОТКЛЮЧЕНЫ'}.")
    return bool(enabled)

# Переменные состояния детектора сессии WhatsApp (с поддержкой тенантов)
_current_session_status = "INITIALIZING"
_last_disconnect_alert_ts = 0.0
_last_alert_status = None
_was_authenticated = False
_alert_lock = threading.Lock()
_COOLDOWN_ALERT_SECONDS = 3600.0  # Повторный алерт не чаще 1 раза в час при продолжающемся отключении

_tenant_session_states = {
    "gladkaya": {
        "current_status": "INITIALIZING",
        "last_disconnect_alert_ts": 0.0,
        "last_alert_status": None,
        "was_authenticated": False,
    }
}

def get_qr_scan_url(business_type: str = None) -> str:
    """
    Возвращает URL страницы сканирования QR-кода WhatsApp.
    Для каждого тенанта передает явный параметр ?tenant=
    """
    from core.config import APP_PUBLIC_URL
    base_url = os.getenv("APP_PUBLIC_URL", APP_PUBLIC_URL).rstrip("/")
    b_key = _resolve_wa_tenant_key(business_type)
    return f"{base_url}/whatsapp/qr?tenant={b_key}"

def send_whatsapp_session_disconnect_alert(status: str = "QR_READY", details: str = "", qr_data_url: str = None, business_type: str = "gladkaya") -> list:
    """
    Мгновенно рассылает алерт администратору и разработчику в Telegram:
    «Внимание, WhatsApp отключен, перейдите по ссылке для повторного сканирования QR»
    """
    from services.telegram_service import broadcast_telegram_alert
    b_key = _resolve_wa_tenant_key(business_type)
    if not is_whatsapp_disconnect_alerts_enabled(b_key):
        logger.info(f"[WhatsApp Session Detector] 🔕 Оповещения об отключении WhatsApp ({b_key}) отключены. Алерт {status} пропущен.")
        return []

    qr_url = get_qr_scan_url(b_key)
    
    tenant_name = _get_wa_tenant_display_name(b_key)
    tenant_title = f" [{tenant_name}]"
    status_label = {
        "QR_READY": "Сброшена авторизация (требуется сканирование QR-кода)",
        "DISCONNECTED": "Сессия отключена",
        "AUTH_FAILURE": "Сбой аутентификации WhatsApp Web",
        "FROZEN": "Браузер WhatsApp завис и перезапускается"
    }.get(status, status)
    
    notify_text = (
        f"🚨 <b>Внимание, WhatsApp отключен!{tenant_title}</b>\n\n"
        f"Статус: <b>{status_label}</b>\n"
        f"Сессия WhatsApp Web разлогинена или сбросилась.\n\n"
        f"📱 <b>Перейдите по ссылке для повторного сканирования QR:</b>\n"
        f"{qr_url}\n\n"
        f"⚠️ <i>Бот временно не может принимать и отправлять сообщения клиентам в WhatsApp до авторизации. "
        f"Откройте WhatsApp на телефоне ➔ Связанные устройства ➔ Привязать устройство.</i>"
    )
    
    reply_markup = {
        "inline_keyboard": [
            [
                {"text": "📲 Отсканировать QR-код", "url": qr_url}
            ],
            [
                {"text": "🔄 Проверить статус WhatsApp", "callback_data": f"wa_check_status_{b_key}"}
            ],
            [
                {"text": "🔕 Отключить оповещения WA", "callback_data": f"wa_mute_alerts_{b_key}"}
            ]
        ]
    }
    
    logger.warning(f"[WhatsApp Session Detector] 🚨 Отправка экстренного алерта об отвале сессии WhatsApp ({b_key}): {status}")
    return broadcast_telegram_alert(text=notify_text, reply_markup=reply_markup, business_type=b_key)


def send_whatsapp_session_recovered_alert(phone: str = None, business_type: str = "gladkaya") -> list:
    """
    Рассылает уведомление об успешном подключении WhatsApp и готовности к работе.
    """
    from services.telegram_service import broadcast_telegram_alert
    from core.config import APP_PUBLIC_URL
    
    b_key = _resolve_wa_tenant_key(business_type)
    tenant_name = _get_wa_tenant_display_name(b_key)
    tenant_title = f" [{tenant_name}]"
    phone_str = f"+{phone}" if phone and not phone.startswith("+") else (phone or "Авторизован")
    notify_text = (
        f"✅ <b>WhatsApp успешно подключен и готов к работе!{tenant_title}</b>\n\n"
        f"📱 <b>Номер аккаунта:</b> {phone_str}\n"
        f"🟢 <i>Сессия активна. ИИ-ассистент принимает и отправляет сообщения клиентам в штатном режиме.</i>\n\n"
        f"🔗 <a href=\"{APP_PUBLIC_URL}/crm\">Перейти в панель CRM</a>"
    )
    
    logger.info(f"[WhatsApp Session Detector] 🟢 Отправка уведомления о восстановлении подключения WhatsApp ({b_key})")
    return broadcast_telegram_alert(text=notify_text, business_type=b_key)


def handle_whatsapp_session_status_change(status: str, raw_payload: dict = None, business_type: str = "gladkaya") -> bool:
    """
    Обрабатывает изменение статуса WhatsApp Bridge (из вебхука или watchdog-опроса).
    При сбросе сессии мгновенно отправляет алерт администратору.
    """
    global _current_session_status, _last_disconnect_alert_ts, _last_alert_status, _was_authenticated
    now = time.time()
    raw_payload = raw_payload or {}
    
    b_key = _resolve_wa_tenant_key(business_type)
    status_upper = (status or "").upper()

    with _alert_lock:
        t_state = _tenant_session_states.setdefault(b_key, {
            "current_status": "INITIALIZING",
            "last_disconnect_alert_ts": 0.0,
            "last_alert_status": None,
            "was_authenticated": False,
        })

        if b_key == "gladkaya":
            prev_status = _current_session_status
            _current_session_status = status_upper
            was_auth = _was_authenticated
            last_alert = _last_alert_status
            last_disc_ts = _last_disconnect_alert_ts
        else:
            prev_status = t_state["current_status"]
            was_auth = t_state["was_authenticated"]
            last_alert = t_state["last_alert_status"]
            last_disc_ts = t_state["last_disconnect_alert_ts"]

        t_state["current_status"] = status_upper
        
        # 1. СТАТУС: ГОТОВ / АВТОРИЗОВАН
        if status_upper in ("READY", "AUTHENTICATED"):
            if last_alert is not None or (prev_status in ("QR_READY", "DISCONNECTED", "AUTH_FAILURE", "FROZEN") and was_auth):
                phone = raw_payload.get("phone")
                if b_key == "gladkaya":
                    send_whatsapp_session_recovered_alert(phone=phone)
                else:
                    send_whatsapp_session_recovered_alert(phone=phone, business_type=b_key)
            t_state["was_authenticated"] = True
            t_state["last_alert_status"] = None
            t_state["last_disconnect_alert_ts"] = 0.0
            if b_key == "gladkaya":
                _was_authenticated = True
                _last_alert_status = None
                _last_disconnect_alert_ts = 0.0
            return True
            
        # 2. СТАТУС: ТРЕБУЕТСЯ QR / ОТВАЛ СЕССИИ / ОШИБКА АВТОРИЗАЦИИ
        if status_upper in ("QR_READY", "DISCONNECTED", "AUTH_FAILURE", "FROZEN"):
            if not is_whatsapp_disconnect_alerts_enabled(b_key):
                return False

            should_alert = False
            if last_alert is None:
                should_alert = True
            elif prev_status != status_upper:
                should_alert = True
            elif (now - last_disc_ts) >= _COOLDOWN_ALERT_SECONDS:
                should_alert = True
                
            if should_alert:
                t_state["last_disconnect_alert_ts"] = now
                t_state["last_alert_status"] = status_upper
                if b_key == "gladkaya":
                    _last_disconnect_alert_ts = now
                    _last_alert_status = status_upper
                details = raw_payload.get("message") or raw_payload.get("reason") or ""
                qr_data_url = raw_payload.get("qr")
                if b_key == "gladkaya":
                    send_whatsapp_session_disconnect_alert(status=status_upper, details=details, qr_data_url=qr_data_url)
                else:
                    send_whatsapp_session_disconnect_alert(status=status_upper, details=details, qr_data_url=qr_data_url, business_type=b_key)
                return True
                
    return False


async def whatsapp_session_monitor_loop(interval_seconds: int = 30):
    """
    Фоновый watchdog-сервис для периодической проверки состояния сессий WhatsApp всех тенантов (Гладкая, Форма).
    Служит вторым рубежом защиты при отвале сессии или зависании моста.
    """
    logger.info(f"[WhatsApp Watchdog] Фоновый цикл проверки сессий WhatsApp запущен (интервал {interval_seconds}с).")
    await asyncio.sleep(5)
    
    while True:
        try:
            from core.tenant import get_all_tenants, is_tenant_whatsapp_enabled
            wa_tenants = [slug for slug in get_all_tenants().keys() if is_tenant_whatsapp_enabled(slug)]
        except Exception:
            wa_tenants = ["gladkaya"]
        for b_type in wa_tenants:
            try:
                status_data = get_whatsapp_bridge_status(business_type=b_type)
                current_status = status_data.get("status", "UNKNOWN")
                handle_whatsapp_session_status_change(current_status, status_data, business_type=b_type)
            except Exception as e:
                logger.debug(f"[WhatsApp Watchdog] Ошибка при проверке состояния сессии {b_type}: {e}")
            
        await asyncio.sleep(interval_seconds)


def get_whatsapp_provider() -> str:
    """
    Возвращает текущий активный провайдер отправки WhatsApp сообщений.
    По умолчанию: whatsapp-web (если доступен мост whatsapp_bridge), иначе mock.
    """
    env_provider = os.getenv("WHATSAPP_PROVIDER", "").strip().lower()
    if env_provider:
        return env_provider

    status = get_whatsapp_bridge_status()
    if status.get("status") == "CONNECTED" or status.get("provider") == "whatsapp-web":
        return "whatsapp-web"

    return "mock"

def get_whatsapp_bridge_status(business_type: str = "gladkaya") -> dict:
    """
    Возвращает состояние локального WhatsApp Web моста (включая QR код для сканирования).
    Кэширует ответ на 3 секунды для предотвращения блокировок event loop.
    """
    global _last_bridge_status, _last_bridge_check_ts
    b_key = _resolve_wa_tenant_key(business_type)
    now = time.time()
    alerts_enabled = is_whatsapp_disconnect_alerts_enabled(b_key)
    
    last_status = _tenant_bridge_status.get(b_key)
    last_check = _tenant_bridge_check_ts.get(b_key, 0.0)
    if last_status and (now - last_check < 3.0):
        last_status["alerts_enabled"] = alerts_enabled
        return last_status

    bridge_url = get_bridge_url(b_key)
    try:
        res = requests.get(f"{bridge_url}/status", headers=_get_bridge_auth_headers(), timeout=0.5)
        if res.status_code == 200:
            data = res.json()
            data["provider"] = "whatsapp-web"
            data["business_type"] = b_key
            data["alerts_enabled"] = alerts_enabled
            _tenant_bridge_status[b_key] = data
            _tenant_bridge_check_ts[b_key] = now
            if b_key == "gladkaya":
                _last_bridge_status = data
                _last_bridge_check_ts = now
            return data
    except Exception as e:
        logger.debug(f"Не удалось связаться с WhatsApp Bridge ({b_key}) по адресу {bridge_url}: {e}")

    result = {
        "provider": "mock",
        "status": "DISCONNECTED",
        "authenticated": False,
        "business_type": b_key,
        "alerts_enabled": alerts_enabled,
        "qr": None,
        "message": f"Мост WhatsApp Web ({b_key}) не запущен по адресу {bridge_url}."
    }
    _tenant_bridge_status[b_key] = result
    _tenant_bridge_check_ts[b_key] = now
    if b_key == "gladkaya":
        _last_bridge_status = result
        _last_bridge_check_ts = now
    return result


async def async_get_whatsapp_bridge_status(business_type: str = "gladkaya") -> dict:
    """
    Асинхронно возвращает состояние WhatsApp Web моста через httpx.AsyncClient (не блокируя Event Loop).
    Кэширует ответ на 3 секунды.
    """
    global _last_bridge_status, _last_bridge_check_ts
    b_key = _resolve_wa_tenant_key(business_type)
    now = time.time()
    alerts_enabled = is_whatsapp_disconnect_alerts_enabled(b_key)

    last_status = _tenant_bridge_status.get(b_key)
    last_check = _tenant_bridge_check_ts.get(b_key, 0.0)
    if last_status and (now - last_check < 3.0):
        last_status["alerts_enabled"] = alerts_enabled
        return last_status

    import httpx
    bridge_url = get_bridge_url(b_key)
    try:
        async with httpx.AsyncClient(timeout=1.0) as client:
            res = await client.get(f"{bridge_url}/status", headers=_get_bridge_auth_headers(), timeout=1.0)
            if res.status_code == 200:
                data = res.json()
                data["provider"] = "whatsapp-web"
                data["business_type"] = b_key
                data["alerts_enabled"] = alerts_enabled
                _tenant_bridge_status[b_key] = data
                _tenant_bridge_check_ts[b_key] = now
                if b_key == "gladkaya":
                    _last_bridge_status = data
                    _last_bridge_check_ts = now
                return data
    except Exception as e:
        logger.debug(f"Не удалось связаться с WhatsApp Bridge ({b_key}) по адресу {bridge_url}: {e}")

    result = {
        "provider": "mock",
        "status": "DISCONNECTED",
        "authenticated": False,
        "business_type": b_key,
        "alerts_enabled": alerts_enabled,
        "qr": None,
        "message": f"Мост WhatsApp Web ({b_key}) не запущен по адресу {bridge_url}."
    }
    _tenant_bridge_status[b_key] = result
    _tenant_bridge_check_ts[b_key] = now
    if b_key == "gladkaya":
        _last_bridge_status = result
        _last_bridge_check_ts = now
    return result


def reset_whatsapp_bridge_session(business_type: str = "gladkaya") -> dict:
    """
    Отправляет команду на сброс авторизации (logout) в WhatsApp Web bridge
    для привязки нового аккаунта или переподключения.
    """
    global _last_bridge_status, _last_bridge_check_ts, _current_session_status, _was_authenticated
    b_key = _resolve_wa_tenant_key(business_type)
    bridge_url = get_bridge_url(b_key)

    _tenant_bridge_status[b_key] = None
    _tenant_bridge_check_ts[b_key] = 0.0
    if b_key in _tenant_session_states:
        _tenant_session_states[b_key]["current_status"] = "INITIALIZING"

    if b_key == "gladkaya":
        _last_bridge_status = None
        _last_bridge_check_ts = 0.0
        _current_session_status = "INITIALIZING"

    try:
        res = requests.post(f"{bridge_url}/logout", json={"reason": "Manual web reconnect"}, headers=_get_bridge_auth_headers(), timeout=5.0)
        if res.status_code == 200:
            return {"status": "ok", "message": f"Сессия сброшена ({b_key}). Генерация нового QR-кода..."}
    except Exception as e:
        logger.warning(f"Не удалось отправить команду сброса сессии в мост {bridge_url}: {e}")
    return {"status": "error", "message": f"Мост WhatsApp недоступен по адресу {bridge_url}"}


async def async_reset_whatsapp_bridge_session(business_type: str = "gladkaya") -> dict:
    """
    Асинхронно отправляет команду на сброс авторизации (logout) в WhatsApp Web bridge через httpx.AsyncClient.
    """
    global _last_bridge_status, _last_bridge_check_ts, _current_session_status, _was_authenticated
    b_key = _resolve_wa_tenant_key(business_type)
    bridge_url = get_bridge_url(b_key)

    _tenant_bridge_status[b_key] = None
    _tenant_bridge_check_ts[b_key] = 0.0
    if b_key in _tenant_session_states:
        _tenant_session_states[b_key]["current_status"] = "INITIALIZING"

    if b_key == "gladkaya":
        _last_bridge_status = None
        _last_bridge_check_ts = 0.0
        _current_session_status = "INITIALIZING"

    import httpx
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            res = await client.post(f"{bridge_url}/logout", json={"reason": "Manual web reconnect"}, headers=_get_bridge_auth_headers(), timeout=5.0)
            if res.status_code == 200:
                return {"status": "ok", "message": f"Сессия сброшена ({b_key}). Генерация нового QR-кода..."}
    except Exception as e:
        logger.warning(f"Не удалось асинхронно отправить команду сброса сессии в мост {bridge_url}: {e}")
    return {"status": "error", "message": f"Мост WhatsApp недоступен по адресу {bridge_url}"}


async def async_restart_whatsapp_bridge(business_type: str = "gladkaya") -> dict:
    """
    Асинхронно отправляет команду на перезапуск процесса моста WhatsApp через httpx.AsyncClient.
    """
    b_key = _resolve_wa_tenant_key(business_type)
    bridge_url = get_bridge_url(b_key)
    import httpx
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            res = await client.post(f"{bridge_url}/restart", json={"reason": "Manual web restart"}, headers=_get_bridge_auth_headers(), timeout=2.0)
            if res.status_code == 200:
                return {"status": "ok", "message": f"Перезапуск моста ({b_key}) инициирован"}
    except Exception as e:
        logger.warning(f"Не удалось асинхронно отправить команду перезапуска в мост {bridge_url}: {e}")
    return {"status": "error", "message": f"Мост WhatsApp ({b_key}) недоступен"}


async def async_request_whatsapp_pairing_code(phone_number: str, business_type: str = "gladkaya") -> dict:
    """
    Асинхронно запрашивает 8-значный код привязки устройства WhatsApp по номеру телефона.
    """
    b_key = _resolve_wa_tenant_key(business_type)
    bridge_url = get_bridge_url(b_key)
    import httpx
    clean_num = re.sub(r"[^0-9]", "", str(phone_number))
    if not clean_num:
        return {"status": "error", "message": "Номер телефона не передан"}
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            res = await client.post(f"{bridge_url}/request-code?phone={clean_num}", json={"phoneNumber": clean_num}, headers=_get_bridge_auth_headers(), timeout=15.0)
            if res.status_code == 200:
                return res.json()
            else:
                try:
                    err_json = res.json()
                    return {"status": "error", "message": err_json.get("message", res.text)}
                except Exception:
                    return {"status": "error", "message": res.text}
    except Exception as e:
        logger.error(f"[WhatsApp Pair Code] Ошибка запроса кода для {clean_num} ({b_key}): {e}")
        return {"status": "error", "message": f"Ошибка соединения с мостом ({b_key}): {e}"}


async def async_download_whatsapp_media(download_url: str, timeout: float = 15.0) -> bytes | None:
    """
    Асинхронно скачивает медиафайл (аудиосообщение, фото) по URL через httpx.AsyncClient.
    """
    if not download_url:
        return None
    import httpx
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            res = await client.get(download_url, timeout=timeout)
            if res.status_code == 200:
                return res.content
    except Exception as e:
        logger.error(f"[WhatsApp Media] Ошибка асинхронного скачивания медиа {download_url}: {e}")
    return None


def notify_undelivered_whatsapp_message(chat_id: str, text: str, reason: str = "", business_type: str = "gladkaya"):
    """
    Оповещает администратора в Telegram, если сообщение клиенту не удалось доставить.
    Учитывает реальное состояние сессии WhatsApp: если сессия активна, не вводит в заблуждение сканированием QR-кода.
    """
    from core.config import APP_PUBLIC_URL
    from services.telegram_service import broadcast_telegram_alert
    b_key = _resolve_wa_tenant_key(business_type)
    qr_url = get_qr_scan_url(b_key if b_key != "gladkaya" else None)
    tenant_title = f" [{_get_wa_tenant_display_name(b_key)}]" if b_key != "gladkaya" else ""
    clean_phone = str(chat_id).split("@")[0]
    
    # Проверяем реальное состояние сессии моста
    is_alive = False
    acc_phone = ""
    try:
        b_status = get_whatsapp_bridge_status(b_key)
        if b_status.get("status") in ("READY", "AUTHENTICATED") or b_status.get("authenticated"):
            is_alive = True
            acc_phone = b_status.get("phone") or ""
    except Exception as st_err:
        logger.debug(f"[notify_undelivered] Ошибка проверки статуса моста: {st_err}")

    clean_reason = reason or ("Таймаут доставки сообщения в WhatsApp Web" if is_alive else "мост не готов")

    if not is_alive and not is_whatsapp_disconnect_alerts_enabled(b_key):
        logger.info(f"[notify_undelivered] 🔕 Оповещения об отключенном WhatsApp ({b_key}) отключены. Пропуск отправки алерта.")
        return

    if is_alive:
        status_line = f"🟢 <b>Сессия WhatsApp:</b> Активна (аккаунт: +{acc_phone})" if acc_phone else "🟢 <b>Сессия WhatsApp:</b> Активна"
        action_line = f"💬 <a href=\"{APP_PUBLIC_URL}/crm\">Открыть диалог с клиентом в CRM</a>"
        alert_text = (
            f"⚠️ <b>Не удалось отправить сообщение клиенту в WhatsApp!{tenant_title}</b>\n\n"
            f"👤 <b>Клиент / Номер:</b> <code>+{clean_phone}</code>\n"
            f"{status_line}\n"
            f"💬 <b>Текст сообщения:</b>\n<i>\"{text}\"</i>\n\n"
            f"🚨 <b>Причина:</b> Ошибка отправки адресату ({clean_reason}).\n\n"
            f"{action_line}"
        )
    else:
        alert_text = (
            f"⚠️ <b>Не удалось отправить сообщение клиенту в WhatsApp!{tenant_title}</b>\n\n"
            f"👤 <b>Клиент / Номер:</b> <code>+{clean_phone}</code>\n"
            f"💬 <b>Текст сообщения:</b>\n<i>\"{text}\"</i>\n\n"
            f"🚨 <b>Причина:</b> Сессия WhatsApp отключена или не отвечает шлюз ({clean_reason}).\n\n"
            f"📱 <a href=\"{qr_url}\">Отсканируйте QR-код для возобновления работы WhatsApp</a>"
        )
    try:
        broadcast_telegram_alert(alert_text, business_type=b_key)
    except Exception as tg_err:
        logger.error(f"Ошибка отправки оповещения о недоставленном WhatsApp сообщении: {tg_err}")


async def async_send_whatsapp_message(chat_id: str, text: str, max_retries: int = 3, business_type: str = "gladkaya") -> dict:
    """
    Асинхронно отправляет текстовое сообщение в WhatsApp через httpx.AsyncClient.
    """
    b_key = _resolve_wa_tenant_key(business_type)
    provider = get_whatsapp_provider()
    text = convert_markdown_to_whatsapp(text)
    register_recent_bot_message(chat_id, text)

    if provider == "whatsapp-web":
        bridge_url = get_bridge_url(b_key)
        url = f"{bridge_url}/send-message"
        payload = {"chatId": chat_id, "message": text}
        import httpx
        async with httpx.AsyncClient(timeout=20.0) as client:
            for attempt in range(1, max_retries + 1):
                try:
                    logger.info(f"[WhatsApp Web {b_key}] Асинхронная отправка в {chat_id} (попытка {attempt}/{max_retries}): {text[:60]}...")
                    res = await client.post(url, json=payload, headers=_get_bridge_auth_headers(), timeout=20.0)
                    if res.status_code == 200:
                        res_data = res.json()
                        sent_id = res_data.get("idMessage")
                        if sent_id:
                            register_recent_bot_message(chat_id, text, id_message=sent_id)
                        logger.info(f"[WhatsApp Web {b_key}] Сообщение успешно отправлено в {chat_id}")
                        return res_data
                    else:
                        logger.error(f"[WhatsApp Web {b_key}] Ошибка отправки ({res.status_code}): {res.text}")
                        if attempt == max_retries:
                            notify_undelivered_whatsapp_message(chat_id, text, reason=f"Код {res.status_code}: {res.text[:100]}", business_type=b_key)
                        if attempt < max_retries:
                            await asyncio.sleep(0.5 * (2 ** (attempt - 1)))
                except httpx.ConnectError as e:
                    logger.warning(f"[WhatsApp Web {b_key}] Мост WhatsApp недоступен ({bridge_url}): {e}. Переключаемся в Mock.")
                    notify_undelivered_whatsapp_message(chat_id, text, reason=f"Мост недоступен ({e})", business_type=b_key)
                    break
                except Exception as e:
                    logger.warning(f"[WhatsApp Web {b_key}] Исключение при отправке (попытка {attempt}): {e}")
                    if attempt == max_retries:
                        logger.error(f"Все попытки отправки через WhatsApp Web ({b_key}) исчерпаны. Переключаемся в Mock.")
                        notify_undelivered_whatsapp_message(chat_id, text, reason=str(e), business_type=b_key)
                        break
                    await asyncio.sleep(0.5 * (2 ** (attempt - 1)))

    logger.info(f"[MOCK WhatsApp {b_key}] Имитация отправки в chat_id {chat_id}: {text}")
    return {"status": "mock", "chatId": chat_id, "business_type": b_key}


def send_whatsapp_message(chat_id: str, text: str, max_retries: int = 3, business_type: str = "gladkaya"):
    """
    Отправляет текстовое сообщение в WhatsApp через активный провайдер (WhatsApp Web Bridge / Mock).
    """
    b_key = _resolve_wa_tenant_key(business_type)
    provider = get_whatsapp_provider()
    text = convert_markdown_to_whatsapp(text)
    register_recent_bot_message(chat_id, text)
    
    # 1. ПРОВАЙДЕР WHATSAPP-WEB (Node.js Sidecar)
    if provider == "whatsapp-web":
        bridge_url = get_bridge_url(b_key)
        url = f"{bridge_url}/send-message"
        payload = {"chatId": chat_id, "message": text}
        for attempt in range(1, max_retries + 1):
            try:
                logger.info(f"[WhatsApp Web {b_key}] Отправка в {chat_id} (попытка {attempt}/{max_retries}): {text[:60]}...")
                res = requests.post(url, json=payload, headers=_get_bridge_auth_headers(), timeout=20)
                if res.status_code == 200:
                    res_data = res.json()
                    sent_id = res_data.get("idMessage")
                    if sent_id:
                        register_recent_bot_message(chat_id, text, id_message=sent_id)
                    logger.info(f"[WhatsApp Web {b_key}] Сообщение успешно отправлено в {chat_id}")
                    return res_data
                else:
                    logger.error(f"[WhatsApp Web {b_key}] Ошибка отправки ({res.status_code}): {res.text}")
                    if attempt == max_retries:
                        notify_undelivered_whatsapp_message(chat_id, text, reason=f"Код {res.status_code}: {res.text[:100]}", business_type=b_key)
                    if attempt < max_retries:
                        time.sleep(1)
            except requests.exceptions.ConnectionError as e:
                logger.warning(f"[WhatsApp Web {b_key}] Мост WhatsApp недоступен ({bridge_url}): {e}. Переключаемся в Mock.")
                notify_undelivered_whatsapp_message(chat_id, text, reason=f"Мост недоступен ({e})", business_type=b_key)
                break
            except Exception as e:
                logger.warning(f"[WhatsApp Web {b_key}] Исключение при отправке (попытка {attempt}): {e}")
                if attempt == max_retries:
                    logger.error(f"Все попытки отправки через WhatsApp Web ({b_key}) исчерпаны. Переключаемся в Mock.")
                    notify_undelivered_whatsapp_message(chat_id, text, reason=str(e), business_type=b_key)
                    break
                time.sleep(1)
        # Fallback на mock при ошибке
        provider = "mock"

    # 3. MOCK ПРОВАЙДЕР (Симуляция для тестов без ключей/моста)
    logger.info(f"[MOCK WhatsApp {b_key}] Имитация отправки в chat_id {chat_id}: {text}")
    return {"status": "mock", "chatId": chat_id, "business_type": b_key}


def normalize_whatsapp_chat_id(chat_id: str | None) -> str:
    """
    Приводит chat_id к каноническому формату WhatsApp:
    - Группы (@g.us), каналы (@newsletter) и рассылки (@broadcast) сохраняют свой суффикс
    - LID-аккаунты (например, 75179... или @lid, или длина без домена > 13) -> @lid
    - Обычные номера телефонов -> 79XXXXXXXXX@c.us
    """
    if not chat_id:
        return ""
    chat_id_str = str(chat_id).strip()
    if chat_id_str.endswith(("@g.us", "@newsletter", "@broadcast")):
        return chat_id_str
    digits_part = chat_id_str.split("@")[0]
    if chat_id_str.endswith("@lid") or digits_part.startswith("75179") or len(digits_part) > 13:
        return f"{digits_part}@lid"
    return f"{digits_part}@c.us"


def is_whatsapp_status_or_story(update: dict) -> bool:
    """
    Проверяет, является ли вебхук сторисом/статусом, групповым чатом (@g.us) или каналом (@newsletter),
    на которые персональный ИИ-администратор не должен отвечать.
    """
    sender_data = update.get("senderData", {}) or {}
    raw_chat_id = str(sender_data.get("chatId") or update.get("chatId") or "")
    sender_id = str(sender_data.get("sender") or "")
    message_data = update.get("messageData", {}) or {}
    type_message = message_data.get("typeMessage") or ""

    is_group_or_channel = (
        raw_chat_id.endswith("@g.us")
        or raw_chat_id.endswith("@newsletter")
        or sender_data.get("isGroup") is True
        or update.get("isGroup") is True
    )
    if is_group_or_channel:
        return True

    is_status_event = (
        "status@broadcast" in raw_chat_id or
        "status@broadcast" in sender_id or
        raw_chat_id.endswith("@broadcast") or
        type_message in ("statusMessage", "status_v3") or
        update.get("isStatus") is True or
        message_data.get("isStatus") is True or
        message_data.get("isStatusV3") is True
    )

    quoted_msg = message_data.get("quotedMessage") or {}
    is_quoted_status = (
        quoted_msg.get("isStatus") is True or
        quoted_msg.get("isStatusV3") is True or
        "status@broadcast" in str(quoted_msg.get("chatId", "")) or
        "status@broadcast" in str(quoted_msg.get("sender", ""))
    )

    return bool(is_status_event or is_quoted_status)


def extract_whatsapp_message_text(update: dict) -> str:
    """
    Извлекает обычный текст сообщения из вебхука WhatsApp.
    """
    message_data = update.get("messageData", {}) or {}
    type_message = message_data.get("typeMessage") or ""
    if type_message == "textMessage":
        return message_data.get("textMessageData", {}).get("textMessage", "").strip()
    elif type_message == "extendedTextMessage":
        return message_data.get("extendedTextMessageData", {}).get("text", "").strip()
    return ""


async def process_whatsapp_media_message(update: dict, chat_id: str, session_id: str, business_type: str = "gladkaya") -> tuple[str, dict | None]:
    """
    Обрабатывает аудио/фото сообщения (STT / Vision) или извлекает текст.
    Возвращает (extracted_text, early_return_response).
    Если early_return_response не None, обработка вебхука должна немедленно завершиться этим ответом.
    """
    from core.db.store import get_store
    target_store = get_store(business_type)

    message_data = update.get("messageData", {}) or {}
    type_message = message_data.get("typeMessage") or ""

    is_audio_msg = (
        type_message in ("audioMessage", "voiceMessage", "ptt", "audio") or
        bool(message_data.get("audioMessageData")) or
        (type_message == "fileMessage" and "audio" in str(message_data.get("fileMessageData", {}).get("mimeType", "")).lower())
    )
    is_image_msg = (
        type_message in ("imageMessage", "image", "photo") or
        bool(message_data.get("imageMessageData")) or
        (type_message == "fileMessage" and "image" in str(message_data.get("fileMessageData", {}).get("mimeType", "")).lower())
    )

    if is_audio_msg:
        audio_container = message_data.get("audioMessageData") or message_data.get("fileMessageData") or {}
        base64_data = audio_container.get("base64Data") or message_data.get("base64Data")
        download_url = audio_container.get("downloadUrl") or message_data.get("downloadUrl")
        mime_type = audio_container.get("mimeType") or audio_container.get("mimetype") or "audio/ogg; codecs=opus"

        audio_bytes = None
        if base64_data:
            try:
                import base64
                audio_bytes = base64.b64decode(base64_data)
            except Exception as b64_err:
                logger.error(f"[WhatsApp STT] Ошибка декодирования base64 аудио: {b64_err}")
        elif download_url:
            audio_bytes = await async_download_whatsapp_media(download_url)

        if audio_bytes:
            from services.stt_service import async_transcribe_audio
            logger.info(f"[WhatsApp STT] Распознавание голосового сообщения для {chat_id} (размер: {len(audio_bytes)} байт, tenant={business_type})...")
            transcribed = await async_transcribe_audio(audio_bytes, mime_type=mime_type, business_type=business_type)
            if transcribed and transcribed.strip():
                text = transcribed.strip()
                logger.info(f"🎤 [WhatsApp STT] Успешно распознано голосовое от {chat_id}: '{text}'")
                return text, None
            else:
                logger.warning(f"[WhatsApp STT] Не удалось распознать голосовое от {chat_id} (тишина или ошибка STT).")
                fallback_reply = "🎤 К сожалению, не удалось разобрать голосовое сообщение. Пожалуйста, напишите ваш вопрос текстом, и я с радостью помогу вам!"
                await async_send_whatsapp_message(chat_id, fallback_reply, business_type=business_type)
                session_messages = target_store.get_session_messages(session_id)
                session_messages.append({"role": "user", "text": "[Неразборчивое голосовое сообщение]"})
                session_messages.append({"role": "assistant", "text": fallback_reply})
                target_store.save_session_messages(session_id, session_messages)
                return "", {"status": "ok", "reason": "unrecognized_voice_notified"}
        else:
            logger.warning(f"[WhatsApp STT] Аудиоданные отсутствуют в сообщении от {chat_id}.")
            fallback_reply = "🎤 К сожалению, не удалось загрузить голосовое сообщение. Пожалуйста, напишите ваш вопрос текстом!"
            await async_send_whatsapp_message(chat_id, fallback_reply, business_type=business_type)
            return "", {"status": "ok", "reason": "audio_download_failed"}

    elif is_image_msg:
        image_container = message_data.get("imageMessageData") or message_data.get("fileMessageData") or {}
        base64_data = image_container.get("base64Data") or message_data.get("base64Data")
        download_url = image_container.get("downloadUrl") or message_data.get("downloadUrl")
        mime_type = image_container.get("mimeType") or image_container.get("mimetype") or "image/jpeg"
        caption = image_container.get("caption", "").strip() or message_data.get("caption", "").strip() or message_data.get("textMessageData", {}).get("textMessage", "").strip()

        image_bytes = None
        if base64_data:
            try:
                import base64
                image_bytes = base64.b64decode(base64_data)
            except Exception as b64_err:
                logger.error(f"[WhatsApp Vision] Ошибка декодирования base64 изображения: {b64_err}")
        elif download_url:
            image_bytes = await async_download_whatsapp_media(download_url)

        if image_bytes:
            from services.vision_service import async_describe_cosmetics_image
            logger.info(f"[WhatsApp Vision] Распознавание фото для {chat_id} (размер: {len(image_bytes)} байт)...")
            cosmetics_info = await async_describe_cosmetics_image(image_bytes, mime_type=mime_type)
            if cosmetics_info and cosmetics_info.strip():
                if caption:
                    text = f"[Клиент прислал фото средства:\n{cosmetics_info.strip()}]\nВопрос клиента: {caption}"
                else:
                    text = f"[Клиент прислал фото средства:\n{cosmetics_info.strip()}]\nКлиент интересуется: «Подскажите, пожалуйста, подойдет ли мне это средство и как его правильно применять в моем уходе?»"
                logger.info(f"📸 [WhatsApp Vision] Успешно распознано средство от {chat_id}")
                return text, None
            else:
                logger.warning(f"[WhatsApp Vision] Не удалось распознать косметику на фото от {chat_id}")
                if caption:
                    text = f"[Клиент прикрепил фото косметического средства, но этикетку разобрать не удалось]\nВопрос клиента: {caption}"
                    return text, None
                else:
                    fallback_reply = "📸 К сожалению, не удалось четко рассмотреть этикетку на фото. Пожалуйста, пришлите более четкий снимок флакона с названием или напишите название средства текстом, и я с радостью подскажу!"
                    await async_send_whatsapp_message(chat_id, fallback_reply, business_type=business_type)
                    session_messages = target_store.get_session_messages(session_id)
                    session_messages.append({"role": "user", "text": "[Неразборчивое фото средства]"})
                    session_messages.append({"role": "assistant", "text": fallback_reply})
                    target_store.save_session_messages(session_id, session_messages)
                    return "", {"status": "ok", "reason": "unrecognized_photo_notified"}
        else:
            if caption:
                return caption, None
            else:
                logger.warning(f"[WhatsApp Vision] Изображение отсутствует или не загрузилось от {chat_id}.")
                fallback_reply = "📸 К сожалению, не удалось загрузить фотографию. Пожалуйста, напишите ваш вопрос или название средства текстом!"
                await async_send_whatsapp_message(chat_id, fallback_reply, business_type=business_type)
                return "", {"status": "ok", "reason": "photo_download_failed"}

    # Текстовое сообщение
    text = extract_whatsapp_message_text(update)
    return text, None

