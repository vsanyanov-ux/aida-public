import os
import logging
import sqlite3
from fastapi import FastAPI, Request, Depends
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse, HTMLResponse
from fastapi.templating import Jinja2Templates

from core.utils import setup_ipv4_only
from core.pii_guard import install_pii_log_filter
import llm
import metrics

# Force IPv4 only to prevent connection timeout delays due to IPv6 in YCloud Serverless
setup_ipv4_only()

# Настройка логирования и автоматического маскирования ПДн (152-ФЗ)
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
install_pii_log_filter()
logger = logging.getLogger("ai_admin")
logger.info(f"LLM MODULE IMPORTED FROM: {llm.__file__}")

# Eagerly initialise Arize Phoenix so any connection error appears in startup logs
metrics.get_tracer()
logger.info("Arize Phoenix трейсер инициализирован при запуске.")

import asyncio
from services.reminder_service import reminder_loop
from services.cosmetic_reminder_service import cosmetic_reminder_loop
from services.whatsapp_service import whatsapp_session_monitor_loop
from services.retention_service import retention_loop

from api.dependencies import verify_crm_auth, is_production_env, verify_max_qr_access
from core.tenant import InvalidTenantError
from core.security import generate_csrf_token, verify_csrf_token

_is_prod = is_production_env()
app = FastAPI(
    title="Reactivator",
    docs_url=None if _is_prod else "/docs",
    redoc_url=None if _is_prod else "/redoc",
    openapi_url=None if _is_prod else "/openapi.json",
)

# ─── CSRF middleware (double-submit cookie) ───────────────────────────────
_PUBLIC_CSRF_WHITELIST = {
    "/api/auth/login",
    "/api/auth/logout",
    "/api/auth/check",
    "/api/chat",
    "/api/reset",
    "/",
    "/aida",
    "/framework",
    "/onboarding",
    "/reactivator",
    "/dashboard",
    "/crm",
    "/legal",
    "/legal/{tenant_slug}",
    "/privacy",
    "/privacy/{tenant_slug}",
    "/offer",
    "/offer/{tenant_slug}",
    "/b2b-offer",
    "/b2b",
    "/legal/b2b",
    "/partner-offer",
    "/healthz",
}

# Вебхуки имеют свою собственную проверку секретов — CSRF не требуется
_WEBHOOK_PREFIXES = (
    "/api/whatsapp/test/webhook",
    "/api/whatsapp/",
    "/api/telegram/",
    "/api/maxbot/",
    "/api/max-personal/",
    "/api/telephony/",
)

_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


@app.middleware("http")
async def csrf_middleware(request: Request, call_next):
    path = request.url.path

    # Вебхуки имеют собственную проверку секретов — пропускаем без CSRF
    if path.startswith(_WEBHOOK_PREFIXES):
        response = await call_next(request)
        if not request.cookies.get("csrf_token") and request.method in _SAFE_METHODS:
            response.set_cookie(
                key="csrf_token",
                value=generate_csrf_token(),
                httponly=False,
                secure=_is_prod,
                samesite="lax",
                path="/",
            )
        return response

    # Не защищаем безопасные методы и публичные роуты
    if request.method in _SAFE_METHODS:
        response = await call_next(request)
        # Выдаём свежий CSRF-токен в куку, если его нет
        if not request.cookies.get("csrf_token"):
            response.set_cookie(
                key="csrf_token",
                value=generate_csrf_token(),
                httponly=False,  # JS должен уметь читать его для заголовка
                secure=_is_prod,
                samesite="lax",
                path="/",
            )
        return response

    if path in _PUBLIC_CSRF_WHITELIST:
        response = await call_next(request)
        if not request.cookies.get("csrf_token"):
            response.set_cookie(
                key="csrf_token",
                value=generate_csrf_token(),
                httponly=False,
                secure=_is_prod,
                samesite="lax",
                path="/",
            )
        return response

    # CSRF защищает только авторизованных пользователей (есть crm_session кука).
    # Анонимные mutation-запросы будут отклонены авторизацией (401) ниже по цепочке.
    if not request.cookies.get("crm_session"):
        response = await call_next(request)
        return response

    # Для mutation-методов авторизованных пользователей требуем CSRF-токен
    provided_token = request.headers.get("X-CSRF-Token")
    cookie_token = request.cookies.get("csrf_token")

    if not verify_csrf_token(provided_token, cookie_token):
        return JSONResponse(
            status_code=403,
            content={"detail": "CSRF token missing or invalid"},
        )

    response = await call_next(request)
    # Ротация токена после успешной мутации (опционально, защита от BREACH)
    if not request.cookies.get("csrf_token"):
        response.set_cookie(
            key="csrf_token",
            value=generate_csrf_token(),
            httponly=False,
            secure=_is_prod,
            samesite="lax",
            path="/",
        )
    return response


