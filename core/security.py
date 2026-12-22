import os
import hmac
import hashlib
import time
import secrets
import logging
import base64
import json
from typing import Dict, List, Optional
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger("ai_admin")


def is_production_env() -> bool:
    """Возвращает True, если приложение запущено в production-окружении."""
    env = (os.getenv("APP_ENV") or os.getenv("ENV") or os.getenv("ENVIRONMENT") or "").strip().lower()
    return env in ("prod", "production")


ADMIN_API_KEY = os.getenv("ADMIN_API_KEY", "")
CRM_PASSWORD = os.getenv("CRM_PASSWORD", "")
SESSION_SECRET_KEY = os.getenv("SESSION_SECRET_KEY", "")
REDIS_URL = os.getenv("REDIS_URL", "")

if not CRM_PASSWORD:
    logger.warning(
        "CRM_PASSWORD не задан в переменных окружения (.env). "
        "Вход по глобальному паролю CRM будет недоступен. "
        "Задайте CRM_PASSWORD в .env для продакшена."
    )

if not SESSION_SECRET_KEY:
    if is_production_env():
        raise RuntimeError(
            "SESSION_SECRET_KEY не задан в переменных окружения (.env). "
            "В продакшене обязательно задайте SESSION_SECRET_KEY, иначе сессии будут небезопасны."
        )
    # Инициализация секретного ключа для сессий (авто-генерация при перезапуске сервера если не задан)
    SESSION_SECRET_KEY = secrets.token_hex(32)
    logger.warning(
        "SESSION_SECRET_KEY не найден в .env, сгенерирован временный ключ сессий. "
        "Все существующие сессии будут инвалидированы при перезапуске."
    )

# ── Redis client (ленивая инициализация) ─────────────────────────────────
_redis_client = None


def _get_redis_client():
    """Возвращает Redis-клиент или None, если Redis недоступен / не настроен."""
    global _redis_client
    if _redis_client:
        return _redis_client
    if not REDIS_URL:
        return None
    try:
        import redis as _redis

        client = _redis.Redis.from_url(REDIS_URL, decode_responses=True)
        client.ping()
        _redis_client = client
        logger.info(f"[Rate Limiting] Подключён к Redis: {REDIS_URL}")
        return client
    except Exception as e:
        logger.warning(
            f"[Rate Limiting] Redis недоступен ({e}), используется in-memory фолбэк."
        )
        _redis_client = None
        return None


# ── Rate limiting backends ──────────────────────────────────────────────

# In-memory fallbacks (используются когда Redis недоступен)
_failed_login_attempts: Dict[str, List[float]] = {}
_rate_limit_buckets: Dict[str, Dict[str, List[float]]] = {}


def _redis_sliding_check(
    bucket: str, key: str, max_requests: int, window_seconds: int
):
    """Sliding-window rate limit через Redis sorted set.
    Возвращает True/False или None, если Redis недоступен.
    """
    r = _get_redis_client()
    if r is None:
        return None
    try:
        now = time.time()
        window_start = now - window_seconds
        rkey = f"ratelimit:{bucket}:{key}"
        r.zremrangebyscore(rkey, 0, window_start)
        current = r.zcard(rkey)
        if current >= max_requests:
            return False
        r.zadd(rkey, {str(now): now})
        r.expire(rkey, window_seconds + 10)
        return True
    except Exception as e:
        logger.warning(f"[Rate Limiting] Ошибка Redis (sliding check): {e}")
        return None


def _redis_login_attempt_check(ip: str, max_attempts: int, window_seconds: int):
    """Проверка лимита неудачных попыток входа через Redis sorted set."""
    r = _get_redis_client()
    if r is None:
        return None
    try:
        now = time.time()
        window_start = now - window_seconds
        rkey = f"login_attempts:{ip}"
        r.zremrangebyscore(rkey, 0, window_start)
        current = r.zcard(rkey)
        return current >= max_attempts
    except Exception as e:
        logger.warning(f"[Rate Limiting] Ошибка Redis (login check): {e}")
        return None


def _redis_record_login_attempt(ip: str, window_seconds: int) -> None:
    """Регистрация неудачной попытки входа через Redis sorted set с TTL."""
    r = _get_redis_client()
    if r is None:
        return
    try:
        now = time.time()
        rkey = f"login_attempts:{ip}"
        r.zadd(rkey, {str(now): now})
        r.expire(rkey, window_seconds + 10)
    except Exception as e:
        logger.warning(f"[Rate Limiting] Ошибка Redis (record attempt): {e}")


