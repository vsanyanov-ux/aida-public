from fastapi import APIRouter, Response, Request, HTTPException, Cookie, Depends
from pydantic import BaseModel
import logging

from api.dependencies import verify_admin_key, is_production_env
from core.security import (
    verify_hashed_password,
    hash_password,
    create_session_token,
    verify_session_token,
    is_rate_limited,
    record_failed_attempt,
    generate_csrf_token,
)
from core.audit import record_audit_event
from database import store, gladkaya_store, test_store, get_store, ensure_test_tenant_user
from core.tenant import get_all_tenants, get_tenant_ui_config, resolve_business_type, resolve_tenant_from_username
import os

logger = logging.getLogger("ai_admin")
router = APIRouter()

ALIAS_MAP = {
    "gladkaya": "gladkaya",
    "гладкая": "gladkaya",
    "татьяна": "gladkaya",
    "tatiana": "gladkaya",
    "тест": "test",
    "test_max": "test",
}


def _iter_tenant_stores():
    """Возвращает пары (tenant_slug, SQLiteStore) для всех зарегистрированных тенантов без дублей БД."""
    seen_dbs = set()
    pairs = []
    tenants = get_all_tenants()
    for slug in tenants:
        try:
            s = get_store(slug)
            db_key = os.path.normpath(getattr(getattr(s, "db", None), "db_path", slug))
            if db_key not in seen_dbs:
                seen_dbs.add(db_key)
                pairs.append((slug, s))
        except Exception:
            continue
    return pairs


_WEAK_ADMIN_PASSWORDS = frozenset({
    "admin",
    "password",
    "123456",
    "12345678",
    "qwerty",
    "your_admin_password_here",
    "replace_with_strong_admin_password",
})


def _get_configured_admin_password() -> str:
    """Возвращает настроенный в .env пароль администратора или пустую строку, если он не задан/дефолтный."""
    raw = (os.getenv("ADMIN_CRM_PASSWORD") or os.getenv("ADMIN_PASSWORD") or "").strip()
    if not raw or raw.lower() in _WEAK_ADMIN_PASSWORDS:
        return ""
    return raw


def find_user_by_username(username: str):
    """Ищет пользователя во всех изолированных базах данных (включая кастомные тенанты) с поддержкой алиасов."""
    if not username:
        return None
    
    clean_u = username.strip()
    u_lower = clean_u.lower()

    # Встроенный аккаунт администратора доступен только при явно заданном стойком пароле в .env
    if u_lower == "admin":
        admin_pwd = _get_configured_admin_password()
        if not admin_pwd:
            logger.error(
                "[Security] Попытка входа под встроенным аккаунтом 'admin' отклонена: "
                "ADMIN_CRM_PASSWORD не задан или использует небезопасное значение по умолчанию."
            )
            return None
        return {
            "id": 99999,
            "username": "admin",
            "full_name": "Главный Администратор",
            "role": "admin",
            "phone": "",
            "salon_address": "",
            "_tenant_slug": "gladkaya",
            "password_hash": hash_password(admin_pwd),
        }
    
    candidates = [clean_u]
    if u_lower in ALIAS_MAP and ALIAS_MAP[u_lower] not in candidates:
        candidates.append(ALIAS_MAP[u_lower])

    # Если логин сопоставим с конкретным тенантом — сначала ищем именно в его БД
    preferred_slug = resolve_tenant_from_username(clean_u)
    store_pairs = _iter_tenant_stores()
    if preferred_slug:
        store_pairs.sort(key=lambda pair: 0 if pair[0] == preferred_slug else 1)

    for cand in candidates:
        for slug, s in store_pairs:
            try:
                user = s.get_user_by_username(cand)
                if user:
                    user["_tenant_slug"] = slug
                    return user
            except Exception:
                continue
                
    # Fallback на crm.db (если существует)
    if os.path.exists("crm.db"):
        try:
            from database import SQLiteStore
            legacy_store = SQLiteStore("crm.db")
            for cand in candidates:
                user = legacy_store.get_user_by_username(cand)
                if user:
                    return user
        except Exception as e:
            logger.debug(f"Ошибка поиска пользователя в legacy crm.db: {e}")
            
    return None

def find_user_by_id(user_id: int, username: str = None):
    """Ищет пользователя по ID или имени во всех базах данных."""
    if (username and username.strip().lower() == "admin") or user_id == 99999:
        return find_user_by_username("admin")
    if username:
        user = find_user_by_username(username)
        if user:
            return user
    for slug, s in _iter_tenant_stores():
        try:
            user = s.get_user_by_id(user_id)
            if user:
                user["_tenant_slug"] = slug
                return user
        except Exception:
            continue
    if os.path.exists("crm.db"):
        try:
            from database import SQLiteStore
            user = SQLiteStore("crm.db").get_user_by_id(user_id)
            if user:
                return user
        except Exception as e:
            logger.debug(f"Ошибка поиска пользователя по ID в legacy crm.db: {e}")
    return None

class LoginRequest(BaseModel):
    username: str
    password: str

class RegisterRequest(BaseModel):
    username: str
    password: str
    full_name: str = ""
    phone: str = ""
    salon_address: str = ""
    business_type: str | None = None