# ─── Security headers middleware ──────────────────────────────────────────
# Полноценная Content-Security-Policy: default-src 'self', безопасные доверенные
# CDN для стилей, скриптов (flatpickr, Tailwind) и шрифтов (Google Fonts, FontAwesome, Perplexity),
# запрет встраивания в фреймы (frame-ancestors 'none').
_CSP_POLICY = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://cdn.tailwindcss.com; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com https://cdnjs.cloudflare.com https://cdn.jsdelivr.net https://cdn.tailwindcss.com; "
    "img-src 'self' data: https:; "
    "connect-src 'self'; "
    "font-src 'self' data: https://fonts.gstatic.com https://cdnjs.cloudflare.com https://frontend-cdn.perplexity.ai; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "frame-ancestors 'none';"
)


@app.middleware("http")
async def security_headers_middleware(request: Request, call_next):
    response = await call_next(request)
    is_html = "text/html" in (response.headers.get("content-type") or "")
    if is_html or request.url.path.startswith("/static"):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Content-Security-Policy", _CSP_POLICY)
        if _is_prod:
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    return response


@app.exception_handler(InvalidTenantError)
async def invalid_tenant_exception_handler(request: Request, exc: InvalidTenantError):
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    import uuid
    error_id = uuid.uuid4().hex[:8]
    logger.exception(f"[Unhandled {error_id}] {request.method} {request.url.path}: {exc}")
    return JSONResponse(
        status_code=500,
        content={"detail": f"Внутренняя ошибка сервера (код ошибки: {error_id})", "error_id": error_id},
    )


@app.on_event("startup")
async def start_reminder_service():
    asyncio.create_task(reminder_loop(interval_seconds=900))
    logger.info("Фоновый сервис автоматических напоминаний за 24 часа запущен.")
    asyncio.create_task(cosmetic_reminder_loop(interval_seconds=3600))
    logger.info("Фоновый сервис автоматических напоминаний о пополнении косметики запущен.")
    asyncio.create_task(whatsapp_session_monitor_loop(interval_seconds=30))
    logger.info("Фоновый сервис мониторинга сессии WhatsApp запущен.")
    asyncio.create_task(retention_loop(interval_seconds=86400))
    logger.info("Фоновый сервис ретеншна ПДн (152-ФЗ) запущен.")
    try:
        from api.maxbot import register_max_notify_webhook
        asyncio.create_task(register_max_notify_webhook())
        logger.info("Фоновая проверка подписки вебхука оповещений MAX (с message_callback) запущена.")
    except Exception as e_max:
        logger.warning(f"Ошибка фоновой регистрации вебхука оповещений MAX: {e_max}")

from api import admin, orders, chat, telegram, maxbot, max_personal, whatsapp, auth, telephony, feedback, rsi

app.include_router(auth.router, prefix="/api")
app.include_router(admin.router, prefix="/api")
app.include_router(orders.router, prefix="/api")
app.include_router(chat.router, prefix="/api")
app.include_router(feedback.router, prefix="/api")
app.include_router(rsi.router, prefix="/api")
app.include_router(telegram.router, prefix="/api")
app.include_router(telegram.webhook_router, prefix="/api")
app.include_router(maxbot.router, prefix="/api")
app.include_router(maxbot.webhook_router, prefix="/api")
app.include_router(max_personal.router, prefix="/api")
app.include_router(max_personal.public_router, prefix="/api")
app.include_router(max_personal.webhook_router, prefix="/api")
app.include_router(whatsapp.router, prefix="/api")
app.include_router(whatsapp.webhook_router, prefix="/api")
app.include_router(telephony.router, prefix="/api")
app.include_router(telephony.webhook_router, prefix="/api")