def check_and_record_rate_limit(
    bucket: str,
    key: str,
    max_requests: int = 20,
    window_seconds: int = 60,
) -> bool:
    """
    Sliding-window rate limiter.
    Приоритет: Redis (распределённо, survives restart) → in-memory фолбэк.
    Возвращает True, если запрос разрешён (и регистрирует его), False — если лимит исчерпан.
    """
    redis_result = _redis_sliding_check(bucket, key, max_requests, window_seconds)
    if redis_result is not None:
        return redis_result

    # In-memory fallback
    now = time.time()
    bucket_map = _rate_limit_buckets.setdefault(bucket, {})
    timestamps = [t for t in bucket_map.get(key, []) if now - t < window_seconds]
    if len(timestamps) >= max_requests:
        bucket_map[key] = timestamps
        return False
    timestamps.append(now)
    bucket_map[key] = timestamps
    return True


def is_rate_limited(ip: str, max_attempts: int = 5, window_seconds: int = 60) -> bool:
    """Проверяет, превысил ли IP лимит неудачных попыток входа."""
    redis_result = _redis_login_attempt_check(ip, max_attempts, window_seconds)
    if redis_result is not None:
        return redis_result

    # In-memory fallback
    now = time.time()
    attempts = _failed_login_attempts.get(ip, [])
    valid_attempts = [t for t in attempts if now - t < window_seconds]
    _failed_login_attempts[ip] = valid_attempts
    return len(valid_attempts) >= max_attempts

def record_failed_attempt(ip: str):
    """Регистрирует неудачную попытку входа для IP."""
    _redis_record_login_attempt(ip, window_seconds=60)

    # In-memory fallback (duplicate write для консистентности при фолбэке)
    now = time.time()
    if ip not in _failed_login_attempts:
        _failed_login_attempts[ip] = []
    _failed_login_attempts[ip].append(now)

def hash_password(password: str, salt: bytes = None) -> str:
    """Хеширование паролей PBKDF2-SHA256."""
    if salt is None:
        salt = os.urandom(16)
    key = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt, 100000)
    return f"pbkdf2_sha256$100000${salt.hex()}${key.hex()}"

def verify_hashed_password(password: str, hashed_password: str) -> bool:
    """Проверяет соответствие пароля PBKDF2-SHA256 хешу (plaintext-пароли запрещены)."""
    if not hashed_password or not hashed_password.startswith("pbkdf2_sha256$"):
        return False
    try:
        _, iterations_str, salt_hex, key_hex = hashed_password.split("$")
        iterations = int(iterations_str)
        salt = bytes.fromhex(salt_hex)
        expected_key = bytes.fromhex(key_hex)
        key = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt, iterations)
        return hmac.compare_digest(key, expected_key)
    except Exception as e:
        logger.warning(f"Ошибка проверки хеша пароля: {e}")
        return False

def _hmac_sign_token(purpose: str, b64_payload: str) -> str:
    """Подписывает токен с доменным разделением ключа и префикса по purpose."""
    derived_key = hmac.new(
        SESSION_SECRET_KEY.encode(),
        f"aida-token-key:{purpose}".encode(),
        hashlib.sha256,
    ).digest()
    return hmac.new(
        derived_key,
        f"{purpose}.{b64_payload}".encode(),
        hashlib.sha256,
    ).hexdigest()


def create_session_token(user_id: int, username: str, role: str = "master", ttl_seconds: int = 86400, business_type: Optional[str] = None) -> str:
    """Создает HMAC-подписанный токен сессии с информацией о пользователе."""
    expiry = int(time.time()) + ttl_seconds
    data = {
        "purpose": "crm_session",
        "user_id": user_id,
        "username": username,
        "role": role,
        "exp": expiry,
    }
    if business_type:
        data["business_type"] = business_type
    payload = json.dumps(data)
    b64_payload = base64.urlsafe_b64encode(payload.encode()).decode()
    signature = _hmac_sign_token("crm_session", b64_payload)
    return f"{b64_payload}.{signature}"