@router.post("/auth/login")
async def login(req: LoginRequest, request: Request, response: Response):
    client_ip = request.client.host if request.client else "unknown"
    clean_u = req.username.strip().lower()
    user_rate_key = f"{client_ip}:{clean_u}"

    if is_rate_limited(user_rate_key, max_attempts=5) or is_rate_limited(client_ip, max_attempts=30):
        logger.warning(f"Превышен лимит попыток входа для '{clean_u}' с IP: {client_ip}")
        raise HTTPException(
            status_code=429,
            detail="Слишком много неверных попыток входа. Попробуйте повторить через 1 минуту."
        )

    # Поиск пользователя в БД по всем изолированным тенантам
    user = find_user_by_username(req.username)
    is_admin = clean_u == "admin"
    admin_env_pass = _get_configured_admin_password()

    password_ok = False
    if is_admin:
        import hmac
        if admin_env_pass and hmac.compare_digest(req.password, admin_env_pass):
            password_ok = True
        elif user and user.get("password_hash") and verify_hashed_password(req.password, user.get("password_hash", "")):
            password_ok = True
    else:
        if user and user.get("password_hash"):
            password_ok = verify_hashed_password(req.password, user.get("password_hash", ""))

    if not user or not password_ok:
        record_failed_attempt(user_rate_key)
        record_failed_attempt(client_ip)
        record_audit_event(
            business_type=user.get("_tenant_slug") if user else None,
            current_user={"username": req.username, "role": "anonymous"},
            action="auth.login_fail",
            target_type="user",
            target_id=req.username,
            request=request,
            status_code=401,
        )
        logger.warning(f"Неверный логин или пароль для пользователя {req.username} с IP: {client_ip}")
        raise HTTPException(status_code=401, detail="Неверное имя пользователя или пароль.")

    # Успешный вход — генерируем токен сессии с привязкой к ID мастера и типу бизнеса
    user_id = user.get("id", 1)
    username = user.get("username", "gladkaya")
    role = user.get("role", "master")
    full_name = user.get("full_name") or username

    tenant_slug = user.get("_tenant_slug") or resolve_tenant_from_username(username)
    if tenant_slug:
        business_type = tenant_slug
    else:
        business_type = resolve_business_type({"user_id": user_id, "username": username})

    ui_config = get_tenant_ui_config(business_type)
    token = create_session_token(user_id=user_id, username=username, role=role, ttl_seconds=86400, business_type=business_type)
    
    is_https = (
        request.url.scheme == "https"
        or request.headers.get("x-forwarded-proto", "").lower() == "https"
        or is_production_env()
    )
    # Устанавливаем HttpOnly cookie (Secure в HTTPS/production)
    response.set_cookie(
        key="crm_session",
        value=token,
        max_age=86400,
        httponly=True,
        secure=is_https,
        samesite="lax",
        path="/"
    )
    # CSRF double-submit cookie (доступен JS для чтения и отправки в заголовке X-CSRF-Token)
    response.set_cookie(
        key="csrf_token",
        value=generate_csrf_token(),
        httponly=False,
        secure=is_https,
        samesite="lax",
        path="/"
    )
    record_audit_event(
        business_type=business_type,
        current_user={"user_id": user_id, "username": username, "role": role, "business_type": business_type},
        action="auth.login_ok",
        target_type="user",
        target_id=str(user_id),
        request=request,
        status_code=200,
    )
    logger.info(f"Успешный вход в CRM мастера '{username}' (ID: {user_id}, Biz: {business_type}) с IP: {client_ip}")
    return {
        "status": "success",
        "token": token,
        "user": {
            "id": user_id,
            "username": username,
            "full_name": full_name,
            "role": role,
            "business_type": business_type,
            "ui_config": ui_config,
        },
        "message": "Авторизация прошла успешно."
    }

@router.post("/auth/register", dependencies=[Depends(verify_admin_key)])
async def register(req: RegisterRequest):
    if not req.username or not req.password:
        raise HTTPException(status_code=400, detail="Логин и пароль обязательны.")
    
    existing = find_user_by_username(req.username)
    if existing:
        raise HTTPException(status_code=400, detail="Пользователь с таким логином уже существует.")
    
    target_biz = resolve_business_type(business_type=req.business_type)
    target_store = get_store(target_biz)
    pwd_hash = hash_password(req.password)
    user_id = target_store.create_user(
        username=req.username,
        password_hash=pwd_hash,
        full_name=req.full_name,
        phone=req.phone,
        salon_address=req.salon_address,
        role="master"
    )
    logger.info(f"Администратором зарегистрирован новый соло-мастер '{req.username}' (ID: {user_id}, Biz: {target_biz})")
    return {
        "status": "success",
        "user_id": user_id,
        "business_type": target_biz,
        "message": f"Соло-мастер '{req.full_name or req.username}' успешно зарегистрирован!"
    }

@router.post("/auth/logout")
async def logout(response: Response):
    response.delete_cookie(key="crm_session", path="/")
    response.delete_cookie(key="csrf_token", path="/")
    return {"status": "success", "message": "Вы вышли из системы."}

@router.get("/auth/check")
async def check_auth(request: Request, crm_session: str | None = Cookie(None)):
    user_payload = None
    token = None
    if crm_session:
        token = crm_session
    else:
        auth_header = request.headers.get("Authorization")
        if auth_header and auth_header.startswith("Bearer "):
            token = auth_header.split(" ", 1)[1]

    if token:
        user_payload = verify_session_token(token)

    if user_payload:
        full_name = user_payload.get("username")
        user_id = user_payload.get("user_id", 1)
        username = user_payload.get("username") or ""
        db_user = find_user_by_id(user_id, username)
        if db_user:
            full_name = db_user.get("full_name") or db_user.get("username")
            user_payload["full_name"] = full_name
            if not user_payload.get("business_type") and db_user.get("_tenant_slug"):
                user_payload["business_type"] = db_user["_tenant_slug"]
        if not user_payload.get("business_type"):
            user_payload["business_type"] = resolve_business_type({"user_id": user_id, "username": username})
        user_payload["ui_config"] = get_tenant_ui_config(user_payload["business_type"])
        return {"authenticated": True, "user": user_payload}

    return {"authenticated": False}