# Подключаем статические файлы фронтенда
static_dir = os.path.join(os.path.dirname(__file__), "static")
if os.path.exists(static_dir):
    app.mount("/static", StaticFiles(directory=static_dir, html=True), name="static")

templates_dir = os.path.join(os.path.dirname(__file__), "templates")
templates = Jinja2Templates(directory=templates_dir) if os.path.exists(templates_dir) else None

_ALLOWED_MEDIA_EXTENSIONS = {".webp", ".png", ".jpg", ".jpeg", ".gif"}
media_dir = os.path.join(os.path.dirname(__file__), "media_29036565")


@app.get("/media_29036565/{file_path:path}", include_in_schema=False)
async def serve_protected_media(
    file_path: str,
    current_user: dict = Depends(verify_crm_auth),
):
    """Защищённая отдача медиафайлов каталога (только авторизованный доступ, свой тенант и изображения)."""
    from fastapi import HTTPException
    from core.tenant import enforce_user_business_type, is_admin_user

    user_tenant = enforce_user_business_type(current_user)
    if not is_admin_user(current_user) and user_tenant != "gladkaya":
        raise HTTPException(status_code=403, detail="Доступ к медиафайлам этого кабинета запрещён.")

    raw_rel = (file_path or "").replace("\\", "/").strip()
    if (
        not raw_rel
        or "\x00" in raw_rel
        or raw_rel.startswith("/")
        or ":" in raw_rel
        or ".." in raw_rel.split("/")
    ):
        raise HTTPException(status_code=403, detail="Недопустимый путь к файлу.")

    _, ext = os.path.splitext(raw_rel.lower())
    if ext not in _ALLOWED_MEDIA_EXTENSIONS:
        raise HTTPException(status_code=403, detail="Доступ к служебным и неграфическим файлам запрещён.")

    media_root = os.path.realpath(media_dir)
    candidate = os.path.realpath(os.path.join(media_root, raw_rel))
    if not candidate.startswith(media_root + os.sep) or not os.path.isfile(candidate):
        raise HTTPException(status_code=404, detail="Файл не найден.")

    return FileResponse(
        candidate,
        headers={
            "Cache-Control": "private, max-age=3600",
            "X-Content-Type-Options": "nosniff",
        },
    )

@app.get("/")
@app.get("/aida")
async def root_aida():
    """Главная промо-страница платформы AIDA (AI Dynamic Administrator)."""
    aida_path = os.path.join(static_dir, "aida.html")
    if os.path.exists(aida_path):
        return FileResponse(
            aida_path,
            headers={
                "Cache-Control": "no-cache, no-store, must-revalidate, max-age=0",
                "Pragma": "no-cache",
                "Expires": "0"
            }
        )
    return {"message": "AIDA Platform: aida.html не найден в /static/"}

@app.get("/onboarding")
@app.get("/framework")
async def root_onboarding():
    """Интерактивный фреймворк и методология онбординга AI-Администратора."""
    onboarding_path = os.path.join(static_dir, "onboarding.html")
    if os.path.exists(onboarding_path):
        return FileResponse(
            onboarding_path,
            headers={
                "Cache-Control": "no-cache, no-store, must-revalidate, max-age=0",
                "Pragma": "no-cache",
                "Expires": "0"
            }
        )
    return {"message": "Onboarding Framework: onboarding.html не найден в /static/"}

@app.get("/reactivator")
async def root_reactivator():
    """Интерфейс реактиватора базы контактов."""
    final_index_path = os.path.join(static_dir, "final_index.html")
    if os.path.exists(final_index_path):
        return FileResponse(
            final_index_path,
            headers={
                "Cache-Control": "no-cache, no-store, must-revalidate, max-age=0",
                "Pragma": "no-cache",
                "Expires": "0"
            }
        )
    index_path = os.path.join(static_dir, "index.html")
    if os.path.exists(index_path):
        return FileResponse(
            index_path,
            headers={
                "Cache-Control": "no-cache, no-store, must-revalidate, max-age=0",
                "Pragma": "no-cache",
                "Expires": "0"
            }
        )
    return {"message": "Reactivator: фронтенд не найден в /static/"}

