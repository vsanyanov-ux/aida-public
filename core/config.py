import os
from dotenv import load_dotenv

load_dotenv()

# Настройки AI Tunnel (STT Whisper & DeepSeek)
AITUNNEL_API_KEY = os.getenv("AITUNNEL_API_KEY") or os.getenv("DEEPSEEK_API_KEY", "")
AITUNNEL_BASE_URL = os.getenv("AITUNNEL_BASE_URL", "https://api.aitunnel.ru/v1").rstrip("/")

# Настройки API Yandex
YANDEX_API_KEY = os.getenv("YANDEX_API_KEY", "")
YANDEX_FOLDER_ID = os.getenv("YANDEX_FOLDER_ID", "")

# Настройки Telegram
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_BOT_BUSINESS_TYPE = os.getenv("TELEGRAM_BOT_BUSINESS_TYPE", "gladkaya")

def get_telegram_token(business_type: str) -> str:
    """Возвращает токен Telegram-бота для конкретного типа бизнеса.
    Для изолированных тенантов (например, 'test') НИКОГДА не делает фолбек на общий токен
    Гладкой/Формы: берет только настройку из своей БД или TELEGRAM_BOT_TOKEN_<TENANT>.
    """
    if not business_type:
        business_type = TELEGRAM_BOT_BUSINESS_TYPE

    from core.tenant import resolve_business_type, is_strictly_isolated_tenant
    resolved = resolve_business_type(business_type=business_type)
    raw_lower = str(business_type).lower().strip()
    is_isolated = is_strictly_isolated_tenant(resolved) or is_strictly_isolated_tenant(raw_lower)

    # 1. Проверяем динамический токен в изолированной БД тенанта (настроенный через ЛК)
    try:
        from core.db.store import get_store
        db_token = (get_store(resolved).get_setting("telegram_bot_token", "") or "").strip()
        if db_token:
            return db_token
    except Exception:
        pass

    # 2. Проверяем переменную окружения вида TELEGRAM_BOT_TOKEN_<TENANT>
    b_upper = resolved.upper()
    token = (os.getenv(f"TELEGRAM_BOT_TOKEN_{b_upper}") or "").strip()
    if not token and raw_lower.upper() != b_upper:
        token = (os.getenv(f"TELEGRAM_BOT_TOKEN_{raw_lower.upper()}") or "").strip()

    # Строго изолированный тенант НЕ может использовать дефолтный/чужой бот
    if is_isolated:
        return token

    if not token and b_upper in ("SALON", "GLADKAYA", "FORMA"):
        token = os.getenv("TELEGRAM_BOT_TOKEN_GLADKAYA") or os.getenv("TELEGRAM_BOT_TOKEN_SALON") or os.getenv("TELEGRAM_BOT_TOKEN_FORMA")

    return token or TELEGRAM_BOT_TOKEN

# Настройки MaxBot
MAXBOT_TOKEN = os.getenv("MAXBOT_TOKEN", "")
MAXBOT_BOT_NAME = os.getenv("MAXBOT_BOT_NAME", "id614312877742_bot")
MAXBOT_BUSINESS_TYPE = os.getenv("MAXBOT_BUSINESS_TYPE", "gladkaya")

MAX_NOTIFY_BOT_TOKEN = os.getenv("MAX_NOTIFY_BOT_TOKEN", "").strip()
MAX_NOTIFY_BOT_NAME = os.getenv("MAX_NOTIFY_BOT_NAME", "se15084870_1_bot").strip()


def get_max_notify_token() -> str:
    """Возвращает токен общего бота оповещений мастеров в MAX."""
    return (os.getenv("MAX_NOTIFY_BOT_TOKEN") or MAX_NOTIFY_BOT_TOKEN).strip()


def get_max_notify_bot_name() -> str:
    """Возвращает юзернейм общего бота оповещений мастеров в MAX."""
    return (os.getenv("MAX_NOTIFY_BOT_NAME") or MAX_NOTIFY_BOT_NAME).strip()


def get_admin_max_chat_ids(business_type: str = None) -> list:
    """
    Возвращает список user_id / chat_id в MAX для отправки операционных уведомлений мастеру.
    Проверяет настройки БД тенанта (max_admin_chat_ids) -> ENV переменные.
    """
    if not business_type:
        business_type = "gladkaya"
    from core.tenant import resolve_business_type
    resolved = resolve_business_type(business_type=business_type)

    try:
        from core.db.store import get_store
        db_raw = (get_store(resolved).get_setting("max_admin_chat_ids", "") or "").strip()
        if db_raw:
            parts = [p.strip() for p in db_raw.replace(";", ",").split(",") if p.strip()]
            if parts:
                return parts
    except Exception:
        pass

    b_upper = resolved.upper()
    env_raw = os.getenv(f"MAX_ADMIN_USER_IDS_{b_upper}") or os.getenv(f"MAX_ADMIN_CHAT_IDS_{b_upper}") or os.getenv("MAX_ADMIN_USER_IDS", "")
    if env_raw:
        return [p.strip() for p in env_raw.replace(";", ",").split(",") if p.strip()]

    return []