def verify_session_token(token: str) -> Optional[dict]:
    """Проверяет токен сессии CRM (строго purpose='crm_session') и возвращает payload пользователя."""
    if not token or "." not in token:
        return None
    try:
        b64_payload, signature = token.split(".", 1)
        expected_signature = _hmac_sign_token("crm_session", b64_payload)

        if not hmac.compare_digest(signature, expected_signature):
            return None

        payload_bytes = base64.urlsafe_b64decode(b64_payload.encode())
        payload = json.loads(payload_bytes.decode())

        if not isinstance(payload, dict):
            return None
        if payload.get("purpose") != "crm_session":
            return None
        if payload.get("user_id") is None:
            return None
        username = payload.get("username")
        if not isinstance(username, str) or not username.strip():
            return None
        if time.time() > payload.get("exp", 0):
            return None

        return payload
    except Exception as e:
        logger.warning(f"Ошибка проверки токена сессии: {e}")
        return None

def create_web_chat_token(
    session_id: str,
    business_type: str,
    ttl_seconds: int = 86400 * 7,
) -> str:
    """Создаёт HMAC-подписанный токен для анонимной веб-сессии чата с префиксом web_."""
    if not session_id or not session_id.startswith("web_"):
        raise ValueError("Web chat session_id must start with 'web_'")
    expiry = int(time.time()) + ttl_seconds
    data = {
        "purpose": "web_chat",
        "sid": session_id,
        "bt": business_type,
        "exp": expiry,
    }
    payload = json.dumps(data, separators=(",", ":"))
    b64_payload = base64.urlsafe_b64encode(payload.encode()).decode()
    signature = _hmac_sign_token("web_chat", b64_payload)
    return f"{b64_payload}.{signature}"


def verify_web_chat_token(token: Optional[str]) -> Optional[dict]:
    """Проверяет подписанный токен веб-сессии чата и гарантирует префикс web_."""
    if not token or "." not in token:
        return None
    try:
        b64_payload, signature = token.split(".", 1)
        expected_signature = _hmac_sign_token("web_chat", b64_payload)
        if not hmac.compare_digest(signature, expected_signature):
            return None

        payload_bytes = base64.urlsafe_b64decode(b64_payload.encode())
        payload = json.loads(payload_bytes.decode())

        if payload.get("purpose") != "web_chat":
            return None
        if time.time() > payload.get("exp", 0):
            return None

        sid = payload.get("sid")
        bt = payload.get("bt")
        if not isinstance(sid, str) or not sid.startswith("web_") or not isinstance(bt, str) or not bt:
            return None

        return {"session_id": sid, "business_type": bt, "exp": payload.get("exp")}
    except Exception as e:
        logger.warning(f"Ошибка проверки токена веб-сессии чата: {e}")
        return None


def create_max_qr_token(tenant: str, ttl_seconds: int = 86400) -> str:
    """Создаёт HMAC-подписанный токен доступа к странице и API привязки MAX QR."""
    clean_tenant = (tenant or "").strip().lower()
    if not clean_tenant:
        raise ValueError("Tenant slug must not be empty")
    expiry = int(time.time()) + int(ttl_seconds)
    data = {
        "purpose": "max_qr",
        "tenant": clean_tenant,
        "exp": expiry,
    }
    payload = json.dumps(data, separators=(",", ":"))
    b64_payload = base64.urlsafe_b64encode(payload.encode()).decode()
    signature = _hmac_sign_token("max_qr", b64_payload)
    return f"{b64_payload}.{signature}"


def verify_max_qr_token(
    token: Optional[str],
    expected_tenant: Optional[str] = None,
) -> Optional[dict]:
    """Проверяет подписанный токен доступа к MAX QR и при необходимости сверяет тенанта."""
    if not token or "." not in token:
        return None
    try:
        b64_payload, signature = token.split(".", 1)
        expected_signature = _hmac_sign_token("max_qr", b64_payload)
        if not hmac.compare_digest(signature, expected_signature):
            return None

        payload_bytes = base64.urlsafe_b64decode(b64_payload.encode())
        payload = json.loads(payload_bytes.decode())

        if payload.get("purpose") != "max_qr":
            return None
        if time.time() > payload.get("exp", 0):
            return None

        tenant = payload.get("tenant")
        if not isinstance(tenant, str) or not tenant.strip():
            return None
        clean_tenant = tenant.strip().lower()
        if expected_tenant is not None and clean_tenant != expected_tenant.strip().lower():
            return None

        return {"tenant": clean_tenant, "exp": payload.get("exp")}
    except Exception as e:
        logger.warning(f"Ошибка проверки токена MAX QR: {e}")
        return None