@app.get("/whatsapp/qr")
async def root_whatsapp_qr(
    tenant: str = "gladkaya",
    business_type: str = None,
    current_user: dict = Depends(verify_crm_auth),
):
    from api.whatsapp import whatsapp_qr_page
    return await whatsapp_qr_page(tenant=tenant, business_type=business_type, current_user=current_user)

@app.get("/max/qr", response_class=HTMLResponse)
@app.get("/max-personal/qr", response_class=HTMLResponse)
async def root_max_qr(
    tenant: str = "test",
    business_type: str = None,
    request: Request = None,
    qr_access: dict = Depends(verify_max_qr_access),
):
    from api.max_personal import max_qr_page
    return await max_qr_page(tenant=tenant, business_type=business_type, request=request, qr_access=qr_access)

@app.get("/crm")
@app.get("/dashboard")
async def crm_dashboard(request: Request):
    if templates and os.path.exists(os.path.join(templates_dir, "crm", "layout.html")):
        return templates.TemplateResponse(
            request=request,
            name="crm/layout.html",
            context={"request": request},
            headers={
                "Cache-Control": "no-cache, no-store, must-revalidate, max-age=0",
                "Pragma": "no-cache",
                "Expires": "0"
            }
        )
    crm_path = os.path.join(static_dir, "crm.html")
    if os.path.exists(crm_path):
        return FileResponse(
            crm_path,
            headers={
                "Cache-Control": "no-cache, no-store, must-revalidate, max-age=0",
                "Pragma": "no-cache",
                "Expires": "0"
            }
        )
    return {"message": "CRMDashboard: шаблоны не найдены в /templates/crm/"}

@app.get("/legal")
@app.get("/legal/{tenant_slug}")
@app.get("/privacy")
@app.get("/privacy/{tenant_slug}")
@app.get("/offer")
@app.get("/offer/{tenant_slug}")
async def legal_offer_page(request: Request, tenant: str = None, tenant_slug: str = None):
    """
    Публичная оферта и политика обработки персональных данных (152-ФЗ)
    с динамической поддержкой любого числа изолированных кабинетов/партнеров.
    """
    raw_tenant = tenant_slug or tenant or request.query_params.get("tenant") or "gladkaya"
    from core.tenant import resolve_business_type, get_tenant_config
    b_type = resolve_business_type(business_type=raw_tenant)
    cfg = get_tenant_config(b_type)

    # Пытаемся получить живые данные первого пользователя/мастера из изолированной БД тенанта
    partner_name = cfg.get("display_name") or b_type
    partner_address = "Адрес оказания услуг уточняйте у администратора студии"
    partner_phone = ""
    partner_specialty = "Услуги и консультации"

    try:
        from core.db.store import get_store
        t_store = get_store(b_type)
        users = t_store.users.get_all_users()
        if users:
            primary_user = users[0]
            if primary_user.get("full_name"):
                partner_name = primary_user["full_name"]
            if primary_user.get("salon_address"):
                partner_address = primary_user["salon_address"]
            if primary_user.get("phone"):
                partner_phone = primary_user["phone"]
    except Exception as e:
        logger.debug(f"[Legal] Не удалось подтянуть данные профиля из БД {b_type}: {e}")

    # Эвристика специализации и реквизитов
    b_low = b_type.lower()
    partner_inn = ""
    if any(k in b_low for k in ("gladkaya", "cosmetology", "гладкая")):
        partner_name = "ИП Гладкая Татьяна"
        partner_inn = ""  # Не публикуется в публичном документе по запросу заказчика
        partner_specialty = "Косметология и эстетический уход за кожей"
        partner_address = "г. Волгодонск, проспект Строителей, 8 (салон «Мята»)"
    elif any(k in b_low for k in ("forma", "potapova", "форма")):
        partner_name = "Салон красоты и подологии «Форма» (Ольга Потапова)"
        partner_specialty = "Подология, маникюр и эстетический уход"
        partner_address = "г. Волгодонск, ул. Молодёжная, 7 / ул. Ленина, 111"
    elif any(k in b_low for k in ("school", "generation", "школа")):
        partner_name = "IT-школа «Новое поколение»"
        partner_specialty = "Образовательные IT-курсы и программирование"
        partner_address = "г. Волгодонск, пр-т Строителей, 2Б"

    canonical_url = f"https://aidaplatform.ru/legal/{b_type}"

    no_cache_headers = {
        "Cache-Control": "no-cache, no-store, must-revalidate, max-age=0",
        "Pragma": "no-cache",
        "Expires": "0"
    }

    if templates and os.path.exists(os.path.join(templates_dir, "legal.html")):
        return templates.TemplateResponse(
            "legal.html",
            {
                "request": request,
                "partner_name": partner_name,
                "partner_inn": partner_inn,
                "partner_address": partner_address,
                "partner_phone": partner_phone,
                "partner_specialty": partner_specialty,
                "canonical_url": canonical_url,
                "tenant_slug": b_type,
            },
            headers=no_cache_headers
        )

    legal_path = os.path.join(static_dir, "legal.html")
    if os.path.exists(legal_path):
        return FileResponse(legal_path, headers=no_cache_headers)
    return {"message": "Legal page: legal.html не найден"}