def get_maxbot_token(business_type: str) -> str:
    """Возвращает токен MaxBot для конкретного тенанта (DB -> ENV -> global для non-isolated)."""
    if not business_type:
        business_type = MAXBOT_BUSINESS_TYPE

    from core.tenant import resolve_business_type, is_strictly_isolated_tenant
    resolved = resolve_business_type(business_type=business_type)
    raw_lower = str(business_type).lower().strip()
    is_isolated = is_strictly_isolated_tenant(resolved) or is_strictly_isolated_tenant(raw_lower)

    try:
        from core.db.store import get_store
        db_token = (get_store(resolved).get_setting("maxbot_token", "") or "").strip()
        if db_token:
            return db_token
    except Exception:
        pass

    b_upper = resolved.upper()
    token = (os.getenv(f"MAXBOT_TOKEN_{b_upper}") or "").strip()
    if not token and raw_lower.upper() != b_upper:
        token = (os.getenv(f"MAXBOT_TOKEN_{raw_lower.upper()}") or "").strip()

    if is_isolated:
        return token

    if not token and b_upper in ("SALON", "GLADKAYA", "FORMA"):
        token = os.getenv("MAXBOT_TOKEN_GLADKAYA") or os.getenv("MAXBOT_TOKEN_SALON") or os.getenv("MAXBOT_TOKEN_FORMA")

    return token or MAXBOT_TOKEN


def get_maxbot_bot_name(business_type: str) -> str:
    """Возвращает имя/ID бота MaxBot для конкретного бизнеса."""
    if not business_type:
        business_type = "gladkaya"
    from core.tenant import resolve_business_type
    resolved = resolve_business_type(business_type=business_type)
    try:
        from core.db.store import get_store
        db_name = (get_store(resolved).get_setting("maxbot_bot_name", "") or "").strip()
        if db_name:
            return db_name
    except Exception:
        pass
    b_upper = resolved.upper()
    return os.getenv(f"MAXBOT_BOT_NAME_{b_upper}", os.getenv(f"MAXBOT_BOT_NAME_{str(business_type).upper()}", MAXBOT_BOT_NAME))

# Настройки AlfaCRM
ALFACRM_HOSTNAME = os.getenv("ALFACRM_HOSTNAME", "")
ALFACRM_EMAIL = os.getenv("ALFACRM_EMAIL", "")
ALFACRM_API_KEY = os.getenv("ALFACRM_API_KEY", "")
ALFACRM_BRANCH_ID = int(os.getenv("ALFACRM_BRANCH_ID", "1") or "1")

# lead_source_id может быть не указан
lead_source_str = os.getenv("ALFACRM_LEAD_SOURCE_ID", "")
ALFACRM_LEAD_SOURCE_ID = int(lead_source_str) if lead_source_str.strip().isdigit() else None

maxbot_source_str = os.getenv("ALFACRM_LEAD_SOURCE_ID_MAXBOT", "")
ALFACRM_LEAD_SOURCE_ID_MAXBOT = int(maxbot_source_str) if maxbot_source_str.strip().isdigit() else None

# Booking max concurrent lessons
MAX_CONCURRENT_LESSONS = int(os.getenv("MAX_CONCURRENT_LESSONS", "1") or "1")

# Настройки Bitrix24
BITRIX24_WEBHOOK_URL = os.getenv("BITRIX24_WEBHOOK_URL", "")

# Настройки публичного виджета YClients (чтение свободных слотов без Partner Token)
YCLIENTS_SLOTS_ENABLED = os.getenv("YCLIENTS_SLOTS_ENABLED", "false").strip().lower() in ("1", "true", "yes")
YCLIENTS_LOCATION_ID = int(os.getenv("YCLIENTS_LOCATION_ID", "0") or "0")
YCLIENTS_STAFF_ID = int(os.getenv("YCLIENTS_STAFF_ID", "0") or "0")
YCLIENTS_SERVICE_ID = int(os.getenv("YCLIENTS_SERVICE_ID", "0") or "0")
YCLIENTS_WIDGET_ORIGIN = os.getenv("YCLIENTS_WIDGET_ORIGIN", "https://n583295.yclients.ru").strip().rstrip("/")
YCLIENTS_WIDGET_BEARER = os.getenv("YCLIENTS_WIDGET_BEARER", "").strip()
YCLIENTS_BUSINESS_TYPES = tuple(
    b.strip().lower()
    for b in os.getenv("YCLIENTS_BUSINESS_TYPES", "gladkaya").replace(";", ",").split(",")
    if b.strip()
)
YCLIENTS_SLOTS_CACHE_TTL = int(os.getenv("YCLIENTS_SLOTS_CACHE_TTL", "120") or "120")