def create_max_notify_bind_token(tenant: str, ttl_seconds: int = 900) -> str:
    """Создаёт компактный одноразовый HMAC-подписанный токен (<=80 символов для диплинка MAX <=128)."""
    clean_tenant = (tenant or "").strip().lower()
    if not clean_tenant:
        raise ValueError("Tenant slug must not be empty")
    expiry = int(time.time()) + int(ttl_seconds)
    compact = f"{clean_tenant}:{expiry:x}:{secrets.token_hex(4)}"
    b64_payload = base64.urlsafe_b64encode(compact.encode()).decode().rstrip("=")
    sig = _hmac_sign_token("max_notify_bind", b64_payload)[:24]
    return f"bind_{b64_payload}_{sig}"


def verify_max_notify_bind_token(token: Optional[str]) -> Optional[dict]:
    """Проверяет одноразовый подписанный токен привязки к боту оповещений MAX (compact v2 и legacy JSON)."""
    raw = (token or "").strip()
    if not raw.startswith("bind_"):
        return None
    body = raw[5:]
    if "_" not in body:
        return None
    try:
        b64_payload, signature = body.rsplit("_", 1)
        if not b64_payload or not signature:
            return None
        full_sig = _hmac_sign_token("max_notify_bind", b64_payload)
        padded = b64_payload + "=" * (-len(b64_payload) % 4)
        decoded_str = base64.urlsafe_b64decode(padded.encode()).decode()

        # Compact v2 format: "<tenant>:<exp_hex>:<nonce_hex>" (24-char HMAC prefix)
        if not decoded_str.startswith("{"):
            if not hmac.compare_digest(signature, full_sig[:24]):
                return None
            parts = decoded_str.split(":")
            if len(parts) != 3:
                return None
            tenant, exp_hex, nonce = parts
            exp = int(exp_hex, 16)
            if time.time() > exp:
                return None
            if not tenant.strip() or not nonce.strip():
                return None
            return {"tenant": tenant.strip().lower(), "exp": exp, "nonce": nonce.strip()}

        # Legacy v1 JSON format (32-char HMAC prefix)
        if not hmac.compare_digest(signature, full_sig[:32]):
            return None
        payload = json.loads(decoded_str)
        if not isinstance(payload, dict):
            return None
        if payload.get("purpose") != "max_notify_bind":
            return None
        exp = payload.get("exp", 0)
        if time.time() > exp:
            return None
        tenant = payload.get("t")
        nonce = payload.get("n")
        if not isinstance(tenant, str) or not tenant.strip():
            return None
        if not isinstance(nonce, str) or not nonce.strip():
            return None
        return {"tenant": tenant.strip().lower(), "exp": int(exp), "nonce": nonce.strip()}
    except Exception as e:
        logger.warning(f"Ошибка проверки токена привязки MAX Notify: {e}")
        return None


def verify_password(password: str) -> bool:
    """Безопасная проверка глоабльного пароля CRM (legacy)."""
    if not CRM_PASSWORD:
        return False
    return hmac.compare_digest(password, CRM_PASSWORD)


# ─── CSRF (double-submit cookie) ──────────────────────────────────────────

def generate_csrf_token() -> str:
    """Генерирует криптостойкий CSRF-токен."""
    return secrets.token_urlsafe(32)


def verify_csrf_token(provided: str | None, cookie_value: str | None) -> bool:
    """
    Проверяет CSRF-токен по принципу double-submit cookie.
    Возвращает True, если предоставленный токен совпадает со значением из куки.
    """
    if not provided or not cookie_value:
        return False
    return hmac.compare_digest(provided, cookie_value)

def __getattr__(name: str):
    """Обеспечивает обратную совместимость для веб-зависимостей, перенесенных в api.dependencies."""
    if name in ("verify_admin_key", "verify_crm_auth"):
        import api.dependencies as deps
        return getattr(deps, name)
    raise AttributeError(f"module '{__name__}' has no attribute '{name}'")