@app.get("/b2b-offer")
@app.get("/b2b")
@app.get("/legal/b2b")
@app.get("/partner-offer")
async def b2b_offer_page(request: Request):
    """
    Публичная B2B-оферта на предоставление доступа к платформе AIDA (SaaS)
    и Поручение на обработку персональных данных (ч. 3 ст. 6 152-ФЗ).
    Единая публичная оферта для всех партнеров, студий и мастеров.
    """
    no_cache_headers = {
        "Cache-Control": "no-cache, no-store, must-revalidate, max-age=0",
        "Pragma": "no-cache",
        "Expires": "0"
    }
    if templates and os.path.exists(os.path.join(templates_dir, "b2b_offer.html")):
        return templates.TemplateResponse(request=request, name="b2b_offer.html", context={"request": request}, headers=no_cache_headers)

    b2b_path = os.path.join(static_dir, "b2b_offer.html")
    if os.path.exists(b2b_path):
        return FileResponse(b2b_path, headers=no_cache_headers)
    return {"message": "B2B offer page: b2b_offer.html не найден"}

@app.get("/strategy", include_in_schema=False)
async def strategy_dashboard_page(current_user: dict = Depends(verify_crm_auth)):
    """Закрытый общей авторизацией CRM дашборд стратегии (не отображается в /docs и закрыт от индексации)."""
    no_index_headers = {
        "Cache-Control": "no-cache, no-store, must-revalidate, max-age=0",
        "Pragma": "no-cache",
        "Expires": "0",
        "X-Robots-Tag": "noindex, nofollow, noarchive"
    }
    strategy_path = os.path.join(templates_dir, "strategy.html")
    if os.path.exists(strategy_path):
        return FileResponse(strategy_path, headers=no_index_headers)
    return JSONResponse({"message": "Not found"}, status_code=404, headers=no_index_headers)



@app.get("/healthz")
async def healthz():
    """
    Health-check эндпоинт с верификацией SQLite.
    """
    db_url = os.getenv("DATABASE_URL", "sqlite:///./crm.db")
    db_path = db_url.replace("sqlite:///", "") if db_url.startswith("sqlite:///") else "./crm.db"

    try:
        conn = sqlite3.connect(db_path, timeout=5.0)
        try:
            cursor = conn.cursor()
            cursor.execute("SELECT 1;")
            cursor.fetchone()
        finally:
            conn.close()
        return {"status": "ok", "database": "sqlite", "db_status": "connected"}
    except Exception as e:
        logger.error(f"Healthz check failed for SQLite database at '{db_path}': {e}")
        return JSONResponse(
            status_code=500,
            content={"status": "error", "database": "sqlite", "detail": str(e)}
        )