# Настройки алертинга Composite Quality Gate
QUALITY_GATE_ALERT_THRESHOLD = float(os.getenv("QUALITY_GATE_ALERT_THRESHOLD", "85.0"))
PILLAR_ALERT_THRESHOLD = float(os.getenv("PILLAR_ALERT_THRESHOLD", "80.0"))
QUALITY_ALERT_WEBHOOK_URL = os.getenv("QUALITY_ALERT_WEBHOOK_URL", "")
QUALITY_ALERT_COOLDOWN_HOURS = int(os.getenv("QUALITY_ALERT_COOLDOWN_HOURS", "6"))

# Публичный URL приложения для внешних ссылок и вебхуков (сканирование QR, CRM)
APP_PUBLIC_URL = os.getenv(
    "APP_PUBLIC_URL", 
    os.getenv("CRM_PUBLIC_URL", os.getenv("PUBLIC_URL", "https://aida-platform.ru"))
).rstrip("/")

def _parse_telegram_chat_ids(raw_sources: list) -> list:
    """Разбирает список уникальных Telegram chat_id (int/str) из строк с разделителями."""
    chat_ids = []
    for raw in raw_sources:
        if not raw:
            continue
        parts = [p.strip() for p in str(raw).replace(";", ",").split(",") if p.strip()]
        for part in parts:
            if not part:
                continue
            val = int(part) if part.lstrip("-").isdigit() else part
            if val not in chat_ids:
                chat_ids.append(val)
    return chat_ids


def _get_isolated_tenant_chat_ids(business_type: str) -> list:
    """Возвращает chat_id ТОЛЬКО для изолированного тенанта (без глобальных админов Гладкой/Формы)."""
    from core.tenant import resolve_business_type
    b_key = resolve_business_type(business_type=business_type)
    b_upper = b_key.upper()

    try:
        from core.db.store import get_store
        db_raw = (get_store(b_key).get_setting("telegram_admin_chat_ids", "") or "").strip()
        if db_raw:
            parsed_db = _parse_telegram_chat_ids([db_raw])
            if parsed_db:
                return parsed_db
    except Exception:
        pass

    env_ids = _parse_telegram_chat_ids([
        os.getenv(f"TELEGRAM_ADMIN_CHAT_ID_{b_upper}", ""),
        os.getenv(f"TELEGRAM_ALERT_CHAT_IDS_{b_upper}", ""),
    ])
    if env_ids:
        return env_ids

    # Безопасный фолбек только на ID разработчика (без TELEGRAM_ADMIN_CHAT_ID)
    return _parse_telegram_chat_ids([
        os.getenv("TELEGRAM_DEV_CHAT_ID", ""),
        os.getenv("TELEGRAM_DEVELOPER_CHAT_ID", ""),
    ])


# Получатели алертов и критических уведомлений (администраторы и разработчики)
def get_alert_telegram_chat_ids(business_type: str = None) -> list:
    """
    Возвращает список уникальных chat_id (int/str) для рассылки системных алертов:
    отвал сессии WhatsApp/MAX, критические ошибки, уведомления админу.
    Для изолированных тенантов (например, 'test') исключает глобальных админов других бизнесов.
    """
    if business_type:
        from core.tenant import is_strictly_isolated_tenant, resolve_business_type
        resolved = resolve_business_type(business_type=business_type)
        if is_strictly_isolated_tenant(resolved):
            return _get_isolated_tenant_chat_ids(resolved)

    raw_sources = [
        os.getenv("TELEGRAM_ADMIN_CHAT_ID", ""),
        os.getenv("TELEGRAM_DEV_CHAT_ID", ""),
        os.getenv("TELEGRAM_DEVELOPER_CHAT_ID", ""),
        os.getenv("TELEGRAM_ALERT_CHAT_IDS", ""),
    ]
    return _parse_telegram_chat_ids(raw_sources)


def get_admin_telegram_chat_ids(business_type: str = None) -> list:
    """
    Возвращает список уникальных chat_id (int/str) для рассылки операционных уведомлений администраторам/мастерам:
    новые заказы, записи, запросы связи с человеком [TRANSFER_TO_HUMAN], отмены, переводы в паузу.
    Для изолированных тенантов (например, 'test') исключает глобальных админов других бизнесов.
    """
    if business_type:
        from core.tenant import is_strictly_isolated_tenant, resolve_business_type
        resolved = resolve_business_type(business_type=business_type)
        if is_strictly_isolated_tenant(resolved):
            return _get_isolated_tenant_chat_ids(resolved)

    raw_sources = [
        os.getenv("TELEGRAM_ADMIN_CHAT_ID", ""),
        os.getenv("TELEGRAM_ALERT_CHAT_IDS", ""),
    ]
    return _parse_telegram_chat_ids(raw_sources)


